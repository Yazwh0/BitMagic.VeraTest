# VERA rendering fixes, checked against VERA's Verilog

Branch `vera-rtl-fixes` in BitMagic.X16Emulator, into `main`.

Twelve places where the emulator drew or read VERA differently from the real thing. Each was found by VeraTest, which
runs the same program on the emulator and on VERA's own Verilog (48.0.111) and compares the frame and every register
read. With these fixed, every VeraTest test that compares with the emulator matches (about 159 of 175; the rest are
hardware limits the emulator doesn't model, composite video, or VERA bugs fixed in 48.0.111). One still differs and isn't
fixed here: `fx_poly_2` (polygon mode with cache fill and one-byte cycling, a DATA1 write then a read).

## Rendering

- **T256C:** the offset macro (`t256c_offset`) is now applied in every tile and bitmap mode (2, 4 and 8bpp tiles,
  1, 2, 4 and 8bpp bitmaps).
- **Palette offset in 8bpp:** only applied to colours 1 to 15, in tiles, bitmaps and sprites. VERA leaves colours 16 and
  up as they are.
- **8bpp tiles 8 pixels wide:** the flip uses mask and xor `0100b` (`Vera_Get_Tile.asm`).
- **Sprite data:** wraps at 128K.
- **Scaling past line 480:** once the scaled line passes 480, VERA stops fetching. The layers and sprites draw nothing
  new, so the last lines fetched repeat. The bitmap line tables now carry on past 480.
- **Scaling past x 640:** the layers are transparent there, and the scaled x is held at the first value reached.
- **The border:** the sprite planes are cleared in the border too.

## Registers

- **ADDRx_H reads back as written:** DECR with an increment of 0 now reads back. The core keeps 2 in the nibble
  increment for this case (`vera_setaddress`, `vera_update_addrh_port`, `vera_update_nibble_step`, and
  `NibbleIncrement()` in `X16Emulator.cs`).
- **FX position:** a DCSEL 4 position written outside polygon and affine mode is now remembered, and ADDR1 is worked
  out when FX_CTRL next selects one of them, as VERA does. This uses the unused `layer0_next_render` state word, renamed
  `fx_addr1_pending` (C#: `Fx_Addr1_Pending`), so the state layout doesn't change.

## Tests

- A full MSTest run passes: 2,509 passed, none failed, 3 skipped.
- 28 reference images had been captured with the old behaviour, and are replaced:
  - the 16 `Tiles_8bpp` ones and the two 8bpp bitmap palette offset ones differ only on colours 16 and up;
  - the 10 scaled ones differ only from the screen line where the scaled line passes 480.
- `FailingTests.md` notes the clean run.
