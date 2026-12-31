package main

import (
	"bufio"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

// Set by build.sh. Without a version and a repository the app never looks for updates.
var (
	version    string // "1.2.0"
	updateRepo string // "owner/name" on GitHub
	updateAPI  = "https://api.github.com"
	updateSite = "https://github.com"
)

const maxUpdateSize = 200 << 20

type release struct {
	Version string `json:"version"`
	Notes   string `json:"notes"`
	Page    string `json:"page"`
	Size    int64  `json:"size"`
	url     string
	sha256  string
}

var updateHTTP = &http.Client{
	CheckRedirect: func(r *http.Request, via []*http.Request) error {
		if len(via) > 5 || (via[0].URL.Scheme == "https" && r.URL.Scheme != "https") {
			return errors.New("unexpected redirect")
		}
		return nil
	},
}

func parseVersion(s string) (v [3]int, ok bool) {
	p := strings.Split(strings.TrimPrefix(s, "v"), ".")
	if len(p) != 3 {
		return v, false
	}
	for i := range p {
		n, err := strconv.Atoi(p[i])
		if err != nil || n < 0 {
			return v, false
		}
		v[i] = n
	}
	return v, true
}

func newer(a, b string) bool {
	x, ok1 := parseVersion(a)
	y, ok2 := parseVersion(b)
	if !ok1 || !ok2 {
		return false
	}
	for i := range x {
		if x[i] != y[i] {
			return x[i] > y[i]
		}
	}
	return false
}

func updateGet(ctx context.Context, url string) (*http.Response, error) {
	r, err := http.NewRequestWithContext(ctx, "GET", url, nil)
	if err != nil {
		return nil, err
	}
	r.Header.Set("User-Agent", "ServerPanel")
	res, err := updateHTTP.Do(r)
	if err != nil {
		return nil, err
	}
	if res.StatusCode != 200 {
		res.Body.Close()
		return nil, fmt.Errorf("GitHub answered %s", res.Status)
	}
	return res, nil
}

// findUpdate returns the newest release, or nil if this version is the newest.
func findUpdate(ctx context.Context) (*release, error) {
	if version == "" || updateRepo == "" {
		return nil, nil
	}
	ctx, cancel := context.WithTimeout(ctx, 20*time.Second)
	defer cancel()
	res, err := updateGet(ctx, updateAPI+"/repos/"+updateRepo+"/releases/latest")
	if err != nil {
		return nil, err
	}
	defer res.Body.Close()
	var g struct {
		Tag    string `json:"tag_name"`
		Body   string `json:"body"`
		Assets []struct {
			Name   string `json:"name"`
			URL    string `json:"browser_download_url"`
			Digest string `json:"digest"`
			Size   int64  `json:"size"`
		} `json:"assets"`
	}
	if err := json.NewDecoder(io.LimitReader(res.Body, 4<<20)).Decode(&g); err != nil {
		return nil, err
	}
	if !newer(g.Tag, version) {
		return nil, nil
	}
	owner, _, _ := strings.Cut(updateRepo, "/") // the repository may be renamed, but it stays with its owner
	for _, a := range g.Assets {
		if a.Name != updateAsset {
			continue
		}
		sum, ok := strings.CutPrefix(a.Digest, "sha256:")
		if !ok || len(sum) != 64 || a.Size <= 0 || a.Size > maxUpdateSize || !strings.HasPrefix(strings.ToLower(a.URL), strings.ToLower(updateSite+"/"+owner+"/")) || !strings.Contains(a.URL, "/releases/download/") {
			return nil, errors.New("the release on GitHub is not usable")
		}
		repo, _, _ := strings.Cut(a.URL, "/releases/")
		return &release{strings.TrimPrefix(g.Tag, "v"), g.Body, repo + "/releases/tag/" + g.Tag, a.Size, a.URL, sum}, nil
	}
	return nil, errors.New("the release on GitHub has no " + updateAsset)
}

// fetchUpdate downloads the release to dst and checks it against the checksum GitHub publishes.
func fetchUpdate(ctx context.Context, rel *release, dst string, progress func(float64)) error {
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	stall := time.AfterFunc(30*time.Second, cancel) // gives up only when nothing arrives
	defer stall.Stop()
	res, err := updateGet(ctx, rel.url)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	f, err := os.OpenFile(dst, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o755)
	if err != nil {
		return err
	}
	defer f.Close()
	sum, buf := sha256.New(), make([]byte, 64<<10)
	var n int64
	last := time.Time{}
	for {
		k, err := res.Body.Read(buf)
		stall.Reset(30 * time.Second)
		if n += int64(k); n > rel.Size {
			return errors.New("the download is larger than expected")
		}
		sum.Write(buf[:k])
		if _, err := f.Write(buf[:k]); err != nil {
			return err
		}
		if time.Since(last) > 150*time.Millisecond {
			last = time.Now()
			progress(float64(n) / float64(rel.Size))
		}
		if err == io.EOF {
			break
		}
		if err != nil {
			return err
		}
	}
	if n != rel.Size || hex.EncodeToString(sum.Sum(nil)) != rel.sha256 {
		return errors.New("the downloaded file does not match the one on GitHub")
	}
	if err := f.Sync(); err != nil {
		return err
	}
	return f.Close()
}

func ownPath() (string, error) {
	p, err := os.Executable()
	if err != nil {
		return "", err
	}
	return filepath.EvalSymlinks(p)
}

// handover is what the old version tells the new one through its standard input.
type handover struct {
	From  string `json:"from"`
	Login *Login `json:"login,omitempty"`
}

// update replaces the program with the newest release and starts it. It returns the address of the
// new version's interface; the open window moves there, and this process ends.
func (a *App) update(ctx context.Context) (string, error) {
	if !a.updating.TryLock() {
		return "", errors.New("The update is already running")
	}
	done := false
	defer func() {
		if !done { // after a success this process only waits to end
			a.updating.Unlock()
		}
	}()
	if a.transfers.Load() > 0 {
		return "", errors.New("A file is being uploaded or downloaded. Update when it has finished.")
	}
	if s, err := a.session(); err == nil {
		// The helper on the server knows its tasks only while this connection lasts.
		var st struct{ Jobs []struct{ Title string } }
		if b, err := s.Call("status", map[string]any{}, 15*time.Second); err == nil && json.Unmarshal(b, &st) == nil && len(st.Jobs) > 0 {
			return "", fmt.Errorf("The server is still busy: %s. Update when it has finished.", st.Jobs[0].Title)
		}
	}
	rel, err := findUpdate(ctx)
	if err != nil {
		return "", &UserError{"update", "Can't get the update from GitHub. Check the internet connection and try again.", err.Error()}
	}
	if rel == nil {
		return "", errors.New("This is already the newest version")
	}
	if device == "phone" {
		return a.downloadAPK(ctx, rel)
	}
	exe, err := ownPath()
	if err != nil {
		return "", &UserError{"update", "Can't find the program file to update.", err.Error()}
	}
	fresh := exe + ".new"
	defer os.Remove(fresh)
	if f, err := os.OpenFile(fresh, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o755); err != nil {
		return "", &UserError{"update", "Can't write to the folder the app is in. Move ServerPanel.exe to a folder of yours, such as Documents, and open it from there.", err.Error()}
	} else {
		f.Close()
	}
	err = fetchUpdate(ctx, rel, fresh, func(p float64) {
		a.broadcast(map[string]any{"event": "update", "progress": p})
	})
	if err != nil {
		return "", &UserError{"update", "The download from GitHub failed, so nothing was changed. Try again.", err.Error()}
	}
	if a.transfers.Load() > 0 { // one may have started while the update was downloading
		return "", errors.New("A file is being uploaded or downloaded. Update when it has finished.")
	}

	// Windows lets a running program be renamed, but not overwritten or deleted.
	old := ""
	for i := 0; i < 10 && old == ""; i++ { // an older copy may still be open in another window
		p := exe + ".old" + strconv.Itoa(i)
		if err := os.Remove(p); err == nil || errors.Is(err, os.ErrNotExist) {
			old = p
		}
	}
	if old == "" {
		return "", errors.New("Older versions of the app are still open. Close them and try again.")
	}
	if err := os.Rename(exe, old); err != nil {
		return "", &UserError{"update", "Windows did not let the app replace itself, so nothing was changed.", err.Error()}
	}
	back := func(msg string, err error) (string, error) {
		os.Remove(exe)
		if e := os.Rename(old, exe); e != nil {
			return "", &UserError{"update", "The update failed, and the program file is now called " + filepath.Base(old) + ". Rename it back to " + filepath.Base(exe) + ".", err.Error() + "\n" + e.Error()}
		}
		return "", &UserError{"update", msg, err.Error()}
	}
	if err := os.Rename(fresh, exe); err != nil {
		return back("The new version could not be put in place, so the old one was kept.", err)
	}
	u, err := a.startNew(exe)
	if err != nil {
		return back("The new version did not start, so the old one was kept. Your antivirus may have stopped it.", err)
	}
	done = true
	time.AfterFunc(3*time.Second, func() { close(a.quit) }) // time for the window to get the answer
	return u, nil
}

// downloadAPK gets the new version of the Android app and returns where it is. Android installs it,
// and only if it is signed with the same key as this one.
func (a *App) downloadAPK(ctx context.Context, rel *release) (string, error) {
	dst := filepath.Join(os.TempDir(), "update.apk")
	err := fetchUpdate(ctx, rel, dst, func(p float64) {
		a.broadcast(map[string]any{"event": "update", "progress": p})
	})
	if err != nil {
		os.Remove(dst)
		return "", &UserError{"update", "The download from GitHub failed, so nothing was changed. Try again.", err.Error()}
	}
	return dst, nil
}

// startNew runs the new version and waits until its interface is ready.
func (a *App) startNew(exe string) (string, error) {
	args := []string{"-takeover"}
	if a.noWindow {
		args = append(args, "-no-window")
	}
	c := exec.Command(exe, args...)
	in, err := c.StdinPipe()
	if err != nil {
		return "", err
	}
	out, err := c.StdoutPipe()
	if err != nil {
		return "", err
	}
	if err := c.Start(); err != nil {
		return "", err
	}
	a.mu.Lock()
	h := handover{From: version, Login: a.login}
	a.mu.Unlock()
	line := make(chan string, 1)
	go func() {
		json.NewEncoder(in).Encode(h)
		in.Close()
		s, _ := bufio.NewReader(out).ReadString('\n')
		line <- strings.TrimSpace(s)
	}()
	select {
	case s := <-line:
		if strings.HasPrefix(s, "http://127.0.0.1:") {
			return s, nil
		}
		err = errors.New("the new version closed at once")
	case <-time.After(60 * time.Second): // antivirus may look at a new file first
		err = errors.New("the new version did not answer in time")
	}
	c.Process.Kill()
	c.Wait() // the file can't be deleted before the process is gone
	return "", err
}

// takeOver is the other side of startNew.
func (a *App) takeOver(r io.Reader) {
	var h handover
	json.NewDecoder(io.LimitReader(r, 1<<16)).Decode(&h)
	a.updatedFrom = h.From
	if h.Login == nil {
		return
	}
	done := make(chan bool, 1)
	go func() { a.connect(*h.Login, ""); done <- true }()
	select { // if it does not work out, the window shows the sign-in page
	case <-done:
	case <-time.After(15 * time.Second):
	}
}

// removeOld deletes what an update left behind, once the old version has closed.
func removeOld() {
	exe, err := ownPath()
	if err != nil {
		return
	}
	for i := 0; i < 20; i++ {
		left := false
		for n := 0; n < 10; n++ {
			err := os.Remove(exe + ".old" + strconv.Itoa(n))
			left = left || (err != nil && !errors.Is(err, os.ErrNotExist))
		}
		if !left {
			return
		}
		time.Sleep(3 * time.Second)
	}
}

func (a *App) updateRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/update", func(w http.ResponseWriter, r *http.Request) {
		a.mu.Lock()
		from := a.updatedFrom
		a.updatedFrom = "" // said once
		a.mu.Unlock()
		out := map[string]any{"version": version, "from": from}
		rel, err := findUpdate(r.Context())
		if err != nil {
			out["error"] = err.Error()
		} else if rel != nil {
			out["release"] = rel
		}
		reply200(w, out)
	})
	mux.HandleFunc("POST /api/update", func(w http.ResponseWriter, r *http.Request) {
		drain(r)
		// Not tied to the request: a closed window must not stop the update halfway.
		u, err := a.update(context.WithoutCancel(r.Context()))
		if err != nil {
			fail(w, 502, err)
			return
		}
		if device == "phone" {
			reply200(w, map[string]string{"file": u})
			return
		}
		reply200(w, map[string]string{"url": u})
	})
}
