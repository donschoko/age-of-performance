#!/usr/bin/env bash
# Baut die Mess-DLL v11 (nur zur Analyse, nicht zum Spielen; schreibt große Messdateien) als measurement-dll/version.dll.
# Arbeitsordner zur Laufzeit: %AOP_MEASURE_DIR% (Windows-Pfad, unter Proton z. B. Z:\home\<user>\age-of-performance\tools)
# oder der Ordner der DLL. Dort liegt aow4hook.ini, Ausgabe unter messungen\hook\<Startzeit>\.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
MH=../../third_party/minhook
x86_64-w64-mingw32-gcc -O2 -Wall -Wno-unused-function -Wno-format-truncation -shared -static -s \
    -I"$MH/include" \
    main.c stubs.S \
    "$MH/src/hook.c" "$MH/src/buffer.c" "$MH/src/trampoline.c" "$MH/src/hde/hde64.c" \
    version.def -o version.dll
echo "gebaut: $(pwd)/version.dll ($(stat -c %s version.dll) Byte)"
