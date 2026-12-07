#!/usr/bin/env python3
"""Schwenk-Ruckler-Auswertung (Plan 1b.2), 23.11.2026.
Aufruf: auswertung.py <perf.data> <mangohud.csv> [Vergleichs-Pickle]
Nimmt PID/Thread-Namen aus threads-<STAMP>.txt neben perf-<STAMP>.data, Startzeit aus dem MangoHud-Dateinamen.
Schreibt <perf.data>.erg.pkl (Hotspot-Funktionen) für Vergleiche zwischen Läufen."""
import sys, os, re, subprocess, struct, bisect, collections, pickle, datetime, statistics as st

data, mcsv = sys.argv[1], sys.argv[2]
cmp = pickle.load(open(sys.argv[3], 'rb')) if len(sys.argv) > 3 else None
stamp = re.search(r'perf-(\d{8}-\d{6})', data)[1]
d = os.path.dirname(os.path.abspath(data))
names = {}
for l in open(f'{d}/threads-{stamp}.txt'):
    p = l.split(None, 1); names[int(p[0])] = p[1].strip() if len(p) > 1 else '?'
PID = min(names)  # Hauptthread hat die kleinste TID = PID

# --- AOW4.exe-Funktionsgrenzen aus .pdata (Text ist SteamStub-verschlüsselt) ---
exe = os.path.expanduser('~/.local/share/Steam/steamapps/common/Age of Wonders 4/AOW4.exe')
b = open(exe, 'rb').read()
o = struct.unpack_from('<I', b, 0x3c)[0]; nsec = struct.unpack_from('<H', b, o + 6)[0]; osz = struct.unpack_from('<H', b, o + 20)[0]
IB = struct.unpack_from('<Q', b, o + 48)[0]; IEND = IB + struct.unpack_from('<I', b, o + 80)[0]
erva, esz = struct.unpack_from('<II', b, o + 24 + 112 + 3 * 8)
for i in range(nsec):
    s = o + 24 + osz + 40 * i; vs, va, rs, ra = struct.unpack_from('<IIII', b, s + 8)
    if va <= erva < va + vs: eoff = erva - va + ra
fn = sorted(struct.unpack_from('<II', b, eoff + 12 * k) for k in range(esz // 12)); fs = [s for s, e in fn]
def func(x):
    r = x - IB; i = bisect.bisect_right(fs, r) - 1
    return fn[i][0] + IB if i >= 0 and r < fn[i][1] else None

# --- MangoHud ---
m = re.search(r'(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)-(\d\d)', os.path.basename(mcsv))
mbase = datetime.datetime(*map(int, m.groups())).timestamp()
rows = list(__import__('csv').reader(open(mcsv)))[3:]
fr = [(float(r[15]) / 1e9, float(r[1]) / 1000) for r in rows]

# --- perf ---
out = subprocess.run(['perf', 'script', '-i', data, '-F', 'tid,time,ip,dso'], capture_output=True, text=True).stdout
rx = re.compile(r'^\s*(\d+)\s+([\d.]+):\s+([0-9a-f]+)\s+\((.*)\)\s*$')
samples = []
for l in out.splitlines():
    mm = rx.match(l)
    if mm: samples.append((float(mm[2]), int(mm[1]), int(mm[3], 16), mm[4]))
T0, T1 = samples[0][0], samples[-1][0]

# Versatz über Render-Thread-Ruhe in den Spitzen bestimmen
RT = {t for t, n in names.items() if n == 'Render Thread'}
B = 0.005; nb = int((T1 - T0) / B) + 1; r = [0] * nb
for t, tid, ip, dso in samples:
    if tid in RT: r[int((t - T0) / B)] += 1
spk = [(te, f) for te, f in fr if f > 0.08]
def score(off):
    v = []
    for te, f in spk:
        i0 = int((mbase + te + off - f - T0) / B); i1 = int((mbase + te + off - T0) / B)
        if 0 <= i0 and i1 < nb and i1 > i0: v.append(sum(r[i0:i1]) / (i1 - i0))
    return st.mean(v) if v else 9
off = min((score(k / 100), k / 100) for k in range(-150, 150))[1]
base = mbase + off
sp = [(te - f, te) for te, f in fr if f > 0.08 and T0 < mbase + te + off - f and mbase + te + off < T1]
norm = [(te - f, te) for te, f in fr if 0.012 < f < 0.03 and T0 < mbase + te + off - f and mbase + te + off < T1]
inside = [(te, f) for te, f in fr if T0 < mbase + te + off < T1]

print(f'Versatz MangoHud->perf {off:+.2f} s, perf-Fenster {T1 - T0:.0f} s, {len(inside)} Frames darin')
ft = [f * 1000 for te, f in inside]
dur = inside[-1][0] - inside[0][0]
print(f'Frametime-Median {st.median(ft):.1f} ms, {len(ft) / dur:.1f} fps, >33 ms: {sum(x > 33 for x in ft)}, '
      f'>80 ms: {len(sp)} ({len(sp) / dur * 60:.1f}/min), max {max(ft):.0f} ms')
if sp:
    print(f'Spitzen-Dauer Median {st.median([(b_ - a) * 1000 for a, b_ in sp]):.0f} ms')

sa = [a for a, _ in sp]; na = [a for a, _ in norm]
def inw(t, w, ws):
    i = bisect.bisect_right(ws, t) - 1; return i >= 0 and t < w[i][1]
S = collections.Counter(); N = collections.Counter(); TS = collections.Counter(); TN = collections.Counter()
grp = lambda tid: 'MAIN' if tid == PID else ('TaskThread*' if names.get(tid, '').startswith('TaskThread') else names.get(tid, '?'))
for t, tid, ip, dso in samples:
    tt = t - base
    a = inw(tt, sp, sa); n = (not a) and inw(tt, norm, na)
    if not (a or n): continue
    (TS if a else TN)[grp(tid)] += 1
    if tid == PID and IB <= ip < IEND: (S if a else N)[func(ip)] += 1
ds = sum(b_ - a for a, b_ in sp) or 1; dn = sum(b_ - a for a, b_ in norm) or 1
print('\nKerne belegt     Spitzen  normal')
for k in ['MAIN', 'TaskThread*', 'Render Thread']: print(f'  {k:15s} {TS[k] / 999 / ds:5.2f}  {TN[k] / 999 / dn:5.2f}')
ts = sum(S.values()) or 1; tn = sum(N.values()) or 1
print('\nHotspot-Funktionen des Hauptthreads in Spitzen:')
for k, v in S.most_common(12):
    extra = f'   (Vorlauf: {100 * cmp["S"].get(k, 0) / cmp["ts"]:.1f} %)' if cmp else ''
    print(f'  {k or 0:#012x}  {100 * v / ts:5.1f} %  normal {100 * N[k] / tn:5.2f} %{extra}')
# ms Hotspot-Code pro Spitze: wie viel kostet der Spitzen-Pfad absolut?
spec = {k for k, v in S.items() if v / ts > 0.004 and (N[k] / tn) < 0.002}
if cmp: spec = cmp['spec']
ms = sum(S[k] for k in spec) / 999 * 1000 / max(len(sp), 1)
print(f'\nSpitzen-spezifischer Code: {len(spec)} Funktionen, {ms:.0f} ms pro Spitze')
if not cmp:
    pickle.dump({'S': S, 'ts': ts, 'spec': spec}, open(data + '.erg.pkl', 'wb'))
