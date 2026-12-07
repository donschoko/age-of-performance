#!/usr/bin/env python3
"""Aufrufketten für Windows-Code unter Wine aus perf-Aufnahmen mit Stack-Kopie (Plan 1c / 3D-Darstellung), angelegt 28.11.2026.

perf kann PE-Code (MSVC, ohne Frame-Pointer, ohne .eh_frame) nicht selbst entrollen. Deshalb nimmt perf nur Register und eine
Kopie des Benutzer-Stacks auf (--call-graph dwarf,N), und dieses Skript entrollt offline über .pdata/UNWIND_INFO der PE-Module,
mit voller Registerverfolgung (RtlVirtualUnwind-Nachbau inkl. Frame-Pointer-Funktionen, Chained-Info, Epilog-Erkennung im Blatt).

Aufnahme:   perf record -e cpu-clock:u -F 249 -k realtime --call-graph dwarf,32768 -t <TID> -o X.data
            dazu /proc/<pid>/maps sichern (Lage der Module).
Bibliothek: Module(maps, extra={'AOW4.exe': dump.bin}) · read_samples(perf.data) · unwind(mods, regs, stack)
CLI-Test:   stapel.py <perf.data> <maps.txt> [--tid N] [--modul-symbole datei.exe=nm.txt] [--top 10]"""
import sys, os, re, struct, bisect, mmap, collections

# ---------------------------------------------------------------- perf.data lesen
PERF_REGS = ['ax', 'bx', 'cx', 'dx', 'si', 'di', 'bp', 'sp', 'ip', 'flags', 'cs', 'ss', 'ds', 'es', 'fs', 'gs',
             'r8', 'r9', 'r10', 'r11', 'r12', 'r13', 'r14', 'r15']
# Windows-Registernummern in UNWIND_CODE -> perf-Name
WINREG = ['ax', 'cx', 'dx', 'bx', 'sp', 'bp', 'si', 'di', 'r8', 'r9', 'r10', 'r11', 'r12', 'r13', 'r14', 'r15']

class Attr:
    def __init__(self, raw):
        self.type, self.size = struct.unpack_from('<II', raw, 0)
        self.sample_type, = struct.unpack_from('<Q', raw, 24)
        self.flags, = struct.unpack_from('<Q', raw, 40)
        self.branch_type, = struct.unpack_from('<Q', raw, 72)
        self.regs_user, = struct.unpack_from('<Q', raw, 80)
        self.stack_user, = struct.unpack_from('<I', raw, 88)
        self.regs_intr = struct.unpack_from('<Q', raw, 96)[0] if len(raw) >= 104 else 0
        self.sample_id_all = bool(self.flags >> 18 & 1)
        self.reg_names = [PERF_REGS[i] if i < len(PERF_REGS) else f'r{i}' for i in range(64) if self.regs_user >> i & 1]

LOST = [0]   # verlorene Proben (PERF_RECORD_LOST / LOST_SAMPLES) des letzten read_samples-Durchlaufs

def read_samples(path, tids=None, t0=None, t1=None):
    """Liefert (tid, time_s, regs:dict, stack:bytes) je PERF_RECORD_SAMPLE mit Stack-Kopie. time in s (bei -k realtime Unix-Zeit)."""
    f = open(path, 'rb'); m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
    if m[:8] != b'PERFILE2': raise SystemExit(f'{path}: kein perf.data (PERFILE2) – Pipe-Modus nicht unterstützt')
    hsize, attr_size, a_off, a_sz, d_off, d_sz = struct.unpack_from('<QQQQQQ', m, 8)
    attrs, idmap = [], {}
    for p in range(a_off, a_off + a_sz, attr_size):
        at = Attr(m[p:p + attr_size - 16]); attrs.append(at)
        io, isz = struct.unpack_from('<QQ', m, p + attr_size - 16)
        for q in range(io, io + isz, 8): idmap[struct.unpack_from('<Q', m, q)[0]] = at
    single = attrs[0] if len(attrs) == 1 else None
    LOST[0] = 0
    p, end = d_off, d_off + d_sz
    while p + 8 <= end:
        typ, misc, size = struct.unpack_from('<IHH', m, p)
        if size == 0: break
        if typ == 9:
            yield from _sample(m, p + 8, p + size, single, idmap, tids, t0, t1)
        elif typ == 2: LOST[0] += struct.unpack_from('<Q', m, p + 16)[0]
        elif typ == 13: LOST[0] += struct.unpack_from('<Q', m, p + 8)[0]
        elif typ == 81:
            raise SystemExit('komprimierte perf.data (-z) wird nicht unterstützt')
        p += size

def _sample(m, q, end, single, idmap, tids, t0, t1):
    at = single
    if at is None:  # mehrere Events -> IDENTIFIER steht vorn
        at = idmap.get(struct.unpack_from('<Q', m, q)[0])
        if at is None: return
    st = at.sample_type
    u64 = lambda: struct.unpack_from('<Q', m, q)[0]
    if st & 1 << 16: q += 8                       # IDENTIFIER
    if st & 1 << 0: q += 8                        # IP
    tid = None
    if st & 1 << 1: tid = struct.unpack_from('<I', m, q + 4)[0]; q += 8
    if tids is not None and tid not in tids: return
    tm = 0.0
    if st & 1 << 2: tm = u64() / 1e9; q += 8
    if (t0 is not None and tm < t0) or (t1 is not None and tm > t1): return
    if st & 1 << 3: q += 8                        # ADDR
    if st & 1 << 6: q += 8                        # ID
    if st & 1 << 9: q += 8                        # STREAM_ID
    if st & 1 << 7: q += 8                        # CPU
    if st & 1 << 8: q += 8                        # PERIOD
    if st & 1 << 4: raise SystemExit('PERF_SAMPLE_READ nicht unterstützt')
    if st & 1 << 5: n = u64(); q += 8 + 8 * n     # CALLCHAIN
    if st & 1 << 10: n = struct.unpack_from('<I', m, q)[0]; q += 4 + n   # RAW
    if st & 1 << 11:                              # BRANCH_STACK
        n = u64(); q += 8 + (8 if at.branch_type & 1 << 17 else 0) + 24 * n
    regs = {}
    if st & 1 << 12:
        abi = u64(); q += 8
        if abi:
            vals = struct.unpack_from(f'<{len(at.reg_names)}Q', m, q); q += 8 * len(vals)
            regs = dict(zip(at.reg_names, vals))
    stack = b''
    if st & 1 << 13:
        sz = u64(); q += 8
        if sz:
            dyn = struct.unpack_from('<Q', m, q + sz)[0]
            stack = m[q:q + min(sz, dyn)]; q += sz + 8
    if regs and stack:
        yield tid, tm, regs, stack

# ---------------------------------------------------------------- PE-Module
class PE:
    """Ein PE-Modul: Abschnitte, .pdata, Exporte. img = Datei (raw=True) oder Speicherabzug in RVA-Lage (raw=False)."""
    def __init__(self, name, img, raw=True):
        self.name, self.img, self.raw = name, img, raw
        o = struct.unpack_from('<I', img, 0x3c)[0]
        nsec, osz = struct.unpack_from('<H', img, o + 6)[0], struct.unpack_from('<H', img, o + 20)[0]
        self.size_image = struct.unpack_from('<I', img, o + 24 + 56)[0]
        self.secs, self.text = [], []
        for i in range(nsec):
            so = o + 24 + osz + 40 * i
            nm = struct.unpack_from('<8s', img, so)[0].rstrip(b'\0').decode(errors='replace')
            vs, va, rs, ra = struct.unpack_from('<IIII', img, so + 8); ch = struct.unpack_from('<I', img, so + 36)[0]
            self.secs.append((nm, vs, va, rs, ra))
            if ch & 0x20000000: self.text.append((va, va + max(vs, rs)))
        dd = lambda k: struct.unpack_from('<II', img, o + 24 + 112 + 8 * k)
        prva, psz = dd(3)
        po = self.off(prva)
        rf = sorted(struct.unpack_from('<III', img, po + 12 * k) for k in range(psz // 12)) if po is not None else []
        self.rf = [r for r in rf if r[0] < r[1]]; self.rfs = [r[0] for r in self.rf]
        self.exports = {}
        erva, esz = dd(0)
        eo = self.off(erva) if esz else None
        if eo is not None:
            nn = struct.unpack_from('<I', img, eo + 24)[0]
            af, an, ao = (self.off(x) for x in struct.unpack_from('<III', img, eo + 28))
            for i in range(nn):
                nr = struct.unpack_from('<I', img, an + 4 * i)[0]; od = struct.unpack_from('<H', img, ao + 2 * i)[0]
                fr = struct.unpack_from('<I', img, af + 4 * od)[0]; no = self.off(nr)
                self.exports.setdefault(fr, bytes(img[no:img.index(b'\0', no)]).decode(errors='replace'))
        self.syms = {}     # rva -> Name (optional, z. B. aus nm)
    def off(self, rva):
        if not self.raw: return rva if rva < len(self.img) else None
        for nm, vs, va, rs, ra in self.secs:
            if va <= rva < va + max(vs, rs): return rva - va + ra if rva - va < rs else None
        return rva if rva < 0x1000 else None
    def u8(self, rva): return self.img[self.off(rva)]
    def bytes_at(self, rva, n):
        o = self.off(rva); return bytes(self.img[o:o + n]) if o is not None else b''
    def lookup(self, rva):
        i = bisect.bisect_right(self.rfs, rva) - 1
        return self.rf[i] if i >= 0 and rva < self.rf[i][1] else None
    def primary(self, rva):
        """Startadresse der Hauptfunktion (Chained-Teile auf ihren Ursprung zurückführen)."""
        e = self.lookup(rva)
        if not e: return None
        b, _, unw = e
        for _ in range(16):
            uo = self.off(unw)
            if uo is None: break
            if not (self.img[uo] >> 3) & 4: break
            cnt = self.img[uo + 2]; p = uo + 4 + 2 * (cnt + (cnt & 1))
            b, _, unw = struct.unpack_from('<III', self.img, p)
        return b
    def in_text(self, rva): return any(a <= rva < b for a, b in self.text)
    def label(self, rva):
        if rva in self.syms: return self.syms[rva]
        if rva in self.exports: return self.exports[rva]
        return None

def base_from_maps(pe, maps_lines):
    """Ladeadresse eines Moduls aus /proc/pid/maps: dateibasierte Abschnitte -> base = start - (va + off - ra)."""
    for start, offset in maps_lines:
        if offset == 0: return start
        for nm, vs, va, rs, ra in pe.secs:
            if ra <= offset < ra + rs: return start - (va + offset - ra)
    return None

class Module:
    def __init__(self, maps_path, extra=None, nur=None):
        """extra: {Dateiname: Pfad zu RVA-Speicherabzug} (z. B. AOW4.exe, deren .text auf der Platte verschlüsselt ist).
        nur: Menge von Dateinamen (klein) – nur diese laden (schneller)."""
        extra = {k.lower(): v for k, v in (extra or {}).items()}
        files = collections.defaultdict(list)
        for l in open(maps_path):
            p = l.split(None, 5)
            if len(p) < 6 or not re.search(r'\.(dll|exe|drv|sys)$', p[5].strip(), re.I): continue
            a, b = (int(x, 16) for x in p[0].split('-'))
            files[p[5].strip()].append((a, int(p[2], 16)))
        self.mods = []   # (base, end, PE)
        seen = set()
        for path, lines in files.items():
            nm = os.path.basename(path)
            if nur and nm.lower() not in nur: continue
            if nm.lower() in seen: continue
            try:
                if nm.lower() in extra:
                    pe = PE(nm, open(extra[nm.lower()], 'rb').read(), raw=False)
                else:
                    pe = PE(nm, open(path, 'rb').read(), raw=True)
            except (OSError, struct.error, ValueError):
                continue
            base = base_from_maps(pe, sorted(lines))
            if base is None: continue
            seen.add(nm.lower()); self.mods.append((base, base + pe.size_image, pe))
        self.mods.sort(key=lambda x: x[0]); self.starts = [x[0] for x in self.mods]
    def find(self, addr):
        i = bisect.bisect_right(self.starts, addr) - 1
        if i >= 0 and addr < self.mods[i][1]: return self.mods[i][0], self.mods[i][2]
        return None, None
    def by_name(self, nm):
        for b, e, pe in self.mods:
            if pe.name.lower() == nm.lower(): return b, pe
        return None, None

# ---------------------------------------------------------------- Entrollen
class Stack:
    def __init__(self, sp0, data): self.sp0, self.data = sp0, data
    def q(self, addr):
        o = addr - self.sp0
        if 0 <= o and o + 8 <= len(self.data): return struct.unpack_from('<Q', self.data, o)[0]
        return None

def _epilog(pe, rva, R, S):
    """Erkennt, ob rva in einem Epilog steht (add/lea rsp; pop...; ret/jmp). Wenn ja: Register anpassen, True."""
    b = pe.bytes_at(rva, 64)
    if not b: return False
    i = 0; sp = R['sp']; pops = []
    if b[i:i + 3] == b'\x48\x83\xc4': sp += b[i + 3]; i += 4
    elif b[i:i + 3] == b'\x48\x81\xc4': sp += struct.unpack_from('<I', b, i + 3)[0]; i += 7
    elif b[i:i + 2] == b'\x48\x8d' and (b[i + 2] & 0x38) == 0x20:
        return False  # lea rsp,[fp+x]: selten, nicht nachgebaut
    while i < len(b):
        if 0x58 <= b[i] <= 0x5f: pops.append(b[i] - 0x58); i += 1
        elif b[i] == 0x41 and i + 1 < len(b) and 0x58 <= b[i + 1] <= 0x5f: pops.append(8 + b[i + 1] - 0x58); i += 2
        else: break
    if i >= len(b): return False
    if not (b[i] == 0xc3 or b[i] == 0xc2 or b[i] in (0xe9, 0xeb) or (b[i] == 0xff and i + 1 < len(b) and (b[i + 1] & 0x38) == 0x20)
            or (b[i] == 0x48 and i + 2 < len(b) and b[i + 1] == 0xff and (b[i + 2] & 0x38) == 0x20)):
        return False
    if not pops and i == 0 and b[i] != 0xc3: return False   # nackter jmp ist kein Epilog-Beweis
    for r in pops:
        v = S.q(sp)
        if v is None: return False
        R[WINREG[r]] = v; sp += 8
    ra = S.q(sp)
    if ra is None: return False
    R['ip'] = ra; R['sp'] = sp + 8
    return True

def _apply(pe, rva, R, S):
    """Ein Frame zurück per UNWIND_INFO (wie Wines RtlVirtualUnwind). False, wenn nicht möglich."""
    ent = pe.lookup(rva)
    if not ent:  # Blattfunktion ohne Eintrag
        ra = S.q(R['sp'])
        if ra is None: return False
        R['ip'] = ra; R['sp'] += 8; return True
    begin, _, unw = ent; first = True; mach = False
    img = pe.img
    for _ in range(32):
        uo = pe.off(unw)
        if uo is None: return False
        flags = img[uo] >> 3; cnt = img[uo + 2]; fr = img[uo + 3] & 0xf; fo = img[uo + 3] >> 4
        off = rva - begin
        codes = [(img[uo + 4 + 2 * j], img[uo + 5 + 2 * j]) for j in range(cnt)]
        frame = R['sp']
        if fr:
            setfp = next((cpo for cpo, oi in codes if oi & 0xf == 3), None)
            if not first or off < 0 or (setfp is not None and off >= setfp):
                frame = R[WINREG[fr]] - 16 * fo
        j = 0
        while j < cnt:
            cpo, oi = codes[j]; op, info = oi & 0xf, oi >> 4
            applies = (not first) or off < 0 or off >= cpo
            nxt = lambda k: codes[j + k][0] | codes[j + k][1] << 8
            if op == 0:
                if applies:
                    v = S.q(R['sp'])
                    if v is None: return False
                    R[WINREG[info]] = v; R['sp'] += 8
                j += 1
            elif op == 1:
                if info == 0: sz = 8 * nxt(1); j += 2
                else: sz = nxt(1) | nxt(2) << 16; j += 3
                if applies: R['sp'] += sz
            elif op == 2:
                if applies: R['sp'] += info * 8 + 8
                j += 1
            elif op == 3:
                if applies: R['sp'] = frame
                j += 1
            elif op == 4:
                if applies:
                    v = S.q(frame + 8 * nxt(1))
                    if v is not None: R[WINREG[info]] = v
                j += 2
            elif op == 5:
                if applies:
                    v = S.q(frame + (nxt(1) | nxt(2) << 16))
                    if v is not None: R[WINREG[info]] = v
                j += 3
            elif op == 6: j += 1                       # UWOP_EPILOG (v2), nur Beschreibung
            elif op == 8: j += 2                       # SAVE_XMM128
            elif op == 9: j += 3                       # SAVE_XMM128_FAR
            elif op == 10:                             # PUSH_MACHFRAME
                if applies:
                    sp = R['sp'] + (8 if info else 0)
                    ip, nsp = S.q(sp), S.q(sp + 24)
                    if ip is None or nsp is None: return False
                    R['ip'], R['sp'] = ip, nsp; mach = True
                j += 1
            else: j += 1
        if not flags & 4: break
        p = uo + 4 + 2 * (cnt + (cnt & 1))
        begin, _, unw = struct.unpack_from('<III', img, p); first = False
    if mach: return True
    ra = S.q(R['sp'])
    if ra is None: return False
    R['ip'] = ra; R['sp'] += 8
    return True

def unwind(mods, regs, stack, depth=96):
    """Liefert (Kette, Abbruchgrund). Kette = Liste von (Modulname, rva_der_Adresse, rva_Funktionsanfang), Blatt zuerst.
    Rücksprungadressen werden für die Funktionssuche um 1 zurückgesetzt (Aufruf als letzter Befehl einer Funktion)."""
    R = dict(regs); S = Stack(regs['sp'], stack); chain = []
    for d in range(depth):
        ip = R['ip']; base, pe = mods.find(ip)
        if pe is None:
            return chain, ('unix' if d == 0 else 'unbekannte Adresse')
        rva = ip - base; look = rva if d == 0 else rva - 1
        chain.append((pe.name, rva, pe.primary(look)))
        sp_before = R['sp']
        e0 = pe.lookup(rva) if d == 0 else None
        if e0 and rva - e0[0] > pe.img[pe.off(e0[2]) + 1] and _epilog(pe, rva, R, S):
            pass
        elif not _apply(pe, look if d else rva, R, S):
            return chain, 'Stack-Ende'
        if R['sp'] <= sp_before or R['ip'] < 0x10000:
            return chain, 'Ende'
    return chain, 'Tiefe'

# ---------------------------------------------------------------- CLI-Test
if __name__ == '__main__':
    a = sys.argv[1:]
    data, maps = a[0], a[1]
    tid = int(a[a.index('--tid') + 1]) if '--tid' in a else None
    top = int(a[a.index('--top') + 1]) if '--top' in a else 10
    mods = Module(maps)
    for x in a:
        if '=' in x and not x.startswith('--'):
            fn, nmf = x.split('=', 1); b, pe = mods.by_name(fn)
            if pe:
                for l in open(nmf):
                    p = l.split()
                    if len(p) == 3 and p[1] in 'Tt': pe.syms[int(p[0], 16) - 0x140000000] = p[2]
    print('Module:', ', '.join(f'{pe.name}@{b:#x}' for b, e, pe in mods.mods if pe.name.lower().endswith('.exe') or 'ntdll' in pe.name.lower()))
    chains = collections.Counter(); why = collections.Counter(); n = 0
    for t, tm, regs, stack in read_samples(data, {tid} if tid else None):
        ch, w = unwind(mods, regs, stack); n += 1; why[w] += 1
        chains[tuple((m, f) for m, r, f in ch)] += 1
    print(f'{n} Samples, Abbruch: {dict(why)}')
    for ch, c in chains.most_common(top):
        print(f'\n{c}×')
        for m, f in ch:
            b, pe = mods.by_name(m)
            print(f'   {m}+{f if f is None else hex(f)}  {pe.label(f) if pe and f is not None else ""}')
