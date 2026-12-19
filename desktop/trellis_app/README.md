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

The published app is built without any of those (`packaging/README.md`). It has one add-on of
its own, below: it is part of the app, as public as the rest.

## Lab notebook

Sends timelapses, graphs and statistics to your notebook in your lab's Trellis Tools
(`trellis_notebook`). It does nothing until you connect it:

1. In the library overview, under **Lab notebook**, type your Trellis Tools address (as in your
   browser) and choose **Connect**.
2. If your lab uses its own certificate authority, the app shows its fingerprint: trust it if it
   is the one your administrator gave you. It is kept for that address only.
3. The app shows a code. Open the page it offers, signed in to Trellis Tools, and confirm the code.
   The app carries on by itself.

Each dataset then has a **Lab notebook** tab listing what can be sent: rendered timelapses
(`renders/`), tracked-leaf videos (`_analysis/tracks/videos/`), exported graphs
(`_analysis/stats/charts/`) and statistics runs (`_analysis/stats/`). An entry goes to today's
page or a page you choose, and carries:

- the figure, or for a video an H.264 preview at most 1280 pixels wide (under 25 MB); the full
  video stays in the dataset;
- the code (`chart.R`, `analysis.R`), the data and the log, on a "How this was made" page with the
  command and settings;
- where the full data is: the dataset's folder, and this computer's name.

The app is given a key that can only add entries to your notebook: it cannot read it. The key is
kept in the system keychain when the `keyring` package is installed, otherwise in
`notebook/token` in the settings folder, readable by your account only. **Disconnect** forgets it
here; disconnecting the computer on your Trellis Tools account page (Add-ons) stops it there too.
The page in the window never sees the key: the app itself talks to Trellis Tools, and to nothing
else.

## Tests

    python -m unittest discover -s tests -p "test_desktop_app.py"     # from the repo root
    python -m unittest discover -s tests -p "test_notebook_addon.py"  # the lab notebook add-on
