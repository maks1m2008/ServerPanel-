package main

import (
	"bufio"
	"bytes"
	"crypto/ed25519"
	"crypto/rand"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/cookiejar"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/pkg/sftp"
	"golang.org/x/crypto/ssh"
)

// fakeLaptop is an SSH server that answers like the helper and has a news file.
type fakeLaptop struct {
	port    int
	mu      sync.Mutex
	lines   []string
	tails   map[chan string]bool
	conns   []net.Conn
	methods []string
	logins  int
}

func newFakeLaptop(t *testing.T) *fakeLaptop {
	f := &fakeLaptop{tails: map[chan string]bool{}}
	_, k, _ := ed25519.GenerateKey(rand.Reader)
	key, _ := ssh.NewSignerFromKey(k)
	cfg := &ssh.ServerConfig{PasswordCallback: func(_ ssh.ConnMetadata, p []byte) (*ssh.Permissions, error) {
		f.mu.Lock()
		f.logins++
		f.mu.Unlock()
		if string(p) != "right" {
			return nil, fmt.Errorf("no")
		}
		return nil, nil
	}}
	cfg.AddHostKey(key)
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { ln.Close() })
	f.port = ln.Addr().(*net.TCPAddr).Port
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			f.mu.Lock()
			f.conns = append(f.conns, c)
			f.mu.Unlock()
			go func() {
				_, chans, reqs, err := ssh.NewServerConn(c, cfg)
				if err != nil {
					return
				}
				go func() {
					for r := range reqs {
						r.Reply(true, nil)
					}
				}()
				for n := range chans {
					ch, rs, _ := n.Accept()
					go f.serve(ch, rs)
				}
			}()
		}
	}()
	return f
}

func (f *fakeLaptop) serve(ch ssh.Channel, rs <-chan *ssh.Request) {
	for r := range rs {
		if r.Type == "subsystem" {
			r.Reply(true, nil)
			s, _ := sftp.NewServer(ch)
			go s.Serve()
			continue
		}
		if r.Type != "exec" {
			r.Reply(false, nil)
			continue
		}
		r.Reply(true, nil)
		go func(cmd string) {
			defer func() { ch.SendRequest("exit-status", false, []byte{0, 0, 0, 0}); ch.Close() }()
			switch {
			case strings.Contains(cmd, "python3"):
				in := bufio.NewReader(ch)
				in.ReadBytes('\n') // the helper itself
				for {
					b, err := in.ReadBytes('\n')
					if err != nil {
						return
					}
					var q struct {
						ID     int
						Method string
						Params map[string]any
					}
					json.Unmarshal(b, &q)
					f.mu.Lock()
					f.methods = append(f.methods, fmt.Sprint(q.Method, " ", q.Params["on"], q.Params["pc"]))
					f.mu.Unlock()
					if q.Method == "pc_test" {
						f.news("test", "", "Notifications work", "The laptop can reach this PC.", 0)
					}
					fmt.Fprintf(ch, `{"id":%d,"result":{"home":"/h","tmp":"/tmp"}}`+"\n", q.ID)
				}
			case strings.Contains(cmd, "tail"):
				c := make(chan string, 99)
				f.mu.Lock()
				fmt.Fprintln(ch, time.Now().Add(5*time.Hour).Unix()) // its clock is wrong
				for _, l := range f.lines {
					fmt.Fprintln(ch, l)
				}
				f.tails[c] = true
				f.mu.Unlock()
				gone := make(chan bool)
				go func() { io.Copy(io.Discard, ch); close(gone) }()
				for {
					select {
					case l := <-c:
						fmt.Fprintln(ch, l)
					case <-gone:
						f.mu.Lock()
						delete(f.tails, c)
						f.mu.Unlock()
						return
					}
				}
			}
		}(string(r.Payload[4:]))
	}
}

func (f *fakeLaptop) news(kind, server, title, text string, ago time.Duration) {
	time.Sleep(3 * time.Millisecond) // no two at the same time
	b, _ := json.Marshal(news{kind, server, title, text, float64(time.Now().Add(5*time.Hour-ago).UnixMilli()) / 1000})
	f.mu.Lock()
	defer f.mu.Unlock()
	f.lines = append(f.lines, string(b))
	for c := range f.tails {
		c <- string(b)
	}
}

func (f *fakeLaptop) drop() {
	f.mu.Lock()
	defer f.mu.Unlock()
	for _, c := range f.conns {
		c.Close()
	}
	f.conns = nil
}

func (f *fakeLaptop) count() (tails, logins int) {
	f.mu.Lock()
	defer f.mu.Unlock()
	return len(f.tails), f.logins
}

func until(t *testing.T, what string, wait time.Duration, ok func() bool) {
	t.Helper()
	for end := time.Now().Add(wait); time.Now().Before(end); time.Sleep(50 * time.Millisecond) {
		if ok() {
			return
		}
	}
	t.Fatal("not in time: ", what)
}

func trustFake(t *testing.T, l Login) {
	_, err := dial(l, "")
	ue, _ := err.(*UserError)
	if ue == nil || ue.Code != "key_new" {
		t.Fatal("expected a new key: ", err)
	}
	c, err := dial(l, ue.Detail)
	if err != nil {
		t.Fatal(err)
	}
	c.Close()
}

func TestNotifier(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("XDG_CONFIG_HOME", dir)
	t.Setenv("AppData", dir)
	f := newFakeLaptop(t)
	l := Login{"127.0.0.1", f.port, "u", "right"}
	trustFake(t, l)
	f.news("paused", "a", "a is paused", "Old", 30*time.Minute) // before it was turned on

	var mu sync.Mutex
	var got []string
	seen := func() string { mu.Lock(); defer mu.Unlock(); return strings.Join(got, "|") }
	clear := func() { mu.Lock(); got = nil; mu.Unlock() }
	n := newNotifier(func(a, b string) { mu.Lock(); got = append(got, a+": "+b); mu.Unlock() })
	var lmu sync.Mutex
	n.login = func() (Login, error) { lmu.Lock(); defer lmu.Unlock(); return l, nil }
	go n.run()
	defer close(n.quit)
	connected := func() bool { x, _ := f.count(); return x == 1 }
	until(t, "connecting", 5*time.Second, connected)
	f.news("woke", "a", "a woke up", "Al joined.", 0)
	until(t, "a notification", 5*time.Second, func() bool { return seen() == "a woke up: Al joined." })
	if p := n.getPage(); p != "#/s/a" {
		t.Error("page", p)
	}

	// Three things happen while the connection is down. The later one about the same server replaces the earlier.
	clear()
	f.drop()
	f.news("paused", "a", "a is paused", "x", 20*time.Minute) // older than the last one shown
	f.news("paused", "a", "a is paused", "Nobody", 0)
	f.news("charger", "a", "The laptop is on battery", "Unplugged", 0)
	f.news("sleep", "a", "a went to sleep", "Bye", 0)
	until(t, "the missed ones", 20*time.Second, func() bool {
		return seen() == "The laptop is on battery: Unplugged|a went to sleep: Bye"
	})

	// A kind that is off stays silent.
	clear()
	time.Sleep(3 * time.Second)
	writeConf("notify.json", notifyConf{On: true, Kinds: map[string]bool{"paused": false}})
	f.news("paused", "a", "a is paused", "x", 0)
	f.news("woke", "b", "b woke up", "y", 0)
	until(t, "only the wanted one", 9*time.Second, func() bool { return seen() == "b woke up: y" })

	// A wrong password is tried once, not again and again.
	clear()
	lmu.Lock()
	l.Password = "wrong"
	lmu.Unlock()
	n.again()
	until(t, "the message about the password", 5*time.Second, func() bool { return strings.HasPrefix(seen(), "Notifications are paused: ") })
	_, before := f.count()
	time.Sleep(6 * time.Second)
	if _, after := f.count(); after != before {
		t.Error("tried a wrong password again")
	}
	lmu.Lock()
	l.Password = "right"
	lmu.Unlock()
	n.again()
	until(t, "back after the right password", 5*time.Second, connected)
}

// desktop presses keys and takes pictures of the screen on Windows.
func desktop(t *testing.T, script string) {
	o, err := exec.Command("powershell", "-NoProfile", "-Command", `Add-Type -AssemblyName System.Windows.Forms,System.Drawing
Add-Type -Name K -Namespace P -MemberDefinition '[DllImport("user32.dll")] public static extern void keybd_event(byte k, byte s, int f, int e);'
function Key { $a=@($args[0]); foreach ($k in $a) { [P.K]::keybd_event($k,0,0,0) }; [array]::Reverse($a); foreach ($k in $a) { [P.K]::keybd_event($k,0,2,0) } }
function Shot($to) { $s=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds; $b=New-Object System.Drawing.Bitmap $s.Width,$s.Height
[System.Drawing.Graphics]::FromImage($b).CopyFromScreen(0,0,0,0,$b.Size); $b.Save($to) }
`+script).CombinedOutput()
	if err != nil || len(o) > 0 {
		t.Log("desktop: ", string(o), err)
	}
}

// TestNotifyWindows uses the real program on Windows: set PANEL_EXE to its path.
func TestNotifyWindows(t *testing.T) {
	exe := os.Getenv("PANEL_EXE")
	if exe == "" {
		t.Skip("needs PANEL_EXE")
	}
	dir := t.TempDir()
	t.Setenv("AppData", dir)
	f := newFakeLaptop(t)
	l := Login{"127.0.0.1", f.port, "u", "right"}
	trustFake(t, l)

	p := exec.Command(exe, "-no-window")
	out, _ := p.StdoutPipe()
	if err := p.Start(); err != nil {
		t.Fatal(err)
	}
	defer p.Process.Kill()
	defer stopNotifier()
	u, _ := bufio.NewReader(out).ReadString('\n')
	base, _, _ := strings.Cut(u, "/?")
	jar, _ := cookiejar.New(nil)
	web := &http.Client{Jar: jar}
	if _, err := web.Get(strings.TrimSpace(u)); err != nil {
		t.Fatal(err)
	}
	post := func(path string, v any) map[string]any {
		b, _ := json.Marshal(v)
		r, err := web.Post(base+path, "application/json", bytes.NewReader(b))
		if err != nil {
			t.Fatal(err)
		}
		defer r.Body.Close()
		var m map[string]any
		json.NewDecoder(r.Body).Decode(&m)
		if r.StatusCode != 200 {
			t.Fatal(path, m)
		}
		return m
	}
	autostart := func() string {
		b, _ := exec.Command("reg", "query", `HKCU\`+`Software\Microsoft\Windows\CurrentVersion\Run`, "/v", "ServerPanel").Output()
		return string(b)
	}
	post("/api/connect", map[string]any{"host": l.Host, "port": l.Port, "user": l.User, "password": l.Password})
	if m := post("/api/notify/look", nil); m["on"] != false {
		t.Fatal("on from the start: ", m)
	}
	post("/api/notify", map[string]any{"on": true})
	until(t, "the background program connects", 20*time.Second, func() bool { return post("/api/notify/look", nil)["state"] == "ready" })
	if a := autostart(); !strings.Contains(a, `ServerPanel.exe" -background`) {
		t.Error("autostart: ", a)
	}
	b, _ := os.ReadFile(filepath.Join(dir, "ServerPanel", "notify.json"))
	if bytes.Contains(b, []byte("right")) || !bytes.Contains(b, []byte("secret")) {
		t.Error("the password is not encrypted")
	}
	startDetached(exe, "-background") // a second one must not stay
	shot := os.Getenv("PANEL_SHOT")
	if shot != "" { // The machine at GitHub does not disturb. Win+N opens a list whose first button changes that.
		desktop(t, "Key 0x5B,0x4E; Start-Sleep 2; Key 0x0D; Start-Sleep 1; Key 0x1B; Start-Sleep 1")
	}
	post("/api/call", map[string]any{"method": "pc_test"})
	time.Sleep(2 * time.Second)
	if shot != "" {
		desktop(t, "Shot '"+shot+"'")
	}
	p.Process.Kill() // the window closes
	p.Wait()
	time.Sleep(6 * time.Second)
	n, _ := exec.Command("powershell", "-NoProfile", "-Command", `(Get-CimInstance Win32_Process -Filter "name='ServerPanel.exe'").CommandLine`).Output()
	if c := strings.Count(string(n), "-background"); c != 1 {
		t.Error("expected one background program: ", string(n))
	}
	if x, _ := f.count(); x != 1 || !signalNotifier(notifyPing) {
		t.Error("the background program ended with the window")
	}

	// Opened again after an update: the background program of the old version is replaced.
	state := func() (st notifyState) { readConf("notify-state.json", &st); return }
	old := state()
	old.Version = "0.0.1"
	writeConf("notify-state.json", old)
	p = exec.Command(exe, "-no-window")
	out, _ = p.StdoutPipe()
	p.Start()
	defer p.Process.Kill()
	u, _ = bufio.NewReader(out).ReadString('\n')
	base, _, _ = strings.Cut(u, "/?")
	web.Get(strings.TrimSpace(u))
	post("/api/connect", map[string]any{"host": l.Host, "port": l.Port, "user": l.User, "password": l.Password})
	until(t, "the new background program", 20*time.Second, func() bool {
		x, _ := f.count()
		return state().Version != "0.0.1" && state().State == "ready" && x == 1 && signalNotifier(notifyPing)
	})
	post("/api/notify", map[string]any{"on": false})
	until(t, "the background program ends", 5*time.Second, func() bool { x, _ := f.count(); return x == 0 && !signalNotifier(notifyPing) })
	if a := autostart(); strings.Contains(a, "ServerPanel") {
		t.Error("autostart is still there: ", a)
	}
	b, _ = os.ReadFile(filepath.Join(dir, "ServerPanel", "notify.json"))
	if bytes.Contains(b, []byte("secret")) {
		t.Error("the password is still stored")
	}
}
