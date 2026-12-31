package main

import (
	"os/exec"
	"runtime"
	"syscall"
	"time"
	"unicode/utf16"
	"unsafe"
)

const canNotify = true

// Messages to the hidden window of the background program. wmTray comes from its icon beside the clock.
const (
	notifyPing   = 0
	notifyReload = 0x8001
	notifyQuit   = 0x0010 // WM_CLOSE
	wmTray       = 0x8002
	wmPop        = 0x8003
)

var (
	user32   = syscall.NewLazyDLL("user32.dll")
	advapi32 = syscall.NewLazyDLL("advapi32.dll")

	notifyClass    = "ServerPanelNotify"
	panelClass     = "Chrome_WidgetWin_1" // Edge and Chrome
	runKey         = `Software\Microsoft\Windows\CurrentVersion\Run`
	currentUser    = uintptr(0x80000001)
	trayWindow     uintptr
	trayReady      bool
	taskbarCreated uintptr
	popText        = make(chan [2]string, 8)
)

// call takes numbers, texts and pointers, and keeps them in memory until the answer.
func call(dll *syscall.LazyDLL, name string, args ...any) uintptr {
	r, _ := call2(dll, name, args...)
	return r
}

func call2(dll *syscall.LazyDLL, name string, args ...any) (uintptr, error) {
	n := make([]uintptr, len(args))
	keep := make([]unsafe.Pointer, len(args))
	for i, a := range args {
		switch v := a.(type) {
		case int:
			n[i] = uintptr(v)
		case uintptr:
			n[i] = v
		case string:
			keep[i] = unsafe.Pointer(wide(v))
			n[i] = uintptr(keep[i])
		case unsafe.Pointer:
			keep[i] = v
			n[i] = uintptr(v)
		default:
			panic(name)
		}
	}
	r, _, err := dll.NewProc(name).Call(n...)
	runtime.KeepAlive(keep)
	return r, err
}

func wide(s string) *uint16 { p, _ := syscall.UTF16PtrFromString(s); return p }

// signalNotifier tells the background program something. False: it is not running.
func signalNotifier(msg int) bool {
	w := call(user32, "FindWindowW", notifyClass, 0)
	if w == 0 {
		return false
	}
	if msg != notifyPing {
		call(user32, "PostMessageW", w, uintptr(msg), 0, 0)
	}
	return true
}

// setAutostart runs the background program at every sign-in to Windows, or no longer if exe is "".
func setAutostart(exe string) error {
	if exe == "" {
		call(advapi32, "RegDeleteKeyValueW", currentUser, runKey, "ServerPanel")
		return nil
	}
	v := utf16.Encode([]rune(`"` + exe + `" -background` + "\x00"))
	r := call(advapi32, "RegSetKeyValueW", currentUser, runKey, "ServerPanel", 1, unsafe.Pointer(&v[0]), uintptr(len(v)*2))
	if r != 0 {
		return syscall.Errno(r)
	}
	return nil
}

func startDetached(exe string, args ...string) error {
	c := exec.Command(exe, args...)
	if err := c.Start(); err != nil {
		return err
	}
	return c.Process.Release()
}

// notifyIconData is NOTIFYICONDATAW.
type notifyIconData struct {
	size                uint32
	window              uintptr
	id, flags, callback uint32
	icon                uintptr
	tip                 [128]uint16
	state, stateMask    uint32
	info                [256]uint16
	version             uint32
	title               [64]uint16
	infoFlags           uint32
	guid                [16]byte
	balloonIcon         uintptr
}

// put copies s, cut to fit with its closing zero, without splitting a character.
func put(dst []uint16, s string) {
	i := 0
	for _, r := range s {
		u := utf16.Encode([]rune{r})
		if i+len(u) >= len(dst) {
			break
		}
		i += copy(dst[i:], u)
	}
	dst[i] = 0
}

var iconSmall, iconLarge uintptr

func trayCall(action uintptr, title, text string) bool {
	d := notifyIconData{window: trayWindow, id: 1, flags: 1 | 2 | 4 | 0x80, callback: wmTray, icon: iconSmall} // message, icon, tip, show the tip
	d.size = uint32(unsafe.Sizeof(d))
	put(d.tip[:], "Server Panel notifications")
	if title != "" {
		d.flags |= 0x10 // NIF_INFO
		d.infoFlags, d.balloonIcon = 4|0x20, iconLarge
		put(d.title[:], title)
		put(d.info[:], text)
	}
	return call(shell32, "Shell_NotifyIconW", action, unsafe.Pointer(&d)) != 0
}

func addTray() {
	d := notifyIconData{window: trayWindow, id: 1, version: 4}
	d.size = uint32(unsafe.Sizeof(d))
	if trayReady = trayCall(0, "", ""); trayReady {
		call(shell32, "Shell_NotifyIconW", 4, unsafe.Pointer(&d)) // NIM_SETVERSION
	}
}

// openPanel brings the app's window to the front, or opens the app at a page.
func openPanel(page string) {
	if w := call(user32, "FindWindowW", panelClass, "Server Panel"); w != 0 {
		if min := call(user32, "IsIconic", w); min != 0 {
			call(user32, "ShowWindow", w, 9) // SW_RESTORE
		}
		call(user32, "SetForegroundWindow", w)
		return
	}
	if page == "" {
		startSelf()
	} else {
		startSelf("-page", page)
	}
}

func trayMenu() string {
	m := call(user32, "CreatePopupMenu")
	defer call(user32, "DestroyMenu", m)
	call(user32, "AppendMenuW", m, 0, 1, "Open Server Panel")
	call(user32, "AppendMenuW", m, 0, 2, "Turn off notifications")
	var p struct{ x, y int32 }
	call(user32, "GetCursorPos", unsafe.Pointer(&p))
	// Without this the menu would stay open after a click elsewhere.
	call(user32, "SetForegroundWindow", trayWindow)
	r := call(user32, "TrackPopupMenu", m, 0x100|2, uintptr(p.x), uintptr(p.y), 0, trayWindow, 0) // TPM_RETURNCMD, right button
	return map[uintptr]string{1: "open", 2: "off"}[r]
}

func runNotifier() {
	runtime.LockOSThread()
	// Only one runs. An older one may need a moment to end.
	for i := 0; ; i++ {
		h, err := call2(kernel32, "CreateMutexW", 0, 1, `Local\ServerPanelNotify`)
		if err != syscall.ERROR_ALREADY_EXISTS {
			break
		}
		if i == 50 {
			return
		}
		call(kernel32, "CloseHandle", h) // or it would keep the name alive
		time.Sleep(100 * time.Millisecond)
	}
	if !loadNotify().On {
		return
	}
	if exe, err := ownPath(); err == nil {
		call(shell32, "ExtractIconExW", exe, 0, unsafe.Pointer(&iconLarge), unsafe.Pointer(&iconSmall), 1)
	}
	n := newNotifier(func(title, text string) {
		popText <- [2]string{title, text}
		call(user32, "PostMessageW", trayWindow, wmPop, 0, 0)
	})
	proc := func(w, msg, wp, lp uintptr) uintptr {
		switch msg {
		case notifyReload:
			n.again()
			return 0
		case wmPop:
			t := <-popText
			if !trayReady {
				addTray()
			}
			trayCall(1, t[0], t[1])
			return 0
		case wmTray:
			switch lp & 0xffff {
			case 0x400, 0x401: // the icon was chosen
				go openPanel("")
			case 0x405: // the notification was chosen
				go openPanel(n.getPage())
			case 0x7b: // WM_CONTEXTMENU
				switch trayMenu() {
				case "open":
					go openPanel("")
				case "off":
					go func() { n.turnOff(); call(user32, "PostMessageW", trayWindow, notifyQuit, 0, 0) }()
				}
			}
			return 0
		case 0x113: // WM_TIMER: Windows may not have been ready for the icon
			if !trayReady {
				addTray()
			}
			return 0
		case 2: // WM_DESTROY
			trayCall(2, "", "")
			call(user32, "PostQuitMessage", 0)
			return 0
		}
		if msg == taskbarCreated && msg != 0 { // the taskbar has started again and forgot the icon
			addTray()
			return 0
		}
		return call(user32, "DefWindowProcW", w, msg, wp, lp)
	}
	class := struct {
		size, style                        uint32
		proc                               uintptr
		classExtra, windowExtra            int32
		instance, icon, cursor, background uintptr
		menu, name                         *uint16
		small                              uintptr
	}{proc: syscall.NewCallback(proc), name: wide(notifyClass)}
	class.size = uint32(unsafe.Sizeof(class))
	class.instance = call(kernel32, "GetModuleHandleW", 0)
	call(user32, "RegisterClassExW", unsafe.Pointer(&class))
	taskbarCreated = call(user32, "RegisterWindowMessageW", "TaskbarCreated")
	trayWindow = call(user32, "CreateWindowExW", 0, notifyClass, notifyClass, 0, 0, 0, 0, 0, 0, 0, class.instance, 0)
	if trayWindow == 0 {
		return
	}
	addTray()
	call(user32, "SetTimer", trayWindow, 1, 5000, 0)
	go n.run()
	var msg struct {
		window, message, wp, lp uintptr
		time                    uint32
		x, y                    int32
		_                       uint32
	}
	for {
		if r := call(user32, "GetMessageW", unsafe.Pointer(&msg), 0, 0, 0); int32(r) <= 0 {
			break
		}
		call(user32, "DispatchMessageW", unsafe.Pointer(&msg))
	}
	close(n.quit)
}
