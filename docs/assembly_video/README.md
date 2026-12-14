# Trellis Cam: animated case assembly video

This folder holds a narrated-by-caption animation that shows how to assemble the **long-cable Trellis Cam case**:
* Raspberry Pi 5 + Camera Module 3 Wide
* official 200 mm Standard–Mini cable stored as a Z-fold
* `cam_variant="wide"`, `cable="fold"`, `cable_len=200`

It is rendered straight from the real OpenSCAD model in `hardware/case/`, so it can be regenerated whenever the case changes.

| File | What | In git? |
|---|---|---|
| `storyboard.md` | Scene list: title, parts, action, camera, caption, warning icons, test-plan check, timing | yes |
| `assembly_anim.scad` | The animation: an exploded view driven by `scene` + `t` (0..1). It includes the case model. | yes |
| `make_video.py` | Renders the frames (OpenSCAD, in parallel), adds captions, icons and cards (Pillow), encodes the MP4 (ffmpeg) and writes the chapters, subtitles and contact sheet | yes |
| `trellis_cam_assembly.mp4` | **The video.** Build artefact: `*.mp4` is git-ignored. Regenerate it with the script, or attach it to a GitHub release / store it with Git LFS. | no |
| `trellis_cam_assembly.srt` | Subtitles: one cue per scene, with step number and caption | yes |
| `chapters.txt` | YouTube-style chapter list; paste it into the video description | yes |
| `contact_sheet.png` | 6 frames for a quick look | yes |
| `render_info.json` | Render record: duration, size, timings, and the hashes of the `.scad` files and STLs used | yes |
| `cache/`, `frames/` | Generated: stripped model copy, part STLs, logo PNG, rendered frames. Git-ignored via the local `.gitignore`. | no |

## What it shows (18 steps, 2 min 55 s; 1280×720, H.264, 30 fps, 9.6 MB)

1. Parts.
2. Inserts: 4 × M2 into the camera bosses, iron ~220 °C, body face down as printed.
3. Inserts: 4 × M2.5 into the Pi standoffs, ~230 °C, lid on its back.
4. Inserts: 3 × M3 into the lid blocks, ~230 °C, lid on its top.
5. Optional window.
6. Heatsink on the SoC.
7. 22-pin cable end into the Ethernet-side CAM/DISP port, contacts toward the Ethernet jack.
8. Pi into the lid, 4 × M2.5 × 6.
9. RTC battery on its ring.
10. Camera: 15-pin end in, contacts toward the PCB. The camera slides in from behind with the connector edge up; 4 × M2 × 5.
11. **Test before folding** (`rpicam-hello --list-cameras` → `imx708_wide`).
12. Form the Z over a ~6 mm round former.
13. Lower the lid. The bottom fold rolls down, using the model's real geometry.
14. Re-test with the lid resting on, and check the bottom fold through the floor vents with a torch.
15. 3 × M3 × 8 from underneath.
16. microSD through the floor slot.
17. GoPro mount + M5 thumb screw.
18. Swing lens-down over a seedling tray.

Plus a title card and an end card.

The warning icons are: ESD, hot iron (with temperature), don't crease the ribbon, check contact orientation, don't overtighten, power off before (un)plugging. Each step shows its `docs/prototype/TEST_PLAN.md` check ID (FIT-02, FIT-05, BRG-04, …) in the top-right badge.

Colours:

| Colour | Part |
|---|---|
| Light grey | body |
| Translucent steel blue | lid, while the inside is shown |
| Green | Pi |
| Royal blue | camera |
| Orange | ribbon (gold = contacts) |
| Brass | inserts |
| Steel | screws |
| Dark | GoPro mount |
| Wooden dowel | the former |
| Red arrows | motion |

In scenes 10–13 the GPIO-side half of the shells is cut away so the cage and folds can be seen.

## Regenerate

From the repository root, with the project venv (numpy, Pillow, imageio-ffmpeg):

```powershell
.venv\Scripts\python docs\assembly_video\make_video.py --draft      # 640x360, 5 fps rendered: ~8 min, check angles
.venv\Scripts\python docs\assembly_video\make_video.py              # final 1280x720, 30 fps output
.venv\Scripts\python docs\assembly_video\make_video.py --hd         # 1920x1080
.venv\Scripts\python docs\assembly_video\make_video.py --scene 12   # one scene (writes ..._scene12.mp4)
.venv\Scripts\python docs\assembly_video\make_video.py --stills --draft   # first/middle/last frame per scene -> frames/stills/
.venv\Scripts\python docs\assembly_video\make_video.py --style bio  # once trellis_case.scad has a `style` parameter
```

Other options:
* `--workers N`: parallel OpenSCAD processes (default: CPU count − 2).
* `--render-fps 30`: render every frame instead of 15 per second (smoother, ~2× time).
* `--rerender`: ignore cached frames.
* `--cam-variant`, `--cable-len`: change the case variant.

**How it uses the case model:**
* `trellis_case.scad` draws an assembly at top level, so `use`/`include` can't be used on it directly.
* `make_video.py` copies it to `cache/case_lib.scad` with only the top-level `if (part == …)` OUTPUT block removed, and rewrites its relative `use <branding/…>` paths to absolute paths.
* `assembly_anim.scad` `include`s that copy, so every variable and module of the case is available and the `-D` overrides apply. That covers the dimensions, the ribbon path, `pbox`, `cam_placeholder` and so on.
* `body()`, `lid()` and (if present) `brand_inlay()` are rendered to binary STL once per geometry version (about 3 min). The frames `import()` those STLs.
* The geometry key is a hash of every `.scad` in `hardware/case/` (not `zero2w/`, `hq/`) plus the `-D` flags. Any edit to the case therefore re-renders the STLs and all frames automatically.
* Frames are also keyed by the hash of `assembly_anim.scad` and by each scene's timing and camera.
* `--style X` is passed only if `trellis_case.scad` has a `style =` parameter; otherwise the script prints a warning and ignores it.
* The thumb-screw caption says "finger-tight". It switches to "finger-tight + 1/4 turn" automatically if `hardware/case/README.md` mentions a 1/4 / quarter turn.

**Re-render when the case geometry changes.** The bio-inspired `style="bio"` and the mount strengthening were still landing when this was made. After they land:
* Run the script again (add `--style bio` if that becomes the printed style).
* Look at `--stills --draft` first: a reshaped lid or mount may need a camera tweak in `SCENES`.
* `assembly_anim.scad` depends on these case variable and module names: `OL OW H cam_holes pi_holes lid_screws mount_p prong_* mount_hole_* fold_* x_run1..3 cable_r z_conn mipi_* cam_* pcb_* pmap pbox cam_placeholder body lid`. If one is renamed, the render stops with an "unknown variable/module" warning.

## Dependencies

* **OpenSCAD 2021.01**: `C:\Program Files\OpenSCAD\openscad.exe`, or `openscad` on PATH. Uses preview (OpenCSG) PNG export, `--camera`, `--imgsize`, `--colorscheme=Tomorrow`. The background is replaced by a gradient afterwards.
* **Python venv**: numpy, Pillow, imageio-ffmpeg. The bundled ffmpeg 7.1 encodes H.264, yuv420p, CRF 20, 30 fps, `+faststart`.
* **Logo**: `trellis.svg` from the Trellis Tools genome-browser repo, rasterised once with headless Microsoft Edge into `cache/logo.png`. If Edge or the SVG is missing, the cards fall back to a text title.
* **Fonts**: Segoe UI / Consolas from `C:\Windows\Fonts`, with an Arial fallback.

## Render time (12-thread desktop, 10 workers)

| Run | Frames rendered | Frame render | Compose + encode | Total |
|---|---|---|---|---|
| One-off STL prepare (body, lid, inlay) | – | – | – | ~3 min |
| `--draft` (640×360, 5 fps rendered) | 545 | 6.7 min | 1.4 min | 8.1 min |
| Final (1280×720, 15 fps rendered, shown at 30 fps) | 1605 | 25.8 min | 12.9 min | 38.7 min |

One OpenSCAD process costs ~2 s of start-up plus 1–4 s of evaluation and drawing. In parallel the throughput is ~1.3 s per 720p frame. OpenSCAD 2021.01's `--animate` crashed on the second frame here, so each frame is its own process. Holds are duplicated frames, not re-rendered.

## Simplifications and known limits

* **Ribbon:**
  * Drawn 0.9 mm thick (the real one is ~0.3 mm) and as a single 16 mm band in the lens-axis plane.
  * The unfolded cable in scenes 10–12 is a Bézier curve, not exactly 200 mm long.
  * The Z-fold and the lid-closing roll-down use the model's own path (`fold_path(E)`: the bottom fold rises E/2 when the lid is E mm up).
* **Placeholders:** the Pi, camera, heatsink (generic 8 mm finned block), RTC cell, GoPro mount, screws and inserts are simple shapes. The Pi and camera boxes are the case model's own `pbox` / `cam_placeholder`.
* **Insert pressing:** shown in the print/pressing orientation from `PRINTING.md` §5. The rest of the video is in the assembled orientation.
* **Scene 18:** the arm and shelf bar are schematic. The tray is at ~33 cm below the lens (to scale, per BUILD.md §11).
* **Fades:** each scene fades through black (8 frames).
* **OpenCSG depth:** translucent shells must be drawn last in each scene. OpenCSG writes depth for them, so anything drawn after a translucent shell, and behind it, would disappear.

* Compose + encode is single-threaded Python (gradient background, overlays, fades) and takes about half as long as the frame rendering at 720p. It could be parallelised if it matters.
* Geometry used for the committed render: `trellis_case.scad` sha256 `252f1b43cb7f…` (branding included, no `style` parameter yet, pre mount-strengthening); full list in `render_info.json`.
