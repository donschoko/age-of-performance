# Age of Performance

**Unofficial performance analysis and fixes for *Age of Wonders 4*.**
Where does the game lose its frame time, why does the world map stutter, and why do large battles run at 25 fps on a
GPU that is only 35 % busy? This project measures it, names the code responsible, and proves with a small hook DLL
that the worst problems can be fixed without changing anything you see in the game.

The goal is a reproducible bug report to **Triumph Studios** so that these fixes (or better ones) can become part of an
official patch for everyone.

> **Disclaimer:** This is a fan project. It is not affiliated with or endorsed by Triumph Studios or Paradox Interactive.
> The fix DLL modifies the running game process. Use it in single player and at your own risk. No game files are
> distributed in this repository.

> **New in v2.5.0 (2026-12-23): the game starts in about half the time.** Two loops wasted most of the loading time: one
> walks a list of up to 80,000 textures once *per texture*, the other searches a free memory range slot by slot. The DLL
> removes both: **67 → 35 s to the main menu** on the test system
> ([details](#7-game-start-two-loops-that-do-the-same-work-again-and-again)). It also makes text comparisons cheaper under
> Wine/Proton (heroes screen 831 → 743 ms). Replace `version.dll` and `AgeOfPerformance.ini`; the XAML fixes are unchanged.
>
> **v2.4.0 (2026-12-16): spellbook fix.** Opening the spellbook (world map and combat) built the spell entries of
> *every* page of the book, although only two pages are visible: in the late game one frame of **~0.7 s** every time you
> open it, and ~0.35 s when you close it. `xaml-fix.py apply` now lets each page build its entries only when it is opened
> or turned: **opening 673 → 267 ms, closing 347 → 154 ms**, and it looks exactly the same
> ([details](#spellbook-fixed-in-v240)). Just run `python3 xaml-fix.py apply` again with the new script.
> The DLL only changed its version number.
>
> **v2.3.0 (2026-12-16):** optional cheaper outline for floating combat texts, `xaml-fix.py apply --outline`:
> in a large battle, frames over 80 ms **5.8 → 2.9 per minute** on top of the tooltip fix, 33.8 → 35.4 fps. The outline
> looks very close to the original, not identical, so it is off by default
> ([details](#4-floating-combat-texts-and-tooltips-870-bindings-per-text-created-and-destroyed-instead-of-reused)).
> The DLL behaves like v2.2.0 with default settings; it adds one experimental, inactive option.
>
> **Game update v1.017.005 (build 127936, 2026-12-08):** supported since **v2.2.0**, which also fixes the full table of kept
> armies in long sessions (eviction). The [v2.2.0 release](https://github.com/donschoko/age-of-performance/releases/tag/v2.2.0)
> came out on 2026-12-15, after automated tests and about 3 h 45 min of normal play without problems.
> v2.1.0 switches the world map fix off on this build, the other two fixes keep working.
> **Tooltip fix (4): use the new version 2 of `xaml-fix.py`** (2026-12-11). Version 1 (in the v2.1.0 package) breaks
> plain-text tooltips on this build; version 2 fixes that and is measured: hovering tooltips, frames over 33 ms 66–69 → 0;
> **in a large battle, frames over 80 ms 16.4 → 6.0 per minute (−63 %)**.
> If you applied version 1, simply run the new `xaml-fix.py apply` (it switches automatically) or `revert`.
> Details: [4](#4-floating-combat-texts-and-tooltips-870-bindings-per-text-created-and-destroyed-instead-of-reused).

---

## Contents

- [Goal](#goal)
- [Test system](#test-system)
- [Results at a glance](#results-at-a-glance)
- [Feedback from players](#feedback-from-players)
- [Known limitations](#known-limitations)
- [Problem areas in detail](#problem-areas-in-detail)
- [Ruled out](#ruled-out)
- [Tools used to find the causes](#tools-used-to-find-the-causes)
- [Installation](#installation)
- [Configuration](#configuration)
- [Build from source](#build-from-source)
- [Open questions and roadmap](#open-questions-and-roadmap)
- [For Triumph Studios](#for-triumph-studios)
- [Repository layout](#repository-layout)
- [License and credits](#license-and-credits)

---

## Goal

Age of Wonders 4 is **CPU-bound on its main thread** in the situations where it feels slow: panning the world map, the
late game, and large battles. The graphics card waits for the CPU. Lower graphics settings therefore barely help.

This project:

1. **measures** where the main thread spends its time (frame times, sampling profiles with call stacks, the game's own
   logs),
2. **identifies** the responsible code paths by class and function name (from RTTI, assert texts and exported symbols;
   no symbols are shipped with the game),
3. **proves** that the problems can be fixed by patching them at runtime with a hook DLL, measured before and after on
   the same save game,
4. **documents** everything so that Triumph Studios can reproduce the findings and fix them properly in the engine.

## Test system

All numbers below come from one machine. Absolute values depend on the hardware. The relative changes are what matters.

| | |
|---|---|
| CPU | AMD Ryzen 7 7435HS (8 cores / 16 threads), **boost disabled, 3.07–3.1 GHz** (a desktop CPU at 5 GHz will show smaller absolute times) |
| GPU | NVIDIA GeForce RTX 4060 Laptop GPU, driver 620.73 |
| RAM | 16 GB |
| OS | Fedora 45, CachyOS kernel 7.3 |
| Compatibility layer | Proton-CachyOS 11.0 (2026-10-15), Direct3D 12 via vkd3d-proton |
| Game | Age of Wonders 4 **v1.17004.127390** (AOW4.exe PE timestamp `0x6afc4f9b`), Noesis.dll timestamp `0x6707ea85` |
| Settings | Frame rate limit 60 fps, ShadowQuality 3, AnimationQuality 2 |
| Benchmark save | Single-player game at turn ~107, autosave right before the final battle |

The game was played on Linux through Proton. Every fix targets the game's own code, except the XInput throttle: the
XInput problem is worse under Proton, but the polling pattern behind it also goes against Microsoft's guidance on Windows
(see [XInput](#2-xinput-every-controller-slot-is-polled-every-frame)).

## Results at a glance

| # | Problem area | Where you notice it | Status | Before → after |
|---|---|---|---|---|
| 1 | Army models are destroyed and rebuilt while panning | World map stutter: 2 frames of 110–125 ms each, every few seconds of panning | **Fixed** (DLL), see [Known limitations](#known-limitations) | Frames > 80 ms per 2-minute automated pan: **14–19 → 5**; > 50 ms: 16–22 → 9; > 33 ms: 60–83 → 41; median frame time unchanged (17.5–18.4 → 18.3 ms). Build 127936 (v2.2.0, 3-minute pan): > 50 ms **9 → 0**, longest frame 76–81 → 49 ms |
| 2 | XInput: all four controller slots are polled every frame | Constant cost in every frame | **Fixed** (DLL) | **1.26 → 0.04 ms/frame** (battle), **1.51 → 0.03 ms/frame** (world map) |
| 3 | Noesis notifies *every* binding of a view model on *every* property change | Large battles (unit banners) | **Improved** (DLL) | `OnNotifyPropertyChanged` **5.01 → 2.38 ms/frame** in a large battle replay |
| 4 | Tooltip style selects its template with 145 bound DataTriggers (870 bindings per floating combat text) | Large battles (damage numbers), tooltips | **Fixed** (XAML, version 2 since 2026-12-11; version 1 broke plain-text tooltips on build 127936) | Large battle replay: frames > 80 ms **16.4 → 6.0 per minute**, > 50 ms 976 → 366, 99th percentile 76.5 → 56.0 ms, 31.4 → 33.8 fps ([data](data/tooltip-fix-battle-build127936-2026-12-11.txt)). Hovering the top bar: frames > 33 ms **66 / 69 → 0 / 0**, time over the 60 fps budget −21 % ([data](data/tooltip-fix-v2-build127936-2026-12-11.txt)). Optional outline (`--outline`, v2.3.0) on top: frames > 80 ms **5.8 → 2.9 per minute**, 33.8 → 35.4 fps ([data](data/outline-battle-build127936-2026-12-16.txt)) |
| 5 | Hitches when opening screens (city, spellbook, leader …) | 0.5–2.4 s freezes, 6–12 per turn in the late game | **Spellbook fixed** (XAML, v2.4.0), other screens open | Spellbook (late game, world map): longest frame when opening **673 → 267 ms**, when closing **347 → 154 ms** ([data](data/spellbook-fix-build127936-2026-12-16.txt)). Not fixed yet: heroes ~800 ms, arcane forge ~520 ms, armies ~505 ms, empire ~330 ms, diplomacy ~310 ms, adding to the city queue 130–180 ms ([data](data/ui-screens-build127936-2026-12-16.txt)) |
| 6 | Animation setup of dying or summoned figures runs as one long job; the main thread waits for it | Battles: 0.3–0.9 s freezes when figures die (area spells) or are summoned | **Cause found, not fixed** (no game setting helps, no low-risk patch) | One battle (~105 s): 29–36 frames > 100 ms, 10.6–12.2 s standstill; one worker computes 0.3–0.7 s while the other 11 are idle ([data](data/combat-hitch-animation-job-build127936-2026-12-16.txt)) |
| 6 | Battles: CPU-bound frame rate (UI and 3D preparation) | Large battles at ~26 fps with the GPU at 35 % | **Partly improved** by 2–4, rest open | – |
| 7 | Game start: one walk over the whole command list per texture, and a slot-by-slot search for free descriptor ranges | Freezes of 20–80 s and 9–12 s before the main menu | **Fixed** (DLL, v2.5.0) | Main menu after **67 → 35 s** ([data](data/startup-fix-build127936-2026-12-23.txt)) |

**Combined effect of fixes 2 and 3** (same save, fix 1 already active in both runs):

| Run | fps | ms/frame | XInput | `OnNotifyPropertyChanged` (incl.) | Unit banners total | Floating texts |
|---|---|---|---|---|---|---|
| Battle replay, before | 25.7 | 39.0 | 1.26 | 5.01 | 5.22 | 5.97 |
| Battle replay, after | 31.8 | 31.4 | 0.04 | 2.38 | 3.68 | 4.58 |
| World map late game, before | 39.1 | 25.6 | 1.51 | 0.19 | – | – |
| World map late game, after | 48.1 | 20.8 | 0.03 | 0.12 | – | – |

All times in ms per frame of the main thread. **About 3.8 ms/frame (≈ 10 %) in the battle and 1.5 ms/frame (≈ 6 %) on the
world map can be attributed directly to the fixes.** The rest of the fps difference comes from different content on screen:
auto-resolved battles never play out the same way twice, and hand panning differs between runs.

In a 5.5-hour session with the fix DLL, the XInput throttle answered 97.8 % of 3.5 million XInput calls, and the binding
prefilter skipped 98.8 % of 1.15 billion binding notifications. Neither caused any visible change.

## Feedback from players

First reports after the release of v2.1.0 (December 2026). These are single runs by hand on other machines and other save
games. They are less precise than the automated benchmark above, but they confirm the world map fix on very different
hardware.

| System | Test | Result |
|---|---|---|
| Linux (CachyOS, GE-Proton 11-15), Ryzen 7 7800X3D, Radeon RX 6800 XT, 3440×1440, save at turn 145 | World map panning, 1 minute | Median fps **+11.4 %**, p10–p50 +10–15 % (baseline about 35 fps). p1 and p0.1 stay in single digits with and without the DLL (see below). |
| same | Auto-resolved battle, 4 minutes | Mean fps +2.1 %, p25–p99 +2–6 % (baseline about 75 fps) |
| Windows | World map panning, by feel | Noticeably smoother: a short hitch every 10–15 s instead of every 3–5 s |

The Windows report is the **first confirmation that the DLL works on Windows**.

About the remaining hitches:

- **First builds.** The world map fix only helps when an army comes back into view. The first time an army appears after
  loading a save, its model is still built from scratch. A short pan right after loading is therefore the worst case for
  the fix, and the slowest 1 % of frames hardly changes.
- One minute of panning gives about 2,100 frames. p1 then rests on about 21 frames and p0.1 on about 2, so these values
  vary a lot between runs.
- Frames at 1–4 fps (250–1000 ms) take longer than the build spikes measured here (110–125 ms). They may be several first
  builds in one frame or something else. Finding out needs logs from an affected machine.

More reports are welcome as [issues](https://github.com/donschoko/age-of-performance/issues), ideally with
`AgeOfPerformance-status.txt` and the game's logs (`Documents/Paradox Interactive/Age of Wonders 4/Logs/*.clg`; under
Proton inside the prefix `steamapps/compatdata/1669000/pfx/drive_c/users/steamuser/`).

## Known limitations

- **World map: first builds are not covered.** An army that has never had a model since the save was loaded is still
  built from scratch when it comes into view (see above).
- **World map: full table of kept armies (fixed in v2.2.0).** The DLL keeps at most `KEEPALIVE_MAX` armies (default 256).
  With v2.1 the table was full after 50–70 minutes in a 5.5-hour session and stayed full, so from then on new armies were
  destroyed as without the fix. v2.2.0 hands the army that has been off-screen the longest back to the game instead
  (`EVICT=1`), so the fix keeps working for the armies near the camera. v2.2.0 has passed automated tests (eviction stress
  test, A/B pans, three 15-minute pans) and three play sessions (about 3 h 45 min, no crash): in an 80-minute session the
  table reached 250 armies after 75 minutes, and from then on eviction took over as intended
  ([`data/play-test-v2.2.0-2026-12-15.txt`](data/play-test-v2.2.0-2026-12-15.txt)). The memory and frame-time cost of
  512 kept armies has not been measured.
- **Multiplayer** has not been tested (see [Multiplayer](#multiplayer)).
- **Game updates.** With a new game build the world map fix and the startup fix switch themselves off until a new release supports it.
  The XInput throttle and the binding prefilter only depend on `Noesis.dll` and keep working as long as that file is
  unchanged (see [After a game update](#after-a-game-update)). **Current state (2026-12-23):** v2.2.0 and later support builds
  127390 and 127936 (v1.017.005, AOW4.exe timestamp `0x6b18160d`). The world map code of 127936 is instruction-for-instruction
  the same as in 127390, only the addresses moved (see [technical notes](docs/technical-notes.md#build-127936-what-moved)).
- **Tooltip fix (4):** version 1 (all 145 triggers) breaks plain-text tooltips on build 127936. Version 2 (2026-12-11)
  leaves the 11 triggers alone that caused this; it passed the automated top-bar test (0 of 16 broken) and the combat
  preview and a large automated battle (see [4](#4-floating-combat-texts-and-tooltips-870-bindings-per-text-created-and-destroyed-instead-of-reused)),
  and three play sessions (about 3 h 45 min) without broken tooltips.
- **Optional outline (`--outline`, v2.3.0):** measured in automated battles and checked on screenshots; not yet tested in
  normal play. It changes the look slightly, so it is off by default.
- **World map: remaining spikes.** With the fix, a few single frames of 100–170 ms remain while panning (about one per
  1.5 minutes in the automated pan). A frame probe shows that each is one slow main-loop iteration without a model build;
  the cause is open.

## Problem areas in detail

Function addresses below are relative virtual addresses (RVA) in AOW4.exe v1.17004.127390 (for build 127936 see the
[address table](docs/technical-notes.md#build-127936-what-moved)). Class names come from the
game's RTTI. The full technical details (structure offsets, call chains, disassembly notes) are in
[`docs/technical-notes.md`](docs/technical-notes.md).

### 1. World map: army models are destroyed and rebuilt while panning

**Symptom.** While panning the world map, the picture freezes briefly every few seconds: always **two consecutive frames
of 110–125 ms**, roughly every 7 seconds of continuous panning (about 16 frames over 80 ms per minute when panning by hand). Shadows and animation quality make no difference. The
game's log does not show it because it only logs main-thread stalls of 0.5 s or more.

**Cause.**
- A sampling profile (perf) during the spikes shows pure game logic on the main thread (94 % in AOW4.exe code), with the
  render thread idle. Every spike hits the same ~20 functions: skeletal animation setup (`REModelFrameSet`,
  `TGCAnimationSourceE`, `TGCAJointProcE`, `TGCACachedQuery`, `TGCAFeatherControllerE`).
- Hooks show that in every spike the main thread instantiates the **complete animation controller graph of one army model**
  (~91 animation sources, 37 feather controllers, ~420,000 bone frame accesses), each time with new objects.
- The call path: `TStrategicHexWorld` → `TGCHexMap` (frustum query over the hex cells) → `TStrategicHexCell` →
  **`TStackE::UpdateModelPresence`** (`0xe591e0`). When an army's cell leaves the view, the model is destroyed
  (`TStackE::DestroyModel`, `0xe24a20` → `TGCMViewer::DestroyView`). When it comes back, the model is rebuilt from
  scratch. In the border zone, at most one model is built per frame, which explains why the spikes come in pairs.
  Newly built models lived for a median of only 9.1 s before being destroyed again.
- In addition, **the game animates every army that has a model, visible or not**. The animation flag of a model's view
  entries is only set when the model is built. That is why simply keeping the models alive raised the normal frame time
  from 18 to 23.9 ms.

**Fix (DLL).** When an army with a model leaves the view, the hook skips the destruction and **freezes the model's
animation** while it is off-screen. When the army comes back into view, the original animation flags are restored. If
the game destroys the model for other reasons (death, merging, rebuild), the hook forgets the entry.

**Result** (automated, reproducible 2-minute pan on the benchmark save; baseline from 4 runs):

| | Baseline | Keep alive only | Keep alive + freeze (fix) |
|---|---|---|---|
| Frames > 80 ms | 14–19 | 3 | **5** (one of them a measurement artefact present in all runs) |
| Frames > 50 ms | 16–22 | 8 | **9** |
| Frames > 33 ms | 60–83 | 155 | **41** |
| Median frame time | 17.5–18.4 ms | 23.9 ms | **18.3 ms** |

The remaining spikes are armies that never had a model before (first build). These runs were made with build 127390,
with a perf recording running in parallel.

**Build 127936 (v2.2.0, 2026-12-10):** automated 3-minute pan (3 rounds × 4 directions × 15 s) from a fresh game start,
same save, no perf recording, runs alternating without and with the fix
([data](data/worldmap-ab-build127936-2026-12-10.txt)):

| | Without fix (2 runs) | With fix (2 runs) |
|---|---|---|
| Frames > 80 ms | 1 / 0 | **0 / 0** |
| Frames > 50 ms | 9 / 9 | **0 / 0** |
| Frames > 33 ms | 43 / 43 | **17 / 14** |
| Longest frame | 81 / 76 ms | **49 / 49 ms** |
| Median frame time | 16.6 ms (60 fps limit) | 16.6 ms |

The rebuild spikes are shorter on this setup than in the runs above (about 75 ms instead of 110–125 ms). Whether that
comes from the game update or from the perf recording in the older runs is not known. With the fix, about 90 armies were
kept per run and about 75 of them came back into view without a rebuild.

**15-minute pans with growing reach** (6 steps of 15/30/45/60/45/30 s per direction, so the camera keeps reaching new
areas and returning to old ones; [data](data/worldmap-longrun-build127936-2026-12-11.txt)):

| | Frames > 80 ms | > 50 ms | > 33 ms | Longest frame | Memory (RSS + swap, max) |
|---|---|---|---|---|---|
| Without fix | 21 | 27 | 104 | 132 ms | 9.1 GB |
| With fix (`KEEPALIVE_MAX=256`) | **5** | **10** | **61** | 109 ms | 8.7 GB |
| With fix, `KEEPALIVE_MAX=32` (eviction all the time) | 7 | 9 | 62 | 122 ms | 9.2 GB |

The spikes that remain with the fix come from first builds while the camera reaches new areas (step 2 is the same in all
three runs). Coming back over known areas is smooth. At most 67 armies were kept at the same time; keeping them costs no
measurable memory. With a table of 32, 48 armies were evicted without problems.

**Suggested engine fix.** Hide army models instead of destroying them, with hysteresis at the view border or a model pool.
Do not update animations of armies that are off-screen, or update them at a low rate. Alternatively, build models ahead of
the camera or spread the build over several frames.

### 2. XInput: every controller slot is polled every frame

**Symptom.** None visible. It is a constant cost in every frame.

**Cause.** The game calls `XInputGetState` for all four controller slots in every frame, including empty ones. Under Proton,
each call into `xinput1_4.dll` also calls `getenv("SteamGameId")`, and Wine's `getenv` walks the whole environment. The
result is **1.3 ms per frame in battle and 1.5 ms per frame on the world map (5.9 % of the frame)**. Microsoft explicitly
advises against this pattern on Windows too:

> "For performance reasons, don't call XInputGetState for an 'empty' user slot every frame. We recommend that you space out
> checks for new controllers every few seconds instead."
> — [Microsoft Learn: Getting Started With XInput](https://learn.microsoft.com/en-us/windows/win32/xinput/getting-started-with-xinput)

**Fix (DLL).** Once a slot reports "not connected", the hook answers for it with `ERROR_DEVICE_NOT_CONNECTED` for one
second without calling the real function. Connected controllers are polled normally in every frame. A newly connected
controller is detected within one second. Result: **1.26 → 0.04 ms/frame** (battle), **1.51 → 0.03 ms/frame** (world map).

**Suggested engine fix.** Poll empty slots every few seconds, as Microsoft recommends, or react to device arrival notifications.

### 3. UI: every binding of a view model is notified on every property change

**Symptom.** Low frame rate in large battles. The UI (Noesis GUI) takes about half of the main thread's frame time there.

**Cause.** A probe DLL counted the notifications per view-model class and property. Each unit banner view model
(`TUITacticalBannerVM`) has **~262 bindings**. In a large battle, banners report ~100 real property changes per frame
(`RelativePosition` 38, `BannerScale` 30, `IndicatorAngleDeg` 16, `ZIndex` 7), all of them genuine value changes. But
Noesis calls `BindingExpression::OnNotifyPropertyChanged` for **every** binding attached to the sender. Only inside that
call does it check whether the binding observes the changed property. The result is **~25,500 calls per frame for ~170
actual updates (99.3 % without effect)**.

**Fix (DLL).** A prefilter in front of `OnNotifyPropertyChanged` (Noesis.dll `+0x43350`) runs the same checks that the
original function runs first (source object and property symbol of each path entry). It only calls the original if it
could have an effect. The disassembly confirms that in all skipped cases the original returns without doing anything, so
the UI looks identical. Result: **5.01 → 2.38 ms/frame** in a large battle replay. The unit banners look unchanged.

**Experiment: dispatch cache (v2.3, off by default).** With the prefilter, Noesis' dispatcher still calls the handler of
every subscriber. `BINDING_DISPATCH_CACHE=1` replaces the dispatcher loop for long subscriber lists: it remembers which
subscribers can react to a property and calls only those, as long as the list is unchanged. A test mode compared every
cached dispatch with the full check: **0 mismatches** in 2.3 million dispatches (battle) and 79,000 (world map); handler
calls in battle −98 %. But the frame time did not change measurably (2 + 2 runs of the battle replay, mean 29.94 → 29.85
ms, within the spread between runs), because the cache still has to walk each list to see that it is unchanged
([data](data/dispatch-cache-build127936-2026-12-16.txt)). So it stays off; the switch is there for testing on other CPUs.

**Suggested engine fix.** Split the banner view model into smaller view models (position/scale vs. content), so that
frequently changing properties have only a few bindings attached. Alternatively, batch position updates, or use a Noesis
version or setting that dispatches property changes per property.

### 4. Floating combat texts and tooltips: 870 bindings per text, created and destroyed instead of reused

**Symptom.** Micro-stutter in large battles, about 3 times per second, at moments with lots of action.

**Cause.**
- Every floating combat text (damage numbers etc., `TUIInWorldPopupVM`) is a `UI.GC.Popup` (`Content/Title/UI/GC/Popup.xaml`)
  with **six** `ContentControl`s: background variant, four shadow copies for the outline, and the main text. All six use
  `TooltipContentControlStyle` (`Content/Title/UI/Resources/Tooltips.xaml`). That style selects its template through
  **145 DataTriggers** of the form
  `<DataTrigger Binding="{Binding (game:TooltipExtension.Type), RelativeSource={RelativeSource Self}}" Value="…">`,
  so every floating text carries **870 bindings**.
- The texts are **created and destroyed instead of reused**. Removing one text costs **~18 ms** (unregistering the
  DataTriggers ~30 %, re-evaluating bindings during teardown ~21 %), about 3 times per second in a large battle. Fading out
  changes an inherited property over the whole popup tree, 8–9 times per second at ~4 ms each.
- In total, floating texts cost **6.0 ms per frame (15 %)** in the measured battle replay before the DLL fixes, and
  4.6 ms after them.

**Fix (XAML, optional).** [`xaml-fix/xaml-fix.py`](xaml-fix/xaml-fix.py) replaces the 145 DataTriggers with equivalent
**property triggers** (`<Trigger Property="game:TooltipExtension.Type" Value="…">`). They select the same templates in the
same order with the same setters, but need no binding. This applies to all tooltips. The script backs up the original,
checks the structure and XML well-formedness, and can revert. Tooltips and floating texts looked normal in 5.5 hours of
play with build 127390 (version 1).

**Regression with build 127936 (found 2026-12-10) and version 2 (2026-12-11).** With game version v1.017.005 the
converted style (version 1, all 145 triggers) broke tooltips of type `ParsedText` (plain text, e.g. most buttons of the top
bar): they showed four black boxes under "Defense structures", "Morale:" without a value, "AND MORE". Same save, automated
test (16 top-bar icons): original file **0 of 16** broken, version 1 **11 of 16**. The cause, found by bisecting the
triggers in the same test:

- 11 of the 145 trigger values are **not members of the enum** `UI.Game.TooltipType` (`Shield`, `Tome`, `Operation`,
  `House`, `World`, `RaceTrait`, `City`, `Quest`, `UnitCombatEnter`, `Faction`, `Pickup`; the enum has the same 135 names in
  both builds). As DataTriggers they can never match, so they are dead code in the original file.
- As property triggers, some of them do match plain-text tooltips on build 127936. Converting only the first 72 triggers:
  0 of 16 broken; only the last 73: 12 of 16; all except `City`: 12 of 16; **all except these 11: 0 of 16**, combat
  preview correct.

**Version 2** of `xaml-fix.py` therefore converts 134 triggers and leaves the 11 dead ones as they are (identical behavior,
they still never match). Measured with the same save, four fresh game starts in alternating order, the 16 top-bar icons
hovered 6 times each (1.2 s each, no screenshots), 60 fps limit
([data](data/tooltip-fix-v2-build127936-2026-12-11.txt)):

| Tooltips.xaml | Frames > 25 ms | > 33 ms | 99th percentile | Longest frame | Time over 16.7 ms per minute |
|---|---|---|---|---|---|
| Original (runs 1 / 3) | 174 / 170 | 66 / 69 | 29.3 / 29.0 ms | 37 / 55 ms | 1650 / 1621 ms |
| Version 2 (runs 2 / 4) | **88 / 85** | **0 / 0** | **20.5 / 20.0 ms** | 32 / 30 ms | 1282 / 1304 ms |

**In battle** (the original reason for this fix, measured 2026-12-11): the final siege of the benchmark save, resolved
automatically and then watched as a replay (~730 s, identical every time), one fresh game start per run, alternating
order, no profiler ([data](data/tooltip-fix-battle-build127936-2026-12-11.txt)):

| Tooltips.xaml | fps | Frames > 50 ms | > 80 ms per minute | Time in frames > 50 ms | 95th / 99th percentile | Median |
|---|---|---|---|---|---|---|
| Original (3 runs) | 31.0–31.8 | 949–1008 | 16.3–16.7 | 9.6–10.1 % | 48.1 / 76.5 ms | 28.6 ms |
| Version 2 (2 runs) | **33.6–33.9** | **362–369** | **5.9–6.1** | **3.7 %** | **39.8 / 56.0 ms** | 28.2 ms |

The median frame time hardly changes: version 2 removes the spikes from creating and destroying floating texts, not the
base load of the battle. With call stacks (first 400 s of the replay) the floating texts cost 3.55 ms per frame with the
original file and 1.49 ms with version 2; the main thread needs 34.0 instead of 30.5 ms per frame.

**Suggested engine fix.** Avoid the 145 per-control bindings in `Tooltips.xaml`, e.g. with property triggers or a
template selector, and remove the 11 triggers for types that do not exist in `UI.Game.TooltipType`. Pool and reuse floating texts instead of destroying them. Draw the outline without four
shadow copies of the whole text: in the same battle (test only, version 2 applied), collapsing the copies halved the
remaining spikes again (frames > 80 ms per minute 5.6–6.1 → 2.6, one run), but the texts lose their outline; putting the
four copies under one shared effect brought nothing, because the cost is the extra elements, not the effect passes.

**Optional outline (2026-12-16): `xaml-fix.py apply --outline`.** Hides the four shadow copies in `GC/Popup.xaml` and draws
the outline as a Noesis text stroke on the main text instead (`noesis:Text.Stroke="#A8000A18"`, thickness 2; color taken
from the original shadow: dark blue, ~60 % opaque). The outline stays and looks very close to the original, a little more
even; fading out works as before. Off by default because it changes the look slightly. Same battle replay, tooltip fix
version 2 in all runs, alternating order; one run of each kind with screenshots for the visual check, two of the outline
runs also with the dropped opacity stop described below, which made no difference
([data](data/outline-battle-build127936-2026-12-16.txt)):

| Popup.xaml | fps | Frames > 33 ms | > 50 ms | > 80 ms per minute | 99th percentile |
|---|---|---|---|---|---|
| Original (3 runs) | 33.6–34.2 | 3088–3522 | 347–371 | 5.5–6.0 | 55.4–56.8 ms |
| **Outline** (3 runs) | **35.2–35.7** | **1901–2163** | **187–208** | **2.9–3.0** | **46.3–47.5 ms** |

A second idea brought nothing measurable and was dropped: a local `PopupOpacity` value on the popup's root grid, to stop
the inherited fade value from running through the whole text tree (> 80 ms per minute 5.1–5.7, same as the original).

### 5. Hitches when opening screens (spellbook fixed, rest open)

The game logs main-thread stalls of 0.5 s or more itself (`TApplication::ProcessFrame() not called for X seconds`).
Evaluation of 12 logs (15–22 Nov 2026, **2,018 hitches, 1,850 s in total**):

- **The duration per hitch is almost constant**: median 0.65 s in turns 0–19 and 0.74 s from turn 100 on. What grows with the
  game is the **number**: about 2 hitches per turn early on, **6–12 per turn from turn 40**, i.e. 5–10 s of freezes per turn.
  It is a fixed price per opened screen, not a growing computation.
- **Restarting the game does not help** (same game, same turn: old and fresh process are equal). No memory leak or
  fragmentation effect.
- 73 % of the hitches contain Noesis messages, i.e. a XAML screen is being built (city, spellbook, leader, research).
- Spellbook: `TUISpellbookScreenVM::RefreshPages` runs on the main thread, accounts for 7.5 % of all hitch time, median
  57 ms, p95 636 ms.
- Multiplayer is worse: median 0.95 s instead of 0.70 s. The main thread calls `Nakama/Main: GetUsers` in bursts (12,877 and
  42,038 calls per session). Hitches with more than 20 of these calls have a median of 1.12 s.
- Saving: `StoreHexWorld` blocks the main thread for 0.4 s per save (`CreateBlob` already runs on a worker thread).

#### Spellbook (fixed in v2.4.0)

**Symptom.** In the late game, opening the spellbook freezes the game for about 0.7 s, every time, and closing it again
for about 0.35 s. The game's own log only blames `RefreshPages` for ~53 ms of it.

**Cause.** The book shows all of its leaves stacked on top of each other (`Shared/SpellbookScreen.xaml`). Every leaf
(`Shared/SpellbookPage.xaml`) has a front and a back side with up to six spell entries each, and which side you see is
only an opacity switch. So opening the book builds the entries of **every page** (~96 in the benchmark save, each a small
tree of icons, texts and triggers), although only two pages are visible, and closing it tears them all down again. Call
stacks confirm it: 57 % of the 650 ms are Noesis building these entries, with no single hot spot.

**Fix.** `xaml-fix.py apply` wraps the entry list of each page side in a container that starts collapsed and switches
itself on, for good, as soon as the game marks that page as open (`IsFrontPageActive` / `IsBackPageActive`, which the
game already sets) or turns the leaf. Collapsed lists are not built. The same file is used by the combat spellbook.

| Late-game save, 3 + 3 runs, 10 opens each | Original | Fix |
|---|---|---|
| Longest frame when opening (median, range) | 673 ms (656–691) | **267 ms** (262–278) |
| Longest frame when closing | 347 ms (337–362) | **154 ms** (139–158) |

Combat spellbook (same page, siege battle): opening 330 → 188 ms, closing 176 → 79 ms.

It looks the same: in a pixel comparison of five views (open, next page, bookmark jump over four leaves, previous page,
back to the start; four views of the combat spellbook), original vs. fix differs no more than two original runs differ
from each other. Page turns and
bookmark jumps were also checked with the animations slowed down 8x: every turning leaf shows its content.
Data: [`data/spellbook-fix-build127936-2026-12-16.txt`](data/spellbook-fix-build127936-2026-12-16.txt).

The other screens (city, leader, research …) have not yet been profiled with call stacks (see
[roadmap](#open-questions-and-roadmap)).

### 6. Large battles: CPU-bound frame rate (partly open)

A large battle replay runs at **26–27 fps with the GPU at 35 %**, so it is CPU-bound. Breakdown of the main thread
(39.0 ms/frame, battle replay, before the DLL fixes 2 and 3):

| Part | ms/frame |
|---|---|
| Simulation incl. UI events (`TWorld`), of which unit banners 5.2 and floating texts 4.2 | 12.1 |
| Noesis view update (layout, animation, `OnLoaded`) | 6.6 |
| Scene update (`TFXDefaultRenderer` 4.3, particles 1.3) | 6.5 |
| Render preparation (octree visibility `TGCERenderItemQuery` ~2 ms, among others) | 4.9 |
| `TRERenderer` | 2.9 |
| Noesis rendering | 2.3 |
| Input (incl. XInput 1.3) | 1.7 |

**About half of the frame is UI, about one third is 3D.** The Direct3D 12 submission itself (vkd3d-proton) is negligible on
the main thread. The preparation inside the game is what costs time. Older logs also show 0.6–1 s hitches in replays right
after a figure dies (`Killing figure in slot …`, followed by `Could not find bone with name 'Reins_Root'`), which points to
a model rebuild similar to problem 1.

### 7. Game start: two loops that do the same work again and again

**Loop 1, main thread** (address in build 127936, `0xad0bd0` in 127390). Before the main menu appears, the game stands still for 20–80 s without
a single frame. The main thread spends that time in one loop of `AOW4+0xad1d50`. The function queues an `UpdateTexture`
command for every loaded texture and appends it to the **end** of a linked list. To find the end, and to add 1 to the
index of every command, it walks the whole list again **for every texture**. With up to 89,260 textures in one call that
adds up to 4.5 billion steps through memory (counted for one start plus loading a save).

The fix remembers the end of the list and adds the index offset once at the end of the call. Order, links and indices are
the same as before (checked against the original algorithm with 12,000 random call sequences, and in the game with
`TEXTURE_LIST_VERIFY=1`).

**Loop 2, render thread.** After that, a second freeze of 9–12 s remained: the main thread waits for the render thread,
which spends 98 % of its time in one function, `AOW4+0xab0870` (`0xaaf6f0` in 127390). It looks for a run of 262,144 free
slots in a bitmap. Whenever it meets a used slot, it starts again **one slot later** and checks the same slots once more.
The fix continues behind the used slot that was just found; no run that contains it can be free. The result is the same
first free range (14,400 random calls of the game's own machine code with and without the fix, both builds, 0
differences). One such search: 8.5 s → 1 ms.

| Start | Main menu after |
|---|---|
| 80 automated starts without the fix (10–23 December) | 58–81 s, median 68.5 s |
| Direct comparison, fix off | 67 s |
| Direct comparison, loop 1 fixed | 43 s |
| Both loops fixed (3 starts) | **35, 37, 35 s**, longest freeze 2.7 s |
| Both fixes switched off again, an hour later | 121 s (freezes of 73 and 12 s) |

Without the fix the length of the first freeze varies a lot from start to start (22–80 s on one day).

It is not a disk cache effect: a start with the fix read as much from the SSD as the slowest one without it, and the
start with the fix switched off came right after a fast one. The code is the same on Windows, so the fix should help there
as well, but that has not been measured. Data:
[`data/startup-fix-build127936-2026-12-23.txt`](data/startup-fix-build127936-2026-12-23.txt).

## Ruled out

| Suspect | Result |
|---|---|
| Shader / pipeline compilation | vkd3d-proton's pipeline cache did not grow during the stutter runs (0 bytes written). |
| Network, streaming | Clean network measurements during the hitches. Offline single-player runs are equally affected. |
| Memory pressure, swap, disk I/O | Pressure stall information at most 0.1 s per hitch. The panning spikes do not coincide with I/O bursts. |
| Memory leak / fragmentation | Hitch duration does not correlate with session length (Spearman 0.07) or memory use (0.03). |
| Graphics settings | Shadows 0 and AnimationQuality 0 do not change the panning spikes (AnimationQuality only lowers normal frame time slightly). |
| AI turn processing | `TAIArmyMissionGenerator` runs on worker threads. None of its time falls into a main-thread hitch. |
| Engine tunables | 67 engine switches are queried at runtime and none of them is set. The animation-related ones (`MAX_ANIMATION_UPDATES_PER_FRAME`, `WAIT_FOR_ANIMATIONS`) apply to running animations, not to the model rebuild. |
| Wine / Proton in general | Except for XInput, the hot paths are game code. Wine, vkd3d-proton and the NVIDIA driver play no role in the spikes. |

## Tools used to find the causes

| Tool | Used for |
|---|---|
| **The game's own logs** (`Documents/Paradox Interactive/Age of Wonders 4/Logs/*.clg`) and a custom parser ([`tools/clg.py`](tools/clg.py), [`tools/clg-haenger.py`](tools/clg-haenger.py)) | Binary log format decoded (message records, thread names, timestamps). Hitches ≥ 0.5 s, internal timing zones, memory statistics, turn numbers. |
| **MangoHud** | Frame time logging, enabled only for the game process via Proton's `user_settings.py` (enabling it in the launch options crashed Proton's launcher script). |
| **Linux `perf`** | Sampling profiles of the game under Wine: `cpu-clock` with context switch events, and main-thread profiles with call stacks (`--user-callchains --call-graph dwarf,65528`, works without root). |
| **Custom PE unwinder for perf data** ([`tools/perf-auswertung/stapel.py`](tools/perf-auswertung/stapel.py), [`baum.py`](tools/perf-auswertung/baum.py), [`unterbaum.py`](tools/perf-auswertung/unterbaum.py)) | perf cannot unwind Windows x64 code (no frame pointers, no DWARF). These scripts read `perf.data` directly and unwind the copied user stacks offline using the PE `.pdata`/`UNWIND_INFO` tables (a re-implementation of `RtlVirtualUnwind`). Result: call trees per frame. |
| **Memory image from `/proc/<pid>/mem`** ([`tools/speicher-dump.py`](tools/speicher-dump.py)) | AOW4.exe's code is encrypted on disk (SteamStub). The decrypted code is read from the running process for analysis only (never published). |
| **Naming without symbols** ([`benennen.py`](tools/perf-auswertung/benennen.py), [`dis.py`](tools/perf-auswertung/dis.py), binutils `objdump`) | The game ships no PDB. Functions are named via 16,340 RTTI class names and vtables, assert texts with source paths (e.g. `GCMViewDefinition.cpp`), and the 10,988 exported C++ symbols of Noesis.dll. |
| **Measurement DLL v1–v11** ([`tools/measurement-dll/`](tools/measurement-dll/), MinHook) | `version.dll` proxy with hooks on the suspected functions: call counters, timestamps, 32–64 KB stack snapshots, a list of created/destroyed model views, engine switch queries, and a Noesis UI probe (notifications per view-model class and property). |
| **Reproducible automated panning** ([`tools/schwenk-auto.py`](tools/schwenk-auto.py)) | Virtual keyboard via python-evdev (uinput) plus KWin scripts (`qdbus-qt6`) for window focus: identical WASD panning sequence in every run, so that before/after runs are comparable. |
| **Process monitors** ([`tools/pan-monitor.sh`](tools/pan-monitor.sh), [`tools/kampf-messung.py`](tools/kampf-messung.py), [`tools/stapel-aufnahme.sh`](tools/stapel-aufnahme.sh)) | Per-second I/O, page faults, swap and pipeline-cache size; start/stop of perf and MangoHud recordings around a battle replay. |
| **mingw-w64 GCC** | Building the hook DLLs on Linux. |
| **Claude Code** (Anthropic's AI coding assistant) | Helped plan the investigation, write the analysis tools and DLLs, and evaluate the measurements. |

The analysis tools are published as they were used, with German comments and output. See [`tools/README.md`](tools/README.md).

## Installation

**Requirements:** Age of Wonders 4 **v1.017.005 (build 127936)** or **v1.17004.127390** (Steam). Each part of the DLL checks
its target at startup: the world map fix checks the `AOW4.exe` build, the binding prefilter checks `Noesis.dll`. A part
whose target differs switches itself off and writes the reason to the status file; that part of the game then runs
unmodified. A new game build needs a new version of this project for the world map fix.

Get `version.dll` and `AgeOfPerformance.ini` either from the [releases page](https://github.com/donschoko/age-of-performance/releases)
(ZIP with `version.dll`, `AgeOfPerformance.ini`, `xaml-fix.py` and the license) or directly from this repository
([`bin/version.dll`](bin/version.dll), [`config/AgeOfPerformance.ini`](config/AgeOfPerformance.ini)). Build 127936 needs
v2.2.0 or later. The SHA-256 of `version.dll` is listed in [`bin/SHA256SUMS`](bin/SHA256SUMS).

### Linux / Steam Deck (Proton)

1. Open the game folder: Steam → right-click *Age of Wonders 4* → *Manage* → *Browse local files*
   (usually `~/.local/share/Steam/steamapps/common/Age of Wonders 4`).
2. Copy `version.dll` and `AgeOfPerformance.ini` into this folder, next to `AOW4.exe`.
3. Steam → *Properties* → *General* → *Launch options*: add `WINEDLLOVERRIDES="version=n,b"` in front of `%command%`, e.g.
   ```
   WINEDLLOVERRIDES="version=n,b" %command%
   ```
   Keep your other options, e.g. `WINEDLLOVERRIDES="version=n,b" gamemoderun %command%`.
4. Start the game and load a save. Then open `AgeOfPerformance-status.txt` in the game folder. It should contain:
   ```
   ... Age of Performance fix DLL v2.5.0 loaded (world map fix on, XInput throttle on, binding prefilter on, startup fix on, fast text on, pool search fix on)
   ... XInput throttle ACTIVE (disconnected slots are polled only every 1000 ms)
   ... Fast text compare ACTIVE (_wcsnicmp, towlower)
   ... Startup fix ACTIVE (AOW4+0xad1d50)
   ... Pool search fix ACTIVE (AOW4+0xab0870)
   ... Binding prefilter ACTIVE (Noesis+0x43350)
   ... World map fix ACTIVE for build 1.017.005.127936 (keep-alive on, freeze on, max. 256 armies, eviction on, ...)
   ```
   A summary follows after 2 and 5 minutes, and another one every 5 minutes after that.
5. Recommended, the XAML fixes (needs Python 3): the tooltip fix (version 2) and, since v2.4.0, the spellbook fix. Tested
   with v1.017.005 (build 127936); the tooltip fix version 2 differs from the version tested with v1.17004.127390 only in
   11 triggers that never match. The script refuses other builds. If version 1 is applied, `apply` switches it to version 2.
   ```
   python3 xaml-fix.py apply
   ```
   Use `python3 xaml-fix.py status` to check and `python3 xaml-fix.py revert` to undo. `apply --no-spellbook` applies the
   tooltip fix only (and switches an applied spellbook fix off). If the game is installed elsewhere, add
   `--game-dir "/path/to/Age of Wonders 4"`.
6. Optional, a cheaper outline for floating combat texts (since 2026-12-16, halves the remaining battle stutters; the
   outline looks very close to the original but not identical, see
   [4](#4-floating-combat-texts-and-tooltips-870-bindings-per-text-created-and-destroyed-instead-of-reused)):
   ```
   python3 xaml-fix.py apply --outline
   ```
   `apply` without `--outline` switches it off again, `revert` restores both original files.

### Windows

The DLL works on Windows the same way, because the game loads `version.dll` from its own folder first. One player has
confirmed this (see [Feedback from players](#feedback-from-players)). It was not tested on Windows during development, so
feedback via an issue is very welcome.

1. Copy `version.dll` and `AgeOfPerformance.ini` into the game folder next to `AOW4.exe`
   (usually `C:\Program Files (x86)\Steam\steamapps\common\Age of Wonders 4`). No launch options are needed.
2. Start the game and check `AgeOfPerformance-status.txt` as above.
3. Recommended XAML fixes (tooltips and spellbook): `py xaml-fix.py apply` (Python 3 required), or
   `py xaml-fix.py apply --outline` to add the cheaper outline; see the Linux steps.

### Uninstall

Delete `version.dll`, `AgeOfPerformance.ini` and `AgeOfPerformance-status.txt` from the game folder. On Linux, also remove
`WINEDLLOVERRIDES="version=n,b"` from the launch options. Revert the XAML fixes (tooltips, spellbook, outline) with `xaml-fix.py revert`,
or let Steam restore the original files (*Properties* → *Installed files* → *Verify integrity of game files*).

### Multiplayer

The fixes only change local presentation (model visibility, UI bindings) and controller polling. Multiplayer has **not been
tested**. To be safe, disable the DLL before playing multiplayer. Either remove `version.dll`, or on Linux put
`AOP_DISABLE=1` in front of the launch options.

### After a game update

- The world map fix and the startup fix detect the new build and switch themselves off. The status file says *"World map fix NOT active:
  unknown game build (update?)"* (v2.1: *"different game build"*). Supporting a new build usually only means finding
  the moved functions again: take a memory image of the running game (`tools/speicher-dump.py`), then
  `tools/perf-auswertung/build-abgleich.py <old image> <new image> <rva> …` finds them and shows any changed instruction. The XInput throttle and the binding prefilter stay active as long as `Noesis.dll` is
  unchanged.
- Run `xaml-fix.py status`. It shows the game build and warns if the converted `Tooltips.xaml` is in place on an untested
  build or if version 1 is still applied. If tooltips look wrong after an update, run `xaml-fix.py revert` (or verify the
  game files in Steam). The script refuses to apply the change on untested builds and to change a file whose structure
  differs from what it expects. The spellbook fix and the outline (`--outline`) are only applied to the exact known
  original of `SpellbookPage.xaml` and `Popup.xaml`; after an update that changes these files, `apply` leaves them alone.

## Configuration

`AgeOfPerformance.ini` (next to the DLL, read once at game start). Without the file, all fixes are on with these defaults.

| Setting | Default | Meaning |
|---|---|---|
| `KEEPALIVE` | `1` | World map fix: keep army models that leave the view instead of destroying them (`0` = off) |
| `FREEZE` | `1` | Freeze the animation of kept models while they are off-screen. `0` costs about +33 % frame time. |
| `KEEPALIVE_S` | `-1` | Time limit in seconds for keeping a model (`-1` = unlimited) |
| `KEEPALIVE_MAX` | `256` | Maximum number of kept armies (at most 512) |
| `EVICT` | `1` | When the table is full, hand the army that has been off-screen the longest back to the game (`0` = keep no new ones, as in v2.1) |
| `XINPUT_THROTTLE` | `1` | Poll disconnected controller slots only every `XINPUT_PAUSE_MS` (`0` = off) |
| `XINPUT_PAUSE_MS` | `1000` | Pause in milliseconds for disconnected slots |
| `BINDING_PREFILTER` | `1` | Skip binding notifications that cannot have an effect (`0` = off) |
| `BINDING_DISPATCH_CACHE` | `0` | Experimental (v2.3): for long subscriber lists, call only the bindings that can react (`1` = on; needs `BINDING_PREFILTER=1`). No errors in tests, but no measurable gain, see [3](#3-ui-every-binding-of-a-view-model-is-notified-on-every-property-change) |
| `TEXTURE_LIST` | `1` | Startup fix (v2.5): queue textures without walking the whole command list for each of them (`0` = off) |
| `POOL_SEARCH` | `1` | Pool search fix (v2.5): skip behind a used slot instead of testing the same slots again when the renderer looks for a free range (`0` = off) |
| `FAST_TEXT` | `1` | Fast text compare (v2.5): handle ASCII characters without the locale functions of the C runtime (`0` = off) |
| `DISPATCH_VERIFY` | `0` | Test mode for the option above: check every cached dispatch against the full check and report mismatches in the status file (slower) |

Environment variable `AOP_DISABLE=1` disables the whole DLL.

## Build from source

Requirements: `x86_64-w64-mingw32-gcc` (Fedora: `mingw64-gcc`, Debian/Ubuntu: `gcc-mingw-w64-x86-64`) and git.

```
git clone --recursive https://github.com/donschoko/age-of-performance.git
cd age-of-performance
./build.sh
```

The result is `bin/version.dll`. The build is reproducible (no timestamps, no absolute paths). `build.sh` prints the SHA-256,
which should match [`bin/SHA256SUMS`](bin/SHA256SUMS) when built with the same compiler (GCC 16.2.1, Fedora MinGW).

## Open questions and roadmap

Planned or open, roughly in order of priority:

- **Cost of 512 kept armies** (memory and frame time). In 15-minute pans the table never held more than 67 armies; in an
  80-minute play session it reached 250 after 75 minutes (see [Known limitations](#known-limitations)).
- **Floating texts: reuse instead of rebuild.** Pool the popups or make their teardown cheaper (~18 ms per removed text,
  ~3 per second). The outline (four shadow copies per text) costs about half of the remaining battle spikes with version 2;
  the text stroke of `xaml-fix.py apply --outline` (since 2026-12-16) removes that cost and keeps an outline, but it is
  optional because the look changes slightly.
- **Other UI elements with the same pattern**, e.g. other often-created UI parts with many `RelativeSource Self` DataTriggers.
- **Hitches when opening screens (5)**: the spellbook is fixed (v2.4.0). Next: the city screen (recruiting and building:
  130–180 ms per click in the late game), the other top-bar screens (empire tree, arcane forge, diplomacy, heroes) and
  casting spells; army movement on the world map. Where the time goes in the heroes, forge, armies, empire and diplomacy
  screens: [data](data/startup-fix-build127936-2026-12-23.txt).
- **Loading a save (~12 s, late game)**: a single thread is busy for 10 of these 12 s, recalculating cities, structures,
  units and diplomacy. The time is spread over many functions. One avoidable part: a table of mesh names is rebuilt on
  every load by matching every name against every pattern (~1.3 s). The startup fixes do not change the loading time.
- **3D preparation in battles**: FX renderer lists (4.3 ms), octree visibility queries, particles.
- **Battle replays**: hitches after a figure dies (suspected model rebuild, as on the world map), and at the start and end
  of a replay.
- **World map: first builds** of armies that never had a model (the remaining spikes). Find out whether part of the build
  work repeats for every army with the same model template (a cache would help) or whether only building ahead of the
  camera or spreading the build over several frames is possible.
- **Multiplayer**: `Nakama GetUsers` bursts on the main thread, test the DLL in multiplayer.
- **Saving**: `StoreHexWorld` on the main thread (0.4 s per save).
- **Windows cross-check**: one player confirmed that the DLL works on Windows. Still open: the same benchmark under
  Windows, with Windows Performance Analyzer or Superluminal.
- **More hardware**: results from other CPUs (especially desktop CPUs with boost) are welcome as issues.

## For Triumph Studios

All findings refer to **AOW4.exe v1.17004.127390** and **Noesis.dll timestamp `0x6707ea85`**. The world map code of
v1.017.005 (build 127936) is unchanged apart from its addresses, so finding 1 applies to it as well. Summary of the suggested
engine-side fixes, ordered by effort:

| # | Where | Suggested change | Measured potential on the test system |
|---|---|---|---|
| 2 | XInput polling | Poll empty slots every few seconds (Microsoft's recommendation) | 1.3–1.5 ms per frame, everywhere |
| 4 | `Resources/Tooltips.xaml`, `TooltipContentControlStyle` | Avoid 145 `DataTrigger`s with `RelativeSource Self` binding per control (property triggers), and drop the 11 triggers for types that are not in `UI.Game.TooltipType` | 804 fewer bindings per floating text; large battle: frames > 80 ms −63 %, +8 % fps; hovering tooltips: frames > 33 ms 66–69 → 0 |
| 3 | `TUITacticalBannerVM` and its XAML | Fewer bindings on frequently changing view models (split the view model), or per-property dispatch | 2.6 ms per frame in large battles |
| 1 | `TStackE::UpdateModelPresence` / `DestroyModel`, `TGCMViewer` | Hide or pool army models instead of destroying them. Do not animate off-screen armies. | Panning spikes of 2 × 110–125 ms, 14–19 per 2 minutes → 5 |
| 4 | Floating texts (`TUIInWorldPopupVM`, `GC/Popup.xaml`) | Reuse popups; draw the outline without four shadow copies of the text | up to ~5 ms per frame in large battles; without the copies battle frames > 80 ms −55 % on top of fix 4 |
| 5 | `Shared/SpellbookPage.xaml` | Build the spell entries of a page only when the page is open or turning (all leaves are stacked, so every opening built ~96 entries for 2 visible pages) | Opening the spellbook 673 → 267 ms, closing 347 → 154 ms (late game) |
| 7 | Texture commands (`AOW4+0xad1d50` in build 127936) | Append in one step: keep a pointer to the last command and correct the indices once, instead of walking the whole list per texture | Main menu ~24 s earlier (67 → 43 s) |
| 7 | `EVirtualPoolT::Allocate` (`AOW4+0xab0870` in build 127936; five more instances) | When a used slot is found, continue the search behind it instead of one slot after the last start | One search 8.5 s → 1 ms, main menu another ~8 s earlier (43 → 35 s) |
| 7 | Loading a save: `GCMLibraryMeshName` table (`AOW4+0x80dbf0` in build 127936) | Keep the table between two loads, or index the names instead of matching all names against all patterns | ~1.3 of 12 s per load |
| 5 | Screen opening (`TUI…ScreenVM`), `Nakama GetUsers`, `StoreHexWorld` | Profile with symbols (we cannot) | 5–10 s of freezes per turn in the late game |

Details for developers: [`docs/technical-notes.md`](docs/technical-notes.md). The text of the forum bug report:
[`docs/bug-report.md`](docs/bug-report.md). The benchmark save is available on request. Raw measurement data
(MangoHud frame times, evaluation outputs) is in [`data/`](data/).

## Repository layout

```
bin/            version.dll (fix DLL, release build) and SHA256SUMS
config/         AgeOfPerformance.ini (settings template)
src/            Source of the fix DLL (fix.c, proxy stubs, export definitions)
xaml-fix/       xaml-fix.py (tooltip fix, spellbook fix, optional outline; no game files included)
docs/           technical-notes.md (for developers), bug-report.md (forum post)
data/           Selected measurement data (frame time CSVs, evaluation outputs)
tools/          Analysis tools and the measurement DLL source, as used (German comments)
third_party/    MinHook (git submodule)
build.sh        Builds bin/version.dll
```

## License and credits

- This project: [MIT License](LICENSE).
- [MinHook](https://github.com/TsudaKageyu/minhook) by Tsuda Kageyu (BSD 2-Clause), used for the function hooks.
- Measurements with [MangoHud](https://github.com/flightlessmango/MangoHud) and Linux `perf`.
- Developed with the help of [Claude Code](https://claude.com/claude-code).
- *Age of Wonders 4* is developed by Triumph Studios and published by Paradox Interactive. All trademarks belong to their
  owners. This repository contains no game files or game code.
