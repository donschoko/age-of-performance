# Changelog

All versions target Age of Wonders 4 v1.17004.127390 (AOW4.exe PE timestamp `0x6afc4f9b`).

## Unreleased – 2026-12-10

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
