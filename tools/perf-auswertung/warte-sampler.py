#!/usr/bin/env python3
"""Off-CPU-Sampler für den AoW4-Hauptthread (16.12.2026, Kampf-Hänger Runde 52).
perf_event_paranoid=2 erlaubt keine sched_switch-Aufnahme. Deshalb wird alle 10 ms aus /proc gelesen:
Zustand (R/S/D) und aktueller Systemaufruf des Hauptthreads (bei Wine mit ntsync meist ioctl 0xc0284e82 = Warten),
dazu die CPU-Zeit (utime+stime) aller Threads, damit klar wird, wer rechnet, während der Hauptthread wartet.

Aufruf:   warte-sampler.py OUT.csv SEKUNDEN
Auswertung: warte-sampler.py --auswertung OUT.csv MANGOHUD.csv [--spitzen 100] [--von HH:MM:SS --bis HH:MM:SS]
"""
import os, sys, time, csv, glob, collections, datetime

TICK = os.sysconf('SC_CLK_TCK')


def spiel_pid():
    for p in os.listdir('/proc'):
        if not p.isdigit(): continue
        try:
            cl = open(f'/proc/{p}/cmdline', 'rb').read().split(b'\0')[0]
        except OSError: continue
        if cl.endswith(b'AOW4.exe'): return int(p)
    return None


def thread_cpu(pid):
    d = {}
    for t in glob.glob(f'/proc/{pid}/task/*'):
        try:
            s = open(t + '/stat').read()
            f = s[s.rindex(')') + 2:].split()
            d[int(os.path.basename(t))] = int(f[11]) + int(f[12])
        except (OSError, ValueError): pass
    return d


def namen(pid):
    n = {}
    for t in glob.glob(f'/proc/{pid}/task/*'):
        try: n[int(os.path.basename(t))] = open(t + '/comm').read().strip()
        except OSError: pass
    return n


def ntsync_args(pid, zeiger):
    """struct ntsync_wait_args {u64 timeout; u64 objs; u32 count, index, flags, owner, alert, pad} aus dem Spielspeicher.
    Rückgabe: (Restzeit bis Timeout in ms oder -1 für unendlich, Objekt-fds als 'a/b/c', flags)."""
    import struct
    try:
        with open(f'/proc/{pid}/mem', 'rb') as m:
            m.seek(int(zeiger, 16)); to, objs, cnt, idx, fl, own, al, _ = struct.unpack('<QQIIIIII', m.read(40))
            if not 0 < cnt <= 64: return ('?', '', fl)
            m.seek(objs); fds = struct.unpack(f'<{cnt}I', m.read(4 * cnt))
    except (OSError, ValueError, struct.error): return ('?', '', 0)
    if to == 0xffffffffffffffff: rest = -1
    else:
        jetzt = time.clock_gettime_ns(time.CLOCK_REALTIME if fl & 1 else time.CLOCK_MONOTONIC)
        rest = (to - jetzt) / 1e6
    return (f'{rest:.0f}' if rest != -1 else '-1', '/'.join(map(str, fds)), fl)


def aufnahme(out, dauer):
    pid = spiel_pid()
    if not pid: sys.exit('AOW4.exe läuft nicht')
    nm = namen(pid)
    w = csv.writer(open(out, 'w', newline=''))
    w.writerow(['t', 'zustand', 'syscall', 'arg0', 'arg1', 'majflt', 'aktiv', 'read_bytes', 'rchar', 'ns_rest_ms', 'ns_fds'])   # aktiv: TID:ticks seit letzter Zeile (nur > 0)
    letzt = thread_cpu(pid); tl = time.time(); ende = tl + dauer; n = 0
    neben = [k for k, v in nm.items() if k != pid and not v.startswith(('TaskThread', 'vkd3d', '[vk', 'cuda', 'mangohud'))]
    wn = csv.writer(open(out + '.neben', 'w', newline=''))   # t, dann je Thread „TID:Zustand:Syscall“
    lb = {}
    while time.time() < ende:
        t = time.time()
        try:
            s = open(f'/proc/{pid}/task/{pid}/stat').read(); f = s[s.rindex(')') + 2:].split()
            sc = open(f'/proc/{pid}/task/{pid}/syscall').read().split()
        except OSError: break
        zeile = [f'{t:.3f}', f[0], sc[0] if sc else '', sc[1] if len(sc) > 1 else '', sc[2] if len(sc) > 2 else '', f[9]]
        ns = ntsync_args(pid, sc[3]) if len(sc) > 3 and sc[0] == '16' and sc[2] in ('0xc0284e82', '0xc0284e83') else None
        if n % 10 == 0:   # Thread-CPU nur alle 100 ms (glob über ~150 Threads kostet)
            jetzt = thread_cpu(pid)
            akt = ' '.join(f'{k}:{v - letzt.get(k, 0)}' for k, v in jetzt.items() if v - letzt.get(k, 0) > 0)
            letzt = jetzt; zeile.append(akt)
            try:
                io = dict(z.split(': ') for z in open(f'/proc/{pid}/io').read().split('\n') if ': ' in z)
                zeile += [io['read_bytes'], io['rchar']]
            except OSError: zeile += ['', '']
        else: zeile += ['', '', '']
        if ns: zeile += [ns[0], ns[1]]
        w.writerow(zeile); n += 1
        nz = [f'{t:.3f}']
        for k in neben:
            try:
                st = open(f'/proc/{pid}/task/{k}/stat').read(); z = st[st.rindex(')') + 2]
                sc = open(f'/proc/{pid}/task/{k}/syscall').read().split()[0]
                if n % 10 == 1:
                    rb = int(open(f'/proc/{pid}/task/{k}/io').read().split('read_bytes: ')[1].split()[0])
                    d = rb - lb.get(k, rb); lb[k] = rb
                    nz.append(f'{k}:{z}:{sc}:{d}')
                elif z != 'S' or sc not in ('202', '16', '270', '7', '232'):
                    nz.append(f'{k}:{z}:{sc}')
            except (OSError, IndexError): pass
        wn.writerow(nz)
        time.sleep(max(0, 0.01 - (time.time() - t)))
    with open(out + '.threads', 'w') as g:
        for k, v in sorted({**nm, **namen(pid)}.items()): g.write(f'{k} {v}\n')
    print(f'{n} Proben -> {out}')


def auswertung(out, mh, spitzen, von, bis):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from mhzeit import csv_start
    tag = datetime.date(2026, 12, 16)
    ts = lambda s: datetime.datetime.combine(tag, datetime.time.fromisoformat(s)).timestamp() if s else None
    von, bis = ts(von), ts(bis)
    s0 = csv_start(mh); bilder = []
    for r in list(csv.reader(open(mh)))[3:]:
        try: ft, el = float(r[1]), int(r[-1]) / 1e9
        except (ValueError, IndexError): continue
        t = s0 + el
        if (von is None or t >= von) and (bis is None or t <= bis): bilder.append((t - ft / 1000, t, ft))
    nm = {}
    if os.path.exists(out + '.threads'):
        for z in open(out + '.threads'):
            a = z.split(None, 1); nm[int(a[0])] = a[1].strip() if len(a) > 1 else '?'
    rows = list(csv.reader(open(out)))[1:]
    rows = [(float(r[0]), r[1], r[2], r[3], r[4], int(r[5]), r[6] if len(r) > 6 else '') for r in rows]
    for name, auswahl in (('lange Bilder', [b for b in bilder if b[2] >= spitzen]), ('normale Bilder', [b for b in bilder if b[2] < spitzen])):
        zust = collections.Counter(); threads = collections.Counter(); n = 0; mf = 0
        i = 0
        for a, e, ft in auswahl:
            prob = [r for r in rows if a <= r[0] <= e]
            for r in prob:
                art = 'R (rechnet)' if r[1] == 'R' else f'{r[1]} syscall {r[2]} {r[3]} {r[4]}'
                zust[art] += 1; n += 1
                for x in r[6].split():
                    tid, v = x.split(':'); threads[int(tid)] += int(v)
            if len(prob) > 1: mf += prob[-1][5] - prob[0][5]
        if not n: print(name, ': keine Proben'); continue
        dauer = sum(b[2] for b in auswahl) / 1000
        print(f'=== {name}: {len(auswahl)} Bilder, {dauer:.1f} s, {n} Proben, Major Faults Hauptthread {mf}')
        for k, v in zust.most_common(8): print(f'   {100 * v / n:5.1f} %  {k}')
        print('   CPU-Zeit je Thread (in diesen Bildern, s / Anteil an der Bildzeit):')
        for tid, v in threads.most_common(12):
            print(f'   {v / TICK:6.2f} s  {100 * v / TICK / dauer:5.1f} %  {tid} {nm.get(tid, "?")}')


if __name__ == '__main__':
    a = sys.argv[1:]
    if a and a[0] == '--auswertung':
        opt = lambda k, d=None: a[a.index(k) + 1] if k in a else d
        auswertung(a[1], a[2], float(opt('--spitzen', 100)), opt('--von'), opt('--bis'))
    else:
        aufnahme(a[0], float(a[1]))
