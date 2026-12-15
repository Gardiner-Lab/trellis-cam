#!/usr/bin/env python3
"""Trellis Cam identification labels.

Reads a CSV or YAML list of cameras and writes, per camera and label size, an
SVG (vector, mm units) and a PNG (300 dpi by default), plus print sheets as
multi-page PDF and per-page PNG with cut marks and a 1:1 calibration ruler.

    python make_labels.py cameras.example.csv -o out/
    python make_labels.py cameras.yaml -o out/ --color --sizes case,a4-21

Label sizes (see README.md):
    case    58 x 31 mm  lid-top face of every Trellis Cam case, printed on an
                        A4 sheet in a 3 x 7 grid with cut marks
    ql62    62 x 43 mm  Brother QL, 62 mm continuous tape (DK-22205 paper /
                        DK-22113 film); one PDF page per label + 696 px PNGs
    a4-21   63.5 x 38.1 mm  A4, 3 x 7 = 21 per sheet (Avery L7160 paper /
                        L7060 polyester, HERMA 4677 paper layout)

Bio-inspired case (--layout bio; no flat face for the case label):
    bio-strip       58 x 15 mm  lid top in front of the USB-A opening; ID, Wi-Fi
                    name, QR (0.45 mm modules, decodes at 203 dpi); A4 sheet + QL PNG
    bio-strip-back  10 x 58 mm  back between the mount roots, vertical text, no QR
    hang-tag        50 x 85 mm  full information, 5 mm cable-tie hole; A4 8-up
                    (landscape) and 2-up sheets for lamination

Secrets are never printed: columns that look like a password, PSK or PIN are
ignored with a warning, and a field whose value contains such a secret is
dropped. The hotspot password and Bluetooth PIN belong in the lab password
store (see docs/quickstart/README.md).

Needs only numpy, pillow and opencv (cv2.QRCodeEncoder); pyyaml for YAML input.
"""
from __future__ import annotations

import argparse
import csv
import html
import os
import re
import sys
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"

PHONE_URL = "http://10.42.0.1/"      # device/hotspot.sh: ipv4.method shared -> Pi is 10.42.0.1, web on port 80
POWER_TEXT = "5 V \u2393 3 A USB-C"  # U+2393 DIRECT CURRENT SYMBOL; drawn as a graphic (not in Arial)
PT = 25.4 / 72.0                     # mm per point
MIN_PT = 6.0

# Brand (genome-browser/static/trellis/trellis.css): --tt-green-dark / -ink, logo green and brown
GREEN_DARK = "#226633"
GREEN_INK = "#1a5229"
BLACK = "#000000"
WHITE = "#ffffff"

ALLOWED = {"camera_id", "hotspot_ssid", "location", "experiment", "owner",
           "install_date", "ble", "ble_name", "hostname", "case", "face"}
ALIASES = {"id": "camera_id", "camera": "camera_id", "ssid": "hotspot_ssid", "wifi": "hotspot_ssid",
           "wifi_ssid": "hotspot_ssid", "lab": "owner", "contact": "owner", "owner_contact": "owner",
           "date": "install_date", "installed": "install_date", "exp": "experiment",
           "location_experiment": "location", "bluetooth": "ble", "bluetooth_name": "ble_name"}
SECRET_RE = re.compile(r"(^|_)(pass|password|passwd|passphrase|pwd|psk|pin|secret|token|key|wpa)(_|$)")
CASES = {  # case variant -> side of the label that must face the lens (front) edge of the lid top
    "pi5": "bottom", "pi5-wide": "bottom", "pi5-fold": "bottom", "hq": "bottom", "zero2w": "left"}
# Face the label goes on. The classic Pi 5 case carries the debossed Trellis badge on the lid top by
# default (trellis_case.scad: branding_face = "top"), so its label goes on the flat back wall;
# set face=top if that case was printed with branding_face="side" or branding="none".
DEFAULT_FACE = {"pi5": "back", "pi5-wide": "back", "pi5-fold": "back", "hq": "top", "zero2w": "top"}


class LabelWarning(UserWarning):
    pass


def warn(msg: str) -> None:
    warnings.warn(msg, LabelWarning, stacklevel=2)


# ----------------------------------------------------------------------------
# Input
# ----------------------------------------------------------------------------

def _norm_key(k) -> str:
    k = re.sub(r"[^a-z0-9]+", "_", str(k).strip().lower()).strip("_")
    return ALIASES.get(k, k)


def default_ssid(camera_id: str) -> str:
    """Same rule as device/hotspot.sh default_ssid(): Trellis-<id>, safe chars, max 32 bytes."""
    return re.sub(r"[^A-Za-z0-9._-]", "-", "Trellis-" + camera_id)[:32]


def default_ble_name(hostname: str) -> str:
    """Same rule as device/ble/ble_logic.py default_name()."""
    host = hostname.split(".")[0]
    host = re.sub(r"[^A-Za-z0-9_-]", "", host) or "cam"
    if host.lower().startswith("trellis"):
        return host[:24]
    return ("Trellis-" + host)[:24]


def _truthy(v: str, default=True) -> bool:
    v = (v or "").strip().lower()
    if not v:
        return default
    return v in ("1", "y", "yes", "true", "on", "enabled")


def secret_values(rows) -> set:
    """Values of secret-looking columns anywhere in the input (to keep them out of other fields)."""
    out = set()
    for raw in rows:
        for k, v in raw.items():
            if k is not None and SECRET_RE.search(_norm_key(k)) and v is not None and len(str(v).strip()) >= 4:
                out.add(str(v).strip())
    return out


def clean_camera(raw: dict, row: int = 0, known_secrets=()) -> dict:
    """Normalise one input record. Secret-looking columns are dropped with a warning, and any
    field containing a secret value (from this row or `known_secrets`) is blanked."""
    rec, secrets = {}, list(known_secrets)
    for k, v in raw.items():
        if k is None:
            continue
        key = _norm_key(k)
        val = "" if v is None else str(v).strip()
        if SECRET_RE.search(key):
            warn(f"row {row}: column '{k}' looks like a secret and is ignored (never printed). "
                 "Keep passwords/PINs in the lab password store.")
            if len(val) >= 4:
                secrets.append(val)
            continue
        if key not in ALLOWED:
            warn(f"row {row}: unknown column '{k}' ignored")
            continue
        rec[key] = val
    for key in list(rec):
        if any(s in rec[key] for s in secrets):
            warn(f"row {row}: field '{key}' contains a secret value and is left blank")
            rec[key] = ""
    cid = rec.get("camera_id", "")
    if not cid:
        raise ValueError(f"row {row}: camera_id is required")
    if not rec.get("hotspot_ssid"):
        rec["hotspot_ssid"] = default_ssid(cid)
        warn(f"{cid}: no hotspot_ssid, using the default '{rec['hotspot_ssid']}'. "
             "Check with `sudo /opt/trellis-cam/hotspot.sh status` (changing the camera ID "
             "later does not rename the hotspot).")
    rec["ble"] = _truthy(rec.get("ble", ""), True)
    if rec["ble"] and not rec.get("ble_name"):
        host = rec.get("hostname") or cid
        rec["ble_name"] = default_ble_name(host)
        if not rec.get("hostname"):
            warn(f"{cid}: no ble_name/hostname, assuming hostname = camera_id -> '{rec['ble_name']}'")
    case = (rec.get("case") or "pi5").lower()
    if case not in CASES:
        warn(f"{cid}: unknown case '{case}', using pi5")
        case = "pi5"
    rec["case"] = case
    face = (rec.get("face") or DEFAULT_FACE[case]).lower()
    if face not in ("top", "back"):
        warn(f"{cid}: unknown face '{face}', using {DEFAULT_FACE[case]}")
        face = DEFAULT_FACE[case]
    if face == "back" and case in ("hq",):
        warn(f"{cid}: the HQ case has its GoPro mount on the back by default; check the back is free")
    rec["face"] = face
    for k in ("location", "experiment", "owner", "install_date", "ble_name", "hostname"):
        rec.setdefault(k, "")
    return rec


def load_cameras(path) -> list[dict]:
    path = Path(path)
    if path.suffix.lower() in (".yaml", ".yml"):
        import yaml
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
        if isinstance(data, dict):
            data = data.get("cameras", [])
        rows = [{k: ("" if v is None else str(v)) for k, v in d.items()} for d in data]
    else:
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = [r for r in csv.DictReader(f) if any((v or "").strip() for v in r.values())]
    secrets = secret_values(rows)
    return [clean_camera(r, i + 1, secrets) for i, r in enumerate(rows)]


# ----------------------------------------------------------------------------
# QR code (OpenCV encoder, error correction Q)
# ----------------------------------------------------------------------------

def qr_matrix(text: str) -> np.ndarray:
    """Boolean module matrix (True = dark), without quiet zone. ECC level Q (25 %)."""
    p = cv2_params()
    img = __import__("cv2").QRCodeEncoder.create(p).encode(text)
    dark = img < 128
    ys, xs = np.nonzero(dark)
    m = dark[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    assert m.shape[0] == m.shape[1] and (m.shape[0] - 17) % 4 == 0, m.shape
    return m


def cv2_params():
    import cv2
    p = cv2.QRCodeEncoder.Params()
    p.correction_level = cv2.QRCodeEncoder_CORRECT_LEVEL_Q
    return p


# ----------------------------------------------------------------------------
# Fonts / text measurement
# ----------------------------------------------------------------------------

FONT_FILES = {
    "sans": ["arial.ttf", "LiberationSans-Regular.ttf", "DejaVuSans.ttf", "Arial.ttf"],
    "sans-bold": ["arialbd.ttf", "LiberationSans-Bold.ttf", "DejaVuSans-Bold.ttf", "Arial Bold.ttf"],
    "mono": ["consola.ttf", "LiberationMono-Regular.ttf", "DejaVuSansMono.ttf"],
    "mono-bold": ["consolab.ttf", "LiberationMono-Bold.ttf", "DejaVuSansMono-Bold.ttf"],
}
FONT_DIRS = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts", Path("/usr/share/fonts/truetype/dejavu"),
             Path("/usr/share/fonts/truetype/liberation"), Path("/usr/share/fonts/TTF"),
             Path("/Library/Fonts"), Path("/System/Library/Fonts/Supplemental")]
SVG_FAMILY = {"sans": "Arial, Helvetica, 'Liberation Sans', sans-serif",
              "mono": "Consolas, 'DejaVu Sans Mono', 'Liberation Mono', monospace"}
_font_cache: dict = {}


def _font_path(style: str):
    for name in FONT_FILES[style]:
        for d in FONT_DIRS:
            p = d / name
            if p.exists():
                return str(p)
    return None


def font(style: str, px: float):
    key = (style, int(round(px)))
    if key not in _font_cache:
        p = _font_path(style)
        _font_cache[key] = (ImageFont.truetype(p, max(1, key[1])) if p
                            else ImageFont.load_default(max(1, key[1])))
    return _font_cache[key]


def style_of(bold: bool, mono: bool) -> str:
    return ("mono" if mono else "sans") + ("-bold" if bold else "")


def text_w(text: str, pt: float, bold=False, mono=False) -> float:
    """Width in mm."""
    f = font(style_of(bold, mono), 200)
    return f.getlength(text) / 200 * pt * PT


# ----------------------------------------------------------------------------
# Display list (mm coordinates, origin top-left)
# ----------------------------------------------------------------------------

@dataclass
class Rect:
    x: float; y: float; w: float; h: float
    fill: str | None = None; stroke: str | None = None; sw: float = 0.2; r: float = 0.0


@dataclass
class Line:
    x1: float; y1: float; x2: float; y2: float
    color: str = BLACK; sw: float = 0.2


@dataclass
class Poly:
    pts: list; fill: str = BLACK


@dataclass
class Text:
    x: float; y: float; text: str; pt: float
    bold: bool = False; mono: bool = False; anchor: str = "start"; color: str = BLACK
    rot: int = 0  # 0 or -90 (reads bottom-to-top), rotation about (x, y)

    @property
    def width(self):
        return text_w(self.text, self.pt, self.bold, self.mono)


@dataclass
class QR:
    x: float; y: float; module: float; matrix: np.ndarray; quiet: int = 4

    @property
    def size(self):  # including quiet zone
        return (self.matrix.shape[0] + 2 * self.quiet) * self.module


@dataclass
class Logo:
    x: float; y: float; size: float; color: bool = False


@dataclass
class Group:
    x: float; y: float; items: list; uid: str = "g"


# ----------------------------------------------------------------------------
# Label specs and layout
# ----------------------------------------------------------------------------

@dataclass
class Spec:
    name: str
    w: float
    h: float
    margin: float
    title_pt: float
    id_pt_max: float
    id_pt_min: float
    body_pt: float
    module: float        # QR module size, mm (quiet zone = 4 modules)
    bar_pt: float
    border: bool = True
    note: str = ""
    kind: str = "label"      # "label" (build_label), "strip" (build_strip) or "tag" (build_tag)
    vertical: bool = False   # strip only: long side vertical, text reads bottom-to-top


SPECS = {
    # 58 x 31: lid top of the Pi 5 case (35.6 x 66), with >= 2.3 mm all round
    "case": Spec("case", 58.0, 31.0, 1.5, 8.0, 13.0, 9.0, 6.0, 0.508, 6.0),
    # 62 mm continuous tape (printable 58.9 mm = 696 dots), 43 mm long
    "ql62": Spec("ql62", 62.0, 43.0, 2.0, 8.5, 14.0, 10.0, 6.0, 0.55, 6.5),
    # Avery L7160 / L7060, HERMA 4677 layout (63.5 x 38.1, 3 x 7 on A4)
    "a4-21": Spec("a4-21", 63.5, 38.1, 2.2, 8.5, 13.0, 10.0, 6.0, 0.55, 6.0),
}


class LabelError(ValueError):
    pass


def _fit(options, width, pt, bold=False, mono=False, min_pt=MIN_PT, exact=False):
    """Pick the first option that fits at pt; else shrink the shortest down to min_pt; else ellipsize.

    exact=True (camera ID, SSID, Bluetooth name): never truncate, raise LabelError instead."""
    for o in options:
        if text_w(o, pt, bold, mono) <= width:
            return o, pt
    o = min(options, key=len)
    p = pt
    while p > min_pt and text_w(o, p, bold, mono) > width:
        p = max(min_pt, p - 0.25)
    if text_w(o, p, bold, mono) <= width:
        return o, p
    if exact:
        raise LabelError(f"'{o}' is too long for this label even at {p:g} pt "
                         f"({text_w(o, p, bold, mono):.1f} > {width:.1f} mm). Use a shorter name or a larger label size.")
    while len(o) > 1 and text_w(o + "\u2026", p, bold, mono) > width:
        o = o[:-1]
    warn(f"text truncated to fit {width:.1f} mm: '{o}\u2026'")
    return o + "\u2026", p


def _runs(x, y, runs, pt, color, width):
    """Draw a line made of (text, bold, mono) runs; returns items. Shrinks/truncates the last run to fit."""
    items, cx = [], x
    for i, (t, b, m) in enumerate(runs):
        if t == "\u2393":  # DC symbol: solid bar over three dashes
            s = pt * PT
            w = 0.62 * s
            yb = y - 0.34 * s
            sw = max(0.12, 0.075 * s)
            items.append(Line(cx + 0.05 * s, yb - 0.17 * s, cx + 0.05 * s + w, yb - 0.17 * s, color, sw))
            d = w / 5
            for k in range(3):
                items.append(Line(cx + 0.05 * s + 2 * k * d, yb + 0.1 * s, cx + 0.05 * s + (2 * k + 1) * d,
                                  yb + 0.1 * s, color, sw))
            cx += w + 0.1 * s
            continue
        avail = x + width - cx
        if i == len(runs) - 1:
            t, p = _fit([t], avail, pt, b, m, exact=m)   # mono runs are names: never truncated
        else:
            p = pt
        tx = Text(cx, y, t, p, b, m, color=color)
        items.append(tx)
        cx += tx.width
    return items


def _power_runs():
    a, b = POWER_TEXT.split("\u2393")
    return [(a, False, False), ("\u2393", False, False), (b, False, False)]


def runs_width(runs, pt):
    w = 0
    for t, b, m in runs:
        w += 0.72 * pt * PT if t == "\u2393" else text_w(t, pt, b, m)
    return w


def build_label(cam: dict, spec: Spec, color: bool = False, uid: str = "l") -> list:
    """Display list for one label, in label-local mm."""
    W, H, m = spec.w, spec.h, spec.margin
    ink = BLACK
    accent = GREEN_INK if color else BLACK
    bar_fill = GREEN_DARK if color else BLACK
    items: list = []
    if spec.border:
        items.append(Rect(0.35, 0.35, W - 0.7, H - 0.7, None, "#9a9a9a" if color else BLACK, 0.15, 1.5))

    lens_side = CASES[cam["case"]] if cam.get("face", "top") == "top" else "none"
    bar_h = spec.bar_pt * PT * 1.55
    x0, y0, x1, y1 = m, m, W - m, H - m
    # ---- lens / vents bar --------------------------------------------------
    bar_text = "LENS SIDE  \u00b7  DO NOT COVER VENTS"
    if lens_side == "none":  # back wall: lens is on the opposite face, no arrows
        by = y1 - bar_h
        items.append(Rect(x0, by, x1 - x0, bar_h, bar_fill, None, 0, 0.6))
        t, p = _fit(["LENS ON OPPOSITE FACE  \u00b7  DO NOT COVER VENTS", "LENS ON FAR SIDE  \u00b7  KEEP VENTS CLEAR",
                     "DO NOT COVER VENTS"], x1 - x0 - 2, spec.bar_pt, True)
        items.append(Text((x0 + x1) / 2, by + bar_h / 2 + p * PT * 0.36, t, p, True, anchor="middle", color=WHITE))
        y1 = by - 0.6
    elif lens_side == "bottom":
        by = y1 - bar_h
        items.append(Rect(x0, by, x1 - x0, bar_h, bar_fill, None, 0, 0.6))
        s = bar_h * 0.55
        tw = text_w(bar_text, spec.bar_pt, True)
        cx = (x0 + x1) / 2
        base = by + bar_h / 2 + spec.bar_pt * PT * 0.36
        items.append(Text(cx, base, bar_text, spec.bar_pt, True, anchor="middle", color=WHITE))
        for tx in (cx - tw / 2 - s * 1.2, cx + tw / 2 + s * 1.2):
            for dx in (0,):
                items.append(Poly([(tx - s / 2 + dx, by + (bar_h - s * 0.85) / 2),
                                   (tx + s / 2 + dx, by + (bar_h - s * 0.85) / 2),
                                   (tx + dx, by + (bar_h + s * 0.85) / 2)], WHITE))
        y1 = by - 0.6
    else:  # left: vertical bar, text reads bottom-to-top, arrows point left
        items.append(Rect(x0, y0, bar_h, y1 - y0, bar_fill, None, 0, 0.6))
        s = bar_h * 0.55
        cy = (y0 + y1) / 2
        tw = text_w(bar_text, spec.bar_pt, True)
        if tw > (y1 - y0) - 4 * s:
            bar_text = "LENS SIDE"
            tw = text_w(bar_text, spec.bar_pt, True)
        base_x = x0 + bar_h / 2 + spec.bar_pt * PT * 0.36
        items.append(Text(base_x, cy, bar_text, spec.bar_pt, True, anchor="middle", color=WHITE, rot=-90))
        for ty in (cy - tw / 2 - s * 1.2, cy + tw / 2 + s * 1.2):
            items.append(Poly([(x0 + (bar_h + s * 0.85) / 2, ty - s / 2),
                               (x0 + (bar_h + s * 0.85) / 2, ty + s / 2),
                               (x0 + (bar_h - s * 0.85) / 2, ty)], WHITE))
        x0 = x0 + bar_h + 0.8

    # ---- QR (right column, top) ---------------------------------------------
    mat = qr_matrix(PHONE_URL)
    q = QR(0, 0, spec.module, mat)
    q.x = x1 - q.size + q.module * 1.5   # 1.5 modules of the quiet zone may sit in the white margin
    q.y = y0 - q.module * 1.5
    items.append(q)
    cap_pt = spec.body_pt
    cap_base = q.y + q.size - q.module * 1.2 + cap_pt * PT * 0.75
    qcx = q.x + q.size / 2
    cap_w = min(q.size - 2 * q.module, x1 - q.x)    # caption stays inside the QR box and the margin
    for opts, bold in ((["Join Wi-Fi, scan", "Join Wi-Fi first"], False), (["or open 10.42.0.1", "10.42.0.1"], True)):
        t, p = _fit(opts, cap_w, cap_pt, bold)
        cx = min(qcx, x1 - text_w(t, p, bold) / 2)
        items.append(Text(cx, cap_base, t, p, bold, anchor="middle", color=ink))
        cap_base += cap_pt * PT * 1.15
    cap_base -= cap_pt * PT * 1.15
    qr_bottom = cap_base + cap_pt * PT * 0.3
    col_r = q.x  # text stays out of the full 4-module quiet zone

    # ---- header: logo + name ----------------------------------------------
    t_pt = spec.title_pt
    lsize = t_pt * PT * 1.6
    items.append(Logo(x0, y0, lsize, color))
    base = y0 + lsize * 0.5 + t_pt * PT * 0.36
    items.append(Text(x0 + lsize + 0.8, base, "Trellis Cam", t_pt, True, color=accent))
    y = y0 + lsize + 0.3

    # ---- camera ID (large) --------------------------------------------------
    idw = col_r - x0
    try:
        cid, id_pt = _fit([cam["camera_id"]], idw, spec.id_pt_max, True, min_pt=MIN_PT, exact=True)
    except LabelError as e:
        raise LabelError(f"{cam['camera_id']} [{spec.name}]: camera ID {e}") from None
    if id_pt < spec.id_pt_min:
        warn(f"{cam['camera_id']} [{spec.name}]: long camera ID printed at {id_pt:g} pt "
             f"(target >= {spec.id_pt_min:g} pt); a shorter ID reads better")
    asc = id_pt * PT * 0.74
    y += asc + 0.25
    items.append(Text(x0, y, cid, id_pt, True, color=ink))
    y += id_pt * PT * 0.22 + 0.5

    # ---- body lines -----------------------------------------------------------
    pt = spec.body_pt
    lh = pt * PT * 1.2
    lines = [  # (runs-alternatives, required)
        ([[("Wi-Fi ", True, False), (cam["hotspot_ssid"], True, True)]], True),
        ([[("Password: see lab password store", False, False)],
          [("Password: lab password store", False, False)]], True),
    ]
    if cam["ble"] and cam.get("ble_name"):
        lines.append(([[("Bluetooth ", True, False), (cam["ble_name"], False, True)],
                       [("BT ", True, False), (cam["ble_name"], False, True)]], True))
    lines.append(([[("Power ", True, False)] + _power_runs()], True))
    lines.append(([[("Safe shutdown: ", True, False), ("press button through pin hole", False, False)],
                   [("Shutdown: ", True, False), ("press button in pin hole", False, False)],
                   [("Shutdown: ", True, False), ("pin-hole button", False, False)]], True))
    if cam["experiment"]:
        lines.append(([[("Experiment ", True, False), (cam["experiment"], False, False)]], False))
    if cam["location"]:
        lines.append(([[("Location ", True, False), (cam["location"], False, False)]], False))
    lab = [("Lab ", True, False), (cam["owner"], False, False)] if cam["owner"] else []
    inst = [("Installed ", True, False), (cam["install_date"], False, False)] if cam["install_date"] else []
    if lab and inst:
        lines.append(([lab + [("  ", False, False)] + inst, lab], False))
    elif lab or inst:
        lines.append(([lab or inst], False))
    dropped = []
    for alts, required in lines:
        base = y + pt * PT * 0.75
        right = col_r if base - pt * PT * 0.75 < qr_bottom else x1
        width = right - x0
        if base + pt * PT * 0.25 > y1 + 0.05:
            if required:
                warn(f"{cam['camera_id']} [{spec.name}]: no room for a required line")
            dropped.append(alts[0][0][0].strip())
            continue
        chosen = next((r for r in alts if runs_width(r, pt) <= width), alts[-1])
        try:
            items += _runs(x0, base, chosen, pt, ink, width)
        except LabelError as e:
            raise LabelError(f"{cam['camera_id']} [{spec.name}]: {e}") from None
        y += lh
    if dropped:
        warn(f"{cam['camera_id']} [{spec.name}]: no room for optional field(s) {', '.join(dropped)}")
    return [Group(0, 0, items, uid)]


# ----------------------------------------------------------------------------
# Bio-case strip label and hang tag
# ----------------------------------------------------------------------------

# Smallest QR module (mm) that a slim layout may use. Checked by rendering the phone-page QR
# (version 2, ECC Q, 25 modules + 4-module quiet zone) and decoding it with OpenCV's
# QRCodeDetector at 300 dpi and at 203 dpi (thermal printers) at every sub-dot offset:
# 0.40 to 0.508 mm decode, 0.33 to 0.36 mm fail at 203 dpi (README, "Bio case").
QR_MIN_MODULE = 0.42
QR_MAX_MODULE = 0.508


def fit_qr_module(space: float, n: int | None = None, quiet: int = 4,
                  lo: float = QR_MIN_MODULE, hi: float = QR_MAX_MODULE):
    """Largest QR module (0.005 mm steps, <= hi) whose code + quiet zone fits in `space` mm,
    or None if that is below `lo` (then the layout carries no QR)."""
    n = n if n is not None else qr_matrix(PHONE_URL).shape[0]
    mod = min(hi, int(space / (n + 2 * quiet) / 0.005 + 1e-9) * 0.005)
    return round(mod, 3) if mod >= lo - 1e-9 else None


def _asc(pt):
    return pt * PT * 0.74


def _desc(pt):
    return pt * PT * 0.22


def _to_vertical(items, L):
    """Map items laid out in a landscape frame (L long x S short) onto a portrait label S x L that
    reads bottom-to-top: (u, v) -> (v, L - u)."""
    out = []
    for it in items:
        if isinstance(it, Text):
            assert it.rot == 0
            out.append(Text(it.y, L - it.x, it.text, it.pt, it.bold, it.mono, it.anchor, it.color, rot=-90))
        elif isinstance(it, Rect):
            out.append(Rect(it.y, L - it.x - it.w, it.h, it.w, it.fill, it.stroke, it.sw, it.r))
        elif isinstance(it, Line):
            out.append(Line(it.y1, L - it.x1, it.y2, L - it.x2, it.color, it.sw))
        elif isinstance(it, Poly):
            out.append(Poly([(y, L - x) for x, y in it.pts], it.fill))
        elif isinstance(it, QR):
            out.append(QR(it.y, L - it.x - it.size, it.module, it.matrix, it.quiet))
        elif isinstance(it, Logo):
            out.append(Logo(it.y, L - it.x - it.size, it.size, it.color))
        else:
            raise TypeError(it)
    return out


def strip_qr_module(spec: Spec):
    """QR module for a strip spec, or None if the strip is too narrow for a QR that scans at 203 dpi."""
    S = min(spec.w, spec.h)
    return fit_qr_module(S)


def build_strip(cam: dict, spec: Spec, color: bool = False, uid: str = "s") -> list:
    """Slim on-case strip (bio case): camera ID + Wi-Fi name, and the phone-page QR if the strip is
    wide enough for one that still scans at 203 dpi. Optional lines (password note, URL hint) are
    added while they fit; everything else lives on the hang tag."""
    L, S = (spec.h, spec.w) if spec.vertical else (spec.w, spec.h)
    m = spec.margin
    ink = BLACK
    accent = GREEN_INK if color else BLACK
    items: list = []
    if spec.border:
        items.append(Rect(0.35, 0.35, L - 0.7, S - 0.7, None, "#9a9a9a" if color else BLACK, 0.15,
                          min(1.5, S / 6)))
    x0, y0, x1, y1 = m, m, L - m, S - m
    mod = strip_qr_module(spec)
    if mod:
        q = QR(0, 0, mod, qr_matrix(PHONE_URL))
        q.x, q.y = L - q.size, (S - q.size) / 2     # the quiet zone reaches the label edge, never beyond
        items.append(q)
        x1 = q.x                                     # text stays out of the quiet zone
    width = x1 - x0
    try:
        _, id_cap = _fit([cam["camera_id"]], width, spec.id_pt_max, True, min_pt=MIN_PT, exact=True)
    except LabelError as e:
        raise LabelError(f"{cam['camera_id']} [{spec.name}]: camera ID {e}") from None
    ssid = cam["hotspot_ssid"]
    wifi_alts = [[("Wi-Fi ", True, False), (ssid, True, True)], [(ssid, True, True)]]
    wifi_pt = spec.body_pt + 1.5
    while wifi_pt > MIN_PT and not any(runs_width(r, wifi_pt) <= width for r in wifi_alts):
        wifi_pt = max(MIN_PT, wifi_pt - 0.25)
    wifi = next((r for r in wifi_alts if runs_width(r, wifi_pt) <= width), None)
    if wifi is None:
        raise LabelError(f"{cam['camera_id']} [{spec.name}]: Wi-Fi name '{ssid}' does not fit "
                         f"{width:.1f} mm even at {MIN_PT:g} pt. Use a shorter name or a larger strip.")
    pt = spec.body_pt
    optional = [[[("Password: see lab password store", False, False)],
                 [("Password: lab password store", False, False)],
                 [("Password: lab store", False, False)]]]
    if mod:
        optional.append([[("Join Wi-Fi, scan or open ", False, False), ("10.42.0.1", True, False)],
                         [("Join Wi-Fi, scan · ", False, False), ("10.42.0.1", True, False)]])
    else:
        optional.append([[("On its Wi-Fi open ", False, False), ("http://10.42.0.1", True, False)],
                         [("Phone page ", False, False), ("10.42.0.1", True, False)]])
    optional = [[r for r in alts if runs_width(r, pt) <= width] for alts in optional]
    optional = [alts for alts in optional if alts]
    gap = 0.35

    def block_h(id_pt, k):
        h = _asc(id_pt) + _desc(id_pt) + gap + _asc(wifi_pt) + _desc(wifi_pt)
        return h + k * (gap + _asc(pt) + _desc(pt))

    avail = y1 - y0
    id_pt, k = None, 0
    for k in range(len(optional), -1, -1):     # keep as many optional lines as fit, ID >= id_pt_min
        p = id_cap
        while p > spec.id_pt_min and block_h(p, k) > avail:
            p = max(spec.id_pt_min, p - 0.25)
        if block_h(p, k) <= avail:
            id_pt = p
            break
    if id_pt is None:
        p = min(id_cap, spec.id_pt_min)
        while p > MIN_PT and block_h(p, 0) > avail:
            p = max(MIN_PT, p - 0.25)
        if block_h(p, 0) > avail:
            raise LabelError(f"{cam['camera_id']} [{spec.name}]: strip {_f(spec.w)} x {_f(spec.h)} mm is too "
                             "small for the camera ID and Wi-Fi name")
        id_pt, k = p, 0
    if id_pt < 9.0:
        warn(f"{cam['camera_id']} [{spec.name}]: camera ID printed at {id_pt:g} pt; "
             "a shorter ID or a larger strip reads better")
    # spread spare height between the lines (at most 0.8 mm per gap), centred vertically
    spare = avail - block_h(id_pt, k)
    g2 = gap + min(0.8, spare / (k + 2))
    y = y0 + (spare - (g2 - gap) * (k + 1)) / 2 + _asc(id_pt)
    # logo before the camera ID, when it still fits at full size (landscape strips only)
    lsize = _asc(id_pt) * 1.25
    id_w = text_w(cam["camera_id"], id_pt, True)
    logo = id_w + lsize + 0.7 <= width
    # a vertical strip has length to spare: centre the text block along it
    block_w = max([id_w + (lsize + 0.7 if logo else 0), runs_width(wifi, wifi_pt)]
                  + [runs_width(alts[0], pt) for alts in optional[:k]])
    bx = x0 + (max(0.0, width - block_w) / 2 if spec.vertical else 0.0)
    bw = width - (bx - x0)
    tx = bx
    if logo:
        items.append(Logo(bx, y - _asc(id_pt) - (lsize - _asc(id_pt)) / 2, lsize, color))
        tx = bx + lsize + 0.7
    items.append(Text(tx, y, cam["camera_id"], id_pt, True, color=accent if color else ink))
    y += _desc(id_pt) + g2 + _asc(wifi_pt)
    items += _runs(bx, y, wifi, wifi_pt, ink, bw)
    y += _desc(wifi_pt)
    for alts in optional[:k]:
        y += g2 + _asc(pt)
        items += _runs(bx, y, alts[0], pt, ink, bw)
        y += _desc(pt)
    if spec.vertical:
        items = _to_vertical(items, L)
    return [Group(0, 0, items, uid)]


def build_tag(cam: dict, spec: Spec, color: bool = False, uid: str = "t") -> list:
    """Hang tag (portrait, ~50 x 85 mm) with a cable-tie hole at the top: everything the case label
    carries, plus the setup-wizard hint, write-in lines and the handling notes."""
    W, H, m = spec.w, spec.h, spec.margin
    ink = BLACK
    accent = GREEN_INK if color else BLACK
    bar_fill = GREEN_DARK if color else BLACK
    items: list = []
    tag = cam["camera_id"]
    if spec.border:
        items.append(Rect(0.35, 0.35, W - 0.7, H - 0.7, None, "#9a9a9a" if color else BLACK, 0.15, 3.0))
    x0, x1 = m, W - m
    width = x1 - x0
    # ---- cable-tie hole: Ø5 punch mark, centred, with a Ø8 paper-cut ring -----
    hx, hy, hd = W / 2, TAG_HOLE_Y, TAG_HOLE_D
    items.append(Rect(hx - 4.0, hy - 4.0, 8.0, 8.0, None, "#9a9a9a" if color else BLACK, 0.12, 4.0))
    items.append(Rect(hx - hd / 2, hy - hd / 2, hd, hd, None, BLACK, 0.25, hd / 2))
    items.append(Line(hx - 1.0, hy, hx + 1.0, hy, BLACK, 0.12))
    items.append(Line(hx, hy - 1.0, hx, hy + 1.0, BLACK, 0.12))
    y = hy + 4.0 + 1.2
    # ---- header: logo + name --------------------------------------------------
    t_pt = spec.title_pt
    lsize = t_pt * PT * 1.6
    items.append(Logo(x0, y, lsize, color))
    items.append(Text(x0 + lsize + 0.8, y + lsize * 0.5 + t_pt * PT * 0.36, "Trellis Cam", t_pt, True, color=accent))
    y += lsize + 0.4
    # ---- camera ID ------------------------------------------------------------
    try:
        cid, id_pt = _fit([cam["camera_id"]], width, spec.id_pt_max, True, min_pt=MIN_PT, exact=True)
    except LabelError as e:
        raise LabelError(f"{tag} [{spec.name}]: camera ID {e}") from None
    y += _asc(id_pt) + 0.3
    items.append(Text(x0, y, cid, id_pt, True, color=ink))
    y += _desc(id_pt) + 0.6
    # ---- Wi-Fi + password note ---------------------------------------------------
    wpt = spec.body_pt + 1.5
    alts = [[("Wi-Fi ", True, False), (cam["hotspot_ssid"], True, True)], [(cam["hotspot_ssid"], True, True)]]
    chosen = next((r for r in alts if runs_width(r, wpt) <= width), alts[-1])
    y += _asc(wpt)
    try:
        items += _runs(x0, y, chosen, wpt, ink, width)
    except LabelError as e:
        raise LabelError(f"{tag} [{spec.name}]: {e}") from None
    y += _desc(wpt) + 0.9
    pt = spec.body_pt
    lh = pt * PT * 1.22
    t, p = _fit(["Password: see lab password store", "Password: lab password store"], width, pt + 0.5)
    y += _asc(p)
    items.append(Text(x0, y, t, p, False, color=ink))
    y += _desc(p) + 0.25
    # ---- QR + steps ------------------------------------------------------------------
    q = QR(0, 0, spec.module, qr_matrix(PHONE_URL))
    q.x = max(0.5, x0 - 3 * q.module)
    q.y = y                                     # white quiet-zone box starts below the text
    items.append(q)
    cx = q.x + q.size - 2.5 * q.module          # right column starts inside the quiet zone (>= 1.5 modules clear)
    cw = x1 - cx
    steps = [
        (["1  Join the Wi-Fi"], True),
        (["2  Scan, or open"], True),
        (["   10.42.0.1"], "mono"),
        (["First start:", "Setup:"], True),
        (["setup wizard at"], False),
        (["   10.42.0.1/setup", "10.42.0.1/setup"], "mono"),
    ]
    sy = q.y + 2.6 * q.module + _asc(pt)
    for opts, style in steps:
        mono = style == "mono"
        bold = style is True or mono
        o, sp = _fit(opts, cw, pt, bold, mono, exact=False)
        items.append(Text(cx, sy, o, sp, bold, mono, color=ink))
        sy += lh
    y = max(q.y + q.size - 2.0 * q.module, sy - lh + _desc(pt)) + 0.6
    # ---- fixed lines ------------------------------------------------------------------
    lines = []
    if cam["ble"] and cam.get("ble_name"):
        lines.append([[("Bluetooth ", True, False), (cam["ble_name"], False, True)],
                      [("BT ", True, False), (cam["ble_name"], False, True)]])
    lines.append([[("Power ", True, False)] + _power_runs()])
    lines.append([[("Safe shutdown: ", True, False), ("press button through pin hole", False, False)],
                  [("Shutdown: ", True, False), ("press button in pin hole", False, False)]])
    for alts in lines:
        y += _asc(pt)
        chosen = next((r for r in alts if runs_width(r, pt) <= width), alts[-1])
        try:
            items += _runs(x0, y, chosen, pt, ink, width)
        except LabelError as e:
            raise LabelError(f"{tag} [{spec.name}]: {e}") from None
        y += _desc(pt) + 0.55
    # ---- handling bar (bottom) -----------------------------------------------------------
    bar_lines = [
        (["DO NOT COVER VENTS", "KEEP VENTS CLEAR"], True),
        (["Shut down before unplugging", "Shut down first"], False),
        (["Mount: finger-tight + ¼ turn, no pliers", "Mount: finger-tight + ¼ turn"], False),
    ]
    bpt = spec.bar_pt
    bar_h = len(bar_lines) * bpt * PT * 1.2 + 1.4
    by = H - m - bar_h
    items.append(Rect(x0, by, width, bar_h, bar_fill, None, 0, 0.8))
    bb = by + 0.7 + _asc(bpt) + 0.15
    for opts, bold in bar_lines:
        o, p = _fit(opts, width - 2.0, bpt, bold)
        items.append(Text(W / 2, bb, o, p, bold, anchor="middle", color=WHITE))
        bb += bpt * PT * 1.2
    # ---- write-in lines (pre-filled from the CSV when given) ------------------------------
    fields = [("Experiment", cam.get("experiment", "")), ("Location", cam.get("location", "")),
              ("Lab", cam.get("owner", "")), ("Installed", cam.get("install_date", "")), ("Notes", "")]
    wpt_ = pt + 0.5
    top = y + 0.4
    for row in (4.3, 4.1, 3.9, 3.7):            # handwriting pitch: keep 4 rows (Lab + Installed shared) if possible
        rows_fit = int((by - 0.8 - top) // row)
        if rows_fit >= 4:
            break
    if rows_fit < 3:
        raise LabelError(f"{tag} [{spec.name}]: tag {_f(W)} x {_f(H)} mm is too short for the write-in lines")
    # Lab + Installed share a row when space is short
    if rows_fit < len(fields):
        fields = fields[:2] + [("Lab+Installed", "")] + fields[4:]
    extra = max(0, rows_fit - len(fields))
    fields += [("", "")] * min(extra, 1)        # one more blank Notes line if there is room
    yy = top
    for name, val in fields[:rows_fit]:
        base = yy + row - 0.9
        if name == "Lab+Installed":
            inst = cam.get("install_date", "")
            half = x1 - (text_w("Installed", wpt_, True) + 1.0 + max(16.0, text_w(inst, wpt_)))
            for (n2, v2, a, b) in (("Lab", cam.get("owner", ""), x0, half - 1.5),
                                   ("Installed", cam.get("install_date", ""), half, x1)):
                items += _write_in(a, b, base, n2, v2, wpt_, ink)
        else:
            items += _write_in(x0, x1, base, name, val, wpt_, ink)
        yy += row
    return [Group(0, 0, items, uid)]


def _write_in(xa, xb, base, name, val, pt, ink):
    out = []
    lx = xa
    if name:
        t = Text(xa, base, name, pt, True, color=ink)
        out.append(t)
        lx = xa + t.width + 1.0
    if val:
        o, p = _fit([val], xb - lx, pt, False)
        out.append(Text(lx, base, o, p, False, color=ink))
    else:
        out.append(Line(lx, base + 0.5, xb, base + 0.5, "#777777", 0.15))
    return out


def build_any(cam: dict, spec: Spec, color: bool = False, uid: str = "l") -> list:
    """Display list for any layout: case/ql62/a4-21 labels, bio strips, hang tags."""
    if spec.kind == "strip":
        return build_strip(cam, spec, color, uid)
    if spec.kind == "tag":
        return build_tag(cam, spec, color, uid)
    return build_label(cam, spec, color, uid)


# ----------------------------------------------------------------------------
# Renderers
# ----------------------------------------------------------------------------

_logo_svg_cache: dict = {}


def _logo_svg_inner(color: bool, uid: str) -> str:
    key = color
    if key not in _logo_svg_cache:
        src = (ASSETS / ("trellis-logo.svg" if color else "trellis-logo-mono.svg")).read_text(encoding="utf-8")
        inner = re.sub(r"^.*?<svg[^>]*>", "", src, count=1, flags=re.S)
        inner = re.sub(r"</svg>\s*$", "", inner)
        inner = re.sub(r"<title>.*?</title>", "", inner, flags=re.S)
        inner = re.sub(r"<!--.*?-->", "", inner, flags=re.S)
        _logo_svg_cache[key] = inner
    inner = _logo_svg_cache[key]
    inner = re.sub(r'id="([^"]+)"', lambda mo: f'id="{uid}-{mo.group(1)}"', inner)
    return re.sub(r"url\(#([^)]+)\)", lambda mo: f"url(#{uid}-{mo.group(1)})", inner)


def _f(v: float) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".")


def svg_items(items, ox=0.0, oy=0.0, out=None, uid="l"):
    out = [] if out is None else out
    for it in items:
        if isinstance(it, Group):
            svg_items(it.items, ox + it.x, oy + it.y, out, it.uid)
        elif isinstance(it, Rect):
            out.append(f'<rect x="{_f(ox + it.x)}" y="{_f(oy + it.y)}" width="{_f(it.w)}" height="{_f(it.h)}"'
                       + (f' rx="{_f(it.r)}"' if it.r else "")
                       + f' fill="{it.fill or "none"}"'
                       + (f' stroke="{it.stroke}" stroke-width="{_f(it.sw)}"' if it.stroke else "") + "/>")
        elif isinstance(it, Line):
            out.append(f'<line x1="{_f(ox + it.x1)}" y1="{_f(oy + it.y1)}" x2="{_f(ox + it.x2)}" '
                       f'y2="{_f(oy + it.y2)}" stroke="{it.color}" stroke-width="{_f(it.sw)}"/>')
        elif isinstance(it, Poly):
            pts = " ".join(f"{_f(ox + x)},{_f(oy + y)}" for x, y in it.pts)
            out.append(f'<polygon points="{pts}" fill="{it.fill}"/>')
        elif isinstance(it, Text):
            fam = SVG_FAMILY["mono" if it.mono else "sans"]
            x, y = ox + it.x, oy + it.y
            # SVG viewers collapse leading/trailing spaces: drop them and move x instead
            core = it.text.strip()
            if not core:
                continue
            if it.anchor == "start":
                x += text_w(it.text[:len(it.text) - len(it.text.lstrip())], it.pt, it.bold, it.mono)
            rot = f' transform="rotate({it.rot} {_f(ox + it.x)} {_f(y)})"' if it.rot else ""
            out.append(f'<text x="{_f(x)}" y="{_f(y)}" font-family="{fam}" font-size="{_f(it.pt * PT)}"'
                       f' font-weight="{"bold" if it.bold else "normal"}" text-anchor="{it.anchor}"'
                       f' fill="{it.color}" textLength="{_f(text_w(core, it.pt, it.bold, it.mono))}"'
                       f' lengthAdjust="spacingAndGlyphs" style="white-space:pre"{rot}>'
                       f"{html.escape(core, quote=False)}</text>")
        elif isinstance(it, QR):
            n = it.matrix.shape[0]
            x, y = ox + it.x + it.quiet * it.module, oy + it.y + it.quiet * it.module
            out.append(f'<rect x="{_f(ox + it.x)}" y="{_f(oy + it.y)}" width="{_f(it.size)}" '
                       f'height="{_f(it.size)}" fill="#fff"/>')
            d = []
            for r in range(n):
                c = 0
                while c < n:
                    if it.matrix[r, c]:
                        c0 = c
                        while c < n and it.matrix[r, c]:
                            c += 1
                        d.append(f"M{_f(x + c0 * it.module)} {_f(y + r * it.module)}h{_f((c - c0) * it.module)}"
                                 f"v{_f(it.module)}h{_f(-(c - c0) * it.module)}z")
                    else:
                        c += 1
            out.append(f'<path d="{"".join(d)}" fill="#000" shape-rendering="crispEdges"/>')
        elif isinstance(it, Logo):
            out.append(f'<svg x="{_f(ox + it.x)}" y="{_f(oy + it.y)}" width="{_f(it.size)}" height="{_f(it.size)}"'
                       f' viewBox="0 0 64 64">{_logo_svg_inner(it.color, uid)}</svg>')
    return out


def to_svg(items, w, h, title="Trellis Cam label") -> str:
    body = "\n".join(svg_items(items))
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" xml:space="preserve" width="{_f(w)}mm" height="{_f(h)}mm" '
            f'viewBox="0 0 {_f(w)} {_f(h)}">\n<title>{html.escape(title)}</title>\n'
            f'<rect width="100%" height="100%" fill="#fff"/>\n{body}\n</svg>\n')


_logo_png: dict = {}


def _hex(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def render_png(items, w, h, dpi=300) -> Image.Image:
    s = dpi / 25.4
    img = Image.new("RGB", (int(round(w * s)), int(round(h * s))), "white")
    _draw(img, items, 0.0, 0.0, s)
    return img


def _draw(img, items, ox, oy, s):
    dr = ImageDraw.Draw(img)
    P = lambda v: int(round(v * s))  # noqa: E731
    for it in items:
        if isinstance(it, Group):
            _draw(img, it.items, ox + it.x, oy + it.y, s)
            dr = ImageDraw.Draw(img)
        elif isinstance(it, Rect):
            box = [P(ox + it.x), P(oy + it.y), P(ox + it.x + it.w) - 1, P(oy + it.y + it.h) - 1]
            dr.rounded_rectangle(box, radius=P(it.r), fill=_hex(it.fill) if it.fill else None,
                                 outline=_hex(it.stroke) if it.stroke else None,
                                 width=max(1, P(it.sw)) if it.stroke else 0)
        elif isinstance(it, Line):
            dr.line([(P(ox + it.x1), P(oy + it.y1)), (P(ox + it.x2), P(oy + it.y2))],
                    fill=_hex(it.color), width=max(1, P(it.sw)))
        elif isinstance(it, Poly):
            dr.polygon([((ox + x) * s, (oy + y) * s) for x, y in it.pts], fill=_hex(it.fill))
        elif isinstance(it, Text):
            f = font(style_of(it.bold, it.mono), it.pt * PT * s)
            want = it.width * s
            anchor = {"start": "ls", "middle": "ms", "end": "rs"}[it.anchor]
            if it.rot == 0:
                dr.text(((ox + it.x) * s, (oy + it.y) * s), it.text, font=f, fill=_hex(it.color), anchor=anchor)
            else:
                tw = int(f.getlength(it.text)) + 4
                asc, desc = f.getmetrics()
                tmp = Image.new("L", (tw, asc + desc + 4), 0)
                ImageDraw.Draw(tmp).text((2, asc + 2), it.text, font=f, fill=255, anchor="ls")
                rot = tmp.rotate(90, expand=True)  # -90 deg in SVG (y-down) == CCW 90 here
                # baseline point (2, asc+2) maps to (asc+2, tw-2) after CCW rotation
                bx, by = asc + 2, tw - 2
                cx = (ox + it.x) * s
                cy = (oy + it.y) * s
                shift = {"start": 0, "middle": want / 2, "end": want}[it.anchor]
                pos = (int(round(cx - bx)), int(round(cy - by + shift)))
                img.paste(Image.new("RGB", rot.size, _hex(it.color)), pos, rot)
                dr = ImageDraw.Draw(img)
        elif isinstance(it, QR):
            n = it.matrix.shape[0]
            x0, y0 = ox + it.x + it.quiet * it.module, oy + it.y + it.quiet * it.module
            dr.rectangle([P(ox + it.x), P(oy + it.y), P(ox + it.x + it.size) - 1, P(oy + it.y + it.size) - 1],
                         fill=(255, 255, 255))
            for r, c in zip(*np.nonzero(it.matrix)):
                dr.rectangle([P(x0 + c * it.module), P(y0 + r * it.module),
                              P(x0 + (c + 1) * it.module) - 1, P(y0 + (r + 1) * it.module) - 1], fill=(0, 0, 0))
        elif isinstance(it, Logo):
            key = it.color
            if key not in _logo_png:
                _logo_png[key] = Image.open(ASSETS / ("logo-color.png" if it.color else "logo-mono.png")).convert("RGB")
            px = max(1, P(it.size))
            lg = _logo_png[key].resize((px, px), Image.LANCZOS)
            bx, by = P(ox + it.x), P(oy + it.y)
            region = img.crop((bx, by, bx + px, by + px))
            img.paste(ImageChops.multiply(region, lg), (bx, by))


# ----------------------------------------------------------------------------
# Sheets
# ----------------------------------------------------------------------------

A4 = (210.0, 297.0)


@dataclass
class Grid:
    cols: int
    rows: int
    left: float
    top: float
    pitch_x: float
    pitch_y: float
    title: str
    cut_marks: bool = True
    outlines: bool = False
    page: tuple = (210.0, 297.0)   # page size in mm (A4 portrait; the 8-up tag sheet is A4 landscape)
    head_y: float | None = None    # header baseline (default min(10, top - 3.5))
    ruler_y: float | None = None   # ruler position (default below the grid)


GRIDS = {
    # case labels: cut by hand/plotter from A4 polyester or vinyl sheets, 5 mm gutters
    # Avery L7160 (paper) / L7060 (polyester), HERMA 4677: 63.5 x 38.1, 3 x 7, pitch 66.04 x 38.1
    "a4-21": Grid(3, 7, 7.21, 15.15, 66.04, 38.1,
                  "Trellis Cam labels 63.5 x 38.1 mm, 21/sheet (Avery L7160 / L7060, HERMA 4677 layout).",
                  cut_marks=False),  # die-cut: the 2.5 mm column gap is too narrow for marks
}


def ruler(x, y, length=100.0, color=BLACK) -> list:
    items = [Line(x, y, x + length, y, color, 0.15)]
    for i in range(int(length) + 1):
        hgt = 4.0 if i % 10 == 0 else 2.5 if i % 5 == 0 else 1.5
        items.append(Line(x + i, y, x + i, y + hgt, color, 0.12))
        if i % 10 == 0:
            items.append(Text(x + i, y + 6.6, str(i // 10 * 10) if i else "0", 6, anchor="middle", color=color))
    items.append(Text(x + length + 2, y + 3.2, "mm", 6, color=color))
    return items


def cut_marks(x, y, w, h, gap=1.0, ln=3.0) -> list:
    out = []
    for cx, sx in ((x, -1), (x + w, 1)):
        for cy, sy in ((y, -1), (y + h, 1)):
            out.append(Line(cx + sx * gap, cy, cx + sx * (gap + ln), cy, BLACK, 0.12))
            out.append(Line(cx, cy + sy * gap, cx, cy + sy * (gap + ln), BLACK, 0.12))
    return out


def case_grid(w: float, h: float, gutter: float = 5.0, title: str | None = None) -> Grid:
    """A4 grid with cut marks for a case label of w x h mm (any size, see set_case_size)."""
    cols = max(1, int((A4[0] - 20 + gutter) // (w + gutter)))
    rows = max(1, int((A4[1] - 22 - 25 + gutter) // (h + gutter)))
    return Grid(cols, rows, (A4[0] - (cols * w + (cols - 1) * gutter)) / 2, 22.0, w + gutter, h + gutter,
                title or f"Trellis Cam case labels {_f(w)} x {_f(h)} mm (lid top). Cut along the marks.")


CASE_DEFAULT = (58.0, 31.0)   # classic Pi 5 case lid top 35.6 x 66 mm (fold200: 47.55 x 66)
CASE_MIN = (45.0, 24.0)       # below this the fixed lines no longer fit at 6 pt


def set_case_size(w: float, h: float) -> None:
    """Change the case label size (e.g. for another case style's label area). Typography is fixed
    (>= 6 pt); lines that no longer fit are dropped (optional) or reported (required)."""
    if w < CASE_MIN[0] or h < CASE_MIN[1]:
        raise LabelError(f"case label {w} x {h} mm is too small (minimum {CASE_MIN[0]:g} x {CASE_MIN[1]:g} mm)")
    sp = SPECS["case"]
    SPECS["case"] = Spec("case", float(w), float(h), sp.margin, sp.title_pt, sp.id_pt_max, sp.id_pt_min,
                         sp.body_pt, sp.module, sp.bar_pt)
    GRIDS["case"] = case_grid(float(w), float(h))


GRIDS["case"] = case_grid(*CASE_DEFAULT)


# ---- bio case: slim strips + hang tag ------------------------------------------------
# Exactly flat faces of the bio lid (W x H as you look at the face, no edge margin), from the case
# integration (hardware/case/README.md, "Label space on the prototype lid", usb_a_cutout = true).
BIO_FACES = {
    "lid-top": (63.8, 18.1),   # strip in front of the USB-A opening, long side across the case width
    "back": (13.4, 62.4),      # between the mount-pad roots, long side vertical (moves with mount_hole_h)
    "usb-side": (20.5, 1.3),   # vein texture: no label
    "gpio-side": (29.3, 7.2),  # beside the side logo badge: too small
}
FACE_MARGIN = 1.5              # minimum gap between a label edge and the edge of its flat face


def label_for_face(face_w: float, face_h: float, margin: float = FACE_MARGIN, step: float = 0.5):
    """Largest label (step-mm grid) that leaves `margin` mm of flat face on every side."""
    f = lambda v: int((v - 2 * margin) / step + 1e-9) * step  # noqa: E731
    return f(face_w), f(face_h)


STRIP_DEFAULT = (58.0, 15.0)        # lid top 63.8 x 18.1 -> 2.9 / 1.55 mm margins; 58 fits Brother QL 62 mm tape
BACK_STRIP_DEFAULT = (10.0, 58.0)   # back 13.4 x 62.4 -> 1.7 / 2.2 mm margins (no room for a QR)
TAG_DEFAULT = (50.0, 85.0)
TAG_HOLE_D = 5.0                    # cable-tie hole, mm
TAG_HOLE_Y = 6.0                    # hole centre below the tag's top edge, mm
STRIP_MIN = (30.0, 7.0)             # short side >= 7 mm: camera ID + Wi-Fi name at >= 6 pt
TAG_MIN = (45.0, 80.0)              # below 80 mm the write-in lines no longer fit

LAYOUTS = {}                        # bio strips + hang tag (kept out of SPECS: the classic sizes stay as they are)


def _strip_spec(name, w, h):
    vertical = h > w
    S = min(w, h)
    return Spec(name, float(w), float(h), 0.8 if S < 12 else 1.0, 0.0,
                13.0 if S >= 12 else 10.5, 10.0 if S >= 12 else 8.5, 6.0, 0.0, 0.0,
                kind="strip", vertical=vertical)


def set_strip_size(w: float, h: float, name: str = "bio-strip") -> None:
    """Change a strip size in mm (W x H as stuck on the face; H > W makes it vertical).
    Use label_for_face() to derive it from a measured flat face."""
    w, h = float(w), float(h)
    if min(w, h) < STRIP_MIN[1] or max(w, h) < STRIP_MIN[0]:
        raise LabelError(f"strip {_f(w)} x {_f(h)} mm is too small (minimum {_f(STRIP_MIN[0])} x {_f(STRIP_MIN[1])} mm)")
    LAYOUTS[name] = _strip_spec(name, w, h)
    title = (f"Trellis Cam bio-case strip {_f(w)} x {_f(h)} mm "
             f"({'back, between the mount roots' if h > w else 'lid top, in front of the USB opening'}). "
             "Cut along the marks.")
    GRIDS[name] = case_grid(w, h, title=title)


def set_tag_size(w: float, h: float) -> None:
    """Change the hang-tag size in mm (portrait). Minimum 45 x 80."""
    w, h = float(w), float(h)
    if w < TAG_MIN[0] or h < TAG_MIN[1]:
        raise LabelError(f"hang tag {_f(w)} x {_f(h)} mm is too small (minimum {_f(TAG_MIN[0])} x {_f(TAG_MIN[1])} mm)")
    LAYOUTS["hang-tag"] = Spec("hang-tag", w, h, 3.0, 9.0, 16.0, 10.0, 6.0, 0.6, 6.0, kind="tag")
    # 8-up: A4 landscape, 4 x 2, 6 mm gutters (3 mm sealed laminate border per tag when cut in the middle)
    gut, top = 6.0, 17.0
    cols = max(1, min(4, int((297.0 - 20 + gut) // (w + gut))))       # 8-up = 4 x 2 at the default size
    rows = max(1, min(2, int((210.0 - top - 16 + gut) // (h + gut))))
    GRIDS["hang-tag-8up"] = Grid(cols, rows, (297.0 - (cols * w + (cols - 1) * gut)) / 2, top, w + gut, h + gut,
                                 f"Trellis Cam hang tags {_f(w)} x {_f(h)} mm, {cols * rows}-up. Cut on the marks, "
                                 "laminate, cut 3 mm outside the tag, punch the hole.",
                                 page=(297.0, 210.0), head_y=8.0,
                                 ruler_y=min(210.0 - 11.0, top + rows * (h + gut) - gut + 5.5))
    # 2-up: A4 portrait, two tags side by side (one camera + a spare, or two cameras)
    gut2 = 10.0
    GRIDS["hang-tag-2up"] = Grid(2, 1, (210.0 - (2 * w + gut2)) / 2, 22.0, w + gut2, h + gut2,
                                 f"Trellis Cam hang tags {_f(w)} x {_f(h)} mm, 2-up. Cut on the marks, "
                                 "laminate, punch the hole.")


set_strip_size(*STRIP_DEFAULT, name="bio-strip")
set_strip_size(*BACK_STRIP_DEFAULT, name="bio-strip-back")
set_tag_size(*TAG_DEFAULT)

# Sheets written per layout (layouts not listed use GRIDS[size] if there is one)
SHEETS = {"hang-tag": ["hang-tag-8up", "hang-tag-2up"]}

# --layout presets -> sizes
LAYOUT_PRESETS = {
    "classic": ["case", "ql62", "a4-21"],
    "bio": ["bio-strip", "hang-tag"],
    "bio-strip": ["bio-strip"],
    "bio-strip-back": ["bio-strip-back"],
    "hang-tag": ["hang-tag"],
    "all": ["case", "ql62", "a4-21", "bio-strip", "bio-strip-back", "hang-tag"],
}


def spec_of(size: str) -> Spec:
    if size in SPECS:
        return SPECS[size]
    if size in LAYOUTS:
        return LAYOUTS[size]
    raise KeyError(size)


def sheet_pages(cams, size, color=False, skip=0, copies=1, grid: str | None = None) -> list[list]:
    """Print-sheet pages for one label size. `grid` picks a sheet other than GRIDS[size]
    (e.g. "hang-tag-2up" for size "hang-tag")."""
    spec, g = spec_of(size), GRIDS[grid or size]
    pw, ph = g.page
    per = g.cols * g.rows
    seq = [c for c in cams for _ in range(copies)]
    slots = [None] * skip + seq
    pages = []
    for p0 in range(0, len(slots), per):
        items = []
        for i, cam in enumerate(slots[p0:p0 + per]):
            if cam is None:
                continue
            r, c = divmod(i, g.cols)
            x, y = g.left + c * g.pitch_x, g.top + r * g.pitch_y
            lab = build_any(cam, spec, color, uid=f"p{len(pages)}s{i}")[0]
            lab.x, lab.y = x, y
            items.append(lab)
            if g.cut_marks:
                items += cut_marks(x, y, spec.w, spec.h)
        # header text + ruler in the margins
        hx = min(g.left, 15.0)
        hy = g.head_y if g.head_y is not None else min(10.0, g.top - 3.5)
        items.append(Text(hx, hy, g.title, 7, True))
        items.append(Text(hx, hy + 3.2,
                          "Print at 100 % / Actual size (not 'Fit to page'). The ruler below must measure 100 mm.",
                          6.5))
        ry = g.top + g.rows * g.pitch_y + 2.5
        ry = min(ry, ph - 12.5) if g.ruler_y is None else g.ruler_y
        items += ruler(55, ry)
        items.append(Text(20, ry + 3.2, "1:1 check", 6.5, True))
        pages.append(items)
    return pages


def save_pdf(images, path, dpi, mono):
    imgs = [im.convert("1", dither=Image.Dither.NONE) if mono else im for im in images]
    kw = {} if mono else {"quality": 95}
    imgs[0].save(path, "PDF", resolution=dpi, save_all=True, append_images=imgs[1:], **kw)


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------

def safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s) or "camera"


QL_DOTS = 696          # Brother QL, 62 mm tape: printable dots across at 300 dpi (58.93 mm)
QL_MIN_LEN = 12.7      # shortest label the QL cuts on continuous tape, mm


def generate(cams, outdir, sizes=("case", "ql62", "a4-21"), color=False, dpi=300, pdf_dpi=600,
             skip=0, copies=1, tag_sheets=("hang-tag-8up", "hang-tag-2up")) -> dict:
    """Write per-label SVG/PNG and print sheets. Returns {kind: [paths]}."""
    outdir = Path(outdir)
    (outdir / "labels").mkdir(parents=True, exist_ok=True)
    variants = [False] + ([True] if color else [])
    written: dict = {"svg": [], "png": [], "pdf": [], "sheet_png": []}
    for col in variants:
        suf = "_color" if col else ""
        for size in sizes:
            spec = spec_of(size)
            for i, cam in enumerate(cams):
                items = build_any(cam, spec, col, uid=f"c{i}")
                base = outdir / "labels" / f"{safe_name(cam['camera_id'])}_{size}{suf}"
                base.with_suffix(".svg").write_text(to_svg(items, spec.w, spec.h,
                                                           f"Trellis Cam {cam['camera_id']}"), encoding="utf-8")
                im = render_png(items, spec.w, spec.h, dpi)
                im.save(base.with_suffix(".png"), dpi=(dpi, dpi))
                written["svg"].append(base.with_suffix(".svg"))
                written["png"].append(base.with_suffix(".png"))
                if size == "ql62" and not col:
                    # Brother QL 62 mm: 696 printable dots across at 300 dpi, centred on the tape
                    ql = render_png(items, spec.w, spec.h, 300)
                    l = (ql.width - 696) // 2
                    ql.crop((l, 0, l + 696, ql.height)).convert("1", dither=Image.Dither.NONE).save(
                        outdir / "labels" / f"{safe_name(cam['camera_id'])}_ql62_696px.png", dpi=(300, 300))
                if (spec.kind == "strip" and not col and not spec.vertical
                        and spec.w <= QL_DOTS / 300 * 25.4 and spec.h >= QL_MIN_LEN):
                    # strip across Brother QL 62 mm tape: 696-dot wide 1-bit PNG, strip centred
                    strip = render_png(items, spec.w, spec.h, 300).convert("1", dither=Image.Dither.NONE)
                    tape = Image.new("1", (QL_DOTS, strip.height), 1)
                    tape.paste(strip, ((QL_DOTS - strip.width) // 2, 0))
                    p = outdir / "labels" / f"{safe_name(cam['camera_id'])}_{size}_ql62_696px.png"
                    tape.save(p, dpi=(300, 300))
                    written["png"].append(p)
            keys = SHEETS.get(size, [size] if size in GRIDS else [])
            if size == "hang-tag":
                keys = [k for k in keys if k in tag_sheets]
            for key in keys:
                page = GRIDS[key].page
                pages = sheet_pages(cams, size, col, skip, copies, grid=key)
                imgs_hi = [render_png(p, *page, pdf_dpi if not col else dpi) for p in pages]
                pdf = outdir / f"sheet_{key}{suf}.pdf"
                save_pdf(imgs_hi, pdf, pdf_dpi if not col else dpi, mono=not col)
                written["pdf"].append(pdf)
                for n, p in enumerate(pages, 1):
                    png = outdir / f"sheet_{key}{suf}_p{n}.png"
                    render_png(p, *page, dpi).save(png, dpi=(dpi, dpi))
                    written["sheet_png"].append(png)
                    (outdir / f"sheet_{key}{suf}_p{n}.svg").write_text(to_svg(p, *page, f"Trellis Cam {key} sheet"),
                                                                      encoding="utf-8")
            if size == "ql62":
                spec = SPECS[size]
                imgs = [render_png(build_label(c, spec, col), spec.w, spec.h, pdf_dpi if not col else dpi)
                        for c in cams for _ in range(copies)]
                pdf = outdir / f"ql62{suf}.pdf"
                save_pdf(imgs, pdf, pdf_dpi if not col else dpi, mono=not col)
                written["pdf"].append(pdf)
    return written


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", help="cameras CSV or YAML (see cameras.example.csv)")
    ap.add_argument("-o", "--out", default="labels_out", help="output folder")
    ap.add_argument("--sizes", default=None,
                    help="comma list of: " + ", ".join(list(SPECS) + list(LAYOUTS)) + " (default case,ql62,a4-21)")
    ap.add_argument("--layout", default=None,
                    help="preset(s), comma list: " + ", ".join(f"{k} ({'+'.join(v)})" for k, v in LAYOUT_PRESETS.items())
                    + ". bio = slim strip + hang tag for the bio-inspired case. Combines with --sizes.")
    ap.add_argument("--color", action="store_true", help="also write colour versions (*_color)")
    ap.add_argument("--dpi", type=int, default=300, help="PNG resolution (default 300)")
    ap.add_argument("--pdf-dpi", type=int, default=600, help="monochrome PDF resolution (default 600)")
    ap.add_argument("--skip", type=int, default=0, help="sheet positions already used (partly used sheets)")
    ap.add_argument("--copies", type=int, default=1, help="labels per camera")
    ap.add_argument("--case-size", default=None, metavar="WxH",
                    help="case label size in mm (default 58x31, the classic Pi 5 lid top)")
    ap.add_argument("--strip-size", default=None, metavar="WxH",
                    help="bio-strip size in mm (default 58x15, bio lid top)")
    ap.add_argument("--back-strip-size", default=None, metavar="WxH",
                    help="bio-strip-back size in mm (default 10x58, bio back between the mount roots)")
    ap.add_argument("--tag-size", default=None, metavar="WxH", help="hang-tag size in mm (default 50x85)")
    ap.add_argument("--tag-sheets", default="8,2", help="hang-tag A4 sheets to write: 8 (8-up), 2 (2-up) or 8,2")
    a = ap.parse_args(argv)
    sizes = []
    if a.layout:
        for name in (s.strip() for s in a.layout.split(",") if s.strip()):
            if name not in LAYOUT_PRESETS:
                ap.error(f"unknown layout '{name}' (choose from {', '.join(LAYOUT_PRESETS)})")
            sizes += LAYOUT_PRESETS[name]
    if a.sizes is not None or not a.layout:
        sizes += [s.strip() for s in (a.sizes or "case,ql62,a4-21").split(",") if s.strip()]
    sizes = list(dict.fromkeys(sizes))

    def wxh(opt, val):
        m = re.fullmatch(r"\s*([\d.]+)\s*[xX*]\s*([\d.]+)\s*", val)
        if not m:
            ap.error(f"{opt} must look like WxH in mm, e.g. 58x31")
        return float(m.group(1)), float(m.group(2))

    try:
        if a.case_size:
            set_case_size(*wxh("--case-size", a.case_size))
        if a.strip_size:
            set_strip_size(*wxh("--strip-size", a.strip_size), name="bio-strip")
        if a.back_strip_size:
            set_strip_size(*wxh("--back-strip-size", a.back_strip_size), name="bio-strip-back")
        if a.tag_size:
            set_tag_size(*wxh("--tag-size", a.tag_size))
    except LabelError as e:
        ap.error(str(e))
    tag_sheets = []
    for t in (s.strip() for s in a.tag_sheets.split(",") if s.strip()):
        if t not in ("8", "2"):
            ap.error("--tag-sheets takes 8, 2 or 8,2")
        tag_sheets.append(f"hang-tag-{t}up")
    bad = [s for s in sizes if s not in SPECS and s not in LAYOUTS]
    if bad:
        ap.error(f"unknown size(s): {bad}")
    warnings.simplefilter("always", LabelWarning)
    try:
        cams = load_cameras(a.input)
        if not cams:
            ap.error("no cameras in input")
        w = generate(cams, a.out, sizes, a.color, a.dpi, a.pdf_dpi, a.skip, a.copies, tag_sheets)
    except (LabelError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    for k, v in w.items():
        for p in v:
            print(f"{k:9s} {p}")
    return 0


if __name__ == "__main__":
    warnings.formatwarning = lambda msg, *x, **k: f"warning: {msg}\n"
    sys.exit(main())
