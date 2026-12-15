"""Copper instructions, as 32-bit words (see copper.v in the vera branch for what each does).

    from copper import *
    words = [wait(100), move(BORDER, 2, NONE, 0, next_line=True), poke2(PALETTE + 2 * 6, 0x0F00), end()]
"""

# register numbers for MOVE: $9F20-$9F3F are 0-31 on DCSEL page 0, and 32 + page * 4 + n is $9F29 + n on a page
NONE = 0                                    # CTRL: never written, so "no write"
IEN, ISR, IRQLINE = 0x06, 0x07, 0x08
DC_VIDEO, HSCALE, VSCALE, BORDER = 0x09, 0x0A, 0x0B, 0x0C
L0_CONFIG, L0_MAPBASE, L0_TILEBASE = 0x0D, 0x0E, 0x0F
L0_HSCROLL_L, L0_HSCROLL_H, L0_VSCROLL_L, L0_VSCROLL_H = 0x10, 0x11, 0x12, 0x13
L1_CONFIG, L1_MAPBASE, L1_TILEBASE = 0x14, 0x15, 0x16
L1_HSCROLL_L, L1_HSCROLL_H, L1_VSCROLL_L, L1_VSCROLL_H = 0x17, 0x18, 0x19, 0x1A
AUDIO_CTRL, AUDIO_RATE, AUDIO_DATA = 0x1B, 0x1C, 0x1D
SPI_DATA, SPI_CTRL = 0x1E, 0x1F


def paged(dcsel, n):
    """$9F29 + n on DCSEL page dcsel (0-7)."""
    return 32 + dcsel * 4 + n


HSTART, HSTOP, VSTART, VSTOP = paged(1, 0), paged(1, 1), paged(1, 2), paged(1, 3)

# VRAM
PALETTE = 0x1FA00
SPRITES = 0x1FC00
PSG = 0x1F9C0


def move(reg_a, value_a, reg_b=NONE, value_b=0, next_line=False):
    return (int(next_line) << 28) | (reg_a << 22) | ((value_a & 0xFF) << 14) | (reg_b << 8) | (value_b & 0xFF)


def poke(address, value, next_line=False):
    return (1 << 29) | (int(next_line) << 25) | ((address & 0x1FFFF) << 8) | (value & 0xFF)


def poke2(address, value16, next_line=False):
    """Two bytes at an even address in $1F000-$1FFFF, low byte first."""
    assert 0x1F000 <= address <= 0x1FFFE and address % 2 == 0, hex(address)
    return (2 << 29) | (int(next_line) << 27) | (((address >> 1) & 0x7FF) << 16) | (value16 & 0xFFFF)


def wait(line, dot=None):
    """Without dot: until line is about to be rendered. With dot: until the display reaches line and dot."""
    if dot is None:
        return (3 << 29) | ((line & 0x1FF) << 10)
    return (3 << 29) | (1 << 20) | ((line & 0x1FF) << 10) | (dot & 0x3FF)


def jump(word_address):
    return (4 << 29) | (word_address & 0x7FFF)


def end():
    return 5 << 29


def irq():
    return 6 << 29


def to_bytes(words):
    out = []
    for w in words:
        out += [(w >> (8 * i)) & 0xFF for i in range(4)]
    return out
