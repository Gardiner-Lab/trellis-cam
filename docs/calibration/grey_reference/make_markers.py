"""Generate markers.svg / markers.html (A4, mono) and, with --pdf, markers.pdf via headless Edge.

    python docs/calibration/grey_reference/make_markers.py --pdf

Marker ids follow device/trellis_cam/refpatch.py: id = 10 * holder + 2 * insert_type + side.
"""

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(ROOT, "device"))

from trellis_cam import refpatch  # noqa: E402

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
TYPE_LABEL = {"card85": "85 x 55 card", "tile50": "50 x 50 tile", "card4x6": "4 x 6 in card",
              "ptfe_tab": "PTFE tab (white)", "mini109": "109 x 63.5 mini card"}


def marker_bits(mid):
    import cv2

    d = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    img = (cv2.aruco.generateImageMarker(d, mid, 6, borderBits=1) if hasattr(cv2.aruco, "generateImageMarker")
           else cv2.aruco.drawMarker(d, mid, 6, borderBits=1))
    return img > 127  # True = white


def sticker(x, y, mid, label1, label2):
    m = refpatch.MARKER_MM / 6.0
    s = refpatch.STICKER_MM
    q = (s - refpatch.MARKER_MM) / 2.0
    out = [f'<g transform="translate({x:.2f},{y:.2f})">',
           f'<rect x="0" y="0" width="{s}" height="{s}" fill="none" stroke="#000" stroke-width="0.15" '
           f'stroke-dasharray="1.2,1.2"/>']
    bits = marker_bits(mid)
    d = "".join(f"M{q + c * m:.3f},{q + r * m:.3f}h{m:.3f}v{m:.3f}h{-m:.3f}Z"
                for r in range(6) for c in range(6) if not bits[r, c])
    out.append(f'<path d="{d}" fill="#000" shape-rendering="crispEdges"/>')
    # small orientation tick in the quiet zone (top edge = towards the mount tongue)
    out.append(f'<path d="M{s / 2 - 1.5},{q - 3.2} L{s / 2 + 1.5},{q - 3.2} L{s / 2},{q - 1.7} Z" fill="#000"/>')
    out.append(f'<text x="{s / 2}" y="{s + 3.6}" font-size="3" text-anchor="middle">{label1}</text>')
    out.append(f'<text x="{s / 2}" y="{s + 7.0}" font-size="2.6" text-anchor="middle">{label2}</text>')
    out.append("</g>")
    return "\n".join(out)


def build_svg():
    W, H = 210, 297
    p = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{H}mm" viewBox="0 0 {W} {H}" '
         'font-family="Arial, Helvetica, sans-serif">',
         f'<rect width="{W}" height="{H}" fill="#fff"/>',
         '<text x="12" y="17" font-size="6" font-weight="bold">Trellis Cam: reference-holder markers</text>',
         '<text x="12" y="23.5" font-size="3.2">ArUco 4x4 (DICT_4X4_50), 30 mm black square, 40 mm sticker. '
         'Use one LEFT + RIGHT pair per holder; triangle = BACK (tongue).</text>',
         '<text x="12" y="28.5" font-size="3.3" font-weight="bold">PRINT AT 100 % / "Actual size" (no "Fit to page"). '
         'Then check the 100 mm ruler below.</text>',
         '<text x="12" y="33" font-size="3.0">Mono: any laser printer. Matte paper or matte label; in a humid room '
         'cover with matte tape or laminate. Cut on the dashed lines.</text>']
    order = []
    for name in ("card85", "ptfe_tab", "mini109", "tile50", "card4x6"):
        order.append((0, name))
    for name in ("card85", "ptfe_tab", "mini109"):
        order.append((1, name))
    x0, y0, pitch_x, pitch_y = 13.0, 38.0, 46.0, 49.0
    slot = 0
    for holder, name in order:
        t = refpatch.LAYOUTS[name]["type"]
        for side in (0, 1):
            mid = refpatch.IDS_PER_HOLDER * holder + 2 * t + side
            col, row = slot % 4, slot // 4
            p.append(sticker(x0 + col * pitch_x, y0 + row * pitch_y, mid,
                             f"{TYPE_LABEL[name]}: {'LEFT' if side == 0 else 'RIGHT'}",
                             f"id {mid} - holder {holder}"))
            slot += 1
    ry = y0 + 4 * pitch_y + 2.0  # ruler
    p.append(f'<g transform="translate(15,{ry:.1f})">')
    p.append('<rect x="0" y="0" width="100" height="4" fill="none" stroke="#000" stroke-width="0.25"/>')
    for i in range(10):
        if i % 2 == 0:
            p.append(f'<rect x="{i * 10}" y="0" width="10" height="4" fill="#000"/>')
    for i in range(101):
        h = 3.0 if i % 10 == 0 else (2.0 if i % 5 == 0 else 1.2)
        p.append(f'<line x1="{i}" y1="4" x2="{i}" y2="{4 + h}" stroke="#000" stroke-width="0.15"/>')
    for i in range(0, 101, 10):
        p.append(f'<text x="{i}" y="{11.5}" font-size="2.6" text-anchor="middle">{i}</text>')
    p.append('<text x="104" y="4" font-size="3.2" font-weight="bold">100 mm</text>')
    p.append('<text x="104" y="8.5" font-size="2.8">Measure it. If it is not 100 +-1 mm,</text>')
    p.append('<text x="104" y="11.8" font-size="2.8">reprint at 100 % (markers must be 30 mm).</text>')
    p.append("</g>")
    wy = ry + 17
    p.append(f'<g transform="translate(12,{wy:.1f})">')
    p.append('<rect x="0" y="0" width="186" height="38" fill="none" stroke="#000" stroke-width="0.8"/>')
    p.append('<rect x="4" y="4" width="46" height="30" fill="#808080"/>')
    p.append('<text x="27" y="20.5" font-size="3.2" text-anchor="middle" fill="#fff" font-weight="bold">PLACEHOLDER</text>')
    p.append('<text x="56" y="9" font-size="4.6" font-weight="bold">Do NOT use printed grey as the reference</text>')
    lines = ["This grey box is only a placeholder for testing the frame and the detector.",
             "Printed grey (toner or ink) is metameric: it looks neutral under daylight",
             "but NOT under red/blue grow LEDs, so white balance from it is wrong.",
             "In the holder use a commercial spectrally flat grey card, or a printed tab",
             "wrapped in 8+ layers of white PTFE thread-seal tape (see README.md)."]
    for i, t in enumerate(lines):
        p.append(f'<text x="56" y="{15 + i * 4.3:.1f}" font-size="3.1">{t}</text>')
    p.append("</g>")
    p.append("</svg>")
    return "\n".join(p)


HTML = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Trellis Cam reference-holder markers</title>
<style>@page { size: A4 portrait; margin: 0 } html, body { margin: 0; padding: 0 }
img { display: block; width: 210mm; height: 297mm }</style></head>
<body><img src="markers.svg" alt="ArUco markers, ruler and warning"></body></html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", action="store_true")
    ap.add_argument("--png", action="store_true", help="also a screenshot for checking")
    a = ap.parse_args()
    with open(os.path.join(HERE, "markers.svg"), "w", encoding="utf-8") as f:
        f.write(build_svg())
    with open(os.path.join(HERE, "markers.html"), "w", encoding="utf-8") as f:
        f.write(HTML)
    url = "file:///" + os.path.join(HERE, "markers.html").replace("\\", "/").replace(" ", "%20")
    if a.pdf:
        subprocess.run([EDGE, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                        f"--print-to-pdf={os.path.join(HERE, 'markers.pdf')}", url], check=True,
                       capture_output=True)
    if a.png:
        out = os.environ.get("MARKERS_PNG", os.path.join(HERE, "_markers_check.png"))
        subprocess.run([EDGE, "--headless", "--disable-gpu", f"--screenshot={out}",
                        "--window-size=794,1123", url], check=True, capture_output=True)
    print("ok")


if __name__ == "__main__":
    main()
