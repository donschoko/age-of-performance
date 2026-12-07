#!/usr/bin/env python3
"""Automatischer Schwenk-Ablauf für AoW4-Messungen (Plan 1b.2), angelegt 23.11.2026.
Ablauf: perf-Aufnahme starten -> Spielfenster fokussieren -> Shift+F2 (MangoHud an) -> 20 s still ->
WASD links/rechts/runter/hoch je 15 s, zweimal (Pfeiltasten bewegen die AoW4-Kamera NICHT) -> Shift+F2 (MangoHud aus) -> Terminal wieder nach vorn.
Eingaben über ein virtuelles uinput-Gerät (python3-evdev, /dev/uinput per ACL beschreibbar).
Aufruf: schwenk-auto.py [--an-ms 30] [--phase 15] [--runden 2] [--still 20] [--ohne-perf]
  --an-ms: wie lange die Taste pro 250-ms-Takt gedrückt ist. Kalibriert 23.11. (MapScrollSpeed 0.5): 30 ms ergibt
           ~30 % Bildbreite in 4 s, also ~1 Bildbreite pro 15-s-Phase. Dauerdruck ist viel zu schnell (1,5 s > 1 Bildbreite).
  Reihenfolge links->rechts und runter->hoch, damit die Kamera zum Start zurückkehrt (Benchmark-Save startet am Nordrand)."""
import argparse, os, subprocess, sys, time
from evdev import UInput, ecodes as e

ap = argparse.ArgumentParser()
ap.add_argument('--an-ms', type=float, default=30)
ap.add_argument('--phase', type=float, default=15)
ap.add_argument('--runden', type=int, default=2)
ap.add_argument('--still', type=float, default=20)
ap.add_argument('--ohne-perf', action='store_true')
a = ap.parse_args()
D = os.path.dirname(os.path.abspath(__file__))

def log(m): print(time.strftime('%H:%M:%S'), m, flush=True)

def kwin_activate(js_match):
    """Fenster per KWin-Skript aktivieren. js_match: JS-Ausdruck über w."""
    js = ("for (const w of workspace.windowList()) { if (%s) { w.minimized = false; workspace.activeWindow = w; break; } }" % js_match)
    # Nicht nach /tmp schreiben: KWin sieht das /tmp der Claude-Sandbox nicht (23.11. so gescheitert)
    p = os.path.join(D, '.kwin-fokus.js')
    with open(p, 'w') as f: f.write(js)
    q = lambda *x: subprocess.run(['qdbus-qt6', 'org.kde.KWin', *x], capture_output=True, text=True).stdout.strip()
    q('/Scripting', 'org.kde.kwin.Scripting.unloadScript', 'schwenk-fokus')
    sid = q('/Scripting', 'org.kde.kwin.Scripting.loadScript', p, 'schwenk-fokus')
    q(f'/Scripting/Script{sid}', 'org.kde.kwin.Script.run')
    time.sleep(0.5)
    q('/Scripting', 'org.kde.kwin.Scripting.unloadScript', 'schwenk-fokus')
    os.unlink(p)

def terminal_pid():
    p = os.getpid()
    while p > 1:
        comm = open(f'/proc/{p}/comm').read().strip()
        if comm in ('konsole', 'yakuake', 'kitty', 'alacritty', 'foot', 'wezterm-gui'): return p
        p = int(open(f'/proc/{p}/stat').read().rsplit(')', 1)[1].split()[1])
    return None

game = subprocess.run(['pgrep', '-f', r'^AOW4\.exe( |$)'], capture_output=True, text=True).stdout.split()
if not game: sys.exit('AOW4.exe läuft nicht')
term = terminal_pid()
dauer = 15 + a.still + 4 * a.phase * a.runden + 10

ui = UInput({e.EV_KEY: [e.KEY_LEFTSHIFT, e.KEY_F2, e.KEY_A, e.KEY_D, e.KEY_W, e.KEY_S]}, name='aow4-schwenk-auto')
time.sleep(1.0)  # Compositor das neue Gerät erkennen lassen

def key(code, down):
    ui.write(e.EV_KEY, code, 1 if down else 0); ui.syn()

MH = f'{D}/messungen/mangohud'
def shift_f2():
    key(e.KEY_LEFTSHIFT, 1); time.sleep(0.1); key(e.KEY_F2, 1); time.sleep(0.3)
    key(e.KEY_F2, 0); time.sleep(0.1); key(e.KEY_LEFTSHIFT, 0)

def mh_logging():
    """MangoHud schreibt die CSV laufend: Aufzeichnung läuft, wenn die neueste CSV in den letzten 2 s wuchs."""
    fs = [os.path.join(MH, f) for f in os.listdir(MH) if f.endswith('.csv') and not f.endswith('_summary.csv')]
    if not fs: return False
    f = max(fs, key=os.path.getmtime); s1 = os.path.getsize(f); time.sleep(2.0)
    return os.path.getsize(f) > s1 or time.time() - os.path.getmtime(f) < 1.0

def mh_set(on):
    """Aufzeichnung gezielt an- bzw. ausschalten, mit Kontrolle (23.11.: erster Tastendruck ging manchmal verloren)."""
    for versuch in range(4):
        if mh_logging() == on: return True
        shift_f2(); time.sleep(0.5)
    return mh_logging() == on

def pan(code, secs):
    end = time.monotonic() + secs; on = a.an_ms / 1000
    try:
        while time.monotonic() < end:
            key(code, 1); time.sleep(on); key(code, 0); time.sleep(max(0.0, 0.25 - on))
    finally:
        key(code, 0)

def active_is_game():
    out = subprocess.run(['xprop', '-root', '_NET_ACTIVE_WINDOW'], capture_output=True, text=True).stdout.split()[-1]
    cls = subprocess.run(['xprop', '-id', out, 'WM_CLASS'], capture_output=True, text=True).stdout
    return '1669000' in cls

perf = None
try:
    if not a.ohne_perf:
        perf = subprocess.Popen([f'{D}/perf-aufnahme.sh', str(int(dauer))], stdout=open(f'{D}/messungen/perf-auto.log', 'w'),
                                stderr=subprocess.STDOUT)
        log(f'perf-Aufnahme gestartet ({int(dauer)} s)')
    # nur das normale Spielfenster (Wine hat weitere unsichtbare Fenster mit derselben PID)
    for versuch in range(3):
        kwin_activate("w.normalWindow && String(w.resourceClass).indexOf('1669000') >= 0")
        time.sleep(1.0)
        if active_is_game(): break
    else:
        sys.exit('Spielfenster ließ sich nicht aktivieren')
    log('Spielfenster aktiv')
    # NIE per Shift+F2 stoppen: MangoHud 0.8.3~rc1 bricht nach dem Stopp gelegentlich mit einer ImGui-Assertion ab und reißt
    # das Spiel mit (23.11. 11:47:52 und 12:39:14, Journal: imgui.cpp:10783 ItemAdd "Cannot have an empty ID"). Die CSV wird
    # laufend geschrieben, eine laufende Aufzeichnung reicht also über mehrere Läufe. Auswertung über die Startzeit unten.
    if not mh_set(True): sys.exit('MangoHud-Aufzeichnung ließ sich nicht starten')
    csvs = [f for f in os.listdir(MH) if f.endswith('.csv') and not f.endswith('_summary.csv')]
    log('MangoHud-Aufzeichnung läuft: ' + max(csvs, key=lambda f: os.path.getmtime(os.path.join(MH, f))))
    log(f'{a.still:.0f} s still, Stillphase ab {time.strftime("%H:%M:%S")}.{int(time.time() * 1000) % 1000:03d}'); time.sleep(a.still)
    for r in range(a.runden):
        for name, code in (('links', e.KEY_A), ('rechts', e.KEY_D), ('runter', e.KEY_S), ('hoch', e.KEY_W)):
            log(f'Runde {r + 1}: {a.phase:.0f} s {name} ({a.an_ms:.0f}/250 ms)'); pan(code, a.phase)
    log('Ende Schwenken (MangoHud zeichnet weiter auf, Stopp erst beim Beenden des Spiels)')
finally:
    for c in (e.KEY_A, e.KEY_D, e.KEY_W, e.KEY_S, e.KEY_F2, e.KEY_LEFTSHIFT): key(c, 0)
    ui.close()
    if term: kwin_activate(f"w.normalWindow && w.pid == {term}")
    if perf: perf.wait(); log('perf fertig')
    log('Ablauf beendet')
