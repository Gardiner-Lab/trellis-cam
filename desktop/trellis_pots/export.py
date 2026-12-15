"""Export a trained PotNet checkpoint to ONNX (+ optional static INT8) and verify it.

    python -m trellis_pots.export runs/pots/best.pt --out runs/pots/pots.onnx \
        [--int8 --calib DATASET_OR_IMAGE_DIR] [--verify-images DIR] [--opset 17]

Writes pots.onnx (FP32) and, with --int8, pots_int8.onnx (QDQ, per-channel Conv weights, U8 act).
Graph contract (see onnx_infer.py): input "images" (1,3,S,S) float32 RGB 0..1 letterboxed;
output "dets" (1,N,5) x1,y1,x2,y2,score in letterboxed px; NMS is done in numpy by onnx_infer.
Opset 17 runs on onnxruntime >= 1.14 (incl. the aarch64 wheels for the Pi).
Verification compares onnxruntime vs PyTorch on a few images: max |diff| of raw outputs and
detections after NMS (count + mean IoU of matched boxes).
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from onnx_infer import letterbox, load_rgb, postprocess  # noqa: E402

from .train import (IMG_EXTS, box_iou_np, load_checkpoint, match, metrics_from,  # noqa: E402
                    read_labels, resolve_dataset)


class Wrapper(torch.nn.Module):
    def __init__(self, m):
        super().__init__()
        self.m = m

    def forward(self, x):
        return self.m.detect(x)


def find_images(src, n, seed=0, split="train"):
    p = Path(src)
    if (p / "data.yaml").exists() or p.suffix in (".yaml", ".yml"):
        sp = resolve_dataset(p)
        files = sorted(f for f in sp[split].rglob("*") if f.suffix.lower() in IMG_EXTS)
    else:
        files = sorted(f for f in p.rglob("*") if f.suffix.lower() in IMG_EXTS)
    random.Random(seed).shuffle(files)
    return files[:n]


def export_fp32(model, imgsz, path, opset, meta):
    x = torch.zeros(1, 3, imgsz, imgsz)
    torch.onnx.export(Wrapper(model).eval(), x, str(path), input_names=["images"], output_names=["dets"],
                      opset_version=opset, do_constant_folding=True, dynamo=False)
    m = onnx.load(str(path))
    onnx.checker.check_model(m)
    for k, v in meta.items():
        e = m.metadata_props.add()
        e.key, e.value = k, v if isinstance(v, str) else json.dumps(v)
    onnx.save(m, str(path))


def head_conv_nodes(model_path):
    """Names of the final 1x1 output Convs (cls/reg/ctr): kept FP32, they carry the box precision."""
    m = onnx.load(str(model_path))
    return [n.name for n in m.graph.node if n.op_type == "Conv" and
            any(re.search(r"(^|\.)(cls|reg|ctr)\.\d+\.weight$", i) for i in n.input)]


def quantize_int8(fp32, out, calib_files, imgsz, method="minmax", fp32_head=True):
    from onnxruntime.quantization import (CalibrationDataReader, CalibrationMethod, QuantFormat,
                                          QuantType, quantize_static)
    from onnxruntime.quantization.shape_inference import quant_pre_process

    class Reader(CalibrationDataReader):
        def __init__(self):
            self.it = iter(calib_files)

        def get_next(self):
            f = next(self.it, None)
            return None if f is None else {"images": letterbox(f, imgsz)[0][None]}

    pre = out.with_suffix(".pre.onnx")
    quant_pre_process(str(fp32), str(pre), skip_symbolic_shape=True)
    # Only Conv is quantized: the box decode / score math at the end stays in FP32 (accuracy),
    # and the ImageNet normalisation at the input stays FP32 too.
    excl = head_conv_nodes(pre) if fp32_head else []
    cm = {"minmax": CalibrationMethod.MinMax, "percentile": CalibrationMethod.Percentile,
          "entropy": CalibrationMethod.Entropy}[method]
    quantize_static(str(pre), str(out), Reader(), quant_format=QuantFormat.QDQ, per_channel=True,
                    activation_type=QuantType.QUInt8, weight_type=QuantType.QInt8,
                    op_types_to_quantize=["Conv"], nodes_to_exclude=excl, calibrate_method=cm)
    pre.unlink(missing_ok=True)
    # quantize_static drops nothing important but re-copy the metadata to be safe
    src, dst = onnx.load(str(fp32)), onnx.load(str(out))
    del dst.metadata_props[:]
    for p in src.metadata_props:
        e = dst.metadata_props.add()
        e.key, e.value = p.key, p.value if p.key != "precision" else "int8"
    onnx.save(dst, str(out))


def compare(model, onnx_path, files, imgsz, conf=0.5):
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    rows = []
    for f in files:
        chw, s, pad = letterbox(f, imgsz)
        with torch.no_grad():
            ref = model.detect(torch.from_numpy(chw)[None]).numpy()[0]
        got = sess.run(None, {"images": chw[None]})[0][0]
        rb, rs = postprocess(ref, 1, (0, 0), (imgsz, imgsz), conf)
        gb, gs = postprocess(got, 1, (0, 0), (imgsz, imgsz), conf)
        miou = float(box_iou_np(rb, gb).max(1).mean()) if len(rb) and len(gb) else float(len(rb) == len(gb))
        rows.append(dict(image=Path(f).name, max_abs_box=float(np.abs(ref[:, :4] - got[:, :4]).max()),
                         max_abs_score=float(np.abs(ref[:, 4] - got[:, 4]).max()),
                         n_torch=len(rb), n_onnx=len(gb), mean_iou=round(miou, 4)))
    return rows


def eval_onnx(onnx_path, data, imgsz, conf=0.5):
    """mAP50 / mAP50-95 / P / R of an ONNX model on the dataset's val split (same metric as train.py)."""
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    files = sorted(f for f in resolve_dataset(data)["val"].rglob("*") if f.suffix.lower() in IMG_EXTS)
    tps, confs, n_gt = [], [], 0
    for f in files:
        im = load_rgb(f)
        chw, s, pad = letterbox(im, imgsz)
        raw = sess.run(None, {"images": chw[None]})[0][0]
        b, sc = postprocess(raw, s, pad, im.size, conf=0.01, iou=0.6, max_det=100)
        gt = read_labels(f, *im.size)
        tps.append(match(b, sc, gt)); confs.append(sc); n_gt += len(gt)
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in metrics_from(tps, confs, n_gt, conf).items()}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("checkpoint", help="best.pt from trellis_pots.train")
    ap.add_argument("--out", help="FP32 .onnx path (default: next to the checkpoint, pots.onnx)")
    ap.add_argument("--opset", type=int, default=17)
    ap.add_argument("--int8", action="store_true", help="also write <out>_int8.onnx (static QDQ)")
    ap.add_argument("--calib", help="dataset dir (data.yaml) or image dir for INT8 calibration")
    ap.add_argument("--calib-n", type=int, default=100)
    ap.add_argument("--verify-images", help="image dir/dataset for the PyTorch-vs-ONNX check (default: --calib)")
    ap.add_argument("--verify-n", type=int, default=5)
    ap.add_argument("--calib-method", default="minmax", choices=["minmax", "percentile", "entropy"])
    ap.add_argument("--int8-head", action="store_true", help="also quantize the final 1x1 output convs")
    ap.add_argument("--eval", help="dataset (data.yaml dir): report val mAP of the FP32/INT8 ONNX models")
    ap.add_argument("--version", default=None, help="model version string stored in ONNX metadata")
    a = ap.parse_args(argv)

    model, ck = load_checkpoint(a.checkpoint)
    imgsz = int(ck.get("imgsz", 640))
    out = Path(a.out) if a.out else Path(a.checkpoint).with_name("pots.onnx")
    out.parent.mkdir(parents=True, exist_ok=True)
    meta = dict(name="trellis_pots", version=a.version or f"{Path(a.checkpoint).stem}-e{ck.get('epoch')}",
                arch=f"PotNet {ck['cfg']['backbone']} fpn{ck['cfg']['fpn_ch']} FCOS-style", imgsz=imgsz,
                classes=["pot"], input="images float32 (1,3,S,S) RGB 0..1, letterbox long side S, centred, pad 114",
                output="dets float32 (1,N,5) x1,y1,x2,y2,score in letterboxed px; apply NMS",
                metrics=ck.get("metrics", {}), precision="fp32", license="BSD-3-Clause backbone (torchvision); head: trellis-cam")
    export_fp32(model, imgsz, out, a.opset, meta)
    print(f"wrote {out} ({out.stat().st_size / 1e6:.2f} MB, opset {a.opset})")

    vsrc = a.verify_images or a.calib
    vfiles = find_images(vsrc, a.verify_n, seed=1) if vsrc else []
    report = {"fp32": str(out)}
    if vfiles:
        report["verify_fp32"] = compare(model, out, vfiles, imgsz)
        for r in report["verify_fp32"]:
            print("fp32 ", r)
    if a.int8:
        if not a.calib:
            raise SystemExit("--int8 needs --calib")
        q = out.with_name(out.stem + "_int8.onnx")
        quantize_int8(out, q, find_images(a.calib, a.calib_n), imgsz, a.calib_method, not a.int8_head)
        print(f"wrote {q} ({q.stat().st_size / 1e6:.2f} MB)")
        report["int8"] = str(q)
        if vfiles:
            report["verify_int8"] = compare(model, q, vfiles, imgsz)
            for r in report["verify_int8"]:
                print("int8 ", r)
    if a.eval:
        for key in ("fp32", "int8"):
            if key in report:
                report[f"eval_{key}"] = eval_onnx(report[key], a.eval, imgsz)
                print(f"val {key}:", report[f"eval_{key}"])
    out.with_suffix(".export.json").write_text(json.dumps(report, indent=2))
    if vfiles:
        bad = [r for r in report["verify_fp32"] if r["max_abs_box"] > 1e-2 * imgsz or r["n_torch"] != r["n_onnx"]]
        print("FP32 verification:", "OK" if not bad else f"MISMATCH on {len(bad)} images")


if __name__ == "__main__":
    main()
