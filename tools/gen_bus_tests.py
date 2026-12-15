"""Generates the bus tests: tests/bus_*. Between the two STPs each program makes many reads and writes of VERA's
registers, which the RTL replays on the same CPU cycles and checks: every read into A must match. They cover the
register file and read back of every DCSEL page, and ADDR0/ADDR1 stepping through DATA0/DATA1 with every increment,
both directions and nibble mode. VRAM starts pseudo-random, as in the layer tests, so a read from the wrong address
shows. The frame is compared too.

    python tools/gen_bus_tests.py

Reads of ISR ($9F27), IRQLINE/scanline ($9F28) and the audio FIFO status are left out: they depend on where the
beam is, and the emulator isn't cycle exact against the RTL there.
"""
import os
import random
import shutil

import gen_layer_tests as g

INCREMENTS = [0, 1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 40, 80, 160, 320, 640]


class Prog:
    def __init__(self):
        self.lines = []
        self.dcsel = None

    def w(self, addr, value):
        self.lines.append(f"    lda #${value & 0xFF:02X}\n    sta ${addr:04X}")

    def r(self, addr):
        self.lines.append(f"    lda ${addr:04X}")

    def touch(self, addr):
        """A read for its side effect: BIT reads, but the replay doesn't check the value."""
        self.lines.append(f"    bit ${addr:04X}")

    def ctrl(self, dcsel, addrsel=0):
        self.w(0x9F25, (dcsel << 1) | addrsel)

    def address(self, addrsel, addr, incr_idx, decr=0, nibble_incr=0, nibble=0):
        self.ctrl(0, addrsel)
        self.w(0x9F20, addr)
        self.w(0x9F21, addr >> 8)
        self.w(0x9F22, (incr_idx << 4) | (decr << 3) | (nibble_incr << 2) | (nibble << 1) | ((addr >> 16) & 1))

    def text(self):
        return "\n".join(self.lines)


# What reads back the same whatever the timing and whatever VERA's version: DC_VIDEO's bit 7 is the composite field,
# which toggles even in VGA mode; the other pages' $9F2A-$9F2C give the version bytes; IEN's bit 6 is the scanline.
READABLE = {0: (0x9F2A, 0x9F2B, 0x9F2C), 1: (0x9F29, 0x9F2A, 0x9F2B, 0x9F2C), 2: (0x9F29,), 3: (0x9F29,), 4: (0x9F29,),
            5: (0x9F29, 0x9F2B, 0x9F2C), 6: (0x9F29,), 63: (0x9F29,)}


def registers(rng):
    """Writes every writable register on each DCSEL page, reading back what's readable, then reads all of $9F20-$9F3A
    back, page by page."""
    p = Prog()
    for dcsel in range(0, 7):
        for _ in range(3):
            p.ctrl(dcsel)
            for a in range(0x9F29, 0x9F2D):
                v = rng.randrange(256)
                if dcsel == 0 and a == 0x9F29:
                    v = (v & 0x7C) | 1          # DC_VIDEO: keep VGA output on, or there's no frame to compare
                p.w(a, v)
            for a in READABLE[dcsel]:
                p.r(a)
    p.ctrl(0)
    for a in list(range(0x9F2D, 0x9F3B)):
        p.w(a, rng.randrange(256))
    for dcsel in list(range(0, 7)) + [63]:
        p.ctrl(dcsel)
        for a in (0x9F20, 0x9F21, 0x9F22, 0x9F25) + READABLE[dcsel] + tuple(range(0x9F2D, 0x9F3B)):
            p.r(a)
    # FX off, so the frame is a plain picture
    p.ctrl(2)
    p.w(0x9F29, 0)
    p.ctrl(0)
    return p


def stepping(rng, addrsel_both=True):
    """ADDR0 and ADDR1 with every increment, both directions, nibble increments, reading and writing through the data
    ports."""
    p = Prog()
    for incr in range(16):
        for decr in (0, 1):
            for port in (0, 1):
                p.address(port, rng.randrange(1 << 17), incr, decr)
                data = 0x9F23 + port
                for _ in range(6):
                    if rng.randrange(3):
                        p.r(data)
                    else:
                        p.w(data, rng.randrange(256))
                # the address registers after stepping
                p.ctrl(0, port)
                for a in (0x9F20, 0x9F21, 0x9F22):
                    p.r(a)
    return p


def nibbles(rng):
    """4-bit mode (FX_CTRL bit 2) with nibble increments and the nibble address bit, through both ports."""
    p = Prog()
    p.ctrl(2)
    p.w(0x9F29, 0x04)                   # FX 4-bit mode
    for incr in (0, 1, 2, 3, 15):
        for decr in (0, 1):
            for nib in (0, 1):
                for port in (0, 1):
                    p.address(port, rng.randrange(1 << 17), incr, decr, nibble_incr=1, nibble=nib)
                    for _ in range(6):
                        if rng.randrange(3):
                            p.r(0x9F23 + port)
                        else:
                            p.w(0x9F23 + port, rng.randrange(256))
                    p.ctrl(0, port)
                    for a in (0x9F20, 0x9F21, 0x9F22):
                        p.r(a)
    p.ctrl(2)
    p.w(0x9F29, 0)
    p.ctrl(0)
    return p


def configs():
    rng = random.Random(9)
    out = []

    def add(name, text, prog):
        cfg = dict(l0=g.tile_layer(rng, depth=rng.randrange(4), size=3), l1=g.tile_layer(rng, depth=0),
                   seed=rng.randrange(1, 65536), between=prog.text())
        out.append((name, text, cfg))

    for i in range(3):
        add(f"bus_registers_{i}", "Every register written and read back, on every DCSEL page.", registers(rng))
    for i in range(3):
        add(f"bus_stepping_{i}", "ADDR0 and ADDR1 stepping: every increment, both directions, both data ports.",
            stepping(rng))
    add("bus_nibbles", "4-bit mode: nibble increments and the nibble address bit, both data ports.", nibbles(rng))
    return out


def main():
    for name in os.listdir(g.TESTS):
        if name.startswith("bus_") and os.path.exists(os.path.join(g.TESTS, name, ".generated")):
            shutil.rmtree(os.path.join(g.TESTS, name))
    for name, text, cfg in configs():
        folder = os.path.join(g.TESTS, name)
        os.makedirs(os.path.join(folder, "src"))
        open(os.path.join(folder, ".generated"), "w").write("tools/gen_bus_tests.py\n")
        open(os.path.join(folder, "project.json"), "w", newline="\n").write(
            '{\n  "source": "src/main.bmasm",\n  "outputFolder": "app",\n  "compileOptions": { "binFolder": "bin", "rebuild": true }\n}\n')
        open(os.path.join(folder, "src", "main.bmasm"), "w", newline="\n").write(g.program(name, text, cfg))
    print(f"{len(configs())} bus tests")


if __name__ == "__main__":
    main()
