#!/bin/bash
# Bus test bench (see bus.cpp), from Linux or WSL:
#
#   sim/bench/bus.sh <snapshot.x16snap> <script> [<script>...]
#
# Starts VERA, from the vera submodule, in the state of a BitMagic snapshot, then runs the scripts. Needs the
# X16Emulator.cs the snapshot's emulator was built from (./setup.sh gets it, or set X16EMULATOR_CS, or BITMAGIC) and
# Yosys's ice40/cells_sim.v (found with yosys-config, or set YOSYS_CELLS).
set -e
cd "$(dirname "$0")"
VERA=../../vera/fpga/source
MODELS=../models
# the X16Emulator.cs the snapshot's emulator was built from: from ./setup.sh's tools/bitmagic, or a BitMagic source tree
if [ -z "$X16EMULATOR_CS" ]; then
    if [ -f ../../tools/bitmagic/X16Emulator.cs ]; then
        X16EMULATOR_CS=../../tools/bitmagic/X16Emulator.cs
    else
        X16EMULATOR_CS=${BITMAGIC:-../../../BitMagic}/BitMagic.X16Emulator/BitMagic.X16Emulator/X16Emulator.cs
    fi
fi

if [ -z "$YOSYS_CELLS" ]; then
    YOSYS_CELLS="$(yosys-config --datdir 2>/dev/null || true)/ice40/cells_sim.v"
    # or OSS CAD Suite installed on Windows, from WSL
    [ -f "$YOSYS_CELLS" ] || YOSYS_CELLS=/mnt/c/oss-cad-suite/share/yosys/ice40/cells_sim.v
fi
if [ ! -f "$YOSYS_CELLS" ]; then
    echo "Can't find Yosys's ice40/cells_sim.v: install Yosys (OSS CAD Suite has it) or set YOSYS_CELLS" >&2
    exit 2
fi

# rebuild when anything in VERA, the models or the bench is newer than the last build, or when VERA is another
# commit (switching commits back and forth can leave files older than the build). Runs side by side take turns, so
# only one builds and the others wait for it rather than using a half built bench
exec 9> .build.lock
flock 9
vera_rev="$(git -C ../../vera rev-parse HEAD 2>/dev/null) $(git -C ../../vera status --porcelain 2>/dev/null | md5sum | cut -c1-8)"
if [ ! -x obj_bus/Vtb_bus ] || [ "$(cat obj_bus/.vera_rev 2>/dev/null)" != "$vera_rev" ] || \
   [ -n "$(find $VERA $MODELS tb_bus.v bus.cpp -newer obj_bus/Vtb_bus \( -name '*.v' -o -name '*.cpp' \) 2>/dev/null)" ]; then
    # from clean: Verilator's incremental build has mixed old and new objects after switching VERA commits
    rm -rf obj_bus
    sed -n '/^module SB_MAC16/,/^endmodule/p' "$YOSYS_CELLS" > sb_mac16.v
    # The models come first, so they're used in place of the Lattice IP and of vera's own sim folder.
    # __ICARUS__ selects VERA's behavioural RAM models instead of the Lattice primitives.
    verilator --cc --exe -O3 --x-assign fast --x-initial fast -Wno-fatal -Wno-lint -Wno-style --public-flat-rw --vpi \
        +define+__ICARUS__ --top-module tb_bus -Mdir obj_bus \
        -y $MODELS -y $VERA -y $VERA/video -y $VERA/graphics -y $VERA/spi -y $VERA/audio \
        tb_bus.v sb_mac16.v bus.cpp > /dev/null
    make -s -C obj_bus -f Vtb_bus.mk -j"$(nproc)" OPT_FAST="-O2" > /dev/null
    echo "$vera_rev" > obj_bus/.vera_rev
fi
flock -u 9

SNAP=$1
shift
# the snapshot's state, in a folder of this run's own, so runs side by side don't load each other's
STATE=$(mktemp -d "${TMPDIR:-/tmp}/veratest-state.XXXXXX")
trap 'rm -rf "$STATE"' EXIT
python3 snapshot.py "$SNAP" "$X16EMULATOR_CS" "$STATE"
obj_bus/Vtb_bus "$STATE/restore.txt" "$@"
