# Changelog

Up to v2.1.0 all versions target Age of Wonders 4 v1.17004.127390 (AOW4.exe PE timestamp `0x6afc4f9b`). v2.2.0 also
supports v1.017.005.127936 (`0x6b18160d`).

## v2.5.0 – 2026-12-23

- **The game starts in about half the time: 67 → 35 s to the main menu** (two fixes, both on by default).
- **Startup fix (DLL, `TEXTURE_LIST`): 67 → 43 s.** While loading, the renderer
  queues one command per texture at the end of a linked list and walks the whole list for each of them (up to 89,260
  textures in one call, 4.5 billion steps for one start plus loading a save). The fix remembers the end of the list; the resulting list is the same.
  80 earlier automated starts without the fixes took 58–81 s, two more on the release day 117 and 121 s; three starts with
  both fixes 35, 37 and 35 s. Works on builds 127390 (same code, not tested in the game) and 127936.
  `TEXTURE_LIST_VERIFY=1` is a test mode that checks the list. Data: `data/startup-fix-build127936-2026-12-23.txt`.
- **Pool search fix (DLL, `POOL_SEARCH`): 43 → 35 s.** The render thread looks for a large free range in a bitmap and starts
  again one slot later whenever it meets a used slot. The fix continues behind the used slot: 8.5 s → 1 ms for one search,
  same result (14,400 random calls of the game's own code on both builds, 0 differences).
- **Fast text compare (DLL, `FAST_TEXT`, on by default):** `_wcsnicmp` and `towlower` handle ASCII characters directly
  instead of going through Wine's locale functions. Late-game save, 2 opens each: longest frame when opening the heroes
  screen 831 → 743 ms, diplomacy 313 → 264 ms.
- The status file now has a first summary after 2 minutes.
- Analysis without a fix: where the time goes when opening the heroes, forge, armies, empire and diplomacy screens, and
  frame times of casting spells in combat, loading a save, and battle speed (same data file).

## v2.4.0 – 2026-12-16

- **Spellbook fix in `xaml-fix.py`, applied by `apply` by default (`--no-spellbook` leaves it out).** The spellbook
  (`Shared/SpellbookPage.xaml`, world map and combat) stacks all its leaves and built the spell entries of every page
  side when it opened (~96 entries in the late-game benchmark save, for two visible pages). Each entry list now sits in a
  collapsed container that switches itself on for good when the game marks the page as open (`IsFrontPageActive` /
  `IsBackPageActive`) or turns the leaf (`FlipDirection`). Late-game save, 3 + 3 runs with 10 opens each: longest frame
  when opening **673 → 267 ms**, when closing **347 → 154 ms**; combat spellbook (siege battle) 330 → 188 ms and
  176 → 79 ms. Pixel comparison of five book views (four in combat) and page turns slowed
  down 8x: no visible difference. Only the exact known original file is changed; `revert` and `status` include it. Data:
  `data/spellbook-fix-build127936-2026-12-16.txt`.
- DLL: version number only (v2.4.0). It behaves exactly like v2.3.0.
- Analysis without a fix yet: recruiting a unit or queueing a building in the city screen costs one frame of 130–180 ms
  (plus one of ~80 ms) in the late game: Noesis rebuilds the list entries (~35 ms), the rest is simulation and rendering.
  Casting a world map spell: ~180 ms. Game start: 59–75 s to the main menu, of which 9–31 s without a single frame.

## v2.3.0 – 2026-12-16

- **Optional outline for floating combat texts: `xaml-fix.py apply --outline`.** Replaces the four shadow copies of every
  floating text (`GC/Popup.xaml`, each copy with its own tint effect) by a Noesis text stroke on the main text, in the
  color of the original shadow. Large battle replay (tooltip fix version 2 in all runs, 3 + 3 runs): frames > 80 ms per
  minute 5.8 → 2.9, > 33 ms −40 %, 99th percentile 56.3 → 46.8 ms, 33.8 → 35.4 fps. The outline looks very close to the
  original but not identical, so it is off by default. Only the exact known original file is changed; `apply` without
  `--outline` switches it off, `revert` restores both files, `status` shows both. Data:
  `data/outline-battle-build127936-2026-12-16.txt`.
- **Experimental binding dispatch cache in the DLL (`BINDING_DISPATCH_CACHE`, off by default).** Calls only the
  subscribers of a long Noesis event list that can react to a property change. Test mode `DISPATCH_VERIFY=1`: 0 mismatches
  in 2.3 million checked dispatches (battle) and 79,000 (world map). Handler calls −98 %, but no measurable frame time gain
  (2 + 2 battle runs), so it stays off. Data: `data/dispatch-cache-build127936-2026-12-16.txt`.
- With the default settings the DLL behaves exactly like v2.2.0 (only the version string and the new, inactive option
  differ). The binding prefilter now uses one shared test function for both paths.
- Tested on build 127936: battle replay and world map pan with all fixes, tooltip test of the top bar, gold and map
  tooltips, combat preview.
- Findings without a fix (`docs/technical-notes.md`): a frame probe shows that the remaining world map spikes are single
  slow main-loop iterations (one simulation step, no model build), not catch-up steps; a local `PopupOpacity` value that
  stops the fade value from running through the popup tree brings nothing.

## 2026-12-15 (release of v2.2.0, no new code)

- **v2.2.0 released** after a play test: three normal play sessions (about 3 h 45 min) with v2.2.0 and tooltip fix
  version 2, no crash, tooltips normal. In an 80-minute session the table of kept armies reached 250 after 75 minutes and
  eviction took over as intended ("0 times full without eviction"). Data: `data/play-test-v2.2.0-2026-12-15.txt`.

## 2026-12-11, later (measurements, no new code)

- **Tooltip fix (4), version 2, measured in a large battle** (the original reason for the fix): the final siege of the
  benchmark save, resolved automatically and watched as a replay (~730 s, identical every run), 3 original and 2 version-2
  runs in alternating order. Frames > 80 ms per minute 16.4 → 6.0 (−63 %), frames > 50 ms 976 → 366, 99th percentile
  76.5 → 56.0 ms, 31.4 → 33.8 fps; median frame time unchanged. Floating texts on the main thread 3.55 → 1.49 ms per frame.
- Outline test (test variants of `GC/Popup.xaml`, not part of any fix): without the four shadow copies per floating text
  the remaining spikes halve again (5.7 → 2.6 per minute), but the outline is gone; one shared effect for the copies brings
  nothing.
- Paging is not the cause of the remaining battle spikes (major faults and system time do not rise in spike seconds).
- Unit banners are now the largest UI cost in battle (~3.9 ms per frame); analysis in `docs/technical-notes.md`.
- Data: `data/tooltip-fix-battle-build127936-2026-12-11.txt`.

## v2.2.0 – 2026-12-11

- **World map fix for game build v1.017.005.127936.** The DLL now carries a table of supported builds (127390, 127936)
  with the addresses of `TStackE::UpdateModelPresence`, `TStackE::DestroyModel` and the `TStackE` vftable. All functions the
  fix touches or relies on were compared instruction by instruction between the builds: identical, including every
  structure offset; only the addresses moved (table in `docs/technical-notes.md`).
- **Eviction instead of stopping when the table is full** (`EVICT=1`, default): the army that has been off-screen the
  longest is thawed and handed back to the game's own `UpdateModelPresence`, which destroys its model as it normally
  would. Before that the army object is checked (still a `TStackE`, same model); stale entries are only forgotten.
  With v2.1 the table stayed full after 50–70 minutes of play and the fix stopped working for new armies.
- Status file: a second summary line for the world map fix (kept, came back, re-checks, evicted, stale entries, dropped by
  `DestroyModel`, full without eviction). Unknown builds are reported as "unknown game build".
- **Tooltip fix (4), version 2 of `xaml-fix.py`: works again with build 127936.** Version 1 converted all 145 triggers;
  11 of them name tooltip types that do not exist in the game's enum `UI.Game.TooltipType`, and as property triggers some
  of them matched plain-text tooltips on 127936. Version 2 leaves these 11 untouched (they stay DataTriggers, as in the
  original) and converts the other 134. Automated top-bar test: 0 of 16 broken (version 1: 11 of 16), combat preview
  correct. Measured while hovering the top bar (2 runs each, alternating): frames > 33 ms 66 / 69 → 0 / 0, 99th percentile
  29 → 20 ms. `apply` replaces a version-1 file automatically; `status` reports the version.
- New tools: `tools/perf-auswertung/build-abgleich.py` (find functions of an old build in a new one) and
  `index-bauen.py` (function/RTTI index of a memory image).
- Finding: the game calls `UpdateModelPresence` for kept armies continuously (about once per frame), so the table only
  filled up because armies the camera never returns to are never released, not because the calls stop.
- Measured on build 127936 (automated, same save): 3-minute pan, frames > 50 ms 9 → 0 (2 runs each); 15-minute pan with
  growing reach, frames > 80 ms 21 → 5, > 50 ms 27 → 10; eviction stress tests with `KEEPALIVE_MAX` 8 and 32 without
  problems. Data in `data/worldmap-*-2026-12-1*.txt`.

## 2026-12-10 (no release, part of v2.2.0)

- **Tooltip fix (4) withdrawn for game build v1.017.005.127936** (AOW4.exe `0x6b18160d`): with this build the converted
  `Tooltips.xaml` breaks plain-text (`ParsedText`) tooltips, e.g. most top-bar buttons show an empty unit tooltip.
  Original file 0 of 16 top-bar tooltips broken, converted 11 of 16. Revert with `xaml-fix.py revert`.
- `xaml-fix.py`: reads the game build from `AOW4.exe`, refuses `apply` on any build other than v1.17004.127390 (`--force`
  for tests only), and `status` warns if the converted file is in place on another build.
- Documentation: the world map fix switches itself off with build 127936 (new addresses needed); the XInput throttle and the
  binding prefilter depend only on `Noesis.dll` (unchanged) and keep working (30 minutes with build 127936).
- No change to the DLL.

## v2.1.0 – 2026-12-07 (first public release)

- Settings file `AgeOfPerformance.ini` and status file `AgeOfPerformance-status.txt` now live next to the DLL (game folder)
  instead of a fixed path.
- Addresses are computed from the actual load address of AOW4.exe, so the world map fix also works with ASLR (Windows).
- English settings names (`XINPUT_THROTTLE`, `BINDING_PREFILTER`), messages and source comments. `AOP_DISABLE=1` disables
  the DLL.
- Reproducible build (`-Wl,--no-insert-timestamp`, no absolute paths).
- Tooltip fix script `xaml-fix.py`: English commands (`status`, `apply`, `revert`), `--game-dir`, Windows default path.
- No change to the logic of the fixes.

## v2 – 2026-12-05 (private)

- XInput throttle: disconnected controller slots are polled only once per second (1.26 → 0.04 ms/frame in battle).
- Binding prefilter for Noesis `BindingExpression::OnNotifyPropertyChanged` (5.01 → 2.38 ms/frame in a large battle).
- Status file with a summary every 5 minutes.
- Tooltip fix (`Tooltips.xaml`: 145 DataTriggers → property triggers) as a separate script.

## v1 – 2026-11-23 (private)

- World map fix: keep army models that leave the view and freeze their animation while off-screen
  (panning spikes > 80 ms: 14–19 → 5 per 2-minute pan).
