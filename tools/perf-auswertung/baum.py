#!/usr/bin/env python3
"""Aufrufbaum des AoW4-Hauptthreads aus einer Stapel-Aufnahme (stapel-aufnahme.sh), angelegt 28.11.2026.
Aufruf: baum.py <stapel-*.data> [--mh mangohud.csv [--spitzen MS | --ohne-spitzen MS]] [--von HH:MM:SS --bis HH:MM:SS] [--schwelle 1.5] [--tiefe 40] [--top 50]
       [--aktion lauf.log:name[,name] [--fenster 2.8]]  (16.12.: nur Messfenster nach UI-Aktionen, siehe ui-aktionen.py)
       [--wurzel 0x1008c0]  (Baum ab dieser AOW4-Funktion statt ab Thread-Start; nötig, weil die Ketten fast nie bis
                             RtlUserThreadStart reichen. 0x1008c0 = TApplication::vf19 = ein Bild der Hauptschleife)
Entrollt jede Probe über stapel.py (.pdata), benennt AOW4-Funktionen über RTTI (virtuelle Methode), Assert-Pfade und
Klassen-Verweise im Code (Index des Speicherabzugs, benennen.py), Noesis/Wine-DLLs über Exporte.
Ausgabe: Abbruchgründe · Funktionen nach Gesamtzeit (inklusive) · Baum von oben · Blattfunktionen mit Aufrufern.
Zwischenspeicher der entrollten Ketten: <data>.ketten.pkl"""
import sys, os, re, struct, pickle, collections, datetime, csv, bisect
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mhzeit
import stapel

A = sys.argv[1:]
data = A[0]
opt = lambda k, d=None: A[A.index(k) + 1] if k in A else d
WURZEL = int(opt('--wurzel'), 16) if opt('--wurzel') else None
SCHW = float(opt('--schwelle', 1.5)); TIEFE = int(opt('--tiefe', 40)); TOP = int(opt('--top', 50))
D = os.path.dirname(os.path.abspath(data))
stamp = re.search(r'(\d{8}-\d{6})', os.path.basename(data))[1]
maps = f'{D}/maps-{stamp}.txt'
DUMP = os.path.expanduser('~/Mods/aow4-lags/dump/' + ('AOW4-mem-20261210-225438.bin' if stamp >= '20261210-2254'
                                                  else 'AOW4-mem-20261123-102838.bin'))   # Build 127936 ab 10.12.
mods = stapel.Module(maps, extra={'AOW4.exe': DUMP})
day = datetime.datetime.strptime(stamp[:8], '%Y%m%d')
def ts(h):
    a, b, c = h.split(':'); return day.replace(hour=int(a), minute=int(b)).timestamp() + float(c)
t0 = ts(opt('--von')) if opt('--von') else None
t1 = ts(opt('--bis')) if opt('--bis') else None

cache = data + '.ketten.pkl'
if os.path.exists(cache) and (not os.path.exists(data) or os.path.getmtime(cache) > os.path.getmtime(data)):   # 11.12.: Rohdaten dürfen fehlen
    K = pickle.load(open(cache, 'rb'))
else:
    K = []   # (zeit, Abbruch, ((modul, funktion_rva), ...) Blatt zuerst)
    for tid, tm, regs, stack in stapel.read_samples(data):
        ch, why = stapel.unwind(mods, regs, stack)
        K.append((tm, why, tuple((m, f if f is not None else r) for m, r, f in ch)))
    pickle.dump(K, open(cache, 'wb'))
    if stapel.LOST[0]: print(f'Achtung: {stapel.LOST[0]} Proben von perf verloren (Puffer zu klein)')
K = [k for k in K if (t0 is None or k[0] >= t0) and (t1 is None or k[0] <= t1)]
# 16.12.: nur Proben aus den Messfenstern nach UI-Aktionen (--aktion lauf.log:name[,name2] [--fenster 2.8])
FENSTER = None
if opt('--aktion'):
    _lf, _an = opt('--aktion').rsplit(':', 1); _an = set(_an.split(','))
    _W = float(opt('--fenster', 2.8))
    FENSTER = sorted((float(m[1]), float(m[1]) + _W) for m in (re.search(r' AKTION (\d+\.\d+) (\S+)', z) for z in open(_lf))
                     if m and m[2] in _an)
    def im_fenster(t):
        i = bisect.bisect_right(FENSTER, (t, 1e18)) - 1
        return i >= 0 and FENSTER[i][0] <= t <= FENSTER[i][1]
    K = [k for k in K if im_fenster(k[0])]
    print(f'{len(FENSTER)} Aktionen {sorted(_an)}, {len(K)} Proben in den Fenstern')
if not K: sys.exit('keine Proben im Zeitfenster')
K_ALLE = K   # 16.12.: für --luecken (vor dem Spitzenfilter)
N = len(K); dur = K[-1][0] - K[0][0]
rate0 = N / dur if dur > 0 else 249   # tatsächliche Abtastrate (vor einem Spitzenfilter)

# Bildzahl aus MangoHud (für ms pro Bild), sonst nur Anteile
nf = None
if opt('--mh'):
    mc = opt('--mh'); m = re.search(r'(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)-(\d\d)', os.path.basename(mc))
    mb = mhzeit.csv_start(mc)   # 16.12.: Erstellungszeit (ns) statt Dateiname (±1 s)
    rows = [r for r in list(csv.reader(open(mc)))[3:] if len(r) > 15]
    fe = [mb + float(r[15]) / 1e9 for r in rows]; ft = [float(r[1]) for r in rows]
    nf = bisect.bisect_right(fe, K[-1][0]) - bisect.bisect_left(fe, K[0][0])
    if FENSTER: nf = sum(1 for x in fe if im_fenster(x))
    # 11.12.: nur Proben aus Spitzenbildern (--spitzen MS) bzw. nur aus normalen Bildern (--ohne-spitzen MS)
    sp = opt('--spitzen') or opt('--ohne-spitzen')
    if sp:
        sw = float(sp); innen = opt('--spitzen') is not None
        def in_spitze(t):
            i = bisect.bisect_left(fe, t)
            return i < len(fe) and fe[i] - ft[i] / 1000 <= t and ft[i] > sw
        K = [k for k in K if in_spitze(k[0]) == innen]
        if not K: sys.exit('keine Proben in diesen Bildern')
        lo, hi = bisect.bisect_left(fe, t0 or 0), bisect.bisect_right(fe, t1 or 1e12)
        sel = [i for i in range(lo, hi) if (ft[i] > sw) == innen and fe[i] >= K[0][0] - 1 and fe[i] - ft[i] / 1000 <= K[-1][0] + 1]
        if FENSTER: sel = [i for i in sel if im_fenster(fe[i])]
        nf = len(sel); N = len(K)
        print(f'{"Spitzen" if innen else "Normale Bilder"} (> {sw:g} ms): {nf} Bilder, {N} Proben, Bildzeit-Summe {sum(ft[i] for i in sel) / 1000:.1f} s')
rate = rate0 if not (opt('--spitzen') or opt('--ohne-spitzen')) else float(opt('--rate', 249))   # Filter: CPU-Zeit = Proben / Abtastrate
def ms(n): return f'{n / rate * 1000 / nf:6.2f} ms' if nf else ''

# ---------------- Namen
IB = 0x140000000
prim, fn, vmeth, vft_name, callers = pickle.load(open(DUMP + '.idx.pkl', 'rb'))
img = open(DUMP, 'rb').read()
_o = struct.unpack_from('<I', img, 0x3c)[0]; _ns = struct.unpack_from('<H', img, _o + 6)[0]; _os = struct.unpack_from('<H', img, _o + 20)[0]
RD0 = RD1 = 0
for _i in range(_ns):   # .rdata aus dem Abzug (bis 10.12. fest 0x19bd000..0x235f000 = Build 127390)
    _s = _o + 24 + _os + 40 * _i
    if img[_s:_s + 6] == b'.rdata': _vs, _va = struct.unpack_from('<II', img, _s + 8); RD0, RD1 = _va, _va + _vs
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
                elif RD0 <= t < RD1:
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

# 16.12.: --luecken MS: Wartezeiten des Hauptthreads (Lücken zwischen zwei on-CPU-Proben > MS) mit dem Stapel der letzten
# Probe davor (= Stelle, an der er sich schlafen legt). Proben sind cpu-clock:u, d. h. nur wenn der Thread läuft.
if opt('--luecken'):
    LM = float(opt('--luecken')) / 1000; tief = int(opt('--ltiefe', 14))
    lu = [(K_ALLE[i + 1][0] - K_ALLE[i][0], K_ALLE[i]) for i in range(len(K_ALLE) - 1) if K_ALLE[i + 1][0] - K_ALLE[i][0] > LM]
    print(f'{len(lu)} Lücken > {LM * 1000:g} ms, zusammen {sum(x[0] for x in lu):.1f} s (Zeitraum {K_ALLE[-1][0] - K_ALLE[0][0]:.0f} s)')
    agg = collections.defaultdict(lambda: [0, 0.0])
    for d, k in sorted(lu, key=lambda x: -x[0])[:int(opt('--lzeigen', 6))]:
        print(f'--- {datetime.datetime.fromtimestamp(k[0]).strftime("%H:%M:%S.%f")[:-3]}  {d * 1000:.0f} ms, Stapel davor:')
        for x in k[2][:tief]: print('      ' + name(x)[:150])
    for d, k in lu:
        key = tuple(x for x in k[2] if x[0].lower() == 'aow4.exe')[:3]
        agg[key][0] += 1; agg[key][1] += d
    print('=== Lücken nach den ersten drei AOW4-Rahmen davor:')
    for key, (n, d) in sorted(agg.items(), key=lambda x: -x[1][1])[:12]:
        print(f'{n:4d}x {d:6.2f} s  ' + '  <-  '.join(name(x)[:70] for x in key))
    sys.exit()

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
