# Bug report (draft for the Paradox forum)

Ready-to-post text for the *Age of Wonders 4 – Bug Reports* forum. Attach the benchmark save and one `.clg` log when posting.

---

**Title:** [Performance] Main-thread bottlenecks with measurements and working fixes: army model rebuild on world map
panning, XInput polling, Noesis binding fan-out, floating text bindings

**Game version:** 1.17004.127390 (Steam, AOW4.exe built 2026-11-17)
**Platform:** Linux (Fedora 45) via Proton-CachyOS 11 (D3D12 / vkd3d-proton). The findings concern the game's own code and
apply to Windows too. One exception (XInput) is worse under Proton, but follows the same pattern Microsoft advises against.
**Hardware:** AMD Ryzen 7 7435HS (boost off, 3.1 GHz), RTX 4060 Laptop GPU, 16 GB RAM
**Mods:** none (except the diagnostic DLL described below)
**Save game:** attached (single player, turn ~107, autosave before the final battle)

### Summary

In the situations where the game feels slow (panning the world map, the late game, large battles), it is limited by the
**main thread**, not the GPU (large battles: ~26 fps with the GPU at 35 %). I profiled the game and identified several
causes by class and function. To prove that they can be fixed, I wrote a small hook DLL that patches them at runtime,
without any visible change in the game. Everything (measurements, analysis, source code, DLL) is documented here:

**https://github.com/donschoko/age-of-performance**

### Findings (details and addresses in the repository)

1. **World map panning stutter.** When an army leaves the view, `TStackE::UpdateModelPresence` destroys its model
   (`TStackE::DestroyModel` → `TGCMViewer::DestroyView`). When it comes back, the complete model including its animation
   controller graph (~90 animation sources) is rebuilt on the main thread, which costs **two frames of 110–125 ms each**.
   In addition, every army that has a model is animated every frame, visible or not.
   *Proof of concept:* keep models of armies that leave the view and freeze their animation while off-screen.
   Spikes > 80 ms in a 2-minute automated pan: **14–19 → 5**, median frame time unchanged.
   *Suggestion:* hide/pool army models instead of destroying them, and skip animation updates for off-screen armies.

2. **XInput polled every frame.** The game calls `XInputGetState` for all four slots every frame, including empty ones.
   Microsoft: *"For performance reasons, don't call XInputGetState for an 'empty' user slot every frame."* Under Proton this
   costs **1.3–1.5 ms per frame**.
   *Proof of concept:* poll empty slots only once per second → **0.04 ms per frame**.

3. **Noesis binding fan-out on unit banners.** `TUITacticalBannerVM` has ~262 bindings per banner. For each of the ~100
   property changes per frame in a large battle, Noesis calls `BindingExpression::OnNotifyPropertyChanged` for all bindings of
   the sender: **~25,500 calls per frame, 99.3 % without effect**.
   *Proof of concept:* prefilter the calls that cannot have an effect → **5.0 → 2.4 ms per frame**, banners unchanged.
   *Suggestion:* split the banner view model so that frequently changing properties (position, scale) have few bindings.

4. **Floating combat texts: 870 bindings each, rebuilt instead of reused.** `TooltipContentControlStyle` in
   `UI/Resources/Tooltips.xaml` selects its template with 145 `DataTrigger`s bound via `RelativeSource Self`. Every floating
   text (`GC/Popup.xaml`) uses this style six times (outline drawn with four shadow copies). Removing one text costs
   **~18 ms** (unregistering and re-evaluating the bindings), ~3 times per second in large battles.
   *Proof of concept:* equivalent property triggers (`<Trigger Property="game:TooltipExtension.Type" …>`) in `Tooltips.xaml`.
   It looks identical (verified in 5.5 hours of play). Its effect has not been measured yet.
   *Suggestion:* use property triggers, pool the popups, draw the outline with one effect.
   *Added 2026-12-10, after posting:* with game build 127936 the property triggers break plain-text (`ParsedText`)
   tooltips; they show an empty unit tooltip. The conversion is withdrawn for that build (details in the README, section 4).

5. **Hitches when opening screens (not yet analysed in depth).** 0.5–2.4 s freezes, median ~0.7 s, from 2 per turn early
   to **6–12 per turn after turn 40**. The duration is constant and a restart does not help. `TUISpellbookScreenVM::RefreshPages`,
   `Nakama GetUsers` bursts on the main thread (multiplayer) and `StoreHexWorld` (0.4 s per save) contribute.

### Combined result of fixes 2 and 3 on the same save

| | Before | After |
|---|---|---|
| Large battle replay | 25.7 fps (39.0 ms) | 31.8 fps (31.4 ms) |
| Late-game world map | 39.1 fps (25.6 ms) | 48.1 fps (20.8 ms) |

About 10 % (battle) and 6 % (world map) of this can be attributed directly to the fixes. The rest is different content on
screen between runs.

### Steps to reproduce

1. Load the attached save (turn ~107).
2. World map: pan the camera left/right continuously with WASD for one minute and record frame times (e.g. PresentMon or
   MangoHud). Two consecutive frames of 110–125 ms appear every few seconds, when armies come back into view.
3. Battle: auto-resolve the final battle and watch the replay. The frame rate stays around 25–30 fps with low GPU load.

I am happy to provide more data or test builds. All addresses in the repository refer to build 1.17004.127390.
