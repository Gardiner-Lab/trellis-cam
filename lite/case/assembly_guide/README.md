# Trellis-CAM Lite assembly guide (printable PDF)

**[`Trellis_CAM_Lite_Assembly_Guide.pdf`](Trellis_CAM_Lite_Assembly_Guide.pdf)** is a 12-page A4 guide for the
Lite case in [`lite/case/`](../README.md): ESP32-CAM (AI-Thinker) on an ESP32-CAM-MB in three printed pieces,
`lite_body/cap/stem.stl`, joined only by M3 screws into heat-set inserts. It works in colour or black and white.

| Page | Content |
|---|---|
| 1 | Cover: STL files, outer size, fixings, date and git version |
| 2 | Bill of materials (with print time / filament), the insert & screw key, tools, "print the coupon first" |
| 3 | Heat-insert map: A1–A4 (corner shoulders, from below) and B1, B2 (top bosses, from above), table of holes |
| 4 | How to hold the body while pressing (arrows), insert cross-section |
| 5 | Fit test with `test_coupon_lite.stl`, and the five caliper measurements (incl. the CAM RST button) if it doesn't fit |
| 6–8 | Steps 1–8: boards + ribbon, test boot, stack into body, cap (4 × M3), microSD through the open slot, stem, GoPro + M5, cable clip + drip loop |
| 9 | Focusing the lens with the wizard's sharpness meter |
| 10 | Flashing and reset with the case closed (IO0 pin hole, CAM RST through the angled channel), first boot, naming (`set id`), phone setup |
| 11 | Final checks |
| 12 | Screw & insert cheat sheet (print on its own) |

Key used in every drawing: **A = blue circle** (cap inserts), **B = orange square** (stem inserts), **M5 = green
triangle**. All six inserts are ruthex M3 × 5.7; the letter says where they go and which way they are pressed.

## Rebuild

```
.venv\Scripts\python.exe lite\case\assembly_guide\make_lite_guide.py           # renders, HTML, PDF
.venv\Scripts\python.exe lite\case\assembly_guide\make_lite_guide.py --pages   # also cache\pages\page-NN.png (pdftoppm)
```

Needs the same tools as the Pi guide ([`docs/assembly_guide/`](../../../docs/assembly_guide/README.md)): OpenSCAD,
Microsoft Edge, Python with numpy and Pillow. About 3 minutes from scratch; renders are cached in `cache/` (git-ignored)
by content hash, `--force` redraws everything.

How it works:
1. `trellis_lite_case.scad` is copied without its output block and every number the guide uses is echoed
   (insert holes, shoulders, bosses, screw lengths, openings, outer size). Nothing is typed in by hand.
2. The committed print STLs are imported and turned back into the in-use orientation (`lite_lib.scad`, which also
   draws the inserts, screws, boards, cable and M5 bolt; the generic insert/screw/arrow shapes come from the Pi guide's
   `guide_lib.scad`). Each label point is rendered alone with the same camera, so callouts land exactly on the holes.
3. `make_lite_guide.py` imports `docs/assembly_guide/make_assembly_pdf.py` and reuses its callout figures, symbols,
   warnings, logo, Edge PDF printing and page rasterising; the page layout uses the Pi guide's `guide.css` plus
   `lite_guide.css`. `lite_guide_content.py` holds the page text and the focus / flashing diagrams.
4. Output: `Trellis_CAM_Lite_Assembly_Guide.html` (source) and the PDF, plus the renders in `img/`.

Re-run it after changing the case: the numbers follow the .scad, but re-export the STLs first (lite/case/README.md).
Sources: `lite/case/README.md`, `lite/README.md`, `lite/firmware/src/main.cpp` (serial `set id`).
