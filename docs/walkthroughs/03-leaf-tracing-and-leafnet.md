# 03 - Leaf tracing in CVAT and the LeafNet model

Written 2026-12-16. Branch `pot-detection`. The code described here is new and **not yet committed**:
`desktop/trellis_leaves/` and `tests/test_leaves_batches.py`.

Words used in this document:

- **Verified** means: checked on 2026-12-16 against the code, the files on disk, or the running CVAT.
- **From the session notes, not re-verified** means: it was reported during the work session, but
  no file or log was found to confirm it.

All commands are run from the repo root unless stated otherwise:

```bash
cd "/Users/Gardi004/Documents/Trellis-Projects/Trellis Cam/trellis-cam"
```

The data folder is next to the repo, so `../trellis-cam-data` works from there.

---

## 1. Goal and current state

**Goal:** a model that draws one outline per leaf on a photo of one pot. From that come the leaf
count and leaf areas per plant over time.

**Pipeline:**

```
full-resolution photos (3840x2160)            Timelapse data/001_0004, 001_0005
        |
        |  batches.py     (pot boxes from pots/summary.json)
        v
pot crops, ~315 px, in batches of 40          leaves/train/batch_01..07, leaves/test/batch_01..02
        |                                     leaves/manifest.csv
        |  cvat_tasks.py
        v
CVAT project "Trellis Cam leaves"             9 tasks (ids 12-20), subset Train or Test
        |
        |  draft.py  (SAM 3.1, prompt "leaf")  -> leaves/drafts.json
        |  cvat_tasks.py --drafts
        v
draft polygons in CVAT                        1075 polygons on 307 of 320 crops
        |
        |  YOU: correct the drafts in the CVAT web page      <-- the pipeline waits here
        v
export project as "COCO 1.0" with images, unzip
        |
        |  train.py
        v
LeafNet (Mask R-CNN, DenseNet-121 + FPN)      runs/leaves/leafnet.pt, log.json
```

**State on 2026-12-16 (verified):**

| Step | State |
|---|---|
| Crops and batches | Done. 320 crops: 256 train (16 pots, 7 batches), 64 test (4 pots, 2 batches). |
| CVAT project and tasks | Done. Project id 4, tasks 12-20, 320 images in total. |
| Draft outlines | Done. 1075 draft polygons loaded. 13 crops have no draft. |
| Correcting the drafts | **Not started.** All 9 jobs are in state `new`. All 1075 shapes have source `auto`, none `manual`. |
| Export | Not done (needs the corrected outlines). |
| Training on real leaves | **Never run.** The trainer has only been tried on drawn ellipses. |
| Running on the Pi | Not attempted. Open question, see section 11. |

---

## 2. Decisions made by the lab owner

1. **Crops come from the full-resolution photos.** The 1280x720 copies give pots of about 95 px
   (from the session notes, not re-verified). That is too coarse to trace single leaves. From the
   3840x2160 originals the crops are 286 to 343 px wide, mean 315 px (verified from `manifest.csv`).
2. **One polygon per leaf.** The model separates leaves (instance segmentation), it does not just
   mark "plant" pixels.
3. **Tracing happens in the local CVAT** that runs in Docker on this Mac.

---

## 3. Prerequisites

### 3.1 Python environments

Three environments are involved. Each script needs a specific one.

| Environment | Where | Used for | Verified |
|---|---|---|---|
| `.venv-train` | in the repo root | `batches.py`, `cvat_tasks.py`, `train.py` | exists; torch 2.15.0, torchvision 0.29.2, OpenCV 5.1.0 |
| `act3d-sam3` (conda) | `~/miniconda3/envs/act3d-sam3` | `draft.py`, `leaf_proto.py` (SAM 3.1) | the python binary exists |
| `.venv` | in the repo root | the tests (`pytest`) | exists; the test file runs in it |

How `.venv-train` is created is described in `desktop/trellis_pots/README.md` ("Setup").

The SAM 3.1 checkpoint path is fixed in `desktop/trellis_pots/sam_label.py` (line 61):

```
/Users/Gardi004/Documents/ACT3d/models/sam3.1/sam3.1_multiplex.pt
```

The file exists (verified). `draft.py` imports `sam_label.py` and uses its `load_processor` and
`run_batch` functions, so it needs both that checkpoint and the `act3d-sam3` environment. For the
SAM code and its Mac patches, `sam_label.py` points to `ACT3d/sam/README.md`.

### 3.2 Docker and CVAT

- CVAT is installed in `/Users/Gardi004/cvat` (a git checkout at tag `v2.84.0`, verified).
- `docker-compose.override.yml` in that folder makes the CVAT server, UI and worker containers run
  as `linux/amd64` under Rosetta, because CVAT has no arm64 images (verified, the file says so).
- Start it by starting Docker Desktop:

  ```bash
  open -a Docker
  ```

  The containers come up on their own (from the session notes; today they were already running).
  If they do not, the standard way is `cd /Users/Gardi004/cvat && docker compose up -d` (not tried
  today).
- Web page: <http://localhost:8080>. The server answered there today, and the containers run
  images `cvat/server:v2.84.0` and `cvat/ui:v2.84.0` (verified).
- Check that it runs:

  ```bash
  docker ps --format '{{.Names}} {{.Status}}' | grep cvat_server
  ```

- CVAT accounts (verified): `admin` (superuser) and `j.l.gardiner` (normal user).
  **No passwords are written in this document, and none were needed for the scripts** (section 6).
  To trace in the web page you do need to log in. If a password is lost, you can set a new one
  yourself with Django's standard command (not run today):

  ```bash
  docker exec -it cvat_server python manage.py changepassword admin
  ```

- The project is owned by `admin` (verified). Log in as `admin` to see it. A normal user such as
  `j.l.gardiner` will probably not see a project owned by someone else; this follows from CVAT's
  permission rules and was not tested.

### 3.3 Data layout

Everything is under `"/Users/Gardi004/Documents/Trellis-Projects/Trellis Cam/trellis-cam-data"`
(verified):

```
trellis-cam-data/
  Timelapse data/
    001_0004/   TIMELAPSE_0001.JPG ... 3775 photos, 3840x2160
    001_0005/   TIMELAPSE_0001.JPG ... 2640 photos
    001_0002/, 001_0003/            (also downloaded, not used yet)
  pots/summary.json        pot boxes for 001_0004 (written earlier by trellis_pots/autolabel.py)
  pots_0005/summary.json   pot boxes for 001_0005
  leaves/                  the output of this work (17 MB)
    train/batch_01 ... batch_07/   <seq>_<pot>_<frame>.jpg
    test/batch_01, batch_02/
    manifest.csv           one row per crop
    drafts.json            SAM draft outlines per crop
```

What `summary.json` contains, as far as `batches.py` uses it:

- `frames`: one entry per sampled photo, keyed `f0001`, `f0007`, ... The number is the photo number.
- per frame: `boxes` (20 pot boxes in full-resolution pixels; empty for dark frames) and `source`
  (the original file path).
- `pots/summary.json` has 600 sampled frames, 372 lit and 228 dark. `pots_0005/summary.json` has
  150 sampled frames, 109 lit and 41 dark (verified).

Note: the `source` paths in both files still point to `/Volumes/Lourdes-1/...`, the network share.
That is fine. `batches.py` only uses the **file name** and looks it up in the folder you give it.

**History:** the share with the originals was first unreachable, because it was mounted under
another macOS account. The owner then downloaded the photos into `Timelapse data`. In the meantime
the pipeline was built and dry-run on the small frames (from the session notes).

---

## 4. Step 1 - crops and batches (`batches.py`)

### 4.1 What it does

For one sequence:

1. **Reference box per pot.** Takes all lit frames with the usual pot count (20) and computes the
   median box per pot over the whole sequence. So every pot has one fixed crop window, and the
   plant stays in the same place in every crop.
2. **Pot numbers.** Pots are numbered `P01` to `P20` in reading order: rows top to bottom, then
   left to right inside a row.
3. **Crop window.** A square around the box, shifted if needed to stay inside the photo.
   `--margin 0` means no extra border. This is the same rule the device uses.
4. **Time points.** Picks 8 frames spread evenly over the list of lit frames (see 4.5).
5. **Test set.** 4 whole pots are held out with a seeded random choice (`--seed 0`).
6. **Batches.** All crops are sorted by pot, then sequence, then frame, and cut into folders of 40.
7. Writes `manifest.csv` with one row per crop: file, split, batch, sequence, pot, frame, source
   photo, crop window (`x1,y1,x2,y2` in full-resolution pixels).

### 4.2 Commands that were run

```bash
.venv-train/bin/python desktop/trellis_leaves/batches.py \
    "../trellis-cam-data/Timelapse data/001_0004" ../trellis-cam-data/leaves \
    --layout ../trellis-cam-data/pots/summary.json --seq 0004

.venv-train/bin/python desktop/trellis_leaves/batches.py \
    "../trellis-cam-data/Timelapse data/001_0005" ../trellis-cam-data/leaves \
    --layout ../trellis-cam-data/pots_0005/summary.json --seq 0005
```

One call per sequence, both into the same output folder. Each call prints the totals for the
whole folder, for example `train: 256 crops, 16 pots, 7 batches`.

**Warning: do not re-run these now.** See 4.6.

### 4.3 Result (verified from `manifest.csv` and the files on disk)

| | Crops | Pots | Batches | Per sequence |
|---|---|---|---|---|
| train | 256 | 16 | 7 (6 x 40 + 16) | 128 from 0004, 128 from 0005 |
| test | 64 | 4: P02, P09, P13, P14 | 2 (40 + 24) | 32 from 0004, 32 from 0005 |

- 320 rows in the manifest, 320 jpg files on disk.
- Crop size: 286 to 343 px, median and mean 315 px. (The session notes said "about 304 px".)
- Frames used for 0004: 1, 335, 669, 1721, 2055, 2389, 2723, 3775.
- Frames used for 0005: 1, 267, 550, 816, 1099, 2091, 2374, 2640.

The first training batch (pots P01 and P03, both sequences, 8 time points each):

![Crops of train batch_01](img/leaves/leaves_train_batch01.jpg)

All 20 pots at the last frame of sequence 0005. The first four tiles are the test pots:

![All pots, last frame of 0005](img/leaves/leaves_0005_last.jpg)

### 4.4 How to check it worked

```bash
# counts per split and batch
ls ../trellis-cam-data/leaves/*/batch_*/ | head
find ../trellis-cam-data/leaves -name '*.jpg' | wc -l          # expect 320
wc -l ../trellis-cam-data/leaves/manifest.csv                  # expect 321 (header + 320)
```

Open a few crops and check that the pot fills the image and the plant is not cut off.

### 4.5 Design choices and why

| Choice | Why | Caveat |
|---|---|---|
| **Test set = whole pots** (not random crops) | The 8 crops of one pot look almost the same (see the image above). With a random split, near-copies of the training images would be in the test set and the score would look better than it is. Holding out whole plants tests the model on plants it has never seen. | Only 4 test plants. The score will be noisy. |
| **Same test pots in every sequence** | The choice depends only on the seed and the sorted pot ids. With 20 pots in both sequences it gives P02, P09, P13, P14 both times. | This assumes pot `P02` in 0004 is the same plant as `P02` in 0005. That holds only while the tray layout and position stay the same. Check this before adding a sequence from another tray. |
| **Sorted by pot, then sequence, then frame** | A batch shows the same plant over time. Tracing is faster and mistakes stand out. | - |
| **Margin 0** | Same crop rule as the device, so the model trains on what it will see later. | A leaf that grows over the pot edge is cut off. |
| **8 time points per sequence** | Keeps tracing to 320 crops. | See below. |
| **Median box over the sequence** | One fixed window per pot; a single bad detection has no effect. | If the tray moves within a sequence, the window is wrong for part of it. |

Two things to know about the time points:

- "Evenly spread" means evenly over the **list of lit frames in `summary.json`**, not evenly in
  clock time. Dark frames are skipped, so there are jumps over the nights (for 0004: 669 to 1721).
- The plants grow little within these sequences. The 8 crops of one pot are close to copies.
  So the set has 320 images, but only about 20 plants x 2 sequences worth of variety. This is my
  reading of the contact sheets above; it was not measured.

### 4.6 Re-running and extending - read before you change anything

What the code does (verified by reading it and by the tests):

- **Re-running the same `--seq`** deletes that sequence's crops and writes them again.
- **After every run all crops are re-sorted** and moved into `batch_NN` folders again
  (`rebatch`). Empty batch folders are removed.

What this means now that CVAT tasks exist:

| Change | What happens on disk | Problem with CVAT |
|---|---|---|
| Same command again, same options | Same files, same batches | None, but nothing is gained. |
| `--batch-size 20` | Crops move to other batch folders | The task "leaves train batch_01" in CVAT keeps its old 40 images. `cvat_tasks.py` sees that the name exists and skips it. Disk and CVAT no longer match. |
| `--frames 16` | New crops are mixed into the sorted order; batch contents shift | Same mismatch. New crops that land in an existing batch name are never uploaded. |
| Add a sequence (`--seq 0003`) into the same folder | Same: the new crops sort in between the old ones | Same mismatch. |
| `--seed` or `--test-pots` changed | Other pots become test pots, but **only for the sequence you re-run** | Train and test would share plants. Do not do this for one sequence only. |

**So the pipeline cannot yet add data to a project that already has tasks.** This is a gap in the
code, not something you can solve with an option:

- `cvat_tasks.py` names a task only by split and batch folder (`leaves train batch_01`), and
  decides "already there" by that name.
- A separate output folder (for example `leaves_0003`) does not help either: its batches would
  have the same task names and be skipped.

Safe options until that is fixed:

1. Finish and export the current 320 crops first. Traced outlines live in CVAT and in your export;
   `batches.py` never touches them.
2. To add data afterwards, the scripts need a small change first, for example a task-name prefix
   per dataset, or batching that only appends. This has not been written.

The drafts are not affected by batch moves: `drafts.json` is keyed by the crop file name, not the
batch.

---

## 5. Step 2 - tasks in CVAT (`cvat_tasks.py`)

### 5.1 What it does

For every `<split>/batch_NN` folder that contains jpg files:

1. Copies the folder into the `cvat_server` container (to `/tmp/trellis_leaves`).
2. Inside the container, creates the task `leaves <split> batch_NN` in the project, with subset
   `Train` or `Test`.
3. Uploads the images to the task (sorted by name, image quality 95).
4. Waits until CVAT has loaded all images, then prints `created ...`.
5. If a task with that name already exists in the project, it prints `exists ...` and leaves it alone.
6. Removes the temporary folder from the container and the temporary file `.cvat_job.json` from
   the dataset folder.

The project must already exist. The script does not create it.

### 5.2 How the project was made

The project "Trellis Cam leaves" with one label `leaf` of type polygon was created once, by hand,
with a POST to `/api/projects` from inside the container (from the session notes). The result is
verified: project id 4, owner `admin`, one label `leaf` with type `polygon`.

### 5.3 Command that was run

```bash
.venv-train/bin/python desktop/trellis_leaves/cvat_tasks.py ../trellis-cam-data/leaves
```

It was first tried with a throwaway task of 3 images, which was checked and deleted (from the
session notes).

Options: `--only train/batch_01 test/batch_02` loads only those folders. `--project` and `--user`
choose another project name or CVAT user (defaults: "Trellis Cam leaves", `admin`).

### 5.4 Result (verified in CVAT today)

| Task id | Name | Subset | Images | Draft shapes | Images with a draft |
|---|---|---|---|---|---|
| 12 | leaves test batch_01 | Test | 40 | 82 | 28 |
| 13 | leaves test batch_02 | Test | 24 | 96 | 24 |
| 14 | leaves train batch_01 | Train | 40 | 115 | 39 |
| 15 | leaves train batch_02 | Train | 40 | 104 | 40 |
| 16 | leaves train batch_03 | Train | 40 | 142 | 40 |
| 17 | leaves train batch_04 | Train | 40 | 155 | 40 |
| 18 | leaves train batch_05 | Train | 40 | 147 | 40 |
| 19 | leaves train batch_06 | Train | 40 | 162 | 40 |
| 20 | leaves train batch_07 | Train | 16 | 72 | 16 |
| | **Total** | | **320** | **1075** | **307** |

Each task has one job with the same id as the task (12 to 20).

### 5.5 How to check it (read-only)

This lists the tasks and counts the shapes. It changes nothing:

```bash
docker exec cvat_server python manage.py shell -c '
from cvat.apps.engine.models import Project, Task, LabeledShape, Job
p = Project.objects.get(name="Trellis Cam leaves")
for t in Task.objects.filter(project=p).order_by("id"):
    sh = LabeledShape.objects.filter(job__segment__task=t)
    print(t.id, t.name, t.subset, t.data.size, "images |", sh.count(), "shapes |",
          sh.filter(source="manual").count(), "drawn by hand |",
          [j.state for j in Job.objects.filter(segment__task=t)])
'
```

Or open <http://localhost:8080>, go to **Projects**, and open "Trellis Cam leaves".

### 5.6 Re-running

Running the command again is safe: every existing task is skipped. It only helps when there is a
batch folder with a **new name**. See 4.6 for why new data does not simply appear.

---

## 6. How the scripts work without a password

### 6.1 Plainly

CVAT is a Django web application. It runs in the Docker container `cvat_server`. Anyone who can
run `docker` on this Mac can start a program **inside** that container:

```bash
docker exec cvat_server python manage.py shell -c "<python code>"
```

That Python code runs as the CVAT server itself. It has direct access to the CVAT database and
code. `cvat_tasks.py` uses this as follows:

1. It looks up a CVAT user by name (default `admin`) in the database.
2. It makes a test client from Django REST framework (`rest_framework.test.APIClient`).
3. It calls `force_authenticate(user)`. This tells the client: "treat my requests as coming from
   this user". No password is checked.
4. It sends normal API requests (`POST /api/tasks`, `POST /api/tasks/<id>/data`,
   `PATCH /api/tasks/<id>/annotations`) through that client.

The requests go through CVAT's real API code. So CVAT validates the data, creates the image
chunks and fills its tables exactly as it would for a request from the web page. Nothing is
written to the database by hand.

### 6.2 What this means for security

- **Anyone who can run `docker` on this Mac can act as any CVAT user, including `admin`.**
  CVAT passwords only protect the web page. They do not protect against a person or program with
  a shell on this machine.
- This is a property of Docker, not a hole made by these scripts. Docker access is in practice
  administrator access to everything in the containers, including the CVAT database.
- For a single-user lab Mac this is normal. It would matter if CVAT held data from other people,
  or if other accounts on this Mac were allowed to use Docker.
- The scripts store no password and no token. The temporary job file (`.cvat_job.json`) holds only
  the project name, the user name and the task list, and is deleted afterwards.
- Actions done this way are recorded in CVAT under the user name given (`admin`), not under your
  own name.

---

## 7. Step 3 - draft outlines with SAM 3.1 (`draft.py`)

The owner asked for outlines to correct, instead of drawing every leaf from scratch.

### 7.1 The trial (`leaf_proto.py`)

Copied to [`scripts/leaves/leaf_proto.py`](scripts/leaves/leaf_proto.py).

It runs SAM 3.1 with two text prompts, "leaf" and "green leaf", on ten varied crops (eight pots at
the last frame of 0005, plus two crops of 0004). Each crop is enlarged to 1008 x 1008 px first. It
writes two contact sheets per prompt and prints the time per crop and the scores.

To repeat it (it reads the real crops but writes only into the folder you name):

```bash
mkdir -p /tmp/leaf_proto_out
~/miniconda3/envs/act3d-sam3/bin/python -W ignore \
    docs/walkthroughs/scripts/leaves/leaf_proto.py /tmp/leaf_proto_out
```

Outcome (from the session notes, not re-verified; no log file was kept): about 0.46 s per crop on
the Mac's GPU (MPS). "leaf" gave tight masks, one per leaf, with scores mostly above 0.85. Very
small seedlings got nothing.

Prompt "leaf", five of the ten crops (top: crop, bottom: masks with score 0.4 or higher):

![SAM prompt "leaf"](img/leaves/leaf_proto_leaf.jpg)

The other five crops are in [`img/leaves/leaf_proto_leaf_b.jpg`](img/leaves/leaf_proto_leaf_b.jpg).
Prompt "green leaf" for comparison:
[`img/leaves/leaf_proto_green_leaf.jpg`](img/leaves/leaf_proto_green_leaf.jpg).

### 7.2 The real run (`draft.py`)

For every crop under the dataset folder:

1. Enlarge to 1008 x 1008 px (SAM 3's input size).
2. Prompt with "leaf". Keep masks with a score of 0.4 or higher (`--thr`).
3. Drop masks smaller than 12 px² in crop pixels (`--min-area`).
4. Remove duplicates: of two masks that overlap with IoU 0.5 or more, or where one covers 80 % or
   more of the other, keep the one with the higher score.
5. Turn each mask into one polygon (the largest outline), simplify it, scale it back to crop pixels.
6. Write `drafts.json`: `{"<crop file>": [{"points": [x, y, ...], "score": s}, ...]}`.

Command that was run:

```bash
~/miniconda3/envs/act3d-sam3/bin/python -W ignore \
    desktop/trellis_leaves/draft.py ../trellis-cam-data/leaves
```

Result (verified from `drafts.json`):

- 320 crops, 1075 polygons, 307 crops with at least one.
- 897 polygons on train crops, 178 on test crops.
- Per crop: median 4 leaves, at most 5.
- Scores: lowest 0.402, median 0.915.
- **13 crops have no draft:** 12 of the 16 crops of pot P09 (a test pot, a very small seedling)
  and one of P03 (`0005_P03_f0550.jpg`). These must be traced by hand.

A sample of the drafts (`n=` is the number of polygons; the fourth tile is a P09 crop with none):

![Sample of draft outlines](img/leaves/drafts_sample.jpg)

### 7.3 Loading the drafts into CVAT

```bash
.venv-train/bin/python desktop/trellis_leaves/cvat_tasks.py ../trellis-cam-data/leaves --drafts
```

For each task in the project it reads the image names and the current annotations, and adds the
draft polygons **only to images that have no shape at all**. It prints one line per task with the
number added and the number of images left alone. Shapes are stored with source `auto`.

Verified today: the 1075 shapes in CVAT match the 1075 polygons in `drafts.json`, on 307 images.

### 7.4 Why threshold 0.4

A low threshold was chosen on purpose. For a draft, a missed leaf costs more than a wrong outline:
deleting a wrong polygon is one key press, drawing a missing one takes a minute. The duplicate
filter then removes the double masks that a low threshold brings. In practice most scores are far
above the threshold (median 0.915), so its exact value matters little.

### 7.5 Re-running

- `draft.py` again: recomputes all crops and **overwrites** `drafts.json`. It does not touch CVAT.
- `cvat_tasks.py --drafts` again: safe at any time. Images that already have shapes are skipped,
  whether the shapes are drafts or your corrections. Right now it would add nothing, because the
  13 empty images have no draft either.
- **One trap:** if you delete every polygon on an image on purpose (a crop with no plant) and run
  `--drafts` again, that image counts as "no shapes" and gets its draft back.
- To try another threshold or prompt on the 13 empty crops only, there is no option. `draft.py`
  always processes all crops. Tracing 13 small seedlings by hand is quicker.

### 7.6 The caveat that matters

**An accepted draft teaches the model SAM's outline, not yours.** If you click through and accept
the drafts, LeafNet learns to copy SAM, including SAM's habits (for example where it puts the
boundary between a leaf and its petiole, or how it splits overlapping leaves).

This matters most for the **64 test crops** (tasks 12 and 13). The test score is only honest if
those outlines are really yours. Correct them most carefully. Consider tracing a few of them
without looking at the draft, to see how far SAM is from what you would draw.

---

## 8. Step 4 - tracing guide for CVAT (your part)

Wording in this section was checked against the CVAT v2.84.0 source and documentation installed in
`/Users/Gardi004/cvat` (UI source in `cvat-ui/src`, docs in `site/content/en/docs`). It was **not
clicked through in a browser today**. Where a detail could not be confirmed, it says so.

### 8.1 Rules for the outlines

From `desktop/trellis_leaves/README.md`:

- One polygon per leaf. Cotyledons count as leaves.
- Leave a crop empty only if it has no plant.
- Use the polygon tool only. Do **not** use the brush/mask tool: `train.py` stops with an error if
  the export contains a brush mask.

A crop without any polygon is treated as "not traced yet" and is skipped in training. So a truly
empty pot does not harm, but it also teaches the model nothing.

### 8.2 Opening a task

1. Go to <http://localhost:8080> and log in as `admin`.
2. Click **Projects** in the top bar and open "Trellis Cam leaves".
3. Click a task, for example "leaves test batch_01".
4. In the task page, click the job link (shown as "Job #12") to open the annotation view.

Suggested order: the two **Test** tasks first, with the most care (see 7.6).

### 8.3 Moving around

| Action | How |
|---|---|
| Next image / previous image | `F` / `D` |
| Zoom | mouse wheel |
| Move the image | hold the mouse wheel and drag |
| Undo / redo | `Cmd+Z` / `Cmd+Shift+Z` |
| Save | `Cmd+S`, or the **Save** button in the top bar |
| Cancel the current action | `Esc` |

**Save often.** CVAT keeps your edits in the browser until you save. Whether auto-save is on in
this installation was not checked.

### 8.4 Correcting a draft polygon

- **Move a point:** click the polygon to select it, then drag one of its points.
- **Delete a point:** hold `Alt` and click the point. Or right-click the point and choose
  **Delete point**.
- **Redraw part of the outline:** hold `Shift` and click a point of the polygon. This opens the
  polygon editor. Click new points along the true edge, then close the line on another existing
  point. CVAT replaces the part in between. If it asks which part to keep, click the part you
  want. `Esc` cancels.
- **Too many points:** the object's menu has **Simplify** ("Reduce the number of polygon points").
- **Split one polygon that covers two leaves:** the object's menu has **Slice** ("Cut the shape
  into two parts", shortcut `Alt+J`). I did not test how well it works on these small shapes.
  Deleting and drawing two new polygons may be quicker.

The object's menu is the three-dot menu on the object's entry in the right-hand list. The same menu
should appear when you right-click the shape on the image; I did not confirm that for this version.

The draft polygons were simplified to few points, so most corrections are a handful of point moves.

### 8.5 Adding a leaf

1. In the left tool bar, hover over the **polygon** icon. A small window "Draw new polygon" opens.
2. Check that the label is `leaf` and click **Shape** (not Track).
3. Click point by point around the leaf. Or hold `Shift` and drag to draw freehand.
4. Right-click removes the last point.
5. Press `N` to finish, or click **Done** in the top bar.
6. Press `N` again to start another polygon with the same settings.

### 8.6 Deleting a polygon

Select it (click it or hover over it) and press `Delete` or `Backspace`. If the shape is locked,
use `Shift+Delete`.

### 8.7 Copying shapes to the next image

The crops of one pot at nearby time points are close to copies, so copying looks attractive.
Two ways exist:

- **Copy and paste one shape:** select it, `Cmd+C`, go to the other image, `Cmd+V`, click to place it.
  (Menu entry: **Make a copy**.)
- **Propagate:** select the shape and press `Ctrl+B` (menu entry **Propagate**). A dialog asks for
  the direction and the number of frames, or a target frame. CVAT puts a copy at the same position
  on each of those images.

**Be careful here:** almost every image already has draft polygons. Propagate does **not** replace
them. It adds a copy on top, and you get two polygons on the same leaf. So:

- Use it for the images **without** a draft (the P09 crops), or
- first delete the draft on the target images, then propagate your corrected shape.
- Do not propagate across the border between two pots or two sequences inside a batch. The file
  name is shown in the top bar; `0004_P01_...` and `0005_P01_...` are different sequences.
- Always check the copy against the image. Leaves move a little between time points.

There is no "copy all shapes of this image to the next one" button that I could confirm. Propagate
works on the selected object.

### 8.8 Finishing a job

Save. Then open the menu in the top bar of the annotation view (the menu button at the top left)
and choose **Finish the job**, or **Change job state** and then **completed**. This is only
bookkeeping. `train.py` does not look at the job state; it uses every image that has polygons.

### 8.9 Exporting the project as COCO 1.0 with images

1. Go to **Projects**.
2. On the card of "Trellis Cam leaves", open the three-dot menu and choose **Export dataset**.
3. In the dialog "Export project as a dataset":
   - **Export format:** choose **COCO 1.0** (not "COCO Keypoints 1.0").
   - Switch **Save images** on.
   - **Custom name** is optional.
   - Click **OK**.
4. CVAT prepares the file in the background. In this version the finished file is offered on the
   **Requests** page (link in the top bar), with a download action. I did not run an export, so the
   exact look of that page is not confirmed.
5. Unzip it somewhere outside the repo, for example:

   ```bash
   mkdir -p ../trellis-cam-data/leaves_export
   unzip ~/Downloads/<the file>.zip -d ../trellis-cam-data/leaves_export
   ```

Export the **project**, not single tasks. Only the project export contains both subsets, which
`train.py` needs to separate train from test.

---

## 9. Step 5 - training (`train.py`, "LeafNet")

### 9.1 The model

- torchvision Mask R-CNN with a DenseNet-121 backbone and a feature pyramid (FPN). ImageNet
  weights for DenseNet-121 are downloaded once.
- **27.2 million parameters** (verified by building the model: 27,157,147). DenseNet-121 alone is
  8.0 million; the rest is the FPN and the Mask R-CNN heads.
- Two classes: background and leaf. At most 60 detections per image.
- Input: every crop is resized to 512 x 512 px (`--size`).
- Small anchors, one size per pyramid level: 16, 32, 64, 128, 256 px, each in three shapes.
  Leaves are small, so the usual larger anchors would fit badly.
- Augmentation: random quarter turns, random mirror, random brightness and offset. The camera
  looks straight down, so every rotation is a valid view.
- Optimiser: AdamW, learning rate 2e-4 with a one-cycle schedule, gradient clipping.

### 9.2 Expected input

An unzipped CVAT "COCO 1.0" project export:

```
EXPORT/
  annotations/instances_Train.json
  annotations/instances_Test.json
  images/...            (the script looks in images/, images/<Subset>/ and, as a last resort,
                         anywhere below images/ if the file name is unique)
```

The subset names come from the tasks (`Train`, `Test`). `instances_Train.json` is required. Without
`instances_Test.json` the script trains but cannot score.

**Not verified:** no real CVAT export has been made yet. The layout above is what the code expects
and what the synthetic test set used. Check the first real export against it before training.

### 9.3 Command

```bash
.venv-train/bin/python desktop/trellis_leaves/train.py ../trellis-cam-data/leaves_export --out runs/leaves
```

Options and defaults: `--epochs 60`, `--batch 4`, `--lr 2e-4`, `--size 512`, `--device auto`
(CUDA, else MPS, else CPU), `--no-pretrained`, `--seed 0`.

The first line of output tells you what it found, for example
`train: 256 traced crops (0 untraced skipped), test: 64`. Crops without polygons are skipped, in
both subsets. So you can start a training run before every batch is traced.

### 9.4 Outputs

In the `--out` folder:

| File | Content |
|---|---|
| `leafnet.pt` | The best epoch: model weights, input size, epoch number and that epoch's metrics. About 109 MB. |
| `log.json` | One row per epoch. Rewritten after every epoch, so you can read it during training. |

### 9.5 How to read the log

One row per epoch, for example (from the synthetic run):

```
{"epoch": 21, "loss": 0.3238, "precision": 1.0, "recall": 1.0, "f1": 1.0, "count_mae": 0.0, "leaves": 12}
```

| Field | Meaning |
|---|---|
| `loss` | Mean training loss of the epoch. Should fall. Says nothing about the test set. |
| `precision` | Of the leaves the model found on the test crops (score 0.5 or higher), the share that match a traced leaf. Low = invented leaves. |
| `recall` | Of the traced leaves on the test crops, the share the model found. Low = missed leaves. |
| `f1` | Combines the two. Used to pick the best epoch. |
| `count_mae` | Mean absolute difference between predicted and traced leaf count per crop. 0.5 means: off by one leaf on every second crop. |
| `leaves` | Number of traced leaves in the test set. A check that the test set was read. |

A predicted leaf "matches" a traced leaf when their masks overlap with IoU 0.5 or more. Each
traced leaf can be matched once.

**Best epoch rule:** highest F1; at equal F1 the lower training loss wins. Without a test set, the
lowest loss wins.

What to watch for:

- F1 at 0 during the first epochs is normal (it was 0 for 6 epochs in the synthetic run).
- F1 at 0 for the whole run means something is wrong with the data, not with the patience.
- Training loss falls but F1 falls too: overfitting. Expected sooner or later with 16 plants.

### 9.6 What has been validated, and what has not

**Validated: only that the code runs and can learn something trivial.**

The trainer was run on a synthetic set of drawn ellipses: 12 train images with 36 "leaves", 4 test
images with 12, each 300 x 300 px, in the same folder layout as a CVAT export. The log of the last
run is kept in [`scripts/leaves/synth_run4_log.json`](scripts/leaves/synth_run4_log.json).

Verified from that log and its checkpoint:

- 40 epochs, input size 256 (not the default 512).
- F1 was 0 for epochs 1 to 6, first above 0 at epoch 7.
- Precision and recall both reached 1.0 at epochs 20 and 21. Epoch 21 was kept.
- From epoch 24 on it mostly sat at precision 0.917, recall 0.917 (11 of 12 leaves).
- The checkpoint file is 109 MB.

Not available: the script that drew the ellipses and the exact training command were not in the
scratch folder, so the synthetic set cannot be rebuilt from this document. That the run was on MPS
is from the session notes.

Two bugs were found and fixed during that test (from the session notes; the fixes are visible in
the current code, and three earlier run logs with F1 = 0 throughout are consistent with the story):

1. **Best-epoch rule.** While F1 stayed at 0, epoch 1 was kept forever. Now the loss breaks ties.
2. **Image lookup.** Images were found by base name only. The Train and Test folders both had a
   `s0.jpg`, so test annotations were scored against train images and every score was 0. Now the
   subset folder is tried first, and the name-only fallback is used only when the name is unique.

**Not validated:**

- LeafNet has **never seen a real leaf**. Nobody knows yet how well it works.
- A real CVAT export has never been read by `train.py`.
- The default input size 512 was not the one used in the synthetic run.
- There is no script yet that loads `leafnet.pt` and runs it on new crops. `train.py` only trains
  and scores.
- The test file covers `batches.py` only. `train.py`, `draft.py` and `cvat_tasks.py` have no tests.

### 9.7 Known risks

| Risk | Why | What to do |
|---|---|---|
| Small data | 256 crops, but only 16 plants, and the 8 crops per sequence are near-copies. | Expect overfitting. Add sequences with other growth stages (needs the fix from 4.6). |
| Noisy test score | 4 test plants. One of them (P09) is a tiny seedling with 12 of 16 crops undrafted. | Do not over-read small differences between runs. |
| Model learns SAM, not leaves | Drafts accepted without correction. | See 7.6. |
| Narrow range of plants | Only young plants with 2 to 5 leaves, one substrate look per sequence. | The model will not generalise to large, overlapping rosettes. |
| Very small leaves | A 3 px seedling leaf becomes about 5 px at 512 input; masks under 4 px are dropped by the loader. | Check recall on P09 separately. |
| Memory on MPS | Mask R-CNN at 512 px, batch 4. Not measured. | If it runs out of memory, use `--batch 2`. |

---

## 10. Tests

`tests/test_leaves_batches.py` tests `batches.py` only, on small made-up images in a temporary
folder. No model, no CVAT, no real data. Five tests:

| Test | What it checks |
|---|---|
| `test_pot_order_is_reading_order` | Shuffled boxes of a 2 x 3 grid come back in reading order. |
| `test_crop_window_is_square_and_inside` | The window is square, uses the longer side, applies the margin, and stays inside the image. |
| `test_split_holds_out_whole_pots_in_every_sequence` | 2 sequences x 3 frames x 6 pots = 36 crops; the test pots are whole pots, the same in both sequences, with no pot in both sets. Dark frames are skipped. |
| `test_batches_are_sorted_by_pot_then_time_and_match_disk` | Order is pot, sequence, frame; batch numbers follow that order; the files on disk match the manifest; a crop has the size of its box. |
| `test_rerunning_a_sequence_replaces_its_crops` | Running a sequence a second time gives the same number of rows and files, no duplicates. |

Run:

```bash
.venv/bin/pytest tests/test_leaves_batches.py -q
```

Result on 2026-12-16: **`5 passed in 0.12s`**.

The tests are skipped if OpenCV is missing. If you see `5 skipped`, the environment has no `cv2`.

---

## 11. Can this run on the Pi?

**Nothing in this section was measured on a Pi. Every number is an estimate.**

What is known:

- DenseNet-121 itself is small: 8.0 million parameters (verified).
- As a Mask R-CNN it is 27.2 million parameters (verified) and has heavy extra stages: region
  proposals, per-region heads, per-region masks. On a CPU that is slow.
- The repo's notes say the target is a **Pi 5 with 1 GB of memory, CPU only**
  (`desktop/trellis_pots/README.md`, `docs/ideas/PI5_FEATURES.md`). The same README already rejects
  torchvision Faster R-CNN as "too heavy for 1 GB". Mask R-CNN is Faster R-CNN plus a mask branch.

The owner's idea: run it as an overnight batch instead of live. The arithmetic (an estimate of the
workload, not of the speed):

| Quantity | Value |
|---|---|
| Photos per day | 16 h light x 6 per hour (one per 10 minutes) = 96 |
| Crops per day | 96 x 20 pots = 1,920 |
| Night available | 8 h = 28,800 s |
| Time budget per crop | 28,800 / 1,920 = **15 s** |

So the time budget is generous. Whether Mask R-CNN meets 15 s per crop on a Pi 5 is unknown, but
plausible. **Memory is the real problem, not time.** Whether the model and PyTorch (or an ONNX
runtime) fit into 1 GB next to the rest of the device software has not been tested, and the
repo's own notes suggest it will not fit comfortably.

Options:

1. **Run LeafNet on the desktop.** The Pi sends photos or crops; the Mac or a lab server does the
   leaf work. Simplest. Needs the data to leave the device anyway.
2. **Distil to a smaller model.** Use LeafNet (or the corrected outlines) to train a small network
   in the style of PotNet, which was built for the 1 GB Pi. More work, and one-outline-per-leaf is
   a harder output than pot boxes.
3. **A Pi with more memory.** A hardware change; the notes treat 1 GB as the baseline.
4. **Measure first.** Export LeafNet to ONNX, run it on the real Pi, and read time and peak memory.
   Nothing has been exported yet.

Sensible order: first find out on the desktop whether LeafNet is good enough at all. Only then
spend time on the Pi question.

---

## 12. Table of scripts

All commands from the repo root. `DATA` stands for `../trellis-cam-data`.

| File | Purpose | Environment | Command | Reads | Writes |
|---|---|---|---|---|---|
| `desktop/trellis_leaves/batches.py` | Cut pot crops from full-resolution photos, split by pot, sort into batches | `.venv-train` | `.venv-train/bin/python desktop/trellis_leaves/batches.py "DATA/Timelapse data/001_0004" DATA/leaves --layout DATA/pots/summary.json --seq 0004` | photo folder; `summary.json` | `leaves/<split>/batch_NN/*.jpg`, `leaves/manifest.csv` |
| `desktop/trellis_leaves/cvat_tasks.py` | One CVAT task per batch folder | `.venv-train` (needs only `docker` and standard Python) | `.venv-train/bin/python desktop/trellis_leaves/cvat_tasks.py DATA/leaves` | batch folders; running CVAT; existing project | tasks in CVAT |
| `desktop/trellis_leaves/cvat_tasks.py --drafts` | Add draft polygons to images without shapes | same | `.venv-train/bin/python desktop/trellis_leaves/cvat_tasks.py DATA/leaves --drafts` | `leaves/drafts.json`; CVAT tasks | polygon shapes in CVAT |
| `desktop/trellis_leaves/draft.py` | SAM 3.1 draft outlines for every crop | conda `act3d-sam3` | `~/miniconda3/envs/act3d-sam3/bin/python -W ignore desktop/trellis_leaves/draft.py DATA/leaves` | crops; SAM checkpoint; `trellis_pots/sam_label.py` | `leaves/drafts.json` (overwritten) |
| `desktop/trellis_leaves/train.py` | Train and score LeafNet | `.venv-train` | `.venv-train/bin/python desktop/trellis_leaves/train.py EXPORT --out runs/leaves` | unzipped COCO 1.0 project export | `runs/leaves/leafnet.pt`, `runs/leaves/log.json` |
| `docs/walkthroughs/scripts/leaves/leaf_proto.py` | Trial of the prompts "leaf" and "green leaf" on ten crops (copied from the scratch folder) | conda `act3d-sam3` | `~/miniconda3/envs/act3d-sam3/bin/python -W ignore docs/walkthroughs/scripts/leaves/leaf_proto.py OUTDIR` | `DATA/leaves` crops and manifest (path is fixed in the script, relative to the repo root) | in `OUTDIR`: `leaf_proto.pkl`, four contact sheets |
| `tests/test_leaves_batches.py` | Tests for `batches.py` | `.venv` | `.venv/bin/pytest tests/test_leaves_batches.py -q` | nothing (makes its own images) | nothing |

Also kept, not a script: `docs/walkthroughs/scripts/leaves/synth_run4_log.json`, the log of the
synthetic training run (section 9.6).

Images in `docs/walkthroughs/img/leaves/`: `leaves_train_batch01.jpg`, `leaves_0005_last.jpg`,
`leaf_proto_leaf.jpg`, `leaf_proto_leaf_b.jpg`, `leaf_proto_green_leaf.jpg`, `drafts_sample.jpg`.

---

## 13. Open points and next steps

**Waiting on the owner:**

1. Correct the drafts in CVAT. Start with the two Test tasks (12 and 13). Trace the 13 crops
   without a draft by hand (12 of them are pot P09, in the Test tasks).
2. Export the project as COCO 1.0 with images.

**Then:**

3. Check the unzipped export against section 9.2, and run `train.py`. This is the first real test
   of both the export reading and the model.
4. Look at the predictions, not only the numbers. For that a small prediction script is needed
   (load `leafnet.pt`, run on crops, draw the outlines). It does not exist yet.

**Gaps in the code:**

5. Data cannot be added to a project that already has tasks (section 4.6). Needs a task-name
   prefix or append-only batching before a third sequence, more time points or another batch size
   can be used.
6. No tests for `train.py`, `draft.py`, `cvat_tasks.py`.
7. The synthetic test set and its generator were only in the scratch folder and are not kept. A
   small generator in `tests/` would make the trainer smoke test repeatable.
8. `draft.py` cannot redo a subset of crops.
9. The project itself was created by hand in a Django shell. `cvat_tasks.py` fails if the project
   does not exist. A `--create-project` option would make a fresh setup repeatable.

**Housekeeping:**

10. `desktop/trellis_leaves/` and `tests/test_leaves_batches.py` are untracked. Commit them.
11. `desktop/trellis_leaves/README.md` is short and does not mention `draft.py` or `--drafts`.
12. The traced outlines exist only inside CVAT's Docker volumes until you export. Export (or use
    **Backup Project** in the same menu) now and then while tracing.

**Open questions:**

13. Is pot `Pnn` the same plant in every sequence you plan to add? The test split depends on it.
14. Sequences 001_0002 and 001_0003 are downloaded but have no `summary.json` yet in the layout
    used here. They would add other growth stages.
15. The Pi (section 11): desktop inference, distillation, or more memory. Decide after the first
    real training result.
