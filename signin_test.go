package main

import (
	"crypto/ed25519"
	"crypto/rand"
	"errors"
	"net"
	"strings"
	"testing"
	"time"

	"golang.org/x/crypto/ssh"
)

// Run with: go test -run SignIn . (set GOPATH as build.sh does)
func TestSignInErrors(t *testing.T) {
	t.Setenv("XDG_CONFIG_HOME", t.TempDir())
	serve := func(greeting string, hold time.Duration) int {
		ln, err := net.Listen("tcp", "127.0.0.1:0")
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { ln.Close() })
		go func() {
			for {
				c, err := ln.Accept()
				if err != nil {
					return
				}
				c.Write([]byte(greeting))
				time.Sleep(hold)
				c.Close()
			}
		}()
		return ln.Addr().(*net.TCPAddr).Port
	}
	closed := func() int {
		ln, _ := net.Listen("tcp", "127.0.0.1:0")
		defer ln.Close()
		return ln.Addr().(*net.TCPAddr).Port
	}()
	for _, c := range []struct {
		name, host, password string
		port                 int
		code, text           string
	}{
		{"blocked after failures", "127.0.0.1", "x", serve("Not allowed at this time\r\n", 0), "blocked", "failed sign-ins"},
		{"closed without a word", "127.0.0.1", "x", serve("", 0), "blocked", "closed the connection"},
		{"another service", "127.0.0.1", "x", serve("HTTP/1.1 400 Bad Request\r\n\r\n", 0), "ssh", "not SSH"},
		{"silent, like Minecraft", "127.0.0.1", "x", serve("", 15*time.Second), "ssh", "not SSH"},
		{"dropped after the greeting", "127.0.0.1", "x", serve("SSH-2.0-Test\r\n", 0), "ssh", "ended the connection"},
		{"nothing on the port", "127.0.0.1", "x", closed, "network", "nothing accepts"},
		{"unknown name", "no-such-host.invalid", "x", 22, "network", "not found"},
		{"no password", "127.0.0.1", "", closed, "auth", "Type the password"},
	} {
		c := c
		t.Run(c.name, func(t *testing.T) {
			t.Parallel()
			_, err := Connect(Login{Host: c.host, Port: c.port, User: "player", Password: c.password}, "", nil)
			var ue *UserError
			if !errors.As(err, &ue) || ue.Code != c.code || !strings.Contains(ue.Msg, c.text) {
				t.Fatalf("got %#v", err)
			}
		})
	}
}

// Tailscale SSH sends a link and says nothing more until it is opened.
func TestSignInApproval(t *testing.T) {
	t.Setenv("XDG_CONFIG_HOME", t.TempDir())
	_, key, _ := ed25519.GenerateKey(rand.Reader)
	signer, _ := ssh.NewSignerFromKey(key)
	hung := make(chan bool, 1)
	cfg := &ssh.ServerConfig{
		NoClientAuth:   true,
		BannerCallback: func(ssh.ConnMetadata) string { return "# To authenticate, visit: https://login.tailscale.com/a/test\n" },
		NoClientAuthCallback: func(ssh.ConnMetadata) (*ssh.Permissions, error) {
			time.Sleep(2 * time.Second)
			return nil, nil
		},
	}
	cfg.AddHostKey(signer)
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	go func() {
		c, err := ln.Accept()
		if err != nil {
			return
		}
		_, _, _, err = ssh.NewServerConn(c, cfg)
		hung <- err == nil
	}()
	began := time.Now()
	_, err = Connect(Login{Host: "127.0.0.1", Port: ln.Addr().(*net.TCPAddr).Port, User: "player", Password: "x"}, fingerprint(signer.PublicKey()), nil)
	var ue *UserError
	if !errors.As(err, &ue) || ue.Code != "approval" || !strings.Contains(ue.Detail, "login.tailscale.com/a/test") || time.Since(began) > time.Second {
		t.Fatalf("got %#v after %v", err, time.Since(began))
	}
	if !<-hung {
		t.Fatal("the connection did not stay open for the approval")
	}
}
