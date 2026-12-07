#!/usr/bin/env python3
"""Messung eines Kampfes bzw. Kampf-Replays (Plan 1c.2), angelegt 23.11.2026.
Ablauf: perf-Aufnahme starten (höchstens --max s) -> Spielfenster fokussieren -> MangoHud-Aufzeichnung an (mit Kontrolle) ->
warten, bis die Stopp-Datei .kampf-stopp im Projektordner auftaucht, das Spiel endet oder --max abläuft -> perf sauber beenden.
Der Spieler spielt in der Zwischenzeit; das Fenster bleibt beim Spiel. MangoHud wird NIE per Shift+F2 gestoppt (Absturzgefahr,
siehe schwenk-auto.py). Stoppen: touch <tools>/.kampf-stopp
Aufruf: kampf-messung.py [--max 1200] [--stapel NAME]
  --stapel NAME: statt perf-aufnahme.sh die Aufnahme mit Stack-Kopie (stapel-aufnahme.sh, nur Hauptthread, für baum.py)"""
import argparse, os, signal, subprocess, sys, time
from evdev import UInput, ecodes as e

ap = argparse.ArgumentParser()
ap.add_argument('--max', type=int, default=1200)
ap.add_argument('--stapel', metavar='NAME')
a = ap.parse_args()
D = os.path.dirname(os.path.abspath(__file__))
STOPP = os.path.join(D, '.kampf-stopp')
MH = f'{D}/messungen/mangohud'

def log(m): print(time.strftime('%H:%M:%S') + f'.{int(time.time() * 1000) % 1000:03d}', m, flush=True)

def kwin_activate(js_match):
    js = ("for (const w of workspace.windowList()) { if (%s) { w.minimized = false; workspace.activeWindow = w; break; } }" % js_match)
    p = os.path.join(D, '.kwin-fokus.js')  # nicht /tmp: für KWin unsichtbar
    with open(p, 'w') as f: f.write(js)
    q = lambda *x: subprocess.run(['qdbus-qt6', 'org.kde.KWin', *x], capture_output=True, text=True).stdout.strip()
    q('/Scripting', 'org.kde.kwin.Scripting.unloadScript', 'kampf-fokus')
    sid = q('/Scripting', 'org.kde.kwin.Scripting.loadScript', p, 'kampf-fokus')
    q(f'/Scripting/Script{sid}', 'org.kde.kwin.Script.run')
    time.sleep(0.5)
    q('/Scripting', 'org.kde.kwin.Scripting.unloadScript', 'kampf-fokus')
    os.unlink(p)

def active_is_game():
    out = subprocess.run(['xprop', '-root', '_NET_ACTIVE_WINDOW'], capture_output=True, text=True).stdout.split()[-1]
    return '1669000' in subprocess.run(['xprop', '-id', out, 'WM_CLASS'], capture_output=True, text=True).stdout

def game_pid():
    p = subprocess.run(['pgrep', '-f', r'^AOW4\.exe( |$)'], capture_output=True, text=True).stdout.split()
    return int(p[0]) if p else None

if not game_pid(): sys.exit('AOW4.exe läuft nicht')
if os.path.exists(STOPP): os.unlink(STOPP)

ui = UInput({e.EV_KEY: [e.KEY_LEFTSHIFT, e.KEY_F2]}, name='aow4-kampf-messung')
time.sleep(1.0)
def key(code, down): ui.write(e.EV_KEY, code, 1 if down else 0); ui.syn()
def shift_f2():
    key(e.KEY_LEFTSHIFT, 1); time.sleep(0.1); key(e.KEY_F2, 1); time.sleep(0.3); key(e.KEY_F2, 0); time.sleep(0.1); key(e.KEY_LEFTSHIFT, 0)
def mh_logging():
    fs = [os.path.join(MH, f) for f in os.listdir(MH) if f.endswith('.csv') and not f.endswith('_summary.csv')]
    if not fs: return False
    f = max(fs, key=os.path.getmtime); s1 = os.path.getsize(f); time.sleep(2.0)
    return os.path.getsize(f) > s1 or time.time() - os.path.getmtime(f) < 1.0

# perf in eigener Prozessgruppe, damit sich perf und pan-monitor.sh am Ende gezielt beenden lassen
cmd = [f'{D}/stapel-aufnahme.sh', str(a.max), a.stapel] if a.stapel else [f'{D}/perf-aufnahme.sh', str(a.max)]
perf = subprocess.Popen(cmd, stdout=open(f'{D}/messungen/perf-kampf.log', 'w'),
                        stderr=subprocess.STDOUT, start_new_session=True)
log(f'perf-Aufnahme gestartet (höchstens {a.max} s)')
try:
    for versuch in range(3):
        kwin_activate("w.normalWindow && String(w.resourceClass).indexOf('1669000') >= 0")
        time.sleep(1.0)
        if active_is_game(): break
    else:
        sys.exit('Spielfenster ließ sich nicht aktivieren')
    log('Spielfenster aktiv')
    for versuch in range(4):
        if mh_logging(): break
        shift_f2(); time.sleep(0.5)
    else:
        if not mh_logging(): sys.exit('MangoHud-Aufzeichnung ließ sich nicht starten')
    csvs = [f for f in os.listdir(MH) if f.endswith('.csv') and not f.endswith('_summary.csv')]
    log('MangoHud-Aufzeichnung läuft: ' + max(csvs, key=lambda f: os.path.getmtime(os.path.join(MH, f))))
    log('Messung läuft, Kampf kann beginnen')
    grund = 'Höchstdauer erreicht'
    while perf.poll() is None:
        if os.path.exists(STOPP): grund = 'Stopp-Datei'; break
        if not game_pid(): grund = 'Spiel beendet'; break
        time.sleep(0.5)
    log(f'Ende der Messung ({grund})')
finally:
    for c in (e.KEY_F2, e.KEY_LEFTSHIFT): key(c, 0)
    ui.close()
    if perf.poll() is None:
        # perf record per SIGINT beenden: schreibt die Daten fertig und beendet sein sleep selbst
        pp = subprocess.run(['pgrep', '-g', str(perf.pid), '-x', 'perf'], capture_output=True, text=True).stdout.split()
        for p in pp: os.kill(int(p), signal.SIGINT)
        for _ in range(120):
            if not subprocess.run(['pgrep', '-g', str(perf.pid), '-x', 'perf'], capture_output=True).stdout: break
            time.sleep(0.5)
        try: os.killpg(perf.pid, signal.SIGTERM)  # pan-monitor.sh und Rest
        except ProcessLookupError: pass
        perf.wait()
    if os.path.exists(STOPP): os.unlink(STOPP)
    log('perf fertig, Ablauf beendet')
