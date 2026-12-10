#!/usr/bin/env python3
"""Age of Performance - tooltip triggers without bindings (fix for floating texts / tooltips).

Usage: xaml-fix.py [--game-dir DIR] status | apply [--force] | revert

WARNING (2026-12-10): with game build v1.017.005 (127936, AOW4.exe TimeDateStamp 0x6b18160d) the converted style breaks
plain-text tooltips (type ParsedText, e.g. most buttons of the top bar): they show an empty unit tooltip with four black
boxes ("Defense structures", "Morale:", "AND MORE"). Verified with the same save: original file 0 of 16 top-bar tooltips
broken, converted file 11 of 16. "apply" therefore refuses every build except the tested one (v1.17004.127390). Use
"revert" if you applied it before the update.

Background: the style "TooltipContentControlStyle" (Content/Title/UI/Resources/Tooltips.xaml) selects the tooltip template
through 145 DataTriggers of the form
    <DataTrigger Binding="{Binding (game:TooltipExtension.Type), RelativeSource={RelativeSource Self}}" Value="Unit">
Every DataTrigger creates its own binding per ContentControl. Every floating combat text contains six of these
ContentControls (GC/Popup.xaml: background variant + four shadow copies for the outline + main text) -> 870 bindings that
are registered when the text is created and unregistered and re-evaluated when it is removed (measured: unregistering the
DataTriggers alone is ~30 % of the ~18 ms it costs to remove one floating text). A property trigger on the same property
    <Trigger Property="game:TooltipExtension.Type" Value="Unit">
behaves the same (style trigger, same order, same setters) but needs no binding. Applies to all tooltips.

apply:  backs up the original to orig/ next to this script (only once, with SHA-256), replaces the 145 triggers, checks the
        counts and XML well-formedness and writes the file atomically. Takes effect at the next game start.
revert: restores the backed-up original. Steam's "Verify integrity of game files" also restores it.
status: shows whether the game file is original, converted or unknown (e.g. after a game update), and the game build.
"""
import argparse, hashlib, os, shutil, subprocess, sys
import xml.etree.ElementTree as ET

DEFAULT_DIRS = [
    os.path.expanduser('~/.local/share/Steam/steamapps/common/Age of Wonders 4'),          # Linux (Steam)
    os.path.expanduser('~/.steam/steam/steamapps/common/Age of Wonders 4'),                # Linux (Steam, symlink)
    r'C:\Program Files (x86)\Steam\steamapps\common\Age of Wonders 4',                     # Windows (Steam default)
]
REL = os.path.join('Content', 'Title', 'UI', 'Resources', 'Tooltips.xaml')
HERE = os.path.dirname(os.path.abspath(__file__))
ORIG = os.path.join(HERE, 'orig', 'Tooltips.xaml')
STYLE_START = b'<Style x:Key="TooltipContentControlStyle" TargetType="{x:Type ContentControl}">'
OLD = b'<DataTrigger Binding="{Binding (game:TooltipExtension.Type), RelativeSource={RelativeSource Self}}" Value="'
NEW = b'<Trigger Property="game:TooltipExtension.Type" Value="'
sha = lambda b: hashlib.sha256(b).hexdigest()

# AOW4.exe PE TimeDateStamp -> game build
TESTED_BUILDS = {0x6afc4f9b: 'v1.17004.127390 (2026-11-17)'}        # 5.5 h of play, tooltips normal
BROKEN_BUILDS = {0x6b18160d: 'v1.017.005.127936 (2026-12-08)'}      # plain-text tooltips broken (2026-12-10)


def game_build(game_dir):
    """PE TimeDateStamp of AOW4.exe (readable from the file header despite the SteamStub encryption) or None."""
    try:
        with open(os.path.join(game_dir, 'AOW4.exe'), 'rb') as f:
            h = f.read(4096)
        o = int.from_bytes(h[0x3c:0x40], 'little')
        return int.from_bytes(h[o + 8:o + 12], 'little') if h[o:o + 4] == b'PE\0\0' else None
    except OSError:
        return None


def build_name(ts):
    if ts is None:
        return 'unknown (AOW4.exe not readable)'
    return TESTED_BUILDS.get(ts) or BROKEN_BUILDS.get(ts) or f'untested build (TimeDateStamp {ts:#x})'


def style_range(d):
    a = d.find(STYLE_START)
    if a < 0 or d.find(STYLE_START, a + 1) >= 0:
        return None
    e = d.find(b'</Style>', a)
    return (a, e) if e > a else None


def count(d):
    s = style_range(d)
    if not s:
        return None
    blk = d[s[0]:s[1]]
    return dict(old=blk.count(OLD), new=blk.count(NEW), dt=blk.count(b'<DataTrigger'), dtc=blk.count(b'</DataTrigger>'))


def convert(d):
    a, e = style_range(d)
    z = count(d)
    if not (z['old'] == z['dt'] == z['dtc'] and z['old'] > 0 and z['new'] == 0):
        sys.exit(f'Aborted: unexpected structure of the style {z} (game update?) - nothing changed')
    blk = d[a:e].replace(OLD, NEW).replace(b'</DataTrigger>', b'</Trigger>')
    return d[:a] + blk + d[e:]


def well_formed(d):
    try:
        ET.fromstring(d.decode('utf-8-sig'))
        return True
    except ET.ParseError as x:
        print('XML error:', x)
        return False


def game_running():
    if sys.platform != 'linux':
        return False
    return subprocess.run(['pgrep', '-f', r'^AOW4\.exe( |$)'], capture_output=True).returncode == 0


def status(target, ts=None):
    d = open(target, 'rb').read()
    z = count(d)
    o = open(ORIG, 'rb').read() if os.path.exists(ORIG) else None
    if z is None:
        kind = 'unknown (style not found)'
    elif z['new'] and not z['old']:
        kind = f'CONVERTED ({z["new"]} property triggers)'
    elif z['old'] and not z['new']:
        kind = f'original ({z["old"]} DataTriggers with binding)'
    else:
        kind = f'mixed {z}'
    print(f'Tooltips.xaml: {kind}; SHA-256 {sha(d)[:16]}')
    if o is not None:
        print(f'Backup: {ORIG} (SHA-256 {sha(o)[:16]}' + (', identical to the game file)' if o == d else ')'))
        if z and z['old'] and o != d:
            print('Note: the game file is original but differs from the backup -> game update? apply backs up the new version.')
    else:
        print('Backup: none')
    print(f'Game build: {build_name(ts)}')
    if z and z['new'] and not z['old'] and ts not in TESTED_BUILDS:
        print('WARNING: the converted style is not tested with this build' +
              (' and is KNOWN TO BREAK plain-text tooltips' if ts in BROKEN_BUILDS else '') + ' -> run "xaml-fix.py revert".')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', nargs='?', default='status', choices=['status', 'apply', 'revert'])
    ap.add_argument('--game-dir', help='Age of Wonders 4 installation folder (default: Steam default locations)')
    ap.add_argument('--force', action='store_true', help='apply on an untested or known-broken build (for testing only)')
    a = ap.parse_args()
    dirs = [a.game_dir] if a.game_dir else DEFAULT_DIRS
    target = next((os.path.join(g, REL) for g in dirs if os.path.isfile(os.path.join(g, REL))), None)
    if not target:
        sys.exit('Tooltips.xaml not found. Pass the game folder with --game-dir "<path to Age of Wonders 4>".')
    later = ' (game is running: takes effect at the next start)' if game_running() else ''
    ts = game_build(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(target))))))

    if a.command == 'status':
        status(target, ts)
    elif a.command == 'apply':
        d = open(target, 'rb').read()
        z = count(d)
        if ts not in TESTED_BUILDS and not a.force:
            sys.exit(f'Not applied: game build {build_name(ts)}. ' +
                     ('The converted style breaks plain-text tooltips in this build. ' if ts in BROKEN_BUILDS else
                      'The fix is only tested with v1.17004.127390. ') + 'Use --force only for testing.')
        if z and z['new'] and not z['old']:
            print('already converted')
            status(target, ts)
            return
        os.makedirs(os.path.dirname(ORIG), exist_ok=True)
        if not os.path.exists(ORIG) or open(ORIG, 'rb').read() != d:
            if os.path.exists(ORIG):
                shutil.copy2(ORIG, ORIG + '.old')   # keep the older backup (game update)
            shutil.copy2(target, ORIG)
            print(f'Original backed up: {ORIG}')
        n = convert(d)
        if not well_formed(n):
            sys.exit('Aborted: result is not valid XML - nothing changed')
        tmp = target + '.new'
        open(tmp, 'wb').write(n)
        os.replace(tmp, target)
        print(f'converted: {z["old"]} DataTriggers -> Triggers{later}')
        status(target, ts)
    elif a.command == 'revert':
        if not os.path.exists(ORIG):
            sys.exit('no backup found (use Steam "Verify integrity of game files" instead)')
        tmp = target + '.new'
        shutil.copy2(ORIG, tmp)
        os.replace(tmp, target)
        print(f'original restored{later}')
        status(target, ts)


if __name__ == '__main__':
    main()
