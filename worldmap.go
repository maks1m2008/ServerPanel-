package main

import (
	"bytes"
	"compress/gzip"
	"compress/zlib"
	_ "embed"
	"encoding/base64"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"math"
	"net/http"
	"path"
	"strconv"
	"strings"
	"sync"
	"time"
)

// The map around a player. Only the chunks near the player are read from the world files, and later only
// those saved again since. Unpacking and drawing happen here, so the server does nothing but send files.

//go:embed mapcolors/colors.txt
var colorsTxt string

type chunkID struct {
	dir  string
	x, z int
}

type chunkData struct {
	loc, saved uint32 // as in the region file; both change when the chunk is saved again
	level      int
	view       *chunkView
	raw        []byte
}

// chunkView is one chunk seen from above. Index: z*16+x.
type chunkView struct {
	names []string
	block [256]uint16
	y     [256]int16
	depth [256]uint8 // of water
	wall  [256]bool  // the view starts inside a block
}

const (
	noBlock  = math.MinInt16
	surface  = math.MaxInt // level for a view from the sky
	cacheMax = 4000        // chunks, about 25 MB
)

type mapCache struct {
	sync.Mutex
	chunks map[chunkID]chunkData
}

// ---------- block colours ----------

var blockColor = sync.OnceValue(func() map[string]uint32 {
	m := map[string]uint32{}
	for _, line := range strings.Split(colorsTxt, "\n") {
		f := strings.Fields(line)
		if len(f) == 0 {
			continue
		}
		c, _ := strconv.ParseUint(f[0], 16, 32)
		for _, n := range f[1:] {
			m[n] = uint32(c)
		}
	}
	m["grass_path"] = m["dirt_path"] // names before 1.17
	m["chain"] = 0
	// Small plants are only noise on a map.
	for _, n := range strings.Fields(`grass short_grass tall_grass fern large_fern dandelion poppy blue_orchid allium
		azure_bluet red_tulip orange_tulip white_tulip pink_tulip oxeye_daisy cornflower lily_of_the_valley sunflower
		lilac rose_bush peony brown_mushroom red_mushroom sugar_cane dead_bush bush firefly_bush leaf_litter wildflowers
		pink_petals short_dry_grass tall_dry_grass sweet_berry_bush vine`) {
		m[n] = 0
	}
	return m
})

func colorOf(name string) uint32 {
	if c, ok := blockColor()[name]; ok {
		return c
	}
	return 0x8a8a8a // a block newer than this app
}

func isWater(name string) bool {
	switch name {
	case "water", "kelp", "kelp_plant", "seagrass", "tall_seagrass", "bubble_column":
		return true
	}
	return false
}

// ---------- world files ----------

type nbt struct{ b []byte }

func (r *nbt) take(n int) []byte { // panics on damaged data; decodeChunk recovers
	v := r.b[:n:n]
	r.b = r.b[n:]
	return v
}
func (r *nbt) i32() int    { return int(int32(binary.BigEndian.Uint32(r.take(4)))) }
func (r *nbt) str() string { return string(r.take(int(binary.BigEndian.Uint16(r.take(2))))) }

func (r *nbt) value(t byte, depth int) any {
	if depth > 100 {
		panic("nested too deeply")
	}
	switch t {
	case 1:
		return int(int8(r.take(1)[0]))
	case 2:
		return int(int16(binary.BigEndian.Uint16(r.take(2))))
	case 3:
		return r.i32()
	case 4, 6:
		return r.take(8)
	case 5:
		return r.take(4)
	case 7:
		return r.take(r.i32())
	case 8:
		return r.str()
	case 9:
		et, n := r.take(1)[0], r.i32()
		if et == 0 || n <= 0 {
			return []any(nil)
		}
		l := make([]any, 0, min(n, 4096))
		for ; n > 0; n-- {
			l = append(l, r.value(et, depth+1))
		}
		return l
	case 10:
		m := map[string]any{}
		for {
			et := r.take(1)[0]
			if et == 0 {
				return m
			}
			k := r.str()
			m[k] = r.value(et, depth+1)
		}
	case 11:
		return r.take(4 * r.i32())
	case 12:
		return r.take(8 * r.i32()) // raw bytes of the longs
	}
	panic("unknown tag")
}

func unpackChunk(kind byte, b []byte) ([]byte, error) {
	var r io.Reader
	var err error
	switch kind {
	case 1:
		r, err = gzip.NewReader(bytes.NewReader(b))
	case 2:
		r, err = zlib.NewReader(bytes.NewReader(b))
	case 3:
		return b, nil
	default:
		return nil, errors.New("This world is saved with a compression the map can't read. Set region-file-compression to deflate in the server settings")
	}
	if err != nil {
		return nil, err
	}
	return io.ReadAll(io.LimitReader(r, 64<<20))
}

type section struct {
	y      int
	names  []string
	colors []uint32
	water  []bool
	empty  bool
	data   []byte
	bits   int
	per    int  // values in each long
	spans  bool // before 1.16 a value could continue in the next long
}

func (s *section) at(i int) int {
	if s.bits == 0 {
		return 0
	}
	long := func(n int) uint64 { return binary.BigEndian.Uint64(s.data[n*8:]) }
	mask := uint64(1)<<s.bits - 1
	if !s.spans {
		return int(long(i/s.per) >> (i % s.per * s.bits) & mask)
	}
	bit := i * s.bits
	v := long(bit/64) >> (bit % 64)
	if bit%64+s.bits > 64 {
		v |= long(bit/64+1) << (64 - bit%64)
	}
	return int(v & mask)
}

// blockName reads an entry of a section's list of blocks. Since 26.3 a block without properties is only its name,
// which the format wraps as {"": name} when others in the list have properties.
func blockName(p any) string {
	if n, ok := p.(string); ok {
		return n
	}
	m, _ := p.(map[string]any)
	for _, k := range []string{"Name", "id", ""} {
		if n, ok := m[k].(string); ok {
			return n
		}
	}
	panic("unknown block format")
}

// decodeChunk returns nil without an error for a chunk the game has not finished generating.
func decodeChunk(b []byte, level int) (v *chunkView, err error) {
	defer func() {
		if e := recover(); e != nil {
			v, err = nil, fmt.Errorf("damaged chunk: %v", e)
		}
	}()
	r := &nbt{b}
	r.take(1)
	r.str()
	root := r.value(10, 0).(map[string]any)
	version, _ := root["DataVersion"].(int)
	if l, ok := root["Level"].(map[string]any); ok { // before 1.18
		root = l
	}
	if st, _ := root["Status"].(string); strings.TrimPrefix(st, "minecraft:") != "full" {
		return nil, nil
	}
	list, _ := root["sections"].([]any)
	if list == nil {
		list, _ = root["Sections"].([]any)
	}
	secs := map[int]*section{}
	top, bottom := math.MinInt, math.MaxInt
	for _, e := range list {
		m := e.(map[string]any)
		s := &section{spans: version < 2529}
		s.y, _ = m["Y"].(int)
		pal, _ := m["Palette"].([]any)
		s.data, _ = m["BlockStates"].([]byte)
		if bs, ok := m["block_states"].(map[string]any); ok {
			pal, _ = bs["palette"].([]any)
			s.data, _ = bs["data"].([]byte)
		}
		if len(pal) == 0 {
			continue
		}
		s.empty = true
		for _, p := range pal {
			n := strings.TrimPrefix(blockName(p), "minecraft:")
			c := colorOf(n)
			s.names, s.colors, s.water = append(s.names, n), append(s.colors, c), append(s.water, isWater(n))
			s.empty = s.empty && c == 0
		}
		if len(pal) > 1 {
			for s.bits = 4; 1<<s.bits < len(pal); s.bits++ {
			}
			s.per = 64 / s.bits
		}
		secs[s.y] = s
		top, bottom = max(top, s.y), min(bottom, s.y)
	}
	v = &chunkView{}
	index := map[string]uint16{}
	for i := range v.block {
		v.y[i] = noBlock
		start := top*16 + 15
		if level != surface {
			start = min(start, level)
		}
		water, deep := noBlock, 0
		set := func(n string, y int) {
			k, ok := index[n]
			if !ok {
				k = uint16(len(v.names))
				index[n] = k
				v.names = append(v.names, n)
			}
			v.block[i], v.y[i] = k, int16(y)
		}
		for y := start; y >= bottom*16 && top >= bottom; y-- {
			s := secs[y>>4]
			if s == nil || s.empty {
				y = y >> 4 << 4 // the loop goes on in the section below
				continue
			}
			p := s.at((y&15)<<8 | i)
			if s.water[p] {
				if water == noBlock {
					water = y
				}
				if deep++; deep >= 24 {
					break
				}
				continue
			}
			if s.colors[p] == 0 {
				continue
			}
			if water == noBlock {
				set(s.names[p], y)
				v.wall[i] = level != surface && y == start
			}
			break
		}
		if water != noBlock {
			set("water", water)
			v.depth[i] = uint8(deep)
		}
	}
	return v, nil
}

// ---------- reading them from the server ----------

type mapView struct {
	X0     int      `json:"x0"`
	Z0     int      `json:"z0"`
	Size   int      `json:"size"`
	Names  []string `json:"names"`
	Block  string   `json:"block"`  // uint16 per block, index in Names
	Height string   `json:"height"` // int16 per block, -32768 where nothing is known
	RGB    string   `json:"rgb"`
	Saved  uint32   `json:"saved"` // when the game last saved the chunk in the middle, 0 if never
	Read   int      `json:"read"`  // bytes read from the server
	Chunks int      `json:"chunks"`
	Millis int64    `json:"ms"`
}

type want struct {
	id    chunkID
	loc   uint32
	saved uint32
}

func (s *Session) worldMap(dir string, x, z, radius, level int) (*mapView, error) {
	begin := time.Now()
	cx0, cz0, cx1, cz1 := (x-radius)>>4, (z-radius)>>4, (x+radius)>>4, (z+radius)>>4
	views := map[chunkID]*chunkView{}
	out := &mapView{X0: x - radius, Z0: z - radius, Size: 2*radius + 1, Names: []string{}}

	var mu sync.Mutex // guards everything the goroutines share
	var firstErr error
	var wg sync.WaitGroup
	slots := make(chan struct{}, 8)
	for rx := cx0 >> 5; rx <= cx1>>5; rx++ {
		for rz := cz0 >> 5; rz <= cz1>>5; rz++ {
			f, err := s.sftp.Open(path.Join(dir, fmt.Sprintf("r.%d.%d.mca", rx, rz)))
			if err != nil { // nobody has been there yet
				continue
			}
			defer f.Close()
			head := make([]byte, 8192)
			if _, err := io.ReadFull(io.NewSectionReader(f, 0, 8192), head); err != nil {
				continue
			}
			out.Read += len(head)
			for cx := max(cx0, rx<<5); cx <= min(cx1, rx<<5+31); cx++ {
				for cz := max(cz0, rz<<5); cz <= min(cz1, rz<<5+31); cz++ {
					at := 4 * (cx&31 + cz&31*32)
					w := want{chunkID{dir, cx, cz}, binary.BigEndian.Uint32(head[at:]), binary.BigEndian.Uint32(head[4096+at:])}
					if w.loc == 0 {
						continue
					}
					wg.Add(1)
					slots <- struct{}{}
					go func() {
						defer func() { <-slots; wg.Done() }()
						v, n, err := s.chunk(f, w, level)
						mu.Lock()
						defer mu.Unlock()
						out.Read += n
						if v != nil {
							views[w.id] = v
							if w.id.x == x>>4 && w.id.z == z>>4 {
								out.Saved = w.saved
							}
						}
						if err != nil && firstErr == nil {
							firstErr = err
						}
					}()
				}
			}
		}
	}
	wg.Wait()
	if len(views) == 0 && firstErr != nil {
		return nil, firstErr
	}
	out.Chunks = len(views)
	out.draw(dir, views)
	out.Millis = time.Since(begin).Milliseconds()
	return out, nil
}

// chunk returns the view of one chunk and how many bytes had to be read for it.
func (s *Session) chunk(f io.ReaderAt, w want, level int) (*chunkView, int, error) {
	c := &s.maps
	c.Lock()
	old, ok := c.chunks[w.id]
	c.Unlock()
	fresh := ok && old.loc == w.loc && old.saved == w.saved
	if fresh && old.level == level {
		return old.view, 0, nil
	}
	raw, n := old.raw, 0
	if !fresh {
		b := make([]byte, int(w.loc&255)*4096)
		n, _ = f.ReadAt(b, int64(w.loc>>8)*4096) // the last chunk in a file may end early
		if n < 5 {
			return old.view, n, errors.New("The world file is damaged")
		}
		size := int(binary.BigEndian.Uint32(b))
		if b[4]&128 != 0 { // over 1 MB: kept in a file of its own. Rare enough to leave out
			return old.view, n, nil
		}
		if size < 1 || 4+size > n {
			return old.view, n, errors.New("The world file is damaged")
		}
		raw = b[4 : 4+size]
	}
	b, err := unpackChunk(raw[0], raw[1:])
	var v *chunkView
	if err == nil {
		v, err = decodeChunk(b, level)
	}
	if err != nil { // the game may be writing it right now: keep the last picture
		return old.view, n, err
	}
	c.Lock()
	if c.chunks == nil || len(c.chunks) > cacheMax {
		c.chunks = map[chunkID]chunkData{}
	}
	c.chunks[w.id] = chunkData{w.loc, w.saved, level, v, raw}
	c.Unlock()
	return v, n, nil
}

func (m *mapView) draw(dir string, views map[chunkID]*chunkView) {
	n := m.Size * m.Size
	block, height, rgb := make([]byte, 2*n), make([]byte, 2*n), make([]byte, 3*n)
	index := map[string]uint16{}
	at := func(x, z int) (*chunkView, int) { return views[chunkID{dir, x >> 4, z >> 4}], z&15<<4 | x&15 }
	for i := 0; i < n; i++ {
		x, z := m.X0+i%m.Size, m.Z0+i/m.Size
		binary.LittleEndian.PutUint16(height[2*i:], 1<<15)
		v, k := at(x, z)
		if v == nil || v.y[k] == noBlock {
			continue
		}
		name := v.names[v.block[k]]
		id, ok := index[name]
		if !ok {
			id = uint16(len(m.Names))
			index[name] = id
			m.Names = append(m.Names, name)
		}
		binary.LittleEndian.PutUint16(block[2*i:], id)
		binary.LittleEndian.PutUint16(height[2*i:], uint16(v.y[k]))
		light := .9
		if v.wall[k] {
			light = .3
		} else if name == "water" {
			light = 1 - float64(v.depth[k])*.022
		} else if o, j := at(x, z-1); o != nil && o.y[j] != noBlock { // lit from the north, like the game's maps
			if o.y[j] < v.y[k] {
				light = 1
			} else if o.y[j] > v.y[k] {
				light = .76
			}
		}
		c := colorOf(name)
		for j := 0; j < 3; j++ {
			rgb[3*i+j] = byte(float64(c>>(16-8*j)&255) * light)
		}
	}
	e := base64.StdEncoding.EncodeToString
	m.Block, m.Height, m.RGB = e(block), e(height), e(rgb)
}

// serveMap: dir is the folder of region files, as given by the players request to the helper.
func (a *App) serveMap(w http.ResponseWriter, r *http.Request) {
	s, err := a.session()
	if err != nil {
		fail(w, 503, err)
		return
	}
	q := r.URL.Query()
	num := func(k string) int {
		n, e := strconv.Atoi(q.Get(k))
		if e != nil || n < -30_000_000 || n > 30_000_000 {
			err = errors.New("Bad request")
		}
		return n
	}
	dir, x, z, radius, level := path.Clean(q.Get("dir")), num("x"), num("z"), num("r"), surface
	if q.Has("y") {
		level = num("y")
	}
	if err != nil || path.Base(dir) != "region" || radius < 16 || radius > 256 {
		fail(w, 400, errors.New("Bad request"))
		return
	}
	m, err := s.worldMap(dir, x, z, radius, level)
	if err != nil {
		fail(w, 422, err)
		return
	}
	reply200(w, m)
}
