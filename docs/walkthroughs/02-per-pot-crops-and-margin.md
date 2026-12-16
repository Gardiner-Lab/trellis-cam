# 02 - Per-pot crops and the crop margin

Date of the work: 2026-12-16. Branch: `pot-detection`. Commit: `0c8cdda` ("Per-pot crops: default margin 0").

## 1. Goal and outcome

**Goal.** Show what the per-pot crops will look like for the newly labelled pots, before any device produces them.

**Outcome.**

- Mock-up crops were cut from the 1280x720 labelled frames with the device's own crop rule.
- With the default margin of 15 %, most crops also showed a strip of a neighbouring pot.
- Three options were compared. Margin 0 was chosen.
- The default margin in the device code is now 0 (commit `0c8cdda`).
- With margin 0, 18 of 20 crops show only their own pot.

All paths below are relative to the repo root:
`/Users/Gardi004/Documents/Trellis-Projects/Trellis Cam/trellis-cam`.
The folder name "Trellis Cam" contains a space. Quote it in the shell.

## 2. The crop rule

The rule lives in `device/trellis_cam/pots.py`, in `crop_window`. `save_crops` applies it on the device.

For one pot, given its box `[x1, y1, x2, y2]` from the reference layout:

1. Take the larger side of the box.
2. Multiply it by `(1 + 2 x margin)`. This is the side of a square window. The margin is added on every side, so it counts twice.
3. Round the side to whole pixels. It is never smaller than 2 px and never larger than the shorter side of the photo.
4. Centre the square on the centre of the box.
5. If the square sticks out of the photo, shift it back inside. It is shifted, not shrunk.

Two more points matter for timelapses:

- The window is **fixed per pot**. It comes from the reference layout, not from the detection in each photo. So the crop does not wobble from photo to photo, and a pot that is missing in one photo is still cropped.
- On the device, `save_crops` cuts the window from the **full-resolution photo**. The reference boxes are scaled to the size of that JPEG first. Each crop is resized to a square of `pots.crops.size` pixels (default 512) and saved as a JPEG with quality `pots.crops.quality` (default 90) at `<data dir>/pots/<pot id>/<photo name>.jpg`.

### Worked example

Pot #10 of `pots_sam_v2`, frame `f0001`, has the box `[556, 373, 649, 465]` in a 1280x720 frame. It is 93 px wide and 92 px high. Its centre is (602.5, 419).

| Case | Side | Window `[x1, y1, x2, y2]` |
|---|---|---|
| margin 0.15, 1280x720 | 93 x 1.30 = 120.9, rounded 121 px | `[542, 358, 663, 479]` |
| margin 0, 1280x720 | 93 px | `[556, 372, 649, 465]` |
| margin 0, 3840x2160 photo, box given in 1280x720 | 93 x 3 = 279 px | `[1668, 1118, 1947, 1397]` |

Why the neighbours come in at margin 0.15: the pot to the left (#9) has its right edge at x = 556. The pot below (#14) has its top edge at y = 465. The pots touch. The 0.15 window starts at x = 542 and ends at y = 479. So it holds a 14 px strip of #9 and a 14 px strip of #14.

Example of the shift: a box `[5, 300, 105, 380]` at the left edge with margin 0.15 gives a side of 130 px. Centred, it would start at x = -10. It is shifted to `[0, 275, 130, 405]`.

To recompute these numbers (run from the repo root; `crop_window` itself needs no OpenCV):

```bash
cd "/Users/Gardi004/Documents/Trellis-Projects/Trellis Cam/trellis-cam"
.venv/bin/python - <<'EOF'
import sys
sys.path.insert(0, "device")
from trellis_cam.pots import crop_window
b = [556, 373, 649, 465]
print(crop_window(b, (1280, 720), 0.15))              # [542, 358, 663, 479]
print(crop_window(b, (1280, 720), 0.0))               # [556, 372, 649, 465]
print(crop_window(b, (3840, 2160), 0.0, (1280, 720))) # [1668, 1118, 1947, 1397]
print(crop_window([5, 300, 105, 380], (1280, 720), 0.15))  # [0, 275, 130, 405]
EOF
```

## 3. Inputs

| Data set | Folder (next to the repo) | Frames | Pots per frame |
|---|---|---|---|
| `pots_sam_v2` | `../trellis-cam-data/pots_sam_v2` | 372 (`f0001` to `f3775`) | 20 |
| `pots_0005_sam_v2` | `../trellis-cam-data/pots_0005_sam_v2` | 109 (`f0001` to `f2640`) | 20 |

Each folder holds `boxes_sam.json` (the v2 SAM pot boxes, per frame) and the 1280x720 frames under `images/train` and `images/val`. How these boxes were made is in the pot-labelling walkthrough of this series.

The scripts were written in a temporary scratch folder that will be wiped. Unchanged copies are in `docs/walkthroughs/scripts/crops/`. The commands below use those copies.

## 4. Step 1 - Mock-up crops with the old default (margin 0.15)

Script: `scripts/crops/make.py`. For each data set it:

1. Reads the boxes of the first frame (`f0001`) and uses them as the "reference layout".
2. Numbers the pots: rows top to bottom, then left to right inside a row.
3. Computes one window per pot with `crop_window(box, (W, H), 0.15)`.
4. Writes a sheet with all 20 pots in the first frame. Each tile is labelled with the pot number and the window width in px.
5. Writes a second sheet: 4 pots (#1, #7, #14, #20) over 8 frames spread evenly over the series. The windows are those of the first frame, as on the device.

Run:

```bash
cd "/Users/Gardi004/Documents/Trellis-Projects/Trellis Cam/trellis-cam"
mkdir -p /tmp/crops_demo
.venv-train/bin/python docs/walkthroughs/scripts/crops/make.py /tmp/crops_demo
```

Printed output:

```
pots_sam_v2 372 frames (1280, 720) windows px: [118, 118, 120, ..., 135, 143]
pots_0005_sam_v2 109 frames (1280, 720) windows px: [118, 120, 120, ..., 133, 144]
```

All 20 pots of `pots_sam_v2`, first frame, margin 0.15:

![All pots, margin 0.15](img/crops/margin015_pots_sam_v2_all_pots_f0001.jpg)

Other sheets from this step:
[pots_sam_v2 over time](img/crops/margin015_pots_sam_v2_over_time.jpg),
[pots_0005 all pots](img/crops/margin015_pots_0005_sam_v2_all_pots_f0001.jpg),
[pots_0005 over time](img/crops/margin015_pots_0005_sam_v2_over_time.jpg).

**What the owner saw.** A second pot is often in the picture. It is worst in the lower tray (#9 to #20), where the pots touch. The upper tray (#1 to #8) has gaps left and right, but the pot below still shows.

**Cause.** The margin adds 15 % of the pot size on every side. That is about 14 px in these frames. The pots are packed closer than that.

A count on the boxes confirms it. In both data sets, 18 of 20 windows at margin 0.15 hold a strip of at least 5 px of another pot's box (up to 20 px). The two exceptions are #3 and #8, which stand alone in the right column of the upper tray. (This count was made for this document with a few lines of Python on `boxes_sam.json`. It is not one of the scripts.)

## 5. Step 2 - Three variants compared

Script: `scripts/crops/variants.py`. It takes 8 pots of `pots_sam_v2`, frame `f0001`, and cuts each one three ways.

Run:

```bash
.venv-train/bin/python docs/walkthroughs/scripts/crops/variants.py /tmp/crops_demo
```

It prints nothing and writes `/tmp/crops_demo/crop_variants.jpg`:

![Crop variants A, B, C](img/crops/crop_variants.jpg)

The columns are, in the numbering of the sheets above: #4, #8, #9, #10, #11, #14, #17, #20. The tiles carry only the variant label, not the pot number.

| Variant | How | Neighbouring pots | Pot size in the crop | Leaves past the rim |
|---|---|---|---|---|
| A: margin 0.15 (old default) | square window, 15 % extra on each side | visible as strips at the edges | about 77 % of the crop width | kept, up to 15 % of the pot size |
| B: margin 0 | square window = the pot's box | gone | fills the crop | cut off |
| C: margin 0.15 + greyed | window as A; everything outside the pot's box washed to grey | still visible as grey "ghosts" | about 77 % of the crop width | greyed, so lost for viewing and for measuring |

### Why B was chosen

- B removes the neighbours. That was the problem to solve.
- C does not solve it. The neighbours are still there, only paler. C also changes pixels, so the crop is no longer a plain cut of the photo.
- C has the same cost as B (leaves outside the box are lost) and wastes 23 % of the crop width on grey.
- B gives the plant the most pixels: the pot fills the whole 512 px crop.

### The trade-off

The margin was there for a reason: leaves that grow past the pot rim. With margin 0 those leaves are cut off at the edge of the box.

The plants in these data sets are small seedlings, far from the rim. So nothing is lost now.

**When to raise the margin again:** when rosettes reach the rim of the pot. Then set `pots.crops.margin` to about 0.15 on the device (section 7) and accept that neighbours come back into the crop. Any value from 0 to 2 is valid. Widely spaced pots can use a margin from the start.

## 6. Step 3 - The default is now 0 (commit `0c8cdda`)

The owner chose margin 0. The commit changed three files:

| File | Change |
|---|---|
| `device/trellis_cam/pots.py` | `CONFIG_DEFAULTS["crops"]["margin"]`: 0.15 -> 0.0. Default argument `margin` of `crop_window`, `crop_windows` and `save_crops`: 0.15 -> 0.0. The example in one error message. |
| `device/config.example.yaml` | `pots.crops.margin: 0`, with a comment on when to raise it. |
| `tests/test_device_pots.py` | The expected default in `TestConfig` now has `"margin": 0.0`. |

To read it:

```bash
git show 0c8cdda
```

To check the tests (40 passed when this document was written):

```bash
.venv/bin/python -m pytest tests/test_device_pots.py -q
```

## 7. Setting the margin on a device

The key is `pots.crops.margin` in the device's config file, `~/trellis/config.yaml` on the Pi:

```yaml
pots:
  crops:
    enabled: true
    margin: 0        # 0 = the pot itself. 0.15 = 15 % extra on each side
    size: 512
    quality: 90
```

Then restart the service:

```bash
sudo systemctl restart trellis-cam
```

Rules:

- The value is a fraction of the pot's larger side, from 0 to 2.
- If the key is absent, the code default applies. After an update to this commit, that is 0.
- If the Pi's own `config.yaml` sets the key explicitly, that value stays. Such a Pi keeps 0.15 until the line is edited.

### Effect on existing timelapses

- Crops that are already on disk are not cut again. No code that re-cuts old crops was found in `device/trellis_cam`.
- New crops use the new window. So on a Pi that already has crops, the framing jumps at the switch: the pot suddenly looks about 1.3 times larger.
- The per-pot timelapse (`timelapse/<experiment>/pots/<pot id>.mp4`) therefore shows a visible cut at that moment. The video size does not change, because every crop is 512 px either way.
- To avoid the cut, change the margin between experiments, not in the middle of one.

This behaviour follows from reading the code. It was not tested on a Pi today.

## 8. Step 4 - Sheets regenerated with the new default

Script: `scripts/crops/make0.py`. It is `make.py` with one change: the explicit `0.15` is removed, so `crop_window` uses its default.

```bash
mkdir -p /tmp/crops_demo/margin0
.venv-train/bin/python docs/walkthroughs/scripts/crops/make0.py /tmp/crops_demo/margin0
```

Printed output:

```
pots_sam_v2 372 frames (1280, 720) windows px: [91, 91, 92, ..., 104, 110]
pots_0005_sam_v2 109 frames (1280, 720) windows px: [91, 92, 92, ..., 102, 111]
```

All 20 pots of `pots_sam_v2`, first frame, margin 0:

![All pots, margin 0](img/crops/margin0_pots_sam_v2_all_pots_f0001.jpg)

Four pots over eight frames, with the fixed windows of the first frame:

![Over time, margin 0](img/crops/margin0_pots_sam_v2_over_time.jpg)

Sheets for the other data set:
[pots_0005 all pots](img/crops/margin0_pots_0005_sam_v2_all_pots_f0001.jpg),
[pots_0005 over time](img/crops/margin0_pots_0005_sam_v2_over_time.jpg).

### Observations

- 18 of 20 crops show only their own pot.
- #3 and #8 (right column of the upper tray) show some tray. Their detection boxes are looser: 102x110 px and 104x100 px, against about 91-96 px for the other pots of that tray.
- Tilted pots (for example #13, #17, #20) show a wedge of background or of a neighbour's rim in a corner. The window is an upright square; a tilted pot cannot fill it exactly.
- The over-time sheet shows that the fixed windows hold: the pots stay in place over the whole series, including after the soil was covered.

### Window sizes

| Margin | `pots_sam_v2` | `pots_0005_sam_v2` |
|---|---|---|
| 0.15 | 118-143 px | 118-144 px |
| 0 | 91-110 px | 91-111 px |

The tiles in the sheets are these windows enlarged to 256 px. That is why the sheets look soft. It is a property of the 1280x720 mock-up, not of the device.

## 9. Step 5 - The same rule for training crops

Later the same day, the same rule (margin 0) was used to cut training crops from the 3840x2160 originals. There a pot is about 300 px wide (3 x the sizes above). That work is described in [03-leaf-tracing-and-leafnet.md](03-leaf-tracing-and-leafnet.md).

## 10. Scripts

All three are in `docs/walkthroughs/scripts/crops/`. They are unchanged copies of the scratch scripts. Running the copies reproduced the nine original sheets byte for byte.

| File | What it does | How to run (from the repo root) | Inputs | Outputs |
|---|---|---|---|---|
| `make.py` | Mock-up crops at margin 0.15 (written explicitly in the script) | `.venv-train/bin/python docs/walkthroughs/scripts/crops/make.py <out folder>` | `boxes_sam.json` and frames of `pots_sam_v2` and `pots_0005_sam_v2` | Per data set: `<name>_all_pots_f0001.jpg` (20 tiles, 1280x1024) and `<name>_over_time.jpg` (4 pots x 8 frames, 2048x1024). Prints frame count and window widths. |
| `variants.py` | Compares A (0.15), B (0) and C (0.15 + greyed) on 8 pots | `.venv-train/bin/python docs/walkthroughs/scripts/crops/variants.py <out folder>` | `boxes_sam.json` and frame `f0001` of `pots_sam_v2` only | `crop_variants.jpg` (3 rows x 8 tiles). Prints nothing. |
| `make0.py` | As `make.py`, but with the default margin of `crop_window` | `.venv-train/bin/python docs/walkthroughs/scripts/crops/make0.py <out folder>` | as `make.py` | Same file names as `make.py`. Use a different output folder, or it overwrites them. |

Assumptions of all three scripts:

- **Run from the repo root.** They use the relative paths `device` (to import `trellis_cam.pots`) and `../trellis-cam-data/...`. From any other folder they fail.
- **The data folder must sit next to the repo** as `trellis-cam-data`.
- **Python with OpenCV and NumPy.** They were run and tested with `.venv-train/bin/python`. The repo's `.venv` also has OpenCV at the moment, but the scripts were not tested with it.
- **The output folder must already exist.** `cv2.imwrite` does not create folders and does not raise an error; it just writes nothing. Run `mkdir -p` first.
- `make0.py` follows the default in `device/trellis_cam/pots.py`. If that default changes again, its sheets change with it. `make.py` always uses 0.15.
- The row grouping in `make.py`/`make0.py` (a new row when the y centre jumps by more than 40 px) and in `variants.py` (y centre divided by 60) is tuned to this camera view at 1280x720.

In the images folder the sheets carry a prefix so both margins can sit side by side: `margin015_...` from `make.py`, `margin0_...` from `make0.py`.

## 11. Limits

- **Mock-up, not device output.** The sheets were cut from 1280x720 frames and enlarged to 256 px tiles. A device cuts from the full-resolution photo and saves 512 px crops. Real crops will be much sharper. No crop from a real device was looked at today.
- **Numbering is not the device's.** The `#1` to `#20` in the sheets come from the script (rows top to bottom, left to right). The device names pots like tray cells (`A1`, `A2`, ...) from its reference layout. The two do not map one to one. In particular the script puts 3, 2 and 3 pots in the "rows" of the upper tray, because the two pots of the right column sit between the rows of the left columns.
- **Reference layout = first frame.** The mock-up uses the SAM boxes of frame `f0001` as the layout. A device uses the layout saved with "Use as reference layout" (`pots_layout.json`), from its own detector. Box tightness may differ, and with margin 0 the box tightness is the framing.
- **Only this tray arrangement was looked at:** 20 pots, two trays, small seedlings. The claim "nothing is lost at margin 0" holds for plants this small.
- **"18 of 20 show only their own pot"** was judged by eye on the `pots_sam_v2` sheet. Thin slivers of a neighbour's rim (up to 5 px by the box count) can still be seen in a few tiles.
