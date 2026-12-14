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


def case_grid(w: float, h: float, gutter: float = 5.0) -> Grid:
    """A4 grid with cut marks for a case label of w x h mm (any size, see set_case_size)."""
    cols = max(1, int((A4[0] - 20 + gutter) // (w + gutter)))
    rows = max(1, int((A4[1] - 22 - 25 + gutter) // (h + gutter)))
    return Grid(cols, rows, (A4[0] - (cols * w + (cols - 1) * gutter)) / 2, 22.0, w + gutter, h + gutter,
                f"Trellis Cam case labels {_f(w)} x {_f(h)} mm (lid top). Cut along the marks.")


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


def sheet_pages(cams, size, color=False, skip=0, copies=1) -> list[list]:
    spec, g = SPECS[size], GRIDS[size]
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
            lab = build_label(cam, spec, color, uid=f"p{len(pages)}s{i}")[0]
            lab.x, lab.y = x, y
            items.append(lab)
            if g.cut_marks:
                items += cut_marks(x, y, spec.w, spec.h)
        # header text + ruler in the margins
        items.append(Text(g.left, min(10.0, g.top - 3.5), g.title, 7, True))
        items.append(Text(g.left, min(10.0, g.top - 3.5) + 3.2,
                          "Print at 100 % / Actual size (not 'Fit to page'). The ruler below must measure 100 mm.",
                          6.5))
        ry = g.top + g.rows * g.pitch_y + 2.5
        ry = min(ry, A4[1] - 12.5)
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


def generate(cams, outdir, sizes=("case", "ql62", "a4-21"), color=False, dpi=300, pdf_dpi=600,
             skip=0, copies=1) -> dict:
    """Write per-label SVG/PNG and print sheets. Returns {kind: [paths]}."""
    outdir = Path(outdir)
    (outdir / "labels").mkdir(parents=True, exist_ok=True)
    variants = [False] + ([True] if color else [])
    written: dict = {"svg": [], "png": [], "pdf": [], "sheet_png": []}
    for col in variants:
        suf = "_color" if col else ""
        for size in sizes:
            spec = SPECS[size]
            for i, cam in enumerate(cams):
                items = build_label(cam, spec, col, uid=f"c{i}")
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
            if size in GRIDS:
                pages = sheet_pages(cams, size, col, skip, copies)
                imgs_hi = [render_png(p, *A4, pdf_dpi if not col else dpi) for p in pages]
                pdf = outdir / f"sheet_{size}{suf}.pdf"
                save_pdf(imgs_hi, pdf, pdf_dpi if not col else dpi, mono=not col)
                written["pdf"].append(pdf)
                for n, p in enumerate(pages, 1):
                    png = outdir / f"sheet_{size}{suf}_p{n}.png"
                    render_png(p, *A4, dpi).save(png, dpi=(dpi, dpi))
                    written["sheet_png"].append(png)
                    (outdir / f"sheet_{size}{suf}_p{n}.svg").write_text(to_svg(p, *A4, f"Trellis Cam {size} sheet"),
                                                                       encoding="utf-8")
            elif size == "ql62":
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
    ap.add_argument("--sizes", default="case,ql62,a4-21", help="comma list of: " + ", ".join(SPECS))
    ap.add_argument("--color", action="store_true", help="also write colour versions (*_color)")
    ap.add_argument("--dpi", type=int, default=300, help="PNG resolution (default 300)")
    ap.add_argument("--pdf-dpi", type=int, default=600, help="monochrome PDF resolution (default 600)")
    ap.add_argument("--skip", type=int, default=0, help="sheet positions already used (partly used sheets)")
    ap.add_argument("--copies", type=int, default=1, help="labels per camera")
    ap.add_argument("--case-size", default=None, metavar="WxH",
                    help="case label size in mm (default 58x31, the classic Pi 5 lid top)")
    a = ap.parse_args(argv)
    sizes = [s.strip() for s in a.sizes.split(",") if s.strip()]
    if a.case_size:
        m = re.fullmatch(r"\s*([\d.]+)\s*[xX*]\s*([\d.]+)\s*", a.case_size)
        if not m:
            ap.error("--case-size must look like 58x31")
        try:
            set_case_size(float(m.group(1)), float(m.group(2)))
        except LabelError as e:
            ap.error(str(e))
    bad = [s for s in sizes if s not in SPECS]
    if bad:
        ap.error(f"unknown size(s): {bad}")
    warnings.simplefilter("always", LabelWarning)
    try:
        cams = load_cameras(a.input)
        if not cams:
            ap.error("no cameras in input")
        w = generate(cams, a.out, sizes, a.color, a.dpi, a.pdf_dpi, a.skip, a.copies)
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
