#!/usr/bin/env python3
"""Hotspot-Funktionen im entschlüsselten Speicherabzug benennen (Plan 5), 23.11.2026.
Aufruf: benennen.py <AOW4-mem-*.bin> <perf-*.data.erg.pkl>
- RTTI: vftable -> Klassenname, jede virtuelle Methode -> Klasse::vfN
- pro Hotspot: Primärfunktion (Chained Unwind aufgelöst), referenzierte Texte und vftables, Aufrufer (E8-Calls)
Zwischenstände in <bin>.idx.pkl gecacht."""
import sys, struct, re, bisect, pickle, os, collections

img = open(sys.argv[1], 'rb').read(); erg = pickle.load(open(sys.argv[2], 'rb'))
IB = 0x140000000
u32 = lambda r: struct.unpack_from('<I', img, r)[0]
o = u32(0x3c); nsec = struct.unpack_from('<H', img, o + 6)[0]; osz = struct.unpack_from('<H', img, o + 20)[0]
secs = {}
for i in range(nsec):
    s = o + 24 + osz + 40 * i
    secs[img[s:s + 8].rstrip(b'\0').decode()] = struct.unpack_from('<II', img, s + 8)[::-1]  # (va, vs)
TX = secs['.text']; RD = secs['.rdata']; DA = secs['.data']
erva, esz = struct.unpack_from('<II', img, o + 24 + 112 + 24)
inr = lambda r, s: s[0] <= r < s[0] + s[1]

cache = sys.argv[1] + '.idx.pkl'
if os.path.exists(cache):
    prim, fn, vmeth, vft_name, callers = pickle.load(open(cache, 'rb'))
else:
    # --- Funktionen, Chained Unwind -> Primärfunktion ---
    fn = sorted(struct.unpack_from('<III', img, erva + 12 * k) for k in range(esz // 12))
    def primary(begin, unw):
        for _ in range(32):
            fl = img[unw] >> 3; cnt = img[unw + 2]
            if not fl & 4: return begin
            p = unw + 4 + 2 * (cnt + (cnt & 1))
            begin, _, unw = struct.unpack_from('<III', img, p)
        return begin
    prim = {b: primary(b, u) for b, e, u in fn}
    fn = [(b, e) for b, e, u in fn]
    # --- RTTI: COL (sig 1) -> TypeDescriptor-Name; vftable = Zeiger auf COL + 8 ---
    tdname = {}
    for m in re.finditer(rb'\.\?A[VU][^\0]{1,400}?@@\0', img[DA[0]:DA[0] + DA[1]]):
        tdname[DA[0] + m.start() - 16] = m.group()[:-1].decode('latin1')
    cols = {}
    for r in range(RD[0], RD[0] + RD[1] - 24, 4):
        if u32(r) == 1 and u32(r + 12) in tdname and u32(r + 20) == r:  # x64-COL zeigt auf sich selbst
            cols[IB + r] = tdname[u32(r + 12)]
    vft_name = {}; vmeth = collections.defaultdict(list)
    for r in range(RD[0], RD[0] + RD[1] - 8, 8):
        q = struct.unpack_from('<Q', img, r)[0]
        if q in cols:
            v = r + 8; vft_name[v] = cols[q]; k = 0
            while v + 8 * k < RD[0] + RD[1]:
                f = struct.unpack_from('<Q', img, v + 8 * k)[0] - IB
                if not inr(f, TX): break
                vmeth[f].append(f'{cols[q]}::vf{k}'); k += 1
    # --- direkte Aufrufe (E8 rel32) ---
    callers = collections.defaultdict(list)
    t0, t1 = TX[0], TX[0] + TX[1]
    i = img.find(b'\xe8', t0)
    while 0 <= i < t1 - 5:
        tgt = i + 5 + struct.unpack_from('<i', img, i + 1)[0]
        if t0 <= tgt < t1: callers[tgt].append(i)
        i = img.find(b'\xe8', i + 1)
    callers = dict(callers)
    pickle.dump((prim, fn, dict(vmeth), vft_name, callers), open(cache, 'wb'))

fs = [b for b, e in fn]
def owner(r):
    i = bisect.bisect_right(fs, r) - 1
    return prim[fn[i][0]] if i >= 0 and r < fn[i][1] else None
def demangle(n):  # .?AVTFoo@Bar@@ -> Bar::TFoo
    p = n[4:-2].split('@'); return '::'.join(reversed([x for x in p if x]))
def refs(f):
    """Texte und vftables, die im Funktionskörper (alle Chained-Teile) per RIP-relativ referenziert werden."""
    parts = [(b, e) for b, e in fn if prim[b] == f]
    strs, vfts = [], []
    for b, e in parts:
        for i in range(b, e - 7):
            # lea/mov reg,[rip+disp32]: 48/4C 8D/8B modrm(00 rrr 101)
            if img[i] in (0x48, 0x4c) and img[i + 1] in (0x8d, 0x8b) and (img[i + 2] & 0xc7) == 5:
                t = i + 7 + struct.unpack_from('<i', img, i + 3)[0]
                if t in vft_name: vfts.append(demangle(vft_name[t]))
                elif inr(t, RD):
                    m = re.match(rb'[\x20-\x7e]{5,120}\0', img[t:t + 121])
                    if m: strs.append(m.group()[:-1].decode())
    return strs, vfts
def label(f):
    v = vmeth.get(f)
    if v: return ', '.join(demangle(x.split('::vf')[0]) + '::vf' + x.split('::vf')[1] for x in v[:3]) + (f' (+{len(v) - 3})' if len(v) > 3 else '')
    return ''

S = erg['S']; ts = erg['ts']
hot = collections.Counter()
for k, v in S.items():
    if k: hot[prim.get(k - IB, k - IB)] += v
seen = set()
for f, v in hot.most_common(int(sys.argv[3]) if len(sys.argv) > 3 else 14):
    s, vf = refs(f)
    cl = callers.get(f, [])
    cf = collections.Counter(owner(c) for c in cl)
    print(f'\n== {IB + f:#x}  {100 * v / ts:4.1f} % der Spitzen   {label(f)}')
    if s: print('   Texte:', '; '.join(dict.fromkeys(s))[:300])
    if vf: print('   vftables:', ', '.join(dict.fromkeys(vf))[:300])
    print(f'   {len(cl)} direkte Aufrufe aus {len(cf)} Funktionen:')
    for g, n in cf.most_common(4):
        if g is None: continue
        s2, vf2 = refs(g)
        print(f'     <- {IB + g:#x} ({n}x) {label(g)}', ('| ' + '; '.join(dict.fromkeys(s2))[:150]) if s2 else '',
              ('| vft ' + ', '.join(dict.fromkeys(vf2))[:120]) if vf2 else '')
