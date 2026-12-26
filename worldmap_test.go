package main

import (
	"bytes"
	"compress/zlib"
	"encoding/binary"
	"math/rand"
	"testing"
)

// A small writer for the game's data format. Values: int8, int32, string, []uint64, []any, [][2]any (a compound).
func enc(b *bytes.Buffer, v any) byte {
	be := func(x any) { binary.Write(b, binary.BigEndian, x) }
	switch v := v.(type) {
	case int8:
		be(v)
		return 1
	case int32:
		be(v)
		return 3
	case string:
		be(uint16(len(v)))
		b.WriteString(v)
		return 8
	case []uint64:
		be(int32(len(v)))
		be(v)
		return 12
	case []any:
		var in bytes.Buffer
		t := byte(0)
		for _, x := range v {
			t = enc(&in, x)
		}
		b.WriteByte(t)
		be(int32(len(v)))
		b.Write(in.Bytes())
		return 9
	case [][2]any:
		for _, kv := range v {
			var in bytes.Buffer
			b.WriteByte(enc(&in, kv[1]))
			enc(b, kv[0].(string))
			b.Write(in.Bytes())
		}
		b.WriteByte(0)
		return 10
	}
	panic("type")
}

func block(name string, version int) any {
	switch {
	case version >= 5023 && name == "oak_log":
		return [][2]any{{"id", "minecraft:" + name}, {"properties", [][2]any{{"axis", "y"}}}}
	case version >= 5023:
		return [][2]any{{"", "minecraft:" + name}}
	}
	return [][2]any{{"Name", "minecraft:" + name}}
}

// testChunk has stone up to y=10, then per column: x=0 water 11-13, x=1 oak_log at 20, x=2 glass at 30, the rest grass at 11.
// Seventeen kinds of blocks need 5 bits each, which is where the packing before 1.16 differs.
func testChunk(version int) []byte {
	names := []string{"air", "stone", "water", "oak_log", "glass", "grass_block"}
	for len(names) < 17 {
		names = append(names, "stone")
	}
	secs := []any{}
	for sy := 0; sy < 2; sy++ {
		var data []uint64
		per, spans := 64/5, version < 2529
		if spans {
			data = make([]uint64, 5*64)
		} else {
			data = make([]uint64, (4096+per-1)/per)
		}
		for i := 0; i < 4096; i++ {
			x, y, k := i&15, i>>8+sy*16, uint64(0)
			switch {
			case y <= 10:
				k = 1
			case x == 0 && y <= 13:
				k = 2
			case x == 1 && y == 20:
				k = 3
			case x == 2 && y == 30:
				k = 4
			case x > 0 && y == 11:
				k = 5
			}
			if !spans {
				data[i/per] |= k << (i % per * 5)
				continue
			}
			data[i*5/64] |= k << (i * 5 % 64)
			if i*5%64 > 59 {
				data[i*5/64+1] |= k >> (64 - i*5%64)
			}
		}
		pal := []any{}
		for _, n := range names {
			pal = append(pal, block(n, version))
		}
		if version >= 2860 {
			secs = append(secs, [][2]any{{"Y", int8(sy)}, {"block_states", [][2]any{{"palette", pal}, {"data", data}}}})
		} else {
			secs = append(secs, [][2]any{{"Y", int8(sy)}, {"Palette", pal}, {"BlockStates", data}})
		}
	}
	root := [][2]any{{"DataVersion", int32(version)}}
	if version >= 2860 {
		root = append(root, [2]any{"Status", "minecraft:full"}, [2]any{"sections", secs})
	} else {
		root = append(root, [2]any{"Level", [][2]any{{"Status", "full"}, {"Sections", secs}}})
	}
	var b bytes.Buffer
	b.Write([]byte{10, 0, 0})
	enc(&b, root)
	return b.Bytes()
}

func TestMapFormats(t *testing.T) {
	for _, version := range []int{2230, 2567, 4671, 5023} { // 1.15.2, 1.16.1, 1.21.11, 26.3
		v, err := decodeChunk(testChunk(version), surface)
		if err != nil {
			t.Fatal(version, err)
		}
		for x, want := range []struct {
			name string
			y    int16
		}{{"water", 13}, {"oak_log", 20}, {"grass_block", 11}, {"grass_block", 11}} {
			for z := 0; z < 16; z++ {
				i := z*16 + x
				if n := v.names[v.block[i]]; n != want.name || v.y[i] != want.y {
					t.Errorf("version %d, x=%d z=%d: %s at %d, want %s at %d", version, x, z, n, v.y[i], want.name, want.y)
				}
			}
		}
		if v.depth[0] != 3 {
			t.Errorf("version %d: water %d deep, want 3", version, v.depth[0])
		}
		v, _ = decodeChunk(testChunk(version), 5)
		if !v.wall[3] || v.y[3] != 5 || v.names[v.block[3]] != "stone" {
			t.Errorf("version %d: view at height 5: %v %d", version, v.wall[3], v.y[3])
		}
		if v, _ = decodeChunk(testChunk(version), 15); v.wall[1] || v.y[1] != 11 {
			t.Errorf("version %d: view at height 15 looks through the roof", version)
		}
	}
}

func TestMapDamaged(t *testing.T) {
	good := testChunk(4671)
	r := rand.New(rand.NewSource(1))
	for i := 0; i < 3000; i++ {
		b := bytes.Clone(good[:1+r.Intn(len(good)-1)])
		for j := 0; j < 5; j++ {
			b[r.Intn(len(b))] = byte(r.Int())
		}
		decodeChunk(b, surface) // must return, not crash or hang
	}
}

func TestMapUnpack(t *testing.T) {
	var b bytes.Buffer
	w := zlib.NewWriter(&b)
	w.Write([]byte("abc"))
	w.Close()
	if got, err := unpackChunk(2, b.Bytes()); err != nil || string(got) != "abc" {
		t.Error(got, err)
	}
	if _, err := unpackChunk(4, nil); err == nil {
		t.Error("unknown compression accepted")
	}
}
