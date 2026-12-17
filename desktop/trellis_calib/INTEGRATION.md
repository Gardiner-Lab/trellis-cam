# trellis_calib: integration notes

How other Trellis tools use a measurement-calibration profile. This file covers the
desktop code. The user-facing procedure belongs in `docs/CALIBRATION.md`.

## Files

- `<dataset>/_calibration/<session_id>/`: the phone wizard's shots (`/calibrate` on the camera).
  Each shot has a sidecar with `trigger: "calibration"` and `calib_step`, plus a `session.json`.
- `python -m trellis_calib <session_dir>` writes these files into the session folder:
  `calibration_profile.json`, `calibration_profile.npz` (flat gain, camera matrices, CCM) and
  `report.html`.
- `python -m trellis_calib --status <dataset>` lists the sessions with their validity and
  lens-position check.

Calibration shots are never frames: `trellis_render.frames.discover` skips `_calibration/`
and any sidecar with `trigger == "calibration"`. The dashboard library uses `discover`, so it
skips them too.

## Python API

```python
from trellis_calib import load_profile, apply, check_validity, lens_check_dataset
from trellis_calib.profile import read_events, frame_covered, sidecar_lens_position, lens_check

prof = load_profile(dataset_dir)          # newest valid profile under <dataset>/_calibration/,
                                          # or a session dir, or a profile .json path
out = apply(bgr, prof, steps=("flat_field", "colour", "undistort"))   # fixed order; any subset
prof.px_per_mm(height_mm=None, size=(W, H))   # in the UNDISTORTED image; None height = canopy
prof.mm2_per_px2(height_mm, size)             # area factor
v = check_validity(prof, read_events(dataset_dir / "events.csv"))
#   v["status"] valid | warn | invalid; v["valid_from_utc"], v["valid_until_utc"], v["warnings"]
frame_covered(v, unix_time)                   # frame inside the validity window?
lens_check(prof, [(name, sidecar_dict_or_lens_position), ...])   # frames at another focus -> flagged
```

`apply()` and `px_per_mm()` scale to any frame size with the calibration's aspect ratio, so
previews and downscaled frames work. A different aspect ratio (crop) raises `ValueError`.
`apply` is thread-safe.

## Renderer

```
python -m trellis_render <dataset> --calibration auto --undistort --colour-correct --flat-field
```

`--calibration` takes `auto` (the newest profile in the dataset) or a path. The flags apply to
the analysis frames and to the rendered video. The renderer prints the validity, the warnings
and the frames with a lens position outside the tolerance (they are flagged, not dropped).

## Dashboard

`trellis_dashboard/app.py` calls `trellis_calib.dashboard.register(app)` (one line). This adds:

- the `/calib/` page: sessions, the 2-point scale tool, the 4-corner chart tool, exclude shots,
  compute, report
- `/api/calib/library`
- `/api/ds/<id>/calibration[/<sid>[/shot|report|profile|manual|compute]]`

A link from the main dashboard is in `patches/dashboard_link.patch` (not applied: `app.js`
belongs to the dashboard owner).

## Validity rules (profile.py)

| Event | Effect |
|---|---|
| `camera_moved`, `refocus`, `setup_reframe` and the other `MOVE_EVENTS` | invalid |
| `calibrate` / `auto_adjust_daily` with focus at a different lens position (> `LENS_TOL_DPT` = 0.05 dpt) | invalid |
| `config_change` of lens position, focus mode, resolution, flips, rotation, crop or zoom | invalid |
| `auto_adjust` part focus | invalid |
| Exposure / white-balance relocks and colour settings | warn (colour step only) |
| `focus_drift` | warn |
| Profile older than 90 days | warn |

Focus breathing changes the image scale by about f[m] × Δdioptres: about 0.02 % per 0.05 dpt
on the Camera Module 3. The tolerance therefore catches real refocusing, not autofocus
repeatability.
