# Plan: free up resources on VERA's FPGA

Goal: free as much of the iCE40UP5K as we can, with VERA doing exactly what it does now, as fast as it does now. Free logic is room for new features, and a less crowded device places and routes more easily and more predictably (better bus margins, fewer failed routes).

## Where we are (48.0.111, Radiant 2026.1.1, LSE, Area goal)

| Resource | Used | Of | |
| -------- | ---- | -- | - |
| LUT4s | 5,027 | 5,280 | 95% |
| of which logic | 3,742 | | |
| of which carry chains | 818 | | 409 CCU2s |
| of which feedthroughs | 421 | | inserted by place and route to reach other cells: a sign of congestion |
| Registers | 1,590 | 5,280 | 30% |
| EBRs (4K block RAM) | 30 | 30 | 100% |
| SPRAM | 4 | 4 | 100% (VRAM) |
| DSPs | 7 | 8 | 88% |
| I/O | 39 | 39 | 100% |
| clk25 worst path | 38.2 to 39.4 ns | 40 ns | 2% to 4% slack |

LUTs are the limit; registers are plentiful. Logic LUT4s by module (synthesis, before carry chains and feedthroughs):

| Module | LUT4s | Registers | EBR | DSP |
| ------ | ----- | --------- | --- | --- |
| `addr_data` (registers, ADDR0/1, FX) | 712 | 243 | | 1 |
| `layer_renderer` layer 0 | 548 | 192 | | |
| `layer_renderer` layer 1 | 526 | 192 | | |
| `top` itself (bus interface, register read mux, IRQs) | about 450 | | | |
| `audio` (PSG 159, PCM 179, DAC 40) | 378 | 318 | 11 | 3 |
| `sprite_renderer` | 262 | 139 | | |
| `composer` | 219 | 69 | | |
| `vram_if` | 203 | 15 | | |
| `video_composite` (with the modulator) | 198 | 92 | 2 | 3 |
| `sprite_line_buffer` | 163 | 13 | 8 | |
| `video_vga` | 58 | 40 | | |
| `spictrl` | 28 | 26 | | |

Every LUT saved in logic is worth a little more, as it also eases congestion and so cuts feedthroughs.

## Rules

- **Same behaviour:** VERA's output and register behaviour unchanged, pixel for pixel and cycle for cycle where software can see it. Bug fixes are separate work.
- **Same speed:** clk25 still met, with no less slack than now; the bus margins as placed (write data hold at least 4 ns) still met.
- **One change at a time**, each a small commit with its LUT saving measured, so any that breaks something can be dropped on its own.
- **Measure at synthesis.** Logic LUT4s after synthesis are deterministic; place and route moves numbers around by seed. Each step is judged on synthesis LUTs, then confirmed with a full build.

## Phase 0: tools and a safety net

1. **Per-module numbers in `summary.py`**, from `vera_module_impl.arearep`, so every build shows the table above and the change from a baseline.
2. **A quick count with Yosys** (`synth_ice40` per module): seconds, not the 5 minutes of a Radiant build, for trying ideas. Radiant's numbers stay the ones that count.
3. **Equivalence checking** with Yosys (`eqy` or `equiv_*`): for changes meant to be exact rewrites, prove the old and new module identical, rather than hoping the tests cover it. This is what makes most of the work below safe.
4. **More tests in BitMagic.VeraTest**, so the rest of VERA is covered before we touch it. Today there are five. Needed at least:
   - tile modes at 1, 2, 4 and 8bpp, both tile sizes, map sizes, H and V flip, scrolling, and the T256C bit;
   - bitmap modes at each depth, with palette offsets;
   - sprites: sizes, depths, flips, Z depth, palette offsets, collisions and the per line limit;
   - the composer: scaling, borders, the line IRQ, and each output mode's register reads;
   - every FX mode: the cache, transparent writes, the multiplier and accumulator, polygon fill, line draw;
   - ADDR0/1 increments and decrements of every size, and nibble mode;
   - the PSG and PCM: a captured stream of samples compared against the emulator's (needs an audio capture in the bench);
   - register reads of every DCSEL, and the IRQ flags.

   Where the emulator and the RTL already differ, those become known bugs, as now.

## Phase 1: settings only (no RTL change)

Quick to try, a build each:

- **FSM encoding**: binary or Gray instead of Auto (LSE often picks one hot, which costs LUTs to save registers we don't need).
- **Retiming off** in synthesis (`PROP_PRE_VSynRetime`): it can duplicate logic.
- Map and place options for packing (`PROP_MAP_*`), aimed at fewer feedthroughs.

Keep whatever is smallest while meeting timing.

## Phase 2: small RTL changes, low risk

Each checked by equivalence, then the tests:

- **Carry chains (818 LUTs):** list every adder, counter and comparator and its width. Look for counters wider than they need to be, compares done by subtraction that could be equality tests, and several adders that could share one.
- **The register read mux in `top`:** VERA reads back dozens of registers through DCSEL. Restructure it (group by DCSEL first, encode constants once) to cut LUT levels. It's driven by the CPU's address as it arrives, so it's on the bus read path: any change must keep the bus margins as placed.
- **Duplicated logic:** the same decode done in several places (address decode, DCSEL compares), and constant or unused bits (registers whose upper bits are always zero, outputs nothing reads).
- **The DSP left over:** one MAC16 is free. A wide adder or multiply now built from LUTs (for example in the FX or the renderers' address maths) could move into it.

## Phase 3: bigger changes, module by module

In order of size:

- **`addr_data` (712):** the two address incrementers, the increment table, nibble handling, and FX. Share one incrementer if ADDR0 and ADDR1 never step in the same cycle; check the decrement and nibble paths for duplicated adders; look at the FX polygon and line state.
- **The layer renderers (2 × about 540):** two identical renderers. First, trim each (address calculation, the tile and bitmap paths). Then, the largest single prize, see whether one renderer could do both layers by taking turns: VRAM fetches are already shared through `vram_if`, so the question is whether one engine can keep up with both layers' fetches and pixel output within a line at every setting. This must keep the worst case (both layers at 8bpp, 640 wide, with sprites) exactly as now, so it needs a careful cycle budget before any code. If it fits, it could free around 400 LUTs.
- **`composer`, `vram_if` and `sprite_renderer`:** the same kind of review: widths, shared arithmetic, state machine size.
- **Audio:** the PSG's 16 voices are already processed one at a time. Look at the PCM and DAC paths' widths. Keep the 4K PCM FIFO: its size is visible to software.

## Block RAM (30 of 30)

Not the main goal, but full. Worth listing who uses each EBR (line buffers, sprite line buffer, palette, sprite attributes, PCM FIFO, PSG state, video modulator tables) and whether any is used at less than full width or depth, for example the composite modulator's sine and cosine tables, which could perhaps share one table read twice.

## Results

Baseline: 48.0.111 (`fixes-selector-111`), 5,027 LUT4s (logic 3,742, carry chains 818, feedthroughs 421).

### Phase 1: settings (2026-12-13)

| Setting | LUT4s | Change | Notes |
| ------- | ----- | ------ | ----- |
| FSM binary | 5,131 | +104 | |
| FSM Gray | 5,084 | +57 | |
| FSM one-hot | 5,027 | 0 | the same as Auto |
| No carry chains | 5,212 | +185 | 99% full, didn't route |
| Timing-driven packing | 5,027 | 0 | |
| PFU mux style | 5,027 | 0 | |

Nothing to gain from Radiant's settings: the savings have to come from the Verilog.

### Phase 2: RTL changes

| Change | Branch | Lockstep | LUT4s | Change | Registers | clk25 | Write data hold |
| ------ | ------ | -------- | ----- | ------ | --------- | ----- | --------------- |
| Composite: horizontal ranges as registers set and cleared on equality | `res-composite-hflags` (local) | same, 4M cycles | 5,000 | -27 | +5 | 37.7 ns | 4.62 ns |

## How we'll track it

A table in this file, one row per change: what changed, synthesis LUT4s before and after, full build LUT4s, feedthroughs, clk25 slack, write data hold, and the test results. Each change goes on a branch from `origin/main`; the ones that hold up go upstream as pull requests, grouped by module.

## Decisions

- **Radiant settings can change**, but as their own commits and pull requests, separate from RTL changes, since they affect every part of the design and may be harder to get accepted upstream.
- **No Synplify Pro**: the licence doesn't include it, so LSE it is.
- **Tests for the parts we touch**: before changing a module, add VeraTest tests that cover what that module does, then change it.
