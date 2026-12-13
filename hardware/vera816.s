; VERA816: 65C816 16-bit loads and stores across pairs of VERA registers, which happen on back to back bus cycles.
;
;   Test A: sta $9F23 (16-bit), DATA0 then DATA1, read back with 8-bit loads
;   Test B: lda $9F23 (16-bit), DATA0 then DATA1, checked against data written with 8-bit stores
;   Test C: sta $9F20 (16-bit), ADDR0 low and middle, checked with an 8-bit read of DATA0
;
; Each test runs ROUNDS times; VERA's clock and the CPU's are independent, so the phase between them moves around.
; It prints the errors for each test, and the start of the two regions after round 1 of test A, to show where any
; misplaced data went. Uses VRAM $10000-$101FF, which the KERNAL's text screen doesn't.
;
;   cl65 -t cx16 -C cx16-asm.cfg -u __EXEHDR__ -o VERA816.PRG vera816.s
;
; Options (cl65 --asm-define): ONLY=1, 2 or 3 runs just test A, B or C. QUIET=1 prints nothing, for reading the results back
; over BitMagic.X16Remote without the KERNAL touching VERA. Either way the results are left at RESULTS:
;   +0 errors A, +2 errors B, +4 errors C (16-bit each), +6 rounds, +8 the first 8 bytes at $10000 after round 1
;   of test A, +16 the first 8 at $10100, +24 $A5 when finished

.p816
.smart -

CHROUT   = $FFD2
ADDR_L   = $9F20
ADDR_M   = $9F21
ADDR_H   = $9F22
DATA0    = $9F23
DATA1    = $9F24
CTRL     = $9F25

ROUNDS   = 16
RESULTS  = $0400

.ifndef ONLY
ONLY     = 0
.endif
.ifndef QUIET
QUIET    = 0
.endif

ptr      = $22          ; zero page, 2 bytes
count    = $24          ; 2 bytes: errors in the current test
round    = $26
errors_a = $28          ; 2 bytes each, totals over all rounds
errors_b = $2A
errors_c = $2C

.macro say text
.if QUIET = 0
    jsr print
    .byte text, 0
.endif
.endmacro

.segment "CODE"
    lda #0
    sta RESULTS + 24
    say {13, "vera 65c816 16-bit access test", 13}

    ; a 65C02 runs XBA as a one byte NOP, a 65C816 swaps A's bytes
    lda #1
    .byte $EB           ; xba
    lda #2
    .byte $EB           ; xba
    cmp #1
    beq is_816
    say {"needs a 65c816", 13}
    lda #$FF
    sta RESULTS + 24
    rts
is_816:
    sei

    ; table: pairs of (i, i eor $55), the values the 16-bit stores write and the loads expect
    ldx #0
:   txa
    sta table, x
    eor #$55
    sta table + 256, x
    inx
    bne :-
    ; interleave into pairs: pairs[2i] = i, pairs[2i+1] = i eor $55, in two halves of 128
    ldx #0
    ldy #0
:   lda table, x
    sta pairs, y
    iny
    lda table + 256, x
    sta pairs, y
    iny
    inx
    cpx #128
    bne :-
    ldx #0
    ldy #0
:   lda table + 128, x
    sta pairs + 256, y
    iny
    lda table + 384, x
    sta pairs + 256, y
    iny
    inx
    cpx #128
    bne :-

    stz errors_a
    stz errors_a + 1
    stz errors_b
    stz errors_b + 1
    stz errors_c
    stz errors_c + 1
    stz round

next_round:
.if ONLY = 0 || ONLY = 1
    ; ---- test A: 16-bit stores to DATA0/DATA1 ----
    jsr clear_regions
    jsr set_ports
    sei                 ; no interrupts in native mode: ordinary X16 code doesn't expect them there
    clc
    xce
    rep #$30
    .a16
    .i16
    ldx #0
:   lda pairs, x
    sta DATA0           ; DATA0 = low byte, then DATA1 = high byte on the next cycle
    inx
    inx
    cpx #512
    bne :-
    sep #$30
    .a8
    .i8
    sec
    xce

    jsr check_regions
    lda count
    clc
    adc errors_a
    sta errors_a
    lda count + 1
    adc errors_a + 1
    sta errors_a + 1

    lda round
    bne :+
    jsr show_regions    ; after the first round: where did the data go?
:
.endif
.if ONLY = 0 || ONLY = 2
    ; ---- test B: 16-bit loads from DATA0/DATA1 ----
    jsr fill_regions
    jsr set_ports
    sei                 ; no interrupts in native mode: ordinary X16 code doesn't expect them there
    clc
    xce
    rep #$30
    .a16
    .i16
    ldx #0
:   lda DATA0           ; low byte from DATA0, then high byte from DATA1 on the next cycle
    sta got, x
    inx
    inx
    cpx #512
    bne :-
    sep #$30
    .a8
    .i8
    sec
    xce

    stz count
    stz count + 1
    ldx #0
:   lda got, x
    cmp pairs, x
    beq :+
    jsr count_error
:   lda got + 256, x
    cmp pairs + 256, x
    beq :+
    jsr count_error
:   inx
    bne :---
    lda count
    clc
    adc errors_b
    sta errors_b
    lda count + 1
    adc errors_b + 1
    sta errors_b + 1

.endif
.if ONLY = 0 || ONLY = 3
    ; ---- test C: 16-bit stores to ADDR0 low and middle ----
    ; ADDR0 is set to $10000 + j for j = i * 7 (mod 256), a jumbled order, with no increment so the check's read
    ; doesn't move it on. The regions hold i at $10000 + i, from test B's fill.
.if ONLY = 3
    jsr fill_regions
.endif
    stz count
    stz count + 1
    stz CTRL
    lda #$01            ; increment 0, bit 16 set
    sta ADDR_H
    ldx #0
    stz ptr + 1
c_loop:
    txa                 ; j = i * 7
    asl
    asl
    asl
    stx ptr
    sec
    sbc ptr
    sta ptr             ; ADDR0 = $10000 + j
    sei                 ; no interrupts in native mode: ordinary X16 code doesn't expect them there
    clc
    xce
    rep #$20
    .a16
    lda ptr
    sta ADDR_L          ; ADDR0 low, then middle on the next cycle
    sep #$20
    .a8
    sec
    xce
    lda ptr
    cmp DATA0
    beq :+
    jsr count_error
:   inx
    bne c_loop
    lda count
    clc
    adc errors_c
    sta errors_c
    lda count + 1
    adc errors_c + 1
    sta errors_c + 1
.endif

    inc round
    lda round
    cmp #ROUNDS
    beq done
    jmp next_round

done:
    ldx #5
:   lda errors_a, x
    sta RESULTS, x
    dex
    bpl :-
    lda #ROUNDS
    sta RESULTS + 6
    lda #$A5
    sta RESULTS + 24
    cli
.if QUIET = 0
.if ONLY = 0 || ONLY = 1
    jsr print
    .byte "after a, round 1:", 13, "$10000 ", 0
    ldy #0
    jsr print8
    jsr print
    .byte 13, "$10100 ", 0
    ldy #8
    jsr print8
    jsr print
    .byte 13, "expect 00 01 02 03 .. / 55 54 57 56 ..", 13, 0
.endif
    jsr print
    .byte "errors in ", 0
    lda #ROUNDS
    jsr print_hex
    jsr print
    .byte " rounds of 512 accesses:", 13, "a stores data0/1  $", 0
    lda errors_a + 1
    jsr print_hex
    lda errors_a
    jsr print_hex
    jsr print
    .byte 13, "b loads data0/1   $", 0
    lda errors_b + 1
    jsr print_hex
    lda errors_b
    jsr print_hex
    jsr print
    .byte 13, "c stores addr0    $", 0
    lda errors_c + 1
    jsr print_hex
    lda errors_c
    jsr print_hex
    lda #13
    jsr CHROUT
.endif
    rts

; ADDR0 = $10000 and ADDR1 = $10100, both incrementing by 1
set_ports:
    lda #1
    sta CTRL
    stz ADDR_L
    lda #1
    sta ADDR_M
    lda #$11
    sta ADDR_H
    stz CTRL
    stz ADDR_L
    stz ADDR_M
    lda #$11
    sta ADDR_H
    rts

; $10000-$101FF = 0
clear_regions:
    stz CTRL
    stz ADDR_L
    stz ADDR_M
    lda #$11
    sta ADDR_H
    ldx #0
:   stz DATA0
    stz DATA0
    inx
    bne :-
    rts

; $10000 + i = i, $10100 + i = i eor $55, with 8-bit stores
fill_regions:
    stz CTRL
    stz ADDR_L
    stz ADDR_M
    lda #$11
    sta ADDR_H
    ldx #0
:   lda table, x
    sta DATA0
    inx
    bne :-
:   lda table + 256, x
    sta DATA0
    inx
    bne :-
    rts

; compare $10000 + i with i and $10100 + i with i eor $55, errors in count
check_regions:
    stz count
    stz count + 1
    stz CTRL
    stz ADDR_L
    stz ADDR_M
    lda #$11
    sta ADDR_H
    ldx #0
:   lda DATA0
    cmp table, x
    beq :+
    jsr count_error
:   inx
    bne :--
:   lda DATA0
    cmp table + 256, x
    beq :+
    jsr count_error
:   inx
    bne :--
    rts

count_error:
    inc count
    bne :+
    inc count + 1
:   rts

; print the first 8 bytes of each region
; read the first 8 bytes of each region into RESULTS + 8 and + 16 (printed at the end, not here: the KERNAL's
; printing can turn interrupts back on part way through the tests)
show_regions:
    ldy #0
    stz CTRL
    stz ADDR_L
    stz ADDR_M
    lda #$11
    sta ADDR_H
    jsr show8
    ldy #8
    stz ADDR_L
    lda #1
    sta ADDR_M
    lda #$11
    sta ADDR_H
    jmp show8

; read 8 bytes from DATA0 into RESULTS + 8 + y
show8:
    ldx #8
:   lda DATA0
    sta RESULTS + 8, y
    iny
    dex
    bne :-
    rts

; print 8 bytes from RESULTS + 8 + y
print8:
    ldx #8
:   lda RESULTS + 8, y
    phx
    phy
    jsr print_hex
    lda #' '
    jsr CHROUT
    ply
    plx
    iny
    dex
    bne :-
    rts

print_hex:
    pha
    lsr
    lsr
    lsr
    lsr
    jsr nibble
    pla
    and #$0F
nibble:
    cmp #10
    bcc :+
    adc #6
:   adc #'0'
    jmp CHROUT

; print the zero-terminated string after the jsr
print:
    pla
    sta ptr
    pla
    sta ptr + 1
    ldy #1
:   lda (ptr), y
    beq :+
    phy
    jsr CHROUT
    ply
    iny
    bne :-
:   tya
    clc
    adc ptr
    tax
    lda #0
    adc ptr + 1
    pha
    phx
    rts

.segment "BSS"
table:  .res 512        ; i, then i eor $55
pairs:  .res 512        ; i, i eor $55, interleaved
got:    .res 512
