#!/usr/bin/env bash
# Gets BitMagic for the tests, from its GitHub releases, into tools/bitmagic:
#   X16D            builds the test programs
#   X16E            runs them, and saves the snapshots
#   X16Emulator.cs  the source the release was built from: snapshot.py reads the emulator's state with it
# and an X16 ROM for X16E, if it hasn't one (BITMAGIC_ROM, or the user's BitMagic folder).
#
#   ./setup.sh [--windows] [release tag]
#
# The release tag is prerelease by default: BitMagic's development build. --windows gets the Windows build, to run
# from WSL with Windows' .NET; otherwise it's the Linux build, which needs the .NET 10 runtime.
# Needs curl, tar (unzip for --windows) and python3. GITHUB_TOKEN, if set, is used for the one GitHub API call.
set -euo pipefail
cd "$(dirname "$0")"

platform=Linux
if [ "${1:-}" = "--windows" ]; then
    platform=Windows
    shift
fi
tag=${1:-prerelease}
repo=Yazwh0/BitMagic
base="https://github.com/$repo/releases/download/$tag"
dest=tools/bitmagic

rm -rf "$dest"
mkdir -p "$dest/debugger" "$dest/emulator"

get() {     # get <asset> <folder>
    echo "Getting $1"
    if [ "$platform" = Windows ]; then
        curl -fsSL "$base/$1.Windows.zip" -o "$dest/$1.zip"
        unzip -q -o "$dest/$1.zip" -d "$2"
        rm "$dest/$1.zip"
    else
        curl -fsSL "$base/$1.Linux.tar.gz" | tar xz -C "$2"
    fi
}
get BitMagic-TheDebugger "$dest/debugger"
get BitMagic-TheEmulator "$dest/emulator"

# the release says which BitMagic commit it was built from; BitMagic is a superproject, so the emulator's source is in
# the BitMagic.X16Emulator submodule, at the commit the superproject points to
curl -fsSL "$base/version.txt" -o "$dest/version.txt"
commit=$(tr -d ' \r\n' < "$dest/version.txt")
echo "Built from $repo $commit"
auth=()
[ -n "${GITHUB_TOKEN:-}" ] && auth=(-H "Authorization: Bearer $GITHUB_TOKEN")
emulator=$(curl -fsSL "${auth[@]}" "https://api.github.com/repos/$repo/contents/BitMagic.X16Emulator?ref=$commit" \
    | python3 -c 'import json, sys; print(json.load(sys.stdin)["sha"])')
curl -fsSL "https://raw.githubusercontent.com/Yazwh0/BitMagic.X16Emulator/$emulator/BitMagic.X16Emulator/X16Emulator.cs" \
    -o "$dest/X16Emulator.cs"
echo "X16Emulator.cs from BitMagic.X16Emulator $emulator"

if [ "$platform" = Windows ]; then
    x16e="$dest/emulator/X16E.exe"
else
    chmod +x "$dest/debugger/X16D" "$dest/emulator/X16E" "$dest/debugger/TemplateEngine/BitMagic.TemplateEngine.Runner" \
        "$dest/emulator/fetch-rom.sh"
    x16e="$dest/emulator/X16E"
    if ! dotnet --list-runtimes 2>/dev/null | grep -q "Microsoft.NETCore.App 10\."; then
        echo "The .NET 10 runtime isn't installed: BitMagic needs it (https://dotnet.microsoft.com/download)." >&2
        echo "Or, from WSL, run ./setup.sh --windows to use the Windows build." >&2
        exit 1
    fi
fi

# a ROM: X16E looks in BITMAGIC_ROM, then the user's BitMagic folder. Only fetched if it has none, so a ROM chosen
# with BITMAGIC_ROM stays
if [ "$platform" = Windows ]; then
    have_rom=$(cmd.exe /c 'if defined BITMAGIC_ROM (echo yes) else (if exist "%LOCALAPPDATA%\BitMagic\rom.bin" echo yes)' \
        2>/dev/null | tr -d '\r')
else
    have_rom=
    if [ -n "${BITMAGIC_ROM:-}" ] || [ -f "${XDG_DATA_HOME:-$HOME/.local/share}/BitMagic/rom.bin" ]; then
        have_rom=yes
    fi
fi
if [ "$have_rom" = yes ]; then
    echo "X16E has a ROM already"
else
    echo "Getting the latest X16 ROM for X16E"
    "$x16e" --fetch-rom
fi

echo "Done. ./veratest.sh uses tools/bitmagic from now on."
