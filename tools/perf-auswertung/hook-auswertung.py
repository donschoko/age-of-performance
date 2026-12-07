#!/usr/bin/env python3
"""Auswertung der Mess-DLL (Plan 6.1), 23.11.2026.
Aufruf: hook-auswertung.py <hook-Verzeichnis> <mangohud.csv> <Versatz MangoHud->perf in s, aus auswertung.py>"""
import sys, os, re, struct, csv, bisect, collections, datetime, statistics as st

hd, mcsv, off = sys.argv[1], sys.argv[2], float(sys.argv[3])
NAMES = {0: 'AnimSource::vf36', 2: 'CachedQuery::vf16', 3: 'Feather::vf36', 4: 'ViewInvalidate'}
# tsc -> unix (lineare Regression über cal.txt)
cal = [tuple(map(int, l.split())) for l in open(f'{hd}/cal.txt')]
n = len(cal); mx = sum(a for a, b in cal) / n; my = sum(b for a, b in cal) / n
k = sum((a - mx) * (b - my) for a, b in cal) / sum((a - mx) ** 2 for a, b in cal)
t2u = lambda t: (my + k * (t - mx)) / 1e9
print(f'TSC {1 / k:.3f} GHz, {n} Kalibrierpunkte')

m = re.search(r'(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)-(\d\d)', os.path.basename(mcsv))
mbase = datetime.datetime(*map(int, m.groups())).timestamp() + off
rows = list(csv.reader(open(mcsv)))[3:]
frames = [(mbase + float(r[15]) / 1e9 - float(r[1]) / 1000, mbase + float(r[15]) / 1e9) for r in rows]
fs = [a for a, b in frames]

raw = open(f'{hd}/rec.bin', 'rb').read()
recs = [struct.unpack_from('<QQQQ', raw, i) for i in range(0, len(raw) - 31, 32)]
cnt = [struct.unpack_from('<QQ', open(f'{hd}/cnt.bin', 'rb').read(), i) for i in range(0, os.path.getsize(f'{hd}/cnt.bin') - 15, 16)]
t_lo, t_hi = frames[0][0], frames[-1][1]

# pro Frame: Aufrufe je Ziel, verschiedene Objekte, "neue" Objekte (seit > 2 s nicht gesehen bzw. nie)
per = collections.defaultdict(lambda: {'c': collections.Counter(), 'objs': set(), 'new': 0, 'ret': collections.Counter(), 'tids': set()})
last_seen = {}
mainthreads = collections.Counter()
for tsc, self_, ret, idtid in recs:
    u = t2u(tsc); i = idtid & 0xff; tid = idtid >> 8
    key = (i, self_)
    if t_lo <= u <= t_hi:
        fi = bisect.bisect_right(fs, u) - 1
        if fi >= 0 and u < frames[fi][1]:
            p = per[fi]; p['c'][i] += 1; p['tids'].add(tid); p['ret'][(i, ret)] += 1
            if i == 0:
                p['objs'].add(self_)
                if key not in last_seen or u - last_seen[key] > 2.0: p['new'] += 1
    last_seen[key] = u
    mainthreads[tid] += 1
print('Threads mit Aufrufen:', dict(mainthreads.most_common(5)))

# Zähler Ziel 1 pro Frame
cu = [(t2u(t), c) for t, c in cnt]; cts = [a for a, b in cu]
def cnt_at(u):
    j = bisect.bisect_right(cts, u) - 1; return cu[j][1] if j >= 0 else 0

dur = lambda fi: (frames[fi][1] - frames[fi][0]) * 1000
spikes = [fi for fi in range(len(frames)) if dur(fi) > 80]
normal = [fi for fi in range(len(frames)) if 12 < dur(fi) < 30]
def summary(lab, fl):
    if not fl: return
    g = lambda f: st.median(f(fi) for fi in fl)
    print(f'{lab:8s} n={len(fl):5d}  AnimSource {g(lambda x: per[x]["c"][0]):6.0f}  Objekte {g(lambda x: len(per[x]["objs"])):5.0f}  '
          f'davon neu {g(lambda x: per[x]["new"]):5.0f}  CachedQuery {g(lambda x: per[x]["c"][2]):6.0f}  Feather {g(lambda x: per[x]["c"][3]):5.0f}  '
          f'FrameSet-Zugriffe {g(lambda x: cnt_at(frames[x][1]) - cnt_at(frames[x][0])):8.0f}  Invalidierungen {g(lambda x: per[x]["c"][4]):4.0f} '
          f'(Summe {sum(per[x]["c"][4] for x in fl)})')
print('\nMedian pro Frame:')
summary('Spitzen', spikes); summary('normal', normal)
print('\nEinzelne Spitzen (Zeit relativ zum MangoHud-Start):')
for fi in spikes[:40]:
    p = per[fi]
    print(f'  {frames[fi][0] - mbase + off:7.2f} s {dur(fi):4.0f} ms  AnimSource {p["c"][0]:5d}  Objekte {len(p["objs"]):4d}  neu {p["new"]:4d}  '
          f'Inval {p["c"][4]:3d}  Feather {p["c"][3]:5d}  FrameSet {cnt_at(frames[fi][1]) - cnt_at(frames[fi][0]):8d}')
# Aufrufer (Rücksprungadressen) in Spitzen vs normal
S = collections.Counter(); N = collections.Counter()
for fi in spikes: S.update(per[fi]['ret'])
for fi in normal: N.update(per[fi]['ret'])
print('\nAufrufstellen (Rücksprungadresse) in Spitzen, Anteil pro Frame Spitze/normal:')
for (i, r), v in S.most_common(12):
    print(f'  {NAMES.get(i, i):18s} {r:#x}  {v / len(spikes):8.1f}  {N[(i, r)] / max(len(normal), 1):8.1f}')
