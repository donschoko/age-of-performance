#!/usr/bin/env python3
"""Funktionen eines alten AOW4-Speicherabzugs im Abzug eines neuen Builds wiederfinden, angelegt 10.12.2026 (Build 127936).
Aufruf: build-abgleich.py <alt.bin> <neu.bin> <rva> [<rva> ...]
Vergleich per objdump: Befehle normalisiert (Sprung-/Aufrufziele und RIP-relative Adressen ausgeblendet), Kandidaten aus
.pdata mit ähnlicher Länge, bestes Ergebnis nach Anteil gleicher Befehle. Ausgabe: neue RVA, Übereinstimmung, abweichende Befehle."""
import sys, struct, subprocess, re, difflib, bisect

def lade(p):
    img = open(p, 'rb').read()
    o = struct.unpack_from('<I', img, 0x3c)[0]
    erva, esz = struct.unpack_from('<II', img, o + 24 + 112 + 24)
    fn = sorted(struct.unpack_from('<III', img, erva + 12 * k) for k in range(esz // 12))
    return img, fn

def norm_befehle(pfad, a, e):
    """Liste normalisierter Befehle (Mnemonic + Operanden ohne absolute Ziele)."""
    r = subprocess.run(['objdump', '-D', '-b', 'binary', '-m', 'i386:x86-64', '-M', 'intel',
                        f'--start-address={a}', f'--stop-address={e}', pfad],
                       capture_output=True).stdout.decode('latin1')
    out = []
    for z in r.splitlines():
        m = re.match(r'\s*([0-9a-f]+):\t([0-9a-f ]+)\t(.*)', z)
        if not m: continue
        t = m.group(3)
        t = re.sub(r'#.*', '', t)
        t = re.sub(r'\b(call|jmp|j[a-z]{1,3})\s+0x[0-9a-f]+.*', r'\1 ZIEL', t)
        t = re.sub(r'\[rip\+0x[0-9a-f]+\]', '[rip+X]', t)
        out.append(t.strip())
    return out

def main():
    alt, fa = lade(sys.argv[1]); neu, fnn = lade(sys.argv[2])
    sa = {b: (e, u) for b, e, u in fa}
    groessen = {}
    for b, e, u in fnn: groessen.setdefault(e - b, []).append(b)
    gs = sorted(groessen)
    for rva in (int(x, 16) for x in sys.argv[3:]):
        if rva not in sa: print(f'{rva:#x}: kein .pdata-Anfang im alten Abzug'); continue
        e = sa[rva][0]; n = e - rva
        ref = norm_befehle(sys.argv[1], rva, e)
        # Kandidaten: Länge ±15 %, vorgefiltert über Byte-Ähnlichkeit der ersten 24 Bytes
        lo, hi = bisect.bisect_left(gs, int(n * 0.85)), bisect.bisect_right(gs, int(n * 1.15) + 4)
        kand = [b for g in gs[lo:hi] for b in groessen[g]]
        kopf = alt[rva:rva + 24]
        def kopfgleich(b): return sum(x == y for x, y in zip(kopf, neu[b:b + 24]))
        kand.sort(key=kopfgleich, reverse=True)
        best = []
        ends = {b: e2 for b, e2, u in fnn}
        for b in kand[:60]:
            c = norm_befehle(sys.argv[2], b, ends[b])
            q = difflib.SequenceMatcher(None, ref, c, autojunk=False).ratio()
            best.append((q, b, c))
        best.sort(reverse=True)
        print(f'\n== alt {rva:#x} ({n} Bytes, {len(ref)} Befehle), {len(kand)} Kandidaten gleicher Größenordnung')
        for q, b, c in best[:3]:
            print(f'   neu {b:#x} ({ends[b] - b} Bytes, {len(c)} Befehle): {100 * q:.1f} % gleich')
        if best:
            q, b, c = best[0]
            d = [x for x in difflib.unified_diff(ref, c, 'alt', 'neu', n=0, lineterm='') if not x.startswith(('---', '+++'))]
            print('   Unterschiede zum besten Treffer:', 'keine' if not d else '')
            for x in d[:40]: print('     ', x)

main()
