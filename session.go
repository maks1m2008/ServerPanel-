package main

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	_ "embed"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/pkg/sftp"
	"golang.org/x/crypto/ssh"
)

//go:embed remote/agent.py
var agentSrc []byte

//go:embed remote/idle.py
var idleSrc string

//go:embed remote/start.sh
var startSrc string

type Login struct {
	Host     string `json:"host"`
	Port     int    `json:"port"`
	User     string `json:"user"`
	Password string `json:"password,omitempty"`
}

// UserError is shown to the person as it is.
type UserError struct {
	Code, Msg, Detail string
}

func (e *UserError) Error() string { return e.Msg }

// Session is one SSH connection with the helper program running on the server.
type Session struct {
	client *ssh.Client
	sftp   *sftp.Client
	agent  *ssh.Session
	stdin  io.WriteCloser
	Info   map[string]any

	mu     sync.Mutex
	nextID int
	wait   map[int]chan reply
	events func(json.RawMessage)
	Done   chan struct{}
	once   sync.Once
	maps   mapCache
}

type reply struct {
	ID     *int            `json:"id"`
	Result json.RawMessage `json:"result"`
	Error  *string         `json:"error"`
}

func configDir() string {
	d, err := os.UserConfigDir()
	if err != nil {
		d = os.TempDir()
	}
	d = filepath.Join(d, "ServerPanel")
	os.MkdirAll(d, 0o700)
	return d
}

func readConf(name string, v any) {
	if b, err := os.ReadFile(filepath.Join(configDir(), name)); err == nil {
		json.Unmarshal(b, v)
	}
}

func writeConf(name string, v any) error {
	b, _ := json.MarshalIndent(v, "", " ")
	return os.WriteFile(filepath.Join(configDir(), name), b, 0o600)
}

func fingerprint(k ssh.PublicKey) string {
	s := sha256.Sum256(k.Marshal())
	return "SHA256:" + base64.RawStdEncoding.EncodeToString(s[:])
}

// greetedConn hands the bytes already read from the connection back to the SSH library.
type greetedConn struct {
	net.Conn
	r io.Reader
}

func (c greetedConn) Read(p []byte) (int, error) { return c.r.Read(p) }

// readGreeting waits for the "SSH-2.0-..." line that an SSH server sends first. It must run before
// we send anything: a server that refuses us says why and hangs up, and Windows and Linux both
// throw that text away if our own data arrives at the closed connection.
func readGreeting(conn net.Conn) (net.Conn, *UserError) {
	conn.SetReadDeadline(time.Now().Add(10 * time.Second))
	var got, line []byte
	b := make([]byte, 1) // one at a time, the greeting is short
	for len(got) < 2048 {
		_, err := conn.Read(b)
		if err != nil {
			return nil, greetingError(string(got), err)
		}
		got = append(got, b[0])
		if b[0] != '\n' {
			line = append(line, b[0])
			continue
		}
		if strings.HasPrefix(string(line), "SSH-") {
			return greetedConn{conn, io.MultiReader(bytes.NewReader(got), conn)}, nil
		}
		line = line[:0]
	}
	return nil, greetingError(string(got), errors.New("no SSH greeting"))
}

func greetingError(got string, err error) *UserError {
	detail := err.Error()
	if got = strings.TrimSpace(got); got != "" {
		detail = fmt.Sprintf("The server said: %.200q", got)
	}
	var ne net.Error
	timeout := errors.As(err, &ne) && ne.Timeout()
	switch {
	case strings.Contains(got, "Not allowed at this time"), strings.Contains(got, "Exceeded MaxStartups"):
		// OpenSSH 9.8 and newer block an address for a while after several failed sign-ins.
		return &UserError{"blocked", "The server is refusing connections from this " + device + " for now. This usually happens after several failed sign-ins. Wait a minute, check the username and password, then try again. After many failed sign-ins the wait can be up to 10 minutes.", detail}
	case got == "" && !timeout:
		return &UserError{"blocked", "The server closed the connection before sign-in. It may be blocking this " + device + " for a while after failed sign-ins. Wait a minute and try again. If that does not help, check that this is the SSH port (usually 22).", detail}
	}
	return &UserError{"ssh", "Something answers at this address, but it is not SSH. Check the port: SSH is usually 22, and 25565 is Minecraft.", detail}
}

// dialError tells apart the ways of not reaching the server at all.
func dialError(host string, port int, err error) *UserError {
	msg := "Can't reach " + host + ". Check the address, and that the laptop and Tailscale are on."
	var dns *net.DNSError
	var no syscall.Errno
	if errors.As(err, &dns) {
		msg = "The address " + host + " was not found. Check it for typing mistakes, and that Tailscale is on."
	} else if errors.As(err, &no) && (no == syscall.ECONNREFUSED || no == 10061) { // 10061: the same on Windows
		msg = fmt.Sprintf("%s answers, but nothing accepts connections on port %d. Check the port (SSH is usually 22), and that SSH is running on the laptop.", host, port)
	}
	return &UserError{"network", msg, err.Error()}
}

// signInError explains a failure after the server has greeted us as an SSH server.
func signInError(user string, err error) *UserError {
	t := err.Error()
	var ne net.Error
	switch {
	case strings.Contains(t, "unable to authenticate") && !strings.Contains(t, "password") && !strings.Contains(t, "keyboard-interactive"):
		return &UserError{"auth", "The server does not accept passwords for sign-in. Turn on PasswordAuthentication in its SSH settings.", t}
	case strings.Contains(t, "unable to authenticate"), strings.Contains(t, "Too many authentication failures"):
		return &UserError{"auth", fmt.Sprintf("Wrong username or password for \"%s\". The server does not say which one. In the laptop's terminal, the username is the part before the @.", user), t}
	case errors.As(err, &ne) && ne.Timeout():
		return &UserError{"ssh", "The server started the sign-in but did not finish it in time. Try again.", t}
	}
	return &UserError{"ssh", "The server ended the connection during sign-in. The reason is under Details.", t}
}

// retryable is true for errors that can pass by themselves, so reconnecting keeps trying.
func (e *UserError) retryable() bool {
	return e.Code == "network" || e.Code == "ssh" || e.Code == "blocked"
}

// dial opens the SSH connection. trust is the fingerprint the person has just accepted.
func dial(l Login, trust string) (*ssh.Client, error) {
	if l.Password == "" { // a sign-in without one always fails, and counts towards a block
		return nil, &UserError{"auth", "Type the password. A saved password is used only with the address, port and username it was saved for.", ""}
	}
	addr := net.JoinHostPort(l.Host, strconv.Itoa(l.Port))
	hosts := map[string]string{}
	readConf("known_hosts.json", &hosts)

	var keyErr *UserError
	step := "agreeing on encryption"
	var said string                  // what the server wrote before the sign-in was over
	approval := make(chan string, 1) // Tailscale SSH waits until this message's link is opened
	cfg := &ssh.ClientConfig{
		User:    l.User,
		Timeout: 10 * time.Second,
		Auth: []ssh.AuthMethod{
			ssh.PasswordCallback(func() (string, error) { step = "checking the password"; return l.Password, nil }),
			ssh.KeyboardInteractive(func(_, _ string, q []string, echo []bool) ([]string, error) {
				a := make([]string, len(q))
				for i := range q {
					if !echo[i] {
						a[i] = l.Password
					}
				}
				return a, nil
			}),
		},
		BannerCallback: func(m string) error {
			said += m
			if strings.Contains(m, "https://login.tailscale.com/") {
				select {
				case approval <- strings.TrimSpace(m):
				default:
				}
			}
			return nil
		},
		HostKeyCallback: func(_ string, _ net.Addr, k ssh.PublicKey) error {
			step = "asking how to sign in"
			fp := fingerprint(k)
			known, ok := hosts[addr]
			if ok && known == fp {
				return nil
			}
			if trust == fp { // saved now, so a mistyped password does not bring the question back
				hosts[addr] = fp
				writeConf("known_hosts.json", hosts)
				return nil
			}
			if ok {
				keyErr = &UserError{"key_changed", "The server's identity has changed since last time. If you reinstalled it, this is expected. If not, do not continue.", fp}
			} else {
				keyErr = &UserError{"key_new", "First connection to this server. Check that this is really your laptop.", fp}
			}
			return keyErr
		},
	}
	// The key type must stay the same between connections, or the fingerprint would seem to change.
	cfg.HostKeyAlgorithms = []string{ssh.KeyAlgoED25519, ssh.KeyAlgoECDSA256, ssh.KeyAlgoECDSA384,
		ssh.KeyAlgoECDSA521, ssh.KeyAlgoRSASHA512, ssh.KeyAlgoRSASHA256}

	conn, err := net.DialTimeout("tcp", addr, 10*time.Second)
	if err != nil {
		return nil, dialError(l.Host, l.Port, err)
	}
	greeted, ue := readGreeting(conn)
	if ue != nil {
		conn.Close()
		return nil, ue
	}
	conn.SetDeadline(time.Now().Add(30 * time.Second))
	var c ssh.Conn
	var chans <-chan ssh.NewChannel
	var reqs <-chan *ssh.Request
	over := make(chan struct{})
	go func() {
		c, chans, reqs, err = ssh.NewClientConn(greeted, addr, cfg)
		close(over)
	}()
	select {
	case <-over:
	case m := <-approval:
		// The connection stays open meanwhile, or the approval would have nothing to approve.
		conn.SetDeadline(time.Now().Add(5 * time.Minute))
		go func() { <-over; conn.Close() }()
		return nil, &UserError{"approval", "Tailscale SSH on the laptop answers the sign-in and waits for your approval in a browser. Open the link, approve, then connect again. It asks again after some hours. To stop that, change \"check\" to \"accept\" in the ssh part of your Tailscale access rules.", m}
	}
	if err != nil {
		conn.Close()
		if keyErr != nil {
			return nil, keyErr
		}
		ue := signInError(l.User, err)
		ue.Detail += "\nStopped while " + step + "."
		if said = strings.TrimSpace(said); said != "" {
			ue.Detail += fmt.Sprintf("\nThe server said: %.600s", said)
		}
		return nil, ue
	}
	conn.SetDeadline(time.Time{})
	return ssh.NewClient(c, chans, reqs), nil
}

const runAgent = `exec env LANG=C.UTF-8 PYTHONUTF8=1 python3 -u -c 'import sys,base64;exec(compile(base64.b64decode(sys.stdin.readline()),"agent","exec"))'`

// Connect opens a connection with the helper running at its other end.
func Connect(l Login, trust string, events func(json.RawMessage)) (*Session, error) {
	c, err := dial(l, trust)
	if err != nil {
		return nil, err
	}
	s := &Session{client: c, wait: map[int]chan reply{}, events: events, Done: make(chan struct{})}
	if err := s.startAgent(); err != nil {
		s.Close()
		return nil, err
	}
	if s.sftp, err = sftp.NewClient(s.client, sftp.MaxConcurrentRequestsPerFile(32)); err != nil {
		s.Close()
		return nil, &UserError{"sftp", "File access (SFTP) is turned off on the server.", err.Error()}
	}
	go s.keepAlive()
	go func() { s.client.Wait(); s.Close() }()
	return s, nil
}

func (s *Session) startAgent() error {
	a, err := s.client.NewSession()
	if err != nil {
		return err
	}
	s.agent = a
	s.stdin, _ = a.StdinPipe()
	out, _ := a.StdoutPipe()
	var errBuf tail
	a.Stderr = &errBuf
	if err := a.Start(runAgent); err != nil {
		return err
	}
	fmt.Fprintln(s.stdin, base64.StdEncoding.EncodeToString(agentSrc))
	go s.read(out)
	r, err := s.Call("init", map[string]any{"idle": idleSrc, "start": startSrc, "agent": string(agentSrc)}, 20*time.Second)
	if err != nil {
		return &UserError{"agent", "Connected, but the helper did not start. The server needs python3.", err.Error() + "\n" + errBuf.String()}
	}
	return json.Unmarshal(r, &s.Info)
}

type tail struct {
	mu sync.Mutex
	b  []byte
}

func (t *tail) Write(p []byte) (int, error) {
	t.mu.Lock()
	defer t.mu.Unlock()
	t.b = append(t.b, p...)
	if len(t.b) > 4000 {
		t.b = t.b[len(t.b)-4000:]
	}
	if os.Getenv("MCPANEL_DEBUG") != "" {
		os.Stderr.Write(p)
	}
	return len(p), nil
}
func (t *tail) String() string { t.mu.Lock(); defer t.mu.Unlock(); return string(t.b) }

func (s *Session) read(out io.Reader) {
	r := bufio.NewReaderSize(out, 1<<20)
	for {
		line, err := r.ReadBytes('\n')
		if err != nil {
			s.Close()
			return
		}
		var ev struct {
			Event string `json:"event"`
		}
		if json.Unmarshal(line, &ev) != nil {
			continue
		}
		if ev.Event != "" {
			s.events(json.RawMessage(line))
			continue
		}
		var m reply
		if json.Unmarshal(line, &m) != nil {
			continue
		}
		if m.ID == nil {
			continue
		}
		s.mu.Lock()
		ch := s.wait[*m.ID]
		delete(s.wait, *m.ID)
		s.mu.Unlock()
		if ch != nil {
			ch <- m
		}
	}
}

func (s *Session) Call(method string, params any, timeout time.Duration) (json.RawMessage, error) {
	ch := make(chan reply, 1)
	s.mu.Lock()
	s.nextID++
	id := s.nextID
	s.wait[id] = ch
	b, err := json.Marshal(map[string]any{"id": id, "method": method, "params": params})
	if err == nil {
		_, err = s.stdin.Write(append(b, '\n'))
	}
	s.mu.Unlock()
	if err != nil {
		return nil, errors.New("The connection to the server was lost")
	}
	select {
	case m := <-ch:
		if m.Error != nil {
			return nil, errors.New(*m.Error)
		}
		return m.Result, nil
	case <-s.Done:
		return nil, errors.New("The connection to the server was lost")
	case <-time.After(timeout):
		s.mu.Lock()
		delete(s.wait, id)
		s.mu.Unlock()
		return nil, errors.New("The server did not answer in time")
	}
}

func (s *Session) keepAlive() {
	for {
		select {
		case <-s.Done:
			return
		case <-time.After(10 * time.Second):
		}
		ok := make(chan bool, 1)
		go func() { _, _, err := s.client.SendRequest("keepalive@openssh.com", true, nil); ok <- err == nil }()
		select {
		case good := <-ok:
			if !good {
				s.Close()
			}
		case <-time.After(15 * time.Second):
			s.Close()
		}
	}
}

// check closes the connection if the server does not answer soon, so that reconnecting can begin.
// A phone that slept usually comes back with a dead one.
func (s *Session) check(wait time.Duration) {
	ok := make(chan bool, 1)
	go func() { _, _, err := s.client.SendRequest("keepalive@openssh.com", true, nil); ok <- err == nil }()
	select {
	case good := <-ok:
		if good {
			return
		}
	case <-time.After(wait):
	}
	s.Close()
}

func (s *Session) Close() {
	s.once.Do(func() {
		close(s.Done)
		s.client.Close()
	})
}

func quote(p string) string { return "'" + strings.ReplaceAll(p, "'", `'\''`) + "'" }
