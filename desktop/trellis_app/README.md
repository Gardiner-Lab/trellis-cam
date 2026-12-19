# trellis_app: the Trellis Cam desktop app

The review dashboard in a window of its own, so nobody needs a terminal:

- **Import photos**: copies a camera's photos from its USB stick (or any folder) into the library.
  Safe to repeat: only what is new is copied, and nothing on the stick is changed.
- **Review, render, calibrate**: everything the dashboard does (`trellis_dashboard`,
  `trellis_render`, `trellis_calib`).
- **Library folder**: where the photos are kept on this computer. `Documents/Trellis Cam` until
  you choose another; the choice is remembered.

## Run from source

    cd desktop
    pip install -r requirements-app.txt
    python -m trellis_app                 # own window
    python -m trellis_app --browser       # in the default browser instead
    python -m trellis_app /path/to/library

The app listens on this computer only (127.0.0.1). Its port is chosen the first time (from
8765 up) and kept in the settings, because the pages remember their theme and views per address;
when that port is taken, any free port is used for that run. A build with add-ons packed in keeps
a port of its own, so both can be open at once. Settings are kept in
`~/Library/Application Support/Trellis Cam/` (macOS), `%APPDATA%\Trellis Cam\` (Windows) or
`~/.config/trellis-cam/` (Linux).

## Use your own model

**My models** in the top bar adds models you or your colleagues trained (YOLO detect or segment,
Mask R-CNN, U-Net and other segmentation models, classifiers such as DenseNet), exported to ONNX
and described in a `model.json`. The app checks a model, tries it on its sample picture or one of
yours, and keeps it in the settings folder under `models/<id>@<version>/`. Each library entry then
has a **Models** tab to run it on the entry's photos or on a folder of crops, in the background;
the results go to `<entry>/_analysis/models/<id>@<version>/` (results.csv, instances.csv,
results.json, run.json). How to prepare a model, and the checks the app makes, are in
[docs/BRING_YOUR_OWN_MODEL.md](../../docs/BRING_YOUR_OWN_MODEL.md); the code is in
`desktop/trellis_byom/` (`python -m trellis_byom check <folder>` checks a model folder).

## Add-ons

The app can load add-ons: extra pages kept outside this repository (see
`trellis_dashboard/addons.py` for what an add-on is). None is loaded unless you ask:

- `TRELLIS_ADDONS=module_a,module_b` in the environment, with the modules importable, or
- a folder in the settings folder: `addons/<name>/addon.json` containing `{"module": "module_a"}`,
  next to the Python package `module_a`.

This repository contains no add-ons, and the published app is built without any
(`packaging/README.md`).

## Tests

    python -m unittest discover -s tests -p "test_desktop_app.py"     # from the repo root
