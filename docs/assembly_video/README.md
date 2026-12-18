# Trellis Cam: animated case assembly video

This folder holds a narrated-by-caption animation that shows how to assemble the **Trellis Cam case as printed for the prototype**:
* Raspberry Pi 5 + Camera Module 3 Wide
* official 200 mm Standard–Mini cable stored as a Z-fold
* bio-inspired shell (leaf vents, vein texture, root ribs on the back mount), USB-stick opening in the lid top, logo on the side wall, back GoPro mount
* `style="bio"`, `cam_variant="wide"`, `cable="fold"`, `cable_len=200`, `usb_a_cutout=true`, `branding_face="side"`, `mount_hole_h = 13` (the `.scad` default)
* the shells are the deliverables `hardware/case/body_wide_fold200_usb_bio.stl` and `lid_wide_fold200_usb_bio.stl`

It is rendered straight from the real OpenSCAD model in `hardware/case/`, so it can be regenerated whenever the case changes.

| File | What | In git? |
|---|---|---|
| `storyboard.md` | Scene list: title, parts, action, camera, caption, warning icons, test-plan check, timing | yes |
| `assembly_anim.scad` | The animation: an exploded view driven by `scene` + `t` (0..1). It includes the case model. | yes |
| `make_video.py` | Renders the frames (OpenSCAD, 2 processes by default), adds captions, icons and cards (Pillow), encodes the MP4 (ffmpeg) and writes the chapters, subtitles and contact sheet | yes |
| `assets/trellis.svg` | The Trellis logo for the title and end cards. Override the path with the `TRELLIS_LOGO_SVG` environment variable. | yes |
| `trellis_cam_assembly.mp4` | **The video.** Build artefact: `*.mp4` is git-ignored. Regenerate it with the script, or attach it to a GitHub release / store it with Git LFS. | no |
| `trellis_cam_assembly.srt` | Subtitles: one cue per scene, with step number and caption | yes |
| `chapters.txt` | YouTube-style chapter list; paste it into the video description | yes |
| `contact_sheet.png` | 6 frames for a quick look | yes |
| `render_info.json` | Render record: duration, size, timings, and the hashes of the `.scad` files and STLs used | yes |
| `cache/`, `frames/` | Generated: stripped model copy, part STLs, logo PNG, rendered frames. Git-ignored via the local `.gitignore`. | no |

## What it shows (21 steps, 3 min 20 s; 1280×720, H.264, 30 fps; ~12 MB on the first render)

1. Parts (bio body + lid, USB stick, GoPro buckle, strip label and hang tag included).
2. Inserts: 4 × M2 into the camera bosses, iron ~220 °C, body face down as printed.
3. Inserts: 4 × M2.5 into the Pi standoffs, ~230 °C, lid on its back (propped clear of the mount fingers).
4. Inserts: 3 × M3 into the lid blocks (front GPIO side, mid and back on the USB-C side), ~230 °C, lid on its top.
5. Optional window.
6. Heatsink on the SoC.
7. 22-pin end of the 200 mm cable into the Ethernet-side CAM/DISP port, gold contacts away from the flap.
8. Pi into the lid, 4 × M2.5 × 6.
9. RTC battery on its ring.
10. Camera: 15-pin end pushed up into it, contacts toward the PCB. The camera slides in from behind with the connector edge down (cable from below); 4 × M2 × 5.
11. **Test before folding** (`rpicam-hello --list-cameras` → `imx708_wide`).
12. Fold the 200 mm cable into a Z over a ~6 mm round former. Working from the camera: down, bottom fold near the floor, up, top fold, down to the Pi.
13. Lower the lid. The bottom fold under the camera rolls down, using the model's real geometry.
14. Re-test with the lid resting on, and check the bottom fold through the leaf-slot floor vents with a torch shining up under it.
15. 3 × M3 × 8 from underneath.
16. microSD through the floor slot.
17. **USB stick** through the lid-top opening into the outer USB 3.0 port; it stands ~13 mm proud.
18. **58 × 15 mm strip label** on the lid top, between the USB opening and the lens edge; the caption points out the **logo debossed in the side wall** (drawn with its green inlay).
19. GoPro buckle onto the **2 fingers on the lid's back pad** (root ribs visible) + M5 thumb screw, **finger-tight + ¼ turn, no pliers**.
20. Swing lens-down: the case hangs plumb under the bolt, ~33 cm over a seedling tray.
21. **Hang tag** (50 × 85 mm) on the arm with a cable tie through its Ø5 hole.

Plus a title card and an end card.

The warning icons are: ESD, hot iron (with temperature), don't crease the ribbon, check contact orientation, don't overtighten, power off before (un)plugging. Each step shows its `docs/prototype/TEST_PLAN.md` check ID (FIT-02, FIT-05, BRG-04, MNT-03, …) in the top-right badge; the USB-stick, label and hang-tag steps have none.

Colours:

| Colour | Part |
|---|---|
| Light grey | body |
| Steel blue (translucent while the inside is shown) | lid |
| Green on the lid's GPIO-side wall | the debossed logo (its two-colour inlay) |
| Green | Pi |
| Royal blue | camera |
| Orange | ribbon (gold = contacts) |
| Brass | inserts |
| Steel | screws |
| Dark | GoPro buckle |
| Black with a red band | USB stick |
| White | strip label and hang tag (blank stand-ins) |
| Wooden dowel | the former |
| Red arrows | motion (green arrow: the side logo) |

In scenes 10–13 the GPIO-side half of the shells is cut away so the cage and folds can be seen.

## Regenerate

From the repository root, with the project venv (numpy, Pillow, imageio-ffmpeg):

```powershell
.venv\Scripts\python docs\assembly_video\make_video.py --stills --draft   # first/middle/last frame per scene -> frames/stills/ (~9 min)
.venv\Scripts\python docs\assembly_video\make_video.py --draft      # 640x360, 5 fps rendered, check angles
.venv\Scripts\python docs\assembly_video\make_video.py              # final 1280x720, 30 fps output
.venv\Scripts\python docs\assembly_video\make_video.py --hd         # 1920x1080
.venv\Scripts\python docs\assembly_video\make_video.py --scene 17   # one scene (writes ..._scene17.mp4)
```

The defaults are the printed case: `--style bio`, `--cam-variant wide`, `--cable-len 200`, USB-A opening on, `--branding-face side`.

Other options:
* `--workers N`: parallel OpenSCAD processes (default **2**; keep it low on a machine with little free RAM).
* `--render-fps 30`: render every frame instead of 15 per second (smoother, ~2× time).
* `--rerender`: ignore cached frames.
* `--style classic`, `--no-usb-a`, `--branding-face top`, `--cam-variant`, `--cable-len`: other case variants.
* `--no-deliverables`: always CGAL-render body and lid into `cache/` instead of reusing `hardware/case/*.stl`.
* `TRELLIS_LOGO_SVG=<path>`: use another logo SVG for the cards (default `docs/assembly_video/assets/trellis.svg`).

**How it uses the case model:**
* `trellis_case.scad` draws an assembly at top level, so `use`/`include` can't be used on it directly.
* `make_video.py` copies it to `cache/case_lib.scad` with only the top-level `if (part == …)` OUTPUT block removed, and rewrites its relative `use`/`include` paths (`branding/…`, `bio/…`) to absolute paths.
* `assembly_anim.scad` `include`s that copy, so every variable and module of the case is available and the `-D` overrides apply. That covers the dimensions, the ribbon path, `pbox`, `cam_placeholder`, the USB-A opening (`bio_usba`) and so on.
* **Shell STLs:**
  * If `hardware/case/{body,lid}_<variant>.stl` exists for exactly this config (here `_wide_fold200_usb_bio`) and is newer than every `.scad`, it is reused. It is turned from its print orientation back into the assembled one and written as a binary STL into `cache/`. This saves the 10–20 min CGAL render of the bio lid.
  * Otherwise `body()` / `lid()` are rendered into `cache/`, one CGAL job at a time.
  * `brand_inlay()` (the side logo) is always rendered into `cache/` (a few seconds).
  * The frames `import()` these binary STLs. OpenSCAD 2021.01 takes ~20 s to parse the ASCII bio lid in every frame; the binary copy takes under 1 s.
* The geometry key is a hash of every `.scad` in `hardware/case/` (not `zero2w/`, `hq/`) plus the `-D` flags. Any edit to the case therefore re-renders the STLs and all frames automatically (and a stale deliverable STL is not reused).
* Frames are also keyed by the hash of `assembly_anim.scad` and by each scene's timing and camera.
* The thumb-screw caption reads "finger-tight + ¼ turn, no pliers" because `hardware/case/README.md` mentions a ¼ / quarter turn. Without that it falls back to "finger-tight".

**Re-render when the case geometry changes:**
* Look at `--stills --draft` first: a reshaped lid or mount may need a camera tweak in `SCENES`.
* `make_video.py` warns if a caption line is too wide for the caption bar.
* `assembly_anim.scad` depends on these case variable and module names: `OL OW H cam_holes pi_holes lid_screws mount_p prong_* mount_hole_* fold_* x_run1..3 cable_r z_conn mipi_* cam_* pcb_* stack_bx usb3_by usb_up_cz bio_usba bio_usba_f brand_side_z pmap pbox cam_placeholder body lid brand_inlay`. If one is renamed, the render stops with an "unknown variable/module" warning.

## Dependencies

* **OpenSCAD 2021.01**: `C:\Program Files\OpenSCAD\openscad.exe`, or `openscad` on PATH. Uses preview (OpenCSG) PNG export, `--camera`, `--imgsize`, `--colorscheme=Tomorrow`. The background is replaced by a gradient afterwards.
* **Python venv**: numpy, Pillow, imageio-ffmpeg. The bundled ffmpeg 7.1 encodes H.264, yuv420p, CRF 20, 30 fps, `+faststart`.
* **Logo**: `assets/trellis.svg` (repo-relative; override with `TRELLIS_LOGO_SVG`), rasterised once with headless Microsoft Edge into `cache/logo.png`. If Edge or the SVG is missing, the cards fall back to a text title.
* **Fonts**: Segoe UI / Consolas from `C:\Windows\Fonts`, with an Arial fallback.

## Render time (12-thread desktop, 2 workers)

These numbers are from the first render (first case design). The redesign changes only the geometry, not the frame count, so they should be close.

| Run | Frames rendered | Frame render | Compose + encode | Total |
|---|---|---|---|---|
| Prepare (reuse the deliverable STLs, render the side-logo inlay) | – | – | – | ~10 s |
| `--stills --draft` (3 frames per scene) | 63 | – | – | ~3 min |
| Final (1280×720, 15 fps rendered, shown at 30 fps), first render | 1830 | 104 min | 10 min | 114 min |

Frames take ~3–5 s each per process (the cutaway scenes 10–13 are the slowest). One OpenSCAD process costs ~2–3 s of start-up and evaluation (the bio pattern data is part of it) plus 1–2 s of drawing. OpenSCAD 2021.01's `--animate` crashed on the second frame here, so each frame is its own process. Holds are duplicated frames, not re-rendered.

## Simplifications and known limits

* **Ribbon:**
  * Drawn 0.9 mm thick (the real one is ~0.3 mm) and as a single 16 mm band in the lens-axis plane.
  * The unfolded cable in scenes 10–12 is a Bézier curve, not exactly 200 mm long.
  * The Z-fold and the lid-closing roll-down use the model's own path (`fold_path(E)`: out of the Pi, bend up, run 1 up, top fold, run 2 down, bottom fold, run 3 up into the camera from below; the top fold rides up with the lid, so the bottom fold rises E/2 when the lid is E mm up).
  * **The Pi's CAM/DISP flap is drawn on the Ethernet side of the connector.** That way "contacts away from the flap" (Raspberry Pi's rule) puts the gold contacts on the bottom face, which with a same-side cable gives the camera connector edge down, as on the prototype build. The board photo suggests the flap is on the HDMI side; see the contradiction note in [`hardware/case/README.md`](../../hardware/case/README.md#contacts-and-cable-orientation) *Contacts and cable orientation*. Follow the rule (away from the flap), not the drawing.
* **Placeholders:** the Pi, camera, heatsink (generic 8 mm finned block), RTC cell, GoPro buckle, screws and inserts are simple shapes. The Pi and camera boxes are the case model's own `pbox` / `cam_placeholder`.
* **USB stick, strip label, hang tag:** plain stand-ins. The stick is a 14.3 × 4.9 × 15.9 mm nub (SanDisk Ultra Fit size) on a short plug in the outer USB 3.0 port, placed with the case model's own port position. The label is a blank 58 × 15 mm strip and the tag a blank 50 × 85 mm card (grey bars and a QR-sized square). No label text is drawn, so no network name or password can appear in the video.
* **Insert pressing:** shown in the print/pressing orientation from `PRINTING.md` §5. The rest of the video is in the assembled orientation.
* **Scenes 20–21:** the post, shelf bar and cable tie are schematic. The tray is at ~33 cm below the lens (to scale, per BUILD.md §11).
* **Fades:** each scene fades through black (8 frames).
* **OpenCSG depth:** translucent shells must be drawn last in each scene. OpenCSG writes depth for them, so anything drawn after a translucent shell, and behind it, would disappear.

* Compose + encode is single-threaded Python (gradient background, overlays, fades). It could be parallelised if it matters.
* Geometry used for the committed render: shells from `hardware/case/{body,lid}_wide_fold200_usb_bio.stl`. The sha256 hashes of `trellis_case.scad`, the other `.scad` files and the STLs are in `render_info.json`.
