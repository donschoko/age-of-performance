#!/usr/bin/env python3
"""Kampf-Replays: Hänger pro Ereignis (Plan 1c.1/1c.3), angelegt 23.11.2026.
Aufruf: replay-ereignisse.py <Game*.clg> <mangohud.csv> [--liste]
- teilt das Log in Replays (Trigger replay -> zurück in TPlayGPFES), Abschnitte: laden (TCombatOpen), Replay (TCombatShow),
  Abbau (TCombatHide/Close)
- gleicht .clg-Zeit und MangoHud über die Hänger >=0,4 s ab, die in beiden auftauchen (Versatz = Median)
- pro Ereignis (Figurentod, Fähigkeit, Fail-safe ...) die längste Bildzeit im Fenster danach -> Kosten pro Ereignis
- Hänger aus MangoHud (>=80 ms) mit dem letzten Log-Ereignis davor"""
import sys, os, re, csv, bisect, datetime, statistics as st, collections
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import clg

p, mcsv = sys.argv[1], sys.argv[2]; LISTE = '--liste' in sys.argv
b = clg.birth(p)
recs = [(b + t, cat, (m if isinstance(m, str) else m.decode('latin1', 'replace')).strip()) for t, tid, lvl, cat, m in clg.records(p)]
RE_HANG = re.compile(r'ProcessFrame\(\) not called for ([0-9.]+) seconds')
hms = lambda u: datetime.datetime.fromtimestamp(u).strftime('%H:%M:%S.%f')[:-3]

# MangoHud: Frames (Start, Ende, Dauer ms) in Unix-Zeit (Basis = Dateiname, sekundengenau -> Versatz unten)
m = re.search(r'(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)-(\d\d)', os.path.basename(mcsv))
mb = datetime.datetime(*map(int, m.groups())).timestamp()
rows = list(csv.reader(open(mcsv)))[3:]
fr = [(mb + float(r[15]) / 1e9, float(r[1]), float(r[4]) if r[4] else 0.0) for r in rows]  # Ende, ms, gpu_load
# Versatz: clg-Hänger (Ende, Dauer) gegen MangoHud-Frames >=400 ms
hl = [(u, float(h.group(1))) for u, c, x in recs if (h := RE_HANG.search(x))]
big = [(e, ms) for e, ms, g in fr if ms >= 400]
offs = []
for u, d in hl:
    if d < 0.4: continue
    c = [(abs(e - u), e - u, ms) for e, ms in big if abs(ms / 1000 - d) < 0.25 * d + 0.05 and abs(e - u) < 3]
    if c: offs.append(min(c)[1])
off = st.median(offs) if offs else 0.0
print(f'Log {os.path.basename(p)}, MangoHud {os.path.basename(mcsv)}; Abgleich über {len(offs)} Hänger: MangoHud = Log {off:+.3f} s'
      f' (Streuung {(max(offs) - min(offs)) if offs else 0:.3f} s)')
fe = [e - off for e, ms, g in fr]  # Frame-Enden in Log-Zeit
def frames(a, z): i, j = bisect.bisect_left(fe, a), bisect.bisect_right(fe, z); return [(fe[k], fr[k][1], fr[k][2]) for k in range(i, j)]

# Replays segmentieren
segs = []
for i, (u, c, x) in enumerate(recs):
    if 'Trigger replay' in x:
        # Ablauf: TCombatOpen (laden) -> TCombatShow (Replay) -> [kurz TPlay mit Ergebnis] -> TCombatHide -> TCombatClose -> TPlay
        s = {'t0': u, 'open': None, 'show': None, 'hide': None, 'abbau': None, 'close': None, 'end': None}
        for v, c2, y in recs[i + 1:]:
            if 'Entering state TCombatOpenGPFES' in y and not s['open']: s['open'] = v
            elif 'Entering state TCombatShowGPFES' in y and not s['show']: s['show'] = v
            elif 'Leaving state TCombatShowGPFES' in y and not s['hide']: s['hide'] = v
            elif 'Entering state TCombatHideGPFES' in y and not s['abbau']: s['abbau'] = v
            elif 'Entering state TCombatCloseGPFES' in y: s['close'] = v
            elif 'Entering state TPlayGPFES' in y and s['close']: s['end'] = v; break
            elif 'Trigger replay' in y: break
        segs.append(s)

EV = [('Figurentod', re.compile(r'^Killing figure in slot')),
      ('Fähigkeit', re.compile(r'TUnitUseAbilityAction|Distributing \d+ ability variation')),
      ('FX fehlt', re.compile(r'Could not find a valid FX sequencer')),
      ('Fail-safe FX', re.compile(r'Fail safe triggered while waiting for an FX')),
      ('Safety net Anim', re.compile(r'Safety net triggered in WaitAct')),
      ('Prop NULL', re.compile(r'spawn a prop with a prop resource, but the resource was NULL')),
      ('Reins_Root', re.compile(r"Could not find bone with name 'Reins_Root'")),
      ('Zugwechsel', re.compile(r'TTacticalReadyEndTurnAction|Start of turn|BeginTurn', re.I))]
def kind(x):
    for n, r in EV:
        if r.search(x): return n

for k, s in enumerate(segs):
    print(f'\n=== Replay {k + 1}: Trigger {hms(s["t0"])}, Kampfkarte laden {(s["show"] - s["open"]) if s["show"] else 0:.1f} s, '
          f'Replay {(s["hide"] - s["show"]) if s["hide"] and s["show"] else 0:.1f} s, Abbau {(s["end"] - s["abbau"]) if s["end"] and s["abbau"] else 0:.1f} s')
    for lab, a, z in (('laden', s['open'], s['show']), ('Replay', s['show'], s['hide']), ('Abbau', s['abbau'], s['end'] and s['end'] + 3)):
        if not (a and z): continue
        f = [ms for e, ms, g in frames(a, z)]
        if not f: continue
        gl = [g for e, ms, g in frames(a, z)]
        print(f'  {lab:7s} {len(f):5d} Frames  Median {st.median(f):5.1f} ms  >50 ms {sum(x > 50 for x in f):4d}  >80 ms {sum(x > 80 for x in f):4d}  '
              f'>500 ms {sum(x > 500 for x in f):3d}  max {max(f):6.0f} ms  Summe >50 ms {sum(x for x in f if x > 50) / 1000:5.1f} s  GPU-Last Median {st.median(gl):3.0f} %')
    if not (s['show'] and s['hide']): continue
    ev = [(u, kind(x), x) for u, c, x in recs if s['show'] <= u < s['hide'] and kind(x)]
    # Kosten pro Ereignis: längste Bildzeit in (u, u+0.6 s]; zum Vergleich Zufallsfenster gleicher Länge
    cost = collections.defaultdict(list)
    for u, n, x in ev:
        f = [ms for e, ms, g in frames(u, u + 0.6)]
        if f: cost[n].append(max(f))
    base = [max(ms for e, ms, g in frames(t, t + 0.6) or [(0, 0, 0)]) for t in [s['show'] + 0.5 * i for i in range(int((s['hide'] - s['show']) / 0.5))]]
    print(f'  Längste Bildzeit in 0,6 s nach dem Ereignis (Median / max / Anzahl >80 ms); Vergleich beliebige Fenster: '
          f'{st.median(base):.0f} / {max(base):.0f} / {sum(x > 80 for x in base)} von {len(base)}')
    for n, v in sorted(cost.items(), key=lambda kv: -len(kv[1])):
        print(f'    {n:15s} n={len(v):4d}  Median {st.median(v):6.0f} ms  max {max(v):6.0f} ms  >80 ms {sum(x > 80 for x in v):4d}  >300 ms {sum(x > 300 for x in v):3d}')
    # Spitzen >=80 ms im Replay mit dem letzten Ereignis davor
    sp = [(e, ms) for e, ms, g in frames(s['show'], s['hide']) if ms >= 80]
    last = collections.Counter()
    for e, ms in sp:
        st_ = e - ms / 1000
        prev = [(u, n) for u, n, x in ev if st_ - 0.6 <= u <= st_ + 0.02]
        last[prev[-1][1] if prev else '(kein Ereignis)'] += 1
    print(f'  Spitzen >=80 ms: {len(sp)}, letztes Ereignis davor (0,6 s): ' + ', '.join(f'{n} {c}' for n, c in last.most_common()))
    if LISTE:
        for e, ms in sp:
            st_ = e - ms / 1000
            prev = [x for u, n, x in ev if st_ - 0.6 <= u <= st_ + 0.02]
            print(f'    {hms(st_)} {ms:6.0f} ms  {prev[-1][:90] if prev else ""}')

# Hänger außerhalb der Replays (Weltkarte), zur Einordnung
out = [(e, ms) for e, ms, g in zip(fe, (r[1] for r in fr), (r[2] for r in fr)) if ms >= 500 and not any(s['t0'] - 1 <= e <= (s['end'] or s['t0']) + 3 for s in segs)]
print(f'\nHänger >=500 ms außerhalb der Replays: {len(out)}: ' + ', '.join(f'{hms(e - ms / 1000)} {ms:.0f} ms' for e, ms in out[:12]))
