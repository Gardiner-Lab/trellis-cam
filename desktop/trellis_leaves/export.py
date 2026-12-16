"""Export a trained LeafNet to ONNX for the Pi (onnxruntime, CPU).

    .venv-train/bin/python desktop/trellis_leaves/export.py MODEL OUT.onnx [--proposals 100]

MODEL is leafnet.pt from train.py. The export is "lean": the network keeps only --proposals
candidate regions per crop (1000 in training) and at most --detections leaves. A pot holds a
handful of leaves, so this costs nothing on the test crops but cuts peak memory (measured on a
Mac with tools/pi_leaf_bench.py over the 64 test crops: about 0.5 GB at 512 px and 0.86 GB at
1024 px for the whole process). No retraining is needed.

Input "image": float32 [3, S, S], RGB, 0-1, S = the training size (stored in MODEL).
Outputs: boxes [N, 4], labels [N], scores [N], masks [N, 1, S, S] (0-1).
With --check DIR it compares the leaf count per crop with the PyTorch model on DIR's images.
"""
from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import train as T


def load(model_path: Path, proposals: int = 0, detections: int = 0):
    ck = torch.load(model_path, map_location="cpu")
    size = ck.get("size", T.SIZE)
    m = T.build_model(False, size)
    m.load_state_dict(ck["model"])
    m.eval()
    if proposals:
        m.rpn._pre_nms_top_n["testing"] = proposals * 3
        m.rpn._post_nms_top_n["testing"] = proposals
    if detections:
        m.roi_heads.detections_per_img = detections
    return m, size


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("model", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--proposals", type=int, default=100)
    ap.add_argument("--detections", type=int, default=30)
    ap.add_argument("--check", type=Path, help="folder of crops: compare leaf counts with the PyTorch model")
    a = ap.parse_args(argv)
    warnings.filterwarnings("ignore")
    m, size = load(a.model, a.proposals, a.detections)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    torch.onnx.export(m, ([torch.rand(3, size, size)],), str(a.out), opset_version=17, input_names=["image"],
                      output_names=["boxes", "labels", "scores", "masks"], dynamo=False)
    print(f"{a.out}: {a.out.stat().st_size / 1e6:.0f} MB, input {size} px, {a.proposals} proposals")
    if a.check:
        import cv2
        import numpy as np
        import onnxruntime as ort
        full, _ = load(a.model)
        sess = ort.InferenceSession(str(a.out), providers=["CPUExecutionProvider"])
        files = sorted(p for p in a.check.rglob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
        same = 0
        for f in files:
            x = cv2.cvtColor(cv2.resize(cv2.imread(str(f)), (size, size)), cv2.COLOR_BGR2RGB).astype(np.float32) / 255
            x = np.ascontiguousarray(x.transpose(2, 0, 1))
            n_onnx = int((sess.run(None, {"image": x})[2] >= 0.5).sum())
            with torch.no_grad():
                n_pt = int((full([torch.from_numpy(x)])[0]["scores"] >= 0.5).sum())
            same += n_onnx == n_pt
        print(f"same leaf count as the full PyTorch model on {same} of {len(files)} crops")


if __name__ == "__main__":
    main()
