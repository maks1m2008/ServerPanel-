package main

// Notifications on the PC. ServerPanel.exe runs a second time with -background, from the moment the person
// signs in to Windows. It keeps one connection to the laptop, on which only "tail" runs, and shows what the
// watcher there (agent.py notify) writes to its news file. The window and this process share two files:
// notify.json, written by the window, and notify-state.json, written here.

import (
	"bufio"
	"bytes"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"sync"
	"time"

	"golang.org/x/crypto/ssh"
)

type notifyConf struct {
	On     bool            `json:"on"`
	Kinds  map[string]bool `json:"kinds,omitempty"` // a kind that is missing is on
	Host   string          `json:"host"`
	Port   int             `json:"port"`
	User   string          `json:"user"`
	Secret []byte          `json:"secret,omitempty"` // encrypted for this Windows account
}

type notifyState struct {
	State   string  `json:"state"` // connecting, waiting, ready or stopped
	Error   string  `json:"error,omitempty"`
	Last    float64 `json:"last"` // when the newest shown event happened, by the laptop's clock
	Version string  `json:"version"`
	Exe     string  `json:"exe"`
}

type news struct {
	Kind   string  `json:"kind"`
	Server string  `json:"server"`
	Title  string  `json:"title"`
	Text   string  `json:"text"`
	At     float64 `json:"at"`
}

var (
	notifyMu      sync.Mutex
	notifyStarted time.Time
)

func loadNotify() (c notifyConf) { readConf("notify.json", &c); return }

func (c *notifyConf) setLogin(l Login) error {
	b, err := protect([]byte(l.Password))
	if err != nil {
		return err
	}
	c.Host, c.Port, c.User, c.Secret = l.Host, l.Port, l.User, b
	return nil
}

func (c notifyConf) login() (Login, error) {
	b, err := unprotect(c.Secret)
	return Login{Host: c.Host, Port: c.Port, User: c.User, Password: string(b)}, err
}

// ---------- the window's side ----------

// notifyLogin gives the background program the login that has just worked. It may have stopped at the old one.
func notifyLogin(l Login) {
	notifyMu.Lock()
	defer notifyMu.Unlock()
	c := loadNotify()
	if !c.On {
		return
	}
	if old, err := c.login(); err != nil || old != l {
		if c.setLogin(l) != nil {
			return
		}
		writeConf("notify.json", c)
	}
	signalNotifier(notifyReload)
}

// ensureNotifier starts the background program if it should run and does not, and replaces one of another version.
func ensureNotifier() {
	if !canNotify {
		return
	}
	notifyMu.Lock()
	defer notifyMu.Unlock()
	if !loadNotify().On {
		return
	}
	exe, err := ownPath()
	if err != nil {
		return
	}
	setAutostart(exe) // the file may have been moved
	var st notifyState
	readConf("notify-state.json", &st)
	if signalNotifier(notifyPing) {
		if st.Version == version && st.Exe == exe {
			return
		}
		stopNotifier()
		notifyStarted = time.Time{}
	}
	if time.Since(notifyStarted) > 10*time.Second { // it needs a moment until it can be found
		notifyStarted = time.Now()
		startSelf("-background")
	}
}

func stopNotifier() {
	for i := 0; i < 50 && signalNotifier(notifyQuit); i++ {
		time.Sleep(100 * time.Millisecond)
	}
}

func (a *App) notifyRoutes(mux *http.ServeMux) {
	answer := func(w http.ResponseWriter) {
		c, st := loadNotify(), notifyState{}
		readConf("notify-state.json", &st)
		if c.On && !signalNotifier(notifyPing) {
			st.State = "off"
			go ensureNotifier()
		}
		kinds := c.Kinds
		if kinds == nil {
			kinds = map[string]bool{}
		}
		reply200(w, map[string]any{"on": c.On, "kinds": kinds, "state": st.State, "error": st.Error})
	}
	mux.HandleFunc("POST /api/notify/look", func(w http.ResponseWriter, r *http.Request) { drain(r); answer(w) })
	mux.HandleFunc("POST /api/notify", func(w http.ResponseWriter, r *http.Request) {
		var q struct {
			On    *bool           `json:"on"`
			Kinds map[string]bool `json:"kinds"`
		}
		if json.NewDecoder(io.LimitReader(r.Body, 1<<16)).Decode(&q) != nil || !canNotify {
			fail(w, 400, errors.New("Bad request"))
			return
		}
		if q.Kinds != nil {
			notifyMu.Lock()
			c := loadNotify()
			c.Kinds = q.Kinds
			err := writeConf("notify.json", c)
			notifyMu.Unlock()
			if err != nil {
				fail(w, 500, err)
				return
			}
		}
		if q.On != nil {
			if err := a.setNotify(*q.On); err != nil {
				fail(w, 422, err)
				return
			}
		}
		answer(w)
	})
}

func (a *App) setNotify(on bool) error {
	s, err := a.session()
	if err != nil {
		return err
	}
	if _, err := s.Call("pc_notify", map[string]any{"on": on}, 30*time.Second); err != nil {
		return err
	}
	if !on {
		notifyMu.Lock()
		defer notifyMu.Unlock()
		stopNotifier()
		notifyStarted = time.Time{}
		return forgetNotify()
	}
	a.mu.Lock()
	l := a.login
	a.mu.Unlock()
	if l == nil {
		return errors.New("Not connected to the server")
	}
	notifyMu.Lock()
	c := loadNotify()
	if !c.On {
		writeConf("notify-state.json", notifyState{}) // starts from now
	}
	c.On = true
	if err = c.setLogin(*l); err == nil {
		err = writeConf("notify.json", c)
	}
	notifyMu.Unlock()
	if err != nil {
		return err
	}
	ensureNotifier()
	return nil
}

// forgetNotify leaves nothing behind but the choice of kinds.
func forgetNotify() error {
	setAutostart("")
	writeConf("notify-state.json", notifyState{})
	return writeConf("notify.json", notifyConf{Kinds: loadNotify().Kinds})
}

// ---------- the background program ----------

type notifier struct {
	st     notifyState
	login  func() (Login, error)
	reload chan struct{}
	quit   chan struct{}
	offset time.Duration // the laptop's clock minus ours

	mu     sync.Mutex
	show   []news
	client *ssh.Client
	page   string // of the notification on the screen
	pop    func(title, text string)
}

func newNotifier(pop func(title, text string)) *notifier {
	n := &notifier{reload: make(chan struct{}, 1), quit: make(chan struct{}), pop: pop,
		login: func() (Login, error) { return loadNotify().login() }}
	readConf("notify-state.json", &n.st)
	n.st.Version, n.st.Error = version, ""
	n.st.Exe, _ = ownPath()
	n.state("connecting", "")
	return n
}

func (n *notifier) state(s, msg string) {
	n.st.State, n.st.Error = s, msg
	writeConf("notify-state.json", n.st)
}

func (n *notifier) again() {
	select {
	case n.reload <- struct{}{}:
	default:
	}
}

// run stays connected until quit is closed.
func (n *notifier) run() {
	go n.showAll()
	wait := time.Duration(0)
	for {
		began := time.Now()
		err := n.follow()
		if n.st.State == "ready" || time.Since(began) > 5*time.Minute {
			wait = 0
		}
		var ue *UserError
		var retry <-chan time.Time
		if errors.As(err, &ue) && !ue.retryable() { // trying a wrong password again and again would block this PC
			msg := ue.Msg
			if ue.Code == "approval" {
				msg = "Tailscale wants you to approve the sign-in."
			}
			n.state("stopped", msg)
			n.setPage("")
			n.pop("Notifications are paused", "Open Server Panel and connect once. "+msg)
		} else {
			wait = min(max(wait*2, 5*time.Second), time.Minute)
			msg := ""
			if err != nil {
				msg = err.Error()
			}
			n.state("waiting", msg)
			retry = time.After(wait)
		}
		select {
		case <-n.quit:
			return
		case <-n.reload:
			wait = 0
		case <-retry:
		}
	}
}

// follow connects and hands on the news until the connection ends.
func (n *notifier) follow() error {
	l, err := n.login()
	if err != nil {
		return &UserError{"auth", "The saved password can't be read.", err.Error()}
	}
	c, err := dial(l, "")
	if err != nil {
		return err
	}
	s := &Session{client: c, Done: make(chan struct{})}
	defer s.Close()
	go s.keepAlive()
	stop := make(chan struct{})
	defer close(stop)
	go func() { // a new login, or the end
		for {
			select {
			case <-stop:
				return
			case <-n.quit:
			case <-n.reload:
				if now, err := n.login(); err == nil && now == l {
					continue
				}
				n.again()
			}
			s.Close()
			return
		}
	}()

	// The helper runs only for a moment here: it brings the watcher up to date and starts it if needed.
	if err := prepare(c); err != nil {
		return err
	}
	t, err := c.NewSession()
	if err != nil {
		return err
	}
	in, _ := t.StdinPipe() // stays open: its end tells the laptop that we are gone
	defer in.Close()
	out, _ := t.StdoutPipe()
	if err := t.Start(`exec sh -c 'date +%s; tail -n 40 -F "$HOME/.mcpanel/news.jsonl" 2>/dev/null & cat >/dev/null; kill $!'`); err != nil {
		return err
	}
	r := bufio.NewReader(out)
	line, err := r.ReadString('\n')
	if err != nil {
		return err
	}
	now, err := strconv.ParseInt(strings.TrimSpace(line), 10, 64)
	if err != nil {
		return err
	}
	n.offset = time.Until(time.Unix(now, 0))
	if n.st.Last == 0 { // just turned on: nothing old
		n.st.Last = float64(now)
	}
	n.mu.Lock()
	n.client = c
	n.mu.Unlock()
	n.state("ready", "")
	for {
		b, err := r.ReadBytes('\n')
		if err != nil {
			return err
		}
		var m news
		if json.Unmarshal(b, &m) == nil {
			n.add(m)
		}
	}
}

func prepare(c *ssh.Client) error {
	t, err := c.NewSession()
	if err != nil {
		return err
	}
	defer t.Close()
	req, _ := json.Marshal(map[string]any{"id": 1, "method": "init", "params": map[string]any{
		"idle": idleSrc, "start": startSrc, "agent": string(agentSrc), "pc": true}})
	t.Stdin = strings.NewReader(base64.StdEncoding.EncodeToString(agentSrc) + "\n" + string(req) + "\n")
	out, err := t.Output(runAgent)
	if err == nil && !bytes.Contains(out, []byte(`"result"`)) {
		err = errors.New(strings.TrimSpace(string(out)))
	}
	return err
}

func laptopNews(kind string) bool { return kind != "paused" && kind != "sleep" && kind != "woke" }

// add queues one event, unless it was shown before, is over an hour old or is not wanted.
func (n *notifier) add(m news) {
	if m.At <= n.st.Last || m.Title == "" {
		return
	}
	n.st.Last = m.At
	n.state("ready", "")
	if on, ok := loadNotify().Kinds[m.Kind]; ok && !on || time.Now().Add(n.offset).Sub(unixTime(m.At)) > time.Hour {
		return
	}
	n.mu.Lock()
	defer n.mu.Unlock()
	keep := n.show[:0]
	for _, o := range n.show { // after a break only the latest about each server and about the laptop matters
		if laptopNews(o.Kind) != laptopNews(m.Kind) || !laptopNews(m.Kind) && o.Server != m.Server {
			keep = append(keep, o)
		}
	}
	n.show = append(keep, m)
}

func unixTime(at float64) time.Time { return time.UnixMilli(int64(at * 1000)) }

func (n *notifier) showAll() {
	for {
		select {
		case <-n.quit:
			return
		case <-time.After(time.Second):
		}
		n.mu.Lock()
		if len(n.show) == 0 {
			n.mu.Unlock()
			continue
		}
		m := n.show[0]
		n.show = append([]news(nil), n.show[1:]...)
		n.mu.Unlock()
		page := "#/servers"
		if !laptopNews(m.Kind) && m.Server != "" {
			page = "#/s/" + url.PathEscape(m.Server)
		} else if m.Kind == "test" {
			page = "#/notifications"
		}
		n.setPage(page)
		if at := unixTime(m.At).Add(-n.offset); time.Since(at) > 2*time.Minute {
			m.Text = "At " + at.Format("15:04") + ". " + m.Text
		}
		n.pop(m.Title, m.Text)
		time.Sleep(3 * time.Second) // Windows shows one at a time
	}
}

func (n *notifier) setPage(p string) { n.mu.Lock(); n.page = p; n.mu.Unlock() }
func (n *notifier) getPage() string  { n.mu.Lock(); defer n.mu.Unlock(); return n.page }

// turnOff is the choice in the menu beside the clock.
func (n *notifier) turnOff() {
	n.mu.Lock()
	c := n.client
	n.mu.Unlock()
	if c != nil {
		done := make(chan bool, 1)
		go func() {
			if t, err := c.NewSession(); err == nil {
				t.Run(`rm -f "$HOME/.mcpanel/pc-notify"`)
			}
			done <- true
		}()
		select {
		case <-done:
		case <-time.After(5 * time.Second):
		}
	}
	forgetNotify()
}

// startSelf runs this program again, on its own.
func startSelf(args ...string) error {
	exe, err := ownPath()
	if err != nil {
		return err
	}
	return startDetached(exe, args...)
}
