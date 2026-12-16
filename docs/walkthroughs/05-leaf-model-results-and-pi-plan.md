# 05 Leaf model results, the leaf check page and the plan for the Pi

State at the end of 16 December 2026. This continues
[03 Leaf tracing and LeafNet](03-leaf-tracing-and-leafnet.md), which was written before the
tracing was finished. Figures are from runs on the Mac (M3 Ultra); **nothing here has been run on
a Raspberry Pi yet**.

## 1. Where things stand

| Piece | State |
| --- | --- |
| Tracing in CVAT | All 9 tasks done: 256 train crops (944 leaves), 64 test crops (240 leaves) |
| Trained models | Three runs, see section 3. Best: 1024 px input |
| Flagging pots to check | Rules built and tested on 64 crops; desktop script and device module |
| "Leaf check" card on the camera page | Built, tested in a mock camera, not on a Pi |
| Running the model on the Pi overnight | Export to ONNX works; memory is the open question; test package ready |
| Review package for the lab's CVAT | Built (section 5b); three review tasks (80 crops) corrected and used for a retrain (section 5c) |

## 2. From CVAT to a training set

`desktop/trellis_leaves/cvat_export.py` exports every task whose job is marked "completed" as
COCO 1.0 and merges them by subset:

    .venv-train/bin/python desktop/trellis_leaves/cvat_export.py ../trellis-cam-data/leaves_export

Tasks that are not completed are skipped, because they still hold uncorrected SAM drafts. The
merged annotation files are also kept in the repo, in `desktop/trellis_leaves/data/`.

## 3. Training runs

    .venv-train/bin/python -W ignore desktop/trellis_leaves/train.py ../trellis-cam-data/leaves_export \
        --out ../trellis-cam-data/runs/leaves_v3_1024 --epochs 60 --size 1024

All runs: 60 epochs, batch 4, same 64 test crops. Scored with `predict.py` at the crop's own
resolution; a leaf is found when the predicted outline overlaps the traced one by at least half
(IoU 0.5).

| Run | Train crops | Input | Leaves found (of 240) | Precision | Extra | Crops exactly right |
| --- | --- | --- | --- | --- | --- | --- |
| `leaves_v1` | 80 | 512 px | 191 (0.80) | 0.92 | 16 | 36 of 64 |
| `leaves_v2` | 256 | 512 px | 180 (0.75) | 0.99 | 2 | 32 of 64 |
| `leaves_v3_1024` | 256 | 1024 px | 199 (0.83) | 0.98 | 5 | 45 of 64 |

Leaves found per test pot:

| Pot | v1 | v2 | v3 (1024 px) |
| --- | --- | --- | --- |
| P13 (normal plant) | 62 of 64 | 62 of 64 | 63 of 64 |
| P14 (normal plant) | 64 of 64 | 64 of 64 | 64 of 64 |
| P02 (small seedling) | 44 of 48 | 32 of 48 | 47 of 48 |
| P09 (tiny seedling) | 21 of 64 | 22 of 64 | 25 of 64 |

What to take from this:

- On normal-sized plants every run is near perfect.
- The larger input fixes the small seedling (P02). The tiniest one (P09, four leaves in a cluster
  a few pixels across) is not solved by any run; the photo has too few pixels on it.
- Half the test set is the two smallest seedlings, so the overall score mostly measures the
  hardest case.
- Cautions: each run is a single run; the kept checkpoint is the best epoch **on the test set**
  (v3: epoch 19, later epochs average recall 0.76 while the training loss keeps falling), so the
  figures are a little optimistic. There is no separate validation split yet.

Per-crop results and three-panel overlays (plain, traced, predicted) are in
`../trellis-cam-data/runs/<run>/test_pred/`.

## 4. Flagging pots for a person to check

Tested on the 64 test crops, where the wrong ones are known (19 crops):

| Warning sign | Crops flagged | Wrong crops caught | False alarms |
| --- | --- | --- | --- |
| Fewer than 3 leaves predicted | 16 | 16 | 0 |
| Predicted plant area under 150 px² | 10 | 10 | 0 |
| A leaf with confidence under 0.8 | 16 | 5 | 11 |
| Under 60 % of green pixels covered | 33 | 17 | 16 |

The model's own confidence is useless here (on P09 it is confidently wrong), so the rules use
leaf count against the tray's median, plant area, and changes of the count over time
(`count_drop`, `count_spike`). The two time rules have **not** been checked against traced
outlines and may be over-sensitive. Thresholds were chosen on the same 64 crops from 4 pots.

    .venv-train/bin/python desktop/trellis_leaves/flag.py PRED --manifest OUT/manifest.csv

On 960 fresh crops (24 time points x 20 pots x 2 sequences, model v3) it flagged P03, P09 and P06
in both sequences, and P01 and P19 in `001_0005` only. P03 and P09 are the two tiny seedlings; the
other three were not inspected.

## 5. The "Leaf check" card on the camera page

`device/trellis_cam/leaves.py` + `static/leaves.js`, on the Gallery tab (`/#gallery`). It runs no
model. It reads a results file, applies the same rules, and shows each flagged pot with three
example crops, the predicted outlines drawn on top, the reasons in plain words and
"Looks right" / "Wrong" buttons. Verdicts are stored in `<data_dir>/leaves/review.json`.

- Results file: `<medium dir>/leaves/leaves.json` on the SD card or any USB stick (newest wins),
  or `POST /api/leaves/import`. Format in the module's docstring.
- `desktop/trellis_leaves/to_device.py` writes that file from desktop predictions.
- Outlines are drawn on the camera's own crops, `pots/<pot>/<photo stem>.jpg`, so the results must
  come from a model run on those crops. That end-to-end path has not been exercised.
- Gaps: no upload button on the page; the page was only run in a mock camera on the Mac.

## 5b. Review package for the lab's CVAT

`desktop/trellis_leaves/review.py` collects the crops of flagged pots, with the model's outlines,
so the lab can correct them and feed them back into training:

    .venv-train/bin/python desktop/trellis_leaves/review.py PACKAGE --pred PRED --manifest OUT/manifest.csv \
        --skip ../trellis-cam-data/leaves/manifest.csv
    .venv-train/bin/python desktop/trellis_leaves/review.py PACKAGE --camera MEDIUM_DIR      # from a camera's storage

- Up to 6 crops per flagged pot and sequence, spread over time; `--skip` leaves out crops that
  were already traced. `review.csv` says why each crop was picked.
- Loading into the CVAT on this Mac, with the outlines as drafts:

      .venv-train/bin/python desktop/trellis_leaves/cvat_tasks.py PACKAGE --prefix "review 2026-12-16"
      .venv-train/bin/python desktop/trellis_leaves/cvat_tasks.py PACKAGE --prefix "review 2026-12-16" --drafts

- For a CVAT on another computer: `PACKAGE/cvat/<split>_batch_rNN.zip` holds the images and
  `annotations/instances_default.json`. Create a task from the images, then upload the JSON as
  "COCO 1.0". Checked once against CVAT v2.84 through its API (22 of 22 shapes arrived); not
  clicked through in the browser.
- The tasks carry the subset Train or Test, so once corrected and marked completed they join the
  training data at the next `cvat_export.py`. Crops of held-out pots go to Test, which changes
  the test set: keep that in mind when comparing with the figures in section 3.
- `--camera` reads `leaves/leaves.json` and `pots/<pot>/<stem>.jpg` from a camera's SD-card or
  USB folder. Tried on the mock camera's folder only. All crops go to Train unless `--test-pots`
  is given.

First package: `../trellis-cam-data/leaves_review_2026-12-16/`, 48 crops from the 960 fresh crops
of section 4 (model v3): P09 (12 crops, Test) and P01, P03, P06, P19 (36 crops, Train). In CVAT as
"review 2026-12-16 test batch_r01" and "review 2026-12-16 train batch_r01", with 144 draft
outlines. A second package, `leaves_review_2026-12-16_P03/` (`--pots P03 --per-pot 24`), holds the
remaining 32 crops of the tiny seedling P03.

## 5c. Retrain with the corrected review crops (v4)

All three review tasks were corrected. The export grew to 324 train crops (1,119 leaves) and 76
test crops (288 leaves). `leaves_v4_1024` was trained exactly like v3 on the larger set.

| | v3 | v4 |
| --- | --- | --- |
| First 64 test crops: leaves found (of 240) | 199 | 204 |
| First 64: extra leaves | 5 | 8 |
| First 64: crops exactly right | 45 | 42 |
| 12 new P09 crops: leaves found (of 48) | 22 | 22 |
| All 76: leaves found (of 288) | 221 | 226 |

Per pot on the first 64 (v3 -> v4): P02 47 -> 48 of 48, P09 25 -> 29 of 64, P13 63 and P14 64 of
64 unchanged.

- No real improvement: the differences are within what single runs can differ by, and each
  checkpoint is picked on the test set (v4: epoch 16). **v3 stays the model in use** (it is the
  one in the Pi test package).
- Why: most added crops were ones the model already had right. All 32 extra P03 crops were
  accepted as drafted (P03 has 2 leaves; "few leaves" fired only because the rest of the tray
  has more), as were many of P01 and P19. About 44 outlines were drawn by hand.
- P09 remains unsolved: under half its leaves are found by either model. More tracing of similar
  crops is unlikely to help; the next lever is more pixels on the plant (a tighter crop around
  the plant before the model).

## 6. Can the Pi run the model overnight?

The camera has no network, so the model must run on the Pi (or on a desktop app). Lights are off
for about 8 hours; one day is about 1,920 crops (20 pots x 96 photos), so the budget is 15 s per
crop.

The model exports to ONNX (`desktop/trellis_leaves/export.py`) and runs under onnxruntime, which
the Pi already has for pot detection. Measured on the Mac with `tools/pi_leaf_bench.py`, 2
threads, all 64 test crops:

| Lean model | Seconds per crop (Mac) | Peak memory of the job | Same leaf count as the full model |
| --- | --- | --- | --- |
| 512 px | 0.53 | about 500 MB | 64 of 64 crops |
| 1024 px | 2.0 | about 860 MB | 63 of 64 crops |

"Lean" = the same trained weights exported with 100 candidate regions per crop in place of 1,000,
with memory-saving session options. Without those the job peaks at 1.1 GB (512 px) and 1.45 GB
(1024 px).

- **Time:** if the Pi 5 is about 4x slower (a guess), that is about 2 s and 8 s per crop: both
  inside the budget. One photo per hour per pot would cut the work sixfold.
- **Memory:** the target Pi 5 has 1 GB. The 512 px model should fit, more safely with the camera
  service stopped for the job. The 1024 px model at about 860 MB probably does not fit 1 GB; it
  would on a 2 GB board.
- **Not everything has to run at once:** with the lights off nothing is photographed, so the job
  can stop the capture service, run, and start it again. The web page is then down during the job
  unless only the camera is released.
- **Unknown until measured on a Pi:** free memory with the service stopped, real speed, heat in
  the closed case.

### The test package

`../trellis-cam-data/pi_leaf_test/` (and `pi_leaf_test.tar.gz`, 206 MB): both lean models, the 64
test crops, expected leaf counts, the Mac's reference figures, `pi_leaf_bench.py` and a
`README.txt` with the steps. The models are too large for GitHub; rebuild them with:

    .venv-train/bin/python desktop/trellis_leaves/export.py ../trellis-cam-data/runs/leaves_v2/leafnet.pt \
        ../trellis-cam-data/pi_leaf_test/leafnet_512_lean.onnx --check ../trellis-cam-data/pi_leaf_test/crops
    .venv-train/bin/python desktop/trellis_leaves/export.py ../trellis-cam-data/runs/leaves_v3_1024/leafnet.pt \
        ../trellis-cam-data/pi_leaf_test/leafnet_1024_lean.onnx --check ../trellis-cam-data/pi_leaf_test/crops

On the Pi, run each model twice, with the camera service running and stopped, and bring back the
`leaf_bench_*.json` files.

## 7. When the Pi arrives

1. Flash it and install the camera software with pot detection (`install.sh --pots`).
2. Run the test package (section 6). Decide from the result: 512 px or 1024 px, service stopped
   or not, 1 GB or a 2 GB board.
3. Then build the overnight job: read the day's crops, run the model, write `leaves/leaves.json`,
   let the page show the flags. Not written yet.
4. If neither model fits: a lighter backbone or a distilled model, with the v3 figures as the
   target.

## 8. Not on GitHub

The data folder is not a repo. Only on this Mac: the original photos, the crops, the trained
models (`runs/*/leafnet.pt`, 109 MB each), the ONNX files and the CVAT database. The traced
outlines and the crop manifest are in the repo (`desktop/trellis_leaves/data/`), so the training
set can be rebuilt from the photos.

## 9. Scripts added since document 03

| Script | Purpose |
| --- | --- |
| `desktop/trellis_leaves/cvat_export.py` | Export completed CVAT tasks, merged by subset |
| `desktop/trellis_leaves/predict.py` | Outline leaves with a trained model; score against traced outlines; overlays |
| `desktop/trellis_leaves/flag.py` | Flag crops and pots from predictions |
| `desktop/trellis_leaves/to_device.py` | Predictions to the camera's results file |
| `desktop/trellis_leaves/export.py` | Lean ONNX export |
| `desktop/trellis_leaves/review.py` | Review package of flagged pots for CVAT |
| `tools/pi_leaf_bench.py` | Memory, speed and heat test on the Pi |
| `device/trellis_cam/leaves.py`, `static/leaves.js` | The Leaf check card |
