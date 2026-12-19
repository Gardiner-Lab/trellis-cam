# Packaging the desktop app

    cd desktop
    pip install -r requirements-app.txt
    pyinstaller --noconfirm packaging/trellis_cam.spec
    python packaging/check_public.py "dist/Trellis Cam.app"      # macOS; dist/Trellis Cam on Windows, Linux

Result: `dist/Trellis Cam.app` (macOS) or the folder `dist/Trellis Cam/` with the program in it
(Windows, Linux). The app carries its own Python and ffmpeg; nothing else needs installing.
PyInstaller builds for the system it runs on, so each system is built on that system:
`.github/workflows/desktop-app.yml` does all three.

## What is published, and what never is

The published app is the camera's software only: review dashboard, photo import, renderer,
calibration, and the link to the Trellis Tools lab notebook (`trellis_notebook`, which is part of
the app, not an add-on packed in). `check_public.py` is run on every build before it is uploaded and fails when the
build contains add-ons, anything that looks like a trained model, or a private package.

A build with add-ons packed in (`TRELLIS_BUILD_ADDONS`, see the top of `trellis_cam.spec`) is
named "Trellis Cam (lab)", fails that check on purpose, and is not to be attached to a release
of this repository. The workflow here never sets those variables.

## Not done yet

- The apps are not signed: macOS asks to confirm on first start (right-click, Open), Windows
  shows SmartScreen. Signing needs the lab's Apple and Windows certificates.
- The icon is in `icon/`: `trellis-cam.svg` is the drawing, `trellis-cam.png` its 1024 px render, and
  `python packaging/icon/make_icon.py` (needs Pillow) rebuilds the `.icns` and `.ico` from the PNG.
- Windows and Linux builds are made by the workflow and have not been tried by hand.
- Linux needs GTK or Qt for the window (`pywebview[gtk]` or `pywebview[qt]`); without it start
  the app with `--browser`.
