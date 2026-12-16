#!/usr/bin/env python3
"""Spielstart vermessen (16.12.2026, Frage „schneller laden?“): wartet auf AOW4.exe und schreibt alle 0,5 s pro
Thread CPU-Zeit (utime+stime) und Zustand, dazu Lese-/Schreib-Bytes und Seitenfehler des Prozesses.
Aufruf: start-sampler.py AUSGABE.csv [SEKUNDEN=110]
Auswertung: start-sampler.py --auswertung AUSGABE.csv [--von S --bis S]  -> CPU je Thread(gruppe) im Zeitraum,
Zustände des Hauptthreads, gelesene MB. Zeit 0 = Prozessstart von AOW4.exe (aus /proc/PID/stat starttime)."""
import os, sys, time, re, collections

HZ = os.sysconf('SC_CLK_TCK')

def finde():
    for p in os.listdir('/proc'):
        if p.isdigit():
            try:
                c = open(f'/proc/{p}/cmdline', 'rb').read().split(b'\0')[0]
                if re.search(rb'(^|[\\/])AOW4\.exe$', c): return int(p)
            except OSError: pass

def boot_zeit():
    for z in open('/proc/stat'):
        if z.startswith('btime'): return int(z.split()[1])

def stat(pfad):
    s = open(pfad).read(); r = s.rindex(')')
    name = s[s.index('(') + 1:r]; f = s[r + 2:].split()
    return name, f[0], int(f[11]) + int(f[12]), int(f[19]), int(f[7]), int(f[9])   # Zustand, CPU, Start, minflt, majflt

def aufnahme(aus, dauer):
    pid = None
    while pid is None: pid = finde(); time.sleep(0.1)
    st0 = int(open(f'/proc/{pid}/stat').read().rsplit(')', 1)[1].split()[19]) / HZ + boot_zeit()
    print(f'AOW4.exe PID {pid}, gestartet {time.strftime("%H:%M:%S", time.localtime(st0))}', flush=True)
    with open(aus, 'w') as o:
        o.write('t,tid,name,zustand,cpu_ticks,minflt,majflt,read_bytes,write_bytes\n')
        ende = time.time() + dauer
        while time.time() < ende:
            t = time.time() - st0
            try:
                io = dict(z.split(': ') for z in open(f'/proc/{pid}/io').read().splitlines())
                rb, wb = int(io['read_bytes']), int(io['write_bytes'])
            except OSError: break
            for tid in os.listdir(f'/proc/{pid}/task'):
                try: name, zu, cpu, _, minf, majf = stat(f'/proc/{pid}/task/{tid}/stat')
                except (OSError, ValueError): continue
                o.write(f'{t:.2f},{tid},{name.replace(",", ";")},{zu},{cpu},{minf},{majf},{rb},{wb}\n')
            o.flush(); time.sleep(0.5)
    print('fertig', aus)

def auswertung(f, von, bis):
    import csv
    R = list(csv.DictReader(open(f)))
    for r in R: r['t'] = float(r['t'])
    ts = sorted({r['t'] for r in R}); a = min((t for t in ts if t >= von), default=ts[0]); b = max(t for t in ts if t <= bis)
    A = {r['tid']: r for r in R if r['t'] == a}; B = {r['tid']: r for r in R if r['t'] == b}
    haupt = min(B, key=int)                                  # erster Thread = Hauptthread (Wine: TID = PID)
    cpu = collections.Counter(); n = collections.Counter()
    for tid, r in B.items():
        d = (int(r['cpu_ticks']) - int(A[tid]['cpu_ticks'])) / HZ if tid in A else int(r['cpu_ticks']) / HZ
        g = 'HAUPTTHREAD' if tid == haupt else r['name']; cpu[g] += d; n[g] += 1
    dauer = b - a
    print(f'{f}: {a:.1f}–{b:.1f} s ({dauer:.1f} s), {len(B)} Threads; CPU-Sekunden je Gruppe (Anteil eines Kerns):')
    for g, c in cpu.most_common(15): print(f'  {c:6.1f} s  {c / dauer * 100:5.0f} %  {n[g]:3d}×  {g}')
    print(f'  Summe {sum(cpu.values()):.1f} s = {sum(cpu.values()) / dauer:.1f} Kerne')
    zu = collections.Counter(r['zustand'] for r in R if r['tid'] == haupt and a <= r['t'] <= b)
    print('  Hauptthread-Zustände:', dict(zu))
    rd = (int(B[haupt]['read_bytes']) - int(A[haupt]['read_bytes'])) / 2**20
    mj = sum(int(B[t]['majflt']) - int(A[t]['majflt']) for t in B if t in A)
    print(f'  gelesen {rd:.0f} MB ({rd / dauer:.0f} MB/s), harte Seitenfehler {mj}')

if __name__ == '__main__':
    a = sys.argv[1:]
    if a and a[0] == '--auswertung':
        von = float(a[a.index('--von') + 1]) if '--von' in a else 0; bis = float(a[a.index('--bis') + 1]) if '--bis' in a else 1e9
        auswertung(a[1], von, bis)
    elif a: aufnahme(a[0], float(a[1]) if len(a) > 1 else 110)
    else: sys.exit(__doc__)
