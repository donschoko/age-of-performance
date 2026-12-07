#!/usr/bin/env bash
# perf-Aufnahme fuer Kamera-Ruckler (Plan 1b.2 -> 3.1/3.2), angelegt 23.11.2026.
# Erst starten, wenn der Save geladen ist. Zeichnet AOW4.exe mit allen Threads auf:
#   cpu-clock 999 Hz (Hardware-Zyklen gehen nicht mit -k realtime), Kontextwechsel (--switch-events),
#   Zeitstempel in Wanduhrzeit (-k realtime), damit sie direkt neben MangoHud- und pan-monitor-CSV passen.
# Startet parallel pan-monitor.sh. Aufruf: ./perf-aufnahme.sh [Sekunden, Standard 150]
set -u
DAUER=${1:-150}
DIR="$(dirname "$(readlink -f "$0")")"
STAMP=$(date +%Y%m%d-%H%M%S)
OUT="$DIR/messungen/perf-$STAMP.data"

PID=$(pgrep -f "^AOW4\.exe( |$)" | head -1)
[ -z "$PID" ] && { echo "AOW4.exe laeuft nicht"; exit 1; }
echo "AOW4.exe PID $PID, Aufnahme $DAUER s -> $OUT"

"$DIR/pan-monitor.sh" "$DAUER" &
MON=$!
trap 'kill $MON 2>/dev/null' EXIT

# Thread-Namen sichern (Wine setzt sie per SetThreadDescription, perf sieht nur comm)
for t in /proc/$PID/task/*; do echo "$(basename "$t") $(cat "$t/comm" 2>/dev/null)"; done > "$DIR/messungen/threads-$STAMP.txt"

cp /proc/$PID/maps "$DIR/messungen/maps-$STAMP.txt" 2>/dev/null   # Lage der relozierten DLLs

perf record -e cpu-clock -F 999 --switch-events -k realtime -p "$PID" -o "$OUT" -- sleep "$DAUER"
wait $MON
echo "Fertig: $OUT"
