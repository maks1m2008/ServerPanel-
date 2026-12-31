//go:build !windows

package main

import "errors"

// The phone gets its notifications through Google (android/), and on Linux the app is only tested.
const canNotify = false

const (
	notifyPing = iota
	notifyReload
	notifyQuit
)

func signalNotifier(int) bool               { return false }
func setAutostart(string) error             { return nil }
func startDetached(string, ...string) error { return errors.New("not available") }
func runNotifier()                          {}
