#!/usr/bin/env python3
"""Hauptthread-Zeit nach Teilsystem, zwei Abschnitte im Vergleich (Plan 1c.3), angelegt 23.11.2026.
Aufruf: teilsysteme.py <perf.data> <mangohud.csv> <Versatz> A=HH:MM:SS-HH:MM:SS B=HH:MM:SS-HH:MM:SS [--top 40]
Braucht <perf.data>.samples.pkl (von kampf-perf.py) und den Index des Speicherabzugs (benennen.py).
Zuordnung je Funktion: 1. Quellpfad aus referenzierten Assert-Texten (C:\\.workspace\\src\\Creator\\XX\\...),
2. Klasse aus RTTI (virtuelle Methode), 3. sonst über die direkten Aufrufer (bis 3 Ebenen, Mehrheit)."""
import sys, os, re, struct, bisect, pickle, collections, datetime, csv

data, mcsv, moff = sys.argv[1], sys.argv[2], float(sys.argv[3])
TOP = int(sys.argv[sys.argv.index('--top') + 1]) if '--top' in sys.argv else 40
wins = [a for a in sys.argv[4:] if '=' in a][:2]
BIN = os.environ.get('AOP_DUMP') or os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'dump', 'AOW4-mem.bin')
img = open(BIN, 'rb').read(); IB = 0x140000000
prim, fn, vmeth, vft_name, callers = pickle.load(open(BIN + '.idx.pkl', 'rb'))
fs = [b for b, e in fn]
def owner(r):
    i = bisect.bisect_right(fs, r) - 1
    return prim.get(fn[i][0], fn[i][0]) if i >= 0 and r < fn[i][1] else None
PARTS = collections.defaultdict(list)
for b, e in fn: PARTS[prim.get(b, b)].append((b, e))
dm = lambda n: '::'.join(reversed([x for x in n[4:-2].split('@') if x]))
_R = {}
def refs(f):
    if f in _R: return _R[f]
    strs, vfts = [], []
    for b, e in PARTS.get(f, []):
        for i in range(b, e - 7):
            if img[i] in (0x48, 0x4c) and img[i + 1] in (0x8d, 0x8b) and (img[i + 2] & 0xc7) == 5:
                t = i + 7 + struct.unpack_from('<i', img, i + 3)[0]
                if t in vft_name: vfts.append(dm(vft_name[t]))
                elif 0x19bd000 <= t < 0x235f000:
                    m = re.match(rb'[\x20-\x7e]{5,160}\0', img[t:t + 161])
                    if m: strs.append(m.group()[:-1].decode())
    _R[f] = (strs, vfts); return _R[f]
def cls_of(f):
    v = vmeth.get(f)
    return dm(v[0].split('::vf')[0]) if v else None
RX_SRC = re.compile(r'src[\\/]+Creator[\\/]+([^\\/]+)[\\/]+([^\\/]+)(?:[\\/]+([^\\/]+))?', re.I)
def own_tag(f):
    s, v = refs(f)
    for x in s:
        m = RX_SRC.search(x)
        if m:
            parts = [p for p in m.groups() if p]
            # Datei am Ende abschneiden: Verzeichnis-Ebene reicht
            d = '/'.join(p for p in parts if '.' not in p); return 'src:' + (d or parts[0])
    c = cls_of(f)
    if c: return 'cls:' + c
    return None
def tag(f, depth=0, seen=None):
    t = own_tag(f)
    if t or depth >= 3: return t
    seen = seen or set(); seen.add(f)
    cs = collections.Counter()
    for c in callers.get(f, [])[:60]:
        g = owner(c)
        if g is None or g in seen: continue
        tg = tag(g, depth + 1, seen)
        if tg: cs[tg] += 1
    return ('über Aufrufer ' + cs.most_common(1)[0][0]) if cs else None

def grob(t):
    """Teilsystem-Gruppe aus Tag."""
    if not t: return '(unbekannt)'
    x = t.replace('über Aufrufer ', '')
    if x.startswith('src:'): return x[4:].split('/')[0] + '/' + (x[4:].split('/')[1] if '/' in x[4:] else '')
    c = x[4:]
    for pre, g in (('TGCA', 'Animation (TGCA*)'), ('TRE', 'Render (TRE*)'), ('TGCE', 'Grafik-Entitäten (TGCE*)'), ('TGCM', 'Modelle/Viewer (TGCM*)'),
                   ('TGC', 'Grafik-Kern (TGC*)'), ('Noesis', 'UI (Noesis)'), ('TUnit', 'Spiellogik Einheiten'), ('TTactical', 'Spiellogik Kampf')):
        if c.split('::')[-1].startswith(pre) or c.startswith(pre): return g
    return 'Klasse ' + c.split('::')[-1][:28]

T, TID, IP, DI, DSOS = pickle.load(open(data + '.samples.pkl', 'rb'))
stamp = re.search(r'perf-(\d{8}-\d{6})', data)[1]
names = {}
for l in open(f'{os.path.dirname(os.path.abspath(data))}/threads-{stamp}.txt'):
    p = l.split(None, 1); names[int(p[0])] = p[1].strip() if len(p) > 1 else '?'
PID = min(names)
day = datetime.datetime.strptime(stamp[:8], '%Y%m%d')
def ts(h):
    a, b_, c = h.split(':'); return day.replace(hour=int(a), minute=int(b_)).timestamp() + float(c)
m = re.search(r'(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)-(\d\d)', os.path.basename(mcsv))
mb = datetime.datetime(*map(int, m.groups())).timestamp() - moff
fe = [mb + float(r[15]) / 1e9 for r in list(csv.reader(open(mcsv)))[3:]]
IEND = IB + 0x2950000
res = []
for w in wins:
    nm, rng = w.split('='); a, z = map(ts, rng.split('-'))
    nf = bisect.bisect_right(fe, z) - bisect.bisect_left(fe, a)
    C = collections.Counter()
    for k in range(bisect.bisect_left(T, a), bisect.bisect_right(T, z)):
        if TID[k] != PID: continue
        ip = IP[k]
        C[owner(ip - IB) if IB <= ip < IEND else 'DSO ' + DSOS[DI[k]]] += 1
    res.append((nm, nf, C))
per = lambda c, nf: c / 999 * 1000 / nf
(na, fa, A), (nb, fb, B) = res
allf = set(A) | set(B)
G = collections.defaultdict(lambda: [0.0, 0.0]); TAG = {}
for f in allf:
    if isinstance(f, str): g = f if not f.startswith('DSO perf-') else '(AOW4 ohne pdata)'
    elif f is None: g = '(AOW4 ohne pdata)'
    else:
        TAG[f] = tag(f); g = grob(TAG[f])
    G[g][0] += per(A[f], fa); G[g][1] += per(B[f], fb)
print(f'{na}: {fa} Bilder, {per(sum(A.values()), fa):.1f} ms/Bild   {nb}: {fb} Bilder, {per(sum(B.values()), fb):.1f} ms/Bild')
print(f'\nTeilsysteme (ms Hauptthread pro Bild)          {na:>10s} {nb:>10s}   Zuwachs')
for g, (x, y) in sorted(G.items(), key=lambda kv: -(kv[1][1] - kv[1][0]))[:28]:
    print(f'  {g[:44]:44s} {x:10.2f} {y:10.2f}   {y - x:+6.2f}')
print(f'\nFunktionen mit dem größten Zuwachs:')
fl = sorted((f for f in allf if not isinstance(f, str) and f is not None), key=lambda f: -(per(B[f], fb) - per(A[f], fa)))
for f in fl[:TOP]:
    s, v = refs(f)
    src = next((x for x in s if RX_SRC.search(x)), '')
    print(f'  {IB + f:#x} {per(A[f], fa):5.2f} -> {per(B[f], fb):5.2f} ms  {(cls_of(f) or "")[:40]:40s} {TAG.get(f) or "":.60s}'
          f'{("  | " + src[-70:]) if src and not cls_of(f) else ""}')
