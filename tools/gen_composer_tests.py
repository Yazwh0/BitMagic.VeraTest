"""Generates the composer tests: tests/composer_*. The active area (HSTART, HSTOP, VSTART, VSTOP), the border colour
and scaling, with layers and sprites, on pseudo-random VRAM like the layer tests. The frame is compared with the
emulator's.

    python tools/gen_composer_tests.py
"""
import os
import random
import shutil

import gen_layer_tests as g
import gen_sprite_tests as gs


def configs():
    rng = random.Random(1280)
    out = []

    def add(name, text, dc1, hscale=128, vscale=128, sprites=True):
        l0, l1 = gs.light_layer(rng), gs.light_layer(rng)
        spr = gs.within_budget(rng, [gs.sprite(rng, x=rng.randrange(-64, 576)) for _ in range(32)]) if sprites else None
        cfg = dict(l0=l0, l1=l1, seed=rng.randrange(1, 65536), dc1=dc1, border=rng.randrange(1, 256),
                   hscale=hscale, vscale=vscale)
        if spr:
            cfg.update(sprites=gs.table(spr), sprites_text="32 random sprites")
        out.append((name, text, cfg))

    add("composer_full", "The whole screen active, a border colour that doesn't show.", (0, 160, 0, 240))
    add("composer_border", "A border all round.", (10, 150, 20, 220))
    add("composer_left_right", "Border left and right only.", (40, 120, 0, 240))
    add("composer_top_bottom", "Border top and bottom only.", (0, 160, 60, 180))
    add("composer_odd", "Odd edges.", (7, 133, 13, 227))
    add("composer_empty", "HSTART after HSTOP: all border.", (100, 50, 0, 240))
    add("composer_empty_v", "VSTART after VSTOP: all border.", (0, 160, 200, 100))
    add("composer_past_edges", "HSTOP and VSTOP past the screen.", (20, 255, 30, 255))
    for i in range(3):
        hs, he = sorted(rng.sample(range(0, 161), 2))
        vs, ve = sorted(rng.sample(range(0, 241), 2))
        add(f"composer_random_{i}", "A random active area.", (hs, he, vs, ve))
    add("composer_scaled", "A border, scaled 2x.", (10, 150, 20, 220), 64, 64)
    add("composer_scaled_odd", "A border, scaled H 100, V 77.", (13, 141, 17, 201), 100, 77)
    add("composer_scaled_up", "A border, scaled H 200, V 200.", (13, 141, 17, 201), 200, 200)
    return out


def main():
    for name in os.listdir(g.TESTS):
        if name.startswith("composer_"):
            shutil.rmtree(os.path.join(g.TESTS, name))
    for name, text, cfg in configs():
        folder = os.path.join(g.TESTS, name)
        os.makedirs(os.path.join(folder, "src"))
        open(os.path.join(folder, "project.json"), "w", newline="\n").write(
            '{\n  "source": "src/main.bmasm",\n  "outputFolder": "app",\n  "compileOptions": { "binFolder": "bin", "rebuild": true }\n}\n')
        open(os.path.join(folder, "src", "main.bmasm"), "w", newline="\n").write(g.program(name, text, cfg))
    print(f"{len(configs())} composer tests")


if __name__ == "__main__":
    main()
