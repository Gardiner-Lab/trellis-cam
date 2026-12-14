"""Draw the quick-triage flowchart for docs/TROUBLESHOOTING.md as an SVG (no dependencies).

usage: python make_triage.py [out.svg]   (default: triage.svg next to this script)
Edit STEPS to change the chart; section numbers must match TROUBLESHOOTING.md.
"""
import html
import sys
from pathlib import Path

STEPS = [
    ("Power: is the status LED lit (Pi 5: green, or red when halted)?",
     "No LED, flash code, reboots", "§1.1 power · §1.3 LED & button · §1.2 SD card"),
    ("Hotspot: does the camera's Wi-Fi (Trellis-…) show on the phone?",
     "No hotspot", "§3.1 · §4 Bluetooth · §0.5 locked out"),
    ("Page: after joining, does http://10.42.0.1/ open?",
     "Joined, but no page", "§3.2–3.5 · §5.1 · §2.1 (service crash)"),
    ("Live view: does Start live view show a picture?",
     "No picture / frozen", "§5.2 · §2.1–2.2 camera · §5.3"),
    ("Photos: are new photos arriving (Status → Last capture)?",
     "Missing or skipped", "§6 schedule · §19.3 skipped.csv · §14.6"),
    ("Image: do the photos look right (sharp, colour, exposure)?",
     "Blurry, tinted, noisy", "§2.3–2.7 · §15 RAW/averaging · §16 auto-adjust"),
    ("Storage: stick mounted, space left, files where expected?",
     "Stick / disk problem", "§14 USB stick · §6.4 · §8 SD card"),
    ("Desktop: do render, dashboard, calibration, segmentation run?",
     "Error on the PC", "§9 · §10 · §17.3 · §18"),
]

W, BOX_W, BOX_H, GAP, X0, Y0 = 900, 470, 58, 26, 20, 70
FIX_X, FIX_W = 560, 320
FONT = "font-family='Segoe UI, Arial, sans-serif'"


def text(x, y, s, size=14, weight="normal", anchor="start", fill="#1b241e"):
    return (f"<text x='{x}' y='{y}' {FONT} font-size='{size}' font-weight='{weight}' "
            f"text-anchor='{anchor}' fill='{fill}'>{html.escape(s)}</text>")


def wrap(s, n):
    words, lines, cur = s.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > n and cur:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    lines.append(cur)
    return lines


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("triage.svg")
    H = Y0 + len(STEPS) * (BOX_H + GAP) + 90
    p = [f"<svg xmlns='http://www.w3.org/2000/svg' width='{W}' height='{H}' viewBox='0 0 {W} {H}'>",
         "<defs><marker id='a' viewBox='0 0 10 10' refX='9' refY='5' markerWidth='7' markerHeight='7' "
         "orient='auto'><path d='M0,0 L10,5 L0,10 z' fill='#444'/></marker></defs>",
         f"<rect width='{W}' height='{H}' fill='white'/>",
         text(X0, 30, "Trellis Cam quick triage: work down; at the first NO, go right", 19, "bold"),
         text(X0, 52, "Start at the top even if you think you know the problem: later steps depend on earlier ones.",
              13, fill="#5d6b62")]
    for i, (q, sym, fix) in enumerate(STEPS):
        y = Y0 + i * (BOX_H + GAP)
        p.append(f"<rect x='{X0}' y='{y}' width='{BOX_W}' height='{BOX_H}' rx='8' fill='#e3f3e8' "
                 f"stroke='#2f6b45' stroke-width='1.5'/>")
        p.append(text(X0 + 12, y + 22, f"{i + 1}.", 15, "bold", fill="#2f6b45"))
        for k, line in enumerate(wrap(q, 52)):
            p.append(text(X0 + 36, y + 22 + k * 18, line, 14))
        cy = y + BOX_H / 2
        p.append(f"<line x1='{X0 + BOX_W}' y1='{cy}' x2='{FIX_X - 4}' y2='{cy}' stroke='#444' "
                 f"stroke-width='1.5' marker-end='url(#a)'/>")
        p.append(text(X0 + BOX_W + 12, cy - 6, "NO", 12, "bold", fill="#a12020"))
        p.append(f"<rect x='{FIX_X}' y='{y + 4}' width='{FIX_W}' height='{BOX_H - 8}' rx='6' fill='#fff4d6' "
                 f"stroke='#8a5a00' stroke-width='1.2'/>")
        p.append(text(FIX_X + 10, y + 24, sym, 13, "bold", fill="#8a5a00"))
        p.append(text(FIX_X + 10, y + 42, fix, 12.5))
        if i < len(STEPS) - 1:
            p.append(f"<line x1='{X0 + 60}' y1='{y + BOX_H}' x2='{X0 + 60}' y2='{y + BOX_H + GAP - 3}' "
                     f"stroke='#444' stroke-width='1.5' marker-end='url(#a)'/>")
            p.append(text(X0 + 68, y + BOX_H + 18, "yes", 12, fill="#2f6b45"))
    y = Y0 + len(STEPS) * (BOX_H + GAP)
    p.append(f"<line x1='{X0 + 60}' y1='{y - GAP}' x2='{X0 + 60}' y2='{y + 4}' stroke='#444' stroke-width='1.5' "
             f"marker-end='url(#a)'/>")
    p.append(f"<rect x='{X0}' y='{y + 8}' width='{FIX_X + FIX_W - X0}' height='48' rx='8' fill='#f2f2f2' "
             f"stroke='#777'/>")
    p.append(text(X0 + 12, y + 30, "All yes, but something is still odd: run sudo bash /opt/trellis-cam/diagnose.sh (§13)",
                  14, "bold"))
    p.append(text(X0 + 12, y + 48, "and check the dataset (§20 research data integrity). Then collect a bundle (§12).", 13))
    p.append("</svg>")
    out.write_text("\n".join(p), encoding="utf-8")
    print("wrote", out)


if __name__ == "__main__":
    main()
