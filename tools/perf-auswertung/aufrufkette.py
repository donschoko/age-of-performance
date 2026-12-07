#!/usr/bin/env python3
"""Aufrufketten aus den Stack-Schnappschüssen der Mess-DLL v2 (Plan 6.1), 23.11.2026.
Aufruf: aufrufkette.py <AOW4-mem-*.bin> <hook-Verzeichnis> [Tiefe]
Entrollt offline über .pdata/UNWIND_INFO; bei Frame-Pointer-Funktionen Rückfall auf Scan nach Rücksprungadressen.
Braucht den Cache <bin>.idx.pkl von benennen.py."""
import sys, struct, bisect, pickle, collections, re

img = open(sys.argv[1], 'rb').read(); hd = sys.argv[2]; DEPTH = int(sys.argv[3]) if len(sys.argv) > 3 else 25
IB = 0x140000000
prim, fn, vmeth, vft_name, callers = pickle.load(open(sys.argv[1] + '.idx.pkl', 'rb'))
u32 = lambda r: struct.unpack_from('<I', img, r)[0]
o = u32(0x3c); erva, esz = struct.unpack_from('<II', img, o + 24 + 112 + 24)
rf = sorted(struct.unpack_from('<III', img, erva + 12 * k) for k in range(esz // 12)); rfs = [b for b, e, u in rf]
TEXT = (0x1000, 0x19bc000)

def lookup(rva):
    i = bisect.bisect_right(rfs, rva) - 1
    return rf[i] if i >= 0 and rva < rf[i][1] else None

def frame_size(rva):
    """Bytes, die die Funktion (inkl. Chained-Teile) bis zur Rücksprungadresse belegt; None bei Frame-Pointer."""
    ent = lookup(rva)
    if not ent: return 0
    begin, end, unw = ent; size = 0; first = True
    for _ in range(32):
        hdr = img[unw]; flags = hdr >> 3; cnt = img[unw + 2]; freg = img[unw + 3] & 0xf
        if freg: return None
        off = rva - begin
        j = 0
        while j < cnt:
            cpo, opinfo = img[unw + 4 + 2 * j], img[unw + 5 + 2 * j]
            op, info = opinfo & 0xf, opinfo >> 4
            applies = (not first) or off >= cpo
            if op == 0: size += 8 * applies; j += 1
            elif op == 1:
                if info == 0: size += 8 * struct.unpack_from('<H', img, unw + 4 + 2 * (j + 1))[0] * applies; j += 2
                else: size += u32(unw + 4 + 2 * (j + 1)) * applies; j += 3
            elif op == 2: size += (info * 8 + 8) * applies; j += 1
            elif op == 3: return None
            elif op in (4, 8): j += 2
            elif op in (5, 9): j += 3
            elif op == 10: return None
            else: j += 1
        if not flags & 4: return size
        p = unw + 4 + 2 * (cnt + (cnt & 1))
        begin, end, unw = struct.unpack_from('<III', img, p); first = False
    return size

def is_ret(rva):
    if not (TEXT[0] <= rva < TEXT[1]): return False
    b = img[rva - 7:rva]
    return b[2] == 0xe8 or (b[5] == 0xff and (b[6] & 0x38) == 0x10) or (b[4] == 0xff and (b[5] & 0x38) == 0x10) \
        or (b[1] == 0xff and (b[2] & 0x38) == 0x10) or (b[0] == 0xff and (b[1] & 0x38) == 0x10)

def unwind(stack):
    q = lambda off: struct.unpack_from('<Q', stack, off)[0] if off + 8 <= len(stack) else None
    chain = []; sp = 0; guessed = False
    for _ in range(DEPTH):
        ra = q(sp)
        if ra is None: break
        rva = ra - IB
        if not (TEXT[0] <= rva < TEXT[1]): break
        chain.append((rva, guessed)); sp += 8
        fsz = frame_size(rva)
        if fsz is None:  # Scan
            guessed = True; sp2 = sp
            while sp2 + 8 <= len(stack) and not is_ret(q(sp2) - IB if q(sp2) >= IB else 0): sp2 += 8
            sp = sp2
        else:
            guessed = False; sp += fsz
    return chain

def demangle(n):
    p = n[4:-2].split('@'); return '::'.join(reversed([x for x in p if x]))
def label(f):
    v = vmeth.get(f)
    if v: return ', '.join(demangle(x.split('::vf')[0]) + '::vf' + x.split('::vf')[1] for x in v[:2]) + (f' (+{len(v) - 2})' if len(v) > 2 else '')
    return ''
def owner(rva):
    e = lookup(rva); return prim.get(e[0], e[0]) if e else None
PARTS = collections.defaultdict(list)
for _b, _e in fn: PARTS[prim.get(_b, _b)].append((_b, _e))
_SC = {}
def strings(f):
    if f in _SC: return _SC[f]
    out = []
    for b, e in PARTS.get(f, []):
        for i in range(b, e - 7):
            if img[i] in (0x48, 0x4c) and img[i + 1] in (0x8d, 0x8b) and (img[i + 2] & 0xc7) == 5:
                t = i + 7 + struct.unpack_from('<i', img, i + 3)[0]
                if t in vft_name: out.append('vft:' + demangle(vft_name[t]))
                elif 0x19bd000 <= t < 0x235f000:
                    m = re.match(rb'[\x20-\x7e]{5,100}\0', img[t:t + 101])
                    if m: out.append(m.group()[:-1].decode())
    _SC[f] = list(dict.fromkeys(out)); return _SC[f]

raw = open(f'{hd}/snap.bin', 'rb').read()
_lg = open(f'{hd}/log.txt').read()
SZ = 2080 if ('v2 geladen' in _lg) else 32800
snaps = []
for i in range(0, len(raw) - SZ + 1, SZ):
    tsc, rsp, ln, tid = struct.unpack_from('<QQQQ', raw, i)
    snaps.append((tsc, raw[i + 32:i + 32 + ln]))
print(f'{len(snaps)} Schnappschüsse')
chains = [tuple(owner(r) for r, g in unwind(s)) for t, s in snaps]
# Funktionen nach Häufigkeit über alle Ketten (wie oft auf dem Stack), mit Position
pos = collections.defaultdict(list)
for c in chains:
    for d, f in enumerate(dict.fromkeys(c)): pos[f].append(d)
print(f'Kettenlänge Median {sorted(map(len, chains))[len(chains) // 2]}')
cc = collections.Counter(chains)
print('\nHäufigste vollständige Ketten:')
for c, n in cc.most_common(3):
    print(f'\n  {n}x')
    for d, f in enumerate(c):
        s = strings(f) if f else []
        print(f'   {d:2d} {IB + (f or 0):#x} {label(f) if f else "?"}  {"| " + "; ".join(s)[:160] if s else ""}')
