package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"unsafe"
)

const (
	canProtect  = true
	device      = "PC"
	updateAsset = "ServerPanel.exe"
)

type blob struct {
	n uint32
	p *byte
}

var (
	crypt32   = syscall.NewLazyDLL("crypt32.dll")
	kernel32  = syscall.NewLazyDLL("kernel32.dll")
	shell32   = syscall.NewLazyDLL("shell32.dll")
	localFree = kernel32.NewProc("LocalFree")
)

// dpapi encrypts or decrypts with the key of the signed-in Windows account.
func dpapi(proc string, in []byte) ([]byte, error) {
	if len(in) == 0 {
		return nil, syscall.EINVAL
	}
	a, b := blob{uint32(len(in)), &in[0]}, blob{}
	r, _, err := crypt32.NewProc(proc).Call(uintptr(unsafe.Pointer(&a)), 0, 0, 0, 0, 1, uintptr(unsafe.Pointer(&b)))
	if r == 0 {
		return nil, err
	}
	defer localFree.Call(uintptr(unsafe.Pointer(b.p)))
	return append([]byte(nil), unsafe.Slice(b.p, b.n)...), nil
}

func protect(b []byte) ([]byte, error)   { return dpapi("CryptProtectData", b) }
func unprotect(b []byte) ([]byte, error) { return dpapi("CryptUnprotectData", b) }

// openWindow shows the page in its own Edge (or Chrome) window without browser controls.
func openWindow(u string) {
	profile := filepath.Join(configDir(), "window")
	for _, base := range []string{os.Getenv("ProgramFiles(x86)"), os.Getenv("ProgramFiles"), os.Getenv("LocalAppData")} {
		for _, exe := range []string{`Microsoft\Edge\Application\msedge.exe`, `Google\Chrome\Application\chrome.exe`} {
			p := filepath.Join(base, exe)
			if _, err := os.Stat(p); base == "" || err != nil {
				continue
			}
			c := exec.Command(p, "--app="+u, "--user-data-dir="+profile, "--no-first-run",
				"--no-default-browser-check", "--disable-extensions", "--disable-sync", "--disable-features=msEdgeSidebarV2,Translate", "--window-size=1240,820")
			if c.Run() == nil {
				return
			}
		}
	}
	op, _ := syscall.UTF16PtrFromString("open")
	pu, _ := syscall.UTF16PtrFromString(u)
	shell32.NewProc("ShellExecuteW").Call(0, uintptr(unsafe.Pointer(op)), uintptr(unsafe.Pointer(pu)), 0, 0, 1)
}

// smallPackets is for phones (mss_unix.go). Windows has no setting for it.
func smallPackets(_, _ string, _ syscall.RawConn) error { return nil }
