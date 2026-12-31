//go:build !windows && !android

package main

import (
	"errors"
	"os/exec"
)

const (
	canProtect  = false
	device      = "PC"
	updateAsset = "ServerPanel.exe"
)

func protect([]byte) ([]byte, error)   { return nil, errors.New("not available") }
func unprotect([]byte) ([]byte, error) { return nil, errors.New("not available") }
func openWindow(u string)              { exec.Command("xdg-open", u).Start() }
