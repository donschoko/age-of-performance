#!/usr/bin/env python3
"""Auswertung der UI-Sonde (Hook-DLL v11, Plan 1c/H6), angelegt 23.11.2026.
Aufruf: ui-sonde.py <hook-Verzeichnis> [--clg Game*.clg] [--mh mangohud.csv] [NAME=HH:MM:SS-HH:MM:SS ...] [--top 25]
- ohne Fenster und mit --clg: ein Fenster pro Replay (TCombatShow bis Ende), dazu „Weltkarte“ = alles außerhalb
- ohne Fenster und ohne --clg: die ganze Aufnahme
Größen pro Bild (Bilder aus MangoHud, sonst aus dem GCMViewer-Zähler der DLL):
  Aufrufe  = N0-Aufrufe (eine pro Bindung, die am Absender hängt, je Meldung)
  Meldungen= PropertyChanged-Meldungen des Spiels (Näherung: gleicher Absender+Eigenschaft hintereinander = eine Meldung)
  Ziel     = Zielaktualisierungen (Treffer), geänd. = davon mit tatsächlich geändertem Wert
  ms oben  = Zeit inklusive allem, was die Meldung auslöst, ohne Doppelzählung verschachtelter Meldungen"""
import sys, os, re, csv, bisect, pickle, collections, datetime
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

args = sys.argv[1:]
def opt(n, d=None):
    if n in args: i = args.index(n); v = args[i + 1]; del args[i:i + 2]; return v
    return d
CLG, MH, TOP = opt('--clg'), opt('--mh'), int(opt('--top', 25))
hd = args[0]; wins_arg = [a for a in args[1:] if '=' in a]

# --- Daten ---
T, A, U = [], collections.defaultdict(list), collections.defaultdict(list)
for r in csv.reader(l for l in open(os.path.join(hd, 'ui.csv')) if not l.startswith('#')):
    t = int(r[1]) / 1000
    if r[0] == 'T': T.append((t, *map(int, r[2:8])))
    elif r[0] == 'A': A[int(r[2])].append((t, int(r[3]), int(r[4]), int(r[5]), int(r[6]), float(r[7]), float(r[8])))
    elif r[0] == 'U': U[int(r[2])].append((t, int(r[3]), int(r[4]), float(r[5]), float(r[6])))
KA, KU = {}, {}
for l in open(os.path.join(hd, 'ui-keys.txt'), encoding='utf-8', errors='replace'):
    p = l.rstrip('\n').split('\t')
    if p[0] == 'A': KA[int(p[1])] = dict(vt=p[2], cls=p[3], sym=p[4], prop=p[5], cal=p[6] if len(p) > 6 else '')
    elif p[0] == 'U': KU[int(p[1])] = dict(vt=p[2], cls=p[3], dp=p[4], prop=p[5])
def dm(n):
    if n.startswith('.?A'): return '::'.join(reversed([x for x in n[4:-2].split('@') if x]))
    if n.startswith('Noesis:'): return n.split('@')[0]
    return n
tmin, tmax = T[0][0] - 1, T[-1][0]
day = datetime.datetime.fromtimestamp(tmin).replace(hour=0, minute=0, second=0, microsecond=0)
hms = lambda u: datetime.datetime.fromtimestamp(u).strftime('%H:%M:%S')

# Bildzeitpunkte aus MangoHud (Basis Dateiname, sekundengenau; reicht für Fenster von Minuten)
fe = None
if MH:
    m = re.search(r'(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)-(\d\d)', os.path.basename(MH))
    mb = datetime.datetime(*map(int, m.groups())).timestamp()
    fe = [mb + float(r[15]) / 1e9 for r in list(csv.reader(open(MH)))[3:]]
def frames(a, z):
    if fe: return bisect.bisect_right(fe, z) - bisect.bisect_left(fe, a)
    return sum(x[1] for x in T if a < x[0] <= z)

# --- Fenster ---
wins = []
for w in wins_arg:
    n, r = w.split('='); a, z = r.split('-')
    ts = lambda h: day.replace(hour=int(h[:2]), minute=int(h[3:5])).timestamp() + float(h[6:])
    wins.append((n, ts(a), ts(z)))
if not wins and CLG:
    import clg
    b = clg.birth(CLG); segs = []; cur = None
    for t, tid, lvl, cat, msg in clg.records(CLG):
        x = msg if isinstance(msg, str) else msg.decode('latin1', 'replace')
        if 'Entering state TCombatShowGPFES' in x and cur is None: cur = b + t
        elif 'Leaving state TCombatShowGPFES' in x and cur is not None: segs.append((cur, b + t)); cur = None
    for k, (a, z) in enumerate(segs):
        if z > tmin and a < tmax: wins.append((f'Replay {k + 1} ({hms(a)}, {z - a:.0f} s)', a, z))
    if segs: wins.append(('außerhalb der Replays', None, segs))
if not wins: wins.append(('ganze Aufnahme', tmin, tmax))

# Index des Speicherabzugs: Funktion + Klasse zu einer AOW4-Adresse
IDX = (os.environ.get('AOP_DUMP') or os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'dump', 'AOW4-mem.bin')) + '.idx.pkl'
prim, fnl, vmeth = {}, [], {}
if os.path.exists(IDX):
    prim, fnl, vmeth, _vn, _c = pickle.load(open(IDX, 'rb'))
fs = [b_ for b_, e_ in fnl]
def aname(tok):
    if not tok.startswith('A+'): return tok
    r = int(tok[2:], 16); i = bisect.bisect_right(fs, r) - 1
    if i < 0 or r >= fnl[i][1]: return tok
    f = prim.get(fnl[i][0], fnl[i][0]); v = vmeth.get(f)
    lab = (dm(v[0].split('::vf')[0]) + '::vf' + v[0].split('::vf')[1]) if v else f'fn {0x140000000 + f:#x}'
    return f'{lab}+{r - f:#x}'

def inwin(t, a, z):
    if a is None: return not any(s - 1 <= t <= e + 1 for s, e in z)
    return a < t <= z + 1   # Zeilen gelten für die Sekunde VOR ihrem Zeitstempel

for name, a, z in wins:
    if a is None:
        dur = sum(1 for x in T if inwin(x[0], a, z)); nf = sum(x[1] for x in T if inwin(x[0], a, z)) if not fe else None
        if fe: nf = sum(1 for t in fe if inwin(t, a, z))
    else:
        dur = z - a; nf = frames(a, z)
    nf = nf or 1
    sa = collections.defaultdict(lambda: [0, 0, 0, 0, 0.0, 0.0])
    for k, rows in A.items():
        for t, c, n, u, ch, top, inc in rows:
            if inwin(t, a, z):
                s = sa[k]; s[0] += c; s[1] += n; s[2] += u; s[3] += ch; s[4] += top; s[5] += inc
    su = collections.defaultdict(lambda: [0, 0, 0.0, 0.0])
    for k, rows in U.items():
        for t, u, ch, top, inc in rows:
            if inwin(t, a, z):
                s = su[k]; s[0] += u; s[1] += ch; s[2] += top; s[3] += inc
    tt = [x for x in T if inwin(x[0], a, z)]
    tot = [sum(s[i] for s in sa.values()) for i in range(6)]
    top_u = sum(s[2] for s in su.values())
    pf = lambda v: v / nf
    print(f'\n=== {name}: {dur:.0f} s, {nf} Bilder ({nf / max(dur, 1):.1f} fps)'
          + (f', GCMViewer-Zähler {sum(x[1] for x in tt)}' if fe else ''))
    print(f'  Datenbindung gesamt {pf(tot[4] + top_u) / 1000:.2f} ms/Bild: {pf(tot[4]) / 1000:.2f} ms durch Meldungen des Spiels, '
          f'{pf(top_u) / 1000:.2f} ms andere Zielaktualisierungen (DataContext, Element-Bindungen ...)')
    print(f'  N0-Aufrufe {pf(tot[0]):.0f}/Bild, Meldungen {pf(tot[1]):.0f}/Bild (je Meldung {tot[0] / max(tot[1], 1):.1f} Bindungen geprüft), '
          f'Zielaktualisierungen {pf(tot[2]):.0f}/Bild, davon Wert geändert {100 * tot[3] / max(tot[2], 1):.0f} %')
    print(f'  N2 (DependencyProperty geändert-Meldungen, ganze UI) {pf(sum(x[2] for x in tt)):.0f}/Bild, davon geändert {100 * sum(x[3] for x in tt) / max(sum(x[2] for x in tt), 1):.0f} %; '
          f'N0 auf anderen Threads {sum(x[4] for x in tt)}, Tabelle voll {sum(x[5] for x in tt)}, zu tief {sum(x[6] for x in tt)}')
    # nach Klasse
    byc = collections.defaultdict(lambda: [0, 0, 0, 0, 0.0])
    for k, s in sa.items():
        c = dm(KA.get(k, {}).get('cls', f'#{k}')); b_ = byc[c]
        b_[0] += s[0]; b_[1] += s[1]; b_[2] += s[2]; b_[3] += s[3]; b_[4] += s[4]
    print(f'\n  Absender-Klassen (pro Bild)                          ms oben   Aufrufe  Meldungen  Ziel  geänd.')
    for c, s in sorted(byc.items(), key=lambda kv: -kv[1][4])[:TOP]:
        print(f'    {c[:50]:50s} {pf(s[4]) / 1000:7.3f} {pf(s[0]):9.0f} {pf(s[1]):9.1f} {pf(s[2]):6.1f} {100 * s[3] / max(s[2], 1):5.0f} %')
    print(f'\n  Klasse.Eigenschaft (pro Bild)                                 ms oben  ms inkl  Aufrufe  Meldungen  je Mld.  Ziel  geänd.')
    for k, s in sorted(sa.items(), key=lambda kv: -kv[1][4])[:TOP]:
        ka = KA.get(k, {}); lab = f'{dm(ka.get("cls", "?"))}.{ka.get("prop", "?")}'
        print(f'    {lab[:60]:60s} {pf(s[4]) / 1000:7.3f} {pf(s[5]) / 1000:7.3f} {pf(s[0]):8.0f} {pf(s[1]):9.1f} {s[0] / max(s[1], 1):7.1f} {pf(s[2]):6.1f} {100 * s[3] / max(s[2], 1):5.0f} %')
    print(f'\n  Meiste Aufrufe (Prüfaufwand ohne Treffer):')
    for k, s in sorted(sa.items(), key=lambda kv: -kv[1][0])[:10]:
        ka = KA.get(k, {}); lab = f'{dm(ka.get("cls", "?"))}.{ka.get("prop", "?")}'
        print(f'    {lab[:60]:60s} {pf(s[0]):8.0f} Aufrufe/Bild, {pf(s[1]):7.1f} Meldungen, Treffer {pf(s[2]):6.1f}')
    print(f'\n  Ziele (UI-Element.Eigenschaft, pro Bild)                       Ziel  geänd.  ms inkl')
    for k, s in sorted(su.items(), key=lambda kv: -kv[1][3])[:TOP]:
        ku = KU.get(k, {}); lab = f'{dm(ku.get("cls", "?"))}.{ku.get("prop", "?")}'
        print(f'    {lab[:60]:60s} {pf(s[0]):6.1f} {100 * s[1] / max(s[0], 1):5.0f} %  {pf(s[3]) / 1000:7.3f}')
    print(f'\n  Wer meldet (Aufrufketten der teuersten 8, erste Spielcode-Rahmen):')
    for k, s in sorted(sa.items(), key=lambda kv: -kv[1][4])[:8]:
        ka = KA.get(k, {}); lab = f'{dm(ka.get("cls", "?"))}.{ka.get("prop", "?")}'
        print(f'    {lab}')
        for smp in (ka.get('cal') or '').split(' | '):
            toks = [x for x in smp.split(',') if x]
            ai = [i for i, x in enumerate(toks) if x.startswith('A+')]
            if ai: print('       ' + ' <- '.join(aname(x) for x in toks[ai[0]:ai[0] + 4]))
