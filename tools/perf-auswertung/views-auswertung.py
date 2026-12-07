#!/usr/bin/env python3
"""Lebenszyklus der GCMViewer-Views aus DLL v5 (views.bin), 23.11.2026.
Aufruf: views-auswertung.py <hook-Verzeichnis> <Beginn Stillphase HH:MM:SS> [<dump.bin.idx.pkl>]
Phasen wie schwenk-auto.py: 20 s still, dann je 15 s links/rechts/runter/hoch, 2 Runden."""
import sys, os, struct, collections, pickle, datetime, bisect

hd, start = sys.argv[1], sys.argv[2]
idx = sys.argv[3] if len(sys.argv) > 3 else (os.environ.get('AOP_DUMP') or os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'dump', 'AOW4-mem.bin')) + '.idx.pkl'
prim, fn, vmeth, vft_name, callers = pickle.load(open(idx, 'rb'))
def cname(rva):
    n = vft_name.get(rva)
    if not n: return f'vt@{rva:#x}'
    p = n[4:-2].split('@'); return '::'.join(reversed([x for x in p if x]))

cal = [tuple(map(int, l.split())) for l in open(f'{hd}/cal.txt')]
k = (cal[-1][1] - cal[0][1]) / (cal[-1][0] - cal[0][0]); t2u = lambda t: (cal[0][1] + k * (t - cal[0][0])) / 1e9
h, m, s = map(int, start.split(':'))
T0 = datetime.datetime(2026, 11, 23, h, m, s).timestamp()
PH = ['still'] + [f'R{r} {n}' for r in (1, 2) for n in ('links', 'rechts', 'runter', 'hoch')]
def phase(u):
    if u < 0: return 'vorher'
    if u < 20: return 'still'
    i = int((u - 20) // 15); return PH[1 + i] if i < 8 else 'danach'

raw = open(f'{hd}/views.bin', 'rb').read()
ev = []
for i in range(0, len(raw) - 31, 32):
    tsc, viewer, view, vt, kind, f158, f159, _ = struct.unpack_from('<QQQIBBBB', raw, i)
    ev.append((t2u(tsc) - T0, viewer, view, vt, kind, f158, f159))
init = [e for e in ev if e[4] == 0]
print(f'Erstbestand: {len(init)} Views, Viewer {init[0][1]:#x}' if init else 'kein Erstbestand')
for c, n in collections.Counter(cname(e[3]) for e in init).most_common(12): print(f'   {n:5d}  {c}')

# Ereignisse ohne Flackern (Paare innerhalb 150 ms = inkonsistenter Lesevorgang)
life = collections.defaultdict(list)
for e in ev:
    if e[4] in (1, 2): life[e[2]].append(e)
clean = []
for v, es in life.items():
    es.sort()
    j = 0
    while j < len(es):
        if j + 1 < len(es) and es[j][4] != es[j + 1][4] and es[j + 1][0] - es[j][0] < 0.15: j += 2; continue
        clean.append(es[j]); j += 1
clean.sort()
print(f'\nEreignisse: {len(clean)} (nach Flacker-Filter, roh {sum(len(x) for x in life.values())})')
per = collections.defaultdict(lambda: [0, 0])
for e in clean: per[phase(e[0])][e[4] - 1] += 1
print('Phase          neu   weg')
for p in ['vorher'] + PH + ['danach']:
    if p in per: print(f'{p:12s} {per[p][0]:5d} {per[p][1]:5d}')
print('\nKlassen der neuen / abgeräumten Views während des Schwenkens:')
cn = collections.Counter(cname(e[3]) for e in clean if e[4] == 1 and 20 <= e[0] < 140)
cw = collections.Counter(cname(e[3]) for e in clean if e[4] == 2 and 20 <= e[0] < 140)
for c in sorted(set(cn) | set(cw), key=lambda c: -(cn[c] + cw[c]))[:15]: print(f'   neu {cn[c]:4d}  weg {cw[c]:4d}  {c}')

# Lebensdauer: neu -> weg
born = {}; lt = []
for e in clean:
    if e[4] == 1: born[e[2]] = e[0]
    elif e[4] == 2 and e[2] in born: lt.append(e[0] - born.pop(e[2]))
if lt:
    lt.sort(); print(f'\nLebensdauer abgeräumter neuer Views: n={len(lt)}, Median {lt[len(lt) // 2]:.1f} s, min {lt[0]:.1f}, max {lt[-1]:.1f}')

# Neuaufbauten (rec.bin, id 4) gegen Erscheinen
recs = open(f'{hd}/rec.bin', 'rb').read(); reb = []; an = []
for i in range(0, len(recs) - 31, 32):
    t, sf, r, it = struct.unpack_from('<QQQQ', recs, i)
    if it & 0xff == 4: reb.append((t2u(t) - T0, sf, r))
    elif it & 0xff == 0: an.append(t2u(t) - T0)
an.sort()
appear = {}
for e in clean:
    if e[4] == 1: appear.setdefault(e[2], []).append(e[0])
vt_of = {e[2]: e[3] for e in ev}
print('\nGroße Neuaufbauten (>=60 AnimSources) während des Schwenkens:')
for u, v, r in reb:
    if not 20 <= u < 140: continue
    n = bisect.bisect_left(an, u + 0.15) - bisect.bisect_left(an, u)
    if n < 60: continue
    ap = [a for a in appear.get(v, []) if abs(a - u) < 2]
    gone = [e[0] for e in clean if e[2] == v and e[4] == 2 and e[0] > u]
    print(f'  {u:6.2f} s {phase(u):10s} AnimSource {n:3d}  {cname(vt_of.get(v, 0)):35s}  View neu erschienen: '
          f'{"ja, %+.2f s" % (ap[0] - u) if ap else "nein"}  wieder weg: {"nach %.1f s" % (gone[0] - u) if gone else "nein"}')
