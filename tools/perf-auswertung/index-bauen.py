#!/usr/bin/env python3
"""Baut den Funktions-/RTTI-/Aufrufer-Index <bin>.idx.pkl für einen AOW4-Speicherabzug (gleiches Format wie benennen.py),
angelegt 10.12.2026 für den Abzug von Build 127936. Aufruf: index-bauen.py <AOW4-mem-*.bin>"""
import sys, struct, re, pickle, collections
img = open(sys.argv[1], 'rb').read(); IB = 0x140000000
u32 = lambda r: struct.unpack_from('<I', img, r)[0]
o = u32(0x3c); nsec = struct.unpack_from('<H', img, o + 6)[0]; osz = struct.unpack_from('<H', img, o + 20)[0]
secs = {}
for i in range(nsec):
    s = o + 24 + osz + 40 * i
    secs[img[s:s + 8].rstrip(b'\0').decode()] = struct.unpack_from('<II', img, s + 8)[::-1]
TX = secs['.text']; RD = secs['.rdata']; DA = secs['.data']
erva, esz = struct.unpack_from('<II', img, o + 24 + 112 + 24)
inr = lambda r, s: s[0] <= r < s[0] + s[1]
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
tdname = {}
for m in re.finditer(rb'\.\?A[VU][^\0]{1,400}?@@\0', img[DA[0]:DA[0] + DA[1]]):
    tdname[DA[0] + m.start() - 16] = m.group()[:-1].decode('latin1')
cols = {}
for r in range(RD[0], RD[0] + RD[1] - 24, 4):
    if u32(r) == 1 and u32(r + 12) in tdname and u32(r + 20) == r:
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
callers = collections.defaultdict(list)
t0, t1 = TX[0], TX[0] + TX[1]
i = img.find(b'\xe8', t0)
while 0 <= i < t1 - 5:
    tgt = i + 5 + struct.unpack_from('<i', img, i + 1)[0]
    if t0 <= tgt < t1: callers[tgt].append(i)
    i = img.find(b'\xe8', i + 1)
pickle.dump((prim, fn, dict(vmeth), vft_name, dict(callers)), open(sys.argv[1] + '.idx.pkl', 'wb'))
print(len(fn), 'Funktionen,', len(vft_name), 'vftables')
