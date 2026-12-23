# Technical notes

Developer-level details behind the findings in the [README](../README.md). Everything here was derived without debug
symbols, from sampling profiles, hooks, RTTI names, assert texts and exported symbols. Names in the form `TClass::vfN` mean
"virtual function slot N of the vtable of `TClass`". The method name is unknown in those cases.

## Build identification

| Module | PE TimeDateStamp | Notes |
|---|---|---|
| AOW4.exe | `0x6afc4f9b` (2026-11-17) | v1.17004.127390, 41.7 MB, preferred image base `0x140000000`, `DYNAMIC_BASE`, PDB referenced (`c:\.workspace\artifacts_steam\AOW4.pdb`) but not shipped. `.text` is SteamStub-encrypted on disk (`.bind` section) and decrypted at the entry point. |
| Noesis.dll | `0x6707ea85` (2024-10-10) | 10,988 exported C++ symbols, no RTTI (classes via the 1,328 exported vtables `??_7…@6B@`). |
| AOW4.exe (update) | `0x6b18160d` (2026-12-08) | v1.017.005.127936, Steam build 27234441. Changed: `AOW4.exe`, `DotNetBindings.dll`, many content files and four XAML files (`OptionsScreen`, `IntroScreen`, `SectorLabelEconomy.dict`, `StrategicOperationLaunchScreen`). Unchanged: `Noesis.dll`, `Tooltips.xaml`. World map code unchanged apart from its addresses (see below). |

All AOW4.exe addresses below are **RVAs in build 127390**. Under Wine the image is loaded at its preferred base, so the
virtual address is `0x140000000 + RVA`. Noesis addresses are RVAs in Noesis.dll.

### Build 127936: what moved

Compared on 2026-12-10 with a memory image of the new build (`tools/perf-auswertung/build-abgleich.py`: candidates from
`.pdata` with similar length, instructions compared after masking call/jump targets and RIP-relative addresses). Every
function the world map fix touches or relies on has **identical instructions** in both builds, including all structure
offsets (`+0x378`, `+0x100`/`+0x64`, `+0xe0`, `+0x148`/`+0x150`, `+0x1e1`). Only the addresses moved:

| Function | 127390 | 127936 |
|---|---|---|
| `TStackE::UpdateModelPresence` | `0xe591e0` | `0xe5b130` |
| `TStackE::DestroyModel` | `0xe24a20` | `0xe26b00` |
| Model build (called from `UpdateModelPresence`) | `0xe13820` | `0xe158b0` (one assert line number changed: `0xe54` → `0xe59`) |
| View release `0x7ec090` (`V+0x150 == 0` → `DestroyView`) | `0x7ec090` | `0x7ed1f0` |
| `TGCMViewer::DestroyView` | `0x7e7370` | `0x7e84d0` |
| Animation selection (reads `I+0x1e1`) | `0x809720` | `0x80a870` |
| View build, sets `I+0x1e1` (`GCMObject.cpp`) | `0x7f3af0` | `0x7f4c40` |
| `TStackE` vftable (RTTI, primary, offset 0, no derived classes) | `0x1c9e768` | `0x1ca3c18` |

The call targets inside `UpdateModelPresence` map one to one (`0x8203c0`→`0x821510`, `0xe54330`→`0xe56280`,
`0x769e90`→`0x76aed0`, build, destroy).

Engine: Triumph's Creator engine. Source paths found in assert texts: `AoW\AoWC`, `AoW\Game`, `Creator\GC`, `Creator\RE`
(rendering), `Creator\EK` (kernel/memory).

## Measurement setup

- **Frame times:** MangoHud, enabled only for the game process (Proton `user_settings.py` with `MANGOHUD=1` and
  `MANGOHUD_CONFIG=…,log_interval=0`). One CSV row per frame.
- **Sampling profiles:** Linux `perf record -e cpu-clock` at 999 Hz with `--switch-events` (all threads), and main-thread
  profiles at 249 Hz with `--user-callchains --call-graph dwarf,65528` (registers plus a 64 KB copy of the user stack per
  sample, works with `perf_event_paranoid=2`). perf cannot unwind MSVC x64 code, so the stacks are unwound offline by
  [`tools/perf-auswertung/stapel.py`](../tools/perf-auswertung/stapel.py) using `.pdata`/`UNWIND_INFO` of the loaded PE
  modules (module bases from `/proc/<pid>/maps`). With 64 KB stack copies, 97 % of the samples unwind to the frame root
  `TApplication::vf19` (RVA `0x1008c0`). With 32 KB it was 85 %.
- **Naming:** the decrypted image was read from `/proc/<pid>/mem`. Functions are named via RTTI (16,340 class names),
  vtable slots, assert texts with source file names, string references, and Noesis exports.
- **Hooks:** a `version.dll` proxy (AOW4.exe imports `VERSION.dll`) with MinHook. Hooks are installed only after the
  SteamStub decryption, when the expected bytes are present at the target address.
- **Reproducible panning:** a fixed WASD sequence through a virtual uinput keyboard (20 s idle, then left/right/down/up
  15 s each, twice). The arrow keys do not move the AoW4 camera.
- **Benchmark save:** single player, turn ~107, autosave before the final battle. Battles were measured as replays of
  auto-resolved battles. Auto-resolve results differ after every reload, so battle comparisons use per-event or per-frame
  costs, not 1:1 repetitions.

## The game's log format (`.clg`)

Logs are in `Documents/Paradox Interactive/Age of Wonders 4/Logs/Game*.clg` (binary). Records:

- `MSG ` + u32 length (= catlen + msglen + 41) + u64 µs since start + u64 thread ID + u32 level + u32 ? + u32 catlen +
  u32 msglen + category + text.
- `TNAM` records map thread IDs to names (u64 t, u64 tid, u32 length, name).
- The start time is the file's creation time (accurate to 1 s).
- `Tech/Timing: TApplication::ProcessFrame() not called for X seconds` is logged for main-thread stalls of **0.500 s or
  more** (shortest value in 2,034 entries). Shorter stutter is invisible in the log.
- `Tech/Memory` contains a memory statistic every ~30 s (working set, pagefile usage, mimalloc reserved/committed).

## 1. World map: army model rebuild

### Spike signature

- Panning causes pairs of frames of 110–125 ms. The main thread runs 0.88 cores during a spike, 94 % of it in AOW4.exe
  code. The render thread drops from 0.28 to 0.05 cores and the task threads from 3.5 to 1.0 cores.
- Functions found almost only in spike frames, for example RVA `0x89f7ea` (inside `REModelFrameSet`, 8.4 % of spike samples
  vs. 0.04 % in normal frames), `0xb58040`, `0x650ea0`, `0x790630`, `0x8f80d4`, `0x651d90`.
- Named via assert texts and RTTI: `REModelFrameSet.h` (bone frames), `TGCAnimationSourceE::vf36` (`0x8d0900`),
  `TGCAJointProcE::vf33` (procedural joints, `GCAJointProc.cpp`), `TGCAChainAnimationQuery`,
  `TGCAFeatherControllerE::vf36` (`0x90d190`), `TGCAModelAnimationQuery`/`TGCACachedQuery::vf16` (`0x8c3a20`,
  `GCACachedQuery.h`), quaternion and matrix code (`EQuat.cpp`, `EMatrixDefault.inl`).
- Hook counts: in every spike, `TGCAnimationSourceE::vf36` is called for ~91 different objects (variant: 106), plus 37
  feather controllers and ~420,000 `REModelFrameSet` accesses (`0x89f7c0`). In normal frames the count is 0. The objects
  are new every time (8,010 different addresses in 150 s). One model is built per spike frame. Return address of the
  calls: `0x8c295c`.
- Stack snapshots show the recursive instantiation of the **animation controller graph** (`GCAnimationManager` "Initiating
  a new controller", controller chain Steering → Shuffle → TagRelay → TemplateLayer → Follow …, ~240 levels of recursion).

### Build path

`TGCWorld::vf21` → `0x7edf90` → **`0x809720`** (`GCMViewer.cpp` update loop) → `0x60c310` (job dispatcher, parallel for)
→ `0x60c000` → `0x6084c0` → **`0x80f250`** (per-view update, `GCMViewDefinition.cpp`, assert *"Animations are still active
while we're invalidating!"*) → animation graph build.

- `0x80f250` runs for ~2,375 views per frame, all called from `0x8098d9` on the main thread (17.4 million calls in 140 s).
  The rebuild goes through the second caller `0x6084f0` (job runner calling a `std::function`): 554 rebuilds in 140 s,
  187 different views, almost all built **once** when they come into view.
- `0x809720` loops over all views (`[r14+0x90]`, count `[r14+0x98]`). Views with flag bits at `+0x158` (`0x7e` or `0x80`) or
  `+0x159` bit 0 are put into a list (global at `0x26481d8`, count at `0x26481e8`) and processed in a parallel-for over the
  job dispatcher (lambda vtable `0x1b79b68`). A large view is a single job, executed by the main thread itself. That is
  why the spike is serial.
- Tunables read in `0x809720` through `0x6083c0`/`0x608480` from a name/value store at `[0x2641d60]+0x238`:
  `MAX_ANIMATION_UPDATES_PER_FRAME` (75/125/200 depending on animation quality) and `WAIT_FOR_ANIMATIONS` (bool, default 0).
  They belong to the second parallel-for (running animations), not to the rebuild. 67 engine switches are queried in
  total, none of them is set in the shipped configuration (`PFX_MAX_THREADS` = 9001, for example).

### Destroy path

`TStrategicHexWorld::vf22` → `TGCHexMap::vf19` (`0x784fe0`, frustum/octree search) → `0x793730` → `0x78c110`/`0x7911d0`
(cells in a rectangle, `GCHexMap.cpp`) → `TStrategicHexCell::vf42` (`0x102b0f0`) → **`TStackE::UpdateModelPresence`**
(`0xe591e0`) → **`TStackE::DestroyModel`** (`0xe24a20`) → `0x7ec090` → **`TGCMViewer::DestroyView`** (`0x7e7370`: finds the
view in `[viewer+0x90]`, `RemoveAt` `0x607dc0`, destructor `0x7dba20(view, 0)`, free `0x506270`).

All 23 large rebuilds in one run were destroyed later through exactly this path (return address `0x7ec0e2`), some of them
after only 0.2–1.6 s (flickering at the view border). Median lifetime of new views: 9.1 s.

### `TStackE::UpdateModelPresence(stack)` (`0xe591e0`)

- `has = [stack+0x378] != 0` (army model).
- `z = [[stack+0x100]+0x64]`: visibility state of the army's hex cell: 2 = in view, 1 = border, 0 = outside.
- `want = (z == 2)`. At `z == 1` an existing model is kept, and a new one is only built if a per-frame budget
  (`[0x8203c0(stack)+0x2a50] < 1`) allows it. That allows at most one build per frame at the border, hence the spike pairs.
  `[stack+0x2d8] != 0` forces a model. `0xe54330(stack, 0)` (probably fog of war / visibility) and the player byte
  `[0x769e90(stack)+0x28] != 0xff` must also match.
- `want && !has` → `0xe13820` (build). `!want && has` → `0xe24a20` (destroy).

### Why keeping models alive alone is expensive

- Army view: `V = [[stack+0x378]+0xe0]`. `[V]` is the viewer pointer. Animation entries are `I = [V+0x148][j]`, with the count
  at `[V+0x150]`. `0x7ec090(handle)`: if `V+0x150 == 0`, `DestroyView`, otherwise `V+0x158 |= 1` (deferred).
- Animation selection (`0x8099b8` ff.): entry `I` is animated if `[I+0x1dc] == [viewer+0x14]` and `[I+0x1e1] != 0` and the
  callback `[I+0x198]` agrees. The result goes to `I+0x1e2`, transitions via `I+0x108`/`[I+0xd0]`.
- `I+0x1e1` is only set when the view is built (`GCMObject.cpp`, `0x7f3af0`). `[I+0x1dc]` is a viewer/scene ID
  (`0x7ed610`), not a frame stamp. **So every existing army model is animated every frame, visible or not.** Keeping 30 more
  models alive raised `REModelFrameSet` accesses from ~0.8 to ~7 million per second and the median frame time from 18.0
  to 23.9 ms.

### The fix (see [`src/fix.c`](../src/fix.c))

- Hook on `UpdateModelPresence`: if the army has a model and `z == 0`, skip the original (the model stays), remember the
  entries `I` of its view and their `I+0x1e1` values, and set `I+0x1e1 = 0` (frozen). When the army is in view again
  (`z != 0`), restore the original values, but only if model, view and entries are still the same objects. Then the
  original runs.
- Hook on `DestroyModel`: forget the entry (death, merge, rebuild), write nothing back.
- Limit: 256 kept armies by default (`KEEPALIVE_MAX`). In a 5.5-hour session the limit was reached after ~70 minutes.
  No crashes and no stuck animations were noticed in about 15 hours of normal single-player play with the fix active.
- **Why the table filled up (measured 2026-12-10):** the game calls `UpdateModelPresence` for kept armies all the time
  (29,159 calls in the first ~70 s of panning with 8 kept armies, about 390 per second at 60 fps, i.e. roughly once per
  frame per kept army), so the calls do not stop.
  An entry only leaves the table when its army comes back into view (`z != 0`), dies or is rebuilt. Armies the camera
  never returns to stay in the table forever.
- **v2.2: eviction instead of stopping.** When a new army leaves the view and the table is full, the entry with the oldest
  time stamp (= the army that has been off-screen the longest) is removed: its animation flags are restored, and the
  original `UpdateModelPresence` is called for that army, so the game decides with its own rules and destroys the model
  (`z == 0`) or keeps it (border, forced). Before that, the entry is checked: `[stack]` must still be the `TStackE`
  vftable and `[stack+0x378]` the same model. A destroyed army fails this check, because the destructor writes the base
  class vftables and the game's allocators (dlmalloc, rpmalloc, mimalloc) store their free-list link in the first word;
  such entries are only forgotten. If the first army seen does not carry the expected vftable at all, eviction switches
  itself off (status file). All reads go through `ReadProcessMemory`, so a stale pointer cannot crash the hook. The call
  happens outside the lock, because the original may call the (hooked) `DestroyModel`.
- Stress test with `KEEPALIVE_MAX=8` (build 127936, 3-minute pan, the 5-minute summary covers its first ~70 s):
  44 armies kept, 18 came back into view, 18 evicted, no stale entries; no crash during the whole pan.
- 15-minute pan with `KEEPALIVE_MAX=32` (build 127936): 260 times kept, 180 came back into view, 48 evicted, no stale
  entries, no crash; spikes almost as low as with 256 (see README). With 256 the table never held more than 67 armies,
  because the pan pattern keeps returning to known areas. Memory cost of kept armies: not measurable (RSS + swap 8.7–9.2 GB
  in all runs, with or without the fix).

| Run (automated 2-minute pan) | > 80 ms | > 50 ms | > 33 ms | Median |
|---|---|---|---|---|
| Baseline (4 runs) | 14–19 | 16–22 | 60–83 | 17.5–18.4 ms |
| Keep alive, no freeze | 3 | 8 | 155 | 23.9 ms |
| Keep alive + freeze | 5 | 9 | 41 | 18.3 ms |

Remaining spikes: 3 first builds (armies that never had a model) and 1 rebuild of unknown cause. One 217 ms frame at the
end of each run (also present in the baseline) comes from the window focus change of the measurement script.

## 2. XInput

- AOW4.exe imports `XINPUT1_4.dll` statically and calls `XInputGetState` for all four user slots every frame.
- Under Proton, `xinput1_4.dll` calls `getenv("SteamGameId")` on every call (part of Proton's Steam overlay support). Wine's
  `getenv` compares the whole environment block case-insensitively. More than half of the XInput time is spent there.
- Cost: 1.26 ms/frame in a large battle replay, 1.51 ms/frame (5.9 %) on the late-game world map.
- Fix: inline hook on `xinput1_4!XInputGetState`. After a slot returns `ERROR_DEVICE_NOT_CONNECTED`, the hook returns that
  value for `XINPUT_PAUSE_MS` (1000 ms) without calling the original. Connected slots are not affected.
- Microsoft's own guidance: *"For performance reasons, don't call XInputGetState for an 'empty' user slot every frame."*
  ([Getting Started With XInput](https://learn.microsoft.com/en-us/windows/win32/xinput/getting-started-with-xinput))

## 3. Noesis binding fan-out

### Internals (Noesis.dll `0x6707ea85`)

- `BindingExpression::OnNotifyPropertyChanged(this, sender, args)` at `+0x43350` is called for **every** binding
  expression attached to the sender, for every notification. Only inside does it check whether the notified property
  is bound:
  - Path entries at `[this+0x50]`, count `[this+0x58]`, 0x30 bytes each: source object at `+0`, property at `+0x10`
    (its symbol at `+8`).
  - `PropertyChangedEventArgs` = the property symbol at `+0`. Symbol 0 means "all properties". The indexer symbol is
    compared at `+0x433eb` (`cmp ebx, [rip+…]` → global at `+0x41ad5c`).
  - On a hit, it calls `+0x42e00` (not exported): set the target again (target object `[this+0x18]`, target dependency
    property `[this+0x20]`, DP name = symbol `[dp+0x10]`).
- `DependencyObject::NotifyPropertyChanged` (`+0x1b760`): the 6th argument says whether the value changed.
- Symbol names: `SymbolManager::GetString` (`+0xb2f0`) reads the table `[Noesis+0x417890][id]`.
- The fan-out dispatcher itself (`+0x2dba5`) costs only 0.1 ms/frame. The time is spent in `OnNotifyPropertyChanged`
  itself and in the real target updates (~0.85 ms).

### Probe results (large battle replay, 816 s, 26 fps)

| View model | Notifications per frame | Bindings per instance | Calls per frame | Effective |
|---|---|---|---|---|
| `TUITacticalBannerVM` (unit banners) | ~100 (`RelativePosition` 38, `BannerScale` 30, `IndicatorAngleDeg` 16, `ZIndex` 7), 97–100 % real value changes | ~262 | ~25,500 | ~170 (0.7 %) |
| `TUIInWorldRisingPopupVM` (floating texts) | `FadeValue` ~6 (~160 µs each, target `Grid.PopupOpacity`); `ContentControl.Type` 1.4/frame at 0.5 ms (template switch) | | | |

Notifying code in the game: `TGCNoesisBaseVM::vf5` (`+0x44`) ← `0x3768d0` / `0x3724b0` / `0x3c0980` (banner update), and
`TUIInWorldRisingPopupVM::vf7` ← `0x2706e0` (floating texts). There are **no redundant notifications**: the values really
change. The waste is the fan-out to all bindings.

### The fix

A hook on `+0x43350` (after checking the module timestamp, the 16 entry bytes, and that the indexer comparison at `+0x9b`
points to `+0x41ad5c`) only calls the original if `args` is null, the symbol is 0 or the indexer symbol, or a path entry
has `source == sender` and `property == null || property.symbol == notified symbol`. In all other cases the disassembly
shows that the original performs the same comparisons, a reference count getter and an idempotent type registration, and
returns without effect. Measured: 5.01 → 2.38 ms/frame (inclusive) in the battle replay, 98.7–98.8 % of calls skipped.

### Dispatch cache (v2.3, `BINDING_DISPATCH_CACHE`, experimental, off by default)

With the prefilter, most of the remaining binding cost in battle is the prefilter itself (~1.06 ms per frame): Noesis'
dispatcher still calls the handler of every subscriber, and the prefilter has to read every `BindingExpression`
(scattered in memory) to find out that ~99 % have nothing to do.

- Dispatcher: `+0x2db60` is the `Invoke` of the multicast delegate behind `PropertyChanged`. `[delegate+8]` = list object:
  reference count `[+8]` (interlocked), "invoking" counter `[+0x10]` (16 bit), pending removals `[+0x12]`, entry array
  `[+0x18]`, count `[+0x20]`. Entries are 32 bytes: `[+0]` stub vftable, `[+8]` target object, `[+0x10]` member function.
  The original loop calls `[vftable+0x28](entry, sender, args)` for every entry; afterwards, if the invoking counter drops
  to 0 and removals are pending, it compacts the list (`+0x1d5f0`), and it releases the list when the reference count
  reaches 0 (`[vftable+0x20]`). A subscriber removed during a dispatch is only emptied (its entry gets another vftable).
- Binding entries are recognised by the stub vftable `+0x2b0170` and the function `+0x43350`. Every other entry is always
  called.
- The hook replaces the loop for lists of 32 or more entries on the UI thread (the thread that loaded the DLL). Per
  (list, sender, property symbol) it remembers which entries can react: non-binding entries, and binding entries for which
  the prefilter test says "needed". The cache entry is only reused if the list is unchanged: same count, same entry
  array, and the same fingerprint over (vftable, target) of all entries, so any subscription change, removal or
  reallocation makes it fall back to the full check. Symbol 0, the indexer symbol, more than 8 reacting entries, or
  more than 65,535 entries always go to the original. Reference count, invoking counter, compaction and release follow
  the original exactly.
- Test mode `DISPATCH_VERIFY=1`: on every cache hit, all entries that the cache leaves out are checked with the full
  test; a mismatch would be counted and reported in the status file. Results (build 127936, 2026-12-16): battle replay
  (15 min) 2,379,997 long dispatches, 94.8 % from the cache, 2,257,183 checked, **0 mismatches**, 613 million handler
  calls saved; world map pan (5 min) 79,988 long dispatches, 98.5 % from the cache, 78,788 checked, **0 mismatches**.
- Frame times (battle replay, cache off/on/off/on, [data](../data/dispatch-cache-build127936-2026-12-16.txt)): prefilter
  calls 628 / 619 million → 10.4 / 10.3 million per 15 min (−98 %), but mean frame time 29.78 / 30.09 → 29.81 / 29.88 ms,
  fps 33.6 / 33.2 → 33.6 / 33.5, frames > 80 ms per minute 5.4 / 5.5 → 6.2 / 5.9: **no measurable gain**. The fingerprint
  still walks every entry of every list (~20,000 entries per frame, about as many as the prefilter used to see), so only
  the indirect call and the scattered read of the `BindingExpression` are saved. The ~1.06 ms per frame attributed to the
  prefilter in the call stacks of 2026-12-11 does not show up as frame time. A real saving would need a cheap way to know
  that a list is unchanged (e.g. a version counter in Noesis' add/remove), which only the engine can provide.

## 4. Floating combat texts and tooltips

- Every floating text is a `UI.GC.Popup` (`Content/Title/UI/GC/Popup.xaml`) with six `ContentControl`s in
  `TooltipContentControlStyle` (`Content/Title/UI/Resources/Tooltips.xaml`, lines 632–1087 in this build): collapsed
  background variant, four shadow copies with `TintEffect` (±1 px, the outline) and the main text, each in its own
  `ItemsControl`.
- The style selects the template with 145 `DataTrigger`s bound to `(game:TooltipExtension.Type)` with
  `RelativeSource Self` → 870 bindings per floating text.
- Teardown chain: `UICollection<UIElement>::Remove` → `ItemContainerGenerator::OnItemRemoved` → `ContentPresenter::OnDestroy`
  → destructor `TUIInWorldPopupV::vf0` → recursive `OnDestroy` of the tree, including `ItemsPresenter::InvalidateItemsHost`,
  `DataTrigger::UnregisterBindings` with re-evaluation and `ItemCollection::Reset`. Cost **~18 ms per removed text**
  (median 4 samples per block at 249 Hz, max. 37 ≈ 150 ms), ~3 removals per second in a large battle.
- Inside the teardown (subtree of Noesis `+0x33050`): `DataTrigger::UnregisterBindings` 30 %,
  `BindingExpression::OnDependencyPropertyChanged` 21 %, `DataTrigger::FindValue` 12 % (self),
  `ItemsPresenter::InvalidateItemsHost` 54 % (inclusive).
- Fading: `FadeValue` → inherited property `Grid.PopupOpacity` → `UpdateInheritedProp` over the whole popup tree,
  8–9 times per second at ~4 ms.
- Creation: `ApplyTemplate` / `Grid::OnInit` → `TUIInWorldPopupV::vf7` during layout and `OnLoaded`, ~2–3 ms per frame.
  Popup management in the game around `0x3c4600`.
- Fix 4 (XAML): `<DataTrigger Binding="{Binding (game:TooltipExtension.Type), RelativeSource={RelativeSource Self}}" Value="X">`
  → `<Trigger Property="game:TooltipExtension.Type" Value="X">`, same order, same setters. Applied with
  [`xaml-fix/xaml-fix.py`](../xaml-fix/xaml-fix.py). Original SHA-256 `a3296285…`, converted `f41e6e7e…`. The game reads the
  XAML files loosely from the `Content` folder at startup.

### Regression of fix 4 with build 127936 (2026-12-10) and version 2 (2026-12-11)

- Symptom (version 1, all 145 triggers converted): tooltips of type `ParsedText` (13 type assignments in
  `Strategic/TopBarScreen.xaml` alone, plain-text buttons elsewhere) show a wrong template with an empty data context:
  four placeholder boxes (`SmallEmptyDefenseStructure`) under `INTERFACE@TEXT@DEFENSE_STRUCTURES`, "Morale:", "AND MORE".
  Typed tooltips are correct. The game log shows no Noesis error for it. (The note of 2026-12-10 assumed the `Unit`
  template; the bisection below shows that keeping `Unit` as a DataTrigger does not help.)
- Reproduction: benchmark save, world map, hover the 16 icons of the top bar one after another (~2.2 s each), detect the
  black boxes automatically (16×16 blocks with all pixels ≤ 6 of 255). Original `Tooltips.xaml`: 0 of 16 broken,
  version 1: 11 of 16 (2026-12-10). The update changed neither `Tooltips.xaml` nor `Noesis.dll`, only `AOW4.exe` and
  `DotNetBindings.dll`.
- The enum `UI.Game.TooltipType` (its member names are stored as one string list after `UI.Game.TooltipType` in
  `.rdata`) has the same 135 names in both builds. 11 trigger values of the style are **not** among them: `Shield` (#3),
  `Tome` (#31), `Operation` (#40), `House` (#45), `World` (#46), `RaceTrait` (#51), `City` (#95), `Quest` (#99),
  `UnitCombatEnter` (#112), `Faction` (#114), `Pickup` (#122) (# = position among the 145 triggers; `ParsedText` is #0).
- Bisection with the automated test (one fresh game start per variant):

  | Converted triggers | Broken top-bar tooltips |
  |---|---|
  | all 145 (version 1, 2026-12-10) | 11 of 16 |
  | all except `ParsedText` | 12 of 16 |
  | all except `Unit` | 12 of 16 |
  | #0–71 only | 0 of 16 |
  | #72–144 only | 12 of 16 |
  | all except `City` | 12 of 16 |
  | **all except the 11 values not in the enum (version 2)** | **0 of 16**, combat preview correct |

  So some of the property triggers with values outside the enum match `ParsedText` tooltips on build 127936 (perhaps the
  failed string-to-enum conversion yields 0 = `ParsedText`; with the first half only, the later `ParsedText` handling still
  wins, but that part is a guess). As DataTriggers these 11 compare the bound enum value with a name it can never have.
- Version 2 (`xaml-fix.py`, 2026-12-11) leaves these 11 as DataTriggers, exactly as in the original, and converts the
  other 134. Converted SHA-256 `72c77e2a…`. It reads the PE TimeDateStamp of `AOW4.exe` and applies only to `0x6afc4f9b`
  and `0x6b18160d`; a version-1 file is detected and replaced, starting from the backed-up original.
- Effect (same save, alternating order o/v/o/v, 6 rounds over the 16 top-bar icons, 1.2 s hover + 0.6 s away each, no
  screenshots, MangoHud, 60 fps limit, 12,600 frames per run): frames > 33 ms 66 / 69 → 0 / 0, > 25 ms 174 / 170 → 88 / 85,
  99th percentile 29.3 / 29.0 → 20.5 / 20.0 ms, time over 16.7 ms 1650 / 1621 → 1282 / 1304 ms per minute, mean CPU load
  34.0 → 32.6 %. Data: `data/tooltip-fix-v2-build127936-2026-12-11.txt`.

### Fix 4 in battle (build 127936, 2026-12-11)

- Benchmark: the final siege of the benchmark save (turn 113), automated: attack → automatic battle (~25 s) → battle report
  → "watch replay" (730–745 s, identical every run) → close → victory screen → quit without saving. Winning writes the
  game's own victory save each time; the turn 113 save is checked by SHA-256 after every run. Phase: replay start + 5 s
  to replay end − 1 s, MangoHud frame times, one fresh game start per run.
- Frame times without profiler, alternating order (3 × original, 2 × version 2): frames > 80 ms per minute 16.3–16.7 →
  5.9–6.1, frames > 50 ms 949–1008 → 362–369, time spent in frames > 50 ms 9.6–10.1 % → 3.7 %, 99th percentile 75.5–77.3 →
  55.9–56.1 ms, fps 31.0–31.8 → 33.6–33.9, median 28.2–29.0 → 28.0–28.3 ms.
- Call stacks (perf, first 400 s of the replay, root `TApplication::vf19` `0x100860`), ms per frame original → version 2:
  main thread 34.0 → 30.5, floating texts (`TUIInWorldPopupVM`) 3.55 → 1.49, Noesis view (`TGCNoesisUIView::vf22`)
  5.36 → 4.50, unit banners (`TTacticalUnitBannerRecord`) 3.85 → 3.95, FX renderer 4.29 → 4.12, renderer 2.87 → 2.55,
  Noesis rendering 2.14 → 2.06.
- Frames > 50 ms with version 2 (229 frames): ~62 ms of main-thread CPU time, every area roughly twice its average cost
  (banners 7.5, Noesis view 11.6, FX 7.4 ms); no single cause, CPU clock constant. About 4.4 GB of swap was in use during
  the battle (16 GB RAM, game ~8 GB resident).
- Unit banners are now the largest UI item. `AOW4+0x3773f0` raises "ShowCollapsed", "OnScreen", "RelativePosition" and
  "IndicatorAngleDeg" only when the value changes, but in a replay the camera moves, so the positions change every frame.
  Each notification goes to all ~262 bindings of the banner view model; the prefilter of fix 3 (`version.dll+0x1340`)
  itself costs ~1.06 ms per frame there. "BannerPropertyIcon" (`0x373860` → `0x141ac60`) recomputes the property icon of
  every banner every frame: ~0.85 ms.
- Outline test (`GC/Popup.xaml`, test variants only, version 2 applied in all runs, one run each): collapsing the four
  shadow `ItemsControl`s: frames > 80 ms per minute 5.7 → 2.6, > 50 ms 401 → 199, 99th percentile 57.7 → 47.3 ms, 32.9 →
  34.7 fps, but no outline (visibly less contrast on bright ground). The four copies under one shared `TintEffect`
  (a `Grid` with `Grid.Effect` around them): 5.6 per minute, no gain. The cost is the four extra element trees per text
  (template, layout, teardown), not the effect passes.
- Paging is not the cause of the spikes: sampled once per second, major page faults stay at 2–12 per second and the main
  thread's system time at ~33 ms per second, with and without frames > 50 ms; user time ~865 ms per second (~87 % busy),
  although 1–2 GB of the game were swapped out.

### Optional outline (2026-12-16, `xaml-fix.py apply --outline`)

- `GC/Popup.xaml`, branch "Outline": four `ItemsControl`s, each with an `ItemsControl.Effect` = `noesis:TintEffect
  Color="#00004466"` and the text shifted by ±1 px, then the main text in a fifth `ItemsControl`. The game code only looks
  up `TooltipContainer` (background variant); none of the shadow element names occur in `AOW4.exe`.
- `--outline`: the four shadow `ItemsControl`s get `Visibility="Collapsed"` (their effects removed), the main text
  `ItemsControl` gets `noesis:Text.Stroke="#A8000A18" noesis:Text.StrokeThickness="2"` (`TextElement.Stroke`, inherited
  by the text blocks of the template). Color measured from the original shadow pixels: dark blue, ~60 % opaque. The script
  only changes the known original (SHA-256 `226f13db…`, same file in builds 127390 and 127936) and checks the result
  against the known SHA-256 (`1e2dac7a…`).
- Measured in the same battle replay (tooltip fix version 2 in all runs, 3 + 3 runs, alternating): frames > 80 ms per
  minute 5.5–6.0 → 2.9–3.0, > 33 ms 3088–3522 → 1901–2163, > 50 ms 347–371 → 187–208, 99th percentile 55.4–56.8 →
  46.3–47.5 ms, 33.6–34.2 → 35.2–35.7 fps ([data](../data/outline-battle-build127936-2026-12-16.txt)). Screenshots: the
  stroke outline is visible on every text and close to the original look; fading works; no new Noesis errors in the log.
- Not effective: a local value `local:Popup.PopupOpacity="1"` on the root grid of the popup. `PopupOpacity` is an
  inherited property set from `{Binding FadeValue}` on the grid above every floating text
  (`Shared/WorldElementScreen.xaml`), so every fade step runs through the whole text tree; inside the popup it is only read
  via `FindAncestor` on the popup itself. Cutting the inheritance below the popup changed nothing measurable (5.1–5.7 per
  minute vs. 5.5–6.0), with or without the outline.

## 5. Battle frame breakdown

Large battle replay (siege, `Siege_City_Tier3`, snow), 25.7 fps, main thread 39.0 ms/frame, frame root
`TApplication::vf19` (`0x1008c0`), inclusive times:

| Path | ms/frame |
|---|---|
| `TGCGameSession::vf32` → `TWorld::vf21` (simulation incl. UI events) | 12.1 |
| … via `TPlayerManager::vf25` → `GCNoesisBroadcastManager` → `TGCNoesisEventListener::vf16`: unit banners (`TTacticalUnitBannerRecord`, "BannerScale"/"ShowCollapsed") | 5.2 |
| … floating texts (`TUIInWorldPopupVM`) | 4.2 |
| `TGCNoesisUIView::vf22` (Noesis layout, animation, `OnLoaded`) | 6.6 |
| `TGameSession::vf35` (scene update: `TFXDefaultRenderer::vf16` 4.3, particles 1.3) | 6.5 |
| `TFrontend::vf45` (render preparation, octree visibility `TGCERenderItemQuery` ~2) | 4.9 |
| `TRERenderer::vf2` | 2.9 |
| Noesis rendering | 2.3 |
| `TIEPCInputManager::vf31` (input, incl. XInput 1.3) | 1.7 |

Totals over all paths: floating texts 6.0 ms (15 %), banners 5.2 ms (13 %), XInput 1.3 ms. Noesis code as the leaf
function: 40 % of the samples. `d3d12core` (vkd3d-proton) on the main thread: practically 0.

Late-game world map (39.1 fps, 25.6 ms/frame, frame rate limit 60): simulation/UI events 5.1, render preparation 4.3, Noesis
view 3.0, scene update 2.7, Noesis rendering 2.1, input 2.0 (XInput 1.5), renderer 1.5 ms.

Older battle logs (22 replays) show 0.6–1.05 s hitches starting right after `Killing figure in slot: …`, followed by
`Could not find bone with name 'Reins_Root' for a TransformController` and
`Attempted to spawn a prop with a prop resource, but the resource was NULL`. That suggests a model rebuild after a figure dies,
similar to the world map. Not yet profiled.

## 6. Hitches when opening screens

From 12 logs (2,018 hitches ≥ 0.5 s, 1,850 s):

- Constant duration (median 0.65 s at turns 0–19, 0.74 s from turn 100; Spearman duration~turn 0.12), growing count
  (~2 per turn early, 6–12 per turn from turn 40).
- No relation to session length (Spearman 0.07) or memory (mimalloc reserved grows 5 → 8 GB per session, committed 3–5 GB;
  Spearman 0.03).
- Gap analysis of the main-thread log messages inside hitches: 73 % contain Noesis messages (mostly binding errors, i.e. a
  XAML screen is being built), plus 3D scenes (`Leader View`, `UnitPanelScene`, `GCMScene`) and new
  `Dedicated RenderTarget heap`s. The largest gaps come after `GetUsers` (multiplayer only), at the start of a hitch without
  any message, and after `Failed to replace text with tag: {ProvinceImprovement.Name}`.
- `TUISpellbookScreenVM::RefreshPages` (main thread): 138 of its 150 s fall into hitches, median 57 ms, p95 636 ms.
- `TAIArmyMissionGenerator::Solve*` (314 s in total, max. 8.7 s) runs on task threads, 0 s of it inside a hitch.
- Saving: `CreateBlob` (2.5 s) on a task thread, `StoreHexWorld` (0.4 s per save) on the main thread.
- Multiplayer (Nakama): median 0.95 s vs. 0.70 s single player. `Nakama/Main: GetUsers: Calling Provider->GetUsers` is
  called in bursts on the main thread (12,877 and 42,038 calls per session). Hitches with more than 20 such calls have a
  median of 1.12 s.

### Spellbook (fixed in v2.4.0)

Profile (build 127936, late-game save, perf with call stacks on the main thread, 5 opens): 650 ms main thread per spike
frame. 57 % in measure: `ItemsControl::MeasureOverride` → `FrameworkElement::ApplyTemplate` → `StackPanel`/`UniformGrid`
measure, i.e. generating the item containers of the spell lists (DataTemplate `SpecialOperationEntry`).
`DependencyObject::Init` 212 ms, `Grid::OnInit` 169 ms, `FrameworkTemplate::Apply` / `FrameworkElement::Clone` 143 ms,
the view class `TUISpellbookPageV` 58 ms, `WrapPanel` 61 ms, recursive `ResourceDictionary` lookups. Closing (321 ms per
frame): `BaseUICollection::ClearItems`, `ContentPresenter::OnDestroy`, `ItemContainerGenerator::RemoveAll` etc.

Structure: `SpellbookScreen.xaml` line 469, `ItemsControl ItemsSource="{Binding Pages}"` with a `Grid` panel, so every
leaf (`SpellbookPageV`) exists at once, ordered by `ZIndex`. Each leaf has `PageContentsFront` and `PageContentsBack`, each
with an `ItemsControl` (`FrontPageOperations` / `BackPageOperations`, `UniformGrid` 2×3); the visible side is chosen by
opacity bound to `PageScale.ScaleX`. View model properties per leaf: `IsFrontPageActive`, `IsBackPageActive` (used in the
original only for `FocusPointScope.IsEnabled`), `FlipDirection` (0 at rest, ±1 while turning, 2 on the first leaf in the
benchmark save), `ZIndex`, `FrontPageIndex`, `IsPrimingPage`. The log shows one "Cannot register duplicate name" per built
entry (`SkillFrame`, `BaseIcon`): 96 per open before, 9 after the fix.

The fix wraps both `ItemsControl`s in a `Grid Visibility="Collapsed"` with `ei:DataTrigger` + `ChangePropertyAction`
(`Visibility` → `Visible`) on `Is…PageActive = True`, `FlipDirection = 1` and `FlipDirection = -1`. Nothing ever sets
it back, so a built page stays built. During a turn the leaf's flip trigger fires at the start of the animation, and the
page underneath becomes active at the same time, so both are built before they become visible (checked with all
durations ×8 and the view model values printed on every page). The combat spellbook (`TacticalOperationScreenVM`) uses
the same view. Remaining cost when opening (~270 ms): `RefreshPages` (~53 ms) and the two visible pages.

Other screens are not yet profiled with call stacks. City screen, late-game save: recruiting a unit (one frame of
~176 ms plus one of ~80 ms) is +35 ms Noesis (`VirtualizingStackPanel` regenerates the list containers, ApplyTemplate),
+30 ms simulation (`TGCGameSession` → `TWorld`), +10 ms rendering compared to a normal frame, without a single hot spot.

### Other top-bar screens (2026-12-23, perf with call stacks, addresses in build 127936)

- Heroes (~830 ms): 81 % in the click handler (`0x4a55d0` → `0x4d25d0` / `0x33c890`), one UnitData view model per hero
  including description texts (`0xd445e0`, `0xd364d0`) and the rich text parser (`0xa2760`, `0xa1a00`). `_wcsnicmp` and
  `towlower` are ~94 ms of it under Wine (fixed in v2.5.0, `FAST_TEXT`).
- Arcane forge (~515 ms): 84 % building the lists, `ComboBox::OnSelectionChanged` → item view models (`0x319740`,
  `0x31cd50`, `0x486860`).
- Armies (~490 ms): 44 % click handler (`0x32c7e0`, `0x374e30`, `0x33c890`), 34 % `VirtualizingStackPanel`.
- Empire (~350 ms opening, ~365 ms closing): 79 % Noesis, skill tree in `EmpireUpgradeScreen.xaml` (several
  `ItemsControl`s in a `Canvas`).
- Diplomacy (~313 ms): 65 % `ListBox` items after setting the `DataContext`.

## 7. Game start (fixed in v2.5.0)

### Quadratic append to the render command list

Function `0xad1d50` (127936) / `0xad0bd0` (127390), identical instructions, only direct caller `0xacdce0`; called from
`TRERenderer::vf2` via `0xaea6d0`. It processes the queued resource requests of a render context.

| Field | Meaning |
|---|---|
| `ctx+0x2a8` | head of the command list (newest first) |
| `ctx+0x2b0` | running counter, source of the index for commands inserted at the head |
| `cmd+0x08` / `+0x10` | next (older) / previous (newer) |
| `cmd+0x18` | index |

`CopyBuffer` commands are inserted at the head (index = counter, then counter + 1). `UpdateTexture` commands are appended
at the tail so that they run first: counter + 1, walk the list from the head, add 1 to every index, new index = index of
the old tail − 1. The append code is inlined at `+0x49e`, `0x5f` bytes. perf: 8,514 samples in the two instructions
`0xad2213` / `0xad221a`, ~250 µs per texture.

The fix (`src/fix.c`, part 5) hooks the function and replaces the inlined append code by a jump to a stub. During the
call the tail is cached and all indices and the counter stay K too low (K = textures appended so far). Commands inserted
at the head by the original code take their index from the counter, so they get the same offset. When the function
returns, K is added to every index and to the counter in one pass. None of the ~90 functions in the static call tree below
it accesses the list. The jump is only written if every byte of the replaced block matches.

### First-fit search in the virtual pool

With the first fix a gap of 9–12 s remained: render thread at 100 %, main thread waiting. perf on the render thread: 97.9 %
self time in `0xab0870` (127390: `0xaaf6f0`), called via `0xacf590` (`TRERenderThread`) → `0xabf6f0` → `0xa930a0` →
`0xb21820` → `0xb20c10`. The function is an instance of `EVirtualPoolT::Allocate`: a first-fit search for n consecutive
free slots in a three-level bitmap (here n = 0x40000 below 0x100000). For every start slot it tests the following slots
until one is used, then moves the start by **one** slot. With a used slot far behind the start, that is quadratic.

The fix (`src/fix.c`, part 7; stub `vp_skip`) replaces the step at `+0x2e1` (continue at `+0x2ef`) and moves the start
behind the used slot by masking the candidate bits: used slot in the same word → mask the word, in the same group → mask the
group, in a later group → continue there. Every skipped start would have included the used slot, so the first free range is
the same. Test with the original machine code of both builds in a test program, with and without the patch: 3 × 4,800 random
calls, 0 differences; the start-up case takes 1 ms instead of 8.4–8.5 s. Five more instances of the template exist; only
the hot one is patched.

### Loading a save

Late-game save, ~12 s from `TGameLoadFES` to `TGamePlayFES`, with and without the startup fixes. The main thread waits (15–25 %
load). One job system thread (`TaskThread(0)`) runs at 100 % for 10 s: ~3 s `TSimulation::vf16` (`0x1726230`), then ~7 s
`TWorld::vf33` (`0x87aca0`): `TStrategicHexWorld::vf62` 49 %, of which `TGCHexMap::vf45` (every hex cell → entities: cities,
sector bases, structures, stacks) 33 %; `TWorld::vf37` 16 %. No dominant leaf function. The only repeated work found is
`0x80dbf0` (`GCMLibraryMeshName`, called from `TGCWorld::vf44`): names × wildcard patterns with the matcher `0x5538e0`,
~1.3 s, rebuilt on every load (probably because the cached table is released when the game session closes).
## Other observations

- Frame probe (2026-12-16, local experiment, world map pan with v2.2.0): timestamps around every call of
  `TApplicationPC::vf19` (`0x1015e0`, once per main-loop iteration), counters for `TGCSimulationManager::vf25`/`vf31`
  (`0x797b90`/`0x797050`) and the model build (`0xe158b0`). 12,608 iterations against 12,609 MangoHud frames in the same
  211 s: one iteration per displayed frame, exactly one `vf25` per iteration. All 20 frames > 33 ms (the two > 80 ms: 158
  and 120 ms) are **one slow iteration** with one simulation step and no model build; the 9 model builds of the pan all
  fell into normal frames (median 16.6 ms). The remaining world map spikes are neither catch-up steps nor model builds.
- The game ships its own allocators: `TEHeapDLMalloc`, `TEHeapRPMallocShared` and a statically linked older mimalloc.
- `OptickCore.dll` is in the game folder, and AOW4.exe contains the string `DX_PROFILING_OPTICK`, but AOW4.exe does not
  import the DLL statically.
- `DotNetBindings.dll` (53 MB) is native code despite its name.
- The game logs many warnings per battle (e.g. `ResourceTacticalBanner.dict.xaml` binding errors 686 times per battle). Their
  cost has not been measured.
