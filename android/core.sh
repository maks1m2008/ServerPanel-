#!/bin/bash
# Builds the app's core (the Go code in the main folder) as a library for Android.
# Usage: core.sh arm64|arm|amd64 folder. Needs the packages from ../build.sh and the Android NDK in ANDROID_NDK_HOME.
set -e
SRC="$(cd "$(dirname "$0")/.." && pwd -P)"
export GOARM=7; EABI=
case "$1" in arm64) ABI=arm64-v8a CPU=aarch64;; arm) ABI=armeabi-v7a CPU=armv7a EABI=eabi;; amd64) ABI=x86_64 CPU=x86_64;; *) echo "Which processor?"; exit 1;; esac
mkdir -p "$2/$ABI"; OUT="$(cd "$2/$ABI" && pwd)/libcore.so"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/src"
ln -s "$SRC" "$WORK/src/mcpanel"
cd "$WORK/src/mcpanel"
VERSION="${VERSION:-$(tr -d '[:space:]' < VERSION)}"
GO111MODULE=off GOFLAGS= GOTOOLCHAIN=local GOPATH="$WORK:/usr/share/gocode" CGO_ENABLED=1 GOOS=android GOARCH="$1" \
  CC="$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/linux-x86_64/bin/$CPU-linux-android${EABI}26-clang" \
  go build -trimpath -buildmode=c-shared -ldflags "-s -w -extldflags=-Wl,-z,max-page-size=16384,-soname,libcore.so -X main.version=$VERSION -X main.updateRepo=$UPDATE_REPO $EXTRA_LDFLAGS" -o "$OUT" .
rm -f "${OUT%.so}.h"
echo "Done: $OUT"
