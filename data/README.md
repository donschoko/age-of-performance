# Measurement data

Selected raw data behind the numbers in the [README](../README.md). All runs use the benchmark save (single player,
turn ~107) on the test system described in the README. The evaluation outputs (`*.txt`, `*.log`) are in German, as produced
by the tools in [`../tools/`](../tools/).

## Frame times (MangoHud CSV, one row per frame)

| File | Run | Configuration |
|---|---|---|
| `mangohud/AOW4_2026-11-23_11-52-47.csv` | Automated 2-minute world map pan | **Baseline** (measurement DLL v4.1, counters only, no fix) |
| `mangohud/AOW4_2026-11-23_12-36-49.csv` | Same pan | Keep alive only (v7): fewer spikes, but median 23.9 ms |
| `mangohud/AOW4_2026-11-23_14-15-52.csv` | Same pan | **Keep alive + freeze** (v10, logic of the world map fix) |
| `mangohud/AOW4_2026-12-05_11-56-22.csv` | World map 180 s (hand panning) + battle replay 400 s | Fix DLL v1 (world map fix only) = "before" for fixes 2 and 3 |
| `mangohud/AOW4_2026-12-05_12-24-26.csv` | Same sequence | Fix DLL v2 (world map fix + XInput throttle + binding prefilter) = "after" |

Columns: `fps, frametime` (ms), CPU/GPU load and temperatures, memory, `elapsed` (ns since recording start). The panning
phases of the automated runs: 20 s idle, then left/right/down/up for 15 s each, twice. `schwenk-auto-v10.log` contains the
timestamps of the v10 run.

## Evaluation outputs

| File | Content |
|---|---|
| `haenger-alle.csv` | All main-thread hitches ≥ 0.5 s from 12 game logs (15–22 Nov 2026): session, game ID, time, duration, turn, memory statistics, last log message before the hitch |
| `kampf-perf-1.txt`, `kampf-perf-2.txt` | Battle replay profiles (perf, flat): per-module and per-function time per frame, large and small battle |
| `kampf-teilsysteme-1.txt` | Battle replay: time per subsystem (UI, renderer, particles …) |
| `kampf-noesis-1.txt`, `kampf-noesis-2.txt` | Noesis.dll functions by time per frame |
| `ui-sonde-1.txt` | UI probe (measurement DLL v11): binding notifications per view-model class and property, per frame |
| `fix-status-v2-2026-12-05.txt` | Status file of the fix DLL v2 in a 5.5-hour session (German messages of the pre-release version): share of throttled XInput calls and skipped binding notifications |
| `tooltip-regression-2026-12-10.txt` | Tooltip fix (4) with game build 127936: automated hover test of the 16 top-bar icons, converted vs. original `Tooltips.xaml` (11 of 16 vs. 0 of 16 broken) |
| `tooltip-fix-v2-build127936-2026-12-11.txt` | Tooltip fix (4) version 2: bisection of the triggers that break plain-text tooltips, and frame times while hovering the top bar (original vs. version 2) |
| `tooltip-fix-battle-build127936-2026-12-11.txt` | Tooltip fix (4) version 2 in a large battle replay: frame times (original vs. version 2), main-thread breakdown, outline test variants, paging check |
| `worldmap-ab-build127936-2026-12-10.txt` | World map fix v2.2.0 on build 127936: 3-minute automated pans with and without the fix |
| `worldmap-eviction-stress-2026-12-10.txt` | World map fix v2.2.0: eviction stress test with a tiny table (`KEEPALIVE_MAX` 8 and 32) |
| `worldmap-longrun-build127936-2026-12-11.txt` | World map fix v2.2.0: 15-minute pans with growing reach, with and without the fix |
| `play-test-v2.2.0-2026-12-15.txt` | Play test of v2.2.0 and tooltip fix version 2: three normal sessions (~3 h 45 min), status file of the 80-minute session (eviction kicks in after 75 minutes) |
| `outline-battle-build127936-2026-12-16.txt` | Optional outline (`xaml-fix.py apply --outline`) in the large battle replay: original vs. outline vs. opacity stop, 9 runs |
| `startup-fix-build127936-2026-12-23.txt` | Startup fix and fast text compare (v2.5.0): cause, times to the main menu with and without the fix, consistency checks; profile of the top-bar screens and combat spell timings |
| `dispatch-cache-build127936-2026-12-16.txt` | Experimental dispatch cache (v2.3.0, off by default): test mode results (0 mismatches) and frame times off/on/off/on |

Not included: perf recordings (several GB, they contain stack memory of the game process), memory images of the game
(game code), game logs with account data.
