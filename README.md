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

> **Game update v1.017.005 (build 127936, 2026-12-08):** the world map fix switches itself off with this build until a
> new release supports it. The XInput throttle and the binding prefilter keep working (they only depend on `Noesis.dll`,
> which the update did not change). **Do not use the tooltip fix (4) with this build: it breaks plain-text tooltips.**
> If you applied it, run `xaml-fix.py revert` or let Steam verify the game files. Details: [Known limitations](#known-limitations).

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
| 1 | Army models are destroyed and rebuilt while panning | World map stutter: 2 frames of 110–125 ms each, every few seconds of panning | **Fixed** (DLL), see [Known limitations](#known-limitations) | Frames > 80 ms per 2-minute automated pan: **14–19 → 5**; > 50 ms: 16–22 → 9; > 33 ms: 60–83 → 41; median frame time unchanged (17.5–18.4 → 18.3 ms) |
| 2 | XInput: all four controller slots are polled every frame | Constant cost in every frame | **Fixed** (DLL) | **1.26 → 0.04 ms/frame** (battle), **1.51 → 0.03 ms/frame** (world map) |
| 3 | Noesis notifies *every* binding of a view model on *every* property change | Large battles (unit banners) | **Improved** (DLL) | `OnNotifyPropertyChanged` **5.01 → 2.38 ms/frame** in a large battle replay |
| 4 | Tooltip style selects its template with 145 bound DataTriggers (870 bindings per floating combat text) | Large battles (damage numbers), tooltips | **Withdrawn** for build 127936: breaks plain-text tooltips (see [4](#4-floating-combat-texts-and-tooltips-870-bindings-per-text-created-and-destroyed-instead-of-reused)). Worked in 5.5 h of play with 127390, effect never measured | – |
| 5 | Hitches when opening screens (city, spellbook, leader …) | 0.5–2.4 s freezes, 6–12 per turn in the late game | **Open** | – |
| 6 | Battles: CPU-bound frame rate (UI and 3D preparation) | Large battles at ~26 fps with the GPU at 35 % | **Partly improved** by 2–4, rest open | – |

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
- **World map: the table of kept armies fills up in long sessions.** The DLL keeps at most `KEEPALIVE_MAX` armies
  (default 256). In a 5.5-hour session the table was full after 50–70 minutes and stayed full until the end. From then on,
  armies that leave the view are destroyed as without the fix, so the world map fix only works for the armies already
  kept. Raising `KEEPALIVE_MAX` to 512 delays this, but its memory and frame-time cost has not been measured. Planned for
  the next version: release the longest-kept army instead of keeping no new ones.
- **Multiplayer** has not been tested (see [Multiplayer](#multiplayer)).
- **Game updates.** With a new game build the world map fix switches itself off until a new release supports that build.
  The XInput throttle and the binding prefilter only depend on `Noesis.dll` and keep working as long as that file is
  unchanged (see [After a game update](#after-a-game-update)). **Current state (2026-12-10):** game v1.017.005
  (build 127936, AOW4.exe timestamp `0x6b18160d`) is not yet supported by the world map fix. XInput throttle and binding
  prefilter ran normally with it for 30 minutes (98 % and 96–99 % of the calls skipped).
- **Tooltip fix (4) withdrawn** for build 127936: it breaks plain-text tooltips (see [4](#4-floating-combat-texts-and-tooltips-870-bindings-per-text-created-and-destroyed-instead-of-reused)).

## Problem areas in detail

Function addresses below are relative virtual addresses (RVA) in AOW4.exe v1.17004.127390. Class names come from the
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

The remaining spikes are armies that never had a model before (first build).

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
play with build 127390. **The performance effect has not been measured.**

**Regression with build 127936 (found 2026-12-10).** With game version v1.017.005 the converted style breaks every tooltip
of type `ParsedText` (plain text, e.g. most buttons of the top bar). Instead of the text, an empty unit tooltip appears:
four black boxes under "Defense structures", "Morale:" without a value, "AND MORE", "Inspect". Tooltips with their own
type (unit cards, resources, combat preview, hero overview, map hexes) are not affected. Same save, same automated test
(16 top-bar icons hovered one after another): original file **0 of 16** broken, converted file **11 of 16**. The update did
not change `Tooltips.xaml` or `Noesis.dll`, but it changed `AOW4.exe` and `DotNetBindings.dll`, so the difference lies in
how the game code creates or reuses tooltips. The cause is not known yet. The broken tooltips show the template of the
`Unit` trigger, so a property trigger probably keeps a stale match when the type switches to `ParsedText` (unverified).
`xaml-fix.py` now refuses to apply the change on any build other than the tested one.

**Suggested engine fix.** Avoid the 145 per-control bindings in `Tooltips.xaml`, e.g. with property triggers or a
template selector. Property triggers worked with build 127390 but not with 127936 (see above), so this needs a check on the
engine side. Pool and reuse floating texts instead of destroying them. Draw the outline with one effect instead of four
shadow copies.

### 5. Hitches when opening screens (open)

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

These hitches have not yet been profiled with call stacks (see [roadmap](#open-questions-and-roadmap)).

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

**Requirements:** Age of Wonders 4 **v1.17004.127390** (Steam). Each part of the DLL checks its target at startup: the
world map fix checks the `AOW4.exe` build, the binding prefilter checks `Noesis.dll`. A part whose target differs switches
itself off and writes the reason to the status file; that part of the game then runs unmodified. A new game build needs a
new release of this project for the world map fix. With v1.017.005 (build 127936) only the world map fix is off.

Download `AgeOfPerformance-v2.1.0.zip` from the [releases page](https://github.com/donschoko/age-of-performance/releases). It contains `version.dll`,
`AgeOfPerformance.ini`, `xaml-fix.py`, and the license. The SHA-256 of `version.dll` is listed in
[`bin/SHA256SUMS`](bin/SHA256SUMS).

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
   ... Age of Performance fix DLL v2.1.0 loaded (world map fix on, XInput throttle on, binding prefilter on)
   ... XInput throttle ACTIVE (disconnected slots are polled only every 1000 ms)
   ... Binding prefilter ACTIVE (Noesis+0x43350)
   ... World map fix ACTIVE (keep-alive on, freeze on, max. 256 armies, ...)
   ```
   After 5 minutes a summary line follows, and another one every 5 minutes after that.
5. Optional, the tooltip fix (needs Python 3). **Only for v1.17004.127390.** Do not use it with v1.017.005 (build 127936)
   or later: it breaks plain-text tooltips there. The script refuses other builds.
   ```
   python3 xaml-fix.py apply
   ```
   Use `python3 xaml-fix.py status` to check and `python3 xaml-fix.py revert` to undo. If the game is installed elsewhere,
   add `--game-dir "/path/to/Age of Wonders 4"`.

### Windows

The DLL works on Windows the same way, because the game loads `version.dll` from its own folder first. One player has
confirmed this (see [Feedback from players](#feedback-from-players)). It was not tested on Windows during development, so
feedback via an issue is very welcome.

1. Copy `version.dll` and `AgeOfPerformance.ini` into the game folder next to `AOW4.exe`
   (usually `C:\Program Files (x86)\Steam\steamapps\common\Age of Wonders 4`). No launch options are needed.
2. Start the game and check `AgeOfPerformance-status.txt` as above.
3. Optional tooltip fix: `py xaml-fix.py apply` (Python 3 required). **Only for v1.17004.127390**, see the Linux steps.

### Uninstall

Delete `version.dll`, `AgeOfPerformance.ini` and `AgeOfPerformance-status.txt` from the game folder. On Linux, also remove
`WINEDLLOVERRIDES="version=n,b"` from the launch options. Revert the tooltip fix with `xaml-fix.py revert`, or let Steam
restore the original file (*Properties* → *Installed files* → *Verify integrity of game files*).

### Multiplayer

The fixes only change local presentation (model visibility, UI bindings) and controller polling. Multiplayer has **not been
tested**. To be safe, disable the DLL before playing multiplayer. Either remove `version.dll`, or on Linux put
`AOP_DISABLE=1` in front of the launch options.

### After a game update

- The world map fix detects the new build and switches itself off. The status file says *"World map fix NOT active:
  different game build (update?)"*. The XInput throttle and the binding prefilter stay active as long as `Noesis.dll` is
  unchanged.
- Run `xaml-fix.py status`. It shows the game build and warns if the converted `Tooltips.xaml` is in place on a build
  other than the tested one. With build 127936, run `xaml-fix.py revert` (or verify the game files in Steam). The script
  refuses to apply the change on untested builds and to change a file whose structure differs from what it expects.

## Configuration

`AgeOfPerformance.ini` (next to the DLL, read once at game start). Without the file, all fixes are on with these defaults.

| Setting | Default | Meaning |
|---|---|---|
| `KEEPALIVE` | `1` | World map fix: keep army models that leave the view instead of destroying them (`0` = off) |
| `FREEZE` | `1` | Freeze the animation of kept models while they are off-screen. `0` costs about +33 % frame time. |
| `KEEPALIVE_S` | `-1` | Time limit in seconds for keeping a model (`-1` = unlimited) |
| `KEEPALIVE_MAX` | `256` | Maximum number of kept armies (at most 512) |
| `XINPUT_THROTTLE` | `1` | Poll disconnected controller slots only every `XINPUT_PAUSE_MS` (`0` = off) |
| `XINPUT_PAUSE_MS` | `1000` | Pause in milliseconds for disconnected slots |
| `BINDING_PREFILTER` | `1` | Skip binding notifications that cannot have an effect (`0` = off) |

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

- **World map: full table of kept armies (next version).** When the table is full, release the longest-kept army instead
  of keeping no new ones (see [Known limitations](#known-limitations)). Measure the memory and frame-time cost of 256 and
  512 kept armies.
- **Support for game build 127936**: new addresses and target bytes for the world map fix, then a new release.
- **Tooltip fix (4) after the update**: find out why property triggers break `ParsedText` tooltips with build 127936
  (variants can be checked with the automated top-bar test), then measure the effect with the same benchmark as for
  fixes 2 and 3.
- **Floating texts: reuse instead of rebuild.** Pool the popups or make their teardown cheaper (~18 ms per removed text,
  ~3 per second). A further XAML change (one outline effect instead of four shadow copies) would change the look slightly
  and is therefore only an option.
- **Other UI elements with the same pattern**, e.g. other often-created UI parts with many `RelativeSource Self` DataTriggers.
- **Hitches when opening screens (5)**: profile with call stacks (spellbook `RefreshPages`, city and leader screens).
  Check whether the first opening is more expensive than later ones (pre-warming would then help).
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

All findings refer to **AOW4.exe v1.17004.127390** and **Noesis.dll timestamp `0x6707ea85`**. Summary of the suggested
engine-side fixes, ordered by effort:

| # | Where | Suggested change | Measured potential on the test system |
|---|---|---|---|
| 2 | XInput polling | Poll empty slots every few seconds (Microsoft's recommendation) | 1.3–1.5 ms per frame, everywhere |
| 4 | `Resources/Tooltips.xaml`, `TooltipContentControlStyle` | Avoid 145 `DataTrigger`s with `RelativeSource Self` binding per control. Property triggers worked with 127390 but break `ParsedText` tooltips with 127936, so this needs a check in the engine | 870 fewer bindings per floating text; teardown cost not measured |
| 3 | `TUITacticalBannerVM` and its XAML | Fewer bindings on frequently changing view models (split the view model), or per-property dispatch | 2.6 ms per frame in large battles |
| 1 | `TStackE::UpdateModelPresence` / `DestroyModel`, `TGCMViewer` | Hide or pool army models instead of destroying them. Do not animate off-screen armies. | Panning spikes of 2 × 110–125 ms, 14–19 per 2 minutes → 5 |
| 4 | Floating texts (`TUIInWorldPopupVM`, `GC/Popup.xaml`) | Reuse popups, one outline effect | up to ~5 ms per frame in large battles |
| 5 | Screen opening (`TUI…ScreenVM`), `RefreshPages`, `Nakama GetUsers`, `StoreHexWorld` | Profile with symbols (we cannot) | 5–10 s of freezes per turn in the late game |

Details for developers: [`docs/technical-notes.md`](docs/technical-notes.md). The text of the forum bug report:
[`docs/bug-report.md`](docs/bug-report.md). The benchmark save is available on request. Raw measurement data
(MangoHud frame times, evaluation outputs) is in [`data/`](data/).

## Repository layout

```
bin/            version.dll (fix DLL, release build) and SHA256SUMS
config/         AgeOfPerformance.ini (settings template)
src/            Source of the fix DLL (fix.c, proxy stubs, export definitions)
xaml-fix/       xaml-fix.py (tooltip fix, no game files included)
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
