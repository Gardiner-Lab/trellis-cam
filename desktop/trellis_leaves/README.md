# trellis_leaves

Leaf instance segmentation: one outline per leaf, per pot crop. Three steps.

## 1. Crops and batches for tracing (`batches.py`)

    .venv-train/bin/python desktop/trellis_leaves/batches.py SRC OUT --layout SUMMARY --seq NAME

- `SRC`: folder of the original, full-resolution photos of one sequence.
- `SUMMARY`: the `summary.json` that `trellis_pots/autolabel.py` wrote for that sequence (pot boxes,
  dark frames, source file names).
- Run once per sequence into the same `OUT`. Defaults: 8 time points per sequence, 4 held-out pots,
  40 crops per batch, crop margin 0 (the device default).
- Result: `OUT/train/batch_NN/` and `OUT/test/batch_NN/`, plus `manifest.csv`.
- The test set is whole pots (the same pot ids in every sequence), so no plant is in both sets.
  Crops are sorted by pot, then time.

## 2. Tasks in CVAT (`cvat_tasks.py`)

    .venv-train/bin/python desktop/trellis_leaves/cvat_tasks.py OUT

Makes one task per batch folder in the CVAT project "Trellis Cam leaves" (label `leaf`, polygon),
with subset Train or Test. Needs the local CVAT running in Docker (http://localhost:8080); no
password, it works through the `cvat_server` container. Existing tasks are skipped.

Tracing: one polygon per leaf, cotyledons included. Leave a crop empty only if it has no plant.
When done, export the project as "COCO 1.0" with images and unzip it.

## 3. Training (`train.py`)

    .venv-train/bin/python desktop/trellis_leaves/train.py EXPORT --out runs/leaves

LeafNet = torchvision Mask R-CNN with a DenseNet-121 + FPN backbone (27 M parameters, BSD code,
ImageNet weights). Scores the Test subset after each epoch (precision/recall at mask IoU 0.5, leaf
count error) and keeps the best epoch in `runs/leaves/leafnet.pt`. Crops that were not traced are
skipped, so training can start before every batch is finished.

## 4. After tracing

- `cvat_export.py EXPORT`: export the completed CVAT tasks, merged by subset, for `train.py`.
- `predict.py MODEL IMAGES OUT [--coco FILE]`: outline leaves; with `--coco`, per-crop scores and
  overlays against the traced outlines.
- `flag.py PRED --manifest FILE`: flag crops and pots a person should check (leaf count against the
  tray, plant area, count changes over time).
- `review.py PACKAGE --pred PRED --manifest FILE [--pots P03 ...]` (or `--camera DIR`): the crops of flagged pots with the
  model's outlines, as a package for CVAT (`cvat_tasks.py PACKAGE --prefix "review <date>"`, then
  the same with `--drafts`).
- `to_device.py PRED RESULTS.json --manifest FILE`: results file for the camera's Leaf check card
  (`device/trellis_cam/leaves.py`).
- `export.py MODEL OUT.onnx`: lean ONNX export for the Pi; `tools/pi_leaf_bench.py` measures
  memory, speed and heat there.
- `data/`: the traced outlines and the crop manifest.

Results, measurements and the plan for the Pi: `docs/walkthroughs/05-leaf-model-results-and-pi-plan.md`.
