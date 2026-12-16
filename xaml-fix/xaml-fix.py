#!/usr/bin/env python3
"""Age of Performance - XAML fixes: tooltip triggers without bindings (floating texts / tooltips), spellbook pages built
on demand, optional text outline.

Usage: xaml-fix.py [--game-dir DIR] status | apply [--outline] [--no-spellbook] [--force] | revert

Spellbook fix (2026-12-16, on by default, --no-spellbook switches it off): the spellbook (world map spells and the combat
spellbook, Content/Title/UI/Shared/SpellbookPage.xaml) stacks all its leaves on top of each other and every leaf builds the
spell entries of BOTH its sides when the book opens, although only two pages are visible. Late game with ~96 spells this is
one frame of ~690 ms when the book opens and ~370 ms when it closes (build 127936, late-game save, 20 opens). The fix wraps
the two entry lists of each leaf in a Grid that starts collapsed and switches itself to visible (and stays visible) as soon
as the game marks that page as active (IsFrontPageActive / IsBackPageActive) or turns the leaf (FlipDirection 1 / -1).
Collapsed elements are not measured, so their entries are only built when they are needed. Looks the same: page turns,
bookmark jumps over several leaves, and turning back were checked with the animations slowed down 8x.

Optional outline (2026-12-16, --outline, off by default because it changes the look slightly): every floating combat
text (Content/Title/UI/GC/Popup.xaml) draws its dark outline as four copies of the text shifted by 1 px, each with its own
noesis:TintEffect (one offscreen render pass per copy). --outline hides these four copies and gives the main text a
Noesis text stroke of the same color instead (noesis:Text.Stroke="#A8000A18", StrokeThickness 2). The outline looks very
close to the original; it is a little more even. Measured in the same large battle replay (build 127936, tooltip fix
applied in both): stutters over 80 ms 5.8 -> 2.9 per minute, frames over 33 ms -40 %, average fps 33.8 -> 35.4.
"apply" without --outline switches an applied outline off again; "revert" restores both original files.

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
revert: restores the backed-up originals. Steam's "Verify integrity of game files" also restores them.
status: shows whether the game files are original, converted or unknown (e.g. after a game update), and the game build.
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

# Optional outline: Popup.xaml (floating combat texts). Only the known original is changed (same file in builds 127390
# and 127936); the result must have the known SHA-256, so any game update that touches the file is refused.
POPUP_REL = os.path.join('Content', 'Title', 'UI', 'GC', 'Popup.xaml')
POPUP_ORIG = os.path.join(HERE, 'orig', 'Popup.xaml')
SPELLBOOK_REL = os.path.join('Content', 'Title', 'UI', 'Shared', 'SpellbookPage.xaml')
SPELLBOOK_ORIG = os.path.join(HERE, 'orig', 'SpellbookPage.xaml')
SPELLBOOK_SHA = {'563673e2e371dc488b2392e5c3449419d80ca09eed6fdae2c92e2670171c108a': 'original',   # build 127936
                 '5cda79fe8afa9bb64ff2ff77173f7c176d5dfd7b3e8520e3abafab8163684a0b': 'on-demand'}
SPELL_OPS = (b'<ItemsControl Margin="0,-40,0,0" Visibility="{Binding IsPrimingPage, Converter={StaticResource '
             b'BoolToVisibleCollapsedInverseConverter}}" ItemsSource="{Binding %sPageOperations}"')
LATCH = b'<ei:ChangePropertyAction PropertyName="Visibility" Value="Visible"/>'
POPUP_SHA = {'226f13db3bf7aaa2ff8379bcb128acd26d1481d978a9440998aafd49c5ebcd0e': 'original',
             '1e2dac7a8e60dc355012eec2d4b8f7d6c055a0d1f9d8a5d1838e984998590710': 'outline'}
SHADOW = re.compile(rb'( *)<ItemsControl>\r\n *<ItemsControl\.Effect>\r\n *<noesis:TintEffect Color="#00004466"/>\r\n'
                    rb' *</ItemsControl\.Effect>\r\n(.*?</ItemsControl>\r\n)', re.S)
MAIN_TEXT = b'<ItemsControl>\r\n'
STROKE = b'<ItemsControl noesis:Text.Stroke="#A8000A18" noesis:Text.StrokeThickness="2">\r\n'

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


def popup_kind(d):
    return POPUP_SHA.get(hashlib.sha256(d).hexdigest(), 'unknown')


def outline(d):
    """Original Popup.xaml -> outline variant: the four shadow copies collapsed (their TintEffects removed), the main text
    gets the Noesis text stroke. Checked against the known SHA-256 of the result."""
    if popup_kind(d) != 'original' or len(SHADOW.findall(d)) != 4:
        sys.exit('Aborted: Popup.xaml is not the known original (game update?) - nothing changed')
    n = SHADOW.sub(lambda m: m.group(1) + b'<ItemsControl Visibility="Collapsed">\r\n' + m.group(2), d)
    if n.count(MAIN_TEXT) != 1:
        sys.exit('Aborted: main text of Popup.xaml not found - nothing changed')
    n = n.replace(MAIN_TEXT, STROKE)
    if popup_kind(n) != 'outline' or not well_formed(n):
        sys.exit('Aborted: outline result unexpected - nothing changed')
    return n


def spellbook_kind(d):
    return SPELLBOOK_SHA.get(hashlib.sha256(d).hexdigest(), 'unknown')


def spellbook_on_demand(d):
    """Original SpellbookPage.xaml -> both entry lists of a leaf (front/back) inside a collapsed Grid that latches to
    visible when the page becomes active or the leaf is turned. Checked against the known SHA-256 of the result."""
    if spellbook_kind(d) != 'original':
        sys.exit('Aborted: SpellbookPage.xaml is not the known original (game update?) - nothing changed')
    for side, active in ((b'Front', b'IsFrontPageActive'), (b'Back', b'IsBackPageActive')):
        head = SPELL_OPS % side
        if d.count(head) != 1:
            sys.exit('Aborted: spell entry list of SpellbookPage.xaml not found - nothing changed')
        i = d.index(head)
        e = d.index(b'</ItemsControl>', i) + len(b'</ItemsControl>')
        ls = d.rfind(b'\r\n', 0, i) + 2
        ind = d[ls:i]
        inner = b'\r\n'.join(b'  ' + z for z in d[ls:e].split(b'\r\n'))
        trig = lambda binding, value: (ind + b'    <ei:DataTrigger Binding="{Binding ' + binding + b'}" Value="' + value
                                       + b'">' + LATCH + b'</ei:DataTrigger>\r\n')
        new = (ind + b'<Grid x:Name="Lazy' + side + b'Ops" Visibility="Collapsed">\r\n'
               + ind + b'  <i:Interaction.Triggers>\r\n'
               + trig(active, b'True') + trig(b'FlipDirection', b'1') + trig(b'FlipDirection', b'-1')
               + ind + b'  </i:Interaction.Triggers>\r\n'
               + inner + b'\r\n' + ind + b'</Grid>')
        d = d[:ls] + new + d[e:]
    if spellbook_kind(d) != 'on-demand' or not well_formed(d):
        sys.exit('Aborted: spellbook result unexpected - nothing changed')
    return d


def write(target, data):
    tmp = target + '.new'
    open(tmp, 'wb').write(data)
    os.replace(tmp, target)


def popup_status(popup):
    if not os.path.isfile(popup):
        print('Popup.xaml: not found')
        return
    d = open(popup, 'rb').read()
    k = popup_kind(d)
    text = {'original': 'original (four shadow copies)', 'outline': 'OUTLINE (optional, text stroke instead of four shadow copies)',
            'unknown': 'unknown (game update?)'}[k]
    print(f'Popup.xaml: {text}; SHA-256 {sha(d)[:16]}' + ('; backup in orig/' if os.path.exists(POPUP_ORIG) else ''))


def spellbook_status(path):
    if not os.path.isfile(path):
        print('SpellbookPage.xaml: not found')
        return
    d = open(path, 'rb').read()
    k = spellbook_kind(d)
    text = {'original': 'original (all spell pages built when the book opens)',
            'on-demand': 'SPELLBOOK FIX (spell pages built on demand)',
            'unknown': 'unknown (game update?)'}[k]
    print(f'SpellbookPage.xaml: {text}; SHA-256 {sha(d)[:16]}' + ('; backup in orig/' if os.path.exists(SPELLBOOK_ORIG) else ''))


def game_running():
    if sys.platform != 'linux':
        return False
    return subprocess.run(['pgrep', '-f', r'^AOW4\.exe( |$)'], capture_output=True).returncode == 0


def status(target, ts=None, popup=None, spellbook=None):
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
    if spellbook:
        spellbook_status(spellbook)
    if popup:
        popup_status(popup)
    print(f'Game build: {build_name(ts)}')
    if k == 'v1':
        print('WARNING: version 1 of the fix is applied -> run "xaml-fix.py apply" (switches to version 2) or "revert".')
    elif k == 'v2' and ts not in TESTED_BUILDS:
        print('WARNING: the converted style is not tested with this build -> run "xaml-fix.py revert" if tooltips look wrong.')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', nargs='?', default='status', choices=['status', 'apply', 'revert'])
    ap.add_argument('--game-dir', help='Age of Wonders 4 installation folder (default: Steam default locations)')
    ap.add_argument('--outline', action='store_true',
                    help='with apply: also replace the four shadow copies of floating combat texts by a text stroke')
    ap.add_argument('--no-spellbook', action='store_true',
                    help='with apply: leave the spellbook original (switches an applied spellbook fix off)')
    ap.add_argument('--force', action='store_true', help='apply on an untested or known-broken build (for testing only)')
    a = ap.parse_args()
    if (a.outline or a.no_spellbook) and a.command != 'apply':
        sys.exit('--outline and --no-spellbook only work with apply')
    dirs = [a.game_dir] if a.game_dir else DEFAULT_DIRS
    game = next((g for g in dirs if os.path.isfile(os.path.join(g, REL))), None)
    if not game:
        sys.exit('Tooltips.xaml not found. Pass the game folder with --game-dir "<path to Age of Wonders 4>".')
    target, popup, spellbook = os.path.join(game, REL), os.path.join(game, POPUP_REL), os.path.join(game, SPELLBOOK_REL)
    later = ' (game is running: takes effect at the next start)' if game_running() else ''
    ts = game_build(game)

    if a.command == 'status':
        status(target, ts, popup, spellbook)
    elif a.command == 'apply':
        d = open(target, 'rb').read()
        k = kind(count(d))
        if ts not in TESTED_BUILDS and not a.force:
            sys.exit(f'Not applied: game build {build_name(ts)}. The fix is only tested with '
                     + ' and '.join(TESTED_BUILDS.values()) + '. Use --force only for testing.')
        pd = open(popup, 'rb').read() if os.path.isfile(popup) else None
        pk = popup_kind(pd) if pd is not None else 'missing'
        if a.outline and pk not in ('original', 'outline'):
            sys.exit(f'Not applied: Popup.xaml is {pk} (game update?), the outline needs the known original - nothing changed')
        if not a.outline and pk == 'outline' and not os.path.exists(POPUP_ORIG):
            sys.exit('The outline is applied but there is no backup of the original Popup.xaml. Restore it with Steam '
                     '"Verify integrity of game files", then run apply again - nothing changed')
        sd = open(spellbook, 'rb').read() if os.path.isfile(spellbook) else None
        sk = spellbook_kind(sd) if sd is not None else 'missing'
        if a.no_spellbook and sk == 'on-demand' and not os.path.exists(SPELLBOOK_ORIG):
            sys.exit('The spellbook fix is applied but there is no backup of the original SpellbookPage.xaml. Restore it '
                     'with Steam "Verify integrity of game files", then run apply again - nothing changed')
        if k == 'v2':
            print('tooltip fix already applied (version 2)')
        else:
            if k in ('v1', 'mixed'):
                o = open(ORIG, 'rb').read() if os.path.exists(ORIG) else None
                if o is None or kind(count(o)) != 'original':
                    sys.exit('The game file is already converted (older version) and there is no usable backup of the '
                             'original. Restore it with Steam "Verify integrity of game files", then run apply again.')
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
            write(target, n)
            z = count(n)
            print(f'converted: {z["new"]} DataTriggers -> Triggers, {z["kept"]} unused ones kept{later}')
        if a.outline:
            if pk == 'outline':
                print('outline already applied')
            else:
                os.makedirs(os.path.dirname(POPUP_ORIG), exist_ok=True)
                if not os.path.exists(POPUP_ORIG) or open(POPUP_ORIG, 'rb').read() != pd:
                    shutil.copy2(popup, POPUP_ORIG)
                    print(f'Original backed up: {POPUP_ORIG}')
                write(popup, outline(pd))
                print(f'outline applied: four shadow copies of floating texts -> text stroke{later}')
        elif pk == 'outline':
            write(popup, open(POPUP_ORIG, 'rb').read())
            print(f'outline switched off (apply without --outline): original Popup.xaml restored{later}')
        if a.no_spellbook:
            if sk == 'on-demand':
                write(spellbook, open(SPELLBOOK_ORIG, 'rb').read())
                print(f'spellbook fix switched off (--no-spellbook): original SpellbookPage.xaml restored{later}')
        elif sk == 'on-demand':
            print('spellbook fix already applied')
        elif sk == 'original':
            os.makedirs(os.path.dirname(SPELLBOOK_ORIG), exist_ok=True)
            if not os.path.exists(SPELLBOOK_ORIG) or open(SPELLBOOK_ORIG, 'rb').read() != sd:
                shutil.copy2(spellbook, SPELLBOOK_ORIG)
                print(f'Original backed up: {SPELLBOOK_ORIG}')
            write(spellbook, spellbook_on_demand(sd))
            print(f'spellbook fix applied: spell pages are built when they are opened{later}')
        else:
            print(f'spellbook fix skipped: SpellbookPage.xaml is {sk} (game update?) - left unchanged')
        status(target, ts, popup, spellbook)
    elif a.command == 'revert':
        missing = []
        if kind(count(open(target, 'rb').read())) == 'original':
            print('Tooltips.xaml is already original')
        elif os.path.exists(ORIG):
            write(target, open(ORIG, 'rb').read())
            print(f'original Tooltips.xaml restored{later}')
        else:
            missing.append('Tooltips.xaml')
        if os.path.isfile(spellbook) and spellbook_kind(open(spellbook, 'rb').read()) == 'on-demand':
            if os.path.exists(SPELLBOOK_ORIG):
                write(spellbook, open(SPELLBOOK_ORIG, 'rb').read())
                print(f'original SpellbookPage.xaml restored{later}')
            else:
                missing.append('SpellbookPage.xaml')
        if os.path.isfile(popup) and popup_kind(open(popup, 'rb').read()) == 'outline':
            if os.path.exists(POPUP_ORIG):
                write(popup, open(POPUP_ORIG, 'rb').read())
                print(f'original Popup.xaml restored{later}')
            else:
                missing.append('Popup.xaml')
        status(target, ts, popup, spellbook)
        if missing:
            sys.exit(f'no backup of {" and ".join(missing)} next to this script (it was changed by another copy of '
                     'xaml-fix.py): run revert there, or use Steam "Verify integrity of game files"')


if __name__ == '__main__':
    main()
