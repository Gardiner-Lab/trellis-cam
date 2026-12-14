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
       [--checkpoint auto|sam3.1|sam3|FILE] [--device auto|cuda|cpu] [--tile off|auto|RxC] [--fp32]
       [--color-method exg|hsv] [--exg-threshold 0.10]
       [--start YYYY-MM-DD] [--end YYYY-MM-DD] [--hours HH:MM-HH:MM] [--every N] [--triggers schedule]
       [--limit N] [--min-brightness 10] [--layout tray.yaml] [--min-area PX] [--gate 60] [--max-missed 12]
       [--overlays N] [--overlay-width 1600] [--video] [--force] [--dry-run]
```

* `--every N`, `--start/--end`, `--hours` and `--triggers` select frames the same way as
  `trellis_render`. Frames darker than `--min-brightness` (lights off) are recorded as skipped.
* `--limit N` segments at most N new frames, in time order, then stops; run again to continue.
* `--overlays N` writes a QC JPEG every N frames (masks, IDs, tray grid; merged or touching plants
  are outlined in red). `--video` encodes them to `overlays.mp4` with the renderer's ffmpeg.
* `--force` deletes the previous results and starts over. If the backend, prompts, layout or
  tracker settings differ from the existing results, the run refuses to start without `--force`,
  so results from two settings are never mixed.
* `--dry-run` lists what would be processed.

The dashboard's **Plants → Run segmentation** button runs the same CLI as a background job (one
job at a time, shared with renders). The colour backend uses the dashboard's own Python, and
`sam3` uses `.venv-sam` (or `%TRELLIS_SAM_PYTHON%`).

## Tray layout (`tray.yaml`)

If `DATA_DIR/tray.yaml` exists, it is used automatically; otherwise pass it with `--layout`.

```yaml
corners: [[412, 300], [3610, 296], [3622, 2710], [405, 2718]]  # TL, TR, BR, BL, full-res pixels
# corners: auto     # detect the tray rectangle on the first frame (best effort, then frozen)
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
while you measure. The perspective between the four corners is handled, so a slightly tilted
camera is fine. `corners: auto` looks for a large rectangular region that contrasts with the
bench. Check the grid in the first overlay; the detected corners are frozen in
`layout_resolved.json`. A pure CSV layout also works: `cell,plant_id,genotype,treatment` rows plus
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
| `run.json` | tool version, backend + model + prompts + parameters, filters, timings, devices, peak VRAM, history of earlier runs |
| `frames/<day>/<stem>.json` | per-frame results: every plant with measurements and flags (dark frames: `"skipped": "dark"`) |
| `masks/<day>/<stem>.png` | full-resolution label image, value = plant `label` (8-bit, or 16-bit if > 255 labels); ~35 KB at 12 MP |
| `overlays/<day>/<stem>.jpg` | optional QC overlays |
| `plants.csv` | one row per plant per frame: `timestamp_utc, timestamp_local, t, frame, plant_id, label, cell, genotype, treatment, area_px, area_mm2, bbox_x/y/w/h, centroid_x/y, mean_r/g/b, exg_mean, perimeter_px, perimeter_mm, hull_area_px, solidity, score, flags` |
| `summary.csv` | one row per plant per local day: median/max area, `rgr_per_day = ln(A_d / A_prev) / days` on daily medians, emergence, first/last seen, flagged-frame count, notes (`short_lived`) |
| `tracks.json` | plant registry: label, id, cell, first/last seen, status |
| `layout_resolved.json` | the tray layout actually used |
| `overlays.mp4` | optional overlay timelapse |

`area_mm2` uses the dashboard's `scale.json` (Review → *Measure scale*), rescaled if it was
measured on a frame of another resolution. The scale is valid at the height of the scale bar; put
the bar at the height of the soil or leaves. With no `scale.json`, mm columns are empty. All
pixel values are in full-resolution frame pixels. `_analysis/` is skipped by the renderer's and
dashboard's frame discovery, so masks and overlays never show up as frames.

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
* `--tile auto` (≈2×2 for 12 MP) or `--tile 2x3` runs the model on overlapping crops of the full
  frame. Masks cut by an inner tile edge are dropped (the overlapping tile has them whole), and
  the rest go through mask NMS. Use it only when seedlings are too small at 1008 px. At 30–40 cm
  with the Camera Module 3 Wide, one 1008 px pixel is roughly 0.4–0.5 mm, so cotyledon-stage
  seedlings are only ~5–10 model pixels across. Try `--tile auto` for the first days, and compare
  counts on a few frames. Time scales with the number of tiles.
* CPU SAM 3 works on this PC but is slow. sam3 itself builds some tensors on `"cuda"`
  unconditionally, so it cannot run on a computer without an NVIDIA GPU at all. The backend moves
  those caches when it falls back to the CPU. Use the colour backend for quick looks, and SAM 3
  on the GPU for the real run, `--every 6` (hourly) if needed.

Why per-frame SAM 3 and not the SAM 3 / 3.1 video predictor: the video predictor keeps all frames
and a per-object memory bank on the GPU, which is too much for 4 GB with hundreds of 12 MP frames.
Its SAM 3.1 multiplex version requires CUDA + FlashAttention-3 (Hopper GPUs), and its kernels need
Triton. Seedlings taken 10 minutes apart barely move, so per-frame detection plus the tracker
above is cheaper and adequate.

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
  At 30–40 cm, a 2 cm height difference changes the scale by about 5–7% (10–14% in area).

## Validating against hand annotation

1. Pick 10–20 frames across the experiment (early, middle, late, and some with touching plants).
2. Annotate plant outlines by hand (CVAT, Labelme or GIMP layers), exported as a label or binary
   PNG at full resolution.
3. Compare with `masks/<day>/<stem>.png`: per plant, IoU and area error. Also compare plant counts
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
* `tests/test_segment_sam3.py` (optional) is skipped unless `.venv-sam` exists and SAM weights are
  in the Hugging Face cache. It runs the SAM backend on rendered synthetic seedling frames via
  `.venv-sam`.
