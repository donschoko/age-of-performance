#!/usr/bin/env python3
"""Frametime-Statistik eines schwenk-auto.py-Laufs pro Phase (aus der MangoHud-CSV allein), 23.11.2026.
Aufruf: mh-phasen.py <mangohud.csv> [still=20] [phase=15] [runden=2] [vorlauf_s]
Vorlauf: Sekunden zwischen CSV-Start und Beginn der Stillphase (Standard 0) oder @HH:MM:SS.mmm aus dem schwenk-auto-Log."""
import sys, csv, statistics as st
f = sys.argv[1]; still = float(sys.argv[2]) if len(sys.argv) > 2 else 20; ph = float(sys.argv[3]) if len(sys.argv) > 3 else 15
rd = int(sys.argv[4]) if len(sys.argv) > 4 else 2; v = sys.argv[5] if len(sys.argv) > 5 else '0'
if v.startswith('@'):  # Uhrzeit der Stillphase -> Versatz zum CSV-Start (aus dem Dateinamen)
    import re, datetime, os
    m = re.search(r'(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)-(\d\d)', os.path.basename(f))
    t0 = datetime.datetime(*map(int, m.groups())).timestamp()
    hh, mm, ss = v[1:].split(':'); d = datetime.datetime.fromtimestamp(t0)
    v = d.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0).timestamp() + float(ss) - t0
v = float(v)
rows = list(csv.reader(open(f)))[3:]
fr = [(float(r[15]) / 1e9, float(r[1])) for r in rows]
names = ['still'] + [f'R{r + 1} {n}' for r in range(rd) for n in ('links', 'rechts', 'runter', 'hoch')]
bounds = [(v, v + still)] + [(v + still + i * ph, v + still + (i + 1) * ph) for i in range(4 * rd)]
def stat(lab, sel):
    if not sel: return
    d = bounds_d = sum(sel) / 1000
    print(f'{lab:12s} {len(sel):5d} Frames  Median {st.median(sel):5.1f} ms  fps {len(sel) / d:5.1f}  >33ms {sum(x > 33 for x in sel):4d}  '
          f'>50ms {sum(x > 50 for x in sel):3d}  >80ms {sum(x > 80 for x in sel):3d}  max {max(sel):4.0f}')
for n, (a, b) in zip(names, bounds): stat(n, [ft for t, ft in fr if a <= t < b])
pan = [ft for t, ft in fr if bounds[1][0] <= t < bounds[-1][1]]
print('-' * 100); stat('Schwenken', pan)
print(f'Schwenken: >80 ms pro Minute {sum(x > 80 for x in pan) / (sum(pan) / 60000):.1f}, Zeitanteil in Frames >50 ms {sum(x for x in pan if x > 50) / sum(pan) * 100:.1f} %')
