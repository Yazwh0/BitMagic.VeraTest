; VERA816: 65C816 16-bit loads and stores across pairs of VERA registers, which happen on back to back bus cycles.
;
;   Test A: sta $9F23 (16-bit), DATA0 then DATA1, read back with 8-bit loads
;   Test B: lda $9F23 (16-bit), DATA0 then DATA1, checked against data written with 8-bit stores
;   Test C: sta $9F20 (16-bit), ADDR0 low and middle, checked with an 8-bit read of DATA0
;
; Each test does 256 16-bit accesses a round, for ROUNDS rounds; VERA's clock and the CPU's are independent, so the
; phase between them moves around. Prints the CPU, VERA's version, the errors in each test out of the bytes checked,
; and, if test A went wrong, the start of the two regions after its first round, to show where the data went. Uses
; VRAM $10000-$101FF, which the KERNAL's text screen doesn't.
;
;   cl65 -t cx16 -C cx16-asm.cfg -u __EXEHDR__ -o VERA816.PRG vera816.s
;
; Options (cl65 --asm-define): ROUNDS=n (1 to 255, 250 by default). ONLY=1, 2 or 3 runs just test A, B or C. QUIET=1
; prints nothing, for reading the results back over BitMagic.X16Remote. Either way the results are left at RESULTS:
;   +0 errors A, +3 errors B, +6 errors C (24-bit each), +9 rounds, +10 the first 8 bytes at $10000 after round 1
;   of test A, +18 the first 8 at $10100, +26 $A5 when finished ($FF if the CPU isn't a 65C816)

.p816
.smart -

CHROUT   = $FFD2
ADDR_L   = $9F20
ADDR_M   = $9F21
ADDR_H   = $9F22
DATA0    = $9F23
DATA1    = $9F24
CTRL     = $9F25

RESULTS  = $0400

.ifndef ROUNDS
ROUNDS   = 250
.endif
.ifndef ONLY
ONLY     = 0
.endif
.ifndef QUIET
QUIET    = 0
.endif

ptr      = $22          ; zero page, 2 bytes
count    = $24          ; 2 bytes: errors in the current test this round
round    = $26
tick     = $27          ; rounds until the next progress dot
; the rest are in BSS, at the end, so zero page use stays within $22-$27

.macro say text
.if QUIET = 0
    jsr print
    .byte text, 0
.endif
.endmacro

; errors += count
.macro add_count errors
    lda count
    clc
    adc errors
    sta errors
    lda count + 1
    adc errors + 1
    sta errors + 1
    lda #0
    adc errors + 2
    sta errors + 2
.endmacro

.segment "CODE"
    lda #0
    sta RESULTS + 26
    say {13, "vera 65c816 16-bit access test", 13}

    ; a 65C02 runs XBA as a one byte NOP, a 65C816 swaps A's bytes
    lda #1
    .byte $EB           ; xba
    lda #2
    .byte $EB           ; xba
    cmp #1
    beq is_816
    say {"cpu 65c02: this needs a 65c816", 13}
    lda #$FF
    sta RESULTS + 26
    rts
is_816:
    say {"cpu 65c816", 13, "vera "}
.if QUIET = 0
    jsr print_version
.endif
    say {13, "rounds "}
.if QUIET = 0
    lda #ROUNDS
    jsr print_dec8
.endif
    say " "

    ; table: i, then i eor $55: what the 16-bit stores write and the loads expect
    ldx #0
:   txa
    sta table, x
    eor #$55
    sta table + 256, x
    inx
    bne :-
    ; pairs, as the 16-bit accesses go: pairs[2i] = i, pairs[2i+1] = i eor $55, in two halves of 128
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

    ldx #8
:   stz errors, x
    dex
    bpl :-
    stz round
    lda #10
    sta tick

next_round:
    ; interrupts off for the whole round: the KERNAL's cursor blink moves VERA's address, and an interrupt mustn't
    ; come in native mode
    sei
.if ONLY = 0 || ONLY = 1
    ; ---- test A: 16-bit stores to DATA0/DATA1 ----
    jsr clear_regions
    jsr set_ports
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
    add_count errors_a

    lda round
    bne :+
    jsr show_regions    ; after the first round: where did the data go?
:
.endif
.if ONLY = 0 || ONLY = 2
    ; ---- test B: 16-bit loads from DATA0/DATA1 ----
    jsr fill_regions
    jsr set_ports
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
    add_count errors_b
.endif
.if ONLY = 0 || ONLY = 3
    ; ---- test C: 16-bit stores to ADDR0 low and middle ----
    ; ADDR0 is set to $10000 + j for j = i * 7 (mod 256), a jumbled order, with no increment so the check's read
    ; doesn't move it on. The regions hold i at $10000 + i, from test B's fill.
.if ONLY <> 0 && ONLY <> 2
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
    add_count errors_c
.endif
    ; the 16-bit sections leave rubbish in B, the top of the 65C816's accumulator: a 65C816 aware KERNAL might
    ; see it, eg in a TAX with 16-bit index registers
    lda #0
    .byte $EB           ; xba: B = 0
    cli

    dec tick
    bne :+
    lda #10
    sta tick
    say "."
:
    inc round
    lda round
    cmp #ROUNDS
    beq done
    jmp next_round

done:
    ldx #8
:   lda errors, x
    sta RESULTS, x
    dex
    bpl :-
    lda #ROUNDS
    sta RESULTS + 9
    lda #$A5
    sta RESULTS + 26
.if QUIET = 0
    lda #13
    jsr CHROUT
.if ONLY = 0 || ONLY = 1
    say "a 16-bit sta data0/1  "
    ldx #0
    jsr print_result
.endif
.if ONLY = 0 || ONLY = 2
    say "b 16-bit lda data0/1  "
    ldx #3
    jsr print_result
.endif
.if ONLY = 0 || ONLY = 3
    say "c 16-bit sta addr0    "
    ldx #6
    jsr print_result_c
.endif

    lda errors_a
    ora errors_a + 1
    ora errors_a + 2
    ora errors_b
    ora errors_b + 1
    ora errors_b + 2
    ora errors_c
    ora errors_c + 1
    ora errors_c + 2
    bne some_errors
    say {"all right.", 13}
    rts

some_errors:
.if ONLY = 0 || ONLY = 1
    say {"after a's first round:", 13, "$10000 "}
    ldy #0
    jsr print8
    say {13, "$10100 "}
    ldy #8
    jsr print8
    say {13, "expect 00 01 02 03 .. / 55 54 57 56 ..", 13}
.endif
.endif
    rts

.if QUIET = 0
; "n errors of m", for tests A and B: 512 bytes checked a round. X is the offset of the errors in errors.
print_result:
    jsr print_errors
    ; 512 * ROUNDS
    lda #0
    sta num
    lda #<(ROUNDS * 2)
    sta num + 1
    lda #>(ROUNDS * 2)
    sta num + 2
    jmp print_of

; for test C: 256 checked a round
print_result_c:
    jsr print_errors
    stz num
    lda #ROUNDS
    sta num + 1
    stz num + 2
print_of:
    say " of "
    jsr print_dec
    lda #13
    jmp CHROUT

print_errors:
    lda errors, x
    sta num
    lda errors + 1, x
    sta num + 1
    lda errors + 2, x
    sta num + 2
    jsr print_dec
    say " errors"
    rts
.endif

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

; read the first 8 bytes of each region into RESULTS + 10 and + 18 (printed at the end, not here: the KERNAL's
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

; read 8 bytes from DATA0 into RESULTS + 10 + y
show8:
    ldx #8
:   lda DATA0
    sta RESULTS + 10, y
    iny
    dex
    bne :-
    rts

.if QUIET = 0
; print 8 bytes from RESULTS + 10 + y
print8:
    ldx #8
:   lda RESULTS + 10, y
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

print_dec8:
    sta num
    stz num + 1
    stz num + 2
    ; fall into print_dec

; num (24-bit) in decimal, with no leading zeros
print_dec:
    stz started
    ldx #0
dec_power:
    ldy #0
dec_subtract:
    lda num
    sec
    sbc powers, x
    pha
    lda num + 1
    sbc powers + 1, x
    pha
    lda num + 2
    sbc powers + 2, x
    bcc dec_digit
    sta num + 2
    pla
    sta num + 1
    pla
    sta num
    iny
    bra dec_subtract
dec_digit:
    pla
    pla
    tya
    bne dec_show
    lda started
    bne dec_show
    cpx #21             ; the ones always show
    bne dec_skip
dec_show:
    tya
    ora #'0'
    phx
    jsr CHROUT
    plx
    lda #1
    sta started
dec_skip:
    inx
    inx
    inx
    cpx #24
    bne dec_power
    rts

powers:
    .faraddr 10000000, 1000000, 100000, 10000, 1000, 100, 10, 1

; VERA's version, read with DCSEL 63, as major.minor.build. Leaves CTRL as it was.
print_version:
    lda CTRL
    pha
    lda #%01111110
    sta CTRL
    lda $9F29
    cmp #$56            ; "V", in ASCII
    bne version_unknown
    lda $9F2A
    sta version
    lda $9F2B
    sta version + 1
    lda $9F2C
    sta version + 2
    pla
    sta CTRL
    lda version
    jsr print_dec8
    lda #'.'
    jsr CHROUT
    lda version + 1
    jsr print_dec8
    lda #'.'
    jsr CHROUT
    lda version + 2
    jmp print_dec8
version_unknown:
    pla
    sta CTRL
    jsr print
    .byte "unknown", 0
    rts
.endif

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
errors:                 ; 3 bytes each, totals over all rounds
errors_a: .res 3
errors_b: .res 3
errors_c: .res 3
num:    .res 3          ; print_dec's number
started: .res 1         ; print_dec has printed a digit
version: .res 3
table:  .res 512        ; i, then i eor $55
pairs:  .res 512        ; i, i eor $55, interleaved
got:    .res 512
