#!/usr/bin/env bash
# perf-Stapel-Aufnahme der Job-System-Arbeiter (TaskThread(n)) statt des Hauptthreads (16.12.2026, Kampf-Hänger Runde 52:
# der Hauptthread wartet unendlich auf ein Ereignis, das ein TaskThread nach 0,3–0,7 s reiner Rechenzeit setzt).
# 99 Hz, 64 KB Stack je Probe; braucht perf_event_paranoid <= 1 für fremde Threads? (-t geht auch bei 2 für eigene Prozesse).
# Rohdaten nach der ersten baum.py-Auswertung löschen (.ketten.pkl reicht), siehe Erinnerung aow4-messdaten-aufraeumen.
# Aufruf: ./stapel-arbeiter.sh [Sekunden, Standard 150] [NAME]
set -u
DAUER=${1:-150}; NAME=${2:-arbeiter}
DIR="$(dirname "$(readlink -f "$0")")"; STAMP=$(date +%Y%m%d-%H%M%S)
OUT="$DIR/messungen/stapel-$NAME-$STAMP.data"
PID=$(pgrep -f "^AOW4\.exe( |$)" | head -1)
[ -z "$PID" ] && { echo "AOW4.exe läuft nicht"; exit 1; }
TIDS=$(for t in /proc/$PID/task/*; do grep -q '^TaskThread' "$t/comm" 2>/dev/null && basename "$t"; done | paste -sd,)
[ -z "$TIDS" ] && { echo "keine TaskThreads gefunden"; exit 1; }
echo "AOW4.exe PID $PID, Arbeiter $TIDS, $DAUER s -> $OUT"
for t in /proc/$PID/task/*; do echo "$(basename "$t") $(cat "$t/comm" 2>/dev/null)"; done > "$DIR/messungen/threads-$STAMP.txt"
cat /proc/$PID/maps > "$DIR/messungen/maps-$STAMP.txt"
perf record -e cpu-clock:u -F 99 -k realtime --user-callchains --call-graph dwarf,65528 \
    -t "$TIDS" -o "$OUT" -- sleep "$DAUER"
echo "Fertig: $OUT ($(du -h "$OUT" | cut -f1))"
