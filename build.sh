#!/usr/bin/env bash
# Builds the Age of Performance fix DLL as bin/version.dll (mingw-w64, statically linked, no runtime DLLs needed).
# Requirements: x86_64-w64-mingw32-gcc (Fedora: mingw64-gcc, Debian/Ubuntu: gcc-mingw-w64-x86-64) and the MinHook
# submodule (git clone --recursive, or: git submodule update --init).
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
MH=third_party/minhook
[ -f "$MH/src/hook.c" ] || { echo "MinHook missing: run 'git submodule update --init'" >&2; exit 1; }
mkdir -p bin
x86_64-w64-mingw32-gcc -O2 -Wall -Wno-format-truncation -shared -static -s \
    -Wl,--no-insert-timestamp -ffile-prefix-map="$PWD"=. \
    -I"$MH/include" \
    src/fix.c src/fix-stubs.S \
    "$MH/src/hook.c" "$MH/src/buffer.c" "$MH/src/trampoline.c" "$MH/src/hde/hde64.c" \
    src/version.def -o bin/version.dll
(cd bin && sha256sum version.dll > SHA256SUMS)
echo "built: bin/version.dll ($(stat -c %s bin/version.dll) bytes)"
cat bin/SHA256SUMS
