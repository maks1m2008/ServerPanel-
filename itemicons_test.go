package main

import (
	"archive/zip"
	"bytes"
	"image"
	"image/color"
	"image/png"
	"os"
	"path/filepath"
	"testing"
)

// madeUpGame has one block, one tool with a tinted second layer, and a box that needs code to draw.
func madeUpGame(t *testing.T) *gameFiles {
	pic := func(c color.NRGBA) string {
		m := image.NewNRGBA(image.Rect(0, 0, 16, 16))
		for i := 0; i < 256; i++ {
			m.SetNRGBA(i%16, i/16, c)
		}
		var b bytes.Buffer
		png.Encode(&b, m)
		return b.String()
	}
	var b bytes.Buffer
	w := zip.NewWriter(&b)
	w.Create("assets/minecraft/textures/block/")
	for name, data := range map[string]string{
		"items/rock.json":                     `{"model":{"type":"minecraft:model","model":"minecraft:block/rock"}}`,
		"items/tool.json":                     `{"model":{"type":"minecraft:condition","on_true":{"type":"minecraft:empty"},"on_false":{"type":"minecraft:model","model":"minecraft:item/tool","tints":[{"type":"minecraft:dye","default":-65536}]}}}`,
		"items/shulker_box.json":              `{"model":{"type":"minecraft:special","base":"block/block","model":{"type":"minecraft:shulker_box","texture":"minecraft:shulker"},"transformation":{"left_rotation":[1,0,0,0],"scale":[1,1,1],"translation":[0.5,1.5,0.5]}}}`,
		"items/loop.json":                     `{"model":{"type":"minecraft:model","model":"minecraft:item/loop"}}`,
		"models/item/loop.json":               `{"parent":"item/loop","textures":{"layer0":"#layer0"}}`,
		"models/block/block.json":             `{"gui_light":"side","display":{"gui":{"rotation":[30,225,0],"scale":[0.625,0.625,0.625]}}}`,
		"models/block/rock.json":              `{"parent":"minecraft:block/block","textures":{"all":{"sprite":"block/rock"}},"elements":[{"from":[0,0,0],"to":[16,16,16],"faces":{"up":{"texture":"#all"},"north":{"texture":"#all"},"east":{"texture":"#all"},"south":{"texture":"#all"},"west":{"texture":"all"}}}]}`,
		"models/item/tool.json":               `{"parent":"item/generated","textures":{"layer0":"item/tool"}}`,
		"models/item/generated.json":          `{"parent":"builtin/generated"}`,
		"textures/block/rock.png":             pic(color.NRGBA{200, 200, 200, 255}),
		"textures/item/tool.png":              pic(color.NRGBA{255, 255, 255, 255}),
		"textures/entity/shulker/shulker.png": pic(color.NRGBA{100, 0, 100, 255}),
		"sounds/huge.ogg":                     "not needed",
	} {
		f, _ := w.Create("assets/minecraft/" + name)
		f.Write([]byte(data))
	}
	w.Close()
	t.Setenv("XDG_CACHE_HOME", t.TempDir())
	t.Setenv("LocalAppData", os.Getenv("XDG_CACHE_HOME"))
	if err := keepPictures(bytes.NewReader(b.Bytes()), int64(b.Len()), gameFilesPath()); err != nil {
		t.Fatal(err)
	}
	if l, _ := filepath.Glob(filepath.Join(filepath.Dir(gameFilesPath()), "*.tmp")); len(l) > 0 {
		t.Error("left behind:", l)
	}
	g := &gameFiles{}
	if !g.open() {
		t.Fatal("pictures not found")
	}
	t.Cleanup(func() { g.zip.Close() })
	return g
}

func TestIconDrawing(t *testing.T) {
	g := madeUpGame(t)
	if g.files["assets/minecraft/sounds/huge.ogg"] != nil {
		t.Error("kept a file that is not needed")
	}
	at := func(m image.Image, x, y float64) color.NRGBA {
		n := float64(m.Bounds().Dx())
		return color.NRGBAModel.Convert(m.At(int(x*n), int(y*n))).(color.NRGBA)
	}
	rock := g.item("rock", -1)
	top, left, right, corner := at(rock, .5, .25), at(rock, .25, .6), at(rock, .75, .6), at(rock, .02, .02)
	if !(top.R > left.R && left.R > right.R && right.R > 0 && corner.A == 0) {
		t.Error("block: top, left, right, corner:", top, left, right, corner)
	}
	if p := at(g.item("tool", -1), .5, .5); p != (color.NRGBA{255, 0, 0, 255}) {
		t.Error("default colour:", p)
	}
	if p := at(g.item("tool", 0x0000ff), .5, .5); p != (color.NRGBA{0, 0, 255, 255}) {
		t.Error("own colour:", p)
	}
	if p := at(g.item("shulker_box", -1), .5, .5); p.A != 255 || p.G != 0 {
		t.Error("shulker box:", p)
	}
	for _, id := range []string{"loop", "unknown", "../items/rock/x"} {
		if g.item(id, -1) != nil {
			t.Error("a picture for", id)
		}
	}
}
