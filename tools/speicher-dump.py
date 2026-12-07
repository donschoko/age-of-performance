#!/usr/bin/env python3
"""Liest das entschlüsselte AOW4.exe-Abbild aus dem laufenden Prozess (nur lesend, Plan 5), angelegt 23.11.2026.
Die .text auf der Platte ist SteamStub-verschlüsselt, im Speicher liegt sie entschlüsselt vor.
Ergebnis: dump/AOW4-mem.bin im Speicherlayout (Offset = RVA), plus maps-Snapshot. Nur für die eigene Analyse."""
import os, re, struct, subprocess, sys, time

D = os.path.dirname(os.path.abspath(__file__))
pid = subprocess.run(['pgrep', '-f', r'^AOW4\.exe( |$)'], capture_output=True, text=True).stdout.split()
if not pid: sys.exit('AOW4.exe läuft nicht')
pid = int(pid[0])
exe = os.path.expanduser('~/.local/share/Steam/steamapps/common/Age of Wonders 4/AOW4.exe')
b = open(exe, 'rb').read(4096)
o = struct.unpack_from('<I', b, 0x3c)[0]
IB = struct.unpack_from('<Q', b, o + 48)[0]; SZ = struct.unpack_from('<I', b, o + 80)[0]
stamp = time.strftime('%Y%m%d-%H%M%S')
os.makedirs(f'{D}/dump', exist_ok=True)
maps = open(f'/proc/{pid}/maps').read()
open(f'{D}/dump/maps.txt', 'w').write(maps)

out = bytearray(SZ); ok = bad = 0
with open(f'/proc/{pid}/mem', 'rb', buffering=0) as m:
    for off in range(0, SZ, 4096):
        try:
            m.seek(IB + off); out[off:off + 4096] = m.read(4096); ok += 1
        except OSError:
            bad += 1
fn = f'{D}/dump/AOW4-mem.bin'
open(fn, 'wb').write(out)
# Plausibilitätsprüfung: typischer MSVC-Prolog-Anteil in .text
txt = bytes(out[0x1000:0x1000 + 0x200000])
print(f'PID {pid}, Abbild {IB:#x}+{SZ:#x}: {ok} Seiten gelesen, {bad} nicht lesbar -> {fn}')
print('Prolog-Muster (48 89 5C 24) im ersten 2-MB-Block:', txt.count(b'\x48\x89\x5c\x24'), '(verschlüsselt wären es ~30)')
