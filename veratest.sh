#!/bin/bash
# Runs VERA tests against the RTL in the vera submodule, from Linux or WSL:
#
#   ./veratest.sh [tests/<name>...]          all of tests/ if none are given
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
# Results go in the test folder: frame.png (the RTL), reference.png (the emulator), diff.png (differences in magenta).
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

[ $# -gt 0 ] || set -- tests/*/
echo "VERA: $(git -C vera log -1 --format='%h %s' 2>/dev/null || echo 'vera submodule not checked out')"

passed=0; failed=0; known=0; fixed=0
for t in "$@"; do
    t=$(realpath "$t")
    name=$(basename "$t")
    bug=$(head -1 "$t/known-bug" 2>/dev/null | tr -d '\r' || true)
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
    "$X16E" --prg "$(path_for "$X16E" "$prg")" --snapshot-on-stp "$(path_for "$X16E" "$t/start.x16snap")" \
        "$(path_for "$X16E" "$t/end.x16snap")" $history $args --timeout 30 > "$t/emulator.log" 2>&1 || true
    if [ ! -f "$t/start.x16snap" ]; then
        echo "ERROR  $name: the app didn't reach a STP, see $t/emulator.log"; failed=$((failed+1)); continue
    fi

    if [ "$script" = "$t/trace.txt" ]; then
        if [ ! -f "$t/end.x16snap" ]; then
            echo "ERROR  $name: no test.txt, so the app needs a second STP, see $t/emulator.log"; failed=$((failed+1)); continue
        fi
        python3 sim/bench/trace.py "$t/start.x16snap" "$t/end.x16snap" \
            "$X16EMULATOR_CS" "$script" >> "$log" 2>&1 \
            || { echo "ERROR  $name: couldn't get the accesses, see $log"; failed=$((failed+1)); continue; }
    fi

    sim/bench/bus.sh "$t/start.x16snap" "$script" >> "$log" 2>&1 || ok=0
    if [ -f "$t/frame.ppm" ]; then
        if [ -f "$t/end.x16snap" ]; then
            python3 -c "import zipfile,sys; open(sys.argv[2],'wb').write(zipfile.ZipFile(sys.argv[1]).read('screen.png'))" \
                "$t/end.x16snap" "$t/reference.png"
            python3 tools/frame.py "$t/frame.ppm" "$t/frame.png" "$t/reference.png" "$t/diff.png" >> "$log" 2>&1 || ok=0
        else
            python3 tools/frame.py "$t/frame.ppm" "$t/frame.png" >> "$log" 2>&1
        fi
    else
        ok=0
    fi

    detail=$(grep -h -o -E "[1-9][0-9]* failed reads|[0-9]+ of [0-9]+ pixels differ|[Ee]rror.*" "$log" | head -2 | paste -sd ',' | sed 's/,/, /g')
    if [ $ok = 1 ] && [ -n "$bug" ]; then
        echo "FIXED  $name: passes, so this VERA fixes the known bug ($bug)"; fixed=$((fixed+1))
    elif [ $ok = 1 ]; then
        echo "PASS   $name"; passed=$((passed+1))
    elif [ -n "$bug" ]; then
        echo "KNOWN  $name: $bug ($detail)"; known=$((known+1))
    else
        echo "FAIL   $name: $detail (see $log)"; failed=$((failed+1))
    fi
done

echo "$passed passed, $fixed known bugs fixed, $known known bugs, $failed failed"
[ $failed = 0 ]
