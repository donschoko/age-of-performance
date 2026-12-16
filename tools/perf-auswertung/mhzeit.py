"""Genauer Startzeitpunkt einer MangoHud-CSV (16.12.2026).
Der Dateiname hat nur Sekunden; die Erstellungszeit der Datei (stat %w, ns) stimmt mit dem Beginn von Spalte elapsed überein
(geprüft 16.12.: Erstellung + letztes elapsed = Änderungszeit auf ms)."""
import os, re, subprocess, datetime

def csv_start(f):
    r = subprocess.run(['stat', '-c', '%w', f], capture_output=True, text=True).stdout.strip()
    m = re.match(r'(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\.(\d+) ([+-]\d{4})', r)
    if m:
        t = datetime.datetime.strptime(m[1] + ' ' + m[3], '%Y-%m-%d %H:%M:%S %z').timestamp()
        return t + int(m[2]) / 10 ** len(m[2])
    d = re.search(r'(\d{4})-(\d\d)-(\d\d)_(\d\d)-(\d\d)-(\d\d)', os.path.basename(f))
    return datetime.datetime(*map(int, d.groups())).timestamp()
