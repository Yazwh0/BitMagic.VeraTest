"""Generates the layer tests: tests/layer_*. Each fills VRAM and the palette with pseudo-random data, so every tile
index, flip bit, palette offset and pixel value turns up, sets both layers and the scaling to one configuration, and
compares the frame with the emulator's.

    python tools/gen_layer_tests.py

Generated folders are replaced; others in tests/ are left alone. The configurations are listed at the bottom.
"""
import os
import random
import shutil

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
TESTS = os.path.join(ROOT, "tests")

DEPTH = {0: "1bpp", 1: "2bpp", 2: "4bpp", 3: "8bpp"}
MAP = {0: 32, 1: 64, 2: 128, 3: 256}


def describe(layer):
    if layer is None:
        return "off"
    depth = DEPTH[layer["depth"]]
    if layer["bitmap"]:
        width = 640 if layer["tilebase"] & 1 else 320
        return f"{depth} bitmap {width} wide at ${(layer['tilebase'] >> 2) << 11:05X}, palette offset {layer['hscroll'] >> 8}"
    tw = 16 if layer["tilebase"] & 1 else 8
    th = 16 if layer["tilebase"] & 2 else 8
    t256 = ", T256C" if layer["t256c"] else ""
    return (f"{depth} tiles {tw}x{th}{t256}, map {MAP[layer['mapw']]}x{MAP[layer['maph']]} at ${layer['mapbase'] << 9:05X}, "
            f"tiles at ${(layer['tilebase'] >> 2) << 11:05X}, scroll {layer['hscroll']},{layer['vscroll']}")


def tile_layer(rng, depth=None, size=None, mapw=None, maph=None, t256c=None):
    """A tile layer with anything not given chosen at random."""
    size = rng.randrange(4) if size is None else size
    return {"bitmap": 0, "depth": rng.randrange(4) if depth is None else depth,
            "mapw": rng.randrange(4) if mapw is None else mapw, "maph": rng.randrange(4) if maph is None else maph,
            "t256c": rng.randrange(2) if t256c is None else t256c,
            "mapbase": rng.randrange(256), "tilebase": (rng.randrange(64) << 2) | size,
            "hscroll": rng.randrange(4096), "vscroll": rng.randrange(4096)}


def bitmap_layer(rng, depth=None, wide=None, offset=None):
    wide = rng.randrange(2) if wide is None else wide
    return {"bitmap": 1, "depth": rng.randrange(4) if depth is None else depth, "mapw": 0, "maph": 0, "t256c": 0,
            "mapbase": rng.randrange(256), "tilebase": (rng.randrange(64) << 2) | wide,
            "hscroll": ((rng.randrange(16) if offset is None else offset) << 8) | rng.randrange(256),
            "vscroll": rng.randrange(4096)}


def layer_writes(base, layer):
    config = (layer["maph"] << 6) | (layer["mapw"] << 4) | (layer["t256c"] << 3) | (layer["bitmap"] << 2) | layer["depth"]
    values = [config, layer["mapbase"], layer["tilebase"], layer["hscroll"] & 0xFF, layer["hscroll"] >> 8,
              layer["vscroll"] & 0xFF, layer["vscroll"] >> 8]
    return [(base + i, v) for i, v in enumerate(values)]


HW_LIMIT = ("Layer 1 8bpp tiles 8 pixels wide: with layer 0 on, layer 1 cannot fetch a line in time\n"
            "VERA as designed: layer 1 gets VRAM after layer 0, and these tiles need every cycle of the line\n")


def starved(cfg):
    """Layer 1 with 8bpp tiles 8 pixels wide needs all 800 clocks of a line to itself (a 4 clock fetch per 4 pixels,
    and a map fetch every 16), so with layer 0 taking any VRAM cycles it doesn't finish its line. The emulator doesn't
    model that, so these tests are checked against a baseline only."""
    l0, l1 = cfg["l0"], cfg["l1"]
    return bool(l0 and l1 and not l1["bitmap"] and l1["depth"] == 3 and not (l1["tilebase"] & 1))


def program(name, text, cfg):
    l0, l1 = cfg["l0"], cfg["l1"]
    enables = (0x10 if l0 else 0) | (0x20 if l1 else 0) | (0x40 if cfg.get("sprites") else 0)
    writes = [(0x9F25, 0x00), (0x9F29, 0x01 | enables), (0x9F2A, cfg.get("hscale", 128)), (0x9F2B, cfg.get("vscale", 128)),
              (0x9F2C, cfg.get("border", 0))]
    if cfg.get("dc1"):
        # DCSEL 1: HSTART, HSTOP (/4), VSTART, VSTOP (/2)
        writes += [(0x9F25, 0x02)] + [(0x9F29 + i, v) for i, v in enumerate(cfg["dc1"])] + [(0x9F25, 0x00)]
    if l0:
        writes += layer_writes(0x9F2D, l0)
    if l1:
        writes += layer_writes(0x9F34, l1)
    regs = "\n".join(f"    lda #${v:02X}\n    sta ${a:04X}" for a, v in writes)
    sprites = cfg.get("sprites")
    sprite_copy = sprite_table = ""
    if sprites:
        # copy the attribute table to $1FC00, a page at a time
        sprite_copy = "\n    ; the sprite attributes, from sprite_table\n    stz $9F20\n    lda #$FC\n    sta $9F21\n    lda #$11\n    sta $9F22\n"
        for page in range(4):
            sprite_copy += f"    ldy #0\n.sprite_copy{page}:\n    lda sprite_table+{page * 256},y\n    sta $9F23\n    iny\n    bne sprite_copy{page}\n"
        sprite_table = "\n.sprite_table:\n" + "\n".join("    .byte " + ",".join(f"${b:02X}" for b in sprites[i:i + 16]) for i in range(0, 1024, 16)) + "\n"
    seed = cfg["seed"]
    between = ("\n    ; what's being tested: the RTL makes the same accesses on the same cycles, and checks every read\n"
               + cfg["between"] + "\n") if cfg.get("between") else ""
    return f"""import BM="bm.bmasm";

// {text}
// Generated by tools/gen_layer_tests.py.
//
//   layer 0: {describe(l0)}
//   layer 1: {describe(l1)}
//   scale: H {cfg.get('hscale', 128)}, V {cfg.get('vscale', 128)}{chr(10) + '//   active area: HSTART ' + str(cfg['dc1'][0] * 4) + ', HSTOP ' + str(cfg['dc1'][1] * 4) + ', VSTART ' + str(cfg['dc1'][2] * 2) + ', VSTOP ' + str(cfg['dc1'][3] * 2) + ', border colour ' + str(cfg.get('border', 0)) if cfg.get('dc1') else ''}{chr(10) + '//   sprites: ' + cfg['sprites_text'] if cfg.get('sprites') else ''}
//
// VRAM $00000-$1F8FF and the palette are filled with pseudo-random bytes (seed ${seed:04X}), and the sprite attributes
// cleared. The first STP is the starting state; after waiting two frames, the second STP's screen is the reference.

BM.X16Header();

    sei                 ; keep the KERNAL's interrupt handler away from VERA
    stz $9F25
    stz $9F29           ; output off while VRAM is filled

    ; VRAM $00000-$1F8FF: 505 pages of pseudo-random bytes
    stz $9F20
    stz $9F21
    lda #$10            ; increment 1
    sta $9F22
    lda #${seed & 0xFF:02X}
    sta $22
    lda #${seed >> 8:02X}
    sta $23
    lda #$F9
    sta $24
    lda #$01
    sta $25
.fill_page:
    ldx #0
.fill_byte:
    jsr rng
    sta $9F23
    dex
    bne fill_byte
    lda $24
    bne fill_low
    dec $25
.fill_low:
    dec $24
    lda $24
    ora $25
    bne fill_page

    ; the palette, $1FA00-$1FBFF: 512 pseudo-random bytes
    stz $9F20
    lda #$FA
    sta $9F21
    lda #$11            ; bank 1, increment 1
    sta $9F22
    ldy #2
.palette_page:
    ldx #0
.palette_byte:
    jsr rng
    sta $9F23
    dex
    bne palette_byte
    dey
    bne palette_page

    ; the sprite attributes, $1FC00-$1FFFF: cleared
    ldy #4
.sprite_page:
    ldx #0
.sprite_byte:
    stz $9F23
    dex
    bne sprite_byte
    dey
    bne sprite_page

{sprite_copy}
{regs}

    ; wait for vertical blank, so the line the emulator is drawing when it stops for the snapshot is off screen
    lda #$01
    sta $9F27           ; clear the VSYNC flag
.wait_vsync:
    lda $9F27
    and #$01
    beq wait_vsync

    stp                 ; starting state
{between}
    ; two and a half frames (about 330,000 cycles), so the emulator's screen is all drawn with these settings
    ldy #0
    ldx #0
.wait:
    dex
    bne wait
    dey
    bne wait

    stp                 ; reference
    rts

; 16-bit xorshift (7, 9, 8): the next pseudo-random byte in A
.rng:
    lda $23
    lsr
    lda $22
    ror
    eor $23
    sta $23
    ror
    eor $22
    sta $22
    eor $23
    sta $23
    rts
{sprite_table}"""


def configs():
    rng = random.Random(16)
    out = []

    def add(name, text, l0, l1, starve=False, **kw):
        cfg = dict(l0=l0, l1=l1, seed=rng.randrange(1, 65536), **kw)
        if starved(cfg) and not starve:
            l1["tilebase"] |= 1     # 16 wide: 8 wide can't keep up with layer 0 on (see starved)
        out.append((name, text, cfg))

    # every depth with every tile size, on layer 0; layer 1 anything
    for depth in range(4):
        for size in range(4):
            w, h = (16 if size & 1 else 8), (16 if size & 2 else 8)
            add(f"layer_tile_{DEPTH[depth]}_{w}x{h}", f"Tiles: {DEPTH[depth]}, {w}x{h}.",
                tile_layer(rng, depth=depth, size=size), tile_layer(rng))
    # every map size, on layer 1
    for mapw in range(4):
        for maph in range(4):
            add(f"layer_map_{MAP[mapw]}x{MAP[maph]}", f"Tile map {MAP[mapw]}x{MAP[maph]}.",
                tile_layer(rng), tile_layer(rng, mapw=mapw, maph=maph))
    # text modes: 1bpp tiles with and without T256C, on both layers
    for t in range(2):
        add(f"layer_text{'_t256c' if t else ''}", f"1bpp tiles (text){', with T256C' if t else ''}.",
            tile_layer(rng, depth=0, size=0, t256c=t), tile_layer(rng, depth=0, t256c=t))
    # bitmaps: every depth, both widths, a palette offset; on layer 0, then layer 1
    for depth in range(4):
        for wide in range(2):
            add(f"layer_bitmap_{DEPTH[depth]}_{640 if wide else 320}", f"Bitmap: {DEPTH[depth]}, {640 if wide else 320} wide.",
                bitmap_layer(rng, depth=depth, wide=wide), tile_layer(rng))
            add(f"layer_bitmap_l1_{DEPTH[depth]}_{640 if wide else 320}",
                f"Bitmap on layer 1: {DEPTH[depth]}, {640 if wide else 320} wide.",
                tile_layer(rng), bitmap_layer(rng, depth=depth, wide=wide))
    # both layers bitmaps
    add("layer_bitmap_both", "Bitmaps on both layers.", bitmap_layer(rng, depth=3, wide=1), bitmap_layer(rng, depth=2, wide=1))
    # the heaviest case: both layers 8bpp with the widest tiles and maps, 1:1
    add("layer_heaviest", "Both layers 8bpp tiles, 16x16, at 1:1.", tile_layer(rng, depth=3, size=3), tile_layer(rng, depth=3, size=3))
    # layer 1 short of VRAM time: 8bpp tiles 8 pixels wide, with layer 0 light, heavy, and a bitmap
    for name, text, l0 in (("layer_starved_l0_text", "Layer 1 starved: 8bpp 8x8 tiles, under 1bpp text.", tile_layer(rng, depth=0, size=0)),
                           ("layer_starved_l0_8bpp", "Layer 1 starved: 8bpp 8x8 tiles, under 8bpp 16x16 tiles.", tile_layer(rng, depth=3, size=3)),
                           ("layer_starved_l0_bitmap", "Layer 1 starved: 8bpp 8x16 tiles, under a 4bpp bitmap.", bitmap_layer(rng, depth=2))):
        add(name, text, l0, tile_layer(rng, depth=3, size=2 if "bitmap" in name else 0), starve=True)
    # one layer, or none
    add("layer_only_l0", "Layer 0 only.", tile_layer(rng), None)
    add("layer_only_l1", "Layer 1 only.", None, tile_layer(rng))
    add("layer_none", "No layers: the border colour everywhere.", None, None, border=0x5A)
    # scaling
    for hs, vs in ((64, 64), (32, 32), (1, 1), (37, 101), (127, 129), (129, 127), (200, 255), (255, 200), (128, 64), (64, 128)):
        add(f"layer_scale_{hs}_{vs}", f"Scaling: H {hs}, V {vs}.", tile_layer(rng), tile_layer(rng), hscale=hs, vscale=vs)
    for hs in (32, 64, 200):
        add(f"layer_scale_bitmap_{hs}", f"Scaling a bitmap: H {hs}, V {hs}.", bitmap_layer(rng), tile_layer(rng), hscale=hs, vscale=hs)
    return out


def main():
    for name in os.listdir(TESTS):
        if name.startswith("layer_"):
            shutil.rmtree(os.path.join(TESTS, name))
    for name, text, cfg in configs():
        folder = os.path.join(TESTS, name)
        os.makedirs(os.path.join(folder, "src"))
        open(os.path.join(folder, "project.json"), "w", newline="\n").write(
            '{\n  "source": "src/main.bmasm",\n  "outputFolder": "app",\n  "compileOptions": { "binFolder": "bin", "rebuild": true }\n}\n')
        open(os.path.join(folder, "src", "main.bmasm"), "w", newline="\n").write(program(name, text, cfg))
        if starved(cfg):  # only the layer_starved_ tests now
            open(os.path.join(folder, "hw-limit"), "w", newline="\n").write(HW_LIMIT)
    print(f"{len(configs())} layer tests")


if __name__ == "__main__":
    main()
