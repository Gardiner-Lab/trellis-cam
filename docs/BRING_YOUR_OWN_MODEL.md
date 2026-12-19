# Bring your own model

The Trellis Cam desktop app can run models that you or your colleagues trained, on your own
photos: object detectors and outline models (Ultralytics YOLO, torchvision Mask R-CNN),
segmentation models (U-Net and the like) and picture classifiers (DenseNet, ResNet, YOLO-cls).
This page is for the person who trained the model: how to package it so that someone else can
add it to the app and use it without writing any code.

In short:

1. Export the model to **ONNX** (`model.onnx`).
2. Describe it in **`model.json`** (what it finds, the size of picture it wants, the classes).
3. Add a typical picture as **`sample.jpg`** and, best, the result you expect on it as
   **`sample_expected.json`**.
4. Check the folder: `python -m trellis_byom check my-model/`.
5. Send the folder (or a .zip of it). In the app: **My models → Add a model**.

## The model folder

```
leaf-outline/
    model.onnx              the model, exported to ONNX (required)
    model.json              what the model is (required)
    sample.jpg              a typical picture (strongly recommended; .png works too)
    sample_expected.json    the result you expect on sample.jpg (optional)
    LICENSE                 the licence text (optional; shown in the app)
    README.md               anything else people should know (optional)
    *.bin / *.data          ONNX external data, for models over 2 GB to protobuf (optional)
```

When a model is added, the app copies only these files into its settings folder; anything else
in the folder (training scripts, notebooks) is left behind and never run.

## model.json

A full example (a YOLO segmentation model):

```json
{
  "schema": 1,
  "id": "leaf-outline",
  "name": "Leaf outlines",
  "version": "1.2",
  "task": "instance-segmentation",
  "reader": "yolo-segment",
  "format": "onnx",
  "input": {
    "name": "images",
    "size": [640, 640],
    "resize": "letterbox",
    "channels": "RGB",
    "scale": "0-1",
    "mean": null,
    "std": null,
    "layout": "NCHW"
  },
  "outputs": ["output0", "output1"],
  "classes": ["leaf"],
  "thresholds": {"score": 0.25, "mask": 0.5, "nms_iou": 0.7, "max_detections": 300, "min_area_px": 0},
  "run_on": "crops",
  "description": "Outlines every leaf of an Arabidopsis rosette seen from above.",
  "authors": ["A. Person (Example Lab)"],
  "trained_on": "1,200 pot crops from 14 Trellis Cam trays, 2025-2026, hand-outlined in CVAT",
  "licence": "CC-BY-4.0",
  "link": "https://example.org/leaf-outline"
}
```

| Field | Required | What it is |
|---|---|---|
| `schema` | yes | Always `1` (the version of this format). |
| `id` | yes | Short name, lower case letters, digits, `-`, `_`, `.`: `leaf-outline`. With `version` it names the model's folder in the app (`leaf-outline@1.2`) and its results folder. |
| `name` | yes | The name people see: "Leaf outlines". |
| `version` | yes | `1.2`, `2026-03`… A new version is added next to the old one; results of different versions are never mixed. |
| `reader` | no* | How the app reads the model's outputs: `yolo-detect`, `yolo-segment`, `maskrcnn`, `segmentation` or `classify` (below), or `sam` for a prompted model (a folder with encoder.onnx and decoder.onnx; see "SAM" below). *Worked out from the outputs when left out, and the app says what it guessed; better to say it. |
| `task` | no | Follows from the reader: `detection`, `instance-segmentation`, `semantic-segmentation`, `classification`. |
| `format` | no | `onnx` (the only one). |
| `input.name` | no | The ONNX input's name; the model's first input when left out. |
| `input.size` | depends | `[width, height]` the model is given. Read from the ONNX file when the model has a fixed size. |
| `input.resize` | no | `letterbox`: keep the picture's shape, scale it to fit and pad the sides with grey 114 (Ultralytics; default for YOLO). `resize`: stretch to the size (default for segmentation and classifiers). `pad`: keep the shape, pad right and bottom with black. `keep`: give the model the picture at its own shape, longest side scaled to `max_side` (default for Mask R-CNN; for models with a free input size). |
| `input.max_side` | no | With `keep`: the longest side, in pixels (default 1333). |
| `input.multiple_of` | no | With `keep`: pad the picture so both sides are a multiple of this (32 for most U-Nets). |
| `input.channels` | no | `RGB` (default; PyTorch, Ultralytics) or `BGR`. |
| `input.scale` | no | `0-1` (pixel values divided by 255; default) or `0-255`. |
| `input.mean`, `input.std` | no | Three numbers each, in the units of `scale`, if the model expects normalised input and the normalisation is not inside the graph. ImageNet: mean `[0.485, 0.456, 0.406]`, std `[0.229, 0.224, 0.225]`. |
| `input.layout` | no | `NCHW` (default; PyTorch) or `NHWC`. |
| `outputs` | no | The output names, in the order the reader wants them. All outputs, in their order, when left out. |
| `classes` | yes* | Class names in the order the model numbers them. *Read from the file for Ultralytics exports. For `maskrcnn` start with label 1 (label 0 is the background); for `segmentation` include the background class, usually first. |
| `thresholds.score` | no | Objects below this confidence are dropped (YOLO 0.25, Mask R-CNN 0.5). |
| `thresholds.mask` | no | Mask probability above which a pixel belongs to the object (0.5). |
| `thresholds.nms_iou` | no | Overlap above which the weaker of two boxes of the same class is dropped (YOLO 0.7; Mask R-CNN `null`: torchvision does this inside the model). |
| `thresholds.max_detections` | no | At most this many objects per picture (300). |
| `thresholds.min_area_px` | no | Objects (and, for segmentation, separate patches) smaller than this many pixels are not counted. |
| `run_on` | no | `photos` (whole photos; default) or `crops` (crops or single plants). The app offers the matching pictures first. |
| `first_label` | no | `maskrcnn` only: 1 (default; torchvision) or 0. |
| `background_class` | no | `segmentation` only: the number of the background class, not counted or drawn. Default: 0 if the first class is called `background`, else none. |
| `objectness`, `boxes` | no | YOLO only: `"objectness": true` for YOLOv5-style outputs (`[1, N, 5+nc]`); `"boxes": "xyxy-score-class"` for exports with the box selection inside the model (`[1, N, 6]`). |
| `multi_label` | no | `classify` only: `true` if the classes are independent (sigmoid), not one of many (softmax). |
| `colours` | no | One `#rrggbb` per class, to draw them in your own colours. |
| `description`, `authors`, `trained_on`, `licence`, `link` | no, but please | Shown in the app next to the model and written into every results folder. Without a licence the app warns that people should ask you before publishing results. |

Anything the app does not know is reported as a warning and left out. Every problem is reported
as a sentence that says what to change.

## Readers: what the app expects from the model

All readers give the same kind of result for a picture, in the picture's own pixels: the objects
found (class, score, box, outline, area in pixels), or a class for every pixel (area per class and
outlines), or a probability per class.

| Reader | Input | Outputs |
|---|---|---|
| `yolo-detect` | `[1, 3, H, W]` | `output0` `[1, 4+nc, N]` (Ultralytics YOLOv8/11), or transposed `[1, N, 4+nc]`: centre x, centre y, width, height in input pixels, then one score per class. Non-maximum suppression is done by the app, per class. |
| `yolo-segment` | `[1, 3, H, W]` | `output0` `[1, 4+nc+32, N]` and the mask prototypes `output1` `[1, 32, H/4, W/4]`. Masks are cut to their box. |
| `maskrcnn` | `[3, H, W]` (no batch, torchvision) | `boxes` `[n, 4]` (x0, y0, x1, y1), `labels` `[n]`, `scores` `[n]`, `masks` `[n, 1, H, W]` (probabilities). Found by name, else by shape. Without `masks` (Faster R-CNN) the boxes are the outlines. |
| `segmentation` | `[1, 3, H, W]` | `[1, C, h, w]` logits or probabilities (argmax per pixel; `h, w` may be smaller than the input), `[1, 1, h, w]` for one class (sigmoid), or a ready label map `[1, h, w]`. |
| `classify` | `[1, 3, H, W]` | `[1, C]` logits (softmax is applied) or probabilities (left as they are). |

The app runs the model with onnxruntime on the computer's processor (CPU), with a bounded number
of threads. Use ONNX opset 11-21 and standard operators only.

## Worked examples

These commands run on your training computer, where PyTorch and the training packages are
installed; the app itself needs none of them.

### Ultralytics YOLO (detect or segment)

```python
from ultralytics import YOLO
YOLO("runs/segment/train/weights/best.pt").export(format="onnx", imgsz=640, opset=17, simplify=True, dynamic=False)
```

Rename `best.onnx` to `model.onnx`, then let the app write model.json from it (Ultralytics puts
the class names and the picture size into the file):

```
python -m trellis_byom init leaf-outline --reader yolo-segment --id leaf-outline --name "Leaf outlines"
```

`--reader yolo-detect` for a detection model. Defaults: letterbox, RGB, 0-1, score 0.25, IoU 0.7,
as Ultralytics' own `predict`.

### torchvision Mask R-CNN with a DenseNet or ResNet backbone

```python
import torch, torchvision
from torchvision.models.detection import MaskRCNN, maskrcnn_resnet50_fpn_v2
from torchvision.models.detection.anchor_utils import AnchorGenerator
from torchvision.ops import MultiScaleRoIAlign

classes = ["leaf", "flower"]                     # label 1, label 2 (0 is the background)

# ResNet-50 FPN:
model = maskrcnn_resnet50_fpn_v2(weights=None, num_classes=1 + len(classes))
# ...or DenseNet-121 (one feature map):
backbone = torchvision.models.densenet121(weights="DEFAULT").features
backbone.out_channels = 1024
model = MaskRCNN(backbone, num_classes=1 + len(classes),
                 rpn_anchor_generator=AnchorGenerator(sizes=((32, 64, 128, 256, 512),), aspect_ratios=((0.5, 1.0, 2.0),)),
                 box_roi_pool=MultiScaleRoIAlign(["0"], output_size=7, sampling_ratio=2),
                 mask_roi_pool=MultiScaleRoIAlign(["0"], output_size=14, sampling_ratio=2))

model.load_state_dict(torch.load("best.pth", map_location="cpu"))
model.eval()
torch.onnx.export(model, ([torch.rand(3, 800, 800)],), "model.onnx", opset_version=17,
                  input_names=["image"], output_names=["boxes", "labels", "scores", "masks"],
                  dynamic_axes={"image": {1: "height", 2: "width"}, "boxes": {0: "n"}, "labels": {0: "n"},
                                "scores": {0: "n"}, "masks": {0: "n", 2: "height", 3: "width"}})
```

```json
{"schema": 1, "id": "leaves-maskrcnn", "name": "Leaves (Mask R-CNN)", "version": "1.0", "reader": "maskrcnn",
 "input": {"resize": "keep", "max_side": 1333, "scale": "0-1"},
 "classes": ["leaf", "flower"], "thresholds": {"score": 0.5, "mask": 0.5}, "run_on": "photos",
 "authors": ["..."], "licence": "...", "trained_on": "..."}
```

torchvision models scale and normalise the picture themselves, so no mean or std: give them the
picture as it is (`keep`), at most 1333 pixels on its longest side.

### U-Net with a DenseNet encoder (segmentation_models_pytorch)

```python
import torch, segmentation_models_pytorch as smp
classes = ["background", "plant", "soil"]
model = smp.Unet("densenet121", encoder_weights=None, classes=len(classes))
model.load_state_dict(torch.load("best.pth", map_location="cpu"))
model.eval()
torch.onnx.export(model, torch.rand(1, 3, 512, 512), "model.onnx", opset_version=17,
                  input_names=["images"], output_names=["logits"],
                  dynamic_axes={"images": {2: "height", 3: "width"}, "logits": {2: "height", 3: "width"}})
```

```json
{"schema": 1, "id": "plant-soil", "name": "Plant and soil", "version": "1.0", "reader": "segmentation",
 "input": {"resize": "keep", "max_side": 1024, "multiple_of": 32, "scale": "0-1",
           "mean": [0.485, 0.456, 0.406], "std": [0.229, 0.224, 0.225]},
 "classes": ["background", "plant", "soil"], "background_class": 0, "run_on": "photos",
 "authors": ["..."], "licence": "...", "trained_on": "..."}
```

The encoder was trained on ImageNet-normalised pictures: say so with `mean` and `std`. Without
the `dynamic_axes`, the model takes 512×512 only: use `"size": [512, 512], "resize": "resize"`.

### A DenseNet classifier (torchvision)

```python
import torch, torchvision
classes = ["healthy", "stressed", "dead"]
model = torchvision.models.densenet121()
model.classifier = torch.nn.Linear(1024, len(classes))
model.load_state_dict(torch.load("best.pth", map_location="cpu"))
model.eval()
torch.onnx.export(model, torch.rand(1, 3, 224, 224), "model.onnx", opset_version=17,
                  input_names=["input"], output_names=["logits"])
```

```
python -m trellis_byom init plant-state --reader classify --classes healthy stressed dead --run-on crops
```

`init` fills in 224×224, `resize`, and the ImageNet mean and std; check that they match how you
trained. Ultralytics classification models (`YOLO(...).export(format="onnx")`) work the same way
with `--reader classify` (they need no mean or std: set both to `null`).

## Checking a model before you send it

```
python -m trellis_byom check leaf-outline/                      # or leaf-outline.zip
python -m trellis_byom check leaf-outline/ --overlay out.png    # also save the result drawn on sample.jpg
python -m trellis_byom check leaf-outline/ --write-expected     # save the result as sample_expected.json
python -m trellis_byom check leaf-outline/ --photo other.jpg    # try another picture
python -m trellis_byom run leaf-outline/ picture.jpg --json     # what it finds on one picture
```

From a clone of this repository, run these in `desktop/` (or with `PYTHONPATH=desktop`); they need
numpy, opencv-python-headless and onnxruntime (`pip install -r desktop/requirements.txt`). The
packaged app runs them too: `"Trellis Cam" -m trellis_byom check leaf-outline/`.

`check` validates model.json and model.onnx, runs the model on `sample.jpg` (twice: the second run
shows the real time per picture), compares with `sample_expected.json` and prints a report. Exit
code 0: ready to add; 1: something to fix (it says what); 2: wrong use.

`sample_expected.json` holds what the model should find on `sample.jpg`; the app compares on every
check (also "Check again" in the app), so a broken export or a changed onnxruntime shows up:

```json
{"counts": {"leaf": 7}, "class_areas": {"leaf": 152340}, "tolerance": 0.1, "count_tolerance": 0}
```

`counts` must match within `count_tolerance` (objects), `class_areas` within `tolerance` (a
fraction), and `"top": "healthy"` checks a classifier's answer.

## In the app

**My models** (top bar) → **Add a model**: choose the folder or the .zip (in a browser, type the
folder's path or choose the .zip). The app checks it, runs it on the sample picture (or one you
choose) and draws what it found: outlines and boxes in class colours, a legend with counts and
areas, and the time per picture. **Add to Trellis Cam** copies it into the app's settings folder:

    macOS    ~/Library/Application Support/Trellis Cam/models/<id>@<version>/
    Windows  %APPDATA%\Trellis Cam\models\<id>@<version>\
    Linux    ~/.config/trellis-cam/models/<id>@<version>/

The list of models added shows each model's task, classes, licence, makers, size and fingerprint
(sha256 of model.onnx); **Check again** checks the files are unchanged and runs the sample again;
**Remove** has an Undo (a removed model is kept for a week).

To run a model, open an entry in the library and choose its **Models** tab: the model, and what to
run it on: the entry's photos (all, one per hour, one every N hours, every Nth; dark night photos
skipped if you like), or a folder of pictures in the entry such as the crops of each pot. It runs
in the background with a progress bar and a Stop button. Results go to the entry's folder:

```
<entry>/_analysis/models/<id>@<version>/
    run.json        model id, version, sha256, reader, settings, start and end, app version
    results.json    per picture: what was found (objects with outlines, areas, probabilities)
    results.csv     one row per picture: time, folder, count and area per class (px, and mm² when
                    a scale is known), mm_per_px and scale_source
    instances.csv   one row per object: picture, time, class, score, box, area_px, area_mm2
    masks/          with "Also save the masks": a PNG per picture (class + 1 per pixel, or object number)
```

Each model has its own folder, so two models' results are never mixed; running the same model again
replaces its results only when the new run has finished. The tab shows the pictures with what was
found drawn on them (a slider to go through them), the count or area per class over time, the
table per picture, and the CSV files to download.

### Areas in mm²

Every area a model finds is counted in the pixels of the picture as it is on disk: the app gives
the model a resized copy and maps what it finds back to the picture's own size. To turn pixels into
mm² it needs the size of one pixel, the **scale**. The app uses only what is saved in the entry:

- **The entry's scale, set on the Review tab** (the ruler: click both ends of a scale bar of known
  length; saved as `<entry>/scale.json`, in the full-size pixels of the photo it was set on). It is
  used for the entry's **own photos** (at the top of the entry or in its day folders `YYYY-MM-DD`).
  A photo of another size than that one gets the scale corrected for the difference (a photo half
  as wide: each pixel twice as long); a photo of another shape is marked "approximate".
- **A calibration** made with the calibration tool (`<entry>/_calibration/<session>/`), only when
  the entry has no Review-tab scale, for photos taken while it is valid (the camera was not moved
  or refocused since). Its scale is measured on the calibration's undistorted picture, so on the
  photos as taken it is marked "approximate".
- **Lens distortion is not corrected**: areas near the edges of a wide-angle photo are a little
  off. Set the scale bar near the plants, at their height, for the best numbers.
- **Pictures in a folder** (crops and the like) get no scale from the app: it cannot know how they
  were cut or resized. Their mm² stay empty unless an add-on that made them gives their scale (below).

With a scale, `area_mm2 = area_px × mm_per_px²`. Then:

- instances.csv has `area_mm2` next to `area_px`; results.csv has `area mm² <class>` next to
  `area px <class>`, and the `mm_per_px` and `scale_source` used for each picture; results.json has
  `mm_per_px`, `scale_source`, `scale_validity` and `class_areas_mm2` per picture; run.json says under
  `"scale"` which scale was used, from where, and for how many pictures.
- Without one, the mm² columns are there but empty, and the results say why once ("No scale for
  these pictures: set one on the Review tab").
- The Models tab shows an **Area (px) / Area (mm²)** switch above the chart and the table.
- Changed or removed the scale after a run? The results say "Made with an older scale; run again
  to update" (the app keeps the scale of a few of the run's pictures in run.json and asks again).
  Set one after a run without one: "A scale has been set since this run".

### Time of pictures in a folder

A photo's time is known. A picture in a folder gets one, in this order: the same file name as one of
the entry's photos (or that name followed by more, `<photo>_A1.png`) takes that photo's time; a time
in its own name (`…_20261201T080000…`) is used as it is; a name that is a frame number (`12.png`,
`frame_0012.jpg`, `img-7.png`) takes the time of that photo of the entry, counted as the Review tab
counts them, from 1 (from 0 if one of the pictures is numbered 0). Otherwise the chart shows
"picture N". results.json says per picture where its time came from (`time_from`: `photo`, `name` or
`frame N`).

## What the app will not do (safety)

- It never runs anything from the model folder except `model.onnx` (for SAM: `encoder.onnx` and
  `decoder.onnx`, each checked the same way), loaded into onnxruntime on the CPU. Scripts,
  notebooks and other files are not copied when the model is added.
- It refuses models with custom operators (operator domains other than standard ONNX, ONNX-ML and
  onnxruntime's own `com.microsoft`), because those need code from outside the app.
- It refuses ONNX "external data" that points outside the model's folder (absolute paths, `..`,
  links), and models over 2 GB in all (model plus external data).
- It refuses .zip files with absolute paths, `..`, links or special files, more than 200 files,
  more than the size cap once unpacked, or files that unpack to far more than they weigh.
- The ONNX file is read (inputs, outputs, operators, external data) without running it, before
  onnxruntime ever sees it; class names in the file's metadata are read as plain values, never
  evaluated.
- It shows the model's licence, and warns when there is none.
- A model runs on at most 4 processor threads (half the computer's, up to 4), so the app stays
  responsive; `TRELLIS_BYOM_THREADS` changes that, and `TRELLIS_BYOM_MAX_GB` the 2 GB size cap.

## For add-ons

Add-ons (for example the lab's own analysis pages) can offer the models people added next to
their own. The Python API, in the same process as the dashboard:

```python
from trellis_byom import registry

registry.list(task="instance-segmentation", run_on="crops")
# -> [{"key": "leaf-outline@1.2", "id": "leaf-outline", "version": "1.2", "name": "Leaf outlines",
#      "task": "instance-segmentation", "reader": "yolo-segment", "classes": ["leaf"], "run_on": "crops",
#      "licence": "CC-BY-4.0", "authors": [...], "size": 13612345, "sha256": "…", "ok": true, ...}, ...]
# filters: task=, reader=, run_on= (all optional)

model = registry.load("leaf-outline@1.2")     # or registry.load("leaf-outline"): the newest added
result = registry.run_on_image(model, bgr)   # bgr: a picture as OpenCV reads it (numpy, H×W×3)
result.kind                                  # "instances", "segmentation" or "classification"
result.instances                             # [Instance(class_name, score, box, polygon, area_px, mask)]
result.counts, result.class_areas            # {"leaf": 7}, {"leaf": 152340}
result.label_map                             # segmentation: class number per pixel (numpy), else None
result.probabilities, result.top             # classification
result.to_dict()                             # all of it as JSON, in picture pixels
model.meta, model.key, model.sha256          # model.json with defaults filled in, "id@version", fingerprint
```

### A scale for the pictures an add-on makes

An add-on that cuts pictures out of the photos (the crops of each pot, say) knows how big their
pixels are, and can tell the app, so that a model run on them gives mm² too:

```python
from trellis_byom import scale

def pot_crop_scale(entry_dir: Path, picture: Path) -> dict | None:
    # entry_dir: the library entry's folder; picture: the picture a model is run on
    if "_analysis/pots/crops" not in picture.as_posix():
        return None                     # not mine: the next provider is asked
    return {"mm_per_px": 0.0841,        # millimetres per pixel of *this* picture as it is on disk
            "source": "pot crops (add-on)",          # shown in the results and in results.csv
            "validity": "valid"}        # or "approximate: <why>", shown with the results

scale.register_provider("pots", pot_crop_scale)
```

`register_provider(name: str, fn: Callable[[Path, Path], dict | None]) -> None`. Providers are asked
for each picture, add-ons' first in the order they were registered (registering a name again
replaces it in its place), then the app's own (`entry-scale`, then `calibration`); the first answer
is used. Return None for pictures you know nothing about. A provider that raises is skipped (and
noted once in the log); an answer without a positive, finite `mm_per_px` is ignored. Keep it quick:
it is called once per picture (and for a few pictures each time the Models tab opens, to see whether
a run's scale is out of date). Also `scale.unregister_provider(name)`, `scale.providers()` (the
order) and `scale.scale_for(entry_dir, picture)` (the answer the app would use, with `"provider"`).

`registry.load` raises `KeyError` for a model that is not added and `ValueError` (with the
problems as sentences) for one that cannot be used. Sessions are cached, so running a model on
many pictures loads it once. `trellis_byom.analysis.run(dataset, model, options, progress,
cancelled)` runs a model on a whole entry and writes the results folder described above.

Over HTTP, for an add-on's pages: `GET /api/my-models` (optional `?task=` and `?run_on=`) lists
the same entries as `registry.list()` under `"models"`. The app's own pages use `/my-models/` and
`/api/my-models/…`; the paths `/models/` and `/api/models/` are left to add-ons.

## SAM: outline what you point at

SAM (Segment Anything) and the models built like it are *prompted*: they do not find things by
themselves, they outline what a person points at (a click inside a leaf, a click to leave a part
out, or a box drawn around it). In the app they help wherever outlines are drawn by hand: correcting
a model's outlines (a click on a missed leaf draws its outline, which you can then adjust), and
labelling pictures for training your own model. They are not run on a whole entry from the
Models tab.

A SAM model folder has two ONNX files in place of model.onnx:

```
mobile-sam/
    encoder.onnx            the image encoder: picture -> embedding (slow, once per picture)
    decoder.onnx            the mask decoder: embedding + points or a box -> masks (fast, every click)
    model.json              "reader": "sam"
    sample.jpg              a typical picture (recommended): the check clicks in its middle
    LICENSE, README.md      as for other models
```

```json
{
  "schema": 1,
  "id": "mobile-sam",
  "name": "MobileSAM",
  "version": "1.0",
  "reader": "sam",
  "task": "prompted-segmentation",
  "input": {"size": 1024, "channels": "RGB", "scale": "0-255",
            "mean": [123.675, 116.28, 103.53], "std": [58.395, 57.12, 57.375], "layout": "NCHW"},
  "thresholds": {"mask": 0.0},
  "classes": ["leaf"],
  "run_on": "crops",
  "authors": ["Zhang et al. (MobileSAM)"],
  "licence": "Apache-2.0",
  "link": "https://github.com/ChaoningZhang/MobileSAM"
}
```

Everything but `schema`, `id`, `name`, `version` and `reader` has the default shown (the `input`
block is the official segment-anything preparation, so it can be left out). What the app does with
a picture: RGB, longest side scaled to `input.size`, minus `mean`, divided by `std`, padded with
zeros at the right and bottom to a `size` × `size` square: what segment-anything's own predictor,
samexporter and the MobileSAM exports expect. An encoder that does this itself and takes the
picture as bytes (`uint8`, `[1024, 1024, 3]`) is given the resized, padded picture with nothing
subtracted: the app sees the `uint8` input and sets `mean`/`std` to `null` itself.

| Field | What it is |
|---|---|
| `input.size` | The longest side the encoder takes (1024 for SAM, MobileSAM, SAM-HQ), or `[1024, 1024]`. Read from encoder.onnx when it has a fixed size. `input.resize` is always `pad` (longest side scaled, padded at the right and bottom). |
| `input.scale`, `mean`, `std` | As above: `0-255` with SAM's mean and std, or `0-1` with ImageNet's (the same thing). `null` if the encoder normalises inside. |
| `input.layout` | `NCHW` (`[1, 3, 1024, 1024]`, the usual), `NHWC`, or `HWC` (`[1024, 1024, 3]`, no batch). Read from the file. |
| `thresholds.mask` | The mask value above which a pixel is inside: `0.0` for SAM's masks, which are logits. |
| `thresholds.min_area_px` | Outlines smaller than this are not offered. |
| `point_space` | `input` (default): the decoder takes points in pixels of the resized 1024 picture, as the official export does. `picture`: in the picture's own pixels. |
| `classes` | One name for what it outlines (default `object`). |

**The decoder** is fed by the names of its inputs, those of the official
`scripts/export_onnx_model.py` of segment-anything:

| Input | What the app gives |
|---|---|
| `image_embeddings` | the encoder's output (`[1, 256, 64, 64]` for SAM and MobileSAM) |
| `point_coords` `[1, N, 2]`, `point_labels` `[1, N]` | the clicks (label 1 inside, 0 outside), then a box as two corners (labels 2 and 3), or without a box a padding point (0, 0) with label -1 |
| `mask_input` `[1, 1, 256, 256]`, `has_mask_input` `[1]` | zeros (no earlier mask) |
| `orig_im_size` `[2]` | the picture's height and width |
| any input named like an encoder output | that output, as it is (SAM-HQ's `interm_embeddings`) |

Outputs: `masks` (`[1, M, H, W]`, at `orig_im_size`, or low-resolution over the padded square, which
the app scales back), `iou_predictions` `[1, M]` (optional) and `low_res_masks` (not needed). With
four masks the app picks as segment-anything does (the single-mask output for several points, else
the best of the other three); otherwise the one with the best `iou_predictions`. Of the mask, the
patch under the first inside click is outlined (else the largest patch), in the picture's pixels.

What works: SAM ViT-B/L/H and MobileSAM exported as below; SAM-HQ and other variants if their
exports keep this interface. EfficientSAM's own export names its inputs differently
(`batched_point_coords`, `batched_point_labels`: recognised) but check it with `check` first.
**SAM 2** (and 2.1) has another interface (high-resolution features, memory of earlier frames)
and is refused with that reason: it is not supported yet.

### Exporting SAM or MobileSAM

With [samexporter](https://github.com/vietanhdev/samexporter) (on your training computer; the app
needs nothing of it; its README has the current options):

```
pip install samexporter torch segment-anything
python -m samexporter.export_encoder --checkpoint sam_vit_b_01ec64.pth --output encoder.onnx --model-type vit_b
python -m samexporter.export_decoder --checkpoint sam_vit_b_01ec64.pth --output decoder.onnx --model-type vit_b --return-single-mask
```

For MobileSAM use its `mobile_sam.pt` with `--model-type mobile`. Export the encoder *without*
`--use-preprocess` (or say `"mean": null, "std": null` if you do). With segment-anything's own
scripts: `scripts/export_onnx_model.py --checkpoint ... --model-type vit_b --output decoder.onnx
--return-single-mask` gives the decoder; export the encoder with `torch.onnx.export(sam.image_encoder,
torch.randn(1, 3, 1024, 1024), "encoder.onnx", input_names=["images"], output_names=["image_embeddings"],
opset_version=17)`. The ViT-H encoder is 2.5 GB: over the app's 2 GB cap unless `TRELLIS_BYOM_MAX_GB`
is raised; ViT-B (360 MB) and MobileSAM (40 MB) are the practical ones on a laptop.

Then `python -m trellis_byom check mobile-sam/` (it clicks in the middle of sample.jpg and draws
the outline) and **My models → Add a model**, as for the other models.

### For add-ons and pages

```python
from trellis_byom import registry, sam
model = registry.load("mobile-sam")                  # a sam.SamModel
emb = sam.embed_file(model, path)                    # cached: the last few pictures (path, size, date)
out = sam.segment(model, emb, points=[(x, y, 1), (x2, y2, 0)], box=None)
out["polygon"], out["area_px"], out["score"]         # [[x, y], ...] in the picture's pixels
```

Over HTTP, for a picture of a library entry (an image file inside the entry's folder; nothing else
can be named): `GET /api/my-models?task=prompted-segmentation` lists the SAM models;
`POST /api/my-models/sam/embed` `{"model": key, "ds": entry id, "picture": path in the entry}`
prepares a picture (call it when the picture is shown: it takes a second or more for SAM ViT-B on a
laptop processor, a fraction for MobileSAM); `POST /api/my-models/sam/segment` with the same and
`"points": [[x, y, 1], ...]` and/or `"box": [x0, y0, x1, y1]` gives `polygon`, `area_px`, `score`
in tens of milliseconds once the picture is prepared.
