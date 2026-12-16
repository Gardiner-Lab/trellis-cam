# trellis_pots

## Learned detector: train, export, benchmark (desktop) -> ONNX on the Pi

A tiny learned pot detector for the Pi 5 (1 GB, CPU only), following `docs/ideas/PI5_FEATURES.md`
§17 (CPU inference, no accelerator, §18). One frame every ~10 min, so seconds of latency are fine;
memory is what matters.

**Model: PotNet** (`train.py`) = torchvision MobileNetV3-Large backbone (ImageNet weights,
BSD-3-Clause) + FPN-lite neck (strides 8/16/32, 64 ch) + anchor-free FCOS-style head (focal loss,
GIoU, centerness), 3.1 M params. Code is all ours/torchvision, so it is permissively licensed.

**Why not Ultralytics YOLO:** Ultralytics (YOLOv5/8/11) is AGPL-3.0. Training with it is fine
privately, but its exported weights and the runtime code are covered by its licence (Ultralytics
says so explicitly and sells an Enterprise licence), which would put AGPL obligations on the device
software we ship. Alternatives considered: YOLOX-nano (Apache-2.0, but the upstream repo is
unmaintained and awkward on new PyTorch/macOS), NanoDet (Apache-2.0, pins old PyTorch Lightning),
RTMDet-tiny (Apache-2.0, needs mmcv/mmdet, painful on macOS/MPS), torchvision SSDLite/Faster R-CNN
(BSD, but NMS/post-processing is baked into the graph and Faster R-CNN is too heavy for 1 GB).
PotNet keeps the dependency list to torch + torchvision, trains on MPS, and exports a plain graph
(decoded boxes + scores) with NMS in numpy, so the Pi needs only onnxruntime (MIT) + numpy + Pillow.

### Setup (separate venv, repo root)

    uv venv --python 3.12 .venv-train
    VIRTUAL_ENV=.venv-train uv pip install -r desktop/requirements-train.txt

### Labels from SAM 3.1 (`sam_label.py`, `act3d-sam3` conda env)

    ~/miniconda3/envs/act3d-sam3/bin/python -W ignore desktop/trellis_pots/sam_label.py SRC OUT [--n 600]

`SRC` is a camera timelapse folder (`TIMELAPSE_NNNN.JPG`) or any folder of images (`--n 0` = all of
them, e.g. the `images/` of an earlier run). Text prompts "plant pot" + "pot with soil", then
filters: split bridged masks, shape on the mask's rotated rectangle, not touching the frame border,
inside a "metal tray" detection, size, NMS on masks. Two things make it independent of the camera
height:

- **Size from the scene** (default): the side must be within 0.7-1.4 x the score-weighted median
  side of the frame's candidates (`--size-tol`). The old fixed prior (side 4.5-11 % of the frame
  width, right for one camera height only) is `--side-frac 0.045 0.11`. A scene with two clearly
  different pot sizes needs a wider `--size-tol` or `--side-frac`.
- **Tiles for small pots** (`--tile auto`, default): when the pot side is under 4.5 % of the
  frame's long side (~45 px of SAM's 1008 px input) the pot prompts also run on overlapping tiles;
  when the full frame shows no pot at all, coarse tiles are probed first. `--tile off` / `--tile RxC`.

Measured on 24 frames of the greenhouse sequences (16 of `pots_sam`, 8 of `pots_0005`, 20 pots
each; reference = the existing labels, transformed with the image), SAM 3.1 on MPS:

| image | old filter: recall, frames all correct | now: recall, frames all correct |
|---|---|---|
| as captured (pot side ~8 % of the width) | 1.000, 24/24 | 1.000, 24/24 |
| camera 1.4x closer (centre crop 70 %) | 0.939, 6/24 | 1.000, 24/24 |
| 1.7x further (scaled to 60 %) | 0.396, 0/24 | 1.000, 24/24 |
| 2.5x further (40 %) | 0.000, 0/24 | 1.000, 24/24 (3x2 tiles) |
| 4x further (25 %, pots ~25 px of 1280) | 0.000, 0/24 | 0.917, 15/24 (4x2 tiles) |
| turned 20 deg | 1.000, 24/24 | 1.000, 24/24 |
| turned 45 deg | 0.080, 0/24 | 1.000, 24/24 |
| 25 % brightness / purple grow-light cast | 1.000, 24/24 | 1.000, 24/24 |

No false positives among the 20 reference pots' area in any row. The "further" images are padded
with mirrored copies of the scene; there, at 2.5x, a side-shelf seed tray that is pot-sized at that
scale was labelled as a pot (score 0.53; 4 of ~2900 detections in the padding scored under 0.7,
real pots 0.75 or more), so check the preview on a new scene and raise `--thr` if needed. The distances and rotations are simulated from the one real camera
position (no photos from other heights yet), so treat them as a check of the filters, not of new
scenes. On the real frames the result is unchanged: 20 pots in every frame, boxes within about a
pixel of the earlier labels.

### Train

Dataset: Ultralytics/YOLO layout (`data.yaml`, `images/{train,val}`, `labels/{train,val}`, class 0 =
pot), e.g. `trellis-cam-data/pots` (classical labels) or `trellis-cam-data/pots_sam` (SAM 3.1 labels).

    cd desktop
    ../.venv-train/bin/python -m trellis_pots.train ../../trellis-cam-data/pots_sam --out runs/pots --epochs 80   # shipped model: SAM labels

Augmentation is heavy because every frame comes from one fixed camera: random scale 0.55-1.5x,
rotation +-8 deg plus random 90 deg turns, translation, h/v flips, HSV + white-balance jitter
(grow lights), grayscale, Gaussian blur, noise, JPEG artefacts, and 1-3 random occluder patches
(people/hands/arms); boxes less than 40 % visible after cropping or occlusion are dropped. Override
with `--aug '{"occlude": 0.7}'`. Output: `best.pt` (EMA weights, best 0.1*mAP50 + 0.9*mAP50-95),
`last.pt`, `metrics.json` (mAP50, mAP50-95, precision/recall/F1 at conf 0.5), `results.csv`, `args.json`.
Uses MPS/CUDA automatically (`--device cpu` to force).

### Export (ONNX opset 17, optional static INT8) + verification

    ../.venv-train/bin/python -m trellis_pots.export runs/pots/best.pt --out runs/pots/pots.onnx \
        --int8 --calib ../../trellis-cam-data/pots --eval ../../trellis-cam-data/pots

Writes `pots.onnx` (FP32, ~12 MB) and `pots_int8.onnx` (QDQ, per-channel INT8 Conv weights, UINT8
activations, output convs and box decode kept FP32, ~3.7 MB), compares onnxruntime against PyTorch
on a few images (FP32 must match to ~1e-4 px), and with `--eval` reports val mAP for both ONNX
models with the same metric as training. Model metadata (version, imgsz, metrics, I/O contract) is
stored in the ONNX `metadata_props`.

### Benchmark (onnxruntime CPU, 4 threads)

    ../.venv-train/bin/python trellis_pots/bench.py runs/pots/pots_int8.onnx IMAGE_DIR --n 20 --vis /tmp/vis

Prints latency (pre / model / post), RSS before/after load and peak, box counts (and label counts if
a YOLO `labels/` folder sits next to `images/`). `bench.py` + `onnx_infer.py` also run on the Pi.

### Device integration (`onnx_infer.py`, standalone: numpy + Pillow + lazy onnxruntime)

Vendored byte-identical (plus a comment header) as `device/trellis_cam/onnx_infer.py`;
`tests/test_device_pots_onnx.py` fails if the copies drift (refresh with
`.venv/bin/python -c "import tests.test_device_pots_onnx as t; t.vendor_onnx_infer()"`).

    pip install "onnxruntime>=1.17"          # on the Pi (aarch64 wheel); numpy/Pillow from apt
    from onnx_infer import PotDetector
    det = PotDetector("~/trellis/models/pots.onnx", input_size=640, threads=4)  # conf=0.5, iou=0.5
    pots = det.detect(image_bgr)   # HxWx3 uint8 BGR ndarray (also PIL image / path)
    # -> [{"bbox": [x1, y1, x2, y2], "score": 0.93}, ...] in pixels of the image passed in, best first
    det.model_version              # "pots-sam-v1" (ONNX metadata) -> record per result
    boxes, scores = det.detect_arrays(image_bgr)   # same as (N,4) / (N,) float32 arrays

- Input `images`: float32 (1,3,640,640) RGB 0..1, letterboxed (long side 640, centred, pad 114).
- Output `dets`: float32 (1,8400,5) = x1,y1,x2,y2,score in letterboxed pixels; no NMS in the graph.
- Default conf 0.5: on real frames true pots score >= 0.8 and the few false positives < 0.5.
- Device model: copy the **INT8** file (`pots_int8.onnx`, 3.7 MB) to `~/trellis/models/pots.onnx`;
  FP32 (12.4 MB) is the fallback if INT8 ever misbehaves (same API).
- Measured on the M3 host, 4 threads, 1280x720 frames: model 15 ms (INT8) / 22 ms (FP32), peak RSS of
  the whole Python process ~180 MB. Expect roughly 0.1-0.4 s per frame on the Pi 5 A76 (not measured).
