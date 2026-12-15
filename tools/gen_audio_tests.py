"""Generates the audio tests: tests/audio_*. Between the two STPs each program sets the PSG's 16 voices
($1F9C0-$1F9FF: frequency, volume and pan, waveform and pulse width) and feeds the PCM FIFO ($9F3B AUDIO_CTRL,
$9F3C AUDIO_RATE, $9F3D AUDIO_DATA), then lets it play for a couple of frames. The bench records the audio VERA sends
(I2S, decoded word by word) and veratest.sh compares it with a baseline. The emulator's audio isn't compared: it's
not modelled sample for sample. The frame is compared as usual.

    python tools/gen_audio_tests.py

The FIFO status ($9F3B's full and empty bits) and the AFLOW interrupt aren't read: they depend on timing.
"""
import os
import random
import shutil

import gen_layer_tests as g
from gen_bus_tests import Prog


def psg(p, rng, voices, wave=None, volume=None):
    """Writes the PSG voices through DATA0: 4 bytes each."""
    p.address(0, 0x1F9C0, 1)
    for v in range(16):
        if v in voices:
            freq = rng.randrange(1, 1 << 16)
            vol = rng.randrange(64) if volume is None else volume
            w = rng.randrange(4) if wave is None else wave
            values = [freq & 0xFF, freq >> 8, (rng.randrange(1, 4) << 6) | vol, (w << 6) | rng.randrange(64)]
        else:
            values = [0, 0, 0, 0]
        for b in values:
            p.w(0x9F23, b)


def pcm(p, rng, ctrl, rate, count):
    p.w(0x9F3B, 0x80 | ctrl)            # FIFO reset, then the format and volume
    p.w(0x9F3B, ctrl)
    p.w(0x9F3C, 0)                      # rate 0 while filling, so it starts all at once
    for _ in range(count):
        p.w(0x9F3D, rng.randrange(256))
    p.w(0x9F3C, rate)


def configs():
    rng = random.Random(4096)
    out = []

    def add(name, text, prog):
        cfg = dict(l0=g.tile_layer(rng, depth=0), l1=None, seed=rng.randrange(1, 65536), between=prog.text())
        out.append((name, text, cfg))

    for i in range(3):
        p = Prog()
        psg(p, rng, range(16))
        add(f"audio_psg_{i}", "The PSG: 16 random voices.", p)
    for w, wave in enumerate(("pulse", "sawtooth", "triangle", "noise")):
        p = Prog()
        psg(p, rng, rng.sample(range(16), 4), wave=w, volume=63)
        add(f"audio_psg_{wave}", f"The PSG: four {wave} voices at full volume.", p)
    for bits, stereo in ((8, 0), (8, 1), (16, 0), (16, 1)):
        p = Prog()
        ctrl = (0x20 if bits == 16 else 0) | (0x10 if stereo else 0) | rng.randrange(8, 16)
        pcm(p, rng, ctrl, rng.choice((128, 64, 21)), 600)
        add(f"audio_pcm_{bits}bit_{'stereo' if stereo else 'mono'}", f"PCM: {bits}-bit {'stereo' if stereo else 'mono'}.", p)
    p = Prog()
    psg(p, rng, rng.sample(range(16), 8))
    pcm(p, rng, 0x30 | 12, 100, 800)
    add("audio_mixed", "The PSG and PCM together.", p)
    p = Prog()
    pcm(p, rng, 0x0F, 128, 40)          # runs dry
    add("audio_pcm_underrun", "PCM running out of data.", p)
    return out


def main():
    for name in os.listdir(g.TESTS):
        if name.startswith("audio_"):
            shutil.rmtree(os.path.join(g.TESTS, name))
    for name, text, cfg in configs():
        folder = os.path.join(g.TESTS, name)
        os.makedirs(os.path.join(folder, "src"))
        open(os.path.join(folder, "project.json"), "w", newline="\n").write(
            '{\n  "source": "src/main.bmasm",\n  "outputFolder": "app",\n  "compileOptions": { "binFolder": "bin", "rebuild": true }\n}\n')
        open(os.path.join(folder, "src", "main.bmasm"), "w", newline="\n").write(g.program(name, text, cfg))
    print(f"{len(configs())} audio tests")


if __name__ == "__main__":
    main()
