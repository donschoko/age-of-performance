#!/usr/bin/env python3
"""Bildzeit-Kennzahlen im Kampffenster (AKTION autokampf-an .. kampf-ende) je Lauf-Log (16.12.2026, Kampf-Hänger Runde 52).
Sucht die MangoHud-CSV, deren Zeitraum das Fenster abdeckt. Aufruf: kampf-fenster.py LAUF.log [LAUF.log ...]"""
import sys, os, re, csv, glob
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mhzeit import csv_start
MH = os.path.expanduser('~/Mods/aow4-lags/messungen/mangohud')
csvs = []
for f in glob.glob(MH + '/AOW4_*.csv'):
    try: csvs.append((csv_start(f), os.path.getmtime(f), f))
    except Exception: pass
print(f'{"Lauf":28s} {"Dauer":>6s} {"fps":>5s} {"p99":>6s} {">50":>4s} {">100":>5s} {">250":>5s} {">500":>5s} {"Summe>100":>9s} {"max":>6s}')
for lauf in sys.argv[1:]:
    t = {m[2]: float(m[1]) for m in re.finditer(r'AKTION (\d+\.\d+) (\S+)', open(lauf).read())}
    if 'autokampf-an' not in t or 'kampf-ende' not in t: print(os.path.basename(lauf), 'ohne Kampffenster'); continue
    a, e = t['autokampf-an'], t['kampf-ende']
    cand = [c for c in csvs if c[0] <= a and c[1] >= e]
    if not cand: print(os.path.basename(lauf), 'keine MangoHud-CSV'); continue
    s0, _, f = max(cand)
    ft = []
    for r in list(csv.reader(open(f)))[3:]:
        try: x, el = float(r[1]), int(r[-1]) / 1e9
        except (ValueError, IndexError): continue
        if a <= s0 + el <= e: ft.append(x)
    v = sorted(ft); n = len(v); d = e - a
    print(f'{os.path.basename(lauf)[:28]:28s} {d:6.0f} {n / d:5.1f} {v[int(n * .99)]:6.1f} {sum(x > 50 for x in v):4d} {sum(x > 100 for x in v):5d} '
          f'{sum(x > 250 for x in v):5d} {sum(x > 500 for x in v):5d} {sum(x for x in v if x > 100) / 1000:8.1f}s {v[-1]:6.0f}')
