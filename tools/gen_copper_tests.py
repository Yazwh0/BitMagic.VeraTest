"""Generates the copper tests: tests/copper_*. Each writes a copper list into VRAM between the STPs, then sets the
list address and enables the copper (DCSEL 7), and lets it run for a couple of frames. The emulator has no copper, so
they're marked emulator-differs: the RTL's frame and reads are what's checked, against a baseline once one is saved
from a VERA with the copper. What each should show is in its description.

    python tools/gen_copper_tests.py
"""
import math
import os
import random
import shutil

import gen_layer_tests as g
import gen_sprite_tests as gs
from gen_bus_tests import Prog
from copper import *

LIST = 0x10000          # the list's VRAM address (word address $4000)


def load_and_run(words, extra_reads=False, start_word=0):
    p = Prog()
    p.address(0, LIST, 1)
    for b in to_bytes(words):
        p.w(0x9F23, b)
    p.ctrl(7)
    p.w(0x9F2A, ((LIST >> 2) + start_word) & 0xFF)
    p.w(0x9F2B, (((LIST >> 2) + start_word) >> 8) & 0x7F)
    p.w(0x9F29, 0x01)
    if extra_reads:
        p.r(0x9F29)                         # enabled
    p.ctrl(0)
    return p


def configs():
    rng = random.Random(1987)
    out = []

    def add(name, text, words, l0=None, l1=None, sprites=None, read_back=False, start_word=0, **kw):
        p = load_and_run(words, read_back, start_word)
        if read_back:
            # the list position, through a frame
            for _ in range(40):
                p.ctrl(7)
                p.touch(0x9F2A)
                p.touch(0x9F2B)
                p.ctrl(0)
                p.touch(0x9F27)
                # about 10,000 cycles between samples: 40 samples is three frames
                p.lines.append("    ldy #8\n    ldx #0\n.rb{n}:\n    dex\n    bne rb{n}\n    dey\n    bne rb{n}".format(n=len(p.lines)))
        cfg = dict(l0=l0, l1=l1, seed=rng.randrange(1, 65536), between=p.text(), **kw)
        if sprites:
            cfg.update(sprites=gs.table(sprites), sprites_text='sprites for the copper to move')
        out.append((name, text, cfg))

    plain = g.tile_layer(rng, depth=2, size=0)
    plain['hscroll'] = 0

    # MOVE: layer 0's H scroll and the border on every line
    words = [move(L0_HSCROLL_L, 0, BORDER, 0), wait(2)]
    words += [move(L0_HSCROLL_L, int(16 + 16 * math.sin(line / 12)), BORDER, line, next_line=True) for line in range(2, 480)]
    words.append(end())
    add("copper_move", "MOVE: layer 0's H scroll (a sine wave) and the border colour (the line number) on every line.",
        words, l0=plain, dc1=(8, 152, 16, 224))

    # POKE2: palette entry 0, the backdrop, on every line: bars of colour behind a sparse layer
    words = [poke2(PALETTE, 0), wait(2)]
    words += [poke2(PALETTE, ((line >> 3) & 15) << 8 | (line & 15) << 4 | (15 - (line & 15)), next_line=True)
              for line in range(2, 480)]
    words.append(end())
    add("copper_poke2_palette", "POKE2: palette entry 0 (the backdrop) a different colour on every line.", words)

    # POKE: single bytes, the green and blue of palette entry 0, every 8 lines
    words = [poke(PALETTE, 0x00)]
    for line in range(8, 480, 8):
        words += [wait(line), poke(PALETTE, line & 0xFF)]
    words.append(end())
    add("copper_poke", "POKE: palette entry 0's green and blue byte changed every 8 lines.", words)

    # the beam WAIT: the backdrop changed part way along lines
    words = [poke2(PALETTE, 0x000)]
    for i, (line, dot) in enumerate(((50, 100), (100, 320), (150, 500), (200, 0), (250, 639), (300, 700))):
        words += [wait(line, dot), poke2(PALETTE, [0xF00, 0x0F0, 0x00F, 0xFF0, 0x0FF, 0xF0F][i])]
    words.append(end())
    add("copper_beam", "The beam WAIT: the backdrop changes colour at chosen dots: (50, 100), (100, 320), (150, 500), "
        "(200, 0), (250, 639) and (300, 700).", words)

    # sprites: sprite 0 moved down the screen part way, so it shows twice (multiplexing)
    spr = [gs.sprite(rng, w=2, h=2, depth8=1, z=3, x=100, y=40)] + [gs.sprite(rng, z=0) for _ in range(3)]
    words = [poke2(SPRITES + 2, 100), poke2(SPRITES + 4, 40), wait(120), poke2(SPRITES + 2, 300), poke2(SPRITES + 4, 200),
             end()]
    add("copper_sprites", "Sprite 0 at (100, 40), moved to (300, 200) at line 120, so it shows twice.", words,
        sprites=spr)

    # JUMP: two halves of a list in different places
    second = LIST + 0x100                   # 64 words on
    words = [move(BORDER, 0x22), wait(200), jump((second >> 2) & 0x7FFF)] + [move(BORDER, 0x99)] * 10
    words += [0] * (64 - len(words)) + [move(BORDER, 0x55), wait(300), move(BORDER, 0x77), end()]
    add("copper_jump", "JUMP: border colour $22 from the top, $55 from line 200 (after a JUMP over $99s), $77 from 300.",
        words, l0=plain, dc1=(8, 152, 16, 224))

    # DCSEL page writes from the copper: HSTART and HSTOP changing down the screen
    words = [move(HSTART, 0, HSTOP, 160), wait(2)]
    words += [move(HSTART, line // 8, HSTOP, 160 - line // 8, next_line=True) for line in range(2, 480)]
    words.append(end())
    add("copper_dcsel", "MOVE to DCSEL page 1: HSTART and HSTOP narrowing down the screen (a trapezium).", words,
        l0=plain, border=0x45)

    # the demo app's list (COPPERDEMO.PRG): POKE2s with "then wait for the next line" and no WAIT, so word n is for
    # display line 480 + n; started 5 words on, as the app does each frame. Here to palette entry 0, the backdrop
    rainbow = []
    for i in range(64):
        h = i * 6.0 / 64; c = 15.0; xx = c * (1 - abs(h % 2 - 1))
        r, gr, b = ((c, xx, 0) if h < 1 else (xx, c, 0) if h < 2 else (0, c, xx) if h < 3 else (0, xx, c) if h < 4
                    else (xx, 0, c) if h < 5 else (c, 0, xx))
        rainbow.append((round(r) << 8) | (round(gr) << 4) | round(b))
    words = [poke2(PALETTE, rainbow[i % 64], next_line=True) for i in range(589)]
    add("copper_rainbow", "The demo app's list: palette entry 0 round the colour wheel, a line at a time, 5 words in.",
        words, start_word=5)

    # chaining: each list sets the copper's own list address (DCSEL 7, by MOVE) to the next, which takes over at the next
    # frame: A (red) -> B (green) -> C (blue) -> A. 16 words apart
    base = LIST >> 2
    def to(n):
        w = base + 16 * n
        return move(paged(7, 1), w & 0xFF, paged(7, 2), (w >> 8) & 0x7F)
    words = []
    for n, colour in enumerate((0xF00, 0x0F0, 0x00F)):
        words += [poke2(PALETTE, colour), to((n + 1) % 3), end()] + [0] * 13
    add("copper_chain", "Lists that hand over: A (red), B (green), C (blue), each setting the list address to the next. "
        "The position read back goes A, B, C, A.", words, read_back=True)

    # IRQ and reading back: the line interrupt flag raised at line 240, and the list position read through a frame
    words = [move(ISR, 0x02), wait(240), irq(), wait(300), move(BORDER, 0x33), end()]
    add("copper_irq_readback", "IRQ at line 240 (ISR bit 1), and DCSEL 7 read back: enabled, and the list position.",
        words, l0=plain, read_back=True)
    return out


def main():
    for name in os.listdir(g.TESTS):
        if name.startswith("copper_"):
            shutil.rmtree(os.path.join(g.TESTS, name))
    for name, text, cfg in configs():
        folder = os.path.join(g.TESTS, name)
        os.makedirs(os.path.join(folder, "src"))
        open(os.path.join(folder, "emulator-differs"), "w", newline="\n").write("the emulator has no copper\n")
        open(os.path.join(folder, "project.json"), "w", newline="\n").write(
            '{\n  "source": "src/main.bmasm",\n  "outputFolder": "app",\n  "compileOptions": { "binFolder": "bin", "rebuild": true }\n}\n')
        open(os.path.join(folder, "src", "main.bmasm"), "w", newline="\n").write(g.program(name, text, cfg))
    print(f"{len(configs())} copper tests")


if __name__ == "__main__":
    main()
