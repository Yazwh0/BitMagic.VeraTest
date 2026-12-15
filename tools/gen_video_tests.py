"""Generates the video output tests: tests/video_*. VERA's composite (NTSC) and RGB modes, with and without chroma
and interlace, and VGA with interlace set. In the composite modes the VGA pins carry luma, chroma and sync at NTSC
timing, so there's no VGA frame to capture: the bench records the pins for two frames and the result is compared with
a baseline (marked by a 'composite' file). The VGA test with interlace has a frame as usual.

    python tools/gen_video_tests.py
"""
import os
import random
import shutil

import gen_layer_tests as g
import gen_sprite_tests as gs
from gen_bus_tests import Prog

# DC_VIDEO: bits 1:0 output mode (1 VGA, 2 NTSC composite, 3 RGB), bit 2 chroma off, bit 3 interlace (240p off)
MODES = {"ntsc": 2, "rgb": 3}


def configs():
    rng = random.Random(525)
    out = []

    def add(name, text, dc_video, composite):
        l0, l1 = gs.light_layer(rng), gs.light_layer(rng)
        spr = gs.within_budget(rng, [gs.sprite(rng, x=rng.randrange(-64, 576)) for _ in range(24)])
        p = Prog()
        p.ctrl(0)
        p.w(0x9F29, dc_video | 0x70)        # layers and sprites on
        cfg = dict(l0=l0, l1=l1, seed=rng.randrange(1, 65536), between=p.text(), sprites=gs.table(spr),
                   sprites_text="24 random sprites", composite=composite, border=rng.randrange(256))
        out.append((name, text, cfg))

    for mode in ("ntsc", "rgb"):
        for interlace in (0, 1):
            for chroma_off in ((0, 1) if mode == "ntsc" else (0,)):
                name = f"video_{mode}{'_interlace' if interlace else ''}{'_mono' if chroma_off else ''}"
                add(name, f"{mode.upper()} output{', interlaced' if interlace else ''}{', chroma off' if chroma_off else ''}.",
                    MODES[mode] | (chroma_off << 2) | (interlace << 3), True)
    add("video_vga_interlace_bit", "VGA output with the interlace bit set, which VGA ignores.", 1 | 0x08, False)
    return out


def main():
    for name in os.listdir(g.TESTS):
        if name.startswith("video_"):
            shutil.rmtree(os.path.join(g.TESTS, name))
    for name, text, cfg in configs():
        folder = os.path.join(g.TESTS, name)
        os.makedirs(os.path.join(folder, "src"))
        if cfg["composite"]:
            open(os.path.join(folder, "composite"), "w", newline="\n").write(
                "Composite or RGB output: the video pins are compared with a baseline, not the emulator\n")
        open(os.path.join(folder, "project.json"), "w", newline="\n").write(
            '{\n  "source": "src/main.bmasm",\n  "outputFolder": "app",\n  "compileOptions": { "binFolder": "bin", "rebuild": true }\n}\n')
        open(os.path.join(folder, "src", "main.bmasm"), "w", newline="\n").write(g.program(name, text, cfg))
    print(f"{len(configs())} video tests")


if __name__ == "__main__":
    main()
