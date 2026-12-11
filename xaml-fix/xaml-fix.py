#!/usr/bin/env python3
"""Age of Performance - tooltip triggers without bindings (fix for floating texts / tooltips).

Usage: xaml-fix.py [--game-dir DIR] status | apply [--force] | revert

Version 2 (2026-12-11): 11 of the 145 triggers name tooltip types that do not exist in the game's enum
UI.Game.TooltipType (Shield, Tome, Operation, House, World, RaceTrait, City, Quest, UnitCombatEnter, Faction, Pickup).
As DataTriggers they never match. Since game build v1.017.005 (127936) some of them DO match as property triggers, so
version 1 (all 145 converted) showed the wrong template for plain-text tooltips (type ParsedText, e.g. most buttons of the
top bar: four black boxes "Defense structures", "Morale:", "AND MORE"). Version 2 leaves these 11 untouched and converts
the other 134. Tested on build 127936 with the same save: 0 of 16 top-bar tooltips broken (version 1: 11 of 16), combat
preview correct. "apply" replaces a version-1 file automatically (from the backup of the original).

Background: the style "TooltipContentControlStyle" (Content/Title/UI/Resources/Tooltips.xaml) selects the tooltip template
through 145 DataTriggers of the form
    <DataTrigger Binding="{Binding (game:TooltipExtension.Type), RelativeSource={RelativeSource Self}}" Value="Unit">
Every DataTrigger creates its own binding per ContentControl. Every floating combat text contains six of these
ContentControls (GC/Popup.xaml: background variant + four shadow copies for the outline + main text) -> 870 bindings that
are registered when the text is created and unregistered and re-evaluated when it is removed (measured: unregistering the
DataTriggers alone is ~30 % of the ~18 ms it costs to remove one floating text). A property trigger on the same property
    <Trigger Property="game:TooltipExtension.Type" Value="Unit">
behaves the same (style trigger, same order, same setters) but needs no binding. Applies to all tooltips.

apply:  backs up the original to orig/ next to this script (only once, with SHA-256), replaces 134 of the 145 triggers,
        checks the counts and XML well-formedness and writes the file atomically. Takes effect at the next game start.
revert: restores the backed-up original. Steam's "Verify integrity of game files" also restores it.
status: shows whether the game file is original, converted or unknown (e.g. after a game update), and the game build.
"""
import argparse, hashlib, os, re, shutil, subprocess, sys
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
# Trigger values that are not members of UI.Game.TooltipType (same 135 members in builds 127390 and 127936). They stay
# DataTriggers: as DataTriggers they never match, as property triggers some of them match plain-text tooltips (127936).
KEEP = {'Shield', 'Tome', 'Operation', 'House', 'World', 'RaceTrait', 'City', 'Quest', 'UnitCombatEnter', 'Faction', 'Pickup'}

# AOW4.exe PE TimeDateStamp -> game build
TESTED_BUILDS = {
    0x6afc4f9b: 'v1.17004.127390 (2026-11-17)',      # version 1 (all 145): 5.5 h of play, tooltips normal
    0x6b18160d: 'v1.017.005.127936 (2026-12-08)',    # version 2: automated tooltip test 0/16 broken (2026-12-11)
}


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
    return TESTED_BUILDS.get(ts) or f'untested build (TimeDateStamp {ts:#x})'


def style_range(d):
    a = d.find(STYLE_START)
    if a < 0 or d.find(STYLE_START, a + 1) >= 0:
        return None
    e = d.find(b'</Style>', a)
    return (a, e) if e > a else None


TRIGGER = re.compile(rb'(<(DataTrigger|Trigger) (?:Binding|Property)=[^>]*? Value="([^"]+)">)(.*?)(</\2>)', re.S)


def count(d):
    """Counts in the tooltip style: old = DataTriggers with the binding, new = property triggers, kept = KEEP values still
    DataTriggers, new_keep = KEEP values converted (version 1 of the fix), dt/dtc = all DataTrigger open/close tags."""
    s = style_range(d)
    if not s:
        return None
    blk = d[s[0]:s[1]]
    z = dict(old=blk.count(OLD), new=blk.count(NEW), dt=blk.count(b'<DataTrigger'), dtc=blk.count(b'</DataTrigger>'),
             kept=0, new_keep=0)
    for m in TRIGGER.finditer(blk):
        if m.group(3).decode() in KEEP:
            z['kept' if m.group(2) == b'DataTrigger' else 'new_keep'] += 1
    return z


def kind(z):
    if z is None:
        return 'unknown'
    if z['old'] and not z['new']:
        return 'original'
    if z['new'] and z['old'] == z['kept'] == len(KEEP) and not z['new_keep']:
        return 'v2'
    if z['new'] and not z['old']:
        return 'v1'
    return 'mixed'


def convert(d):
    a, e = style_range(d)
    z = count(d)
    if not (kind(z) == 'original' and z['old'] == z['dt'] == z['dtc'] and z['kept'] == len(KEEP)):
        sys.exit(f'Aborted: unexpected structure of the style {z} (game update?) - nothing changed')

    def one(m):
        if m.group(3).decode() in KEEP:
            return m.group(0)
        return m.group(0).replace(OLD, NEW, 1)[:-len(b'</DataTrigger>')] + b'</Trigger>'
    blk = TRIGGER.sub(one, d[a:e])
    n = d[:a] + blk + d[e:]
    z2 = count(n)
    if kind(z2) != 'v2' or z2['new'] != z['old'] - len(KEEP):
        sys.exit(f'Aborted: conversion result unexpected {z2} - nothing changed')
    return n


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
    k = kind(z)
    o = open(ORIG, 'rb').read() if os.path.exists(ORIG) else None
    text = {'unknown': 'unknown (style not found)',
            'original': f'original ({z["old"]} DataTriggers with binding)' if z else '',
            'v2': f'CONVERTED, version 2 ({z["new"]} property triggers, {z["kept"]} unused DataTriggers kept)' if z else '',
            'v1': f'CONVERTED, version 1 (all {z["new"]} triggers; breaks plain-text tooltips in build 127936)' if z else '',
            'mixed': f'mixed {z}'}[k]
    print(f'Tooltips.xaml: {text}; SHA-256 {sha(d)[:16]}')
    if o is not None:
        print(f'Backup: {ORIG} (SHA-256 {sha(o)[:16]}' + (', identical to the game file)' if o == d else ')'))
        if k == 'original' and o != d:
            print('Note: the game file is original but differs from the backup -> game update? apply backs up the new version.')
    else:
        print('Backup: none')
    print(f'Game build: {build_name(ts)}')
    if k == 'v1':
        print('WARNING: version 1 of the fix is applied -> run "xaml-fix.py apply" (switches to version 2) or "revert".')
    elif k == 'v2' and ts not in TESTED_BUILDS:
        print('WARNING: the converted style is not tested with this build -> run "xaml-fix.py revert" if tooltips look wrong.')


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
        k = kind(count(d))
        if ts not in TESTED_BUILDS and not a.force:
            sys.exit(f'Not applied: game build {build_name(ts)}. The fix is only tested with '
                     + ' and '.join(TESTED_BUILDS.values()) + '. Use --force only for testing.')
        if k == 'v2':
            print('already converted (version 2)')
            status(target, ts)
            return
        if k in ('v1', 'mixed'):
            o = open(ORIG, 'rb').read() if os.path.exists(ORIG) else None
            if o is None or kind(count(o)) != 'original':
                sys.exit('The game file is already converted (older version) and there is no usable backup of the original. '
                         'Restore it with Steam "Verify integrity of game files", then run apply again.')
            print('older conversion found: starting again from the backed-up original')
            d = o
        else:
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
        z = count(n)
        print(f'converted: {z["new"]} DataTriggers -> Triggers, {z["kept"]} unused ones kept{later}')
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
