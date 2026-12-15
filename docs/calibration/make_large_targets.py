"""Generate the bigger calibration targets for a camera mounted high above the tray.

    python docs/calibration/make_large_targets.py

Writes, next to this script:

* ``checkerboard_9x6_35mm_A3.svg`` and ``checkerboard_9x6_50mm_A2.svg``: the same 10 x 7 squares
  (9 x 6 inner corners) as ``checkerboard_9x6_25mm_A4.svg``, with bigger squares.
* ``scale_bar_300mm_A3.svg`` and ``scale_bar_420mm_A2.svg``: one scale marker, the 120 mm A4
  design (``scale_bars_120mm_A4.svg``) enlarged 2.5x / 3.5x: blocks, the solid square and their
  spacing all grow together, so the desktop detector (``trellis_calib.scale``) finds it unchanged.
  Enter the **measured** bar length (about 300 / 420 mm) in the calibration wizard.

See TARGETS.md and docs/research/MOUNTING_DISTANCE.md for which size to use at which height.
"""

import os

HERE = os.path.dirname(os.path.abspath(__file__))
PAPER = {"A3": (420, 297), "A2": (594, 420)}  # landscape, mm


def checkerboard(square: float, paper: str) -> str:
    W, H = PAPER[paper]
    nx, ny = 10, 7
    x0, y0 = (W - nx * square) / 2, (H - ny * square) / 2
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{H}mm" viewBox="0 0 {W} {H}">',
           f"<title>Trellis lens-calibration checkerboard: 10 x 7 squares (9 x 6 inner corners), {square:g} mm "
           f"squares, {paper} landscape</title>",
           f'<rect width="{W}" height="{H}" fill="#fff"/>', '<g fill="#000">']
    for j in range(ny):
        for i in range(nx):
            if (i + j) % 2 == 0:
                out.append(f'<rect x="{x0 + i * square:g}" y="{y0 + j * square:g}" width="{square:g}" height="{square:g}"/>')
    out.append("</g>")
    fs = max(3.0, square / 8)
    out.append(f'<text x="{x0:g}" y="{y0 + ny * square + 1.6 * fs:g}" font-family="Arial, sans-serif" font-size="{fs:g}">'
               f"9 x 6 inner corners, nominal {square:g} mm squares (10 squares = {10 * square:g} mm). Print at 100 % / "
               "actual size; measure and enter the real square size.</text>")
    out.append("</svg>")
    return "\n".join(out) + "\n"


def scale_bar(k: float, paper: str) -> str:
    """One scale marker of the A4 design (158 x 56 mm cut-out, 120 mm bar) enlarged by ``k``."""
    W, H = PAPER[paper]
    ox, oy = (W - 158 * k) / 2 - 26 * k, (H - 56 * k) / 2 - 16 * k  # design origin of the cut-out at (26, 16)

    def X(v):
        return f"{ox + v * k:.2f}"

    def Y(v):
        return f"{oy + v * k:.2f}"

    sw = f"{0.15 * k:.3f}"
    bar = round(120 * k)
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{H}mm" viewBox="0 0 {W} {H}">',
           f"<title>Trellis scale marker: {bar} mm scale bar ({k:g} x the 120 mm design) with a "
           f"{20 * k:g} mm square, {paper} landscape</title>",
           f'<rect width="{W}" height="{H}" fill="#fff"/>',
           f'<rect x="{X(26)}" y="{Y(16)}" width="{158 * k:.2f}" height="{56 * k:.2f}" fill="none" stroke="#bbb" '
           f'stroke-width="{0.3 * k:.2f}" stroke-dasharray="{2 * k:.1f},{2 * k:.1f}"/>']
    for b in range(12):
        fill = "#000" if b % 2 == 0 else "#fff"
        out.append(f'<rect x="{X(30 + 10 * b)}" y="{Y(20)}" width="{10 * k:.2f}" height="{8 * k:.2f}" fill="{fill}" '
                   f'stroke="#000" stroke-width="{sw}"/>')
    for mm in range(0, 121):
        length = 4 if mm % 10 == 0 else (2.5 if mm % 5 == 0 else 1.5)
        out.append(f'<line x1="{X(30 + mm)}" y1="{Y(28)}" x2="{X(30 + mm)}" y2="{Y(28 + length)}" stroke="#000" '
                   f'stroke-width="{sw}"/>')
    for b in range(13):
        out.append(f'<text x="{X(30 + 10 * b)}" y="{Y(36.5)}" font-family="Arial, sans-serif" font-size="{3 * k:.2f}" '
                   f'text-anchor="middle">{round(10 * b * k)}</text>')
    out.append(f'<text x="{X(90)}" y="{Y(42)}" font-family="Arial, sans-serif" font-size="{2.8 * k:.2f}" '
               f'text-anchor="middle" fill="#444">mm - nominal {bar} mm, check with a steel ruler after printing</text>')
    out.append(f'<rect x="{X(158)}" y="{Y(20)}" width="{20 * k:.2f}" height="{20 * k:.2f}" fill="#000"/>')
    out.append(f'<text x="{X(168)}" y="{Y(44)}" font-family="Arial, sans-serif" font-size="{2.6 * k:.2f}" '
               f'text-anchor="middle">{20 * k:g} x {20 * k:g} mm</text>')
    out.append(f'<text x="{X(30)}" y="{Y(52)}" font-family="Arial, sans-serif" font-size="{3 * k:.2f}">Camera ID: '
               "____________  Exp: ________  Measured length: ______ mm</text>")
    out.append(f'<text x="{X(30)}" y="{Y(60)}" font-family="Arial, sans-serif" font-size="{3 * k:.2f}">Height of this '
               "marker above pot rim / bench: ______ mm</text>")
    out.append("</svg>")
    return "\n".join(out) + "\n"


TARGETS = {
    "checkerboard_9x6_35mm_A3.svg": lambda: checkerboard(35.0, "A3"),
    "checkerboard_9x6_50mm_A2.svg": lambda: checkerboard(50.0, "A2"),
    "scale_bar_300mm_A3.svg": lambda: scale_bar(2.5, "A3"),
    "scale_bar_420mm_A2.svg": lambda: scale_bar(3.5, "A2"),
}


def main() -> None:
    for name, make in TARGETS.items():
        with open(os.path.join(HERE, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(make())
        print("wrote", name)


if __name__ == "__main__":
    main()
