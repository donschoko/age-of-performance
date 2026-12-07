#!/usr/bin/env python3
"""Holt das Konsole-Fenster dieser Claude-Sitzung nach vorn (nach einer Messung), angelegt 05.12.2026.
Aufruf: terminal-vorne.py [PID von konsole; Standard: Elternkette absuchen]"""
import os, sys, subprocess, time
D = os.path.dirname(os.path.abspath(__file__))
def konsole_pid():
    p = os.getpid()
    while p > 1:
        p = int(open(f'/proc/{p}/stat').read().rsplit(')', 1)[1].split()[1])
        if open(f'/proc/{p}/comm').read().strip() == 'konsole': return p
pid = int(sys.argv[1]) if len(sys.argv) > 1 else konsole_pid()
if not pid: sys.exit('kein konsole in der Elternkette')
js = "for (const w of workspace.windowList()) { if (w.pid == %d && w.normalWindow) { w.minimized = false; workspace.activeWindow = w; break; } }" % pid
p = os.path.join(D, '.kwin-terminal.js')   # nicht /tmp: für KWin unsichtbar
open(p, 'w').write(js)
q = lambda *x: subprocess.run(['qdbus-qt6', 'org.kde.KWin', *x], capture_output=True, text=True).stdout.strip()
q('/Scripting', 'org.kde.kwin.Scripting.unloadScript', 'terminal-vorne')
sid = q('/Scripting', 'org.kde.kwin.Scripting.loadScript', p, 'terminal-vorne')
q(f'/Scripting/Script{sid}', 'org.kde.kwin.Script.run'); time.sleep(0.5)
q('/Scripting', 'org.kde.kwin.Scripting.unloadScript', 'terminal-vorne'); os.unlink(p)
print(f'Konsole (PID {pid}) nach vorn geholt')
