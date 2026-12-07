#!/usr/bin/env bash
# Begleitmonitor fuer Kamera-Ruckler-Messungen (Plan 1b.3/1b.6).
# Wartet auf AOW4.exe und schreibt jede Sekunde: vkd3d-Cache-Groesse, gelesene Bytes, Page-Faults, Swap des Prozesses.
# Aufruf: ./pan-monitor.sh [Sekunden, Standard 900]   -> messungen/pan-YYYYmmdd-HHMMSS.csv
set -u
DAUER=${1:-900}
G="$HOME/.local/share/Steam/steamapps/common/Age of Wonders 4"
OUT="$(dirname "$(readlink -f "$0")")/messungen/pan-$(date +%Y%m%d-%H%M%S).csv"

echo "Warte auf AOW4.exe ..."
PID=""
while [ -z "$PID" ]; do
    # -f mit ^-Anker: comm des Hauptthreads wird von Wine zu "Application Thr" umbenannt, -x greift dann nicht
    PID=$(pgrep -f "^AOW4\.exe( |$)" | head -1)
    [ -z "$PID" ] && sleep 2
done
echo "AOW4.exe PID $PID, schreibe nach $OUT fuer $DAUER s (Strg+C beendet vorzeitig)"
echo "zeit,epoch_ms,cache_bytes,cache_write_bytes,read_bytes,rchar,minflt,majflt,vmswap_kb,rss_kb" > "$OUT"

ENDE=$(( $(date +%s) + DAUER ))
while [ "$(date +%s)" -lt "$ENDE" ] && [ -d "/proc/$PID" ]; do
    c=$(stat -c %s "$G/vkd3d-proton.cache" 2>/dev/null || echo 0)
    w=$(stat -c %s "$G/vkd3d-proton.cache.write" 2>/dev/null || echo 0)
    rb=$(awk '/^read_bytes/{print $2}' "/proc/$PID/io" 2>/dev/null)
    rc=$(awk '/^rchar/{print $2}' "/proc/$PID/io" 2>/dev/null)
    # /proc/pid/stat: Feld 10 minflt, Feld 12 majflt (Kommando in Klammern zuerst abschneiden)
    read -r minf majf < <(sed 's/^.*) //' "/proc/$PID/stat" | awk '{print $8, $10}')
    sw=$(awk '/^VmSwap/{print $2}' "/proc/$PID/status" 2>/dev/null)
    rss=$(awk '/^VmRSS/{print $2}' "/proc/$PID/status" 2>/dev/null)
    echo "$(date +%T),$(date +%s%3N),$c,$w,${rb:-},${rc:-},${minf:-},${majf:-},${sw:-},${rss:-}" >> "$OUT"
    sleep 1
done
echo "Fertig: $OUT ($(($(wc -l < "$OUT") - 1)) Zeilen)"
