# Trellis Cam: identification labels

A printable label for each camera. It shows who the camera is (Camera ID), how to reach it (Wi-Fi name and a QR code for the phone page), how to power it and shut it down, and which way round it goes. It never shows the Wi-Fi password or the Bluetooth PIN.

| File | What it is |
|---|---|
| `make_labels.py` | Generator: CSV/YAML in, per-label SVG + PNG and print sheets (PDF + PNG) out. |
| `cameras.example.csv` | Example input with the two sample cameras. |
| `examples/` | Output of `make_labels.py cameras.example.csv -o examples --color` (mono and colour). |
| `assets/` | Trellis logo: `trellis-logo.svg` (copy of the brand logo), `trellis-logo-mono.svg` (all black, for thermal printers), and 1024 px PNG renders of both for the raster output. |

Tests: `tests/test_labels.py`.

## What's on the label

![case label](examples/labels/trellis-cam-01_case.png)

- **Trellis Cam** logo and name.
- **Camera ID**, large. It's the `camera_id` from Settings, so it matches the page header and file names.
- **Wi-Fi** name (hotspot SSID), and the line **"Password: see lab password store"**.
- **QR code** that opens `http://10.42.0.1/`, the camera's phone page. It only works once the phone has joined the camera's Wi-Fi, so the caption says "Join Wi-Fi, scan", with the address printed underneath.
  - The QR uses error correction Q (25 %) and a 4-module quiet zone. The code is at least 12.7 mm (0.508 mm modules) on every size.
  - There is no Wi-Fi-join QR. A WPA network can't be joined from a QR code without putting the password in it.
- **Bluetooth** name of the hotspot toggle, if BLE is installed (`ble` column, default yes).
- **Power 5 V ⎓ 3 A USB-C**. This is the minimum for the Pi 5: with a 3 A supply it limits USB peripherals to 600 mA. The BOM's 27 W PSU gives 5.1 V 5 A.
- **Safe shutdown: press button through pin hole.** This is the paper-clip hole in the floor (`pwr_button = "pin"`).
- An orientation bar, which depends on the face the label goes on (`face` column; see *Where to stick it*):
  - `face=top` (lid top): **▼ LENS SIDE ▼ · DO NOT COVER VENTS**. Stick the label with the bar along the lens (front) edge. When the camera hangs lens-down over a tray, the bar is at the bottom and the text reads normally.
  - `face=back` (back wall): **LENS ON OPPOSITE FACE · DO NOT COVER VENTS** (or a shorter form if space is tight), with no arrows. Stick the label with the bar toward the floor (microSD) end.
- Optional, if they fit: **Experiment**, **Location**, **Lab** (keep it generic, e.g. "Plant Lab"; no personal names or phone numbers) and **Installed** date. The case label has room only for the fixed lines. The generator prints a warning listing any optional field it had to leave out.

All text is **≥ 6 pt**. The design is pure black and white, so it prints on thermal printers. `--color` adds a version with the green brand bar and the colour logo. In both versions the QR code and all text are black on white.

### No secrets on the label

The hotspot password and the BLE PIN **are never printed**. They belong in the lab password store (the quick start card's rule, `docs/quickstart/README.md`). Anyone who can read a label could otherwise join the camera's network or switch its hotspot.

- Any input column that looks like a secret (`password`, `pass`, `psk`, `pin`, `ble_pin`, `secret`, `token`, `key`, `wpa`, ...) is **ignored, with a warning**.
- If another field contains one of those values (e.g. a password pasted into `location`), that field is **left blank, with a warning**.

## Sizes

| Size (`--sizes`) | Label | Print on | Output |
|---|---|---|---|
| `case` | **58 × 31 mm** | A4 polyester/vinyl sheet, 3 × 7 per page, cut by hand along the cut marks | `sheet_case.pdf`, `sheet_case_p*.png` |
| `ql62` | **62 × 43 mm** | Brother QL, **62 mm continuous** tape (DK-22113 clear film, DK-22212 white film, or DK-22205 paper indoors) | `ql62.pdf` (one 62 × 43 mm page per label), `labels/*_ql62_696px.png` (696 dots = the QL's printable width at 300 dpi) |
| `a4-21` | **63.5 × 38.1 mm** | A4 die-cut, **21 per sheet** (3 × 7). Layout of **Avery L7160** (paper) and **Avery L7060** (heavy-duty polyester, laser), and HERMA 4677 (paper) | `sheet_a4-21.pdf`, `sheet_a4-21_p*.png` |

Every label is also written as `labels/<camera_id>_<size>[_color].svg` (vector, mm units) and `.png` (300 dpi). The A4 sheets carry a **100 mm calibration ruler**.

Name limits on the 58 mm case label: SSID ≤ 25 characters (so the default `Trellis-<camera_id>` needs a camera ID ≤ 17 characters), and Bluetooth name ≤ 24. The camera ID, SSID and Bluetooth name are **never truncated**: if one doesn't fit even at 6 pt, the generator stops with an error. Use a shorter name or a larger size.

**The case label size is a parameter:** `--case-size WxH` (mm) on the command line, or `make_labels.set_case_size(w, h)` from Python. The default is 58x31. The minimum is 45 × 24 mm; at about 52 × 28 the fixed lines still fit, but long SSIDs and the `zero2w` side bar may not. The A4 cutting grid adapts to the size. The text stays at 6 pt or more, so a smaller label drops optional lines first.

### Reserved label area (for case designers)

Any case style must keep the area below **flat, smooth and free of features**: no vents, texture, deboss/emboss, logo, screws or mount. The label is 58 × 31 mm. The reserved area adds ≥ 2 mm all round: **62 × 35 mm**.

**Classic Pi 5 case (`trellis_case.scad`), including `cable="fold"` with 150/200 mm cable, standard or Wide camera:**

| | |
|---|---|
| **Label face** | **Back wall of the lid** (outer face at x = 0, the face the Pi is mounted on, opposite the lens). It is **66 × 93.7 mm** (width × height) on every variant, because the fold cable only makes the case deeper (47.55 mm, 48.87 with Wide; stub 35.6). |
| **Reserved area** | **62 × 35 mm, centred across the width (y = 2…64), from z = 53.7 to z = 88.7 mm** (5 mm below the top edge). The label sits inside it: 58 × 31, z = 55.7…86.7, long side horizontal, lens/vents bar at the bottom (toward the floor). |
| **Why not the lid top** | The default `branding = "logo+text"`, `branding_face = "top"` debosses the Trellis badge (28 mm logo + wordmark) in the middle of the lid top. That leaves no 35 mm flat strip, even on the 47.55 mm fold case. |
| **Lid top instead** | If the case is printed with `branding_face = "side"` or `branding = "none"`, the lid top is the better face (no vents, readable from the side when hanging lens-down). Reserve **62 × 35 mm centred** on the lid top (47.55 × 66 fold, 35.6 × 66 stub). Set `face=top` in the CSV. |
| **Conflicts** | `mount_pos = "back"` puts the GoPro fingers on the back wall at half height (bolt at z ≈ 46.9; the Ø15 finger ends reach up to about z ≈ 54.4; the 45° gusset is below). The reserved area then has no margin: use the lid top (with side or no branding), or a `--case-size` that fits above the fingers. |

A new style (for example `style="bio"`) that keeps a different flat area should state its size and face here. Labels for it are made with `--case-size WxH`, with the label at least 2 mm smaller than the flat area on every side.

## Where to stick it

| Case | Face (default `face`) | Face size | Label | Orientation |
|---|---|---|---|---|
| **Pi 5** classic, any camera, stub or fold cable, passive or active (`case=pi5`, `pi5-wide`, `pi5-fold`) | **Back wall** (`back`), because the lid top carries the debossed badge by default | 66 × 93.7 mm | `case` 58 × 31 (also `a4-21` 63.5 × 38.1 or `ql62` 62 × 43*) | Long side horizontal, upper part of the wall (see *Reserved label area*), bar toward the floor |
| Pi 5 printed with `branding_face="side"` or `branding="none"` | **Lid top** (`top`) | 35.6 × 66 stub; 36.6 active; 36.9 Wide; 47.55 / 48.87 fold | `case` (fold: also `a4-21` / `ql62`*) | Long side across the width, **bar toward the front (lens) edge** |
| **HQ** camera (`hq/`, `case=hq`) | **Lid top** (`top`). The back carries the GoPro mount by default, and this case has no badge at the time of writing | 43.3 × 74.5 | `case`, `a4-21` or `ql62`* | Bar toward the front edge; stay ≥ 3 mm from the front edge (lid lip frame) |
| **Zero 2 W** (`zero2w/`, `case=zero2w`) | **Lid top** (`top`) | 84.6 × 36 (long side runs front to back) | `case`, rotated 90° | The bar moves to the left edge of the label. Stick it with the **bar toward the lens** |

\* `ql62` is 62 mm wide: on 66 mm faces it has only 2 mm to spare on each side, so centre it carefully.

The sizes come from the `.scad` files (default parameters, checked with an OpenSCAD echo on 2026-12-14; the fold-cable and branding options were still being worked on at the time). Leave **≥ 2 mm** between the label and every edge: labels lift first at the edges and on the 2 mm corner radius.

**Keep the label off:**
- the side walls (rain-shedding vent slots, the USB-C cutout; the badge goes on the GPIO-side wall with `branding_face="side"`);
- the floor (vents, microSD slot, power-button pin hole, LED hole, bottom GoPro fingers);
- the front face (lens window);
- the back wall if it carries GoPro fingers (`mount_pos="back"`; the HQ default);
- the **debossed Trellis badge**. A label stuck over a deboss traps water and peels;
- metallised (silver/foil) label stock: the Pi's Wi-Fi antenna is close to the case wall.

**Surface quality:** the lid prints top-down, so the lid top is the first layer and the flattest face. The back wall is a vertical wall, with fine layer lines; that's fine for film labels with permanent adhesive. On a **textured PEI sheet** the lid top comes out grainy and the label sticks less well. Use a smooth plate, or rub the face flat with fine (400–600) abrasive paper.

## Material for a humid grow room

| Use | Material |
|---|---|
| **Best** | Polyester (PET) or vinyl film labels with permanent acrylic adhesive, **laminated** or with a clear overlaminate: for example Brother **TZe** laminated tape (P-touch, up to 24 mm, so it only fits the camera ID and SSID, not this layout) or Brother **DK-22113** (62 mm clear film) / **DK-22212** (62 mm white film) on a QL. For A4: polyester laser sheets such as **Avery L7060** (63.5 × 38.1, 21/sheet), or a blank A4 polyester or vinyl sheet for the `case` layout. |
| Acceptable | Paper labels (Avery L7160, HERMA 4677, Brother DK-22205) **only under clear tape** that overlaps the paper by ≥ 3 mm all round, so the paper edge is sealed. Brother **DK** thermal paper fades with heat and light: use it indoors or behind a lid. |
| Avoid | Uncoated paper, inkjet prints on film without an overlaminate (the ink smears when wet), metallised labels. |

Laser toner on polyester is waterproof. Inkjet needs inkjet-specific film plus an overlaminate.

### Surface prep (PETG)

1. Let the print cool completely (and let any heat-set insert work finish first).
2. Wipe the face with **isopropyl alcohol** (70–99 %) on a lint-free cloth to remove skin oil and release agent. Let it dry.
3. Stick the label at room temperature, not in the cold grow room. Apply it from one edge to the other, pressing firmly with a squeegee or thumbnail to push out air.
4. Wait **24 h** before the camera goes into high humidity: acrylic adhesives reach full strength after about a day.

PETG is a medium-energy plastic, and permanent acrylic adhesives stick to it well. If labels still lift, round the label corners (die-cut labels already are) or add a strip of clear tape over the edges.

## Generating labels

Input: a CSV (or YAML list, or YAML `cameras:` list) with these columns. Only `camera_id` is required.

| Column | Meaning |
|---|---|
| `camera_id` | As set in **Settings → Camera ID** (`config.yaml`). |
| `hotspot_ssid` | The hotspot name. Empty means the device default `Trellis-<camera_id>` (`hotspot.sh`), with a warning. Check the real name with `sudo /opt/trellis-cam/hotspot.sh status`: changing the Camera ID later does **not** rename the hotspot. |
| `ble` | `yes`/`no`: is the Bluetooth toggle installed (default yes). |
| `ble_name` | Bluetooth name. Empty means the device default from `hostname` (`Trellis-<hostname>`, or the hostname itself if it starts with "trellis"; see `device/ble/ble_logic.py`). If `hostname` is empty too, the camera ID is used, with a warning. |
| `hostname` | Pi hostname, only used for the default BLE name. |
| `case` | `pi5` (default), `pi5-wide`, `pi5-fold`, `hq` or `zero2w`. Sets the default face and the side of the lens bar. |
| `face` | `top` or `back`. Empty: `back` for the classic Pi 5 (the lid top has the badge), `top` for HQ and Zero 2 W. |
| `experiment`, `location`, `owner`, `install_date` | Optional lines. `owner` = lab or group, not a person. |

```powershell
# from the repository root
.venv\Scripts\python hardware\label\make_labels.py hardware\label\cameras.example.csv -o labels_out
.venv\Scripts\python hardware\label\make_labels.py my_cams.csv -o labels_out --sizes case --color
.venv\Scripts\python hardware\label\make_labels.py my_cams.csv -o labels_out --sizes a4-21 --skip 5   # 5 labels already used on the sheet
```

Options: `--sizes case,ql62,a4-21`, `--color` (also write `*_color` versions), `--copies N` (labels per camera, e.g. 2 for a spare), `--skip N` (start at position N+1 on a partly used sheet), `--dpi` (PNG, default 300), `--pdf-dpi` (black-and-white PDFs, default 600).

Only numpy, Pillow and OpenCV are needed (plus PyYAML for YAML input). Fonts: Arial and Consolas on Windows, DejaVu or Liberation on Linux. The SVGs name Arial/Consolas with fallbacks and fix each text's width (`textLength`), so the layout holds with a substitute font.

How the PDFs are made: the black-and-white PDFs are 600 dpi 1-bit images (lossless CCITT G4, crisp on laser and thermal printers). The colour PDFs are 300 dpi. For a vector PDF, open a sheet SVG (`sheet_*_p1.svg`) in Edge or Chrome and print it to PDF at 100 %, or use Edge headless as in `docs/quickstart/README.md`.

The logo PNGs in `assets/` were rendered from the SVGs with Edge headless (1024 × 1024, `--screenshot`). Re-render them the same way if the logo changes.

## Printing

1. **Scale 100 % / "Actual size"**. Never "Fit to page" or "Shrink oversized pages": that scales the label by 3–6 % and the die-cut layout no longer lines up.
2. Print one sheet on **plain paper** first. Check the **100 mm ruler** at the bottom of the sheet with a real ruler (it must measure 100 mm ± 0.5), then hold the paper over a label sheet against the light to check the alignment.
3. Then print on the label stock. Laser: use the "Labels" or "Heavy paper" media type, so the fuser bonds the toner to the film.
4. **Brother QL (62 mm continuous):** in P-touch Editor or the Windows driver, choose 62 mm continuous tape, a label length of 43 mm, and print `ql62.pdf` at 100 %. With the `brother_ql` command-line tool, send `labels/<id>_ql62_696px.png` (already 696 dots wide, 1-bit).
5. Cut the `case` labels along the cut marks (a craft knife and steel rule, or a cutting plotter), then round the corners slightly.
6. Scan the QR code with a phone that has joined the camera's Wi-Fi. It should open the camera page.

## Doc conflict

`docs/USER_MANUAL.md` section 1 ("a label or note with the hotspot name and password, the Bluetooth PIN …"), the password row of its hotspot table ("See the label") and its Bluetooth section ("update the label on the camera"), and `docs/BUILD.md` (hotspot step: "Write the SSID and password down, for example on a label on the camera"; Bluetooth step: "Put the PIN on the camera's label") all say to put the password and PIN on the label. **This label deliberately doesn't**, following the quick start card's rule. Those passages should be changed to "the label shows the hotspot name; the password and PIN are in the lab password store".
