#!/usr/bin/env python3
"""Wertet AoW4-.clg-Logs aus: Haenger (ProcessFrame), Zugnummer, Speicher, interne Timings.

Aufruf: clg-haenger.py [LOG ...]   (ohne Argument: alle Logs im Proton-Prefix)
Schreibt messungen/haenger-alle.csv und messungen/speicher-alle.csv, Zusammenfassung auf stdout.
"""
import sys, os, re, csv, glob, datetime, statistics as st
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import clg

LOGDIR = os.path.expanduser('~/.local/share/Steam/steamapps/compatdata/1669000/pfx/drive_c/users/steamuser/'
                            'Documents/Paradox Interactive/Age of Wonders 4/Logs')
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'messungen')

RE_HANG = re.compile(r'ProcessFrame\(\) not called for ([0-9.]+) seconds')
RE_PT = re.compile(r'"playthrough_id"\s*:\s*"([0-9a-f-]+)"')
RE_TURN = re.compile(r'"playthrough_turn"\s*:\s*(-?\d+)')
RE_WS = re.compile(r'WorkingSetSize : ([0-9.]+) MiB - Quota.*PagefileUsage : ([0-9.]+) MiB - Peak')
RE_MI = re.compile(r'\[MIMALLOC\] Reserved: ([0-9.]+) MiB, Committed: ([0-9.]+) MiB')
RE_TOOK = re.compile(r'^(\S+) took ([0-9.]+) ms')
LOAD_HINT = re.compile(r'Loading tactical map|StorageLoadBlob|LoadEnter|Lords loaded|Loading strategic|DoLoad')


def analyse(path):
    t0 = clg.birth(path)
    turn = None
    pt = None
    ws = pf = mires = micom = None
    hangs, mem, took = [], [], []
    ctx = []            # letzte Meldungen (fuer Ausloeser)
    last_load = -1e9
    for t, tid, lvl, cat, msg in clg.records(path):
        if cat == '__TELEMETRY__':
            m = RE_PT.search(msg)
            if m and m.group(1) != pt:
                pt, turn = m.group(1), None
            m = RE_TURN.search(msg)
            if m:
                turn = int(m.group(1))
            continue
        if LOAD_HINT.search(msg):
            last_load = t
        if cat == 'Tech/Memory':
            m = RE_WS.search(msg)
            if m:
                ws, pf = float(m.group(1)), float(m.group(2))
            m = RE_MI.search(msg)
            if m:
                mires, micom = float(m.group(1)), float(m.group(2))
                mem.append((t, turn, ws, pf, mires, micom, pt))
            continue
        if cat == 'Tech/Timing':
            m = RE_HANG.search(msg)
            if m:
                d = float(m.group(1))
                # Ausloeser: letzte UI-/Gameplay-Meldung des Hauptthreads vor Beginn des Haengers
                start = t - d
                trig = ''
                for ct, ccat, cmsg in reversed(ctx):
                    if ct <= start + 0.05 and ccat not in ('Tech/Timing', 'CRC', 'Content/Localization'):
                        trig = (ccat + ': ' + cmsg)[:110]
                        break
                hangs.append(dict(t=t, d=d, turn=turn, pt=pt, ws=ws, pf=pf, mires=mires, micom=micom,
                                  load=(t - last_load) < d + 2.0, trig=trig))
                continue
            m = RE_TOOK.match(msg)
            if m:
                took.append((t, m.group(1), float(m.group(2)), turn))
        ctx.append((t, cat, msg))
        if len(ctx) > 400:
            del ctx[:200]
    return t0, hangs, mem, took


def q(vals, p):
    if not vals:
        return float('nan')
    v = sorted(vals)
    return v[min(len(v) - 1, int(p * (len(v) - 1) + 0.5))]


def main():
    paths = sys.argv[1:] or sorted(glob.glob(os.path.join(LOGDIR, 'Game*.clg')))
    os.makedirs(OUT, exist_ok=True)
    hw = csv.writer(open(os.path.join(OUT, 'haenger-alle.csv'), 'w', newline=''))
    hw.writerow(['sitzung', 'partie', 'uhrzeit', 'uptime_s', 'dauer_s', 'zug', 'laden', 'workingset_mib', 'pagefile_mib',
                 'mimalloc_reserved_mib', 'mimalloc_committed_mib', 'ausloeser'])
    mw = csv.writer(open(os.path.join(OUT, 'speicher-alle.csv'), 'w', newline=''))
    mw.writerow(['sitzung', 'uptime_s', 'zug', 'workingset_mib', 'pagefile_mib', 'mimalloc_reserved_mib',
                 'mimalloc_committed_mib', 'partie'])
    alle = []
    print('%-18s %-16s %6s %5s %6s %6s %5s %5s %5s %9s %s' % ('Sitzung', 'Start', 'Dauer', 'Zug', 'Haeng', 'Summe',
          'Med', 'p95', 'Max', 'Laden(n)', 'Haenger/h im Spiel'))
    for p in paths:
        name = os.path.basename(p)
        t0, hangs, mem, took = analyse(p)
        for h in hangs:
            hw.writerow([name, (h['pt'] or '')[:8], datetime.datetime.fromtimestamp(t0 + h['t']).strftime('%Y-%m-%d %H:%M:%S'),
                         '%.1f' % h['t'], h['d'], h['turn'], int(h['load']), h['ws'], h['pf'], h['mires'], h['micom'],
                         h['trig']])
        for m in mem:
            mw.writerow([name, '%.1f' % m[0]] + list(m[1:6]) + [(m[6] or '')[:8]])
        dur = max([h['t'] for h in hangs] + [m[0] for m in mem] + [0])
        spiel = [h for h in hangs if not h['load'] and h['d'] < 10]
        ds = [h['d'] for h in spiel]
        turns = [h['turn'] for h in hangs if h['turn'] is not None]
        zug = '%s-%s' % (min(turns), max(turns)) if turns else '-'
        # Spielzeit = Zeit ab dem ersten Zug-Eintrag
        tfirst = min([h['t'] for h in hangs if h['turn'] is not None] or [dur])
        ph = len(spiel) / max((dur - tfirst) / 3600, 1e-9) if turns else float('nan')
        print('%-18s %-16s %5.0fm %5s %6d %5.0fs %5.2f %5.2f %5.1f %9d %6.0f' % (
            name, datetime.datetime.fromtimestamp(t0).strftime('%d.%m. %H:%M'), dur / 60, zug, len(spiel), sum(ds),
            q(ds, .5), q(ds, .95), max(ds or [0]), len(hangs) - len(spiel), ph))
        alle.append((name, t0, dur, hangs, mem, took))
    return alle


if __name__ == '__main__':
    main()
