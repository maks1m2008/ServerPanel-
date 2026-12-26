//go:build !windows

package main

import (
	"errors"
	"os/exec"
)

const canProtect = false

func protect([]byte) ([]byte, error)   { return nil, errors.New("not available") }
func unprotect([]byte) ([]byte, error) { return nil, errors.New("not available") }
func openWindow(u string)              { exec.Command("xdg-open", u).Start() }
