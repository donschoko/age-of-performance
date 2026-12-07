#!/usr/bin/env python3
"""Disassembly mit Namen aus dem entschlüsselten AOW4-Speicherabzug, angelegt 05.12.2026 (Fix 3, Schwebetexte).
Aufruf: dis.py <rva|0x14...> [--alle-teile] [--len N]
  Ohne --len: ganze Funktion laut .pdata (Primärteil; mit --alle-teile auch die Chained-Teile).
Ausgabe: objdump-Disassembly, ergänzt um Namen für Aufrufziele (AOW4: RTTI-Methode / Texte / vftables; Importe über die
IAT-Werte im Abzug -> Noesis-Exporte bzw. Modul+RVA), RIP-relative Ziele (vftables, Texte) und Aufrufer der Funktion.
Weitere Modi: dis.py --aufrufer <rva>  (direkte E8-Aufrufe)   dis.py --vft <Klassenname-Teil>  (vftables + Methoden)
             dis.py --import <Name-Teil> (IAT-Slots eines Noesis-Exports und wer sie aufruft)"""
import sys, os, re, struct, subprocess, pickle, bisect, collections

D = os.path.dirname(os.environ['AOP_DUMP']) if os.environ.get('AOP_DUMP') else os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'dump')
DUMP = os.environ.get('AOP_DUMP') or f'{D}/AOW4-mem.bin'                 # Speicherabzug aus speicher-dump.py
MAPS = os.environ.get('AOP_DUMP_MAPS') or f'{D}/maps.txt'                # zugehöriger maps-Snapshot
NOESIS = os.path.expanduser('~/.local/share/Steam/steamapps/common/Age of Wonders 4/Noesis.dll')
IB = 0x140000000
img = open(DUMP, 'rb').read()
prim, fn, vmeth, vft_name, callers = pickle.load(open(DUMP + '.idx.pkl', 'rb'))
fs = [b for b, e in fn]
u32 = lambda r: struct.unpack_from('<I', img, r)[0]
u64 = lambda r: struct.unpack_from('<Q', img, r)[0]

# Module der Abzug-Sitzung (Basis = Mapping mit Offset 0)
ext = {}   # Modul -> [Basis (Mapping mit Offset 0), Ende]
for l in open(MAPS):
    p = l.split()
    if len(p) >= 6 and ' '.join(p[5:]).lower().endswith(('.dll', '.exe')):
        a, e = (int(x, 16) for x in p[0].split('-')); n = os.path.basename(' '.join(p[5:]))
        if n not in ext: ext[n] = [None, e]
        if p[2] == '00000000' and ext[n][0] is None: ext[n][0] = a
        ext[n][1] = max(ext[n][1], e)
mods = sorted((b, n, e) for n, (b, e) in ext.items() if b)

def pe_exports(path):
    d = open(path, 'rb').read(); o = struct.unpack_from('<I', d, 0x3c)[0]
    nsec = struct.unpack_from('<H', d, o + 6)[0]; osz = struct.unpack_from('<H', d, o + 20)[0]
    secs = [struct.unpack_from('<IIII', d, o + 24 + osz + 40 * i + 8) for i in range(nsec)]   # vs, va, rawsz, rawptr
    def off(rva):
        for vs, va, rs, rp in secs:
            if va <= rva < va + max(vs, rs): return rva - va + rp
    erva = struct.unpack_from('<I', d, o + 24 + 112)[0]
    e = off(erva); nf, nn, af, an, ao = struct.unpack_from('<IIIII', d, e + 20)
    funcs = [struct.unpack_from('<I', d, off(af) + 4 * i)[0] for i in range(nf)]
    out = {}
    for i in range(nn):
        np_ = struct.unpack_from('<I', d, off(an) + 4 * i)[0]; oi = struct.unpack_from('<H', d, off(ao) + 2 * i)[0]
        s = off(np_); name = d[s:d.index(b'\0', s)].decode('latin1')
        out.setdefault(funcs[oi], name)
    return out
_NX = None
def noesis_name(rva):
    global _NX
    if _NX is None:
        c = f'{D}/noesis-exports.pkl'
        if os.path.exists(c): _NX = pickle.load(open(c, 'rb'))
        else: _NX = pe_exports(NOESIS); pickle.dump(_NX, open(c, 'wb'))
    return _NX.get(rva)

def short(n):   # MSVC-Namen kurz: ?Remove@?$UICollection@VUIElement@Noesis@@@Noesis@@QEAAXH@Z -> UICollection<UIElement>::Remove
    m = re.match(r'\?(\?[0-9A-Z_]|[^@?]+)@(.*)', n)
    if not m: return n
    meth, rest = m.groups()
    meth = {'?0': '<ctor>', '?1': '<dtor>', '?4': 'operator=', '?_G': '<dtor>', '?A': 'operator[]'}.get(meth, meth)
    sig = n[len(meth) + 1:]
    t = re.match(r'@?\?\$(\w+)@V(\w+)@', rest)
    cls = f'{t.group(1)}<{t.group(2)}>' if t else rest.split('@')[0]
    return f'{cls}::{meth}'

def modname(a):
    i = bisect.bisect_right([m[0] for m in mods], a) - 1
    if i < 0 or a >= mods[i][2]: return None
    base, n, _ = mods[i]
    if n.lower() == 'noesis.dll':
        x = noesis_name(a - base); return f'Noesis!{short(x)}' if x else f'Noesis+{a - base:#x}'
    return f'{n}+{a - base:#x}'

def owner(r):
    i = bisect.bisect_right(fs, r) - 1
    return (prim.get(fn[i][0], fn[i][0]), fn[i]) if i >= 0 and r < fn[i][1] else (None, None)
dm = lambda n: '::'.join(reversed([x for x in n[4:-2].split('@') if x]))
def text_at(t):
    m = re.match(rb'[\x20-\x7e]{4,100}\0', img[t:t + 101])
    if m: return '"' + m.group()[:-1].decode() + '"'
    m = re.match(rb'(?:[\x20-\x7e]\0){4,60}\0\0', img[t:t + 124])
    if m: return 'L"' + m.group()[:-2].decode('utf-16le') + '"'
def fname(f):
    v = vmeth.get(f)
    if v: return ', '.join(dm(x.split('::vf')[0]) + '::vf' + x.split('::vf')[1] for x in v[:2]) + (f' (+{len(v) - 2})' if len(v) > 2 else '')
    return ''
def describe(t):
    """Name für eine Zieladresse (RVA im AOW4-Abbild)."""
    if t in vft_name: return 'vftable ' + dm(vft_name[t])
    if t in vmeth or t in prim: return f'fn {fname(t)}'.rstrip()
    o, _ = owner(t)
    if o is not None: return f'in fn {o:#x}+{t - o:#x}'
    if 0 <= t < len(img) - 8:
        q = u64(t)
        if q > 0x10000000000:   # IAT-Slot oder Zeiger in ein Modul
            n = modname(q)
            if n: return f'[{n}]'
        s = text_at(t)
        if s: return s
    return ''

def disasm(a, b):
    out = subprocess.run(['x86_64-w64-mingw32-objdump', '-D', '-b', 'binary', '-m', 'i386:x86-64', '-M', 'intel',
                          '--no-show-raw-insn', f'--adjust-vma={IB:#x}', f'--start-address={IB + a:#x}',
                          f'--stop-address={IB + b:#x}', DUMP], capture_output=True, text=True).stdout
    for l in out.splitlines():
        m = re.match(r'\s*([0-9a-f]+):\s+(.*)', l)
        if not m: continue
        ins = m.group(2); note = ''
        t = re.search(r'# 0x([0-9a-f]+)', ins) or re.search(r'(?:call|jmp)\s+0x([0-9a-f]+)$', ins)
        if t:
            tv = int(t.group(1), 16) - IB; note = describe(tv)
            if not note and ins.startswith(('call', 'jmp')): note = f'fn {tv:#x}'
        print(f'  {int(m.group(1), 16) - IB:#08x}  {ins[:90]:90s} {note}')

A = sys.argv[1:]
opt = lambda k, d=None: A[A.index(k) + 1] if k in A else d
num = lambda s: int(s, 16) - (IB if int(s, 16) >= IB else 0)
if '--vft' in A:
    pat = opt('--vft').lower()
    for v, n in sorted(vft_name.items()):
        if pat in dm(n).lower():
            ms = []
            for k in range(64):
                f = u64(v + 8 * k) - IB
                if not (0 < f < len(img)) or (k and v + 8 * k in vft_name): break
                ms.append(f'vf{k}={f:#x}')
            print(f'{v:#x}  {dm(n)}\n    ' + ' '.join(ms))
    sys.exit()
if '--aufrufer' in A:
    f = num(opt('--aufrufer'))
    for c in callers.get(f, []):
        o, _ = owner(c); print(f'  {c:#x} in {o:#x} {fname(o) if o else ""}' if o is not None else f'  {c:#x}')
    sys.exit()
if '--import' in A:
    pat = opt('--import').lower(); hits = []
    # IAT-Slots: Q-Werte im Abbild, die auf einen passenden Noesis-Export zeigen
    nb = next(a for a, n, e in mods if n.lower() == 'noesis.dll')
    for r in range(0, len(img) - 8, 8):
        q = u64(r)
        if nb <= q < nb + 0x500000:
            x = noesis_name(q - nb)
            if x and pat in x.lower(): hits.append((r, x))
    for r, x in hits[:20]:
        # Aufrufe "call [rip+disp32]" (FF 15) auf diesen Slot
        cs = [m.start() for m in re.finditer(rb'\xff\x15', img) if m.start() + 6 + struct.unpack_from('<i', img, m.start() + 2)[0] == r]
        print(f'IAT {r:#x}: {short(x)}  ({x[:80]})  {len(cs)} Aufrufe')
        for c in cs[:25]:
            o, _ = owner(c); print(f'    {c:#x} in {o:#x} {fname(o) if o else ""}' if o is not None else f'    {c:#x}')
    sys.exit()
a = num(A[0]); o, part = owner(a)
if o is None: sys.exit('keine Funktion laut .pdata')
parts = [(b, e) for b, e in fn if prim.get(b, b) == o] if '--alle-teile' in A else [part if '--len' not in A else (a, a + int(opt('--len'), 0))]
print(f'Funktion {o:#x} {fname(o)}  Teile: ' + ', '.join(f'{b:#x}-{e:#x}' for b, e in parts))
cl = callers.get(o, [])
print(f'{len(cl)} direkte Aufrufer: ' + ', '.join(f'{owner(c)[0]:#x}' if owner(c)[0] is not None else f'{c:#x}' for c in cl[:12]))
for b, e in parts: disasm(b, e)
