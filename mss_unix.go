//go:build !windows

package main

import "syscall"

// smallPackets asks both sides to send small packets. Mobile networks can silently drop the larger ones that
// come out of Tailscale: the connection opens, and then the sign-in never finishes. 1100 bytes plus
// everything Tailscale adds stays below 1280, which every IPv6 network must carry.
func smallPackets(_, _ string, c syscall.RawConn) error {
	c.Control(func(fd uintptr) { syscall.SetsockoptInt(int(fd), syscall.IPPROTO_TCP, syscall.TCP_MAXSEG, 1100) })
	return nil // it works without, most of the time
}
