#!/bin/bash
# Builds ServerPanel.exe for Windows on Debian or Ubuntu.
set -e
SRC="$(cd "$(dirname "$0")" && pwd -P)"
PKGS="golang-go golang-golang-x-crypto-dev golang-github-pkg-sftp-dev golang-github-gorilla-websocket-dev"
if ! dpkg -s $PKGS >/dev/null 2>&1; then
  echo "Installing the Go compiler and libraries (needs your sudo password)..."
  SUDO=sudo; [ "$(id -u)" = 0 ] && SUDO=
  $SUDO apt-get update
  $SUDO apt-get install -y --no-install-recommends $PKGS
fi
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/src"
cp -r "$SRC" "$WORK/src/mcpanel"
cd "$WORK/src/mcpanel"
# The release build on GitHub sets UPDATE_REPO=owner/name. Without it the app does not look for updates.
VERSION="${VERSION:-$(tr -d '[:space:]' < VERSION)}"
echo "Building, this can take a few minutes..."
GO111MODULE=off GOFLAGS= GOTOOLCHAIN=local GOPATH="$WORK:/usr/share/gocode" CGO_ENABLED=0 GOOS=windows GOARCH=amd64 \
  go build -p 2 -trimpath -ldflags "-s -w -H windowsgui -X main.version=$VERSION -X main.updateRepo=$UPDATE_REPO $EXTRA_LDFLAGS" -o "${OUT:-$HOME/ServerPanel.exe}" .
echo "Done: ${OUT:-$HOME/ServerPanel.exe}"
