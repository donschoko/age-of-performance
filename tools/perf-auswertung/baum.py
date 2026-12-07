#!/usr/bin/env python3
"""Aufrufbaum des AoW4-Hauptthreads aus einer Stapel-Aufnahme (stapel-aufnahme.sh), angelegt 28.11.2026.
Aufruf: baum.py <stapel-*.data> [--mh mangohud.csv] [--von HH:MM:SS --bis HH:MM:SS] [--schwelle 1.5] [--tiefe 40] [--top 50]
       [--wurzel 0x1008c0]  (Baum ab dieser AOW4-Funktion statt ab Thread-Start; nötig, weil die Ketten fast nie bis
                             RtlUserThreadStart reichen. 0x1008c0 = TApplication::vf19 = ein Bild der Hauptschleife)
Entrollt jede Probe über stapel.py (.pdata), benennt AOW4-Funktionen über RTTI (virtuelle Methode), Assert-Pfade und
Klassen-Verweise im Code (Index des Speicherabzugs, benennen.py), Noesis/Wine-DLLs über Exporte.
Ausgabe: Abbruchgründe · Funktionen nach Gesamtzeit (inklusive) · Baum von oben · Blattfunktionen mit Aufrufern.
Zwischenspeicher der entrollten Ketten: <data>.ketten.pkl"""
import sys, os, re, struct, pickle, collections, datetime, csv, bisect
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stapel

A = sys.argv[1:]
data = A[0]
opt = lambda k, d=None: A[A.index(k) + 1] if k in A else d
WURZEL = int(opt('--wurzel'), 16) if opt('--wurzel') else None
SCHW = float(opt('--schwelle', 1.5)); TIEFE = int(opt('--tiefe', 40)); TOP = int(opt('--top', 50))
D = os.path.dirname(os.path.abspath(data))
stamp = re.search(r'(\d{8}-\d{6})', os.path.basename(data))[1]
maps = f'{D}/maps-{stamp}.txt'
DUMP = os.environ.get('AOP_DUMP') or os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'dump', 'AOW4-mem.bin')   # Speicherabzug aus speicher-dump.py
mods = stapel.Module(maps, extra={'AOW4.exe': DUMP})
day = datetime.datetime.strptime(stamp[:8], '%Y%m%d')
def ts(h):
    a, b, c = h.split(':'); return day.replace(hour=int(a), minute=int(b)).timestamp() + float(c)
t0 = ts(opt('--von')) if opt('--von') else None
t1 = ts(opt('--bis')) if opt('--bis') else None

cache = data + '.ketten.pkl'
if os.path.exists(cache) and os.path.getmtime(cache) > os.path.getmtime(data):
    K = pickle.load(open(cache, 'rb'))
else:
    K = []   # (zeit, Abbruch, ((modul, funktion_rva), ...) Blatt zuerst)
    for tid, tm, regs, stack in stapel.read_samples(data):
        ch, why = stapel.unwind(mods, regs, stack)
        K.append((tm, why, tuple((m, f if f is not None else r) for m, r, f in ch)))
    pickle.dump(K, open(cache, 'wb'))
    if stapel.LOST[0]: print(f'Achtung: {stapel.LOST[0]} Proben von perf verloren (Puffer zu klein)')
K = [k for k in K if (t0 is None or k[0] >= t0) and (t1 is None or k[0] <= t1)]
if not K: sys.exit('keine Proben im Zeitfenster')
N = len(K); dur = K[-1][0] - K[0][0]

# Bildzahl aus MangoHud (für ms pro Bild), sonst nur Anteile
nf = None
if opt('--mh'):
    mc = opt('--mh'); m = re.search(r'(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)-(\d\d)', os.path.basename(mc))
    mb = datetime.datetime(*map(int, m.groups())).timestamp()
    fe = [mb + float(r[15]) / 1e9 for r in list(csv.reader(open(mc)))[3:] if len(r) > 15]
    nf = bisect.bisect_right(fe, K[-1][0]) - bisect.bisect_left(fe, K[0][0])
rate = N / dur if dur > 0 else 249
def ms(n): return f'{n / rate * 1000 / nf:6.2f} ms' if nf else ''

# ---------------- Namen
IB = 0x140000000
prim, fn, vmeth, vft_name, callers = pickle.load(open(DUMP + '.idx.pkl', 'rb'))
img = open(DUMP, 'rb').read()
PARTS = collections.defaultdict(list)
for b, e in fn: PARTS[prim.get(b, b)].append((b, e))
dm = lambda n: '::'.join(reversed([x for x in n[4:-2].split('@') if x]))
_R = {}
def refs(f):
    if f in _R: return _R[f]
    strs, vfts = [], []
    for b, e in PARTS.get(f, []):
        for i in range(b, min(e, b + 20000) - 7):
            if img[i] in (0x48, 0x4c) and img[i + 1] in (0x8d, 0x8b) and (img[i + 2] & 0xc7) == 5:
                t = i + 7 + struct.unpack_from('<i', img, i + 3)[0]
                if t in vft_name: vfts.append(dm(vft_name[t]))
                elif 0x19bd000 <= t < 0x235f000:
                    mm = re.match(rb'[\x20-\x7e]{5,160}\0', img[t:t + 161])
                    if mm: strs.append(mm.group()[:-1].decode())
    _R[f] = (list(dict.fromkeys(strs)), list(dict.fromkeys(vfts))); return _R[f]
RX_SRC = re.compile(r'src[\\/]+Creator[\\/]+(.+)$', re.I)
def short_noesis(n):
    mm = re.match(r'\?(\?[0-9A-Z_]|[^@]+)@([^@]+)@(?:([^@]+)@)?', n)
    if not mm: return n[:60]
    a, b, c = mm.groups()
    if a.startswith('?'): a = {'?0': '<ctor>', '?1': '<dtor>', '?4': 'operator=', '?_G': '<dtor>'}.get(a, a)
    return '::'.join(x for x in (c, b, a) if x and x != 'Noesis')
_N = {}
def name(key):
    if key in _N: return _N[key]
    m, f = key
    if m.lower() == 'aow4.exe':
        v = vmeth.get(f)
        if v:
            s = ', '.join(dm(x.split('::vf')[0]) + '::vf' + x.split('::vf')[1] for x in v[:2]) + (f' (+{len(v) - 2})' if len(v) > 2 else '')
        else:
            st, vf = refs(f)
            src = next((RX_SRC.search(x)[1].replace('\\', '/') for x in st if RX_SRC.search(x)), None)
            bits = []
            if src: bits.append(src[-60:])
            if vf: bits.append('vft ' + ','.join(x[:40] for x in vf[:2]))
            if not bits and st: bits.append('"' + st[0][:50] + '"')
            s = ' | '.join(bits)
        out = f'AOW4+{f:#x}' + (f'  {s}' if s else '')
    else:
        b, pe = mods.by_name(m)
        lab = pe.label(f) if pe else None
        if lab and m.lower() == 'noesis.dll': lab = short_noesis(lab)
        out = f'{m}+{f:#x}' + (f'  {lab}' if lab else '')
    _N[key] = out; return out

# ---------------- Auswertung
why = collections.Counter(k[1] for k in K)
print(f'{N} Proben, {dur:.0f} s ({rate:.0f}/s)' + (f', {nf} Bilder ({nf / dur:.1f} fps), Hauptthread {N / rate * 1000 / nf:.1f} ms pro Bild' if nf else ''))
print('Abbruch der Ketten: ' + ', '.join(f'{k} {100 * v / N:.1f} %' for k, v in why.most_common()))
print(f'Kettenlänge Median {sorted(len(k[2]) for k in K)[N // 2]}')
mod_self = collections.Counter((k[2][0][0] if k[2] else '[unix/kernel]') for k in K)
print('Blatt nach Modul: ' + ', '.join(f'{m} {100 * v / N:.1f} %' for m, v in mod_self.most_common(8)))

incl = collections.Counter(); selfc = collections.Counter()
for tm, w, ch in K:
    if ch: selfc[ch[0]] += 1
    for f in set(ch): incl[f] += 1
print(f'\n=== Funktionen nach Gesamtzeit (inklusive, ab {SCHW} %) ===')
for f, v in incl.most_common(TOP):
    if 100 * v / N < SCHW: break
    print(f'  {100 * v / N:5.1f} %  {ms(v)}  self {100 * selfc[f] / N:4.1f} %  {name(f)[:150]}')

# Baum von der Wurzel (Thread-Start) abwärts. Ketten, die nicht bis zur Wurzel reichen, laufen unter "(abgebrochen)".
print(f'\n=== Baum von oben (Knoten ab {SCHW} %, inklusive) ===')
root = {}
def ins(node, path):
    for f in path:
        c = node.setdefault(f, [0, {}]); c[0] += 1; node = c[1]
full = [k for k in K if k[1] == 'Ende']
for tm, w, ch in K:
    path = list(reversed(ch))
    if WURZEL is not None:
        i = next((j for j, x in enumerate(path) if x[0].lower() == 'aow4.exe' and x[1] == WURZEL), None)
        path = path[i:] if i is not None else [('(ohne Wurzel)', 0)] + path[-6:]
    elif w != 'Ende': path = [('(abgebrochen)', 0)] + path[-6:]   # nur die obersten bekannten Ebenen sind dann unsicher
    ins(root, path)
def show(node, depth, prefix=''):
    items = sorted(node.items(), key=lambda kv: -kv[1][0])
    for f, (v, ch) in items:
        if 100 * v / N < SCHW or depth > TIEFE: continue
        # lineare Ketten (ein Kind mit fast gleichem Wert) zusammenziehen
        print(f'{prefix}{100 * v / N:5.1f} % {ms(v)} {name(f)[:140] if not f[0].startswith("(") else {"(abgebrochen)": "(Kette abgebrochen, nur Blattseite)"}.get(f[0], f[0] + ", nur Blattseite")}')
        show(ch, depth + 1, prefix + ('  ' if len([1 for x in ch.values() if 100 * x[0] / N >= SCHW]) > 1 else '  '))
show(root, 0)

print(f'\n=== Blattfunktionen (self) mit häufigsten Aufrufern ===')
callers_of = collections.defaultdict(collections.Counter)
for tm, w, ch in K:
    if len(ch) > 1: callers_of[ch[0]][ch[1:4]] += 1
for f, v in selfc.most_common(25):
    print(f'  {100 * v / N:5.1f} %  {ms(v)}  {name(f)[:120]}')
    for path, c in callers_of[f].most_common(2):
        print(f'           {100 * c / v:3.0f} % über ' + ' <- '.join(name(x)[:55] for x in path))
