package main

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/sha1"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"image"
	"image/color"
	"image/draw"
	"image/png"
	"io"
	"math"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

// Item pictures for the inventory. They belong to Mojang, so none are part of this program: the first time they
// are needed, the app downloads the game from Mojang, as the launcher does, keeps the pictures on this PC and
// draws the items from them the way the game does.

const gameVersion = "26.3" // a newer one needs itemdata/build.sh and a look at the pictures

//go:embed itemdata/items.txt
var itemsTxt string

var gameManifest = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"

type gameFiles struct {
	sync.Mutex
	fetching sync.Mutex
	zip      *zip.ReadCloser
	files    map[string]*zip.File
	drawn    map[string][]byte
}

func gameFilesPath() string {
	d, err := os.UserCacheDir()
	if err != nil {
		d = configDir()
	}
	d = filepath.Join(d, "ServerPanel")
	os.MkdirAll(d, 0o700)
	return filepath.Join(d, "minecraft-"+gameVersion+".zip")
}

// open is called with the lock held.
func (g *gameFiles) open() bool {
	if g.zip != nil {
		return true
	}
	z, err := zip.OpenReader(gameFilesPath())
	if err != nil {
		return false
	}
	g.zip, g.files, g.drawn = z, map[string]*zip.File{}, map[string][]byte{}
	for _, f := range z.File {
		g.files[f.Name] = f
	}
	return true
}

func (g *gameFiles) read(name string) []byte {
	f := g.files["assets/minecraft/"+name]
	if f == nil {
		return nil
	}
	r, err := f.Open()
	if err != nil {
		return nil
	}
	defer r.Close()
	b, _ := io.ReadAll(io.LimitReader(r, 16<<20))
	return b
}

// ---------- download ----------

func getMojang(ctx context.Context, url string) (*http.Response, error) {
	if !strings.HasPrefix(url, "https://piston-meta.mojang.com/") && !strings.HasPrefix(url, "https://piston-data.mojang.com/") {
		return nil, errors.New("unexpected address " + url)
	}
	req, err := http.NewRequestWithContext(ctx, "GET", url, nil)
	if err != nil {
		return nil, err
	}
	res, err := http.DefaultClient.Do(req)
	if err == nil && res.StatusCode != 200 {
		res.Body.Close()
		err = errors.New(res.Status)
	}
	return res, err
}

func (g *gameFiles) fetch(ctx context.Context, progress func(float64)) error {
	g.fetching.Lock()
	defer g.fetching.Unlock()
	g.Lock()
	ready := g.open()
	g.Unlock()
	if ready {
		return nil
	}
	ctx, cancel := context.WithTimeout(ctx, 20*time.Minute)
	defer cancel()
	stall := time.AfterFunc(30*time.Second, cancel)
	defer stall.Stop()
	get := func(url string, v any) error {
		res, err := getMojang(ctx, url)
		if err != nil {
			return err
		}
		defer res.Body.Close()
		return json.NewDecoder(io.LimitReader(res.Body, 16<<20)).Decode(v)
	}
	var list struct{ Versions []struct{ ID, URL string } }
	if err := get(gameManifest, &list); err != nil {
		return err
	}
	var ver struct {
		Downloads map[string]struct {
			URL, SHA1 string
			Size      int64
		}
	}
	for _, v := range list.Versions {
		if v.ID == gameVersion {
			if err := get(v.URL, &ver); err != nil {
				return err
			}
		}
	}
	file := ver.Downloads["client"]
	if file.URL == "" || file.Size <= 0 {
		return errors.New("Mojang does not list Minecraft " + gameVersion)
	}
	res, err := getMojang(ctx, file.URL)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	tmp, err := os.CreateTemp(filepath.Dir(gameFilesPath()), "game-*.tmp")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	defer tmp.Close()
	sum, buf, n, last := sha1.New(), make([]byte, 64<<10), int64(0), time.Time{}
	for {
		k, err := res.Body.Read(buf)
		stall.Reset(30 * time.Second)
		n += int64(k)
		sum.Write(buf[:k])
		if _, err := tmp.Write(buf[:k]); err != nil {
			return err
		}
		if time.Since(last) > 150*time.Millisecond {
			last = time.Now()
			progress(float64(n) / float64(file.Size))
		}
		if err == io.EOF {
			break
		}
		if err != nil {
			return err
		}
		if n > file.Size {
			break
		}
	}
	if n != file.Size || hex.EncodeToString(sum.Sum(nil)) != file.SHA1 {
		return errors.New("the download is damaged")
	}
	if err := keepPictures(tmp, n, gameFilesPath()); err != nil {
		return err
	}
	g.Lock()
	defer g.Unlock()
	if !g.open() {
		return errors.New("the pictures can't be read")
	}
	return nil
}

// keepPictures copies what the inventory needs from the game's file into a small one.
func keepPictures(src io.ReaderAt, size int64, dst string) error {
	z, err := zip.NewReader(src, size)
	if err != nil {
		return err
	}
	out, err := os.CreateTemp(filepath.Dir(dst), "pictures-*.tmp")
	if err != nil {
		return err
	}
	defer os.Remove(out.Name())
	defer out.Close()
	w := zip.NewWriter(out)
	for _, f := range z.File {
		for _, p := range []string{"items/", "models/", "textures/item/", "textures/block/", "textures/font/ascii.png",
			"textures/gui/sprites/hud/", "textures/gui/sprites/container/slot/", "textures/entity/chest/",
			"textures/entity/shulker/", "textures/entity/shield/", "textures/entity/banner/", "textures/entity/conduit/",
			"textures/entity/decorated_pot/", "textures/entity/skeleton/", "textures/entity/zombie/", "textures/entity/creeper/",
			"textures/entity/piglin/", "textures/entity/enderdragon/", "textures/entity/player/wide/", "textures/entity/equipment/humanoid"} {
			if strings.HasPrefix(f.Name, "assets/minecraft/"+p) && !strings.HasSuffix(f.Name, "/") {
				if err := w.Copy(f); err != nil {
					return err
				}
				break
			}
		}
	}
	if err := w.Close(); err != nil {
		return err
	}
	if err := out.Close(); err != nil {
		return err
	}
	return os.Rename(out.Name(), dst)
}

// ---------- the game's models ----------

type mat struct{ m [3][3]float64 }
type vec [3]float64

func (a mat) mul(b mat) (c mat) {
	for i := 0; i < 3; i++ {
		for j := 0; j < 3; j++ {
			for k := 0; k < 3; k++ {
				c.m[i][j] += a.m[i][k] * b.m[k][j]
			}
		}
	}
	return
}
func (a mat) apply(v vec) (r vec) {
	for i := 0; i < 3; i++ {
		r[i] = a.m[i][0]*v[0] + a.m[i][1]*v[1] + a.m[i][2]*v[2]
	}
	return
}
func scaling(s vec) mat { return mat{[3][3]float64{{s[0]}, {0, s[1]}, {0, 0, s[2]}}} }
func turn(axis int, deg float64) mat {
	s, c := math.Sincos(deg * math.Pi / 180)
	switch axis {
	case 0:
		return mat{[3][3]float64{{1, 0, 0}, {0, c, -s}, {0, s, c}}}
	case 1:
		return mat{[3][3]float64{{c, 0, s}, {0, 1, 0}, {-s, 0, c}}}
	}
	return mat{[3][3]float64{{c, -s, 0}, {s, c, 0}, {0, 0, 1}}}
}
func quaternion(q []float64) mat {
	if len(q) != 4 {
		return scaling(vec{1, 1, 1})
	}
	x, y, z, w := q[0], q[1], q[2], q[3]
	return mat{[3][3]float64{{1 - 2*(y*y+z*z), 2 * (x*y - z*w), 2 * (x*z + y*w)},
		{2 * (x*y + z*w), 1 - 2*(x*x+z*z), 2 * (y*z - x*w)}, {2 * (x*z - y*w), 2 * (y*z + x*w), 1 - 2*(x*x+y*y)}}}
}

// place is a turn followed by a shift, in sixteenths of a block.
type place struct {
	r mat
	t vec
}

func (p place) apply(v vec) vec {
	v = p.r.apply(v)
	return vec{v[0] + p.t[0], v[1] + p.t[1], v[2] + p.t[2]}
}
func (p place) then(q place) place { return place{q.r.mul(p.r), q.apply(p.t)} }

var here = place{r: scaling(vec{1, 1, 1})}

type transformation struct {
	Left        []float64 `json:"left_rotation"`
	Right       []float64 `json:"right_rotation"`
	Scale       *vec      `json:"scale"`
	Translation vec       `json:"translation"`
}

func (t *transformation) place() place {
	if t == nil {
		return here
	}
	s := vec{1, 1, 1}
	if t.Scale != nil {
		s = *t.Scale
	}
	return place{quaternion(t.Left).mul(scaling(s)).mul(quaternion(t.Right)), vec{16 * t.Translation[0], 16 * t.Translation[1], 16 * t.Translation[2]}}
}

// itemNode is a part of an items/*.json file, which chooses the model by the state of the item.
type itemNode struct {
	Type     string
	Model    json.RawMessage
	Models   []*itemNode
	OnFalse  *itemNode `json:"on_false"`
	Fallback *itemNode
	Property string
	Cases    []struct {
		Model *itemNode
		When  any
	}
	Entries        []struct{ Model *itemNode }
	Base           string
	Tints          []tint
	Transformation *transformation
}
type tint struct {
	Type           string
	Value, Default any
}

type layer struct {
	model   string
	special map[string]any
	tints   []tint
	at      place
}

func short(s string) string { return strings.TrimPrefix(s, "minecraft:") }

func (n *itemNode) layers(at place) []layer {
	if n == nil {
		return nil
	}
	at = n.Transformation.place().then(at)
	switch short(n.Type) {
	case "model":
		var m string
		json.Unmarshal(n.Model, &m)
		return []layer{{model: short(m), tints: n.Tints, at: at}}
	case "special":
		l := layer{model: short(n.Base), at: at}
		json.Unmarshal(n.Model, &l.special)
		return []layer{l}
	case "composite":
		var all []layer
		for _, m := range n.Models {
			all = append(all, m.layers(at)...)
		}
		return all
	case "condition":
		return n.OnFalse.layers(at)
	case "select":
		if short(n.Property) == "display_context" {
			for _, c := range n.Cases {
				if strings.Contains(fmt.Sprint(c.When), "gui") {
					return c.Model.layers(at)
				}
			}
		}
		if n.Fallback == nil && len(n.Cases) > 0 {
			return n.Cases[0].Model.layers(at)
		}
		return n.Fallback.layers(at)
	case "range_dispatch":
		if n.Fallback == nil && len(n.Entries) > 0 {
			return n.Entries[0].Model.layers(at)
		}
		return n.Fallback.layers(at)
	}
	return nil
}

type face struct {
	UV       *[4]float64
	Texture  string
	Rotation int
	Tint     *int `json:"tintindex"`
}
type element struct {
	From, To vec
	Faces    map[string]face
	Rotation *struct {
		Origin  vec
		Axis    string
		Angle   float64
		X, Y, Z float64
		Rescale bool
	}
}
type model struct {
	Parent   string
	Light    string `json:"gui_light"`
	Textures map[string]any
	Elements []element
	Display  map[string]struct {
		Rotation, Translation vec
		Scale                 *vec
	}
	flat bool
}

// model reads a model with everything it takes over from its parents.
func (g *gameFiles) model(name string) *model {
	out := &model{Textures: map[string]any{}}
	for depth := 0; name != "" && depth < 20; depth++ {
		if short(name) == "builtin/generated" {
			out.flat = out.Elements == nil
			break
		}
		var m model
		if json.Unmarshal(g.read("models/"+short(name)+".json"), &m) != nil {
			break
		}
		for k, v := range m.Textures {
			if o, ok := v.(map[string]any); ok {
				v = o["sprite"]
			}
			if _, ok := out.Textures[k]; !ok {
				out.Textures[k] = v
			}
		}
		if out.Elements == nil {
			out.Elements = m.Elements
		}
		if out.Light == "" {
			out.Light = m.Light
		}
		if out.Display == nil {
			out.Display = m.Display
		} else if _, ok := out.Display["gui"]; !ok && m.Display != nil {
			if d, ok := m.Display["gui"]; ok {
				out.Display["gui"] = d
			}
		}
		name = m.Parent
	}
	return out
}

func (m *model) texture(ref string) string {
	for i := 0; i < 10; i++ {
		next, ok := m.Textures[strings.TrimPrefix(ref, "#")].(string)
		if !ok {
			break
		}
		ref = next
	}
	return short(strings.TrimPrefix(ref, "#"))
}

func (g *gameFiles) texture(name string) *image.NRGBA {
	src, err := png.Decode(bytes.NewReader(g.read("textures/" + name + ".png")))
	if err != nil {
		return nil
	}
	b := src.Bounds()
	if b.Dy() > b.Dx() && (strings.HasPrefix(name, "block/") || strings.HasPrefix(name, "item/")) {
		b.Max.Y = b.Min.Y + b.Dx() // the first picture of an animation
	}
	img := image.NewNRGBA(image.Rect(0, 0, b.Dx(), b.Dy()))
	draw.Draw(img, img.Bounds(), src, b.Min, draw.Src)
	return img
}

// ---------- drawing ----------

type quad struct {
	p      [4]vec // top left, bottom left, bottom right, top right
	uv     [4][2]float64
	tex    *image.NRGBA
	tint   uint32
	oneWay bool // not visible from behind
}

type canvas struct {
	img   *image.NRGBA
	depth []float64
	front bool // lit from the front
}

// draw shows quads whose points are in sixteenths of the picture, y up, z towards the eye.
func (c *canvas) draw(quads []quad) {
	mid := func(q quad) float64 { return q.p[0][2] + q.p[2][2] }
	sort.SliceStable(quads, func(i, j int) bool { return mid(quads[i]) < mid(quads[j]) })
	n := c.img.Bounds().Dx()
	k := float64(n) / 16
	for _, q := range quads {
		if q.tex == nil {
			continue
		}
		o := q.p[0]
		a := vec{q.p[3][0] - o[0], q.p[3][1] - o[1], q.p[3][2] - o[2]} // along the top
		b := vec{q.p[1][0] - o[0], q.p[1][1] - o[1], q.p[1][2] - o[2]} // down the side
		normal := vec{b[1]*a[2] - b[2]*a[1], b[2]*a[0] - b[0]*a[2], b[0]*a[1] - b[1]*a[0]}
		size := math.Sqrt(normal[0]*normal[0] + normal[1]*normal[1] + normal[2]*normal[2])
		det := a[0]*b[1] - a[1]*b[0]
		if size == 0 || math.Abs(det) < 1e-9 || q.oneWay && normal[2] <= 0 {
			continue
		}
		sign := 1.0
		if normal[2] < 0 {
			sign = -1
		}
		light := 1.0
		if !c.front {
			light = min(1, .786-.141*sign*normal[0]/size+.247*sign*normal[1]/size)
		}
		x0, y0, x1, y1 := math.Inf(1), math.Inf(1), math.Inf(-1), math.Inf(-1)
		for _, p := range q.p {
			x0, x1, y0, y1 = min(x0, p[0]), max(x1, p[0]), min(y0, p[1]), max(y1, p[1])
		}
		for py := max(0, int((16-y1)*k)); py <= min(n-1, int((16-y0)*k)); py++ {
			for px := max(0, int(x0*k)); px <= min(n-1, int(x1*k)); px++ {
				x, y := (float64(px)+.5)/k-o[0], 16-(float64(py)+.5)/k-o[1]
				s, t := (x*b[1]-y*b[0])/det, (y*a[0]-x*a[1])/det
				if s < 0 || s > 1 || t < 0 || t > 1 {
					continue
				}
				z := o[2] + s*a[2] + t*b[2]
				at := py*n + px
				if z < c.depth[at]-1e-6 {
					continue
				}
				u := q.uv[0][0] + s*(q.uv[3][0]-q.uv[0][0]) + t*(q.uv[1][0]-q.uv[0][0])
				v := q.uv[0][1] + s*(q.uv[3][1]-q.uv[0][1]) + t*(q.uv[1][1]-q.uv[0][1])
				tb := q.tex.Bounds()
				p := q.tex.NRGBAAt(min(tb.Dx()-1, max(0, int(u*float64(tb.Dx())))), min(tb.Dy()-1, max(0, int(v*float64(tb.Dy())))))
				if p.A < 26 {
					continue
				}
				if p.A > 250 {
					c.depth[at] = z
				}
				c.blend(px, py, tinted(p, q.tint, light))
			}
		}
	}
}

func tinted(p color.NRGBA, tint uint32, light float64) color.NRGBA {
	f := func(v uint8, shift uint) uint8 { return uint8(float64(v) * float64(tint>>shift&255) / 255 * light) }
	return color.NRGBA{f(p.R, 16), f(p.G, 8), f(p.B, 0), p.A}
}

func (c *canvas) blend(x, y int, p color.NRGBA) {
	old := c.img.NRGBAAt(x, y)
	a, b := float64(p.A)/255, float64(old.A)/255
	out := a + b*(1-a)
	f := func(n, o uint8) uint8 { return uint8((float64(n)*a + float64(o)*b*(1-a)) / out) }
	c.img.SetNRGBA(x, y, color.NRGBA{f(p.R, old.R), f(p.G, old.G), f(p.B, old.B), uint8(out*255 + .5)})
}

func newCanvas(n int) *canvas {
	c := &canvas{img: image.NewNRGBA(image.Rect(0, 0, n, n)), depth: make([]float64, n*n)}
	for i := range c.depth {
		c.depth[i] = math.Inf(-1)
	}
	return c
}

// half makes the picture half as big, which smooths its edges.
func (c *canvas) half() *image.NRGBA {
	n := c.img.Bounds().Dx() / 2
	out := image.NewNRGBA(image.Rect(0, 0, n, n))
	for y := 0; y < n; y++ {
		for x := 0; x < n; x++ {
			var r, g, b, a int
			for i := 0; i < 4; i++ {
				p := c.img.NRGBAAt(2*x+i&1, 2*y+i>>1)
				r, g, b, a = r+int(p.R)*int(p.A), g+int(p.G)*int(p.A), b+int(p.B)*int(p.A), a+int(p.A)
			}
			if a > 0 {
				out.SetNRGBA(x, y, color.NRGBA{uint8(r / a), uint8(g / a), uint8(b / a), uint8(a / 4)})
			}
		}
	}
	return out
}

// quads of a block-like model.
func (g *gameFiles) elements(m *model, tints func(int) uint32) (out []quad) {
	for _, e := range m.Elements {
		x0, y0, z0, x1, y1, z1 := e.From[0], e.From[1], e.From[2], e.To[0], e.To[1], e.To[2]
		at := here
		if r := e.Rotation; r != nil {
			t := turn(0, r.X).mul(turn(1, r.Y)).mul(turn(2, r.Z))
			if i := strings.Index("xyz", r.Axis); r.Axis != "" && i >= 0 {
				t = turn(i, r.Angle)
				if r.Rescale {
					k := 1 / math.Cos(r.Angle*math.Pi/180)
					s := vec{k, k, k}
					s[i] = 1
					t = t.mul(scaling(s))
				}
			}
			at = place{scaling(vec{1, 1, 1}), vec{-r.Origin[0], -r.Origin[1], -r.Origin[2]}}.then(place{t, r.Origin})
		}
		for side, f := range e.Faces {
			var p [4]vec
			var uv [4]float64
			switch side {
			case "up":
				p, uv = [4]vec{{x0, y1, z0}, {x0, y1, z1}, {x1, y1, z1}, {x1, y1, z0}}, [4]float64{x0, z0, x1, z1}
			case "down":
				p, uv = [4]vec{{x0, y0, z1}, {x0, y0, z0}, {x1, y0, z0}, {x1, y0, z1}}, [4]float64{x0, 16 - z1, x1, 16 - z0}
			case "north":
				p, uv = [4]vec{{x1, y1, z0}, {x1, y0, z0}, {x0, y0, z0}, {x0, y1, z0}}, [4]float64{16 - x1, 16 - y1, 16 - x0, 16 - y0}
			case "south":
				p, uv = [4]vec{{x0, y1, z1}, {x0, y0, z1}, {x1, y0, z1}, {x1, y1, z1}}, [4]float64{x0, 16 - y1, x1, 16 - y0}
			case "west":
				p, uv = [4]vec{{x0, y1, z0}, {x0, y0, z0}, {x0, y0, z1}, {x0, y1, z1}}, [4]float64{z0, 16 - y1, z1, 16 - y0}
			case "east":
				p, uv = [4]vec{{x1, y1, z1}, {x1, y0, z1}, {x1, y0, z0}, {x1, y1, z0}}, [4]float64{16 - z1, 16 - y1, 16 - z0, 16 - y0}
			default:
				continue
			}
			if f.UV != nil {
				uv = *f.UV
			}
			corners := [4][2]float64{{uv[0] / 16, uv[1] / 16}, {uv[0] / 16, uv[3] / 16}, {uv[2] / 16, uv[3] / 16}, {uv[2] / 16, uv[1] / 16}}
			q := quad{tex: g.texture(m.texture(f.Texture)), tint: 0xffffff, oneWay: true}
			if f.Tint != nil {
				q.tint = tints(*f.Tint)
			}
			for i := range p {
				q.p[i], q.uv[i] = at.apply(p[i]), corners[(i+f.Rotation/90)&3]
			}
			out = append(out, q)
		}
	}
	return
}

// box is a part of a creature or a chest. Its six sides are laid out around u, v in one texture of w by h.
func box(tex *image.NRGBA, w, h, u, v float64, x, y, z, dx, dy, dz, grow float64, mirror bool, tint uint32) []quad {
	x0, y0, z0, x1, y1, z1 := x-grow, y-grow, z-grow, x+dx+grow, y+dy+grow, z+dz+grow
	if mirror {
		x0, x1 = x1, x0
	}
	a := [8]vec{{x0, y0, z0}, {x1, y0, z0}, {x1, y1, z0}, {x0, y1, z0}, {x0, y0, z1}, {x1, y0, z1}, {x1, y1, z1}, {x0, y1, z1}}
	side := func(p0, p1, p2, p3 int, u0, v0, u1, v1 float64) quad { // p0 is at the top right
		return quad{p: [4]vec{a[p1], a[p2], a[p3], a[p0]}, tex: tex, tint: tint,
			uv: [4][2]float64{{(u + u0) / w, (v + v0) / h}, {(u + u0) / w, (v + v1) / h}, {(u + u1) / w, (v + v1) / h}, {(u + u1) / w, (v + v0) / h}}}
	}
	return []quad{
		side(5, 4, 0, 1, dz, 0, dz+dx, dz),
		side(2, 3, 7, 6, dz+dx, dz, dz+2*dx, 0),
		side(0, 4, 7, 3, 0, dz, dz, dz+dy),
		side(1, 0, 3, 2, dz, dz, dz+dx, dz+dy),
		side(5, 1, 2, 6, dz+dx, dz, 2*dz+dx, dz+dy),
		side(4, 5, 6, 7, 2*dz+dx, dz, 2*dz+2*dx, dz+dy),
	}
}

var dyes = map[string]uint32{"white": 0xf9fffe, "orange": 0xf9801d, "magenta": 0xc74ebd, "light_blue": 0x3ab3da, "yellow": 0xfed83d,
	"lime": 0x80c71f, "pink": 0xf38baa, "gray": 0x474f52, "light_gray": 0x9d9d97, "cyan": 0x169c9c, "purple": 0x8932b8, "blue": 0x3c44aa,
	"brown": 0x835432, "green": 0x5e7c16, "red": 0xb02e26, "black": 0x1d1d21}

// special draws the items that the game builds in its code instead of in a model file.
func (g *gameFiles) special(s map[string]any) (out []quad) {
	str := func(k string) string { v, _ := s[k].(string); return short(v) }
	add := func(tex string, w, h, u, v, x, y, z, dx, dy, dz float64) {
		out = append(out, box(g.texture("entity/"+tex), w, h, u, v, x, y, z, dx, dy, dz, 0, false, 0xffffff)...)
	}
	switch short(str("type")) {
	case "chest":
		t := "chest/" + str("texture")
		add(t, 64, 64, 0, 19, 1, 0, 1, 14, 10, 14)
		add(t, 64, 64, 0, 0, 1, 9, 1, 14, 5, 14)
		add(t, 64, 64, 0, 0, 7, 7, 15, 2, 4, 1)
	case "shulker_box":
		t := "shulker/" + str("texture")
		add(t, 64, 64, 0, 28, -8, 16, -8, 16, 8, 16)
		add(t, 64, 64, 0, 0, -8, 8, -8, 16, 12, 16)
	case "shield":
		add("shield/shield_base_nopattern", 64, 64, 0, 0, -6, -11, -2, 12, 22, 1)
		add("shield/shield_base_nopattern", 64, 64, 26, 0, -1, -3, -1, 2, 6, 6)
	case "banner":
		add("banner/banner_base", 64, 64, 44, 0, -1, -42, -1, 2, 42, 2)
		add("banner/banner_base", 64, 64, 0, 42, -10, -44, -1, 20, 2, 2)
		out = append(out, box(g.texture("entity/banner/base"), 64, 64, 0, 0, -10, -44, -2, 20, 40, 1, 0, false, dyes[str("color")])...)
	case "conduit":
		add("conduit/base", 32, 16, 0, 0, -3, -3, -3, 6, 6, 6)
	case "decorated_pot":
		t := "decorated_pot/decorated_pot_base"
		add(t, 32, 32, 0, 0, 4, 17, 4, 8, 3, 8)
		add(t, 32, 32, 0, 5, 5, 20, 5, 6, 1, 6)
		pot := model{Elements: []element{{From: vec{1, 0, 1}, To: vec{15, 16, 15}, Faces: map[string]face{}}}, Textures: map[string]any{}}
		for _, f := range []string{"north", "south", "east", "west"} {
			pot.Elements[0].Faces[f] = face{Texture: "entity/decorated_pot/decorated_pot_side"}
		}
		pot.Elements[0].Faces["up"] = face{Texture: "entity/decorated_pot/decorated_pot_base", UV: &[4]float64{0, 6.5, 7, 13.5}}
		out = append(out, g.elements(&pot, nil)...)
	case "head", "player_head":
		tex, h := map[string]string{"skeleton": "skeleton/skeleton", "wither_skeleton": "skeleton/wither_skeleton", "zombie": "zombie/zombie",
			"creeper": "creeper/creeper", "piglin": "piglin/piglin", "": "player/wide/steve"}[str("kind")], 64.0
		switch str("kind") {
		case "skeleton", "wither_skeleton", "creeper":
			h = 32
		case "piglin":
			add(tex, 64, 64, 0, 0, -5, -8, -4, 10, 8, 8)
			add(tex, 64, 64, 31, 1, -2, -4, -5, 4, 4, 1)
			return
		case "dragon":
			t := "enderdragon/dragon"
			add(t, 256, 256, 112, 30, -6, -8, -3, 12, 12, 12) // simplified: head and snout
			add(t, 256, 256, 176, 44, -5, -3, -13, 10, 5, 10)
			return
		}
		add(tex, 64, h, 0, 0, -4, -8, -4, 8, 8, 8)
	}
	return
}

type itemData struct {
	wear   map[string]int
	potion map[string]uint32
}

var items = sync.OnceValue(func() itemData {
	d := itemData{map[string]int{}, map[string]uint32{}}
	for _, l := range strings.Split(itemsTxt, "\n") {
		if f := strings.Fields(l); len(f) == 3 && f[0] == "wear" {
			d.wear[f[1]], _ = strconv.Atoi(f[2])
		} else if len(f) == 3 {
			c, _ := strconv.ParseUint(f[2], 16, 32)
			d.potion[f[1]] = uint32(c)
		}
	}
	return d
})

// names that changed after 1.16
var renamed = map[string]string{"grass": "short_grass", "grass_path": "dirt_path", "chain": "iron_chain", "scute": "turtle_scute"}

// item draws one item. dye is its own colour, or -1: leather armor and potions have one.
func (g *gameFiles) item(id string, dye int) image.Image {
	if n, ok := renamed[id]; ok && g.files["assets/minecraft/items/"+id+".json"] == nil {
		id = n
	}
	var def struct{ Model *itemNode }
	if json.Unmarshal(g.read("items/"+id+".json"), &def) != nil {
		return nil
	}
	layers := def.Model.layers(here)
	c := newCanvas(192)
	var flat *image.NRGBA
	for _, l := range layers {
		m := g.model(l.model)
		tints := func(i int) uint32 {
			if i < 0 || i >= len(l.tints) {
				return 0xffffff
			}
			t := l.tints[i]
			v := t.Value
			switch short(t.Type) {
			case "grass":
				return 0x7cbd6b
			case "constant":
			default:
				if v = t.Default; dye >= 0 {
					return uint32(dye) & 0xffffff
				}
			}
			switch v := v.(type) {
			case float64:
				return uint32(int64(v)) & 0xffffff
			case []any: // red, green, blue from 0 to 1
				var n uint32
				for _, x := range v {
					f, _ := x.(float64)
					n = n<<8 | uint32(f*255)
				}
				return n & 0xffffff
			}
			return 0xffffff
		}
		if m.flat && l.special == nil {
			for i := 0; ; i++ {
				ref, ok := m.Textures["layer"+strconv.Itoa(i)].(string)
				if !ok {
					break
				}
				t := g.texture(m.texture(ref))
				if t == nil {
					continue
				}
				if flat == nil {
					flat = image.NewNRGBA(t.Bounds())
				}
				if t.Bounds() != flat.Bounds() {
					continue
				}
				f, k := canvas{img: flat}, tints(i)
				for y := 0; y < t.Bounds().Dy(); y++ {
					for x := 0; x < t.Bounds().Dx(); x++ {
						if p := t.NRGBAAt(x, y); p.A > 0 {
							f.blend(x, y, tinted(p, k, 1))
						}
					}
				}
			}
			continue
		}
		quads := g.elements(m, tints)
		if l.special != nil {
			quads = g.special(l.special)
		}
		d := m.Display["gui"]
		s := vec{1, 1, 1}
		if d.Scale != nil {
			s = *d.Scale
		}
		view := l.at.then(place{scaling(vec{1, 1, 1}), vec{-8, -8, -8}}).then(place{
			turn(0, d.Rotation[0]).mul(turn(1, d.Rotation[1])).mul(turn(2, d.Rotation[2])).mul(scaling(s)),
			vec{8 + d.Translation[0], 8 + d.Translation[1], d.Translation[2]}})
		for i := range quads {
			for j := range quads[i].p {
				quads[i].p[j] = view.apply(quads[i].p[j])
			}
		}
		c.front = m.Light == "front"
		c.draw(quads)
	}
	if flat != nil {
		return flat
	}
	for i := 3; i < len(c.img.Pix); i += 4 {
		if c.img.Pix[i] != 0 {
			return c.half()
		}
	}
	return nil
}

// figure draws a player with the armor they wear, given as item names for head, chest, legs and feet.
func (g *gameFiles) figure(worn [4]string, dye [4]int) image.Image {
	var quads []quad
	add := func(tex *image.NRGBA, h, u, v, x, y, dx, dy, dz, grow float64, mirror bool, tint uint32) {
		quads = append(quads, box(tex, 64, h, u, v, x, y, -dz/2, dx, dy, dz, grow, mirror, tint)...)
	}
	skin := g.texture("entity/player/wide/steve")
	const white = 0xffffff
	add(skin, 64, 0, 0, -4, -8, 8, 8, 8, 0, false, white)
	add(skin, 64, 32, 0, -4, -8, 8, 8, 8, .5, false, white)
	add(skin, 64, 16, 16, -4, 0, 8, 12, 4, 0, false, white)
	add(skin, 64, 40, 16, -8, 0, 4, 12, 4, 0, false, white)
	add(skin, 64, 32, 48, 4, 0, 4, 12, 4, 0, false, white)
	add(skin, 64, 0, 16, -3.9, 12, 4, 12, 4, 0, false, white)
	add(skin, 64, 16, 48, -.1, 12, 4, 12, 4, 0, false, white)
	for slot, id := range worn {
		mat := id
		if i := strings.LastIndex(id, "_"); i > 0 {
			mat = id[:i]
		}
		mat = map[string]string{"golden": "gold", "turtle": "turtle_scute"}[mat] + map[bool]string{true: mat}[mat != "golden" && mat != "turtle"]
		dir := "entity/equipment/humanoid/"
		if slot == 2 {
			dir = "entity/equipment/humanoid_leggings/"
		}
		for _, over := range []string{"", "_overlay"} {
			tex := g.texture(dir + mat + over)
			if tex == nil {
				continue
			}
			tint := uint32(white)
			if mat == "leather" && over == "" {
				if tint = 0xa06540; dye[slot] >= 0 {
					tint = uint32(dye[slot]) & 0xffffff
				}
			}
			switch slot {
			case 0:
				add(tex, 32, 0, 0, -4, -8, 8, 8, 8, 1, false, tint)
			case 1:
				add(tex, 32, 16, 16, -4, 0, 8, 12, 4, 1.01, false, tint)
				add(tex, 32, 40, 16, -8, 0, 4, 12, 4, 1, false, tint)
				add(tex, 32, 40, 16, 4, 0, 4, 12, 4, 1, true, tint)
			case 2:
				add(tex, 32, 16, 16, -4, 0, 8, 12, 4, .51, false, tint)
				fallthrough
			case 3:
				grow := map[int]float64{2: .5, 3: 1}[slot]
				add(tex, 32, 0, 16, -3.9, 12, 4, 12, 4, grow, false, tint)
				add(tex, 32, 0, 16, -.1, 12, 4, 12, 4, grow, true, tint)
			}
		}
	}
	view := place{scaling(vec{.44, -.44, -.44}), vec{0, 3.4, 0}}.then(place{turn(0, 8).mul(turn(1, 18)), vec{8, 8, 0}})
	for i := range quads {
		for j := range quads[i].p {
			quads[i].p[j] = view.apply(quads[i].p[j])
		}
	}
	c := newCanvas(640)
	c.draw(quads)
	return c.half()
}

// ---------- requests ----------

func (a *App) iconRoutes(mux *http.ServeMux) {
	g := &a.game
	mux.HandleFunc("GET /api/icons", func(w http.ResponseWriter, r *http.Request) {
		g.Lock()
		defer g.Unlock()
		reply200(w, map[string]any{"ready": g.open(), "wear": items().wear})
	})
	mux.HandleFunc("POST /api/icons", func(w http.ResponseWriter, r *http.Request) {
		drain(r)
		err := g.fetch(context.WithoutCancel(r.Context()), func(p float64) { a.broadcast(map[string]any{"event": "icons", "progress": p}) })
		if err != nil {
			fail(w, 502, &UserError{"icons", "The item pictures could not be downloaded from Mojang, so names are shown instead.", err.Error()})
			return
		}
		reply200(w, true)
	})
	mux.HandleFunc("GET /api/icon", func(w http.ResponseWriter, r *http.Request) {
		q := r.URL.Query()
		num := func(k string) int {
			if n, err := strconv.Atoi(q.Get(k)); err == nil {
				return n & 0xffffff
			}
			return -1
		}
		g.Lock()
		defer g.Unlock()
		if !g.open() {
			http.NotFound(w, r)
			return
		}
		key := q.Encode()
		b, ok := g.drawn[key]
		if !ok {
			var img image.Image
			switch {
			case q.Has("sprite"):
				if t := g.texture("gui/sprites/" + q.Get("sprite")); t != nil {
					img = t
				}
			case q.Has("font"):
				if t := g.texture("font/ascii"); t != nil {
					img = t
				}
			case q.Has("figure"):
				img = g.figure([4]string{q.Get("head"), q.Get("chest"), q.Get("legs"), q.Get("feet")}, [4]int{num("headc"), num("chestc"), num("legsc"), num("feetc")})
			default:
				dye := num("color")
				if c, ok := items().potion[q.Get("potion")]; ok && dye < 0 {
					dye = int(c)
				}
				img = g.item(q.Get("id"), dye)
			}
			if img != nil {
				var out bytes.Buffer
				png.Encode(&out, img)
				b = out.Bytes()
			}
			if len(g.drawn) > 5000 {
				g.drawn = map[string][]byte{}
			}
			g.drawn[key] = b
		}
		if b == nil {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Content-Type", "image/png")
		w.Header().Set("Cache-Control", "private, max-age=86400")
		w.Write(b)
	})
}
