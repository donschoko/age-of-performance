#!/usr/bin/env python3
"""Hauptthread-Samples in Noesis.dll benennen (Plan 1c.3), angelegt 23.11.2026.
Aufruf: noesis-profil.py <perf.data> <mangohud.csv> <Versatz> <Ladeadresse Noesis.dll hex> A=HH:MM:SS-HH:MM:SS [B=...] [--top 40]
Funktionsgrenzen aus .pdata von Noesis.dll, Namen aus der Exporttabelle (demangled per c++filt-ähnlicher Kurzform)."""
import sys, os, re, struct, bisect, pickle, collections, datetime, csv, subprocess
data, mcsv, moff, base = sys.argv[1], sys.argv[2], float(sys.argv[3]), int(sys.argv[4], 16)
TOP = int(sys.argv[sys.argv.index('--top') + 1]) if '--top' in sys.argv else 40
wins = [a for a in sys.argv[5:] if '=' in a]
dll = open(os.path.expanduser('~/.local/share/Steam/steamapps/common/Age of Wonders 4/Noesis.dll'), 'rb').read()
o = struct.unpack_from('<I', dll, 0x3c)[0]; nsec = struct.unpack_from('<H', dll, o + 6)[0]; osz = struct.unpack_from('<H', dll, o + 20)[0]
secs = [struct.unpack_from('<IIII', dll, o + 24 + osz + 40 * i + 8) for i in range(nsec)]
def off(rva):
    for vs, va, rs, ra in secs:
        if va <= rva < va + max(vs, rs): return rva - va + ra
dd = lambda k: struct.unpack_from('<II', dll, o + 24 + 112 + 8 * k)
erva, esz = dd(0); prva, psz = dd(3)
eo = off(erva); n_names = struct.unpack_from('<I', dll, eo + 24)[0]
af, an, ao = (off(x) for x in struct.unpack_from('<III', dll, eo + 28))
names = {}
for i in range(n_names):
    nr = struct.unpack_from('<I', dll, an + 4 * i)[0]; ordi = struct.unpack_from('<H', dll, ao + 2 * i)[0]
    fr = struct.unpack_from('<I', dll, af + 4 * ordi)[0]
    nm = dll[off(nr):dll.index(b'\0', off(nr))].decode()
    names.setdefault(fr, nm)
pd = off(prva); fn = sorted(struct.unpack_from('<II', dll, pd + 12 * k) for k in range(psz // 12)); fs = [b for b, e in fn]
def funcof(rva):
    i = bisect.bisect_right(fs, rva) - 1
    return fn[i][0] if i >= 0 and rva < fn[i][1] else None
# MSVC-Namen kurz machen: ?Name@Klasse@Noesis@@... -> Noesis::Klasse::Name
def short(n):
    m = re.match(r'\?(\?[0-9A-Z_]|[^@]+)@([^@]+)@(?:([^@]+)@)?', n)
    if not m: return n[:60]
    a, b, c = m.groups()
    if a.startswith('?'): a = {'?0': '<ctor>', '?1': '<dtor>', '?4': 'operator=', '?_G': '<dtor>'}.get(a, a)
    return '::'.join(x for x in (c, b, a) if x and x != 'Noesis')
T, TID, IP, DI, DSOS = pickle.load(open(data + '.samples.pkl', 'rb'))
stamp = re.search(r'perf-(\d{8}-\d{6})', data)[1]
PID = min(int(l.split()[0]) for l in open(f'{os.path.dirname(os.path.abspath(data))}/threads-{stamp}.txt'))
day = datetime.datetime.strptime(stamp[:8], '%Y%m%d')
ts = lambda h: day.replace(hour=int(h.split(':')[0]), minute=int(h.split(':')[1])).timestamp() + float(h.split(':')[2])
m = re.search(r'(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)-(\d\d)', os.path.basename(mcsv))
mb = datetime.datetime(*map(int, m.groups())).timestamp() - moff
fe = [mb + float(r[15]) / 1e9 for r in list(csv.reader(open(mcsv)))[3:]]
SZ = max(e for b, e in fn) + 0x1000
res = []
for w in wins:
    nm, rng = w.split('='); a, z = map(ts, rng.split('-'))
    nf = bisect.bisect_right(fe, z) - bisect.bisect_left(fe, a)
    C = collections.Counter(); tot = 0
    for k in range(bisect.bisect_left(T, a), bisect.bisect_right(T, z)):
        if TID[k] != PID: continue
        tot += 1; r = IP[k] - base
        if 0 <= r < SZ: C[funcof(r)] += 1
    res.append((nm, nf, C, tot))
per = lambda c, nf: c / 999 * 1000 / nf
for nm, nf, C, tot in res:
    print(f'{nm}: Noesis {per(sum(C.values()), nf):.2f} ms pro Bild = {100 * sum(C.values()) / tot:.1f} % des Hauptthreads')
key = res[-1][2]
print(f'\nFunktion (Name = Export am Funktionsanfang, sonst nächster Export davor mit +Abstand)   ' + '  '.join(f'{r[0]:>8s}' for r in res))
def nm_of(f):
    if f is None: return '(ohne pdata)'
    if f in names: return short(names[f])
    ks = [k for k in names if k <= f]
    k = max(ks) if ks else None
    return f'~{short(names[k])}+{f - k:#x}' if k is not None else f'{f:#x}'
for f, v in key.most_common(TOP):
    print(f'  {f or 0:#08x} {nm_of(f)[:78]:78s} ' + '  '.join(f'{per(r[2][f], r[1]):8.2f}' for r in res))
