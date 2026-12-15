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
