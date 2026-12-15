"""Generates the timing tests: tests/timing_*. Registers whose value depends on where the beam is or how far the
audio has played: ISR ($9F27), IEN's scanline bit and IRQLINE/scanline ($9F26, $9F28), sprite collisions, and the
audio FIFO's full and empty bits ($9F3B). The emulator isn't cycle exact against the RTL there, so they're read with
BIT (not checked against the emulator), and the bench logs every value read: compared with a baseline, they show
any change in VERA's timing. The frame is compared with the emulator's as usual.

    python tools/gen_timing_tests.py
"""
import os
import random
import shutil

import gen_layer_tests as g
import gen_sprite_tests as gs
from gen_bus_tests import Prog
from gen_audio_tests import pcm


class TimedProg(Prog):
    loops = 0

    def wait(self, n):
        """About 5n cycles without touching VERA."""
        TimedProg.loops += 1
        self.lines.append(f"    ldx #{n & 0xFF}\n.delay{TimedProg.loops}:\n    dex\n    bne delay{TimedProg.loops}")

    def sample(self, addrs, times, gap):
        for _ in range(times):
            for a in addrs:
                self.touch(a)
            self.wait(gap)


def configs():
    rng = random.Random(77)
    out = []

    def add(name, text, prog, sprites=None, **kw):
        cfg = dict(l0=g.tile_layer(rng, depth=rng.randrange(2)), l1=g.tile_layer(rng, depth=0),
                   seed=rng.randrange(1, 65536), between=prog.text(), **kw)
        if sprites:
            cfg.update(sprites=gs.table(sprites), sprites_text="sprites placed to collide")
        out.append((name, text, cfg))

    # VSYNC and the scanline through a frame
    p = TimedProg()
    p.w(0x9F26, 0x01)                       # VSYNC enabled
    p.w(0x9F27, 0xFF)                       # clear all flags
    p.sample((0x9F27, 0x9F28, 0x9F26), 300, 255)   # about 1,300 cycles a sample: three frames
    add("timing_vsync_scanline", "ISR, IEN and the scanline sampled through two frames.", p)

    # line interrupts at several lines, including past 255 (IRQLINE bit 8 in IEN)
    p = TimedProg()
    for line in (0, 17, 255, 256, 479, 300):
        p.w(0x9F26, 0x02 | ((line >> 8) << 7))
        p.w(0x9F28, line & 0xFF)
        p.w(0x9F27, 0xFF)
        p.sample((0x9F27, 0x9F28), 60, 255)
    add("timing_line_irq", "Line interrupts at lines 0, 17, 255, 256, 479 and 300.", p)

    # sprite collisions: overlapping sprites with collision masks
    sprites = [gs.sprite(rng, x=200 + rng.randrange(20), y=150 + rng.randrange(20), z=3) for _ in range(8)]
    for s in sprites:
        s[6] = (s[6] & 0x0F) | (rng.choice((1, 2, 4, 8, 3, 15)) << 4)   # collision masks
    p = TimedProg()
    p.w(0x9F26, 0x05)                       # sprite collisions and VSYNC
    p.w(0x9F27, 0xFF)
    p.sample((0x9F27,), 320, 255)
    add("timing_sprite_collisions", "Sprite collisions: ISR's collision bits through two frames.", p, sprites)

    # the audio FIFO: fill, then watch it drain at several rates
    for rate, count in ((128, 300), (40, 4096)):    # runs empty; starts full
        p = TimedProg()
        p.w(0x9F26, 0x08)
        pcm(p, rng, 0x0F, 0, count)
        p.w(0x9F3C, rate)
        p.sample((0x9F3B, 0x9F27), 300, 255)
        add(f"timing_audio_fifo_{rate}", f"The audio FIFO draining at rate {rate}: AUDIO_CTRL and ISR.", p)
    # the SPI controller: select, both speeds, auto-transmit, sending bytes and watching busy and the data
    p = TimedProg()
    for ctrl in (0x01, 0x03, 0x05, 0x07, 0x00):     # select; slow clock; auto-transmit; deselect
        p.w(0x9F3F, ctrl)
        for _ in range(4):
            p.w(0x9F3E, rng.randrange(256))
            p.sample((0x9F3F, 0x9F3E), 6, 20)
        if ctrl & 0x04:
            p.sample((0x9F3E,), 6, 30)              # reading DATA starts the next byte in auto-transmit
    add("timing_spi", "The SPI controller: both speeds, auto-transmit, the busy bit and the data read back.", p)
    return out


def main():
    for name in os.listdir(g.TESTS):
        if name.startswith("timing_"):
            shutil.rmtree(os.path.join(g.TESTS, name))
    for name, text, cfg in configs():
        folder = os.path.join(g.TESTS, name)
        os.makedirs(os.path.join(folder, "src"))
        open(os.path.join(folder, "project.json"), "w", newline="\n").write(
            '{\n  "source": "src/main.bmasm",\n  "outputFolder": "app",\n  "compileOptions": { "binFolder": "bin", "rebuild": true }\n}\n')
        open(os.path.join(folder, "src", "main.bmasm"), "w", newline="\n").write(g.program(name, text, cfg))
    print(f"{len(configs())} timing tests")


if __name__ == "__main__":
    main()
