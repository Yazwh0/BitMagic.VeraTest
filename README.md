# BitMagic.VeraTest

Tests for VERA, the Commander X16's video chip, run against its Verilog in simulation and checked against the BitMagic
emulator. For trying out changes to VERA, and showing they work, before anything goes near an FPGA.

VERA's source comes from [X16Community/vera-module](https://github.com/X16Community/vera-module), as the `vera`
submodule. Nothing here is part of that project, and nothing is written into the submodule.

A test is a small X16 program. It runs in the BitMagic emulator, then the same VERA reads and writes are made on the
RTL, cycle for cycle, and the two screens are compared pixel for pixel:

```
$ ./veratest.sh
VERA: 6e8bea6 Merge pull request #32 from jburks/r47_p1
KNOWN  bitmap_1bpp_palette: 1bpp bitmap layers ignore the palette offset in H-Scroll (11:8) (153600 of 307200 pixels differ)
KNOWN  consecutive_writes: back to back accesses (65c816 16-bit loads and stores) are handled with the second access's register (17 failed reads)
PASS   fx_cache_rect
KNOWN  fx_line_4bpp: steep 4bpp lines from FX line draw go straight down, or two pixels at a time going left (3072 of 307200 pixels differ)
1 passed, 0 known bugs fixed, 3 known bugs, 0 failed
```

## What you need

It runs on Linux, or WSL on Windows.

- [Verilator](https://www.veripool.org/verilator/) with a C++ compiler and make (tested with 4.038, as on Ubuntu 22.04),
  and Python 3.
- Yosys's `ice40/cells_sim.v`, for the iCE40 DSP model. It's found with `yosys-config`, or set `YOSYS_CELLS`.
  [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build) has it.
- [BitMagic](https://github.com/Yazwh0/BitMagic): X16D builds the test programs and X16E runs them (it needs
  `--snapshot-on-stp`). They're looked for in a BitMagic checkout next to this one, or set `BITMAGIC`, or `X16D` and
  `X16E`. On WSL the Windows builds are fine.

```
git clone --recurse-submodules https://github.com/Yazwh0/BitMagic.VeraTest
```

## Running tests

```
./veratest.sh                         # every test in tests/
./veratest.sh tests/fx_line_4bpp      # just one
```

Each test ends as one of:

- **PASS**: the RTL drew the same screen as the emulator, and every read was right.
- **FAIL**: it didn't. `veratest.log` in the test's folder says how.
- **KNOWN**: it fails, but the test is for a bug VERA is known to have (its `known-bug` file says which).
- **FIXED**: a test for a known bug passes, so the VERA being tested has a fix for it.

`frame.png` (the RTL), `reference.png` (the emulator) and `diff.png` are left in the test's folder. The diff shows
matching pixels dimmed, and differences in red where only the RTL drew something, green where only the emulator did,
and yellow where both did in different colours.

## Testing a change to VERA

The submodule is pinned to the release. To test a branch, check it out there:

```
git -C vera fetch https://github.com/Yazwh0/vera-module fix-4bpp-line
git -C vera checkout FETCH_HEAD
./veratest.sh
git -C vera checkout -                # back again
```

Or edit the Verilog in `vera` directly: the RTL is rebuilt whenever anything in it is newer than the last build.

## Writing a test

A test is a folder in `tests/` with a BitMagic project (`project.json` and its source). The program should:

1. set VERA up, then `stp`. That's the starting state: VRAM, the palette, sprites, every register, both data ports and
   the FX state are loaded into the RTL from here.
2. do what's being tested, then `stp` again. The emulator's screen here is what the RTL has to match.

The VERA reads and writes between the two are taken from the emulator's instruction history and made on the RTL on the
same CPU cycles, and reads into A, X or Y are checked. That works for simple loads and stores (`lda`, `sta $9F23`,
`sta $9F20,x` and so on), so keep to those, don't use read-modify-write instructions on VERA's registers, and keep
interrupts off (`sei`).

Also in the folder:

- `emulator.args`: options for X16E. `--fxfixed` makes the emulator behave like the official one where the hardware's
  VERA FX has bugs, which is what a fixed VERA should match.
- `known-bug`: the test shows a bug in VERA as released. First line: what it is. Second: where the fix is.
- `test.txt`: a bus script to run after the first `stp`, in place of the second half of the program. For things the
  emulator can't show, such as the 65C816's timing. It should end with `frame frame.ppm`.

## Bus scripts

`sim/bench/bus.sh <snapshot.x16snap> <script>...` starts the RTL from a BitMagic snapshot (saved from its debugger, or
with `X16E --snapshot-on-stp`) and runs scripts of CPU bus cycles, with real 65C02/65C816 timing at 8 MHz:

```
w 9F25 00          # a write
r 9F23 A1          # a read, checked
gap 0              # accesses on back to back cycles, as a 65c816 16-bit store does
cpu 12             # a faster CPU
skew 13            # move the CPU's clock against VERA's
signal fpga_boot_image_r 2   # check a register inside VERA
frame out.ppm      # save the next whole frame
```

The rest are listed at the top of `sim/bench/bus.cpp`.

## Building the bitstream

`synth\synth.ps1`, on Windows, builds `vera` with Lattice Radiant (it needs Radiant and its free licence), on a copy,
and summarises the timing and the logic used:

```
PS> synth\synth.ps1 -BusTiming
Timing errors: setup 0, hold 0
clk25: worst path 37.456 ns, 26.698 MHz (needs 40 ns, 25 MHz)
LUT4s: 5074 of 5280
Bus capture, worst slack:
  rdaddr_r       setup   30.391 ns
  wraddr_r       setup   29.697 ns
  wrdata_r       hold     1.483 ns
  wrdata_r       setup   33.300 ns
```

`-BusTiming` uses `synth/bus-timing.ldc` in place of VERA's own constraints, which describes the CPU bus at VERA's
pins (from the W65C816S data sheet), so Radiant also checks how the address and data are captured. VERA's own
constraints leave those paths untimed.

The FPGA is about 95% full, so place and route gives a slightly different result each time: margins move by a
nanosecond or two, and now and then a connection is left unrouted (the script tries again). Compare a few builds
rather than one.

## On real hardware

`hardware/vera816.s` is a test for a real X16 with a 65C816: 16-bit loads and stores across pairs of VERA registers,
read back. Build it with cc65:

```
cl65 -t cx16 -C cx16-asm.cfg -u __EXEHDR__ -o VERA816.PRG hardware/vera816.s
```

`--asm-define QUIET=1` builds it without printing anything, and `--asm-define ONLY=1` (or 2 or 3) runs just one of its
tests. The results are also left at `$0400`, so they can be read back with
[BitMagic.X16Remote](https://github.com/Yazwh0/BitMagic.X16Remote), whose console tool can run it over the X16's WiFi
card and read VERA's registers and VRAM before and after:

```
x16remote --io $9F20-$9F3F --script <script>
```

with a script such as:

```
m $9F20 3
vm $10000 512
run VERA816.PRG
m $0400 32
vm $10000 512
q
```

Keep each `vm` read to 512 bytes or less ([X16Remote#1](https://github.com/Yazwh0/BitMagic.X16Remote/issues/1)).

## Switching between bitstreams

VERA's flash can hold four bitstreams. With a VERA that supports it ([Yazwh0/vera-module
boot-image-select](https://github.com/Yazwh0/vera-module/tree/boot-image-select)), writing `$80` to `$83` to CTRL
(`$9F25`) reloads VERA from image 0 to 3, and reset always comes back to image 0. So a test build can be tried on the
X16 without touching the VERA it starts with.

`hardware/veraflash` is a BitMagic program that runs on the X16 and writes the flash through VERA's SPI registers,
with JP1 closed:

| Key | |
|---|---|
| S | What's in the flash |
| B | Back up `$000000-$01FFFF` (the VERA it ships with) to `VERABAK.BIN` |
| I | Install, once: `VERA0.BIN` as image 0 at `$020000`, then the header at `$000000` |
| 1, 2, 3 | Write `VERA1.BIN` to `VERA3.BIN` to images 1 to 3 (`$040000`, `$060000`, `$080000`) |
| R | Restart VERA from an image |

Every erase and write goes through one check that refuses anything outside what the job may change, and everything
written is read back. `VERA0.BIN` is `synth\synth.ps1` run with `vera` at boot-image-select-101: boot-image-select reporting itself as
VERA 48.0.101, so the tool's heading (and BASIC's `HELP`) shows which VERA is running. Install is the step that
matters: between erasing the first 4K and writing the header, VERA wouldn't start, so don't reset until it says done
(if something goes wrong, leave JP1 closed and run it again).

BitMagic's emulator has VERA's flash, so the whole thing can be tried there first: `hardware/veraflash/test` starts
from a flash as shipped (put the bitstreams in `test/sd` and `test/out/shipped.bin`), JP1 is in the Variables view
or the MCP's `set_vera_jp1`, and the flash is saved to `test/out/flash.bin` at the end.

## Layout

| | |
|---|---|
| `vera/` | vera-module, as a submodule |
| `sim/models/` | simulation models of the Lattice parts VERA uses, in place of vera-module's own `sim` folder |
| `sim/bench/` | the Verilator test bench (`tb_bus.v`, `bus.cpp`), `snapshot.py` (loads a BitMagic snapshot into the RTL) and `trace.py` (gets the VERA accesses from the emulator's history) |
| `tests/` | the tests |
| `tools/frame.py` | turns a frame into a PNG and compares it with a reference |
| `synth/` | the Radiant build, the bus timing constraints and the summary |
| `hardware/` | tests for real hardware, and `veraflash`, which writes VERA's flash |

`snapshot.py` reads the emulator's state using the `CpuState` struct in BitMagic's `X16Emulator.cs`, so it needs the
BitMagic source the emulator was built from. Snapshots aren't meant to be kept.
