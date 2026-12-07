#!/usr/bin/env python3
"""Was steckt unter einer Funktion? (05.12.2026, Schwebetexte)
Aufruf: unterbaum.py <stapel-*.data> <modul> <rva> [--top 40]
Nimmt nur Proben, deren Kette die Funktion enthält, und zählt die Funktionen darunter (inklusive) – Anteile relativ
zur Funktion selbst. Nutzt den Ketten-Zwischenspeicher von baum.py (<data>.ketten.pkl)."""
import sys, os, re, pickle, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stapel
A = sys.argv[1:]; data, MOD, RVA = A[0], A[1].lower(), int(A[2], 16)
TOP = int(A[A.index('--top') + 1]) if '--top' in A else 40
stamp = re.search(r'(\d{8}-\d{6})', os.path.basename(data))[1]
mods = stapel.Module(f'{os.path.dirname(os.path.abspath(data))}/maps-{stamp}.txt',
                     extra={'AOW4.exe': (os.environ.get('AOP_DUMP') or os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'dump', 'AOW4-mem.bin'))})
K = pickle.load(open(data + '.ketten.pkl', 'rb'))
def short(n):
    mm = re.match(r'\?(\?[0-9A-Z_]|[^@]+)@([^@]+)@(?:([^@]+)@)?', n)
    if not mm: return n[:70]
    a, b, c = mm.groups()
    if a.startswith('?'): a = {'?0': '<ctor>', '?1': '<dtor>', '?4': 'operator=', '?_G': '<dtor>'}.get(a, a)
    return '::'.join(x for x in (c, b, a) if x and x != 'Noesis')
def name(k):
    m, f = k
    if m.lower() == 'aow4.exe': return f'AOW4+{f:#x}'
    b, pe = mods.by_name(m); lab = pe.label(f) if pe else None
    return f'{m}+{f:#x} ' + (short(lab) if lab else '')
sub = []
for tm, w, ch in K:
    i = next((j for j, x in enumerate(ch) if x[0].lower() == MOD and x[1] == RVA), None)
    if i is not None: sub.append(ch[:i])
n = len(sub); print(f'{n} Proben unter {MOD}+{RVA:#x} (von {len(K)})')
inc = collections.Counter(); slf = collections.Counter()
for ch in sub:
    if ch: slf[ch[0]] += 1
    for f in set(ch): inc[f] += 1
for f, v in inc.most_common(TOP):
    print(f'  {100 * v / n:5.1f} %  self {100 * slf[f] / n:4.1f} %  {name(f)[:130]}')
print('--- nach self (Blatt) ---')
for f, v in slf.most_common(25):
    print(f'  {100 * v / n:5.1f} %  {name(f)[:130]}')
