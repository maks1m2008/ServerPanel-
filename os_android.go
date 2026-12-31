package main

/*
#include <jni.h>
#include <stdlib.h>
#include <string.h>

static inline char *copyString(JNIEnv *env, jstring s) {
	const char *c = (*env)->GetStringUTFChars(env, s, 0);
	char *r = strdup(c);
	(*env)->ReleaseStringUTFChars(env, s, c);
	return r;
}
static inline jstring newString(JNIEnv *env, const char *s) { return (*env)->NewStringUTF(env, s); }
static inline void copyBytes(JNIEnv *env, jbyteArray a, void *out, int n) {
	if ((*env)->GetArrayLength(env, a) == n) (*env)->GetByteArrayRegion(env, a, 0, n, out);
}
*/
import "C"

import (
	"crypto/aes"
	"crypto/cipher"
	"crypto/rand"
	"errors"
	"net/http"
	"os"
	"sync"
	"unsafe"
)

const (
	canProtect  = true
	device      = "phone"
	updateAsset = "ServerPanel.apk"
)

var (
	vaultKey [32]byte // kept by the Android Keystore, which gives it to us at start
	started  sync.Once
	address  string
)

func vault() (cipher.AEAD, error) {
	if vaultKey == [32]byte{} {
		return nil, errors.New("no key")
	}
	b, err := aes.NewCipher(vaultKey[:])
	if err != nil {
		return nil, err
	}
	return cipher.NewGCM(b)
}

func protect(in []byte) ([]byte, error) {
	g, err := vault()
	if err != nil {
		return nil, err
	}
	n := make([]byte, g.NonceSize())
	rand.Read(n)
	return g.Seal(n, n, in, nil), nil
}

func unprotect(in []byte) ([]byte, error) {
	g, err := vault()
	if err != nil {
		return nil, err
	}
	if len(in) < g.NonceSize() {
		return nil, errors.New("too short")
	}
	return g.Open(nil, in[:g.NonceSize()], in[g.NonceSize():], nil)
}

func openWindow(string) {}

// start runs the local interface inside the Android app and returns its address, or "" if it failed.
//
//export Java_app_serverpanel_Core_start
func Java_app_serverpanel_Core_start(env *C.JNIEnv, _ C.jclass, files, cache C.jstring, key C.jbyteArray) C.jstring {
	started.Do(func() {
		f, c := C.copyString(env, files), C.copyString(env, cache)
		os.Setenv("HOME", C.GoString(f))
		os.Setenv("XDG_CONFIG_HOME", C.GoString(f))
		os.Setenv("XDG_CACHE_HOME", C.GoString(c))
		os.Setenv("TMPDIR", C.GoString(c))
		C.free(unsafe.Pointer(f))
		C.free(unsafe.Pointer(c))
		C.copyBytes(env, key, unsafe.Pointer(&vaultKey[0]), C.int(len(vaultKey)))
		a, ln, err := newApp("127.0.0.1:0")
		if err != nil {
			return
		}
		go http.Serve(ln, a.routes())
		address = a.address()
	})
	s := C.CString(address)
	defer C.free(unsafe.Pointer(s))
	return C.newString(env, s)
}
