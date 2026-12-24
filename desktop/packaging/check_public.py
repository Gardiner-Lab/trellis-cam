"""Refuse to publish a build of the app that carries anything private.

    python packaging/check_public.py "dist/Trellis Cam.app"      (or dist/Trellis Cam/)

The public Trellis Cam app is the camera's review dashboard, photo import, renderer and
calibration, and nothing else. The lab's analysis code and trained models live in a private
repository and reach the app only as add-ons, in builds that are not published. This check is
run on every build before it is uploaded anywhere: it fails when the build

- was made with add-ons packed in (BUILD_INFO.txt),
- contains a file that looks like a trained model (*.pt, *.onnx, ...), or
- contains one of the private packages by name.

Exit code 0: fine to publish. 1: do not publish (what was found is printed).
"""
from __future__ import annotations

import sys
from pathlib import Path

MODEL_SUFFIXES = {".pt", ".pth", ".onnx", ".safetensors", ".ckpt", ".tflite", ".engine", ".mlmodel", ".pb", ".h5"}
PRIVATE_PACKAGES = {"trellis_segment", "trellis_pots", "trellis_leaves", "trellis_flowers", "trellis_models",
                    "trellis_models_app"}


def problems(build: Path) -> list:
    found = []
    infos = list(build.rglob("BUILD_INFO.txt"))
    if not infos:
        found.append("no BUILD_INFO.txt: not a build made with packaging/trellis_cam.spec")
    for info in infos:
        fields = dict(line.split("=", 1) for line in info.read_text(encoding="utf-8").splitlines() if "=" in line)
        if fields.get("addons"):
            found.append(f"built with add-ons packed in: {fields['addons']}")
    for p in build.rglob("*"):
        rel = p.relative_to(build).as_posix()
        if p.is_file() and p.suffix.lower() in MODEL_SUFFIXES:
            found.append(f"model file: {rel}")
        if p.name in PRIVATE_PACKAGES or (p.is_file() and p.stem in PRIVATE_PACKAGES):
            found.append(f"private package: {rel}")
    return found


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1 or not Path(args[0]).exists():
        print(__doc__)
        return 2
    found = problems(Path(args[0]))
    if found:
        print(f"DO NOT PUBLISH {args[0]}:")
        for f in found[:50]:
            print("  -", f)
        return 1
    print(f"{args[0]}: nothing private found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
