# Trellis Cam assembly guide (printable PDF)

**[`Trellis_Cam_Assembly_Guide.pdf`](Trellis_Cam_Assembly_Guide.pdf)** is a 12-page A4 guide for the prototype print:
`hardware/case/body_wide_fold200_usb_bio.stl` + `lid_wide_fold200_usb_bio.stl` (bio style, Camera Module 3 Wide,
200 mm Z-fold cable, USB-stick opening, side badge, back GoPro mount). It works in colour or black and white.

| Page | Content |
|---|---|
| 1 | Cover: variant, STL files, date and git version |
| 2 | Bill of materials, the insert & screw key, tools |
| 3 | Heat-insert map: A1–A4 (M2, body), B1–B4 (M2.5, lid standoffs), C1–C3 (M3, lid blocks), with a table of holes |
| 4 | How to hold each part while pressing (arrows), insert cross-section, mistakes |
| 5–10 | Steps 1–12: window, heatsink, cable, Pi, RTC battery, camera, test, Z-fold, close, lid screws, microSD/power/stick, mount |
| 11 | Final checks |
| 12 | Screw & insert cheat sheet (print on its own) |

Insert key used in every drawing: **M2 = blue circle (A)**, **M2.5 = orange square (B)**, **M3 = green triangle (C)**.

## Rebuild

```
.venv\Scripts\python.exe docs\assembly_guide\make_assembly_pdf.py           # renders, HTML, PDF
.venv\Scripts\python.exe docs\assembly_guide\make_assembly_pdf.py --pages   # also cache\pages\page-NN.png (pdftoppm)
```

Needs OpenSCAD (`C:\Program Files\OpenSCAD\openscad.exe` or on PATH), Microsoft Edge (HTML → PDF, as
`docs/user_guide/md2html.py`), Python with numpy and Pillow. About 1–2 minutes from scratch; renders are cached in
`cache/` (git-ignored) by content hash, `--force` redraws everything.

How it works:
1. `trellis_case.scad` (with `bio/`) is copied without its output block (helpers from `docs/assembly_video/make_video.py`)
   and every number the guide uses is echoed for the chosen variant (`DEFINES` in the script): insert hole sizes and
   positions, screw positions, ribbon path. Nothing is typed in by hand.
2. The committed print STLs are turned back into the assembled orientation and rendered with OpenSCAD.
   `guide_lib.scad` draws the inserts, screws, boards, ribbon and arrows. Each label point is rendered alone with
   the same camera, so callouts land exactly on the holes (`img/views.json` keeps the pixel positions).
3. `guide_content.py` holds the page text, the SVG diagrams (insert section, cable and connector orientation, the Z-fold
   drawn to scale) and the callouts; `guide.css` the A4 layout (Trellis colours).
4. Output: `Trellis_Cam_Assembly_Guide.html` (source) and the PDF, plus the renders in `img/`.

To make a guide for another print, change `SUFFIX` and `DEFINES` at the top of `make_assembly_pdf.py`; check the
step text in `guide_content.py` (it is written for the fold-200 bio case).

Sources: `hardware/case/README.md` (hardware list, *Assembly*, *Long-cable variant*), `hardware/case/PRINTING.md` §5,
`docs/BUILD.md` §3.
