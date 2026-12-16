#!/usr/bin/env python3
"""Bildzeiten nach UI-Aktion (Stadt/Rekrutierung/Bauauswahl/Zauberbuch), angelegt 16.12.2026.
Aufruf: ui-aktionen.py <lauf.log> [<lauf2.log> ...] [--csv mangohud.csv] [--fenster 2.8] [--einzeln]
Die Aktionen kommen aus den Zeilen „HH:MM:SS AKTION <Epoche> <name>“ (auto/aow4-test.py, Schritte stadt/rekrutieren/bauen/
zauberbuch), die Bildzeiten aus der MangoHud-CSV, die mh-an im selben Log meldet. Zeitbezug: Erstellungszeit der CSV
(stat %w, ns-genau) + Spalte elapsed; früher nur der Dateiname (±1 s), zu grob für einzelne Hänger.
Pro Aktion: Bilder, deren Ende in [t, t + Fenster] liegt. Kennzahlen:
  max      längstes Bild (= der spürbare Hänger)
  über     Summe (Bildzeit − 16,7 ms) über alle Bilder > 33 ms: Zeit, die gegenüber flüssigen 60 fps fehlt
  n>50     Bilder über 50 ms"""
import sys, os, re, csv, subprocess, datetime, statistics as st, collections

args = sys.argv[1:]
def opt(n, d=None):
    if n in args: i = args.index(n); v = args[i + 1]; del args[i:i + 2]; return v
    return d
CSV = opt('--csv'); FENSTER = float(opt('--fenster', 2.8))
EINZELN = '--einzeln' in args
if EINZELN: args.remove('--einzeln')
MH = os.environ.get('AOP_MANGOHUD_DIR', 'messungen/mangohud')   # Ordner der MangoHud-CSVs (output_folder)

def csv_start(f):
    """Epoche des Aufzeichnungsbeginns: Erstellungszeit der Datei (ns-genau), sonst Dateiname."""
    r = subprocess.run(['stat', '-c', '%w', f], capture_output=True, text=True).stdout.strip()
    m = re.match(r'(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\.(\d+) ([+-]\d{4})', r)
    if m:
        t = datetime.datetime.strptime(m[1] + ' ' + m[3], '%Y-%m-%d %H:%M:%S %z').timestamp()
        return t + int(m[2]) / 10 ** len(m[2])
    d = re.search(r'(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)-(\d\d)', os.path.basename(f))
    return datetime.datetime(*map(int, d.groups())).timestamp()

def bilder(f):
    t0 = csv_start(f)
    rows = list(csv.reader(open(f)))[3:]
    return [(t0 + float(r[15]) / 1e9, float(r[1])) for r in rows if len(r) > 15]

alle = collections.defaultdict(list)    # name -> [(max, über, n50, lauf)]
for lf in args:
    log = open(lf).read().splitlines()
    f = CSV
    if not f:
        m = [re.search(r'MangoHud-Aufzeichnung läuft: (\S+)', z) for z in log]; m = [x for x in m if x]
        if not m: sys.exit(f'{lf}: keine CSV im Log, bitte --csv angeben')
        f = os.path.join(MH, m[-1].group(1))
    fr = bilder(f); ende = [t for t, _ in fr]
    import bisect
    akt = [(float(m[1]), m[2]) for m in (re.search(r' AKTION (\d+\.\d+) (\S+)', z) for z in log) if m]
    if EINZELN: print(f'== {os.path.basename(lf)} ({os.path.basename(f)})')
    for t, n in akt:
        lo, hi = bisect.bisect_left(ende, t), bisect.bisect_right(ende, t + FENSTER)
        sel = [ft for _, ft in fr[lo:hi]]
        if not sel: continue
        mx = max(sel); ueber = sum(x - 16.7 for x in sel if x > 33); n50 = sum(x > 50 for x in sel)
        alle[n].append((mx, ueber, n50, os.path.basename(lf)))
        if EINZELN:
            print(f'{datetime.datetime.fromtimestamp(t).strftime("%H:%M:%S.%f")[:-3]} {n:14s} {len(sel):4d} Bilder  '
                  f'max {mx:6.0f} ms  über {ueber:6.0f} ms  n>50 {n50:2d}')

print(f'Fenster {FENSTER} s nach jedem Klick; max = längstes Bild, über = fehlende Zeit gegenüber 60 fps (Bilder > 33 ms)')
print(f'{"Aktion":14s} {"n":>3s} {"max Median":>10s} {"max Mittel":>10s} {"max min–max":>13s} {"über Median":>11s} {"n>50":>5s}')
for n in sorted(alle, key=lambda k: -st.median(x[0] for x in alle[k])):
    v = alle[n]; mx = [x[0] for x in v]; ue = [x[1] for x in v]
    print(f'{n:14s} {len(v):3d} {st.median(mx):10.0f} {st.mean(mx):10.0f} {min(mx):6.0f}–{max(mx):<6.0f} {st.median(ue):11.0f} '
          f'{st.mean(x[2] for x in v):5.1f}')
