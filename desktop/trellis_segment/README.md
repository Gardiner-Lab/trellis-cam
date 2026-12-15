# trellis_segment: plant segmentation & tracking

`trellis_segment` finds the seedlings in every frame of a Trellis Cam dataset, follows each plant
over time, and writes per-plant measurements: area (px and mm²), shape and colour, daily growth,
relative growth rate (RGR) and emergence time. The dashboard shows them in the **Plants** tab.

**What does what.** The segmentation backend only *finds and outlines* plant-like regions in a
single frame. It does not know which plant is which. Plant identity comes from

* the **tray layout** (`tray.yaml`), if you give one: each mask is assigned to the tray cell it
  covers, and that cell's `plant_id`, genotype and treatment are attached; or
* the **tracker**, without a layout: masks are matched frame to frame (Hungarian matching on
  mask IoU + centroid distance, with a distance gate).

Two backends sit behind the same interface:

| backend | what it is | needs |
|---|---|---|
| `color` (default) | Excess-Green (or HSV) threshold, morphology, connected components | main `.venv` (numpy, OpenCV, scipy) |
| `sam3` | Meta SAM 3 / SAM 3.1, text-prompted ("seedling", "plant", ...) concept segmentation | `.venv-sam` (Python 3.12, PyTorch CUDA, `sam3`) + gated weights |

## Quick start (colour backend, main venv)

```bat
cd desktop
..\.venv\Scripts\python -m trellis_segment D:\plantcam\camA --overlays 12
..\.venv\Scripts\python -m trellis_dashboard D:\plantcam      (then open the Plants tab)
```

Results go to `D:\plantcam\camA\_analysis\segment\`. Run the same command again later: frames
that are already done are skipped (resumable), and the CSVs are rebuilt.

## Install the SAM 3 backend (`.venv-sam`)

SAM 3 needs Python ≥ 3.12, PyTorch ≥ 2.7 and CUDA ≥ 12.6. That is why it gets its own venv; the
main `.venv` (Python 3.9) stays torch-free. These are the steps used on this machine (user-level,
no admin rights):

```bat
:: 1. Python 3.12 via pyenv-win
pyenv install 3.12.9
:: 2. venv at the repo root
%USERPROFILE%\.pyenv\pyenv-win\versions\3.12.9\python.exe -m venv .venv-sam
:: 3. PyTorch with CUDA 12.8 wheels (works with NVIDIA driver >= 570; tested with 591.59)
.venv-sam\Scripts\python -m pip install torch==2.10.0 torchvision --index-url https://download.pytorch.org/whl/cu128
:: 4. sam3 (pinned commit) + shared deps
.venv-sam\Scripts\python -m pip install -r desktop\requirements-sam.txt
:: check
.venv-sam\Scripts\python -c "import torch; print(torch.cuda.is_available())"
```

Windows notes:

* `sam3` imports **Triton** at module level in one module, `sam3.model.edt` (a GPU distance
  transform used only by the video tracker). Triton has no official Windows build. When it is
  missing, the backend pre-registers a stand-in for that one sam3 module (it raises if ever
  called), and routes sam3's mask NMS to sam3's own CPU code. `triton` itself is never faked. The
  image model does not need Triton; the video tracker does, which is one reason it isn't used here
  (see below). `run.json` → `model.load_notes` records this.
* sam3's own install misses three runtime imports on this path: `einops` (its README calls it
  optional), `pycocotools` and `psutil`. All three are in `requirements-sam.txt`.
* FlashAttention-3 / `cc_torch` are not needed (and FA3 does not run on Turing GPUs anyway).

### Weights (gated, you do this yourself)

The checkpoints on Hugging Face are gated: you must accept Meta's licence and share contact
details. The tools never do this for you.

1. Sign in at <https://huggingface.co>, open **<https://huggingface.co/facebook/sam3.1>** and
   accept the licence. Do the same on **<https://huggingface.co/facebook/sam3>**: SAM 3.1's
   checkpoint is a multiplex *video* checkpoint, and the per-frame image model falls back to SAM 3
   weights if it cannot load it. Wait until access shows as granted.
2. Create a *read* access token (Settings → Access Tokens).
3. Log in from the repo root (the token is stored in your user profile, not in the repo):

   ```bat
   .venv-sam\Scripts\hf auth login
   ```

4. Run once. The first run downloads the checkpoint (~3.4 GB) into the Hugging Face cache:

   ```bat
   cd desktop
   ..\.venv-sam\Scripts\python -m trellis_segment D:\plantcam\camA --backend sam3 --limit 3 --overlays 1
   ```

   `run.json` → `model.model` records which model actually ran (`sam3.1` or `sam3`), and
   `model.load_notes` says why if it fell back.

`--checkpoint auto` (the default) tries SAM 3.1, then SAM 3. Use `--checkpoint sam3` to force
SAM 3, or `--checkpoint C:\path\to\sam3.pt` for a local file.

## Command line

```
python -m trellis_segment DATA_DIR [--backend sam3|color] [--prompts seedling,plant] [--score 0.4]
       [--checkpoint auto|sam3.1|sam3|FILE] [--device auto|cuda|cpu] [--tile auto|off|RxC] [--fp32]
       [--color-method exg|hsv] [--exg-threshold 0.10]
       [--start YYYY-MM-DD] [--end YYYY-MM-DD] [--date YYYY-MM-DD] [--tz ZONE]
       [--hours HH:MM-HH:MM] [--every N] [--triggers schedule]
       [--limit N] [--min-brightness 10] [--layout tray.yaml] [--min-area-mm2 A] [--min-area PX]
       [--gate-mm G] [--gate PX] [--max-missed 12] [--crop auto|off] [--undistort auto|on|off]
       [--overlays N] [--overlay-width 1600] [--video] [--force] [--dry-run]
       [--heights auto|PATH|off] [--camera-height-mm D] [--scale-height-mm H] [--focal-mm F]
       [--sensor-width-mm W] [--height-extrapolate-days N] [--height-interp auto|linear|pchip]
python -m trellis_segment heights DATA_DIR [--import CSV] [--export [CSV]] [--report] [--apply]
       [--photos DIR] [--list] [--save-settings] [same correction options]
```

* `DATA_DIR` is the camera's data folder: `<camera_id>_<time>Z.jpg` photos + sidecars in one flat
  folder (current firmware) and/or in `YYYY-MM-DD/` day folders (older firmware). Only those capture
  photos are frames; `pots/`, `timelapse/`, `_calibration/`, `_sideview/` and `_analysis/` never are.
* `--every N`, `--start/--end`, `--date`, `--hours` and `--triggers` select frames the same way as
  `trellis_render`. Dates are the photos' local dates from the sidecars (never a folder name);
  photos without a sidecar local time use `--tz` (else `TRELLIS_TZ`, else the PC's time zone).
  The old `DATA_DIR/YYYY-MM-DD` argument still works on a flat folder and means `--date YYYY-MM-DD`.
  Frames darker than `--min-brightness` (lights off) are recorded as skipped.
* `--limit N` segments at most N new frames, in time order, then stops; run again to continue.
* `--overlays N` writes a QC JPEG every N frames (masks, IDs, tray grid; merged or touching plants
  are outlined in red). `--video` encodes them to `overlays.mp4` with the renderer's ffmpeg.
* `--force` deletes the previous results and starts over. If the backend, prompts, layout or
  tracker settings differ from the existing results, the run refuses to start without `--force`,
  so results from two settings are never mixed.
* `--dry-run` lists what would be processed.
* `--crop`, `--tile`, `--min-area-mm2`, `--gate-mm` and `--undistort` adapt the run to the camera
  distance: see [Distance and resolution](#distance-and-resolution-035-2-m).

The dashboard's **Plants → Run segmentation** button runs the same CLI as a background job (one
job at a time, shared with renders). The colour backend uses the dashboard's own Python, and
`sam3` uses `.venv-sam` (or `%TRELLIS_SAM_PYTHON%`).

## Tray layout (`tray.yaml`)

If `DATA_DIR/tray.yaml` exists, it is used automatically; otherwise pass it with `--layout`.

```yaml
corners: [[412, 300], [3610, 296], [3622, 2710], [405, 2718]]  # TL, TR, BR, BL, full-res pixels
# corners: auto     # the setup wizard's tray outline (tray_roi) if the dataset has one, else
#                   # detect the tray rectangle on the first frame (best effort); then frozen
rows: 4
cols: 5
row_labels: ABCD    # optional; columns are 1..cols -> cells A1..D5
cells:              # optional; cells not listed get plant_id = cell name
  A1: {plant_id: WT-1, genotype: Col-0, treatment: control}
  A2: {genotype: Col-0, treatment: drought}
cells_csv: tray_cells.csv   # optional alternative: CSV with cell,plant_id,genotype,treatment
margin: 0.0         # optional: grow the outline by this fraction of a cell
```

Read the corner pixels off a full-resolution frame. The dashboard viewer shows pixel coordinates
while you measure. Cells are mapped with a homography from the four corners, so any quad works: a
rotated tray, or the keystone of a tilted camera. With `corners: auto` the tray outline the camera's
setup wizard stored (`tray_roi`, four corners as fractions of the frame, read from
`_meta/config.yaml` or the setup / config_change rows of `events.csv`; the latest wins) is used.
Without one, the tray is detected: a rectangular region that contrasts with the bench, at least a
quarter of the expected size of a 53 × 27 cm tray at the frame's mm/px (between 0.5 % and 15 % of
the frame). If the scale is unknown, 15 % is tried first, then a 0.5 % floor with a warning (a far
camera: the tray is ~1 % of the frame with the Wide at 2 m). Check the grid in the first overlay; the
corners and where they came from (`corners_source`: `tray.yaml`, `tray_roi`, `detected`,
`detected_floor`) are frozen in `layout_resolved.json`. A pure CSV layout also works: `cell,plant_id,genotype,treatment` rows plus
`#grid,rows,cols` and `#corners,x1,y1,...,x4,y4` rows.

## How tracking handles real trays

* **Emergence:** a mask that matches no existing plant starts a new one, flagged `new`. In
  `summary.csv`, emergence is the first frame of the first run of 3 consecutive detections.
  Plants already visible in the first processed frame get `emerged_before_start = 1`, because
  their true emergence is unknown.
* **Disappearance:** a plant that is not found is kept for `--max-missed` frames (default 12, about
  2 h at 10 min) with a widening gate, so it can be picked up again. After that it is `lost` in
  `tracks.json`.
* **Merged or touching canopies:** IDs are never silently merged.
  * *Without a layout:* a mask that covers two or more previous plants is split between them
    (each pixel goes to the nearest pixel of the previous-frame masks). Both parts are flagged
    `merged:<other id>`.
  * *With a layout:* a mask that spans cells is split at the cell walls and flagged
    `touching:<other cell>`.

  In both cases the areas of flagged frames are approximate; filter on the `flags` column.
* **Fragmented plants:** several masks lying on one previous plant (for example cotyledons
  segmented separately) are united and flagged `multi_part`. With a layout, all masks in a cell
  are united.

Use a layout whenever you can. Cell-based identity cannot swap IDs, while free tracking can when
plants touch from the first frame.

## Outputs (`DATA_DIR/_analysis/segment/`)

| file | content |
|---|---|
| `run.json` | tool version, backend + model + prompts + parameters, filters, timings, devices, peak VRAM, history of earlier runs; `resolution` (mm/px and its source, px per 1 cm seedling at full resolution and at the segmenter's input, SAM tile plan, crop box, effective minimum area and tracking gate, low-resolution `warning`); `undistort` |
| `frames/<stem>.json` | per-frame results: every plant with measurements and flags (dark frames: `"skipped": "dark"`) |
| `masks/<stem>.png` | full-resolution label image, value = plant `label` (8-bit, or 16-bit if > 255 labels); ~35 KB at 12 MP |
| `overlays/<stem>.jpg` | optional QC overlays |

These paths follow the photo's path in `DATA_DIR`: photos from older firmware in `YYYY-MM-DD/` day folders get `frames/YYYY-MM-DD/<stem>.json` and so on.
| `plants.csv` | one row per plant per frame: `timestamp_utc, timestamp_local, t, frame, plant_id, label, cell, genotype, treatment, area_px, area_mm2, bbox_x/y/w/h, centroid_x/y, mean_r/g/b, exg_mean, perimeter_px, perimeter_mm, hull_area_px, solidity, score, flags`, then the height-correction columns `height_mm, height_source, area_mm2_corrected, area_correction_factor, perimeter_mm_corrected` (empty without side-view heights), then `resolution_flag` (`ok` / `blocky` / `count_only` / `too_small`, see below) |
| `summary.csv` | one row per plant per local day: median/max area, `rgr_per_day = ln(A_d / A_prev) / days` on daily medians, emergence, first/last seen, flagged-frame count, notes (`short_lived`), corrected area median/max, height median and source, genotype mean height |
| `tracks.json` | plant registry: label, id, cell, first/last seen, status |
| `layout_resolved.json` | the tray layout actually used |
| `overlays.mp4` | optional overlay timelapse |

`area_mm2` uses the base scale (see [Distance and resolution](#distance-and-resolution-035-2-m)):
the `trellis_calib` profile, else the dashboard's `scale.json` (Review → *Measure scale*,
rescaled if it was measured on a frame of another resolution), else the camera height and lens.
The scale is valid at the height of the scale bar; put the bar at the height of the soil or
leaves. With no scale at all, mm columns are empty. All
pixel values are in full-resolution frame pixels. `_analysis/` is skipped by the renderer's and
dashboard's frame discovery, so masks and overlays never show up as frames.

## Distance and resolution (0.35–2 m)

The camera may hang anywhere from 0.35 to 2 m above the tray: the CM3 Wide (4608 × 2592) in the
prototype, the HQ (4056 × 3040) with an 8, 12 or 16 mm lens in production. What a seedling looks
like in pixels then varies ~6× ([MOUNTING_DISTANCE.md](../../docs/research/MOUNTING_DISTANCE.md)),
so sizes are physical and converted with the frame's mm/px.

**Base scale** (`run.json` → `scale`, `resolution.scale_source`), first that exists:

1. the dataset's `trellis_calib` profile (`prof.mm_per_px`, soil level when it has a two-height
   model), the same profile `heights.py` uses;
2. `scale.json` from the dashboard;
3. the optics: camera height (`--camera-height-mm`, heights `settings.json`, or the setup wizard's
   `experiment.camera_height_mm`) with the focal length (`--focal-mm`, `settings.json`, or
   `experiment.lens_focal_mm`; sensor width 6.287 mm for 4:3 HQ frames, 6.451 mm for the CM3, or
   `--sensor-width-mm`). A 16:9 frame without a focal length is taken to be the **CM3 Wide**
   (102° field of view, as in the setup wizard). For the CM3 standard pass `--focal-mm 4.74`.

Without any scale, the old pixel defaults are used and a warning is written.

**What follows from mm/px** (all recorded in `run.json` → `resolution`):

| | default | at 35 cm (Wide, 0.19 mm/px) | at 2 m (Wide, 1.07 mm/px) | without a scale |
|---|---|---|---|---|
| tray crop (`--crop auto`) | tray + 5 % margin | | | detected tray, else whole frame |
| minimum plant area (`--min-area-mm2`) | 2.5 mm² colour, 2 mm² sam3 (never < 4 px) | 71 px (colour) | 4 px | `max(20, 2e-5 × frame px)` = 238 px at 12 MP |
| colour opening / closing radius | 0.4 / 0.6 mm | 2 / 3 full-res px | 0 / 1 px | 2 / 3 working px |
| tracking gate (`--gate-mm`) | 40 % of the `tray.yaml` cell pitch, else 11 mm | 58 px | 10 px | 60 px |
| SAM tiles (`--tile auto`) | enough for ≥ 40 px per 1 cm seedling at the model input | 2 × 3 tiles on the tray crop | 1 pass (the crop is ~500 px) | ~2048 px tiles |

* **Tray crop.** Both backends see only the tray (from `tray.yaml`, else the setup wizard's
  `tray_roi`, else the detected tray) plus a 5 % margin; masks are shifted back to full-frame
  pixels. The crop never adds detail, but SAM's 1008 px input then spends its pixels on the tray
  instead of the room: at 35 cm a 1 cm seedling goes from ~12 to ~18 px in one pass, and tiling
  gets it to ≥ 40 px. `--crop off` gives the old whole-frame behaviour.
* **Minimum area.** A 1 mm² speck (soil grain, algae dot) must be out and a 3 mm seedling (two
  cotyledons, 2.5–4 mm²) in. SAM masks are tight, so 2 mm² sits between the two. The colour
  backend's masks carry a ~1 px JPEG chroma halo (a 1 mm² speck measures up to ~2 mm² at
  0.19 mm/px), hence 2.5 mm²; a 3 mm seedling still measures ≥ 4 mm² there. `--min-area PX`
  overrides it in pixels. When a 1 mm² speck is smaller than ~2 px (Wide beyond ~1 m), its blurred
  colour halo may pass the floor; such blobs are flagged `too_small` anyway.
* **Tracking gate.** The old 60 px is 11 mm at 35 cm but 64 mm at 2 m with the Wide, more than a
  cell pitch, so a missed plant's ID could jump to its neighbour. 11 mm reproduces the old value at
  35 cm. With a layout, identity comes from the cells anyway. `--gate PX` forces pixels.
* **Undistortion.** `--undistort auto` (the default) removes the lens distortion with the profile
  when the dataset has a `trellis_calib` profile with a lens step that `events.csv` does not
  invalidate (camera moved or refocused after the calibration); `on` forces it, `off` skips it.
  Masks, overlays, measurements and the tray corners (`tray.yaml` and `tray_roi` are converted) are
  then in the undistorted geometry (`run.json` → `undistort.applied`); the dashboard maps the
  masks back onto the original photo for display. The profile's px/mm is defined in the
  undistorted image, so this also makes mm² exact away from the centre.

**Low-resolution guard.** The pipeline logs the effective resolution once per run, e.g.

```
resolution: 1.0720 mm/px (scale.json); a 1 cm seedling is 9.3 px at full resolution and 9.3 px at
the segmenter's input (crop 520x280 from layout: tray_roi, input scale 1.00); min area 4 px; ...
```

When a 1 cm seedling has fewer than 20 px at the segmenter's input, `run.json` →
`resolution.warning`, the CLI (`WARNING: ...`) and the dashboard's Plants tab say *"seedlings below
X cm can't be measured reliably at this height/lens; consider the HQ camera + N mm lens or a lower
mount"* (N from the camera height: 8 mm to 1.15 m, 12 mm to 1.7 m, 16 mm beyond). If the photo
has enough pixels and only the model input is downscaled, it suggests `--tile auto` instead.

Every row of `plants.csv` gets `resolution_flag` from that plant's own size in pixels (the long
side of its rotated bounding box, times the input scale for a downscaled SAM pass), following the
SAM rule of thumb: `ok` ≥ 40 px (reliable outline), `blocky` 20–40 px (found; area ±5–10 %),
`count_only` 10–20 px (count emergence, don't fit growth), `too_small` < 10 px. Filter growth
curves on `ok` (or `ok` + `blocky`).

## Speed and memory (this PC: GTX 1650 4 GB, driver 591.59)

Measured on 12 MP (4056×3040) synthetic tray frames with 20 seedlings:

| backend / mode | time per 12 MP frame | peak VRAM | notes |
|---|---|---|---|
| `color` (CPU, i7-9750H) | **1.7 s** end to end | none | 0.7 s segmentation, 0.3 s JPEG decode, the rest is measurement + mask PNG |
| `sam3` GPU, no tiling | **~21 s model time** (image encoder 17–18 s + 1.5–2 s per prompt, 2 prompts); 42–65 s measured end to end with random weights | 2.5 GB model / 3.3 GB with masks (fp16 weights 1.86 GB) | the end-to-end figure is inflated by ~200 junk masks from random weights; expect ~25–30 s with real weights and ~20–40 plants |
| `sam3` GPU, `--tile auto` (2×2) | ~55–68 s | 2.8–3.3 GB | ≈ 4 × the image encoder |
| `sam3` CPU (fp32, i7-9750H) | ~106–123 s | none (≈ 4 GB RAM) | the machine was shared with other jobs; treat as an upper bound |
| model load | 45–65 s (sam3 import + build) | | once per run |

What that means in practice: at 144 frames/day (every 10 min), SAM 3 on this GPU needs about
1 h per day of data. `--every 6` (hourly) needs ~10 min per day. The colour backend does a day in ~4 min.

The GTX 1650 in this PC ran at 100% utilisation but drew only ~20 W at 81 °C, so it looks power
or thermal limited (laptop class). A desktop GTX 1650 may be noticeably faster.

Notes:

* The SAM 3 timings were measured with **randomly initialised weights**, because the gated
  checkpoints were not accessible when this was built. Speed and memory do not depend on the
  weight values. Detection *quality* has not been measured yet: see Validation.
* GPU memory: the model is stored in **fp16** (~1.86 GB of weights instead of ~3.4 GB in fp32;
  Turing has no bf16) and runs under fp16 autocast. Three GTX 16xx fixes are applied
  automatically (listed in `run.json` → `model.load_notes`):
  * Every convolution runs in fp32. cuDNN fp16 convolutions on this card returned NaN in SAM 3's
    FPN neck, the same GTX 16xx issue that makes Stable Diffusion need `--no-half`.
  * sam3's fused ViT MLP, which hard-casts to bfloat16, is replaced by a plain linear + GELU in the
    model's dtype.
  * The decoder FFNs, which sam3 deliberately runs with autocast off, stay in fp32.

  If a frame still produces NaN/Inf masks, it is flagged (`info.non_finite_outputs` in the frame
  JSON) with a warning. The processor squashes every input to
  1008×1008, then upsamples each mask to the size of the image it was given. The backend
  therefore hands it a working image of at most 1008 px and upsamples each mask crop to 12 MP on
  the CPU. VRAM is freed after every frame. On CUDA out-of-memory the frame is retried at 75%
  working size (down to ~800 px), then the model moves to the CPU (fp32) with a warning.
* PyTorch's share of VRAM is capped at physical memory minus ~350 MB. Without the cap, the
  Windows NVIDIA driver silently spills into shared system memory ("CUDA sysmem fallback") instead
  of raising out-of-memory. In testing that slowed frames down badly, and only a real OOM triggers
  the retry above. A reduced working size is kept for the rest of the run. A very low `--score` (many masks) is the
  usual way to hit the limit.
* Tiling: `--tile auto` (the default) runs the model on overlapping tiles of the tray crop when a
  1 cm seedling would otherwise have < 40 px at the 1008 px input (planned from mm/px; see below);
  `--tile 2x3` forces a grid and `--tile off` one pass. Masks cut by an inner tile edge are dropped
  (the overlapping tile has them whole), and the rest go through mask NMS. Tiles run one after
  the other, so peak VRAM is that of one pass; time scales with the number of tiles (at most 16).
  On out-of-memory the smaller working size is re-planned into more tiles.
* CPU SAM 3 works on this PC but is slow. sam3 itself builds some tensors on `"cuda"`
  unconditionally, so it cannot run on a computer without an NVIDIA GPU at all. The backend moves
  those caches when it falls back to the CPU. Use the colour backend for quick looks, and SAM 3
  on the GPU for the real run, `--every 6` (hourly) if needed.

Why per-frame SAM 3 and not the SAM 3 / 3.1 video predictor: the video predictor keeps all frames
and a per-object memory bank on the GPU, which is too much for 4 GB with hundreds of 12 MP frames.
Its SAM 3.1 multiplex version requires CUDA + FlashAttention-3 (Hopper GPUs), and its kernels need
Triton. Seedlings taken 10 minutes apart barely move, so per-frame detection plus the tracker
above is cheaper and adequate.

## Height correction (side-view photos)

The camera looks straight down, so a leaf h mm above the soil is closer to the lens than the
soil and looks bigger. With one soil-level px/mm (`scale.json`), its area is over-stated by
(D / (D − h))², where D is the lens-to-soil distance:

| plant height h | D = 35 cm (CM3 Wide) | D = 1 m (HQ) | D = 2 m (HQ, long lens) |
|---|---|---|---|
| 1 cm | +6.0 % | +2.0 % | +1.0 % |
| 2 cm | +12.4 % | +4.1 % | +2.0 % |
| 5 cm | +36 % | +10.8 % | +5.1 % |
| 10 cm | +96 % | +23 % | +10.8 % |

The correction is smaller at a distance, but still larger than the segmentation error once the
plants are a few centimetres tall. It needs a height for every plant on every frame. The
zero-cost way is a few side-view phone photos per week with a ruler in them.

### 1. Take the photos (twice a week, any schedule)

* Stand a ruler **upright at the soil line, beside the plants**, in the same row (the same
  distance from the phone) as the plants you measure. A steel rule or a ruler taped to a
  block works best; zero at the soil.
* Hold the phone **level, at mid-plant height**, 30–50 cm from the row, and square to it. Avoid
  looking down on the plants: the tops would then sit in front of or behind the ruler's scale.
* A plain, contrasting backdrop behind the row (a sheet of card) makes the tops easy to see.
* One photo per row (or per few plants). Phone time and date must be right: the date comes from
  the photo's EXIF `DateTimeOriginal`, and otherwise from the folder name.
* Copy the photos into `DATA_DIR\_sideview\YYYY-MM-DD\` (any file names), or let the CLI copy
  them from any folder: `python -m trellis_segment heights DATA_DIR --photos E:\DCIM\100APPLE`.
  The photos are only read, never changed. `_sideview\` is never treated as camera frames.
  HEIC photos: export them as JPEG first.

### 2. Measure

**Dashboard:** open **Heights** (top bar, or `http://127.0.0.1:8090/heights/`, or the *Heights*
button on the Plants tab), pick the dataset and a photo, and:

1. **Ruler marks:** click two marks a known distance apart (e.g. 10 and 110 mm; type the distance).
2. **Soil line:** click the soil at the ruler. The dashed line drawn across is the soil level
   (perpendicular to the ruler, so a slightly rotated photo is fine).
3. **Plant tops:** choose the plant (plant IDs from `tray.yaml` / `tracks.json`, or tray cells)
   and click the highest point of its leaves. The list moves on to the next plant.
4. Optional **plant base:** where the stem meets the soil. It is used instead of the ruler's soil
   line, and you get a warning if it is more than 5 mm off the ruler's soil line (the plant is
   not in the ruler's plane).
5. Optional **ruler 2:** a second ruler at another depth (e.g. behind the back row). Set each
   plant's depth (0 = ruler 1, 1 = ruler 2) and mm/px is interpolated linearly between them.
6. **Save heights**, and once all photos are done, **Apply to plant areas** (rebuilds
   `plants.csv` / `summary.csv`, no re-segmentation).

Warnings appear for a ruler tilted > 5° from vertical, ruler marks < 150 px apart, a plant top
> 300 mm sideways from the ruler (fine if the phone was square to the row), and a plant base off
the ruler's soil line (the plant is nearer or farther than the ruler: the real perspective error). You can add initials
(operator) and notes. Saving a photo again replaces that photo's rows.

**By hand:** measure with a ruler and type the values on the Heights page, or import a CSV:

```
date,plant_id,height_mm,note
2026-12-03,WT-1,14.5,
2026-12-03,B2,9,cell name instead of a plant ID
2026-12-06 09:30,WT-1,21,optional time
```

```bat
python -m trellis_segment heights DATA_DIR --import hand.csv     (bad rows are listed and skipped; exit code 1)
python -m trellis_segment heights DATA_DIR --export heights_export.csv
python -m trellis_segment heights DATA_DIR --report              (height_report.html + .png: curves per plant)
python -m trellis_segment heights DATA_DIR --apply --camera-height-mm 350
python -m trellis_segment heights DATA_DIR --camera-height-mm 1000 --save-settings
```

The header is optional. The second column may be a plant ID or a cell name (`plant_id`, `cell`
or both columns). Unknown IDs, bad dates (not `YYYY-MM-DD`), non-numeric or negative heights and
spreadsheet formulas are rejected with the line number. Re-importing a value for the same plant
and date replaces the earlier typed/imported one. (If your dataset folder is itself called
`heights`, write `.\heights` so it is not read as the sub-command.)

Everything goes to `DATA_DIR\_analysis\heights\heights.csv` (written atomically): `id, date,
time_local, plant_id, cell, height_mm, source (photo | manual | import), image, ruler_x1/y1/x2/y2,
ruler_mm, ruler2_*, depth, soil_x/y, top_x/y, base_x/y, px_per_mm, operator, note, warnings,
saved_utc`. Click coordinates are full-resolution pixels of the photo as displayed (after EXIF
rotation). Defaults for the correction (`camera_height_mm`, `scale_height_mm`, `focal_mm`,
`sensor_width_mm`, `extrapolate_days`, `method`) can be saved in `settings.json` next to it
(Heights page → *Correction settings*, or `--save-settings`).

### 3. Height model (per plant, over time)

* Measurements of a plant on the same day are averaged; a **monotone non-decreasing** fit
  (pool-adjacent-violators) removes measurement noise that would make a plant shrink.
* Between measurements: **PCHIP** (shape-preserving, monotone) if scipy is installed, else
  piecewise linear (`--height-interp`).
* Before the first measurement: a linear **ramp from 0** at the first segmented frame.
* After the last measurement: **hold** the last value (default), or follow the recent slope for at
  most N days (`--height-extrapolate-days N`).
* Plants without own measurements: the median of the measured plants in the same **cell**, else the
  same **genotype**, else the whole **tray**.
* A cell-only measurement belongs to the plant in that cell when there is exactly one.

`height_source` per row: `measured` (within 12 h of a measurement), `interpolated` (between
measurements, or on the ramp), `extrapolated` (after the last or before the first measurement),
`group_median`, or `none`.

### 4. Correction

`python -m trellis_segment DATA_DIR` uses `_analysis/heights/heights.csv` automatically
(`--heights auto`; `--heights PATH` for another file, `--heights off` to disable). A run with
nothing new to segment still rebuilds the CSVs, so new heights are picked up without
re-segmenting. For each plant on each frame, the scale is taken at that plant's canopy height:

* with a **trellis_calib profile** that has a two-height scale model (scale bar shot at two
  heights), `prof.mm_per_px(height_mm, size)`; this also covers the HQ camera with any lens.
* otherwise the **pinhole model** mm/px(h) = mm/px(h_ref) × (D − h) / (D − h_ref), h_ref =
  `--scale-height-mm` (height of the `scale.json` bar, default 0 = on the soil). D comes from
  `--camera-height-mm`, the heights `settings.json`, or the camera's setup record
  (`events.csv` / `config.yaml`), in that order. Any D works (20 cm to several metres); a plant row
  is only left uncorrected when D ≤ h + 20 mm.
* without `scale.json` and without a profile, `--focal-mm` (plus `--sensor-width-mm`: Camera
  Module 3 / Wide 6.451, HQ 6.287) gives the soil scale: mm/px(0) = D × sensor width /
  (focal × image width). This assumes the frame shows the full sensor width (no crop or zoom).
* if D is unknown, a warning is printed: `height_mm` is written, but areas are not corrected.

New columns at the end of `plants.csv` (the existing columns, including `area_mm2`, are unchanged
for traceability):

| column | meaning |
|---|---|
| `height_mm` | modelled canopy height above the soil at this frame |
| `height_source` | measured / interpolated / extrapolated / group_median / none |
| `area_mm2_corrected` | area at the plant's own canopy scale |
| `area_correction_factor` | `area_mm2_corrected / area_mm2` = ((D − h) / (D − h_ref))² (without `scale.json`: relative to the soil scale) |
| `perimeter_mm_corrected` | perimeter scaled linearly by √factor |

`summary.csv` adds `area_mm2_corrected_median`, `area_mm2_corrected_max`, `height_mm_median`,
`height_source` (most common that day) and `genotype_mean_height_mm` (mean of that day's plant
heights in the genotype). `run.json` records the height model and scale source under `heights`.
The Plants tab gets a *height-corrected area* toggle (corrected solid, raw dashed), a *height*
view with the measurements as dots, and dashed markers on measurement days.

### Error budget

| source | typical size | effect on corrected area |
|---|---|---|
| ruler beside the plant (same row), phone level | ±2–5 mm height | ±1.2–3 % at D = 35 cm; ±0.4–1 % at 1 m; ±0.2–0.5 % at 2 m |
| ruler one row (≈ 5 cm) in front of/behind the plant, phone 40 cm away | ±12 % of the height (≈ ±3 mm at 25 mm) | as above; use a base click or ruler 2 |
| click precision (photo at 5–10 px/mm) | ±0.5 mm | negligible |
| "highest point" judgement, leaves moving | ±2–3 mm | ±1–2 % at 35 cm |
| interpolation between photos 3–4 days apart | ±2–5 mm in fast growth | ±1–3 % at 35 cm |
| D off by 1 cm (pinhole, 35 cm) | factor error ≈ 2h·ΔD / (D(D − h)) | ±1 % at h = 5 cm (±0.1 % at 1 m) |

Rule of thumb: the area error is about 2 × Δh / D, so ±5 mm of height is ±3 % at 35 cm,
±1 % at 1 m and ±0.5 % at 2 m. That is 10× smaller than the uncorrected bias for tall plants.
The correction uses one height per plant (the canopy top), while leaves sit at many heights:
for rosettes and flat seedlings this is close; for upright plants with leaves well below the top,
the corrected area is an under-estimate of up to about the same size as the error of the leaves'
height spread. Validate with a hand-measured leaf (`docs/prototype/TEST_PLAN.md`).

## Accuracy caveats

* **Colour backend:** anything green counts: algae and moss on the soil, green labels, green trays,
  weeds. It adds a ~1–2 px rim around plants from JPEG chroma bleed. That is ~+10% area on a
  40 px seedling and negligible later. Touching plants come out as one mask, which the tracker
  splits approximately. Purple, red or variegated leaves and strong colour casts (LED grow
  lights) need `--color-method hsv` with tuned hue limits, or SAM.
* **SAM 3:** prompts matter. Prefer whole-plant concepts (`seedling`, `plant`). Part prompts
  (`leaf`, `cotyledon`) return parts; with a layout they are united per cell, but without one the
  first frame may start several IDs for one plant. The score threshold (`--score`, default 0.4)
  trades misses against false positives (soil clods, shadows, pots). Very small seedlings need
  `--tile`.
* **Top-down projected area** is not biomass. Overlapping leaves and leaves growing out of the
  tray cell are under-counted or split. Treat `touching` / `merged` frames as approximate.
* **mm²** are only as good as `scale.json` and assume a flat scene at the height of the scale bar.
  At 30–40 cm, a 2 cm height difference changes the scale by about 5–7% (10–14% in area). Use
  `area_mm2_corrected` (see *Height correction*) for tall plants.

## Validating against hand annotation

1. Pick 10–20 frames across the experiment (early, middle, late, and some with touching plants).
2. Annotate plant outlines by hand (CVAT, Labelme or GIMP layers), exported as a label or binary
   PNG at full resolution.
3. Compare with `masks/<stem>.png`: per plant, IoU and area error. Also compare plant counts
   per frame and emergence dates against a manual log. For example:

   ```python
   import cv2, numpy as np
   pred = cv2.imread("masks/2026-12-01/camA_20261201T100000Z.png", cv2.IMREAD_UNCHANGED) > 0
   true = cv2.imread("hand/camA_20261201T100000Z.png", cv2.IMREAD_GRAYSCALE) > 0
   print("IoU", (pred & true).sum() / (pred | true).sum(), "area ratio", pred.sum() / true.sum())
   ```

4. Accept the method when the median IoU is ≥ 0.8 and the area error is within ±10% outside
   flagged frames, or pick the better of `color` and `sam3` for your tray. Keep the comparison
   with the dataset.

## Tests

* `tests/test_segment.py` (main venv, colour backend, never imports torch). Synthetic trays from
  `tests/make_synthetic.py::generate_tray`: detection counts, ID stability, cell assignment,
  mm² via `scale.json`, emergence and RGR, merged/touching flags, resume and idempotency, the
  parameter-change guard, the CSV schema, the CLI, and the dashboard plants API + segment job.
* `tests/test_heights.py`: ruler/soil/top click maths and perspective warnings, CSV import/export
  and rejected rows, the monotone height model (ramp, hold/extrapolate, group medians), the
  correction factor against (D / (D − h))² for D = 350, 1000 and 2000 mm, the profile path versus
  the pinhole and `--focal-mm` paths for the CM3 Wide (4608×2592) and HQ (4056×3040, 8 and 16 mm),
  the new `plants.csv` / `summary.csv` columns, and the `/heights/` dashboard routes.
* `tests/test_segment_distance.py` (main venv, no torch): trays rendered at the pixel sizes of the
  Wide at 35 cm, 1 m and 2 m and the HQ + 12 mm at 1.5 m. 1 and 2 cm seedlings found, specks below
  the mm² floor dropped; small trays (0.5–5 % of the frame) detected with and without `tray_roi`;
  cells inside a rotated / perspective `tray_roi` quad; the mm tracking gate (no jump to the
  neighbour at 2 m); `--tile auto` planned from mm/px and re-planned after OOM (mocked SAM, stand-in
  torch); profile scale before `scale.json`; undistortion (masks in sync, mapped back for the
  dashboard; skipped when `events.csv` invalidates the profile); `resolution_flag` and the
  warnings (run.json, CLI, dashboard). It also checks that the `test_segment` datasets still give
  the plants of `tests/data/segment_baseline_35cm.json`, made before these changes.
* `tests/test_segment_sam3.py` (optional) is skipped unless `.venv-sam` exists and SAM weights are
  in the Hugging Face cache. It runs the SAM backend on rendered synthetic seedling frames via
  `.venv-sam`.
