"""Frame interpolation helpers (ffmpeg minterpolate, or external RIFE -- experimental)."""
from __future__ import annotations

import subprocess
from pathlib import Path


def minterpolate_filter(fps: float) -> str:
    return f"minterpolate=fps={fps:g}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1"


def run_rife(exe: str, in_dir: Path, out_dir: Path, n_in: int, factor: int) -> int:
    """EXPERIMENTAL: run rife-ncnn-vulkan on in_dir/%08d.jpg; returns the start number of outputs.

    Produces (n_in - 1) * factor + 1 frames named out_dir/%08d.jpg.
    """
    target = (n_in - 1) * factor + 1
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [exe, "-i", str(in_dir), "-o", str(out_dir), "-n", str(target), "-u", "-f", "%08d.jpg"]
    print("RIFE (experimental):", " ".join(cmd), flush=True)
    res = subprocess.run(cmd)
    outs = sorted(out_dir.glob("*.jpg"))
    if res.returncode != 0 or not outs:
        raise RuntimeError(f"rife-ncnn-vulkan failed (code {res.returncode}, {len(outs)} frames written)")
    if len(outs) != target:
        print(f"warning: RIFE wrote {len(outs)} frames, expected {target}", flush=True)
    return int(outs[0].stem)
