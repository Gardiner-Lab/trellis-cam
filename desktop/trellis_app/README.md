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

The app listens on this computer only (127.0.0.1, a free port). Settings are kept in
`~/Library/Application Support/Trellis Cam/` (macOS), `%APPDATA%\Trellis Cam\` (Windows) or
`~/.config/trellis-cam/` (Linux).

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
