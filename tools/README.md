# Analysis tools

The tools used for the investigation, **published as they were used**: comments, messages and output are in German, and
several scripts contain addresses specific to AOW4.exe v1.17004.127390. They are here for transparency and to make the
measurements reproducible, not as a polished toolkit. Linux only.

Requirements: Python 3, Linux `perf`, MangoHud, binutils (`objdump`), for the automation python-evdev (uinput access) and
KDE Plasma (KWin scripts via `qdbus-qt6`). The game runs under Proton. Scripts find the game with `pgrep -f "^AOW4\.exe( |$)"`
(Wine renames the main thread, so `pgrep -x AOW4.exe` does not work).

Working folders (created next to the scripts, ignored by git): `messungen/` (recordings) and `dump/` (memory image).

## Game logs

| Script | Purpose |
|---|---|
| `clg.py` | Parser for the binary `.clg` logs of the game (format in [`docs/technical-notes.md`](../docs/technical-notes.md)) |
| `clg-haenger.py [LOG …]` | Hitches ≥ 0.5 s, turn numbers, memory statistics, internal timings → `messungen/haenger-alle.csv` |

## Recording

| Script | Purpose |
|---|---|
| `perf-aufnahme.sh [s]` | perf recording of all threads (cpu-clock 999 Hz, context switches), plus thread list and `/proc/<pid>/maps` |
| `stapel-aufnahme.sh [s] [NAME]` | perf recording of the main thread with stack copies (`--user-callchains --call-graph dwarf,65528`) |
| `kampf-messung.py [--stapel NAME] [--max s]` | Battle replay recording: starts perf and the MangoHud log, stops on `touch .kampf-stopp` |
| `schwenk-auto.py` | Reproducible world map pan via a virtual keyboard (WASD), with perf and the MangoHud log |
| `pan-monitor.sh [s]` | Per-second I/O, page faults, swap and vkd3d-proton cache size of the game process |
| `terminal-vorne.py` | Brings the terminal back to the front after a measurement (KWin script) |
| `speicher-dump.py` | Reads the decrypted AOW4.exe image from `/proc/<pid>/mem` → `dump/AOW4-mem.bin` + `dump/maps.txt` (for your own analysis only; never redistribute it) |
| `mangohud-messung.conf` | Example MangoHud configuration (set `output_folder`) |

## Evaluation (`perf-auswertung/`)

| Script | Purpose |
|---|---|
| `stapel.py` | perf.data reader and offline unwinder for Windows x64 code (`.pdata`/`UNWIND_INFO`), used by `baum.py`/`unterbaum.py` |
| `baum.py <stapel-*.data> [--mh CSV] [--wurzel 0x1008c0]` | Call tree per frame: inclusive/exclusive time per function, with names. `--spitzen MS` / `--ohne-spitzen MS`: only spike or only normal frames; `--aktion run.log:name` (2026-12-16): only samples in the windows after UI actions |
| `unterbaum.py <data> <module> <rva>` | What runs below one function |
| `auswertung.py <perf.data> <mangohud.csv>` | Spike frames vs. normal frames: which functions run only in spikes |
| `benennen.py <dump> <result.pkl>` | Names functions via RTTI, assert texts and call references |
| `dis.py <rva>` | Disassembly of the memory image with names (RTTI methods, strings, Noesis imports) |
| `index-bauen.py <dump>` | Builds the function/RTTI/caller index (`<dump>.idx.pkl`) that `dis.py`, `baum.py` and `benennen.py` use |
| `build-abgleich.py <old dump> <new dump> <rva> …` | After a game update: finds functions of the old build in the new one (instructions compared with call/jump targets and RIP-relative addresses masked) |
| `aufrufkette.py`, `hook-auswertung.py`, `views-auswertung.py` | Evaluation of the measurement DLL's stack snapshots, counters and view lists |
| `mh-phasen.py <csv> …` | Frame time statistics per panning phase |
| `kampf-perf.py`, `teilsysteme.py`, `noesis-profil.py`, `replay-ereignisse.py`, `ui-sonde.py` | Battle replay evaluations (per subsystem, Noesis functions, log events, UI probe) |
| `ui-aktionen.py <run.log> … [--einzeln] [--fenster 2.8]` | (2026-12-16) Frame times after UI actions: the run log has lines `HH:MM:SS AKTION <epoch> <name>` and names its MangoHud CSV (folder: `AOP_MANGOHUD_DIR`, default `messungen/mangohud`); longest frame and time over the 60 fps budget per action |
| `mhzeit.py` | Exact start time of a MangoHud CSV (file creation time in ns, fallback: file name), used by `baum.py` and `ui-aktionen.py` |
| `bildvergleich.py [--box x1,y1,x2,y2] A… -- B…` | Pixel comparison of screenshots of two variants: A–A and B–B (noise) against A–B (used for the spellbook fix) |
| `start-sampler.py OUT.csv [s]` / `--auswertung OUT.csv` | Game start: CPU time and state per thread, bytes read, every 0.5 s from the start of AOW4.exe |

Scripts that need the memory image look for `../dump/AOW4-mem.bin`, or for the path in the environment variable `AOP_DUMP`.

## Measurement DLL (`measurement-dll/`)

Source of the measurement DLL v11 (`version.dll` proxy, MinHook): call counters, timestamps, stack snapshots, view
lists, engine switch queries, the world map fix logic of v10, and the Noesis UI probe. **Not for normal play.** It writes
large files (up to several MB per second). Build with `measurement-dll/build.sh`. At runtime it uses the folder in the
environment variable `AOP_MEASURE_DIR` (a Windows path, e.g. `Z:\home\<user>\age-of-performance\tools`) or its own folder.
It reads `aow4hook.ini` there and writes to `messungen\hook\<start time>\`.
