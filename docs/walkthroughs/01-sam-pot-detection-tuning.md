# Walkthrough 1: tuning the SAM pot labeller

Date of the work: 2026-12-16. Branch: `pot-detection`. Commit: `3502c77`
("SAM pot labeller: robust to camera distance and pot rotation").

This document explains what was changed in `desktop/trellis_pots/sam_label.py`, how the change
was tested, and how to repeat it. It was written after the work, from the commit, the README,
the logs, the JSON outputs and the experiment scripts. Each number says where it comes from.
Where a claim could not be traced to a file, it is marked **not re-verified**.

Terms used:

| term | meaning |
|---|---|
| SAM 3.1 | Meta's "Segment Anything" model. You give it a text prompt ("plant pot") and it returns masks (outlines) with a score from 0 to 1. |
| labeller | `sam_label.py`. It runs SAM on timelapse frames, filters the masks, and writes pot boxes as training labels for the small on-camera detector (PotNet). |
| IoU | Intersection over union. Overlap of two boxes divided by their combined area. 1.0 = identical, 0 = no overlap. |
| recall | Share of the reference pots that were found. 1.000 = every pot found. |
| false positive (FP) | A box where there is no reference pot. |
| "frames all correct" | Frames with no missed pot and no false positive. |
| tiling | Cutting the image into overlapping pieces (tiles) and running SAM on each piece, so small objects are bigger in the model's input. |
| NMS | Non-maximum suppression. Removing duplicate detections of the same object, keeping the one with the highest score. |
| classical labeller | The older, non-AI pot finder. Its boxes are in `pots/boxes_classical.json`. |

---

## 1. Goal and outcome

**Goal.** Make the SAM pot labeller work when the camera is at another height or angle, not only
at the one position used so far.

**Outcome.** On the real greenhouse frames nothing needed fixing: the old labeller already found
20 of 20 pots in every frame tested. The gain is robustness. It was measured by distorting 24
real frames to imitate other camera distances, rotations and lighting.

Before/after, 24 frames, 20 pots each. Source: `online_final2.log` (copied in full in
Appendix A) and the same table in `desktop/trellis_pots/README.md`.

| image | old filter: recall, frames all correct | new (default settings): recall, frames all correct | tiles used by new |
|---|---|---|---|
| as captured (pot side about 8 % of the width) | 1.000, 24/24 | 1.000, 24/24 | none |
| camera 1.4x closer (centre crop 70 %) | 0.939, 6/24 | 1.000, 24/24 | none |
| 1.7x further (scaled to 60 %) | 0.396, 0/24 | 1.000, 24/24 | 2x1 on 19 frames, none on 5 |
| 2.5x further (40 %) | 0.000, 0/24 | 1.000, 24/24 | 3x2 |
| 4x further (25 %) | 0.000, 0/24 | 0.917, 15/24 | 4x2 |
| turned 20 degrees | 1.000, 24/24 | 1.000, 24/24 | none |
| turned 45 degrees | 0.080, 0/24 | 1.000, 24/24 | none |
| 25 % brightness | 1.000, 24/24 | 1.000, 24/24 | none |
| purple grow-light cast | 1.000, 24/24 | 1.000, 24/24 | none |

The labels on the real frames did not move in any way that matters: 20 pots in all 372 + 109
frames, and the new boxes for sequence 0004 overlap the earlier SAM boxes with mean IoU 0.984
(section 7).

**Read this table with care.** The distances and rotations are simulated from one real camera
position. They test the filter logic. They do not prove the labeller works on a new real scene
(section 8).

---

## 2. Setup

### Environment

| item | value |
|---|---|
| Python | `~/miniconda3/envs/act3d-sam3/bin/python` (conda env `act3d-sam3`; holds the SAM 3 code with Mac patches, described in `/Users/Gardi004/Documents/ACT3d/sam/README.md`) |
| model file | `/Users/Gardi004/Documents/ACT3d/models/sam3.1/sam3.1_multiplex.pt` (hard-coded as `CKPT` in `sam_label.py`) |
| device | Mac GPU (`mps`). The labeller picks it automatically. |
| repo | `/Users/Gardi004/Documents/Trellis-Projects/Trellis Cam/trellis-cam` |
| data | `/Users/Gardi004/Documents/Trellis-Projects/Trellis Cam/trellis-cam-data` |

The folder name "Trellis Cam" has a space. Always quote paths.

### Input data used today

All of today's SAM runs used **1280x720 copies** of the frames, not the 3840x2160 originals. The
originals were on a drive that was not reachable during the work. The copies are the `images/`
folders that earlier label runs had written:

| folder | content |
|---|---|
| `pots/` | Sequence `001_0004`: 372 frames at 1280 px (339 train, 33 val) with classical labels. 600 frames were sampled, 228 were night frames and skipped (`pots/summary.json`). |
| `pots_0005/` | Sequence `001_0005`: 109 frames at 1280 px, all val, classical labels only. 150 sampled, 41 skipped. |
| `pots_sam/` | Sequence `001_0004`, the earlier SAM run on the 3840 px originals. 372 frames, 20 pots in each. |
| `Timelapse data/001_0004`, `001_0005` | The original 3840x2160 photos (3775 and 2640 files). Downloaded later in the day. **Not used by anything in this document.** |

### How to run the labeller

General form:

```bash
cd "/Users/Gardi004/Documents/Trellis-Projects/Trellis Cam/trellis-cam"
~/miniconda3/envs/act3d-sam3/bin/python -W ignore desktop/trellis_pots/sam_label.py SRC OUT [options]
```

`SRC` is either a camera timelapse folder (files named `TIMELAPSE_NNNN.JPG`) or any folder of
images (searched recursively). `OUT` is a new dataset folder.

The two label runs made today, rewritten for the current folder layout. The original command
lines are stored in the `info.command` field of each `boxes_sam.json`; they use the old data
location `/Users/Gardi004/Documents/Trellis-Projects/trellis-cam-data`.

```bash
cd "/Users/Gardi004/Documents/Trellis-Projects/Trellis Cam/trellis-cam"
PY=~/miniconda3/envs/act3d-sam3/bin/python
DATA="/Users/Gardi004/Documents/Trellis-Projects/Trellis Cam/trellis-cam-data"

# Sequence 0004: every image of the earlier run, same train/val split by frame number
$PY -W ignore desktop/trellis_pots/sam_label.py "$DATA/pots_sam/images" "$DATA/pots_sam_v2" --n 0

# Sequence 0005: every image, all into val, compared with that sequence's classical boxes
$PY -W ignore desktop/trellis_pots/sam_label.py "$DATA/pots_0005/images" "$DATA/pots_0005_sam_v2" \
    --n 0 --split val --classical "$DATA/pots_0005/boxes_classical.json"
```

Running these again overwrites `pots_sam_v2` and `pots_0005_sam_v2`. Use another `OUT` name if
you want to keep today's results. Each run took under 1 s per frame (0.92 and 0.93 s, from
`info.s_per_frame_wall`), so about 6 and 2 minutes.

To label from the original 4K photos (now available). **These two commands were not run today.**
They follow the labeller's documented options:

```bash
$PY -W ignore desktop/trellis_pots/sam_label.py "$DATA/Timelapse data/001_0004" "$DATA/pots_sam_4k" --n 600
$PY -W ignore desktop/trellis_pots/sam_label.py "$DATA/Timelapse data/001_0005" "$DATA/pots_0005_sam_4k" \
    --n 150 --last 2640 --split val --classical "$DATA/pots_0005/boxes_classical.json"
```

`--last` is the highest frame number of the sequence. Its default is 3775, which is right for
0004 only. `--n 600` and `--n 150` are the sample sizes the earlier runs used. The earlier 4K
SAM run took 1.9 s per frame (`pots_sam/boxes_sam.json`).

The unit tests need no model and run in under a second:

```bash
$PY -W ignore -m unittest tests.test_pots_sam_label     # 11 tests; passed when re-run for this document
```

---

## 3. Baseline, and how "correct" was judged

**There is no hand-made ground truth.** Nobody drew pot boxes by hand for these frames. Every
"reference" below is the output of an earlier automatic labeller:

- For `pots_sam` frames: the YOLO label files in `pots_sam/labels/`, made by the earlier SAM run.
- For `pots_0005` frames: the label files in `pots_0005/labels/`. That folder holds classical
  labels only (it has `boxes_classical.json` and no `boxes_sam.json`).

So "recall 1.000" means "found every pot the earlier labeller found", and a perfect score for
the old filter on unmodified frames is partly circular for the 16 `pots_sam` frames. Two facts
make the references usable all the same:

1. Every frame is known to show exactly 20 pots, and every run gives exactly 20 boxes per frame.
2. Two independent methods (classical and SAM) agree on all 7440 + 2180 boxes at IoU >= 0.5
   (`label_v2.log`, `label_0005.log`; section 7).

How a detection is scored (function `score` in `online.py`, same logic as `evaluate` in
`stress.py`):

1. Reference boxes are moved with the image (scaled, cropped or rotated).
2. Detected and reference boxes are paired greedily by IoU. A pair counts when IoU >= 0.5.
3. A reference pot without a partner is a miss. A detection without a partner is a false positive.
4. Reference pots that end up within 10 px of the frame edge are ignored: not counted as
   misses, and detections on them are not counted as false positives.
5. Detections whose centre lies outside the area of the original picture (the mirrored padding
   of the "further" images) are not scored at all.

Baseline result: the old code scores recall 1.000 and 24/24 on the unmodified frames
(`orig  old` line of the log). The earlier full run `pots_sam` also has 20 boxes in all 372
frames (`info.count_hist` in `pots_sam/boxes_sam.json`). There is no old-code SAM run over all
109 frames of sequence 0005; for that sequence the old code was only checked on the 8 test frames.

---

## 4. The stress test, step by step

The idea: take real frames, distort them the way a different camera position would, move the
reference boxes the same way, and count what each version of the filter finds.

### The 24 test frames

`online.py` takes frames evenly spread through each sequence: 16 of the 372 images in
`pots_sam/images` and 8 of the 109 in `pots_0005/images` (argument `--sets pots_sam:16 pots_0005:8`,
the default). All are 1280x720.

### The distortions ("variants")

Defined in `variant()` in `raw.py`. Reference boxes are transformed by `tref()` in `stress.py`.

| name | what it does | imitates |
|---|---|---|
| `orig` | nothing | the real camera |
| `crop70` | centre crop to 70 %, scaled back up to full size | camera 1.4x closer |
| `zoom60`, `zoom40`, `zoom25` | picture shrunk to 60 / 40 / 25 % and placed in the centre; the rest of the frame is filled with mirrored copies of the scene | camera 1.7x / 2.5x / 4x further away |
| `rot20`, `rot45` | rotated about the centre by 20 / 45 degrees, corners filled with grey | camera or bench turned |
| `dim25` | every pixel times 0.25 | dark greenhouse |
| `purple` | green channel times 0.45, blue 1.15, red 1.1 | LED grow light |

(A comment in `raw.py` says the zoom canvas is "blurred/grey". The code actually uses mirror
padding; the blurred canvas it builds first is overwritten.)

### Two stages

**Stage A, cached (fast iterations on filters).** `raw.py` ran SAM once per variant and saved
every raw mask to a pickle file (`raw_<variant>.pkl`, 0.2 to 0.9 GB each, about 3.8 GB in all).
`stress.py`, `v2.py`, `ana.py`, `jit.py`, `view.py` and `dbg.py` then tried filter ideas on the
cached masks without running SAM again. `v2.py` holds the prototype of the new filter
(`filter_v2`) with switches to turn each idea on or off. The printed results of this stage were
not saved to a log. Tiling cannot be tested this way, because tiles need new SAM runs.

**Stage B, live (the numbers in the table).** `online.py` runs the real code on each frame:

1. Load the frame, apply the variant.
2. Run SAM once on the full frame (`sam_label.run_batch`).
3. Filter those detections with the **old** code (`sam_label_old.py`, identical to
   `sam_label.py` at commit `badf398`) -> "old".
4. Run the **new** `detect_frame` with `--tile off` -> "new tile=off".
5. Run the **new** `detect_frame` with `--tile auto` (the default) -> "new tile=auto".
6. Score all three against the transformed reference boxes.

One detail in favour of the old code: its mask-cleaning kernel was tuned for 3840 px frames.
`online.py` scales it down for the 1280 px test images, "like at 4K" (comment in the script).
Without that, the old code would have been tested with settings it never ran with.

The command that produced the table (run from the scratch folder; see section 9 for how to run
the copies in this repo):

```bash
python -W ignore online.py orig zoom60 zoom40 zoom25 crop70 rot20 rot45 dim25 purple --dump fin2
```

The variant list and order are taken from the log. The `--dump fin2` part is inferred from the
names of the overlay images (`fin2_*.jpg`).

### Reading the overlay images

`--dump` writes one overlay per variant, for the first `pots_sam` frame (f0001).
Thin red = reference boxes. Thin magenta, slightly inset = boxes the old filter kept. Green boxes
with a score and a blue tint on the mask = the new result (the same style as the labeller's
`preview/` images).

As captured. Old and new agree:

![as captured](img/pot-detection/fin2_orig.jpg)

Camera 1.4x closer. The old filter drops the pots that became too big for its fixed size limit
(green boxes without a magenta box inside). Red boxes at the edge are cut pots and are ignored:

![crop70](img/pot-detection/fin2_crop70.jpg)

1.7x further. The old filter keeps fewer than half of the pots (recall 0.396 over the 24 frames):

![zoom60](img/pot-detection/fin2_zoom60.jpg)

2.5x further, 3x2 tiles. All pots in the centre copy are found. The mirrored copies around it
are also labelled, which is expected. Left of centre, low down, a seed tray on the side shelf is
labelled as a pot with score 0.53 (see section 8):

![zoom40](img/pot-detection/fin2_zoom40.jpg)

4x further, 4x2 tiles. Pots are about 25 px wide. Some are missed (recall 0.917):

![zoom25](img/pot-detection/fin2_zoom25.jpg)

Turned 45 degrees. The old filter kept almost nothing (recall 0.080). The red reference boxes
are larger than the green ones because a rotated box has a bigger upright bounding box than the
pot itself. That is also why the IoU in the rotation rows is only about 0.77:

![rot45](img/pot-detection/fin2_rot45.jpg)

---

## 5. Changes that were kept

All in `desktop/trellis_pots/sam_label.py`, commit `3502c77`. Evidence is from
`online_final2.log` unless stated.

### 5.1 Pot size taken from the scene

- **What.** The old filter kept only masks whose side was 4.5 to 11 % of the frame width. The new
  one first applies very wide limits (1.2 to 35 % of the width), then computes the median side of
  all remaining candidates (weighted by score) and keeps those within 0.7x to 1.4x of that median.
- **Why.** The fixed range fits one camera height. Closer or further, real pots fall outside it.
- **Flags.** `--size-tol LO HI` (default `0.7 1.4`). `--side-frac 0.045 0.11` switches back to
  the old fixed range.
- **Evidence.** `crop70`: recall 0.939 -> 1.000 (6/24 -> 24/24 frames). `zoom60`: 0.396 -> 1.000
  with tiling off. Unit tests `test_keeps_pots_at_any_scale`, `test_size_consensus_drops_outliers`,
  `test_fixed_side_frac_is_the_old_prior`.
- **Assumption.** All pots in one scene are about the same size.

### 5.2 Shape measured on a rotated rectangle, duplicates removed on masks

- **What.** The "is it roughly square and well filled" test now uses the smallest rectangle
  around the mask at any angle (aspect 0.65 to 1.55, fill at least 0.6), not the upright bounding
  box. Duplicate removal compares the masks themselves (IoU above 0.5, or 70 % of the smaller
  mask covered), not the boxes.
- **Why.** A square pot turned 45 degrees has an upright bounding box that is half empty, so it
  failed the fill test. The upright boxes of neighbouring turned pots also overlap, so box-based
  duplicate removal deleted real pots.
- **Flag.** None; always on. Constants `ASPECT`, `MIN_FILL`.
- **Evidence.** `rot45`: recall 0.080 -> 1.000 (0/24 -> 24/24). `rot20` unchanged at 1.000.
  Unit tests `test_rotated_pots_pass`, `test_duplicates_and_bridge`.

### 5.3 Automatic tiling for small pots

- **What.** SAM squeezes every image to 1008x1008 px. With `--tile auto`, the labeller estimates
  the pot side from the full-frame detections. If it is under 4.5 % of the frame's long side
  (about 45 px in SAM's input), the pot prompts run again on overlapping tiles, and the tile
  results are added before filtering. At most 4 tiles along a side. If the full frame shows no
  pot at all, coarse tiles are tried first, then finer ones.
- **Why.** Below about 45 px SAM's scores and recall drop.
- **Flags.** `--tile auto` (default), `--tile off`, `--tile RxC` (rows x columns, e.g. `2x3`).
  `--tile-below 0.045` sets the trigger.
- **Evidence.** `zoom40`: tile off 0.810 recall, 1/24 frames; auto 1.000, 24/24 (3x2 tiles).
  `zoom25`: tile off 0.000; auto 0.917, 15/24 (4x2 tiles).
- **Cost** ("auto extra" in the log, seconds per frame on top of the full-frame pass): about 0.3 s
  with no tiling, 1.5 s at `zoom60`, 4.4 s at `zoom40`, 5.3 s at `zoom25`. On the real frames no
  frame was tiled (`n_frames_tiled: 0` in both new runs), so real runs cost nothing extra.
- Unit tests `test_tile_offsets`, `test_tile_boxes_cover_and_overlap`, `test_plan_tiles`.

### 5.4 Pixel constants scale with the frame width

- **What.** The border margin (8 px at 3840), the mask-cleaning kernel and the row height used
  for sorting were fixed pixel values tuned at 3840 px. They now scale with the frame width.
- **Why.** So that 1280 px copies and 4K originals give the same answer.
- **Flag.** None.
- **Evidence.** Unit test `test_same_result_at_4k_and_1280` (synthetic masks). On real data: the
  new run on 1280 px copies matches the old run on 4K originals at mean IoU 0.984 (section 7).
  There is no direct test of the new code on real 4K frames.

### 5.5 Tray gate skipped when the trays were missed

- **What.** The filter keeps only pots whose centre lies inside a "metal tray" detection. Now,
  if fewer than half of the candidates would pass, the gate is skipped for that frame.
- **Why.** When trays are very small in the frame SAM misses them, and the gate then deleted
  real pots.
- **Flag.** None (constant `TRAY_MIN_INSIDE = 0.5`). `--tray-thr` (default 0.6) is the tray score.
- **Evidence.** Added in `patch4.py` during the small-pot work. Its separate effect was not
  logged. Covered by unit test `test_score_border_tray_shape`.

### 5.6 Convenience options

| option | what it does |
|---|---|
| `SRC` = any image folder, `--n 0` | Label every image of a folder (e.g. the `images/` of an earlier run), not only `TIMELAPSE_NNNN.JPG` folders. Used for both of today's runs. Test: `test_timelapse_and_image_folders`. |
| `--split auto\|train\|val` | `auto`: frame number 3021 and above is val. Or put everything in one split (used for sequence 0005). |
| `--classical-width 3840` | Width of the frames the classical boxes refer to. They are scaled to the SAM frame size before comparing. Needed today because classical boxes are in 3840 px units and the SAM run was on 1280 px images. |

### A change between the two test logs

There are two logs of the full test, `online_final.log` (09:16) and `online_final2.log` (09:37).
They differ in one result: `zoom40` with tiling off had 0.21 false positives per frame in the
first and 0.00 in the second. Some edit to the filter was made in between. Which one is not
recorded. One candidate: the docstring written by `patch3.py` gives the size tolerance as
0.62 to 1.6, and the committed value is 0.7 to 1.4. **Not re-verified.**

---

## 6. Tried and dropped

### Pot detection

| idea | where it was tested | result |
|---|---|---|
| Other prompts ("pot", "flower pot", "square plant pot", "soil"; one prompt only; three prompts) | `raw.py` cached these prompts for the unmodified frames (60 frames) and "square plant pot" for every variant; `ana.py` and `v2.py` compare prompt sets | Dropped; the default stays "plant pot" + "pot with soil". Numbers were printed to the terminal only. **Reported by the tuning run, not re-verified.** |
| Lower score threshold (0.35 instead of 0.5) | `v2.py` ("v2 thr.35") | Dropped. **Not re-verified.** Consistent with the final runs: the lowest kept score on real frames is 0.874 (0004) and 0.884 (0005), far above 0.5. |
| Fusing boxes across prompts (mean box, union, intersection of the masks of the same pot; box of the opened mask) | `jit.py`, which measures how much box edges move from one frame to the next under each scheme | Dropped. **Not re-verified.** |
| Temporal or layout consistency (using neighbouring frames or the tray grid) | No script found for this. `jit.py` measures frame-to-frame movement but does not apply any correction. | **Reported by the tuning run, not re-verified.** |

### Retraining PotNet

Judged not worthwhile, because the labels barely moved. Verified basis: new and old SAM boxes
for sequence 0004 differ by 0.38 px per edge on average at 1280 px (99th percentile 2.7 px,
largest 7.0 px; section 7). No training was run.

### Side study: leaf detection in `trellis_segment`

Question: would other prompts or tiling improve seedling detection in
`desktop/trellis_segment/backends/sam3.py`? Its defaults are prompts "seedling" + "plant",
score threshold 0.4, no tiling.

Method (`leaf.py`, `leaf_ana.py`):

1. 18 frames (12 of `pots_sam`, 6 of `pots_0005`), cropped to the area of the pots plus 25 px.
2. SAM run with seven prompts at a low threshold (0.15), without duplicate removal, for three
   tilings: none, 2x2, 3x3. Results cached in `leaf_off.pkl`, `leaf_2x2.pkl`, `leaf_3x3.pkl`.
3. **Pseudo ground truth, not hand labels:** inside each pot box, pixels with excess-green index
   above 0.10; the largest green blob of at least 8 px, plus green within 12 px of it, counts as
   "the plant". This gives 359 plants over the 18 frames.
4. A detection counts as a hit when it covers at least 30 % of a pseudo-plant and is at least
   30 % green. Otherwise it is a false positive.

The tuning run's own printed results were not saved. The table below was **re-scored for this
document from the three cached pickle files** with `leaf_ana.evaluate` (no SAM run). Threshold 0.4.

| setting | recall | FP per frame | IoU | coverage | s per frame |
|---|---|---|---|---|---|
| "seedling" + "plant", no tiling (current default) | 0.933 | 1.06 | 0.810 | 0.882 | 1.0 |
| same, 2x2 tiles | 0.944 | 0.50 | 0.776 | 0.820 | 3.5 |
| same, 3x3 tiles | 0.942 | 1.17 | 0.755 | 0.789 | 7.7 |
| "plant" only, no tiling | 0.933 | 0.78 | 0.810 | 0.880 | |
| "green leaves" only, no tiling | 0.933 | 0.33 | 0.809 | 0.878 | |
| "small green plant" only, no tiling | 0.933 | 1.06 | 0.812 | 0.885 | |
| "leaf" only, no tiling | 0.925 | 31.28 | 0.517 | 0.550 | |
| "sprout" only, no tiling | 0.000 | 0.00 | | | |
| "rosette" | no detection at score 0.15 or above in any setting | | | | |

Reading: recall moves by about 1 percentage point (4 plants of 359) between settings. Tiling
finds a few more plants but outlines them worse and costs 3.5x to 7.7x the time. "leaf" returns
single leaves, so it splits plants and floods the frame with detections. The pseudo ground truth
is a colour threshold, and differences this small are inside its error. Decision: leave
`trellis_segment` unchanged. `leaf_fp.py` lists the false positives and missed blobs, and
`leaf_view.py` draws them; their output was not saved.

One more observation from the re-scoring: requiring detections to be at least 30 % green
(`min_green=0.3`) cuts false positives from 1.06 to 0.06 per frame with no tiling, at the same
recall. This was not adopted either. It is scored against a reference built from the same
green index, so it flatters itself.

---

## 7. Outputs, and how to compare runs

### Where the outputs are

In `/Users/Gardi004/Documents/Trellis-Projects/Trellis Cam/trellis-cam-data`:

| folder | made by | frames | pots per frame | notes |
|---|---|---|---|---|
| `pots_sam_v2/` | new labeller, today | 372 (339 train, 33 val) | 20 in all 372 | input: `pots_sam/images` at 1280 px; no frame tiled; lowest score 0.874 |
| `pots_0005_sam_v2/` | new labeller, today | 109 (all val) | 20 in all 109 | input: `pots_0005/images` at 1280 px; no frame tiled; lowest score 0.884 |
| `pots_sam/` | old labeller, earlier | 372 | 20 in all 372 | input: 4K originals |

Each output folder contains:

| item | content |
|---|---|
| `images/{train,val}/fNNNN.jpg` | frames, long side 1280 px |
| `labels/{train,val}/fNNNN.txt` | YOLO labels: `0 cx cy w h`, as fractions of the image |
| `masks/fNNNN.png` | one image per frame; pixel value k = the k-th pot |
| `preview/` | about 20 overlays to check by eye |
| `boxes_sam.json` | boxes and scores per frame, plus `info`: all settings, reject counts, timing, and the exact command |
| `data.yaml` | dataset file for training |
| `compare_sam_vs_classical.csv`, `compare/` | per-frame agreement with the classical boxes, and overlays of the 8 worst frames |

Note that the boxes in `pots_sam_v2/boxes_sam.json` are in 1280 px units and those in
`pots_sam/boxes_sam.json` are in 3840 px units (field `W` per frame).

### Agreement numbers

| comparison | frames | unmatched boxes | mean IoU | source |
|---|---|---|---|---|
| `pots_sam_v2` vs old SAM labels `pots_sam` | 372 | 0 | 0.984 (lowest 0.879) | recomputed for this document with `cmp_runs.py` |
| `pots_sam_v2` vs classical `pots` | 372 | 0 of 7440 | 0.862 | `label_v2.log`, last line |
| `pots_0005_sam_v2` vs classical `pots_0005` | 109 | 0 of 2180 | 0.873 | `label_0005.log`, last line |

Do not mix up 0.984 and 0.862. The log line printed at the end of a label run always compares
with the **classical** boxes. The 0.984 against the old SAM boxes needs the extra step below.
There are no old SAM labels for sequence 0005, so no such figure exists for it.

### How to compare two runs

Against classical boxes, without running SAM again:

```bash
$PY -W ignore desktop/trellis_pots/sam_label.py x "$DATA/pots_sam_v2" --compare-only
$PY -W ignore desktop/trellis_pots/sam_label.py x "$DATA/pots_0005_sam_v2" --compare-only \
    --classical "$DATA/pots_0005/boxes_classical.json"
```

(`x` stands in for the unused `SRC` argument. This rewrites the CSV and the `compare/` overlays.
These two commands were not run for this document.)

Against another SAM run, with `cmp_runs.py` (after the path fix in section 9):

```bash
cd docs/walkthroughs/scripts/pot-detection
$PY -W ignore cmp_runs.py pots_sam_v2/boxes_sam.json pots_sam/boxes_sam.json 3840
```

Arguments: new run, reference run (both relative to the data folder), and the frame width of the
reference boxes. Output when run for this document:

```
pots_sam/boxes_sam.json frames 372 unmatched 0 mean IoU 0.9844 min 0.879 edge diff px mean 0.38 p99 2.7 max 7.0
score min 0.874 p1 0.897 median 0.941
```

By eye: open `pots_sam_v2/preview/` and `pots_sam_v2/compare/`.

---

## 8. Limits, open points, next steps

**Limits**

- **Simulated views only.** Every "closer", "further" and "turned" image was made from the one
  real camera position. A really higher camera also changes perspective, blur, and what else is
  in view. No photo from another height has been tested.
- **No hand-made ground truth.** References are earlier automatic labels (section 3).
- **1280 px inputs.** All of today's SAM runs used 1280x720 copies. The new code has not been
  run on the 3840 px originals. In the simulated "4x further" images a pot has about 25 px in
  total, so a tile cannot show more detail than that. Tiles cut from a 4K photo would hold three
  times more real pixels per pot, so small-pot results may be better than the table says. This
  is untested.
- **One pot size per scene.** The size filter assumes all pots are about the same size. A bench
  with two clearly different pot sizes needs a wider `--size-tol` or a fixed `--side-frac`.
- **4x further is not solved.** Recall 0.917, 15 of 24 frames fully correct, and tiling is
  capped at 4 tiles per side.
- **False positive at small scale.** At 2.5x further, a side-shelf seed tray that is pot-sized
  at that scale was labelled as a pot (score 0.53). The README states that 4 of about 2900
  detections in the mirrored padding scored under 0.7, and real pots 0.75 or more. This came
  from `lowscore.py`; its output was not saved. **Reported by the tuning run, not re-verified.**
  On a new scene, look at `preview/` and raise `--thr` if needed.
- **Circular baseline.** For the 16 `pots_sam` test frames the reference was made by the old
  filter, so the old filter cannot do worse than 1.000 on the unmodified frames.
- **24 frames, two sequences, one greenhouse bench.** Both sequences show the same setup with
  20 pots.
- **Tray gate and scaling constants** have unit tests on synthetic masks but no separate
  measurement on real images.

**Open points**

- Which edit changed the `zoom40` false positives between the two logs (section 5).
- The evidence for the dropped ideas in section 6 exists only as scripts, not as saved output.

**Next steps**

1. Run the new labeller on the 4K originals in `Timelapse data/` (commands in section 2) and
   compare with `pots_sam` using `cmp_runs.py` (reference width 3840).
2. Take a few photos from other heights and angles, and hand-label 10 to 20 of them. That gives
   a real test and the first true ground truth.
3. Re-run the test with a 4K source to see where tiling is really needed.
4. If a bench with mixed pot sizes comes up, test `--size-tol` there first.

---

## 9. Scripts copied to `docs/walkthroughs/scripts/pot-detection/`

All files are unchanged copies from the session's scratch folder. They were written as quick
experiment code: dense, few comments.

**Hard-coded old paths.** Every script points at the old locations
`/Users/Gardi004/Documents/Trellis-Projects/trellis-cam` (repo) and `.../trellis-cam-data` (data).
The folders now live under `Trellis Cam/`. To make working copies, copy the folder somewhere and
run this there (it fixes both paths; tested on `cmp_runs.py` for this document):

```bash
sed -i '' 's#Trellis-Projects/trellis-cam#Trellis-Projects/Trellis Cam/trellis-cam#g' *.py
```

Run the scripts from inside their own folder (they import each other), with
`~/miniconda3/envs/act3d-sam3/bin/python -W ignore`.

**The cached-mask scripts need `raw_<variant>.pkl` files** made by `raw.py`. Those files
(3.8 GB) were in the scratch folder and are not kept.

**Warning for `stress.py`, `ana.py`, `view.py`.** Their "baseline" calls `filter_pots` from the
current `sam_label.py`. When they were written that was the old filter. Now it is the new one.
To measure the old filter today, use `online.py`, which imports `sam_label_old.py`.

| file | what it does | how to run | reusable? |
|---|---|---|---|
| `online.py` | **The main test.** Old filter vs new (tile off / auto) on distorted frames, live SAM. Produced the before/after table. | `python online.py orig zoom60 zoom40 zoom25 crop70 rot20 rot45 dim25 purple [--dump PREFIX] [--sets pots_sam:16 pots_0005:8] [--thr 0.5]`. Runs SAM: several minutes per variant with tiling. | Yes, after the path fix. Needs `raw.py`, `stress.py`, `ana.py`, `sam_label_old.py` beside it. |
| `sam_label_old.py` | The labeller before the change (identical to `sam_label.py` at commit `badf398`). Imported by `online.py` as "old". | Not run directly. Same as `git show badf398:desktop/trellis_pots/sam_label.py`. | Yes, as the reference for `online.py`. |
| `raw.py` | Defines the distortions (`variant`). Run as a program, it caches raw SAM masks for a set of frames and one variant in a pickle. | `python raw.py raw_zoom40.pkl --prompts "plant pot" "pot with soil" "square plant pot" --sets pots_sam:16 pots_0005:8 --variant zoom40`. Runs SAM. | Yes, after the path fix. Default `--sets` is 40 + 20 frames, not 16 + 8. |
| `stress.py` | Moves reference boxes with the image (`tref`), scores a filter on cached masks (`evaluate`). | `python stress.py zoom40 rot45` (needs `raw_zoom40.pkl` etc.) | `tref` and `evaluate`: yes. The `baseline` in it: see warning above. |
| `ana.py` | Helpers to load a cache (`load`) and read reference labels (`ref`). As a program: compares prompts on cached masks. | `python ana.py raw_orig.pkl` | Helpers: yes, after the path fix. Main part: one-off. |
| `v2.py` | Prototype of the new filter with on/off switches (rotated rectangle, mask NMS, size consensus, prompts, threshold). Superseded by the committed code. | `python v2.py zoom60 rot45` (needs the caches) | One-off. Kept as the record of what was compared. Its tolerance default (0.62 to 1.6) is not the committed one. |
| `cmp_runs.py` | Compares one label run with another (or with classical boxes): unmatched boxes, IoU, edge differences in px, score range. | `python cmp_runs.py pots_sam_v2/boxes_sam.json pots_sam/boxes_sam.json 3840`. No SAM, a few seconds. | **Yes.** The most useful script here for future runs. |
| `lowscore.py` | Counts low-score detections inside and outside the scored region of the "further" images (the seed-tray false positive). | `python lowscore.py zoom40 zoom25`. Runs SAM. | One-off. |
| `jit.py` | Frame-to-frame movement of box edges under several box-fusion schemes and prompts. | `python jit.py` (needs `raw_orig.pkl`) | One-off (dropped idea). |
| `view.py` | Draws raw "plant pot" masks and kept boxes for one cached frame. | `python view.py zoom40 0 out.jpg [x0 y0 x1 y1]` | Throwaway debugging. |
| `dbg.py` | Prints reject counts and draws all masks for one cached frame, using `v2.py`. | `python dbg.py rot45 0` | Throwaway debugging. |
| `dbg2.py` | Prints, for every third test frame at `zoom25`, the detections, pot-size estimate, tile grid and kept count. | `python dbg2.py`. Runs SAM. | Throwaway debugging. |
| `leaf.py` | Leaf study: runs the real `trellis_segment` SAM backend with seven prompts on 18 tray crops and caches the detections. | `python leaf.py off leaf_off.pkl`, `python leaf.py 2x2 leaf_2x2.pkl`, `python leaf.py 3x3 leaf_3x3.pkl`. Runs SAM. | Yes, after the path fix. |
| `leaf_ana.py` | Builds the colour-threshold pseudo ground truth and scores prompts, thresholds and a green gate on a leaf cache. | `python leaf_ana.py leaf_off.pkl` | Yes, after the path fix (it also needs the frame images at the path stored in the cache). |
| `leaf_fp.py` | Lists the false positives and the sizes of missed pseudo-plants. | `python leaf_fp.py leaf_off.pkl` | One-off. |
| `leaf_view.py` | Draws pseudo ground truth (red) and detections (yellow) for one frame. | `python leaf_view.py leaf_off.pkl 0 out.jpg [thr]` | Throwaway debugging. |

**Not copied.** `patch1.py` to `patch6.py` were the edits applied to `sam_label.py` step by step
(text replacements on the file). Their combined effect is the commit; use `git show 3502c77`.
Not copied either: the cache files (`raw_*.pkl`, `leaf_*.pkl`) and the logs. The log that matters
is reproduced below.

---

## Appendix A: `online_final2.log` (the source of the before/after table)

Columns: variant, code version, recall, false positives per frame, mean IoU of matched boxes,
frames all correct. The `tiles` lines give the tile grid (columns, rows) that `--tile auto` chose
and for how many frames, and the extra seconds per frame.

```
orig     old            recall 1.000  fp/frame 0.00  iou 0.947  perfect 24/24
orig     new tile=off   recall 1.000  fp/frame 0.00  iou 0.947  perfect 24/24
orig     new tile=auto  recall 1.000  fp/frame 0.00  iou 0.947  perfect 24/24
orig     tiles {(1, 1): 24}  auto extra 0.33 s/frame
zoom60   old            recall 0.396  fp/frame 0.00  iou 0.937  perfect 0/24
zoom60   new tile=off   recall 1.000  fp/frame 0.00  iou 0.935  perfect 24/24
zoom60   new tile=auto  recall 1.000  fp/frame 0.00  iou 0.934  perfect 24/24
zoom60   tiles {(2, 1): 19, (1, 1): 5}  auto extra 1.51 s/frame
zoom40   old            recall 0.000  fp/frame 1.54  iou 0.000  perfect 0/24
zoom40   new tile=off   recall 0.810  fp/frame 0.00  iou 0.916  perfect 1/24
zoom40   new tile=auto  recall 1.000  fp/frame 0.00  iou 0.930  perfect 24/24
zoom40   tiles {(3, 2): 24}  auto extra 4.35 s/frame
zoom25   old            recall 0.000  fp/frame 0.00  iou 0.000  perfect 0/24
zoom25   new tile=off   recall 0.000  fp/frame 0.00  iou 0.000  perfect 0/24
zoom25   new tile=auto  recall 0.917  fp/frame 0.00  iou 0.909  perfect 15/24
zoom25   tiles {(4, 2): 24}  auto extra 5.30 s/frame
crop70   old            recall 0.939  fp/frame 0.00  iou 0.941  perfect 6/24
crop70   new tile=off   recall 1.000  fp/frame 0.00  iou 0.940  perfect 24/24
crop70   new tile=auto  recall 1.000  fp/frame 0.00  iou 0.940  perfect 24/24
crop70   tiles {(1, 1): 24}  auto extra 0.29 s/frame
rot20    old            recall 1.000  fp/frame 0.00  iou 0.775  perfect 24/24
rot20    new tile=off   recall 1.000  fp/frame 0.00  iou 0.775  perfect 24/24
rot20    new tile=auto  recall 1.000  fp/frame 0.00  iou 0.775  perfect 24/24
rot20    tiles {(1, 1): 24}  auto extra 0.34 s/frame
rot45    old            recall 0.080  fp/frame 0.00  iou 0.698  perfect 0/24
rot45    new tile=off   recall 1.000  fp/frame 0.00  iou 0.771  perfect 24/24
rot45    new tile=auto  recall 1.000  fp/frame 0.00  iou 0.771  perfect 24/24
rot45    tiles {(1, 1): 24}  auto extra 0.33 s/frame
dim25    old            recall 1.000  fp/frame 0.00  iou 0.943  perfect 24/24
dim25    new tile=off   recall 1.000  fp/frame 0.00  iou 0.943  perfect 24/24
dim25    new tile=auto  recall 1.000  fp/frame 0.00  iou 0.943  perfect 24/24
dim25    tiles {(1, 1): 24}  auto extra 0.33 s/frame
purple   old            recall 1.000  fp/frame 0.00  iou 0.943  perfect 24/24
purple   new tile=off   recall 1.000  fp/frame 0.00  iou 0.943  perfect 24/24
purple   new tile=auto  recall 1.000  fp/frame 0.00  iou 0.943  perfect 24/24
purple   tiles {(1, 1): 24}  auto extra 0.24 s/frame
```

Note on the `zoom40 old` line: 1.54 false positives per frame and recall 0. A likely reason is
that at this scale the old fixed size range no longer fits single pots and instead fits larger
objects. This was not checked.
