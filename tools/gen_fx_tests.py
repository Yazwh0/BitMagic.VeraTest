"""Generates the FX tests: tests/fx_*_N (the hand-written fx_cache_rect and fx_line_4bpp are left alone). Each program
makes random but focused sequences of FX register writes and data port reads and writes between its two STPs; the RTL
replays them on the same CPU cycles and checks every read, and the frame (which shows the VRAM the FX wrote) is
compared too. The emulator runs with --fxfixed, as 48.0.111 has the FX fixes.

    python tools/gen_fx_tests.py

Register map (DCSEL page: $9F29, $9F2A, $9F2B, $9F2C):
    2: FX_CTRL, FX_TILEBASE, FX_MAPBASE, FX_MULT
    3: FX_X_INCR_L, FX_X_INCR_H, FX_Y_INCR_L, FX_Y_INCR_H
    4: FX_X_POS_L, FX_X_POS_H, FX_Y_POS_L, FX_Y_POS_H
    5: FX_X_POS_S, FX_Y_POS_S, FX_POLY_FILL_L (read), FX_POLY_FILL_H (read)
    6: FX_CACHE_L/M/H/U (write); reading $9F29 resets the accumulator, $9F2A accumulates
"""
import os
import random
import shutil

import gen_layer_tests as g
from gen_bus_tests import Prog, READABLE

MODES = {"normal": 0, "line": 1, "poly": 2, "affine": 3}


def fx_ctrl(rng, mode, cache=True, nibble=None, hop=False):
    v = mode
    if cache:
        v |= rng.choice((0, 0x80)) | rng.choice((0, 0x40)) | rng.choice((0, 0x20)) | rng.choice((0, 0x10))
    if nibble if nibble is not None else rng.randrange(4) == 0:
        v |= 0x04
    if hop:
        v |= 0x08
    return v


def data_ops(rng, p, n, ports=(0, 1)):
    for _ in range(n):
        port = rng.choice(ports)
        if rng.randrange(2):
            p.r(0x9F23 + port)
        else:
            p.w(0x9F23 + port, rng.randrange(256))


def read_state(p):
    """Everything readable that the FX changes: both addresses, FX_CTRL, the fill length."""
    for port in (0, 1):
        p.ctrl(0, port)
        for a in (0x9F20, 0x9F21, 0x9F22):
            p.r(a)
    for dcsel in (2, 5):
        p.ctrl(dcsel)
        for a in READABLE[dcsel]:
            p.r(a)
    p.ctrl(0)


def set_dcsel(p, dcsel, values):
    p.ctrl(dcsel)
    for i, v in enumerate(values):
        if v is not None:
            p.w(0x9F29 + i, v)


def finish(p):
    p.ctrl(2)
    p.w(0x9F29, 0)
    p.ctrl(0)


def cache_test(rng):
    p = Prog()
    for _ in range(12):
        p.address(0, rng.randrange(1 << 17), rng.randrange(16), rng.randrange(2))
        p.address(1, rng.randrange(1 << 17), rng.randrange(16), rng.randrange(2))
        set_dcsel(p, 2, [fx_ctrl(rng, 0), None, None, rng.randrange(256) & 0x0F])  # cache byte/nibble index, increment mode
        set_dcsel(p, 6, [rng.randrange(256) for _ in range(4)])
        data_ops(rng, p, 12)
        read_state(p)
    finish(p)
    return p


def mult_test(rng):
    p = Prog()
    for _ in range(10):
        set_dcsel(p, 6, [rng.randrange(256) for _ in range(4)])
        set_dcsel(p, 2, [fx_ctrl(rng, 0) | 0x40, None, None, 0x10 | rng.choice((0, 0x20)) | (rng.randrange(8) << 1)])
        p.ctrl(6)
        for _ in range(rng.randrange(1, 5)):
            p.touch(0x9F2A if rng.randrange(3) else 0x9F29)  # accumulate, or reset (they read as version bytes)
        p.address(0, rng.randrange(1 << 17) & ~3, rng.choice((0, 3)), 0)
        data_ops(rng, p, 4, ports=(0,))
        read_state(p)
    finish(p)
    return p


def line_test(rng):
    p = Prog()
    for _ in range(8):
        nib = rng.randrange(2)
        p.address(0, rng.randrange(1 << 17), rng.choice((9, 10, 14, 15)), rng.randrange(2))
        p.address(1, rng.randrange(1 << 17), rng.choice((1, 2, 3)), rng.randrange(2), nibble_incr=nib)
        set_dcsel(p, 2, [fx_ctrl(rng, MODES["line"], nibble=bool(nib))])
        set_dcsel(p, 3, [rng.randrange(256), rng.randrange(256) & 0x7F, None, None])
        data_ops(rng, p, 24, ports=(1, 1, 1, 0))
        read_state(p)
    finish(p)
    return p


def poly_test(rng):
    p = Prog()
    for _ in range(6):
        p.address(0, rng.randrange(1 << 17), rng.choice((9, 14, 15)), rng.randrange(2))
        p.address(1, rng.randrange(1 << 17), rng.randrange(16), rng.randrange(2))
        set_dcsel(p, 2, [fx_ctrl(rng, MODES["poly"]), rng.randrange(256) & 0x03, None, None])
        set_dcsel(p, 3, [rng.randrange(256) for _ in range(4)])
        set_dcsel(p, 4, [rng.randrange(256) for _ in range(4)])
        set_dcsel(p, 5, [rng.randrange(256), rng.randrange(256)])
        for _ in range(8):
            p.ctrl(5)
            p.r(0x9F2B)
            p.r(0x9F2C)
            data_ops(rng, p, 6)
        read_state(p)
    finish(p)
    return p


def affine_test(rng):
    p = Prog()
    for _ in range(6):
        p.address(0, rng.randrange(1 << 17), rng.randrange(16), rng.randrange(2))
        p.address(1, rng.randrange(1 << 17), rng.randrange(16), rng.randrange(2))
        set_dcsel(p, 2, [fx_ctrl(rng, MODES["affine"]), rng.randrange(256), rng.randrange(256), None])
        set_dcsel(p, 3, [rng.randrange(256) for _ in range(4)])
        set_dcsel(p, 4, [rng.randrange(256) for _ in range(4)])
        data_ops(rng, p, 24, ports=(1, 1, 1, 0))
        read_state(p)
    finish(p)
    return p


def hop_test(rng):
    p = Prog()
    for _ in range(8):
        p.address(0, rng.randrange(1 << 17), rng.randrange(16), rng.randrange(2))
        p.address(1, rng.randrange(1 << 17), rng.choice((3, 14)), 0)   # 4 or 320: where the hop applies
        set_dcsel(p, 2, [fx_ctrl(rng, 0, hop=True)])
        data_ops(rng, p, 16, ports=(1, 1, 0))
        read_state(p)
    finish(p)
    return p


def random_test(rng):
    p = Prog()
    for _ in range(40):
        op = rng.randrange(6)
        if op == 0:
            p.address(rng.randrange(2), rng.randrange(1 << 17), rng.randrange(16), rng.randrange(2),
                      nibble_incr=rng.randrange(2), nibble=rng.randrange(2))
        elif op == 1:
            set_dcsel(p, 2, [rng.randrange(256), rng.randrange(256), rng.randrange(256), rng.randrange(256) & 0x7F])
        elif op in (2, 3):
            set_dcsel(p, rng.choice((3, 4, 5, 6)), [rng.randrange(256) for _ in range(4)])
        else:
            data_ops(rng, p, 8)
        if rng.randrange(4) == 0:
            read_state(p)
    read_state(p)
    finish(p)
    return p


# Tests where the emulator still differs from the RTL, for reasons not found yet
EMULATOR_DIFFERS = {
    "fx_poly_2": "polygon mode with cache fill and one-byte cycling: a DATA1 write then read gives a different byte",
}


def configs():
    rng = random.Random(42)
    out = []
    for kind, fn, n in (("cache", cache_test, 3), ("mult", mult_test, 3), ("line", line_test, 3),
                        ("poly", poly_test, 3), ("affine", affine_test, 3), ("hop", hop_test, 2),
                        ("random", random_test, 4)):
        for i in range(n):
            prog = fn(rng)
            # an 8bpp bitmap over the start of VRAM, so writes there show in the frame
            cfg = dict(l0=g.bitmap_layer(rng, depth=3, wide=0, offset=0), l1=None, seed=rng.randrange(1, 65536),
                       between=prog.text())
            cfg["l0"]["tilebase"] = 0
            out.append((f"fx_{kind}_{i}", f"VERA FX: {kind}, random sequence {i}.", cfg))
    return out


def main():
    for name in os.listdir(g.TESTS):
        if name.startswith("fx_") and os.path.exists(os.path.join(g.TESTS, name, ".generated")):
            shutil.rmtree(os.path.join(g.TESTS, name))
    for name, text, cfg in configs():
        folder = os.path.join(g.TESTS, name)
        os.makedirs(os.path.join(folder, "src"))
        open(os.path.join(folder, ".generated"), "w").write("tools/gen_fx_tests.py\n")
        open(os.path.join(folder, "emulator.args"), "w", newline="\n").write("--fxfixed\n")
        if name in EMULATOR_DIFFERS:
            open(os.path.join(folder, "emulator-differs"), "w", newline="\n").write(EMULATOR_DIFFERS[name] + "\n")
        open(os.path.join(folder, "project.json"), "w", newline="\n").write(
            '{\n  "source": "src/main.bmasm",\n  "outputFolder": "app",\n  "compileOptions": { "binFolder": "bin", "rebuild": true }\n}\n')
        open(os.path.join(folder, "src", "main.bmasm"), "w", newline="\n").write(g.program(name, text, cfg))
    print(f"{len(configs())} FX tests")


if __name__ == "__main__":
    main()
