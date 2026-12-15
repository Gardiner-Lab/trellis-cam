"""SAM 3 / SAM 3.1 text-prompted concept segmentation (per frame; identity comes from our tracker).

Needs the separate ``.venv-sam`` environment (Python >= 3.12, PyTorch >= 2.7 with CUDA, the
``sam3`` package) and the gated Hugging Face weights -- see README.md.

Memory strategy for small GPUs (GTX 1650, 4 GB): the model is stored in fp16 on the GPU (~1.7 GB
instead of ~3.4 GB fp32) and run under fp16 autocast (Turing has no bf16). The processor resizes
every input to the model's native 1008x1008, then upsamples each mask to the size of the image it
was given, so we hand it a working image capped at ``work_max_side`` and upsample each mask crop
to full resolution on the CPU. The pipeline hands it the tray crop (not the whole frame), and
``tile="auto"`` splits that crop into overlapping tiles when a 1 cm seedling would otherwise have
< 40 px at the model input (from the frame's mm/px; resolution.plan_tiles). Tiles run one after
the other, so VRAM per tile is that of one 1008 px pass. On CUDA OOM the frame is retried at a
smaller working size (which re-plans to more tiles), then the model falls back to the CPU (fp32)
with a warning.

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


GATED_HELP = ("accept the licence on https://huggingface.co/{repo} (signed in, wait until access is granted), "
              "then log in from the repo root with: .venv-sam\\Scripts\\hf auth login")


def fetch_checkpoint(version: str) -> str:
    """Download (or find in the HF cache) a checkpoint; returns its local path.

    Raises WeightsUnavailable with the reason and the user's next step (accept the gated licence,
    log in) on gated/401/403/not-found errors. Never reads or sends tokens itself: huggingface_hub
    uses whatever login the user has made."""
    import importlib
    from huggingface_hub import hf_hub_download
    try:
        errors = importlib.import_module("huggingface_hub.errors")
    except ImportError:  # older huggingface_hub
        errors = importlib.import_module("huggingface_hub.utils")
    gated = getattr(errors, "GatedRepoError", ())
    notfound = getattr(errors, "RepositoryNotFoundError", ())
    httperr = getattr(errors, "HfHubHTTPError", ())
    repo, fname = HF_SOURCES[version]
    try:
        hf_hub_download(repo, "config.json")
        return hf_hub_download(repo, fname)
    except gated as e:  # subclass of RepositoryNotFoundError: check first
        raise WeightsUnavailable(f"{repo} is gated and this account has no access: "
                                 + GATED_HELP.format(repo=repo) + f" ({type(e).__name__})") from e
    except notfound as e:
        raise WeightsUnavailable(f"{repo}: 401/not found (not logged in, or no access): "
                                 + GATED_HELP.format(repo=repo) + f" ({type(e).__name__})") from e
    except httperr as e:
        status = getattr(getattr(e, "response", None), "status_code", None)
        if status in (401, 403):
            raise WeightsUnavailable(f"{repo}: HTTP {status}: " + GATED_HELP.format(repo=repo)) from e
        raise WeightsUnavailable(f"{repo}: download failed: {e}") from e
    except OSError as e:  # offline and not cached
        raise WeightsUnavailable(f"{repo}: download failed (offline and not in the HF cache?): {e}") from e


def import_sam3():
    """Import the sam3 image-model API on platforms without Triton (Windows).

    sam3 imports ``triton`` at module level in exactly one module on the image-model import path,
    ``sam3.model.edt`` (a GPU distance transform used only by the video tracker). Triton has no
    official Windows build, so when it is missing that one sam3 module is pre-registered with a
    replacement whose ``edt_triton`` raises if ever called. ``triton`` itself is never faked (torch
    caches whether triton exists). sam3's mask NMS would also fall back to a Triton kernel on CUDA
    without the optional ``torch_generic_nms`` extension, so it is routed to sam3's own CPU code.
    Returns (build_sam3_image_model, Sam3Processor, notes)."""
    import importlib
    import importlib.util
    import types
    notes = []
    have_triton = importlib.util.find_spec("triton") is not None
    if not have_triton and "sam3.model.edt" not in sys.modules:
        edt = types.ModuleType("sam3.model.edt")

        def edt_triton(data):
            raise RuntimeError("sam3.model.edt needs Triton (video tracker only); not available here")
        edt.edt_triton = edt_triton
        sys.modules["sam3.model.edt"] = edt
        notes.append("triton not installed: sam3.model.edt (video tracker only) replaced by a stub")
    mb = importlib.import_module("sam3.model_builder")
    proc = importlib.import_module("sam3.model.sam3_image_processor")
    # sam3's fused MLP (perflib.fused.addmm_act, used by the ViT backbone) always casts to bfloat16.
    # Turing GPUs (GTX 16xx/RTX 20xx) have no bf16 hardware and the CPU path then mixes dtypes,
    # so use the plain equivalent act(linear(x)) in the layer's own dtype.
    import torch
    import torch.nn.functional as F

    def addmm_act(activation, linear, mat1):
        w = linear.weight
        y = F.linear(mat1.to(w.dtype), w, None if linear.bias is None else linear.bias.to(w.dtype))
        if activation in (F.relu, torch.nn.ReLU):
            return F.relu(y)
        if activation in (F.gelu, torch.nn.GELU):
            return F.gelu(y)
        raise ValueError(f"Unexpected activation {activation}")
    for name in ("sam3.perflib.fused", "sam3.model.vitdet"):
        mod = sys.modules.get(name)
        if mod is not None and hasattr(mod, "addmm_act"):
            mod.addmm_act = addmm_act
    notes.append("sam3 fused bf16 MLP replaced by act(linear(x)) in the model dtype (no bf16 on Turing/CPU)")
    if not have_triton:
        nms = importlib.import_module("sam3.perflib.nms")
        if not getattr(nms, "GENERIC_NMS_AVAILABLE", True):
            _cpu = nms.generic_nms_cpu

            def generic_nms(ious, scores, iou_threshold=0.5, **_kw):
                return _cpu(ious, scores, iou_threshold).to(scores.device)
            nms.generic_nms = generic_nms
            notes.append("sam3 mask NMS runs on the CPU (no Triton / torch_generic_nms)")
    return mb.build_sam3_image_model, proc.Sam3Processor, notes


def _fp32_forward(fwd):
    import torch

    def run(x, *a, **k):
        with torch.autocast("cuda", enabled=False):
            return fwd(x.float(), *a, **k)
    return run


def to_fp16(model):
    """Store the model in fp16 for small GPUs, except: convolutions (fp32, see below) and the parts
    sam3 runs with autocast disabled (the DETR-style decoder FFNs, written for bf16 GPUs). Any
    remaining Linear input whose dtype does not match the layer is cast (a no-op when they match)."""
    import torch
    model = model.half()
    # GTX 16xx (TU116/TU117) cuDNN fp16 convolutions can return NaN/Inf (found here in the FPN neck,
    # the same issue that forces --no-half for Stable Diffusion on these cards): run all convs in fp32.
    for m in model.modules():
        if isinstance(m, (torch.nn.Conv1d, torch.nn.Conv2d, torch.nn.ConvTranspose2d)):
            m.float()
            m.forward = _fp32_forward(m.forward)
    for m in model.modules():
        if hasattr(m, "forward_ffn"):
            for name in ("linear1", "linear2"):
                lin = getattr(m, name, None)
                if lin is not None:
                    lin.float()

    def _cast(mod, args):
        if args and torch.is_tensor(args[0]) and args[0].is_floating_point() and args[0].dtype != mod.weight.dtype:
            return (args[0].to(mod.weight.dtype),) + tuple(args[1:])
        return None
    for m in model.modules():
        if isinstance(m, torch.nn.Linear) and m.weight is not None:
            m.register_forward_pre_hook(_cast)
    return model


def move_caches(model, device):
    """sam3 precomputes some tensors on "cuda" at construction and keeps them as plain attributes
    (position-encoding ``cache`` dicts, decoder ``coord_cache`` / ``compilable_cord_cache``), which
    ``model.to()`` does not move. Relocate them so CPU inference (or the CPU fallback) works."""
    import torch

    def mv(v):
        if torch.is_tensor(v):
            return v.to(device)
        if isinstance(v, tuple):
            return tuple(mv(x) for x in v)
        if isinstance(v, list):
            return [mv(x) for x in v]
        if isinstance(v, dict):
            return {k: mv(x) for k, x in v.items()}
        return v
    for m in model.modules():
        for name in ("cache", "coord_cache", "compilable_cord_cache"):
            v = m.__dict__.get(name)
            if v is not None:
                m.__dict__[name] = mv(v)
    return model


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
                 fp16: bool = True, work_max_side: int = 1008, min_area_px: Optional[int] = None,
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
        self._non_finite = 0
        self.mm_per_px = None
        self.frame_size = None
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
        build_sam3_image_model = self._api[0]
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
            model = to_fp16(model)
            self.load_notes.append("fp16 weights; convolutions and decoder FFNs kept in fp32 "
                                   "(cuDNN fp16 convs gave NaN on GTX 16xx)")
        model = move_caches(model.to(device), device)
        return version, path, model

    def _load(self) -> None:
        torch = self.torch
        dev = self.want_device
        if dev in (None, "auto"):
            dev = "cuda" if torch.cuda.is_available() else "cpu"
        if dev == "cuda" and not torch.cuda.is_available():
            warnings.warn("CUDA not available; using the CPU")
            dev = "cpu"
        self.version, self.weights_path = self._resolve_weights()  # fail fast (gated) before the slow import
        self._api = import_sam3()
        self.load_notes.extend(self._api[2])
        try:
            self.version, self.weights_path, self.model = self._build(self.version, self.weights_path, dev)
        except torch.cuda.OutOfMemoryError:
            self._free()
            warnings.warn("model does not fit on the GPU; using the CPU (slow)")
            dev = "cpu"
            self.version, self.weights_path, self.model = self._build(self.version, self.weights_path, dev)
        self.device = dev
        if dev == "cuda":
            self._cap_vram()
        self._make_processor()

    def _cap_vram(self) -> None:
        """Keep PyTorch inside physical VRAM (minus ~350 MB for the desktop). On Windows the NVIDIA
        driver otherwise silently spills into shared system memory ("sysmem fallback"), which is
        10x slower than an OOM + retry at a smaller working size."""
        try:
            total = self.torch.cuda.get_device_properties(0).total_memory
            frac = max(0.5, min(0.95, (total - 350 * 2 ** 20) / float(total)))
            self.torch.cuda.set_per_process_memory_fraction(frac, 0)
            self.vram_cap_mb = round(total * frac / 2 ** 20)
        except Exception as e:  # noqa: BLE001
            self.load_notes.append(f"could not cap VRAM: {e}")

    def _make_processor(self) -> None:
        Sam3Processor = self._api[1]
        self.processor = Sam3Processor(self.model, resolution=self.resolution, device=self.device,
                                       confidence_threshold=self.score_threshold)

    def _to_cpu(self) -> None:
        print("WARNING: falling back to the CPU (fp32) for the rest of this run - this is slow", file=sys.stderr)
        self.model = move_caches(self.model.float().to("cpu"), "cpu")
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
                "vram_cap_mb": getattr(self, "vram_cap_mb", None),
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
                if not np.isfinite(probs).all():  # fp16 trouble: report instead of silently losing masks
                    self._non_finite += 1
                    probs = np.nan_to_num(probs, nan=0.0, posinf=1.0, neginf=0.0)
                scores = res["scores"].float().cpu().numpy()
                boxes = res["boxes"].float().cpu().numpy()
                for k in range(len(scores)):
                    out.append((probs[k], float(scores[k]), prompt, tuple(boxes[k] / f)))
                self.processor.reset_all_prompts(state)
            del state
        return [(p, s, pr, b) for p, s, pr, b in out], f

    def regions(self, W: int, H: int, work_max: int) -> List[Tuple[int, int, int, int]]:
        """Tile boxes for a W x H input (records the plan in self.tile_plan)."""
        from ..resolution import input_scale, plan_tiles
        input_px = min(int(work_max), int(self.resolution))
        if self.tile is None:
            plan = {"rows": 1, "cols": 1, "reason": "tiling off"}
        elif isinstance(self.tile, (tuple, list)):
            plan = {"rows": int(self.tile[0]), "cols": int(self.tile[1]), "reason": "--tile RxC"}
        else:
            plan = plan_tiles(W, H, self.mm_per_px, input_px, self.tile_overlap)
        rows, cols = plan["rows"], plan["cols"]
        boxes = tile_grid(W, H, rows, cols, self.tile_overlap) if rows * cols > 1 else [(0, 0, W, H)]
        s = input_scale(boxes, input_px)
        self.tile_plan = dict(plan, n_tiles=len(boxes), input_px=input_px, input_scale=round(s, 4),
                              region=[int(W), int(H)])
        if self.mm_per_px:
            self.tile_plan["px_per_cm_effective"] = round(10.0 / self.mm_per_px * s, 2)
        return boxes

    def _detections(self, image_bgr: np.ndarray, work_max: int) -> List[Detection]:
        H, W = image_bgr.shape[:2]
        regions = self.regions(W, H, work_max)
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
        self._non_finite = 0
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
                    self.work_max_side = work  # keep it for the next frames (no repeated OOM)
                    print(f"WARNING: CUDA out of memory; retrying at working size {work}px", file=sys.stderr)
                    continue
                if self.device == "cuda":
                    self._to_cpu()
                    info["fell_back_to_cpu"] = True
                    work = self.work_max_side
                    continue
                raise
        if self._non_finite:
            info["non_finite_outputs"] = self._non_finite
            print("WARNING: SAM returned non-finite (NaN/Inf) masks on this frame; try --fp32 or --device cpu",
                  file=sys.stderr)
        info.update(device=self.device, elapsed_s=round(time.perf_counter() - t0, 3), work_max_side=work,
                    n_detections=len(dets), model=self.version)
        plan = getattr(self, "tile_plan", None) or {}
        info.update(tiles=plan, input_scale=plan.get("input_scale"))
        if plan.get("px_per_cm_effective"):
            info["px_per_cm_effective"] = plan["px_per_cm_effective"]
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
