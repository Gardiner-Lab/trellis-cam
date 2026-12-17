# Trellis-CAM Light assembly guide (printable PDF)

**[`Trellis_CAM_Light_Assembly_Guide.pdf`](Trellis_CAM_Light_Assembly_Guide.pdf)** is a 13-page A4 guide for the
Light case in [`light/case/`](../README.md): ESP32-CAM (AI-Thinker) on an ESP32-CAM-MB in `light_body/cap/hood/stem/door/plug.stl`
(+ window template, optional inlay). It works in colour or black and white.

| Page | Content |
|---|---|
| 1 | Cover: STL files, outer size, fixings, date and git version |
| 2 | Bill of materials (with print time / filament), the insert & screw key, tools, "print the coupon first" |
| 3 | Heat-insert map: A1, A2 (SD-end shoulders, from below) and B1, B2 (top bosses, from above), table of holes |
| 4 | How to hold the body while pressing (arrows), insert cross-section |
| 5 | Fit test with `test_coupon_light.stl`, and the four caliper measurements if it doesn't fit |
| 6–9 | Steps 1–11: boards + ribbon, test boot, window, flash plug, stack into body, cap, hood, SD door, stem, GoPro + M5, cable clip + drip loop |
| 10 | Focusing the lens with the wizard's sharpness meter |
| 11 | Flashing with the case closed (IO0 pin hole, replug = reset), first boot, naming (`set id`), phone setup |
| 12 | Optional logo inlay (13 pieces, tweezers + thin CA), final checks |
| 13 | Screw & insert cheat sheet (print on its own) |

Key used in every drawing: **A = blue circle** (cap inserts), **B = orange square** (stem inserts), **M5 = green
triangle**. All four inserts are ruthex M3 × 5.7; the letter says where they go and which way they are pressed.

## Rebuild

```
.venv\Scripts\python.exe light\case\assembly_guide\make_light_guide.py           # renders, HTML, PDF
.venv\Scripts\python.exe light\case\assembly_guide\make_light_guide.py --pages   # also cache\pages\page-NN.png (pdftoppm)
```

Needs the same tools as the Pi guide ([`docs/assembly_guide/`](../../../docs/assembly_guide/README.md)): OpenSCAD,
Microsoft Edge, Python with numpy and Pillow. About 3 minutes from scratch; renders are cached in `cache/` (git-ignored)
by content hash, `--force` redraws everything.

How it works:
1. `trellis_light_case.scad` is copied without its output block and every number the guide uses is echoed
   (insert holes, shoulders, bosses, screw lengths, openings, outer size). Nothing is typed in by hand.
2. The committed print STLs are imported and turned back into the in-use orientation (`light_lib.scad`, which also
   draws the inserts, screws, boards, cable and M5 bolt; the generic insert/screw/arrow shapes come from the Pi guide's
   `guide_lib.scad`). Each label point is rendered alone with the same camera, so callouts land exactly on the holes.
3. `make_light_guide.py` imports `docs/assembly_guide/make_assembly_pdf.py` and reuses its callout figures, symbols,
   warnings, logo, Edge PDF printing and page rasterising; the page layout uses the Pi guide's `guide.css` plus
   `light_guide.css`. `light_guide_content.py` holds the page text and the focus / flashing diagrams.
4. Output: `Trellis_CAM_Light_Assembly_Guide.html` (source) and the PDF, plus the renders in `img/`.

Re-run it after changing the case: the numbers follow the .scad, but re-export the STLs first (light/case/README.md).
Sources: `light/case/README.md`, `light/README.md`, `light/firmware/src/main.cpp` (serial `set id`).
