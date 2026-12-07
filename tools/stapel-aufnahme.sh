#!/usr/bin/env bash
# perf-Aufnahme MIT Stack-Kopie für Aufrufbäume (3D-Darstellung/Endgame, angelegt 28.11.2026).
# Nur der Hauptthread (TID = PID), 249 Hz, 64 KB Benutzer-Stack je Probe (~16 MB/s; bis 05.12. 32 KB: 90 % Abbruch „Stack-Ende“), nur Benutzermodus:
# --user-callchains geht ohne sudo (perf_event_paranoid=2), ein normales -g/--call-graph dagegen nicht.
# Auswertung: perf-auswertung/baum.py messungen/stapel-<NAME>-<STAMP>.data [--mh <mangohud.csv>]
# Aufruf: ./stapel-aufnahme.sh [Sekunden, Standard 600] [NAME, Standard lauf]
set -u
DAUER=${1:-600}
NAME=${2:-lauf}
DIR="$(dirname "$(readlink -f "$0")")"
STAMP=$(date +%Y%m%d-%H%M%S)
OUT="$DIR/messungen/stapel-$NAME-$STAMP.data"

PID=$(pgrep -f "^AOW4\.exe( |$)" | head -1)
[ -z "$PID" ] && { echo "AOW4.exe läuft nicht"; exit 1; }
echo "AOW4.exe PID $PID, Aufnahme höchstens $DAUER s -> $OUT"

for t in /proc/$PID/task/*; do echo "$(basename "$t") $(cat "$t/comm" 2>/dev/null)"; done > "$DIR/messungen/threads-$STAMP.txt"
cat /proc/$PID/maps > "$DIR/messungen/maps-$STAMP.txt"   # Lage der Module (cat statt cp: keine schreibgeschützte Kopie)

perf record -e cpu-clock:u -F 249 -k realtime --user-callchains --call-graph dwarf,65528 \
    -t "$PID" -o "$OUT" -- sleep "$DAUER"
echo "Fertig: $OUT ($(du -h "$OUT" | cut -f1))"
