// Server Panel: controls Minecraft servers on a Linux machine over SSH.
// The interface is a local page, reachable only from this computer with a one-time token.

//go:debug httpmuxgo121=0
package main

import (
	"crypto/rand"
	"crypto/subtle"
	"embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"io/fs"
	"log"
	"mime"
	"net"
	"net/http"
	"net/url"
	"os"
	"path"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/gorilla/websocket"
	"golang.org/x/crypto/ssh"
)

//go:embed web
var webFS embed.FS

type App struct {
	token, host string

	mu      sync.Mutex
	sess    *Session
	login   *Login
	gen     int // changes on every connect/disconnect, so an old reconnect loop stops
	clients map[*client]bool
	seen    time.Time

	updating    sync.Mutex
	updatedFrom string       // set for one page load after an update
	transfers   atomic.Int32 // uploads and downloads in progress
	noWindow    bool
	game        gameFiles
	quit        chan struct{} // closed when a new version has taken over
	wake        chan struct{} // the phone is in use again: reconnect now
}

type client struct {
	ws *websocket.Conn
	ch chan []byte
}

func (a *App) broadcast(v any) {
	b, ok := v.(json.RawMessage)
	if !ok {
		b, _ = json.Marshal(v)
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	for c := range a.clients {
		select {
		case c.ch <- b:
		default: // a stuck window: drop it, the page reconnects
			delete(a.clients, c)
			c.ws.Close()
		}
	}
}

func (a *App) session() (*Session, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.sess == nil {
		return nil, errors.New("Not connected to the server")
	}
	return a.sess, nil
}

func (a *App) connect(l Login, trust string) (*Session, error) {
	s, err := Connect(l, trust, func(m json.RawMessage) { a.broadcast(m) })
	if err != nil {
		return nil, err
	}
	a.mu.Lock()
	old := a.sess
	a.sess, a.login = s, &l
	a.gen++
	gen := a.gen
	a.mu.Unlock()
	if old != nil {
		old.Close()
	}
	go a.watch(s, gen)
	return s, nil
}

// watch reconnects by itself when the connection drops.
func (a *App) watch(s *Session, gen int) {
	<-s.Done
	a.mu.Lock()
	if a.gen != gen {
		a.mu.Unlock()
		return
	}
	a.sess = nil
	l := *a.login
	a.mu.Unlock()
	a.broadcast(map[string]any{"event": "connection", "state": "lost"})
	for wait := time.Second; ; wait = min(wait*2, 15*time.Second) {
		select {
		case <-time.After(wait):
		case <-a.wake:
			wait = time.Second
		}
		a.mu.Lock()
		stale := a.gen != gen
		a.mu.Unlock()
		if stale {
			return
		}
		n, err := Connect(l, "", func(m json.RawMessage) { a.broadcast(m) })
		var ue *UserError
		if errors.As(err, &ue) && !ue.retryable() {
			a.disconnect()
			a.broadcast(map[string]any{"event": "connection", "state": "closed", "error": ue.Msg})
			return
		}
		if err != nil {
			continue
		}
		a.mu.Lock()
		if a.gen != gen {
			a.mu.Unlock()
			n.Close()
			return
		}
		a.sess = n
		a.gen++
		next := a.gen
		a.mu.Unlock()
		a.broadcast(map[string]any{"event": "connection", "state": "ready"})
		go a.watch(n, next)
		return
	}
}

func (a *App) disconnect() {
	a.mu.Lock()
	s := a.sess
	a.sess, a.login = nil, nil
	a.gen++
	a.mu.Unlock()
	if s != nil {
		s.Close()
	}
}

// ---------- HTTP ----------

func fail(w http.ResponseWriter, code int, err error) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	m := map[string]string{"error": err.Error()}
	var ue *UserError
	if errors.As(err, &ue) {
		m["code"], m["detail"] = ue.Code, ue.Detail
	}
	json.NewEncoder(w).Encode(m)
}

func reply200(w http.ResponseWriter, v any) {
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(v)
}

// drain reads a request body nobody needs. On Windows, answering a client that closes the connection
// afterwards can otherwise reset it, and the answer is lost.
func drain(r *http.Request) { io.Copy(io.Discard, io.LimitReader(r.Body, 1<<16)) }

func (a *App) guard(next http.Handler) http.Handler {
	ok := func(t string) bool { return subtle.ConstantTimeCompare([]byte(t), []byte(a.token)) == 1 }
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Host != a.host { // stops other websites from reaching us through DNS tricks
			http.Error(w, "forbidden", 403)
			return
		}
		h := w.Header()
		h.Set("X-Content-Type-Options", "nosniff")
		h.Set("Referrer-Policy", "no-referrer")
		h.Set("Cache-Control", "no-store")
		h.Set("Content-Security-Policy", "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self' ws://"+a.host+"; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
		if t := r.URL.Query().Get("t"); r.URL.Path == "/" && t != "" {
			if !ok(t) {
				http.Error(w, "forbidden", 403)
				return
			}
			http.SetCookie(w, &http.Cookie{Name: "panel", Value: a.token, Path: "/", HttpOnly: true, SameSite: http.SameSiteStrictMode})
			http.Redirect(w, r, "/", http.StatusSeeOther)
			return
		}
		c, err := r.Cookie("panel")
		if err != nil || !ok(c.Value) {
			http.Error(w, "Open the app again to get here.", 403)
			return
		}
		if o := r.Header.Get("Origin"); o != "" && o != "http://"+a.host {
			http.Error(w, "forbidden", 403)
			return
		}
		a.mu.Lock()
		a.seen = time.Now()
		a.mu.Unlock()
		next.ServeHTTP(w, r)
	})
}

var upgrader = websocket.Upgrader{ReadBufferSize: 4096, WriteBufferSize: 32768}

func (a *App) routes() http.Handler {
	mux := http.NewServeMux()
	mime.AddExtensionType(".js", "text/javascript")
	mime.AddExtensionType(".woff2", "font/woff2")
	mime.AddExtensionType(".svg", "image/svg+xml")
	mime.AddExtensionType(".css", "text/css")
	sub, _ := fs.Sub(webFS, "web")
	mux.Handle("GET /", http.FileServer(http.FS(sub)))

	mux.HandleFunc("GET /api/state", func(w http.ResponseWriter, r *http.Request) {
		out := map[string]any{"saved": loadSaved(), "canRemember": canProtect, "canNotify": canNotify}
		a.mu.Lock()
		if a.sess != nil {
			out["info"] = a.sess.Info
			out["host"] = a.login.Host
		}
		out["reconnecting"] = a.sess == nil && a.login != nil
		a.mu.Unlock()
		reply200(w, out)
	})

	mux.HandleFunc("POST /api/connect", func(w http.ResponseWriter, r *http.Request) {
		var q struct {
			Login
			Trust    string `json:"trust"`
			Remember bool   `json:"remember"`
			UseSaved bool   `json:"useSaved"`
		}
		if json.NewDecoder(io.LimitReader(r.Body, 1<<16)).Decode(&q) != nil {
			fail(w, 400, errors.New("Bad request"))
			return
		}
		q.Host = strings.TrimSpace(q.Host)
		if q.UseSaved && q.Password == "" {
			q.Password = savedPassword(q.Login)
		}
		s, err := a.connect(q.Login, q.Trust)
		if err != nil {
			fail(w, 502, err)
			return
		}
		saveLogin(q.Login, q.Remember)
		notifyLogin(q.Login)
		reply200(w, map[string]any{"info": s.Info, "host": q.Host})
	})

	mux.HandleFunc("POST /api/disconnect", func(w http.ResponseWriter, r *http.Request) {
		drain(r)
		a.disconnect()
		reply200(w, true)
	})

	mux.HandleFunc("POST /api/wake", func(w http.ResponseWriter, r *http.Request) {
		drain(r)
		if s, err := a.session(); err == nil {
			go s.check(4 * time.Second)
		} else {
			select {
			case a.wake <- struct{}{}:
			default: // nothing is waiting to reconnect
			}
		}
		reply200(w, true)
	})

	mux.HandleFunc("POST /api/call", func(w http.ResponseWriter, r *http.Request) {
		var q struct {
			Method string         `json:"method"`
			Params map[string]any `json:"params"`
		}
		if json.NewDecoder(io.LimitReader(r.Body, 4<<20)).Decode(&q) != nil {
			fail(w, 400, errors.New("Bad request"))
			return
		}
		s, err := a.session()
		if err != nil {
			fail(w, 503, err)
			return
		}
		res, err := s.Call(q.Method, q.Params, 3*time.Minute)
		if err != nil {
			fail(w, 422, err)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Write(res)
	})

	a.updateRoutes(mux)
	a.iconRoutes(mux)
	a.notifyRoutes(mux)
	mux.HandleFunc("POST /api/upload", a.upload)
	mux.HandleFunc("GET /api/download", a.download)
	mux.HandleFunc("GET /api/map", a.serveMap)
	mux.HandleFunc("GET /api/events", a.eventsWS)
	mux.HandleFunc("GET /api/terminal", a.terminal)
	return a.guard(mux)
}

// upload streams the body to a temporary file on the server and returns its path.
func (a *App) upload(w http.ResponseWriter, r *http.Request) {
	a.transfers.Add(1)
	defer a.transfers.Add(-1)
	s, err := a.session()
	if err != nil {
		fail(w, 503, err)
		return
	}
	id := make([]byte, 8)
	rand.Read(id)
	tmp := path.Join(s.Info["tmp"].(string), hex.EncodeToString(id)+".upload")
	f, err := s.sftp.Create(tmp)
	if err != nil {
		fail(w, 500, err)
		return
	}
	n, err := f.ReadFrom(r.Body)
	if e := f.Close(); err == nil {
		err = e
	}
	if err == nil && r.ContentLength >= 0 && n != r.ContentLength {
		err = errors.New("The upload was interrupted")
	}
	if err != nil {
		s.sftp.Remove(tmp)
		fail(w, 500, fmt.Errorf("Upload failed: %w", err))
		return
	}
	reply200(w, map[string]string{"tmp": tmp})
}

const zipScript = `import sys,os,zipfile
src=sys.argv[1]
base=os.path.dirname(src)
with zipfile.ZipFile(sys.stdout.buffer,"w",zipfile.ZIP_DEFLATED,compresslevel=3,strict_timestamps=False) as z:
    for r,ds,fs in os.walk(src):
        for n in fs:
            p=os.path.join(r,n)
            if n=="session.lock" or not os.path.isfile(p): continue
            try: open(p,"rb").close()
            except OSError: continue
            z.write(p,os.path.relpath(p,base))
        if not fs and not ds: z.write(r,os.path.relpath(r,base))
`

func (a *App) download(w http.ResponseWriter, r *http.Request) {
	a.transfers.Add(1)
	defer a.transfers.Add(-1)
	s, err := a.session()
	if err != nil {
		fail(w, 503, err)
		return
	}
	p := path.Clean(r.URL.Query().Get("path"))
	st, err := s.sftp.Stat(p)
	if err != nil {
		http.Error(w, "This file can't be read: "+err.Error(), 404)
		return
	}
	name := path.Base(p)
	if st.IsDir() {
		name += ".zip"
	}
	w.Header().Set("Content-Disposition", "attachment; filename*=UTF-8''"+url.PathEscape(name))
	w.Header().Set("Content-Type", "application/octet-stream")
	if !st.IsDir() {
		f, err := s.sftp.Open(p)
		if err != nil {
			w.Header().Del("Content-Disposition")
			http.Error(w, "This file can't be read: "+err.Error(), 403)
			return
		}
		defer f.Close()
		w.Header().Set("Content-Length", fmt.Sprint(st.Size()))
		io.Copy(w, io.LimitReader(f, st.Size()))
		return
	}
	ss, err := s.client.NewSession()
	if err != nil {
		fail(w, 500, err)
		return
	}
	defer ss.Close()
	ss.Stdout = w
	if err := ss.Run("python3 -c " + quote(zipScript) + " " + quote(p)); err != nil {
		panic(http.ErrAbortHandler) // the browser shows a failed download, not a broken zip
	}
}

func (a *App) eventsWS(w http.ResponseWriter, r *http.Request) {
	ws, err := upgrader.Upgrade(w, r, nil)
	if err != nil {
		return
	}
	c := &client{ws, make(chan []byte, 1024)}
	a.mu.Lock()
	a.clients[c] = true
	a.mu.Unlock()
	gone := make(chan struct{})
	go func() {
		defer close(gone)
		for {
			if _, _, err := ws.ReadMessage(); err != nil {
				return
			}
		}
	}()
	defer func() {
		a.mu.Lock()
		delete(a.clients, c)
		a.seen = time.Now()
		a.mu.Unlock()
		ws.Close()
	}()
	for {
		select {
		case b := <-c.ch:
			ws.SetWriteDeadline(time.Now().Add(10 * time.Second))
			if ws.WriteMessage(websocket.TextMessage, b) != nil {
				return
			}
		case <-gone:
			return
		}
	}
}

// terminal connects the page to a normal login shell. Binary = keys, text = window size.
func (a *App) terminal(w http.ResponseWriter, r *http.Request) {
	s, err := a.session()
	if err != nil {
		fail(w, 503, err)
		return
	}
	ws, err := upgrader.Upgrade(w, r, nil)
	if err != nil {
		return
	}
	defer ws.Close()
	ss, err := s.client.NewSession()
	if err != nil {
		return
	}
	defer ss.Close()
	in, _ := ss.StdinPipe()
	out, _ := ss.StdoutPipe()
	if ss.RequestPty("xterm-256color", 30, 100, ssh.TerminalModes{}) != nil || ss.Shell() != nil {
		return
	}
	go func() {
		buf := make([]byte, 32768)
		for {
			n, err := out.Read(buf)
			if n > 0 && ws.WriteMessage(websocket.BinaryMessage, buf[:n]) != nil {
				break
			}
			if err != nil {
				break
			}
		}
		ws.Close()
	}()
	for {
		t, b, err := ws.ReadMessage()
		if err != nil {
			return
		}
		if t == websocket.TextMessage {
			var z struct{ Cols, Rows int }
			if json.Unmarshal(b, &z) == nil && z.Cols > 0 && z.Rows > 0 {
				ss.WindowChange(z.Rows, z.Cols)
			}
		} else if _, err := in.Write(b); err != nil {
			return
		}
	}
}

// ---------- saved login ----------

type saved struct {
	Host   string `json:"host"`
	Port   int    `json:"port"`
	User   string `json:"user"`
	Secret []byte `json:"secret,omitempty"` // encrypted for this Windows account
}

func loadSaved() map[string]any {
	var s saved
	readConf("login.json", &s)
	return map[string]any{"host": s.Host, "port": s.Port, "user": s.User, "hasPassword": len(s.Secret) > 0}
}

func savedPassword(l Login) string {
	var s saved
	readConf("login.json", &s)
	if s.Host != l.Host || s.Port != l.Port || s.User != l.User || len(s.Secret) == 0 {
		return ""
	}
	b, err := unprotect(s.Secret)
	if err != nil {
		return ""
	}
	return string(b)
}

func saveLogin(l Login, remember bool) {
	s := saved{Host: l.Host, Port: l.Port, User: l.User}
	if remember && canProtect {
		if b, err := protect([]byte(l.Password)); err == nil {
			s.Secret = b
		}
	}
	writeConf("login.json", s)
}

func newApp(addr string) (*App, net.Listener, error) {
	t := make([]byte, 24)
	rand.Read(t)
	ln, err := net.Listen("tcp", addr)
	if err != nil {
		return nil, nil, err
	}
	return &App{token: hex.EncodeToString(t), host: ln.Addr().String(), clients: map[*client]bool{}, seen: time.Now(), quit: make(chan struct{}), wake: make(chan struct{})}, ln, nil
}

func (a *App) address() string { return "http://" + a.host + "/?t=" + a.token }

func main() {
	addr := flag.String("listen", "127.0.0.1:0", "address for the interface")
	noWindow := flag.Bool("no-window", false, "print the address instead of opening a window")
	takeover := flag.Bool("takeover", false, "used by an update: continue in the window of the old version")
	background := flag.Bool("background", false, "only show notifications, without a window")
	page := flag.String("page", "", "the page to open first, such as #/s/lobby")
	flag.Parse()
	if *background {
		runNotifier()
		return
	}

	a, ln, err := newApp(*addr)
	if err != nil {
		log.Fatal(err)
	}
	a.noWindow = *noWindow
	if *takeover {
		a.takeOver(os.Stdin)
	}
	go http.Serve(ln, a.routes())
	u := a.address()
	if *noWindow || *takeover {
		fmt.Println(u)
	}
	go ensureNotifier()
	go removeOld()
	if *noWindow {
		<-a.quit
		a.disconnect()
		return
	}
	closed, opened := make(chan bool, 1), false
	open := func() { openWindow(u + *page); closed <- true } // may also return at once, or never, depending on the browser
	var late <-chan time.Time
	if *takeover { // the old version's window comes here by itself
		late = time.After(20 * time.Second)
	} else {
		go open()
	}
	gone := false
	for { // quit when the window has been away for a while
		select {
		case <-a.quit:
			a.disconnect()
			return
		case gone = <-closed:
		case <-late:
			if !opened {
				go open()
			}
		case <-time.After(time.Second):
		}
		a.mu.Lock()
		opened = opened || len(a.clients) > 0
		idle := len(a.clients) == 0 && time.Since(a.seen) > 10*time.Second && (opened || gone)
		a.mu.Unlock()
		if idle {
			a.disconnect()
			return
		}
	}
}
