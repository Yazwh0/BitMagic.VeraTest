"""Generates the sprite tests: tests/sprite_*. Like the layer tests (tools/gen_layer_tests.py), VRAM and the palette are
pseudo-random, and on top the 128 sprites get attributes chosen for each test: sizes, depths, flips, Z depths, palette
offsets and positions, including off the edges. The frame is compared with the emulator's.

    python tools/gen_sprite_tests.py

Generated folders are replaced; others in tests/ are left alone.
"""
import os
import random
import shutil

import gen_layer_tests as g

SIZE = {0: 8, 1: 16, 2: 32, 3: 64}


def sprite(rng, w=None, h=None, depth8=None, z=None, x=None, y=None, hflip=None, vflip=None, pal=None):
    """One sprite's 8 attribute bytes; anything not given is random. Positions are 10 bits, so -64 is 960."""
    w = rng.randrange(4) if w is None else w
    h = rng.randrange(4) if h is None else h
    addr = rng.randrange(1 << 12)                       # address bits 16:5
    x = rng.randrange(-64, 640) if x is None else x
    y = rng.randrange(-64, 480) if y is None else y
    z = rng.choice((1, 2, 3)) if z is None else z
    return [addr & 0xFF, (addr >> 8) | ((rng.randrange(2) if depth8 is None else depth8) << 7),
            x & 0xFF, (x >> 8) & 3, y & 0xFF, (y >> 8) & 3,
            (rng.randrange(16) << 4) | (z << 2) | ((rng.randrange(2) if vflip is None else vflip) << 1) |
            (rng.randrange(2) if hflip is None else hflip),
            (h << 6) | (w << 4) | (rng.randrange(16) if pal is None else pal)]


SPRITE_LIMIT = ("Sprites over VERA's 798 clock render time on a line: the emulator's sprite timing is approximate\n"
                "VERA as designed: the sprite renderer stops where it is when the line's time runs out\n")


def line_load(sprites):
    """Roughly how much of a line's sprite render time the busiest line uses: each sprite on a line costs about its
    width in clocks, plus its fetches and finding it."""
    load = [0] * 1024
    for s in sprites:
        z, h, w = (s[6] >> 2) & 3, 8 << (s[7] >> 6), 8 << ((s[7] >> 4) & 3)
        if z == 0:
            continue
        y = s[4] | (s[5] << 8)
        for line in range(y, y + h):
            load[line & 1023] += w + 16
    return max(load[:512])


def within_budget(rng, sprites, limit=400):
    """Moves sprites to other lines, or turns them off, until no line is near the render time limit."""
    for i, s in enumerate(sprites):
        for _ in range(30):
            if line_load(sprites[:i + 1]) <= limit:
                break
            y = rng.randrange(-64, 480) & 1023
            s[4], s[5] = y & 0xFF, y >> 8
        else:
            s[6] &= ~0x0C                               # Z depth 0: off
    return sprites


def table(sprites):
    out = []
    for s in sprites:
        out += s
    return out + [0] * (1024 - len(out))


def light_layer(rng):
    """A layer that leaves the sprites plenty of VRAM time: 1bpp or 2bpp tiles."""
    return g.tile_layer(rng, depth=rng.randrange(2))


def configs():
    rng = random.Random(64)
    out = []

    def add(name, text, sprites, l0=None, l1=None, overload=False, **kw):
        if not overload:
            sprites = within_budget(rng, sprites)
        cfg = dict(overload=overload, l0=l0, l1=l1, seed=rng.randrange(1, 65536), sprites=table(sprites), sprites_text=text, **kw)
        out.append((name, text, cfg))

    # everything random, with and without layers
    for i in range(4):
        add(f"sprite_random_{i}", "128 sprites, all attributes random.", [sprite(rng) for _ in range(128)],
            light_layer(rng) if i & 1 else None, light_layer(rng) if i & 2 else None)
    # every size, a few of each depth, spread over the screen
    for w in range(4):
        for h in range(4):
            add(f"sprite_size_{SIZE[w]}x{SIZE[h]}", f"Sprites {SIZE[w]}x{SIZE[h]}, 4bpp and 8bpp.",
                [sprite(rng, w=w, h=h, depth8=i & 1) for i in range(12)])
    # Z depths against both layers: 1 behind both, 2 between, 3 in front
    add("sprite_z_layers", "Z depths 1, 2 and 3 against both layers.", [sprite(rng, z=1 + i % 3) for i in range(48)],
        light_layer(rng), light_layer(rng))
    add("sprite_z0", "Z depth 0: sprites off.", [sprite(rng, z=0) for _ in range(64)], light_layer(rng), None)
    # one depth at a time, with flips and palette offsets
    add("sprite_4bpp", "4bpp sprites, flips and palette offsets.", [sprite(rng, depth8=0) for _ in range(40)])
    add("sprite_8bpp", "8bpp sprites, flips and palette offsets.", [sprite(rng, depth8=1) for _ in range(40)])
    # off the edges: positions wrapping past 1023, and partly off the right and bottom
    edges = [sprite(rng, x=rng.choice((-60, -8, -1, 600, 630, 639)), y=rng.choice((-60, -8, -1, 440, 470, 479)))
             for _ in range(40)]
    add("sprite_edges", "Sprites over every edge of the screen.", edges)
    # priority: overlapping sprites, earlier sprites in front
    add("sprite_overlap", "Overlapping sprites: the lowest numbered in front.",
        [sprite(rng, x=300 + rng.randrange(40), y=200 + rng.randrange(40), z=3) for _ in range(6)])
    add("sprite_overload", "32 overlapping sprites: more than the line's render time.",
        [sprite(rng, x=300 + rng.randrange(40), y=200 + rng.randrange(40), z=3) for _ in range(32)], overload=True)
    # scaled
    for hs, vs in ((64, 64), (37, 101), (200, 255)):
        # sprites kept inside the 640 pixels: past that, the line buffer is never cleared, and scaled up VERA shows what
        # was last drawn there right of the picture, which depends on history the emulator doesn't share
        add(f"sprite_scale_{hs}_{vs}", f"Sprites, scaled H {hs}, V {vs}.", [sprite(rng, x=rng.randrange(-64, 576)) for _ in range(64)],
            light_layer(rng), None, hscale=hs, vscale=vs)
    # more sprite pixels on a line than VERA can draw: big sprites all on the same lines
    add("sprite_line_limit", "64 sprites 64x64 on the same lines: more than VERA draws on a line.",
        [sprite(rng, w=3, h=3, y=200 + rng.randrange(16)) for _ in range(64)], overload=True)
    return out


def main():
    for name in os.listdir(g.TESTS):
        if name.startswith("sprite_"):
            shutil.rmtree(os.path.join(g.TESTS, name))
    for name, text, cfg in configs():
        folder = os.path.join(g.TESTS, name)
        os.makedirs(os.path.join(folder, "src"))
        open(os.path.join(folder, "project.json"), "w", newline="\n").write(
            '{\n  "source": "src/main.bmasm",\n  "outputFolder": "app",\n  "compileOptions": { "binFolder": "bin", "rebuild": true }\n}\n')
        open(os.path.join(folder, "src", "main.bmasm"), "w", newline="\n").write(g.program(name, text, cfg))
        if cfg["overload"]:
            open(os.path.join(folder, "hw-limit"), "w", newline="\n").write(SPRITE_LIMIT)
    print(f"{len(configs())} sprite tests")


if __name__ == "__main__":
    main()
