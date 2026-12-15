"""Train the tiny pot detector (PotNet) on a YOLO-format dataset.

PotNet = torchvision MobileNetV3 backbone (BSD-3, ImageNet weights) + a 3-level FPN-lite neck +
an anchor-free FCOS-style head (focal loss, GIoU, centerness), written here so that the whole
detector is BSD/Apache-compatible (no Ultralytics/AGPL code). It exports to a plain ONNX graph whose
output is decoded boxes + scores; NMS runs in numpy on the device (see onnx_infer.py).

    python -m trellis_pots.train DATASET [--out runs/pots] [--epochs 150] [--imgsz 640]

DATASET is a directory with data.yaml (or the data.yaml itself) in Ultralytics/YOLO layout:
images/{train,val}, labels/{train,val}, one class (0 = pot). Outputs in --out:
best.pt, last.pt, metrics.json (best epoch), results.csv (every evaluated epoch), args.json.
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import math
import random
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
import yaml
from PIL import Image
from torchvision import models
from torchvision.ops import generalized_box_iou_loss, sigmoid_focal_loss

sys.path.insert(0, str(Path(__file__).resolve().parent))  # so onnx_infer imports standalone too
from onnx_infer import letterbox, postprocess  # noqa: E402

IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
STRIDES = (8, 16, 32)
SIZE_RANGES = ((0, 64), (64, 128), (128, 1e8))  # FCOS scale ranges on max(l, t, r, b), input px
CENTER_RADIUS = 1.5
MEAN, STD = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)


# ----------------------------------------------------------------------------------------- model
def conv_bn(cin, cout, k=1, s=1, groups=1, act=True):
    layers = [nn.Conv2d(cin, cout, k, s, k // 2, groups=groups, bias=False), nn.BatchNorm2d(cout)]
    if act:
        layers.append(nn.ReLU(inplace=True))
    return nn.Sequential(*layers)


def dw_sep(c):
    return nn.Sequential(conv_bn(c, c, 3, groups=c), conv_bn(c, c, 1))


class PotNet(nn.Module):
    """Input: (B, 3, S, S) RGB 0..1. forward() -> per-level (cls, reg, ctr) logits;
    detect() -> (B, N, 5) x1, y1, x2, y2, score in input pixels."""

    def __init__(self, backbone="mobilenet_v3_large", fpn_ch=64, pretrained=True):
        super().__init__()
        self.cfg = dict(backbone=backbone, fpn_ch=fpn_ch)
        ctor = getattr(models, backbone)
        weights = "DEFAULT" if pretrained else None
        try:
            net = ctor(weights=weights)
        except Exception as e:  # offline: train from scratch rather than fail
            print(f"[warn] could not load pretrained {backbone} weights ({e}); training from scratch")
            net = ctor(weights=None)
        self.features = net.features
        # find the last block at each stride 8/16/32
        with torch.no_grad():
            x, taps, chans = torch.zeros(1, 3, 64, 64), {}, {}
            for i, m in enumerate(self.features):
                x = m(x)
                s = 64 // x.shape[-1]
                if s in STRIDES:
                    taps[s], chans[s] = i, x.shape[1]
        self.taps = [taps[s] for s in STRIDES]
        self.register_buffer("mean", torch.tensor(MEAN).view(1, 3, 1, 1))
        self.register_buffer("std", torch.tensor(STD).view(1, 3, 1, 1))
        self.lateral = nn.ModuleList(conv_bn(chans[s], fpn_ch, 1) for s in STRIDES)
        self.smooth = nn.ModuleList(dw_sep(fpn_ch) for _ in STRIDES)
        self.tower = nn.ModuleList(nn.Sequential(dw_sep(fpn_ch), dw_sep(fpn_ch)) for _ in STRIDES)
        self.cls = nn.ModuleList(nn.Conv2d(fpn_ch, 1, 1) for _ in STRIDES)
        self.reg = nn.ModuleList(nn.Conv2d(fpn_ch, 4, 1) for _ in STRIDES)
        self.ctr = nn.ModuleList(nn.Conv2d(fpn_ch, 1, 1) for _ in STRIDES)
        for c in self.cls:
            nn.init.constant_(c.bias, -math.log(99.0))
        for m in list(self.reg) + list(self.ctr):
            nn.init.normal_(m.weight, std=0.01)
            nn.init.zeros_(m.bias)

    def forward(self, x):
        x = (x - self.mean) / self.std
        feats = []
        for i, m in enumerate(self.features):
            x = m(x)
            if i in self.taps:
                feats.append(x)
            if i == self.taps[-1]:
                break
        lat = [l(f) for l, f in zip(self.lateral, feats)]
        for i in range(len(lat) - 2, -1, -1):  # top-down
            lat[i] = lat[i] + F.interpolate(lat[i + 1], size=lat[i].shape[-2:], mode="nearest")
        outs = []
        for i, p in enumerate(lat):
            t = self.tower[i](self.smooth[i](p))
            outs.append((self.cls[i](t), self.reg[i](t), self.ctr[i](t)))
        return outs

    @staticmethod
    def flatten(outs):
        """per-level maps -> cls (B,N), ltrb (B,N,4) in px, ctr (B,N), points (N,2), strides (N,)."""
        cls, reg, ctr, pts, strides = [], [], [], [], []
        for (c, r, t), s in zip(outs, STRIDES):
            b, _, h, w = c.shape
            cls.append(c.reshape(b, -1))
            ctr.append(t.reshape(b, -1))
            reg.append(F.softplus(r).permute(0, 2, 3, 1).reshape(b, -1, 4) * s)
            ys = (torch.arange(h, device=c.device, dtype=torch.float32) + 0.5) * s
            xs = (torch.arange(w, device=c.device, dtype=torch.float32) + 0.5) * s
            gy, gx = torch.meshgrid(ys, xs, indexing="ij")
            pts.append(torch.stack([gx.reshape(-1), gy.reshape(-1)], 1))
            strides.append(torch.full((h * w,), float(s), device=c.device))
        return torch.cat(cls, 1), torch.cat(reg, 1), torch.cat(ctr, 1), torch.cat(pts), torch.cat(strides)

    def detect(self, x):
        cls, ltrb, ctr, pts, _ = self.flatten(self(x))
        score = torch.sqrt(torch.sigmoid(cls) * torch.sigmoid(ctr))
        x1y1 = pts.unsqueeze(0) - ltrb[..., :2]
        x2y2 = pts.unsqueeze(0) + ltrb[..., 2:]
        return torch.cat([x1y1, x2y2, score.unsqueeze(-1)], -1)


def load_checkpoint(path, map_location="cpu"):
    ck = torch.load(path, map_location=map_location, weights_only=False)
    model = PotNet(**ck["cfg"], pretrained=False)
    model.load_state_dict(ck["model"])
    return model.eval(), ck


# ------------------------------------------------------------------------------------------ loss
def assign(gt, pts, strides):
    """FCOS assignment with centre sampling. gt (G,4) xyxy. Returns matched gt idx (N,), pos mask."""
    n = pts.shape[0]
    if gt.numel() == 0:
        return torch.zeros(n, dtype=torch.long, device=pts.device), torch.zeros(n, dtype=torch.bool, device=pts.device)
    px, py = pts[:, 0:1], pts[:, 1:2]
    ltrb = torch.stack([px - gt[:, 0], py - gt[:, 1], gt[:, 2] - px, gt[:, 3] - py], -1)  # N,G,4
    cx, cy = (gt[:, 0] + gt[:, 2]) / 2, (gt[:, 1] + gt[:, 3]) / 2
    r = strides[:, None] * CENTER_RADIUS
    inside_c = ((px - cx).abs() < r) & ((py - cy).abs() < r) & (ltrb.min(-1).values > 0)
    lo = torch.tensor([SIZE_RANGES[STRIDES.index(int(s))][0] for s in STRIDES], device=pts.device)
    hi = torch.tensor([SIZE_RANGES[STRIDES.index(int(s))][1] for s in STRIDES], device=pts.device)
    lvl = torch.zeros_like(strides, dtype=torch.long)
    for i, s in enumerate(STRIDES):
        lvl[strides == s] = i
    m = ltrb.max(-1).values
    in_range = (m >= lo[lvl][:, None]) & (m <= hi[lvl][:, None])
    area = ((gt[:, 2] - gt[:, 0]) * (gt[:, 3] - gt[:, 1]))[None].expand(n, -1).clone()
    area[~(inside_c & in_range)] = float("inf")
    best, idx = area.min(1)
    return idx, torch.isfinite(best)


def compute_loss(outs, targets):
    cls, ltrb, ctr, pts, strides = PotNet.flatten(outs)
    cls_t = torch.zeros_like(cls)
    l_reg, l_ctr, n_pos, ctr_sum = cls.new_zeros(()), cls.new_zeros(()), 0, 0.0
    for b, gt in enumerate(targets):
        idx, pos = assign(gt, pts, strides)
        if not pos.any():
            continue
        cls_t[b, pos] = 1.0
        g = gt[idx[pos]]
        p = pts[pos]
        t = torch.stack([p[:, 0] - g[:, 0], p[:, 1] - g[:, 1], g[:, 2] - p[:, 0], g[:, 3] - p[:, 1]], -1)
        ct = torch.sqrt((torch.minimum(t[:, 0], t[:, 2]) / torch.maximum(t[:, 0], t[:, 2]).clamp(min=1e-6)) *
                        (torch.minimum(t[:, 1], t[:, 3]) / torch.maximum(t[:, 1], t[:, 3]).clamp(min=1e-6)))
        pr = ltrb[b, pos]
        pbox = torch.cat([p - pr[:, :2], p + pr[:, 2:]], -1)
        l_reg = l_reg + (generalized_box_iou_loss(pbox, g, reduction="none") * ct).sum()
        l_ctr = l_ctr + F.binary_cross_entropy_with_logits(ctr[b, pos], ct, reduction="sum")
        n_pos += int(pos.sum())
        ctr_sum += float(ct.sum())
    l_cls = sigmoid_focal_loss(cls, cls_t, alpha=0.25, gamma=2.0, reduction="sum") / max(n_pos, 1)
    l_reg = l_reg / max(ctr_sum, 1e-6)
    l_ctr = l_ctr / max(n_pos, 1)
    return l_cls + 2.0 * l_reg + l_ctr, dict(cls=float(l_cls.detach()), reg=float(l_reg.detach()), ctr=float(l_ctr.detach()), npos=n_pos)


# ------------------------------------------------------------------------------------------ data
def resolve_dataset(path):
    p = Path(path).expanduser().resolve()
    yml = p / "data.yaml" if p.is_dir() else p
    cfg = yaml.safe_load(yml.read_text()) if yml.exists() else {}
    root = Path(cfg.get("path") or yml.parent)
    if not root.is_absolute():
        root = (yml.parent / root).resolve()
    out = {}
    for split in ("train", "val"):
        d = cfg.get(split, f"images/{split}")
        d = Path(d) if Path(d).is_absolute() else root / d
        out[split] = d
    return out


def list_images(img_dir):
    return sorted(p for p in Path(img_dir).rglob("*") if p.suffix.lower() in IMG_EXTS)


def label_path(img_path):
    parts = list(img_path.parts)
    i = len(parts) - 1 - parts[::-1].index("images")
    parts[i] = "labels"
    return Path(*parts).with_suffix(".txt")


def read_labels(img_path, w, h):
    lp = label_path(img_path)
    if not lp.exists():
        return np.zeros((0, 4), np.float32)
    rows = [r.split() for r in lp.read_text().splitlines() if r.strip()]
    a = np.array([[float(v) for v in r[1:5]] for r in rows if int(float(r[0])) == 0], np.float32).reshape(-1, 4)
    xyxy = np.stack([(a[:, 0] - a[:, 2] / 2) * w, (a[:, 1] - a[:, 3] / 2) * h,
                     (a[:, 0] + a[:, 2] / 2) * w, (a[:, 1] + a[:, 3] / 2) * h], 1)
    return xyxy.astype(np.float32)


class PotDataset(torch.utils.data.Dataset):
    def __init__(self, img_dir, imgsz=640, augment=False, aug=None):
        self.files = list_images(img_dir)
        if not self.files:
            raise SystemExit(f"no images in {img_dir}")
        self.imgsz, self.augment, self.aug = imgsz, augment, aug or {}

    def __len__(self):
        return len(self.files)

    def load(self, i):
        img = cv2.imread(str(self.files[i]), cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError(f"cannot read image {self.files[i]} (dataset still being written?)")
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        h, w = img.shape[:2]
        return img, read_labels(self.files[i], w, h)

    def __getitem__(self, i):
        img, boxes = self.load(i)
        if self.augment:
            img, boxes = augment(img, boxes, self.imgsz, random.Random(), self.aug)
        else:
            chw, s, (px, py) = letterbox(Image.fromarray(img), self.imgsz)  # img is RGB here
            boxes = boxes * s + np.array([px, py, px, py], np.float32)
            return torch.from_numpy(chw), torch.from_numpy(boxes)
        return torch.from_numpy(img.transpose(2, 0, 1).astype(np.float32) / 255.0), torch.from_numpy(boxes)


def collate(batch):
    return torch.stack([b[0] for b in batch]), [b[1] for b in batch]


DEFAULT_AUG = dict(scale=(0.55, 1.5), rotate=8.0, rot90=0.3, translate=0.15, fliplr=0.5, flipud=0.5,
                   hsv_h=0.05, hsv_s=0.5, hsv_v=0.45, wb=0.3, gray=0.08, blur=0.3, noise=0.3, jpeg=0.3,
                   occlude=0.5, occlude_max=3, min_visible=0.4)


def augment(img, boxes, S, rng, a):
    """Random affine onto an S x S canvas + flips + colour + blur/noise/jpeg + occluder patches."""
    a = {**DEFAULT_AUG, **a}
    h, w = img.shape[:2]
    s = S / max(w, h) * rng.uniform(*a["scale"])
    ang = rng.uniform(-a["rotate"], a["rotate"])
    if rng.random() < a["rot90"]:
        ang += 90 * rng.choice([1, 2, 3])
    M = cv2.getRotationMatrix2D((w / 2, h / 2), ang, s)
    M[0, 2] += S / 2 - w / 2 + rng.uniform(-a["translate"], a["translate"]) * S
    M[1, 2] += S / 2 - h / 2 + rng.uniform(-a["translate"], a["translate"]) * S
    out = cv2.warpAffine(img, M, (S, S), flags=cv2.INTER_LINEAR, borderValue=(114, 114, 114))
    if len(boxes):
        # rotated box: average of corner bbox (square pots) and inscribed-ellipse bbox (round pots)
        x1, y1, x2, y2 = boxes.T
        corners = np.stack([np.stack([x1, y1], 1), np.stack([x2, y1], 1), np.stack([x2, y2], 1), np.stack([x1, y2], 1)], 1)
        c = corners @ M[:, :2].T + M[:, 2]
        cb = np.concatenate([c.min(1), c.max(1)], 1)
        ctr = ((boxes[:, :2] + boxes[:, 2:]) / 2) @ M[:, :2].T + M[:, 2]
        th = math.radians(ang)
        ra, rb = (x2 - x1) / 2 * s, (y2 - y1) / 2 * s
        ex = np.sqrt((ra * math.cos(th)) ** 2 + (rb * math.sin(th)) ** 2)
        ey = np.sqrt((ra * math.sin(th)) ** 2 + (rb * math.cos(th)) ** 2)
        eb = np.stack([ctr[:, 0] - ex, ctr[:, 1] - ey, ctr[:, 0] + ex, ctr[:, 1] + ey], 1)
        nb = (cb + eb) / 2
        full = (nb[:, 2] - nb[:, 0]) * (nb[:, 3] - nb[:, 1])
        nb = nb.clip(0, S)
        area = (nb[:, 2] - nb[:, 0]) * (nb[:, 3] - nb[:, 1])
        keep = (area > a["min_visible"] * full) & ((nb[:, 2] - nb[:, 0]) > 4) & ((nb[:, 3] - nb[:, 1]) > 4)
        boxes = nb[keep].astype(np.float32)
    if rng.random() < a["fliplr"]:
        out = out[:, ::-1]
        boxes = boxes.copy(); boxes[:, [0, 2]] = S - boxes[:, [2, 0]]
    if rng.random() < a["flipud"]:
        out = out[::-1]
        boxes = boxes.copy(); boxes[:, [1, 3]] = S - boxes[:, [3, 1]]
    out = np.ascontiguousarray(out)

    # colour: HSV, white balance (grow lights), grayscale
    hsv = cv2.cvtColor(out, cv2.COLOR_RGB2HSV).astype(np.float32)
    hsv[..., 0] = (hsv[..., 0] + rng.uniform(-a["hsv_h"], a["hsv_h"]) * 180) % 180
    hsv[..., 1] *= rng.uniform(1 - a["hsv_s"], 1 + a["hsv_s"])
    hsv[..., 2] *= rng.uniform(1 - a["hsv_v"], 1 + a["hsv_v"])
    out = cv2.cvtColor(hsv.clip(0, 255).astype(np.uint8), cv2.COLOR_HSV2RGB).astype(np.float32)
    out *= np.array([rng.uniform(1 - a["wb"], 1 + a["wb"]) for _ in range(3)], np.float32)
    if rng.random() < a["gray"]:
        out[:] = out.mean(-1, keepdims=True)

    # occluders: people / hands / arms passing in front of the fixed camera
    if rng.random() < a["occlude"]:
        mask = np.zeros((S, S), np.uint8)
        for _ in range(rng.randint(1, a["occlude_max"])):
            pw, ph = int(rng.uniform(0.08, 0.45) * S), int(rng.uniform(0.08, 0.6) * S)
            cx, cy = rng.randint(0, S), rng.randint(0, S)
            m = np.zeros((S, S), np.uint8)
            if rng.random() < 0.5:
                cv2.ellipse(m, (cx, cy), (pw // 2, ph // 2), rng.uniform(0, 180), 0, 360, 1, -1)
            else:
                cv2.rectangle(m, (cx - pw // 2, cy - ph // 2), (cx + pw // 2, cy + ph // 2), 1, -1)
            col = np.array([rng.uniform(0, 255) for _ in range(3)], np.float32)
            tex = col + np.random.default_rng(rng.randint(0, 1 << 30)).normal(0, rng.uniform(3, 30), (S, S, 3)).astype(np.float32)
            out[m > 0] = tex[m > 0]
            mask |= m
        if len(boxes):
            vis = []
            ii = cv2.integral(mask)
            for x1, y1, x2, y2 in boxes.astype(int):
                tot = max((x2 - x1) * (y2 - y1), 1)
                occ = ii[y2, x2] - ii[y1, x2] - ii[y2, x1] + ii[y1, x1]
                vis.append(1 - occ / tot)
            boxes = boxes[np.array(vis) >= a["min_visible"]]

    if rng.random() < a["blur"]:
        k = rng.choice([3, 5, 7])
        out = cv2.GaussianBlur(out, (k, k), 0)
    if rng.random() < a["noise"]:
        out += np.random.default_rng(rng.randint(0, 1 << 30)).normal(0, rng.uniform(2, 12), out.shape).astype(np.float32)
    out = out.clip(0, 255).astype(np.uint8)
    if rng.random() < a["jpeg"]:
        ok, enc = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, rng.randint(30, 90)])
        out = cv2.imdecode(enc, cv2.IMREAD_UNCHANGED)
    return out, boxes.reshape(-1, 4).astype(np.float32)


# ------------------------------------------------------------------------------------ evaluation
def box_iou_np(a, b):
    lt = np.maximum(a[:, None, :2], b[None, :, :2])
    rb = np.minimum(a[:, None, 2:], b[None, :, 2:])
    inter = (rb - lt).clip(0).prod(-1)
    aa = (a[:, 2:] - a[:, :2]).prod(-1)
    ab = (b[:, 2:] - b[:, :2]).prod(-1)
    return inter / (aa[:, None] + ab[None] - inter + 1e-9)


IOU_THRS = np.linspace(0.5, 0.95, 10)


def match(pred, scores, gt):
    """Greedy, score-ordered matching at each IoU threshold -> tp (P, 10) bool."""
    tp = np.zeros((len(pred), len(IOU_THRS)), bool)
    if not len(pred) or not len(gt):
        return tp
    iou = box_iou_np(pred, gt)
    order = np.argsort(-scores)
    for k, thr in enumerate(IOU_THRS):
        used = np.zeros(len(gt), bool)
        for i in order:
            cand = np.where(~used & (iou[i] >= thr))[0]
            if len(cand):
                j = cand[iou[i, cand].argmax()]
                used[j] = True
                tp[i, k] = True
    return tp


def ap_101(rec, prec):
    mpre = np.concatenate([[1.0], prec, [0.0]])
    mrec = np.concatenate([[0.0], rec, [1.0]])
    mpre = np.flip(np.maximum.accumulate(np.flip(mpre)))
    x = np.linspace(0, 1, 101)
    return float(np.trapezoid(np.interp(x, mrec, mpre), x)) if hasattr(np, "trapezoid") else float(np.trapz(np.interp(x, mrec, mpre), x))


def metrics_from(tps, confs, n_gt, conf_thr=0.5):
    if n_gt == 0:
        return dict(mAP50=0.0, mAP50_95=0.0, precision=0.0, recall=0.0, n_gt=0)
    tp = np.concatenate(tps) if tps else np.zeros((0, 10), bool)
    conf = np.concatenate(confs) if confs else np.zeros(0)
    order = np.argsort(-conf)
    tp, conf = tp[order], conf[order]
    ctp = np.cumsum(tp, 0)
    cfp = np.cumsum(~tp, 0)
    rec = ctp / n_gt
    prec = ctp / np.maximum(ctp + cfp, 1)
    aps = [ap_101(rec[:, k], prec[:, k]) if len(tp) else 0.0 for k in range(len(IOU_THRS))]
    sel = conf >= conf_thr
    p = float(tp[sel, 0].mean()) if sel.any() else 0.0
    r = float(tp[sel, 0].sum() / n_gt)
    return dict(mAP50=aps[0], mAP50_95=float(np.mean(aps)), precision=p, recall=r,
                f1=2 * p * r / max(p + r, 1e-9), conf=conf_thr, n_gt=int(n_gt))


@torch.no_grad()
def evaluate(model, ds, device, batch=16, conf_thr=0.5):
    model.eval()
    tps, confs, n_gt = [], [], 0
    for i0 in range(0, len(ds), batch):
        items = [ds[i] for i in range(i0, min(i0 + batch, len(ds)))]
        x = torch.stack([it[0] for it in items]).to(device)
        dets = model.detect(x).float().cpu().numpy()
        for d, (_, gt) in zip(dets, items):
            gt = gt.numpy()
            # same post-processing as the device (numpy NMS), in letterboxed coords (scale 1, pad 0)
            b, s = postprocess(d, 1.0, (0, 0), (ds.imgsz, ds.imgsz), conf=0.01, iou=0.6, max_det=100)
            tps.append(match(b, s, gt))
            confs.append(s)
            n_gt += len(gt)
    return metrics_from(tps, confs, n_gt, conf_thr)


# ----------------------------------------------------------------------------------------- train
class EMA:
    def __init__(self, model, decay=0.9995, tau=2000):
        self.ema = copy.deepcopy(model).eval()
        for p in self.ema.parameters():
            p.requires_grad_(False)
        self.decay, self.tau, self.updates = decay, tau, 0

    @torch.no_grad()
    def update(self, model):
        self.updates += 1
        d = self.decay * (1 - math.exp(-self.updates / self.tau))
        msd = model.state_dict()
        for k, v in self.ema.state_dict().items():
            if v.dtype.is_floating_point:
                v.mul_(d).add_(msd[k].detach(), alpha=1 - d)
            else:
                v.copy_(msd[k])


def pick_device(name):
    if name != "auto":
        return torch.device(name)
    if torch.cuda.is_available():
        return torch.device("cuda")
    if torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("data", help="dataset dir containing data.yaml (YOLO layout), or the data.yaml")
    ap.add_argument("--out", default="runs/pots", help="output dir (default runs/pots)")
    ap.add_argument("--epochs", type=int, default=150)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--wd", type=float, default=0.05)
    ap.add_argument("--backbone", default="mobilenet_v3_large", choices=["mobilenet_v3_large", "mobilenet_v3_small"])
    ap.add_argument("--fpn-ch", type=int, default=64)
    ap.add_argument("--no-pretrained", action="store_true")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--device", default="auto", help="auto | mps | cuda | cpu")
    ap.add_argument("--eval-every", type=int, default=1)
    ap.add_argument("--conf", type=float, default=0.5, help="confidence for reported P/R (device default)")
    ap.add_argument("--aug", default="{}", help='JSON overrides of DEFAULT_AUG, e.g. \'{"occlude": 0.7}\'')
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)

    random.seed(a.seed); np.random.seed(a.seed); torch.manual_seed(a.seed)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    splits = resolve_dataset(a.data)
    aug = json.loads(a.aug)
    train_ds = PotDataset(splits["train"], a.imgsz, augment=True, aug=aug)
    val_ds = PotDataset(splits["val"], a.imgsz, augment=False)
    device = pick_device(a.device)
    print(f"train {len(train_ds)} imgs ({splits['train']}), val {len(val_ds)} imgs, device {device}")
    (out / "args.json").write_text(json.dumps({**vars(a), "train_dir": str(splits["train"]),
                                               "val_dir": str(splits["val"]), "aug_full": {**DEFAULT_AUG, **aug}}, indent=2))

    model = PotNet(a.backbone, a.fpn_ch, pretrained=not a.no_pretrained).to(device)
    print(f"params: {sum(p.numel() for p in model.parameters()) / 1e6:.2f} M")
    ema = EMA(model)
    bb = [p for n, p in model.named_parameters() if n.startswith("features.")]
    head = [p for n, p in model.named_parameters() if not n.startswith("features.")]
    opt = torch.optim.AdamW([{"params": bb, "lr": a.lr * 0.5}, {"params": head, "lr": a.lr}], weight_decay=a.wd)
    for g in opt.param_groups:
        g["base_lr"] = g["lr"]
    dl = torch.utils.data.DataLoader(train_ds, batch_size=a.batch, shuffle=True, num_workers=a.workers,
                                     collate_fn=collate, drop_last=len(train_ds) > a.batch,
                                     persistent_workers=a.workers > 0)
    total = a.epochs * len(dl)
    warm = min(max(len(dl) * 2, 50), total // 3)
    best, step = -1.0, 0
    fields = ["epoch", "loss", "cls", "reg", "ctr", "mAP50", "mAP50_95", "precision", "recall", "f1", "lr", "time_s"]
    with open(out / "results.csv", "w", newline="") as f:
        csv.writer(f).writerow(fields)
    for ep in range(1, a.epochs + 1):
        model.train()
        t0, agg, n = time.time(), dict(loss=0.0, cls=0.0, reg=0.0, ctr=0.0), 0
        for x, tg in dl:
            lr_f = (step + 1) / warm if step < warm else 0.5 * (1 + math.cos(math.pi * (step - warm) / max(total - warm, 1))) * 0.95 + 0.05
            for g in opt.param_groups:
                g["lr"] = g["base_lr"] * lr_f
            x = x.to(device, non_blocking=True)
            tg = [t.to(device) for t in tg]
            loss, parts = compute_loss(model(x), tg)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 10.0)
            opt.step()
            ema.update(model)
            step += 1
            agg["loss"] += float(loss.detach()); n += 1
            for k in ("cls", "reg", "ctr"):
                agg[k] += parts[k]
        row = {k: v / max(n, 1) for k, v in agg.items()}
        row.update(epoch=ep, lr=opt.param_groups[1]["lr"], time_s=round(time.time() - t0, 1))
        if ep % a.eval_every == 0 or ep == a.epochs:
            m = evaluate(ema.ema, val_ds, device, conf_thr=a.conf)
            row.update(m)
            fit = 0.1 * m["mAP50"] + 0.9 * m["mAP50_95"]
            ck = dict(model={k: v.cpu() for k, v in ema.ema.state_dict().items()}, cfg=model.cfg, imgsz=a.imgsz,
                      epoch=ep, metrics=m, args=vars(a))
            torch.save(ck, out / "last.pt")
            if fit > best:
                best = fit
                torch.save(ck, out / "best.pt")
                (out / "metrics.json").write_text(json.dumps({"epoch": ep, **m}, indent=2))
        print(" ".join(f"{k}={row[k]:.4g}" if isinstance(row.get(k), float) else f"{k}={row.get(k)}"
                       for k in fields if k in row), flush=True)
        with open(out / "results.csv", "a", newline="") as f:
            csv.writer(f).writerow([row.get(k, "") for k in fields])
    print(f"best: {json.loads((out / 'metrics.json').read_text())}\nsaved {out / 'best.pt'}")


if __name__ == "__main__":
    main()
