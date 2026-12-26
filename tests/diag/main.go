// Temporary: why does an answer to a POST sometimes get lost on Windows?
package main

import (
	"fmt"
	"io"
	"net"
	"net/http"
	"os/exec"
	"time"
)

func main() {
	ln, _ := net.Listen("tcp", "127.0.0.1:8098")
	h := func(read, start bool, wait time.Duration) http.HandlerFunc {
		return func(w http.ResponseWriter, r *http.Request) {
			if read {
				io.Copy(io.Discard, r.Body)
			}
			if start {
				exec.Command("cmd", "/c", "exit").Run()
			}
			time.Sleep(wait)
			fmt.Fprint(w, `{"a":1}`)
		}
	}
	http.HandleFunc("/unread", h(false, false, 5*time.Millisecond))
	http.HandleFunc("/read", h(true, false, 5*time.Millisecond))
	http.HandleFunc("/unread0", h(false, false, 0))
	http.HandleFunc("/start", h(false, true, 0))
	http.Serve(ln, nil)
}
