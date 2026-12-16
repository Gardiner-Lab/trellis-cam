"""Train LeafNet: Mask R-CNN with a DenseNet-121 + FPN backbone, one instance per leaf.

    .venv-train/bin/python desktop/trellis_leaves/train.py EXPORT --out runs/leaves

EXPORT is an unzipped CVAT export of the leaf project in "COCO 1.0" format with images:
    annotations/instances_Train.json, annotations/instances_Test.json, images/...
Tasks made by cvat_tasks.py carry the subset Train or Test, so the export is already split by
held-out pots. The Test subset is never trained on; it is scored after every epoch (leaf
precision/recall at mask IoU 0.5 and the mean error of the leaf count per crop) and the best
epoch is kept as OUT/leafnet.pt.

Everything is torch + torchvision (BSD). ImageNet weights for DenseNet-121 are downloaded once.
"""
from __future__ import annotations

import argparse
import json
import os
import random
from pathlib import Path

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

import cv2
import numpy as np
import torch
import torchvision
from torchvision.models.detection import MaskRCNN
from torchvision.models.detection.anchor_utils import AnchorGenerator
from torchvision.models.detection.backbone_utils import BackboneWithFPN

SIZE = 512  # crops are square; the network sees them at SIZE x SIZE


def build_model(pretrained: bool = True, size: int = SIZE) -> MaskRCNN:
    weights = torchvision.models.DenseNet121_Weights.IMAGENET1K_V1 if pretrained else None
    feats = torchvision.models.densenet121(weights=weights).features
    backbone = BackboneWithFPN(
        feats, return_layers={"denseblock1": "0", "denseblock2": "1", "denseblock3": "2", "denseblock4": "3"},
        in_channels_list=[256, 512, 1024, 1024], out_channels=256)
    # Leaves are small: one anchor size per level, from 16 px at stride 4 upwards.
    anchors = AnchorGenerator(sizes=((16,), (32,), (64,), (128,), (256,)), aspect_ratios=((0.5, 1.0, 2.0),) * 5)
    return MaskRCNN(backbone, num_classes=2, rpn_anchor_generator=anchors, min_size=size, max_size=size,
                    box_detections_per_img=60)


def load_coco(path: Path, image_root: Path) -> list:
    """[(image path, [polygon list per leaf])] from one COCO instances file."""
    d = json.load(open(path))
    subset = path.stem.split("_", 1)[-1]
    index = {}  # by base name, only as a fallback and only where the name is unique
    for p in image_root.rglob("*"):
        if p.suffix.lower() in (".jpg", ".jpeg", ".png"):
            index[p.name] = None if p.name in index else p
    by_img = {}
    for a in d["annotations"]:
        if isinstance(a.get("segmentation"), dict):
            raise SystemExit(f"{path}: found a brush/RLE mask; export polygons (trace with the polygon tool)")
        if a.get("segmentation"):
            by_img.setdefault(a["image_id"], []).append(a["segmentation"])
    out = []
    for im in d["images"]:
        name = im["file_name"]
        p = next((c for c in (image_root / name, image_root / subset / name,
                              image_root / subset / Path(name).name) if c.is_file()), None)
        p = p or index.get(Path(name).name)
        if p is None:
            raise SystemExit(f"{path}: image {im['file_name']} not found under {image_root}")
        out.append((p, by_img.get(im["id"], [])))
    return out


def find_subsets(export: Path) -> dict:
    """{'train': items, 'test': items} from annotations/instances_<Subset>.json."""
    subsets = {}
    for f in sorted((export / "annotations").glob("instances_*.json")):
        subsets[f.stem.split("_", 1)[1].lower()] = load_coco(f, export / "images")
    if "train" not in subsets:
        raise SystemExit(f"no annotations/instances_Train.json in {export} (found: {sorted(subsets)})")
    return subsets


class Leaves(torch.utils.data.Dataset):
    def __init__(self, items, train: bool, size: int = SIZE):
        self.items, self.train, self.size = items, train, size

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        path, leaves = self.items[i]
        img = cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB)
        h, w = img.shape[:2]
        masks = np.zeros((len(leaves), h, w), np.uint8)
        for k, polys in enumerate(leaves):
            cv2.fillPoly(masks[k], [np.array(p, np.float32).reshape(-1, 2).round().astype(np.int32) for p in polys], 1)
        s = self.size
        img = cv2.resize(img, (s, s), interpolation=cv2.INTER_LINEAR)
        masks = np.stack([cv2.resize(m, (s, s), interpolation=cv2.INTER_NEAREST) for m in masks]) if len(masks) \
            else np.zeros((0, s, s), np.uint8)
        if self.train:  # the camera looks straight down: any flip or quarter turn is a valid view
            k = random.randrange(4)
            img, masks = np.rot90(img, k), np.rot90(masks, k, axes=(1, 2))
            if random.random() < 0.5:
                img, masks = img[:, ::-1], masks[:, :, ::-1]
            img = np.clip(img.astype(np.float32) * random.uniform(0.75, 1.25) + random.uniform(-15, 15), 0, 255)
        masks = np.ascontiguousarray(masks)
        keep = [k for k in range(len(masks)) if masks[k].sum() >= 4]
        boxes = []
        for k in keep:
            ys, xs = np.nonzero(masks[k])
            boxes.append([xs.min(), ys.min(), xs.max() + 1, ys.max() + 1])
        target = {"boxes": torch.tensor(boxes, dtype=torch.float32).reshape(-1, 4),
                  "labels": torch.ones(len(keep), dtype=torch.int64),
                  "masks": torch.from_numpy(masks[keep])}
        x = torch.from_numpy(np.ascontiguousarray(img, dtype=np.float32) / 255).permute(2, 0, 1)
        return x, target


def match(pred: np.ndarray, true: np.ndarray, iou_thr: float = 0.5) -> int:
    """Greedy one-to-one matches between predicted and traced masks (both N x H x W bool)."""
    if not len(pred) or not len(true):
        return 0
    p, t = pred.reshape(len(pred), -1).astype(np.float32), true.reshape(len(true), -1).astype(np.float32)
    inter = p @ t.T
    iou = inter / (p.sum(1)[:, None] + t.sum(1)[None] - inter + 1e-9)
    n = 0
    for i in range(len(pred)):  # predictions arrive sorted by score
        j = int(iou[i].argmax())
        if iou[i, j] >= iou_thr:
            n += 1
            iou[:, j] = 0
    return n


@torch.no_grad()
def evaluate(model, loader, device, score_thr: float = 0.5) -> dict:
    model.eval()
    tp = n_pred = n_true = 0
    count_err = []
    for xs, targets in loader:
        for out, t in zip(model([x.to(device) for x in xs]), targets):
            keep = out["scores"].cpu() >= score_thr
            pred = (out["masks"].cpu()[keep, 0] >= 0.5).numpy()
            true = t["masks"].numpy().astype(bool)
            tp += match(pred, true)
            n_pred += len(pred)
            n_true += len(true)
            count_err.append(abs(len(pred) - len(true)))
    p, r = tp / max(n_pred, 1), tp / max(n_true, 1)
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(2 * p * r / max(p + r, 1e-9), 4),
            "count_mae": round(float(np.mean(count_err)), 3) if count_err else None, "leaves": n_true}


def pick_device(name: str) -> torch.device:
    if name != "auto":
        return torch.device(name)
    return torch.device("cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export", type=Path)
    ap.add_argument("--out", type=Path, default=Path("runs/leaves"))
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--size", type=int, default=SIZE)
    ap.add_argument("--device", default="auto")
    ap.add_argument("--no-pretrained", action="store_true")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    random.seed(a.seed)
    torch.manual_seed(a.seed)
    sub = find_subsets(a.export)
    train = [it for it in sub["train"] if it[1]]  # untraced crops would teach "no leaves here"
    test = [it for it in sub.get("test", []) if it[1]]
    print(f"train: {len(train)} traced crops ({len(sub['train']) - len(train)} untraced skipped), test: {len(test)}")
    if not train:
        raise SystemExit("no traced crops in the Train subset")
    collate = lambda b: tuple(zip(*b))
    dl = torch.utils.data.DataLoader(Leaves(train, True, a.size), a.batch, shuffle=True, collate_fn=collate)
    dl_test = torch.utils.data.DataLoader(Leaves(test, False, a.size), a.batch, collate_fn=collate) if test else None
    device = pick_device(a.device)
    model = build_model(not a.no_pretrained, a.size).to(device)
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=a.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, a.lr, total_steps=a.epochs * len(dl), pct_start=0.1)
    a.out.mkdir(parents=True, exist_ok=True)
    best, log = None, []
    for ep in range(1, a.epochs + 1):
        model.train()
        tot = 0.0
        for xs, targets in dl:
            losses = model([x.to(device) for x in xs], [{k: v.to(device) for k, v in t.items()} for t in targets])
            loss = sum(losses.values())
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 10.0)
            opt.step()
            sched.step()
            tot += loss.item()
        row = {"epoch": ep, "loss": round(tot / len(dl), 4)}
        if dl_test:
            row.update(evaluate(model, dl_test, device))
        score = (row.get("f1", 0.0), -row["loss"])  # equal F1 (or no test set): lower loss wins
        if best is None or score > best:
            best = score
            torch.save({"model": model.state_dict(), "size": a.size, "epoch": ep, "metrics": row}, a.out / "leafnet.pt")
        log.append(row)
        print(row, flush=True)
        (a.out / "log.json").write_text(json.dumps(log, indent=1))
    print(f"best kept in {a.out / 'leafnet.pt'}")


if __name__ == "__main__":
    main()
