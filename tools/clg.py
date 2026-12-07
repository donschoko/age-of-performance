#!/usr/bin/env python3
"""Parser fuer AoW4-.clg-Logs. Satz: b'MSG ' u32 len, u64 t_us, u64 tid, u32 level, u32 ?, u32 catlen, u32 msglen, cat, msg."""
import struct, sys, os, datetime

def records(path):
    data = open(path, 'rb').read()
    i = 0
    n = len(data)
    while True:
        i = data.find(b'MSG ', i)
        if i < 0 or i + 40 > n:
            return
        try:
            t, tid, lvl, _x, cl, ml = struct.unpack_from('<QQIIII', data, i + 8)
        except struct.error:
            return
        ln = struct.unpack_from('<I', data, i + 4)[0]
        if ln != cl + ml + 41 or i + 40 + cl + ml > n:
            i += 4
            continue
        cat = data[i+40:i+40+cl].decode('utf-8', 'replace')
        msg = data[i+40+cl:i+40+cl+ml].decode('utf-8', 'replace').rstrip('\n')
        yield t / 1e6, tid, lvl, cat, msg
        i += 40 + cl + ml

def birth(path):
    st = os.stat(path)
    b = getattr(st, 'st_birthtime', None)
    if b is None:
        import subprocess
        b = float(subprocess.check_output(['stat', '-c', '%W', path]).strip())
    return b

if __name__ == '__main__':
    for p in sys.argv[1:]:
        for r in records(p):
            print('%10.3f\t%x\t%d\t%s\t%s' % r)


def thread_names(path):
    """TNAM-Saetze: b'TNAM' u32 len, u64 t, u64 tid, u32 namelen, name."""
    data = open(path, 'rb').read()
    names, i = {}, 0
    while True:
        i = data.find(b'TNAM', i)
        if i < 0 or i + 28 > len(data):
            return names
        t, tid, nl = struct.unpack_from('<QQI', data, i + 8)
        if 0 < nl < 200:
            names[tid] = data[i+28:i+28+nl].decode('utf-8', 'replace').strip()
        i += 4
