#!/bin/bash
# Runs VERA tests against the RTL in the vera submodule, from Linux or WSL:
#
#   ./veratest.sh [--save-baseline <dir>] [--baseline <dir>] [tests/<name>...]    all of tests/ if none are given
#
# A test is a folder with a BitMagic project (project.json). Its app runs from boot in the BitMagic emulator (X16E)
# until its first STP: that's VERA's starting state. If it has a second STP, the emulator's screen there is the
# reference. The RTL starts from the first state and then either:
#   - runs test.txt, if the folder has one (see sim/bench/bus.cpp; it should end with 'frame frame.ppm'), or
#   - makes the same VERA reads and writes the app made between its two STPs, on the same CPU cycles, taken from the
#     emulator's instruction history (sim/bench/trace.py, written to trace.txt). Reads are checked.
# The RTL's frame is then compared with the reference.
#
# In a test folder:
#   emulator.args   options for X16E, such as --fxfixed
#   known-bug       the test shows a bug in VERA as released: the first line says what it is, the second where the
#                   fix is. Failing is then reported as the known bug rather than an error, and passing means the
#                   VERA being tested fixes it.
#   emulator-differs  the emulator is known to differ from VERA in this test, not yet fixed (first line says how):
#                   like hw-limit, it's checked against a baseline only
#   beam-sync       the RTL starts at the same place in the frame as the emulator did, and the frame captured is
#                   the one the accesses are made in (trace.py --sync), for testing when in a line a write lands.
#                   The first STP should be before line 490, the second after line 480 of the next frame
#   hw-limit        the test shows a limit of the hardware that the emulator doesn't model (its first line says
#                   what), so the RTL isn't compared with the emulator; it's still checked against a baseline.
# Results go in the test folder: frame.png (the RTL), reference.png (the emulator), diff.png (differences in magenta).
#
# Baselines, for changes meant to leave VERA's output exactly as it was: --save-baseline <dir> keeps each test's RTL
# frame in <dir>, and --baseline <dir> compares each frame with the one kept there, pixel for pixel, as well as with
# the emulator (diff in baseline-diff.png). Save one from the VERA before the change, check the changed one against it.
#
# BitMagic (X16D, X16E and the X16Emulator.cs they were built from) comes from tools/bitmagic, which ./setup.sh
# fills from BitMagic's GitHub releases. Without it, from a BitMagic source tree in BITMAGIC (../BitMagic next to this
# repo). Or set X16D, X16E and X16EMULATOR_CS. Windows builds are fine from WSL.
set -e
cd "$(dirname "$0")"
ROOT=$(pwd)
if [ -f tools/bitmagic/X16Emulator.cs ]; then
    exe=
    [ -f tools/bitmagic/debugger/X16D.exe ] && exe=.exe
    X16D=${X16D:-$ROOT/tools/bitmagic/debugger/X16D$exe}
    X16E=${X16E:-$ROOT/tools/bitmagic/emulator/X16E$exe}
    X16EMULATOR_CS=${X16EMULATOR_CS:-$ROOT/tools/bitmagic/X16Emulator.cs}
else
    BITMAGIC=${BITMAGIC:-$(realpath ../BitMagic)}
    X16D=${X16D:-$BITMAGIC/BitMagic.X16Debugger/X16D/bin/Debug/net10.0/X16D.exe}
    X16E=${X16E:-$BITMAGIC/BitMagic.X16Emulator/X16E/bin/Release/net10.0/X16E.exe}
    X16EMULATOR_CS=${X16EMULATOR_CS:-$BITMAGIC/BitMagic.X16Emulator/BitMagic.X16Emulator/X16Emulator.cs}
fi
export X16EMULATOR_CS

# Windows programs run from WSL need Windows paths
path_for() { case "$1" in *.exe) wslpath -w "$2" ;; *) echo "$2" ;; esac; }

save_baseline=; baseline=
while [ $# -gt 0 ]; do
    case "$1" in
        --save-baseline) save_baseline=$(realpath -m "$2"); mkdir -p "$save_baseline"; shift 2 ;;
        --baseline) baseline=$(realpath "$2"); shift 2 ;;
        *) break ;;
    esac
done
[ $# -gt 0 ] || set -- tests/*/
echo "VERA: $(git -C vera log -1 --format='%h %s' 2>/dev/null || echo 'vera submodule not checked out')"

passed=0; failed=0; known=0; fixed=0
for t in "$@"; do
    t=$(realpath "$t")
    name=$(basename "$t")
    bug=$(head -1 "$t/known-bug" 2>/dev/null | tr -d '\r' || true)
    limit=$(head -1 "$t/hw-limit" 2>/dev/null | tr -d '\r' || true)
    emudiff=$(head -1 "$t/emulator-differs" 2>/dev/null | tr -d '\r' || true)
    [ -n "$emudiff" ] && limit=$emudiff
    rm -f "$t/baseline-diff.png" "$t/audio.txt" "$t/reads.txt" "$t/video.txt"
    rm -f "$t"/{start,end}.x16snap "$t"/frame.{ppm,png} "$t"/reference.png "$t"/diff.png "$t"/trace.txt
    log="$t/veratest.log"
    : > "$log"
    ok=1

    if ! "$X16D" --buildOnly --buildFolder "$(path_for "$X16D" "$t")" --buildTarget "$(path_for "$X16D" "$t/project.json")" > "$t/build.log" 2>&1; then
        echo "ERROR  $name: build failed, see $t/build.log"; failed=$((failed+1)); continue
    fi
    prg=$(ls "$t"/app/*.PRG "$t"/app/*.prg 2>/dev/null | head -1)

    script="$t/test.txt"
    history=
    [ -f "$script" ] || { script="$t/trace.txt"; history=--snapshot-history; }

    # the second STP is optional: if the app only has one, X16E times out waiting for it
    args=$(tr -d '\r' 2>/dev/null < "$t/emulator.args" || true)
    "$X16E" --prg "$(path_for "$X16E" "$prg")" --rtc stopped --snapshot-on-stp "$(path_for "$X16E" "$t/start.x16snap")" \
        "$(path_for "$X16E" "$t/end.x16snap")" $history $args --timeout 30 > "$t/emulator.log" 2>&1 || true
    if [ ! -f "$t/start.x16snap" ]; then
        echo "ERROR  $name: the app didn't reach a STP, see $t/emulator.log"; failed=$((failed+1)); continue
    fi

    if [ "$script" = "$t/trace.txt" ]; then
        if [ ! -f "$t/end.x16snap" ]; then
            echo "ERROR  $name: no test.txt, so the app needs a second STP, see $t/emulator.log"; failed=$((failed+1)); continue
        fi
        sync=; [ -f "$t/beam-sync" ] && sync=--sync
        python3 sim/bench/trace.py "$t/start.x16snap" "$t/end.x16snap" \
            "$X16EMULATOR_CS" "$script" $sync >> "$log" 2>&1 \
            || { echo "ERROR  $name: couldn't get the accesses, see $log"; failed=$((failed+1)); continue; }
    fi

    # composite and RGB output: no VGA frame, so record the video pins for two frames instead
    composite=
    if [ -f "$t/composite" ]; then
        composite=1
        sed -i 's/^frame frame.ppm$/video video.txt 1700000/' "$script"
    fi
    sim/bench/bus.sh "$t/start.x16snap" "$script" >> "$log" 2>&1 || ok=0
    if [ -n "$composite" ]; then
        # not compared with the emulator: only the baseline decides
        ok=1
        grep -q "failed reads\|[Ee]rror" "$log" && ! grep -q " 0 failed reads" "$log" && ok=0
        [ -f "$t/video.txt" ] || ok=0
        [ -n "$save_baseline" ] && for f in video audio reads; do [ -f "$t/$f.txt" ] && cp "$t/$f.txt" "$save_baseline/$name.$f.txt"; done
        if [ -n "$baseline" ]; then
            same_as_baseline=yes
            for f in video audio reads; do
                if [ -f "$baseline/$name.$f.txt" ] && ! cmp -s "$t/$f.txt" "$baseline/$name.$f.txt"; then
                    same_as_baseline=no
                    echo "$f differs from the baseline" > "$t/baseline.log"
                fi
            done
            [ -f "$baseline/$name.video.txt" ] || same_as_baseline=missing
        fi
        limit="Composite or RGB output"
    fi
    [ -z "$composite" ] && same_as_baseline=
    if [ -z "$composite" ] && [ -f "$t/frame.ppm" ]; then
        if [ -f "$t/end.x16snap" ] && [ -z "$limit" ]; then
            python3 -c "import zipfile,sys; open(sys.argv[2],'wb').write(zipfile.ZipFile(sys.argv[1]).read('screen.png'))" \
                "$t/end.x16snap" "$t/reference.png"
            python3 tools/frame.py "$t/frame.ppm" "$t/frame.png" "$t/reference.png" "$t/diff.png" >> "$log" 2>&1 || ok=0
        else
            python3 tools/frame.py "$t/frame.ppm" "$t/frame.png" >> "$log" 2>&1
        fi
        [ -n "$save_baseline" ] && cp "$t/frame.png" "$save_baseline/$name.png"
        [ -n "$save_baseline" ] && [ -f "$t/audio.txt" ] && cp "$t/audio.txt" "$save_baseline/$name.audio.txt"
        [ -n "$save_baseline" ] && [ -f "$t/reads.txt" ] && cp "$t/reads.txt" "$save_baseline/$name.reads.txt"
        if [ -n "$baseline" ]; then
            if [ ! -f "$baseline/$name.png" ]; then
                same_as_baseline=missing
            elif python3 tools/frame.py "$t/frame.ppm" "$t/frame.png" "$baseline/$name.png" "$t/baseline-diff.png" > "$t/baseline.log" 2>&1; then
                same_as_baseline=yes
            else
                same_as_baseline=no
            fi
            # the audio VERA sent, word for word
            if [ "$same_as_baseline" = yes ] && [ -f "$baseline/$name.audio.txt" ] && ! cmp -s "$t/audio.txt" "$baseline/$name.audio.txt"; then
                same_as_baseline=no
                echo "audio differs from the baseline" > "$t/baseline.log"
            fi
            # every read, including the ones not checked against the emulator (BIT, and anything timing dependent)
            if [ "$same_as_baseline" = yes ] && [ -f "$baseline/$name.reads.txt" ] && ! cmp -s "$t/reads.txt" "$baseline/$name.reads.txt"; then
                same_as_baseline=no
                echo "reads differ from the baseline: $(diff "$baseline/$name.reads.txt" "$t/reads.txt" | grep -c '^>') of $(wc -l < "$t/reads.txt")" > "$t/baseline.log"
            fi
        fi
    elif [ -z "$composite" ]; then
        ok=0
    fi

    # the emulator's reads and frame aren't to be trusted here: only the baseline decides
    [ -n "$emudiff" ] && [ -f "$t/frame.ppm" ] && ok=1
    detail=$(grep -h -o -E "[1-9][0-9]* failed reads|[0-9]+ of [0-9]+ pixels differ|[Ee]rror.*" "$log" | head -2 | paste -sd ',' | sed 's/,/, /g')
    against=
    case "$same_as_baseline" in
        yes) against=", same as the baseline" ;;
        no) against=", DIFFERENT from the baseline: $(grep -o -E '[0-9]+ of [0-9]+ pixels differ|(audio|video|reads) differs? from the baseline.*' "$t/baseline.log" | head -1)"; ok=0 ;;
        missing) against=", no baseline to compare" ;;
    esac
    if [ "$same_as_baseline" = no ]; then
        echo "FAIL   $name: changed$against (see $t/baseline-diff.png)"; failed=$((failed+1))
    elif [ -n "$limit" ] && [ $ok = 1 ]; then
        if [ -n "$composite" ]; then
            echo "VIDEO  $name: composite or RGB output, video pins checked against the baseline only$against"; passed=$((passed+1))
        elif [ -n "$emudiff" ]; then
            echo "EMU    $name: the emulator differs here: $limit (not compared with the emulator$against)"; passed=$((passed+1))
        else
            echo "LIMIT  $name: $limit (not compared with the emulator$against)"; passed=$((passed+1))
        fi
    elif [ $ok = 1 ] && [ -n "$bug" ]; then
        echo "FIXED  $name: passes, so this VERA fixes the known bug ($bug)"; fixed=$((fixed+1))
    elif [ $ok = 1 ]; then
        echo "PASS   $name$against"; passed=$((passed+1))
    elif [ -n "$bug" ]; then
        echo "KNOWN  $name: $bug ($detail)"; known=$((known+1))
    else
        echo "FAIL   $name: $detail$against (see $log)"; failed=$((failed+1))
    fi
done

echo "$passed passed, $fixed known bugs fixed, $known known bugs, $failed failed"
[ $failed = 0 ]
