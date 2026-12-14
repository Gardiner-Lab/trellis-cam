"""SAM 3 / SAM 3.1 text-prompted concept segmentation (per frame; identity comes from our tracker).

Needs the separate ``.venv-sam`` environment (Python >= 3.12, PyTorch >= 2.7 with CUDA, the
``sam3`` package) and the gated Hugging Face weights -- see README.md.

Memory strategy for small GPUs (GTX 1650, 4 GB): the model is stored in fp16 on the GPU (~1.7 GB
instead of ~3.4 GB fp32) and run under fp16 autocast (Turing has no bf16). The processor resizes
every input to the model's native 1008x1008, then upsamples each mask to the size of the image it
was given, so we hand it a working image capped at ``work_max_side`` and upsample each mask crop
to full resolution on the CPU. Optional tiling runs the model on overlapping crops of the full
frame for plants that are too small at 1008 px. On CUDA OOM the frame is retried at a smaller
working size, then the model falls back to the CPU (fp32) with a warning.

Why not SAM 3's video predictor? It keeps every frame and a per-object memory bank on the GPU
(too big for 4 GB with hundreds of 12 MP frames taken 10 minutes apart), and the SAM 3.1
multiplex predictor requires CUDA + FlashAttention-3 (Hopper). Plants barely move between frames,
so per-frame segmentation + Hungarian/cell tracking is both cheaper and adequate.
"""
from __future__ import annotations

import gc
import os
import sys
import time
import warnings
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np

from ..core import Detection, overlap
from . import Backend

HF_SOURCES = {"sam3.1": ("facebook/sam3.1", "sam3.1_multiplex.pt"), "sam3": ("facebook/sam3", "sam3.pt")}


class WeightsUnavailable(RuntimeError):
    pass


def fetch_checkpoint(version: str) -> str:
    """Download (or find in the HF cache) a checkpoint. Raises WeightsUnavailable with the reason
    (gated repo not accepted / not logged in) without ever touching token files ourselves."""
    from huggingface_hub import hf_hub_download
    from huggingface_hub.utils import GatedRepoError, HfHubHTTPError, RepositoryNotFoundError
    repo, fname = HF_SOURCES[version]
    try:
        hf_hub_download(repo, "config.json")
        return hf_hub_download(repo, fname)
    except GatedRepoError as e:
        raise WeightsUnavailable(f"{repo} is gated: accept the licence on https://huggingface.co/{repo} "
                                 f"and log in with 'hf auth login' ({type(e).__name__})")
    except RepositoryNotFoundError as e:
        raise WeightsUnavailable(f"{repo}: not found or no access (log in with 'hf auth login') "
                                 f"({type(e).__name__})")
    except HfHubHTTPError as e:
        raise WeightsUnavailable(f"{repo}: download failed: {e}")


def mask_nms(dets: List[Detection], iou_thr: float = 0.5, contain_thr: float = 0.85) -> List[Detection]:
    """Greedy NMS on masks (highest score first): drop a detection if it overlaps an already kept
    one by IoU > iou_thr, or if either mask lies mostly (> contain_thr) inside the other. Parts of
    one plant that survive are united by the tracker (multi_part)."""
    order = sorted(dets, key=lambda d: (-d.score, -d.area))
    kept: List[Detection] = []
    areas = {}
    for d in order:
        a = areas.setdefault(id(d), d.area)
        if not a:
            continue
        drop = False
        for k in kept:
            inter = overlap(d, k)
            if not inter:
                continue
            ka = areas[id(k)]
            if inter / float(a + ka - inter) > iou_thr or inter / float(min(a, ka)) > contain_thr:
                drop = True  # duplicate, or one mask nested in the other: keep the higher score
                break
        if not drop:
            kept.append(d)
    return kept


def tile_grid(W: int, H: int, rows: int, cols: int, overlap: float) -> List[Tuple[int, int, int, int]]:
    tw, th = W / cols, H / rows
    ox, oy = tw * overlap, th * overlap
    out = []
    for r in range(rows):
        for c in range(cols):
            x0 = int(max(0, c * tw - ox)); x1 = int(min(W, (c + 1) * tw + ox))
            y0 = int(max(0, r * th - oy)); y1 = int(min(H, (r + 1) * th + oy))
            out.append((x0, y0, x1, y1))
    return out


class Sam3Backend(Backend):
    name = "sam3"
    OPTIONS = ("prompts", "score_threshold", "checkpoint", "device", "tile", "tile_overlap", "fp16",
               "work_max_side", "min_area_px", "nms_iou", "resolution")

    def __init__(self, prompts: Sequence[str] = ("seedling", "plant"), score_threshold: float = 0.4,
                 checkpoint: str = "auto", device: str = "auto", tile=None, tile_overlap: float = 0.15,
                 fp16: bool = True, work_max_side: int = 1344, min_area_px: Optional[int] = None,
                 nms_iou: float = 0.5, resolution: int = 1008):
        import torch  # noqa: F401  (fail early with ImportError outside .venv-sam)
        self.torch = torch
        self.prompts = [p for p in prompts if p]
        self.score_threshold = float(score_threshold)
        self.checkpoint = checkpoint
        self.want_device = device
        self.tile = tile
        self.tile_overlap = float(tile_overlap)
        self.fp16 = bool(fp16)
        self.work_max_side = int(work_max_side)
        self.min_area_px = min_area_px
        self.nms_iou = float(nms_iou)
        self.resolution = int(resolution)
        self.last_info = {}
        self.version = None
        self.weights_path = None
        self.load_notes: List[str] = []
        self._load()

    # -- model ------------------------------------------------------------------------------

    def _resolve_weights(self) -> Tuple[str, str]:
        ck = self.checkpoint or "auto"
        if ck not in ("auto", "sam3", "sam3.1"):
            p = Path(ck)
            if not p.is_file():
                raise WeightsUnavailable(f"checkpoint file not found: {p}")
            return ("sam3.1" if "3.1" in p.name or "multiplex" in p.name else "sam3"), str(p)
        errors = []
        for v in (["sam3.1", "sam3"] if ck == "auto" else [ck]):
            try:
                return v, fetch_checkpoint(v)
            except WeightsUnavailable as e:
                errors.append(str(e))
        raise WeightsUnavailable("; ".join(errors))

    def _build(self, version: str, path: str, device: str):
        from sam3.model_builder import build_sam3_image_model
        torch = self.torch
        model = None
        if version == "sam3.1":
            # the 3.1 checkpoint is a multiplex *video* model; its detector may load into the image
            # model. Try strictly first, otherwise report and fall back to SAM 3 weights.
            try:
                model = build_sam3_image_model(device="cpu", checkpoint_path=path, load_from_HF=False)
            except Exception as e:  # noqa: BLE001 - surfaced in run.json
                self.load_notes.append(f"SAM 3.1 checkpoint did not load into the image model ({type(e).__name__}: "
                                       f"{str(e)[:300]}); falling back to SAM 3 weights")
                version, path = "sam3", fetch_checkpoint("sam3")
        if model is None:
            model = build_sam3_image_model(device="cpu", checkpoint_path=path, load_from_HF=False)
        model.eval()
        if device == "cuda" and self.fp16:
            model = model.half()
        model = model.to(device)
        return version, path, model

    def _load(self) -> None:
        torch = self.torch
        dev = self.want_device
        if dev in (None, "auto"):
            dev = "cuda" if torch.cuda.is_available() else "cpu"
        if dev == "cuda" and not torch.cuda.is_available():
            warnings.warn("CUDA not available; using the CPU")
            dev = "cpu"
        self.version, self.weights_path = self._resolve_weights()
        try:
            self.version, self.weights_path, self.model = self._build(self.version, self.weights_path, dev)
        except torch.cuda.OutOfMemoryError:
            self._free()
            warnings.warn("model does not fit on the GPU; using the CPU (slow)")
            dev = "cpu"
            self.version, self.weights_path, self.model = self._build(self.version, self.weights_path, dev)
        self.device = dev
        self._make_processor()

    def _make_processor(self) -> None:
        from sam3.model.sam3_image_processor import Sam3Processor
        self.processor = Sam3Processor(self.model, resolution=self.resolution, device=self.device,
                                       confidence_threshold=self.score_threshold)

    def _to_cpu(self) -> None:
        print("WARNING: falling back to the CPU (fp32) for the rest of this run - this is slow", file=sys.stderr)
        self.model = self.model.float().to("cpu")
        self.device = "cpu"
        self._free()
        self._make_processor()

    def _free(self) -> None:
        gc.collect()
        if self.torch.cuda.is_available():
            self.torch.cuda.empty_cache()

    def describe(self) -> dict:
        return {"backend": self.name, "model": self.version, "weights": Path(self.weights_path).name if self.weights_path else None,
                "weights_path": self.weights_path, "prompts": self.prompts,
                "score_threshold": self.score_threshold, "tile": self.tile if not isinstance(self.tile, tuple) else list(self.tile),
                "tile_overlap": self.tile_overlap, "fp16": self.fp16, "work_max_side": self.work_max_side,
                "resolution": self.resolution, "nms_iou": self.nms_iou, "device": self.device,
                "torch": self.torch.__version__, "load_notes": self.load_notes}

    # -- inference --------------------------------------------------------------------------

    def _run_region(self, rgb: np.ndarray, work_max: int) -> List[Tuple[np.ndarray, float, str, Tuple[float, float, float, float]]]:
        """Run all prompts on one RGB region. Returns (prob map at work res, score, prompt, box)."""
        from PIL import Image
        torch = self.torch
        h, w = rgb.shape[:2]
        f = min(1.0, work_max / float(max(h, w)))
        if f < 1:
            rgb = cv2.resize(rgb, (max(1, round(w * f)), max(1, round(h * f))), interpolation=cv2.INTER_AREA)
        pil = Image.fromarray(rgb)
        out = []
        use_amp = self.device == "cuda" and self.fp16
        with torch.inference_mode(), torch.autocast("cuda", dtype=torch.float16, enabled=use_amp):
            state = self.processor.set_image(pil)
            for prompt in self.prompts:
                res = self.processor.set_text_prompt(prompt=prompt, state=state)
                probs = res["masks_logits"]
                if probs is None or len(probs) == 0:
                    self.processor.reset_all_prompts(state)
                    continue
                probs = probs[:, 0].to(torch.float16).cpu().numpy()
                scores = res["scores"].float().cpu().numpy()
                boxes = res["boxes"].float().cpu().numpy()
                for k in range(len(scores)):
                    out.append((probs[k], float(scores[k]), prompt, tuple(boxes[k] / f)))
                self.processor.reset_all_prompts(state)
            del state
        return [(p, s, pr, b) for p, s, pr, b in out], f

    def _detections(self, image_bgr: np.ndarray, work_max: int) -> List[Detection]:
        H, W = image_bgr.shape[:2]
        if self.tile is None:
            regions = [(0, 0, W, H)]
        else:
            rows, cols = self.tile if isinstance(self.tile, tuple) else (
                max(1, round(H / 2048)), max(1, round(W / 2048)))
            regions = tile_grid(W, H, rows, cols, self.tile_overlap) if rows * cols > 1 else [(0, 0, W, H)]
        dets: List[Detection] = []
        for (x0, y0, x1, y1) in regions:
            rgb = cv2.cvtColor(image_bgr[y0:y1, x0:x1], cv2.COLOR_BGR2RGB)
            results, f = self._run_region(rgb, work_max)
            rh, rw = y1 - y0, x1 - x0
            for prob, score, prompt, box in results:
                if score < self.score_threshold:
                    continue
                ph, pw = prob.shape
                bx0, by0, bx1, by1 = box
                # crop the probability map around the box (+margin), upsample that crop only
                m = 4
                cx0 = int(max(0, np.floor(bx0 * f) - m)); cy0 = int(max(0, np.floor(by0 * f) - m))
                cx1 = int(min(pw, np.ceil(bx1 * f) + m)); cy1 = int(min(ph, np.ceil(by1 * f) + m))
                if cx1 <= cx0 or cy1 <= cy0:
                    continue
                sub = prob[cy0:cy1, cx0:cx1].astype(np.float32)
                fx0, fy0 = int(round(cx0 / f)), int(round(cy0 / f))
                fx1, fy1 = min(rw, int(round(cx1 / f))), min(rh, int(round(cy1 / f)))
                if fx1 <= fx0 or fy1 <= fy0:
                    continue
                up = cv2.resize(sub, (fx1 - fx0, fy1 - fy0), interpolation=cv2.INTER_LINEAR) if f < 1 else sub[:fy1 - fy0, :fx1 - fx0]
                mask = up > 0.5
                if not mask.any():
                    continue
                d = Detection(x0 + fx0, y0 + fy0, mask, score, prompt).tight()
                if len(regions) > 1:  # drop masks cut by an inner tile edge (the overlap tile has them whole)
                    e = 2
                    if (d.x0 <= x0 + e and x0 > 0) or (d.y0 <= y0 + e and y0 > 0) or \
                            (d.x1 >= x1 - e and x1 < W) or (d.y1 >= y1 - e and y1 < H):
                        continue
                if self.min_area_px and d.area < self.min_area_px:
                    continue
                dets.append(d)
            del results
        return mask_nms(dets, self.nms_iou)

    def segment(self, image_bgr: np.ndarray) -> List[Detection]:
        torch = self.torch
        t0 = time.perf_counter()
        info = {"retries": 0}
        if self.device == "cuda":
            torch.cuda.reset_peak_memory_stats()
        work = self.work_max_side
        while True:
            try:
                dets = self._detections(image_bgr, work)
                break
            except torch.cuda.OutOfMemoryError:
                self._free()
                info["retries"] += 1
                if self.device == "cuda" and work > 800:
                    work = int(work * 0.75)
                    print(f"WARNING: CUDA out of memory; retrying at working size {work}px", file=sys.stderr)
                    continue
                if self.device == "cuda":
                    self._to_cpu()
                    info["fell_back_to_cpu"] = True
                    work = self.work_max_side
                    continue
                raise
        info.update(device=self.device, elapsed_s=round(time.perf_counter() - t0, 3), work_max_side=work,
                    n_detections=len(dets), model=self.version)
        if self.device == "cuda":
            info["max_vram_mb"] = round(torch.cuda.max_memory_allocated() / 2 ** 20, 1)
            info["max_vram_reserved_mb"] = round(torch.cuda.max_memory_reserved() / 2 ** 20, 1)
        self.last_info = info
        self._free()
        return dets

    def close(self) -> None:
        self.model = None
        self.processor = None
        self._free()
