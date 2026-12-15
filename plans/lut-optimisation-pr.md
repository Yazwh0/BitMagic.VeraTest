# Pull request draft: 73 fewer LUTs, no change in behaviour

Branch `lut-optimisation` on Yazwh0/vera-module, from build 111 (`8d8450b`), for X16Community/vera-module. The
version number is unchanged.

Three changes to how two modules are written. Each gives the same outputs on every clock, but LSE maps it into fewer
LUTs.

| Commit | Change | LUT4s saved |
| --- | --- | --- |
| `be96abd` | `video_composite`: the horizontal ranges are registers set and cleared on equality, not magnitude compares | 27 |
| `990f624` | `layer_renderer`: one shift picks the pixel for every colour depth, not a multiplexer for each | 10 |
| `9313cff` | `layer_renderer`: the tile address follows its rule (shifts by depth, width and height), not 16 cases | 36 |
| `016ab39` | Comments explaining the three changes | 0 |

## The changes

### Composite: the horizontal ranges (27 LUTs)

`video_composite` works out five horizontal ranges from its 11-bit pixel counter `hcnt`: hsync, the vsync and
equalization pulses, the colour burst and the active part. Each was a pair of magnitude compares
(`hcnt >= start && hcnt < end`), and each compare on an 11-bit value costs a carry chain or a tree of LUTs.

Now each range is a register, set when `hcnt` reaches its start and cleared when it reaches its end. That needs only
equality tests, which share most of their logic between them. A small function, `next_is()`, tests for the value `hcnt`
will have on the next clock, so each register changes on the same clock as the compare it replaces. The reset values
are the compares' values at `hcnt` 0. It costs 5 registers.

### Layer renderer: picking the pixel (10 LUTs)

The pixel was picked from the 32-bit word fetched from VRAM by four case statements, one for each colour depth (32, 16,
8 and 4 way multiplexers), and then a multiplexer between those. But every depth takes its pixel from a position in
the word, with the pixels in each byte from the top bits down, so it's now one 32-bit right shift. The shift amount
is the pixel counter's bits, rearranged for the depth:

| Depth | Shift |
| --- | --- |
| 1bpp | `{x[4:3], ~x[2:0]}` |
| 2bpp | `{x[3:2], ~x[1:0], 0}` |
| 4bpp | `{x[2:1], ~x[0], 00}` |
| 8bpp | `{x[1:0], 000}` |

For example, 4bpp pixel 3 is the low nibble of byte 1: a shift of `{01, 0, 00}` = 8, so bits 11:8, as before. The H
flip is applied to the counter as before.

### Layer renderer: the tile address (36 LUTs)

The address of a tile's line was written out as 16 cases, one for each colour depth and tile size, each a different
concatenation of the tile index, the line and the word, with multiplexers to pick one. They all follow one rule, so
the address is now worked out from it. With depth 0 to 3 for 1, 2, 4 and 8bpp, and width and height 0 for 8 pixels
and 1 for 16:

- a tile is `2 << (depth + width + height)` words, so tile *n* starts at `n << (1 + depth + width + height)`;
- a line of a tile is `1 << (depth + width)` bytes, so line *l* starts `(l << (depth + width)) / 4` words in;
- lines of 8 or 16 bytes span 2 or 4 words, and the (H flipped) word counter picks the word.

For example, 4bpp 16x8 gives `n << 4 | l << 1 | word[0]`, the same as the old case
`{1'b0, cur_tile_idx, vflipped_line_idx[2:0], hflipped_word_cnt[0]}`.

## Proof

### Resources (Radiant 2026.1.1, LSE, the same settings and placement seed 1 for both)

| | 48.0.111 | This branch | Change |
| --- | --- | --- | --- |
| LUT4s | 5,027 | 4,954 | -73 |
| Slices | 2,581 | 2,556 | -25 |
| Slice registers | 1,590 | 1,595 | +5 |
| clk25 worst path (40 ns allowed) | 36.48 ns | 36.23 ns | |
| Setup and hold errors | 0 | 0 | |
| Write data hold against the W65C816S at 8 MHz | 4.57 ns | 4.21 ns | |

The LUT4 count comes from synthesis and mapping, before placement, so it doesn't depend on the seed. The slices and
timing come from place and route, which the seed does change, so both builds use the same one. To repeat them:
`synth\synth.ps1 -Seed 1 -Vera <fpga folder>`.

LSE moves logic between modules from one build to another, so the per-module figures don't add up exactly to the
saving. The modules changed: composer -33, `video_composite` -16, `l0_renderer` -12, `l1_renderer` +13.

### The changed modules are equivalent (lockstep)

Each changed module was simulated side by side with its 48.0.111 version in Icarus Verilog, both fed the same random
inputs, and every output compared on every clock:

| Module | Inputs change | Cycles | Result |
| --- | --- | --- | --- |
| `video_composite` | every clock | 1,000,000 | identical |
| `video_composite` | every 1,000 clocks | 1,000,000 | identical |
| `layer_renderer` | every clock | 1,000,000 | identical |
| `layer_renderer` | every 1,000 clocks | 1,000,000 | identical |

### The whole VERA is unchanged (VeraTest)

All 175 VeraTest tests were run on the whole VERA in Verilator, each compared with 48.0.111. The comparison covers the
frame, the I2S audio, every register read and, for the composite and RGB tests, a hash of the video pins.

| Result | Tests |
| --- | --- |
| Identical to 48.0.111 | 171 |
| Pass: known-bug tests for bugs that 48.0.111 already fixes | 4 |
| Different | 0 |

The tests cover the layers (every tile and bitmap mode, map size, scale and T256C), sprites, the composer, the FX
modes, the PSG and PCM audio, bus timing, register read and write, and the composite, S-video and RGB outputs.

Tools: https://github.com/Yazwh0/BitMagic.VeraTest (`synth/synth.ps1`, `tools/lockstep.py`, `veratest.sh --baseline`).
