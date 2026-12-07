#!/usr/bin/env python3
"""CPU-Profil pro Abschnitt (Plan 1c.3), angelegt 23.11.2026.
Aufruf: kampf-perf.py <perf.data> <mangohud.csv> <Versatz MangoHud->Log s> NAME=HH:MM:SS.mmm-HH:MM:SS.mmm [...] [--top 25]
perf wurde mit -k realtime aufgenommen: Zeitstempel = Unix-Zeit, also direkt mit .clg-Zeiten vergleichbar.
Der Versatz (aus replay-ereignisse.py, „MangoHud = Log -0.711 s“) richtet die MangoHud-Frames auf die Log-Zeit aus.
Ausgabe je Abschnitt: fps, Bildzeit, belegte Kerne je Thread-Gruppe, Hauptthread-ms pro Bild nach DSO und nach Funktion.
Zwischenspeicher: <perf.data>.samples.pkl (tid, time, ip, dso) – das perf script über 1,5 GB dauert sonst jedes Mal Minuten."""
import sys, os, re, subprocess, struct, bisect, collections, pickle, datetime, csv, statistics as st
from array import array

data, mcsv, moff = sys.argv[1], sys.argv[2], float(sys.argv[3])
TOP = int(sys.argv[sys.argv.index('--top') + 1]) if '--top' in sys.argv else 25
wins = [a for a in sys.argv[4:] if '=' in a]
stamp = re.search(r'perf-(\d{8}-\d{6})', data)[1]
d = os.path.dirname(os.path.abspath(data))
names = {}
for l in open(f'{d}/threads-{stamp}.txt'):
    p = l.split(None, 1); names[int(p[0])] = p[1].strip() if len(p) > 1 else '?'
PID = min(names)
day = datetime.datetime.strptime(stamp[:8], '%Y%m%d')
def ts(hms):
    h, m, s = hms.split(':'); return day.replace(hour=int(h), minute=int(m)).timestamp() + float(s)

# AOW4.exe-Funktionsgrenzen (.pdata ist unverschlüsselt)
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

# Primärfunktion (Chained-Unwind-Teile zusammenfassen) aus dem Index von benennen.py, falls vorhanden
IDX = (os.environ.get('AOP_DUMP') or os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'dump', 'AOW4-mem.bin')) + '.idx.pkl'
prim, vmeth = {}, {}
if os.path.exists(IDX):
    prim, _fn, vmeth, _vn, _c = pickle.load(open(IDX, 'rb'))
def label(rva):
    v = vmeth.get(rva)
    if not v: return ''
    dm = lambda n: '::'.join(reversed([x for x in n[4:-2].split('@') if x]))
    return ', '.join(dm(x.split('::vf')[0]) + '::vf' + x.split('::vf')[1] for x in v[:2]) + (f' (+{len(v) - 2})' if len(v) > 2 else '')

cache = data + '.samples.pkl'
if os.path.exists(cache):
    T, TID, IP, DI, DSOS = pickle.load(open(cache, 'rb'))
else:
    T, TID, IP, DI = array('d'), array('i'), array('Q'), array('H'); DSOS = []; dmap = {}
    rx = re.compile(r'^\s*(\d+)\s+([\d.]+):\s+([0-9a-f]+)\s+\((.*)\)\s*$')
    pr = subprocess.Popen(['perf', 'script', '-i', data, '-F', 'tid,time,ip,dso'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    for l in pr.stdout:
        mm = rx.match(l)
        if not mm: continue
        ds = os.path.basename(mm[4])
        if ds not in dmap: dmap[ds] = len(DSOS); DSOS.append(ds)
        T.append(float(mm[2])); TID.append(int(mm[1])); IP.append(int(mm[3], 16)); DI.append(dmap[ds])
    pr.wait()
    pickle.dump((T, TID, IP, DI, DSOS), open(cache, 'wb'))
print(f'{len(T)} Samples, {T[0] and datetime.datetime.fromtimestamp(T[0]).strftime("%H:%M:%S")}–'
      f'{datetime.datetime.fromtimestamp(T[-1]).strftime("%H:%M:%S")}, Hauptthread {PID}')

m = re.search(r'(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)-(\d\d)', os.path.basename(mcsv))
mb = datetime.datetime(*map(int, m.groups())).timestamp() - moff
fr = [(mb + float(r[15]) / 1e9, float(r[1]), float(r[4] or 0)) for r in list(csv.reader(open(mcsv)))[3:]]
fe = [x[0] for x in fr]
grp = lambda tid: 'Hauptthread' if tid == PID else ('TaskThread*' if names.get(tid, '').startswith('TaskThread') else names.get(tid, '?'))

for w in wins:
    nm, rng = w.split('='); a, z = map(ts, rng.split('-')); dur = z - a
    f = fr[bisect.bisect_left(fe, a):bisect.bisect_right(fe, z)]
    nf = len(f) or 1
    i0, i1 = bisect.bisect_left(T, a), bisect.bisect_right(T, z)
    G = collections.Counter(); MD = collections.Counter(); MF = collections.Counter()
    for k in range(i0, i1):
        tid = TID[k]; G[grp(tid)] += 1
        if tid == PID:
            MD[DSOS[DI[k]]] += 1
            ip = IP[k]
            if IB <= ip < IEND:
                r = func(ip); r = prim.get(r - IB, r - IB) if r else None
                MF[r] += 1
    per = lambda n: n / 999 * 1000 / nf  # ms CPU pro Bild
    print(f'\n=== {nm}: {dur:.0f} s, {len(f)} Bilder, {len(f) / dur:.1f} fps, Bildzeit Median {st.median([x[1] for x in f]) if f else 0:.1f} ms, '
          f'GPU-Last Median {st.median([x[2] for x in f]) if f else 0:.0f} %')
    print('  belegte Kerne: ' + ', '.join(f'{g} {v / 999 / dur:.2f}' for g, v in G.most_common(6)))
    tot = sum(MD.values())
    print(f'  Hauptthread: {tot / 999 / dur * 100:.0f} % belegt, {per(tot):.1f} ms CPU pro Bild; nach DSO: ' +
          ', '.join(f'{k} {per(v):.1f}' for k, v in MD.most_common(6)))
    print(f'  Hauptthread-Funktionen in AOW4.exe (ms pro Bild, Anteil):')
    for r, v in MF.most_common(TOP):
        print(f'    {IB + (r or 0):#x}  {per(v):5.2f} ms  {100 * v / tot:4.1f} %  {label(r) if r else "?"}')
