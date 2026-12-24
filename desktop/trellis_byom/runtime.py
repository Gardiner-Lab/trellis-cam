"""A model folder, checked and ready to run: ``open_folder(folder) -> (Model or None, Report)``.

The only thing ever taken from a model folder and run is ``model.onnx``, loaded into onnxruntime
on the CPU, after onnxfile.problems() found nothing wrong with it. Sessions are kept (one per
model file) so that a picture after the first one starts at once; the number of threads one model
may use is bounded, so that the app stays responsive while a model runs.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np

from . import onnxfile, readers, schema

MODEL_FILE = "model.onnx"
META_FILE = "model.json"
SAMPLE_NAMES = ("sample.jpg", "sample.jpeg", "sample.png")
EXPECTED_FILE = "sample_expected.json"
LICENCE_NAMES = ("LICENSE", "LICENSE.txt", "LICENSE.md", "LICENCE", "LICENCE.txt", "LICENCE.md")
MAX_JSON_BYTES = 1024 * 1024
_SESSIONS: "OrderedDict[tuple, object]" = OrderedDict()
_SESSIONS_LOCK = threading.Lock()
MAX_SESSIONS = 3


def threads() -> int:
    try:
        n = int(os.environ.get("TRELLIS_BYOM_THREADS", "0"))
    except ValueError:
        n = 0
    return n if n > 0 else max(1, min(4, (os.cpu_count() or 2) // 2))


def sha256(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def onnxruntime_available() -> bool:
    try:
        import onnxruntime  # noqa: F401
        return True
    except ImportError:
        return False


def session_for(path: Path):
    """An onnxruntime session for the model file, from the cache when the file has not changed."""
    import onnxruntime as ort
    st = path.stat()
    k = (str(path.resolve()), st.st_size, st.st_mtime_ns)
    with _SESSIONS_LOCK:
        s = _SESSIONS.get(k)
        if s is not None:
            _SESSIONS.move_to_end(k)
            return s
    so = ort.SessionOptions()
    so.intra_op_num_threads = threads()
    so.inter_op_num_threads = 1
    so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    so.log_severity_level = 3
    so.add_session_config_entry("session.load_model_format", "ONNX")   # never the ORT format
    s = ort.InferenceSession(str(path), sess_options=so, providers=["CPUExecutionProvider"])
    with _SESSIONS_LOCK:
        _SESSIONS[k] = s
        while len(_SESSIONS) > MAX_SESSIONS:
            _SESSIONS.popitem(last=False)
    return s


def forget_sessions(folder: Optional[Path] = None) -> None:
    with _SESSIONS_LOCK:
        for k in list(_SESSIONS):
            if folder is None or Path(k[0]).parent == Path(folder).resolve():
                del _SESSIONS[k]


@dataclass
class Report:
    ok: bool = False
    problems: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    guessed: List[str] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    onnx: dict = field(default_factory=dict)
    files: List[dict] = field(default_factory=list)
    size: int = 0
    sha256: str = ""
    sample: Optional[str] = None
    expected: Optional[dict] = None
    licence_text: str = ""

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in ("ok", "problems", "warnings", "guessed", "meta", "onnx", "files", "size",
                                              "sha256", "sample", "expected", "licence_text")}


def _regular(p: Path) -> bool:
    return p.is_file() and not p.is_symlink()


class Model:
    """A checked model folder. ``run(bgr) -> readers.Result``."""

    def __init__(self, folder: Path, meta: dict, info: onnxfile.OnnxInfo, sha: str = ""):
        self.folder = Path(folder)
        self.meta = meta
        self.info = info
        self.sha256 = sha
        self.path = self.folder / MODEL_FILE

    @property
    def key(self) -> str:
        return f"{self.meta['id']}@{self.meta['version']}"

    def _input(self):
        t = next(t for t in self.info.inputs if t.name == self.meta["input"]["name"]) if self.meta["input"].get("name") \
            else self.info.inputs[0]
        rank = len(t.shape)
        layout = self.meta["input"].get("layout", "NCHW")
        batch = rank == 4
        ch_axis = (1 if batch else 0) if layout == "NCHW" else -1
        ch = t.shape[ch_axis] if rank >= 3 else 3
        return t, batch, ch if ch in (1, 3) else 3

    def run(self, bgr: np.ndarray) -> readers.Result:
        if bgr is None or bgr.ndim < 2:
            raise ValueError("the picture could not be read")
        if bgr.ndim == 2:
            bgr = cv2.cvtColor(bgr, cv2.COLOR_GRAY2BGR)
        elif bgr.shape[2] == 4:
            bgr = cv2.cvtColor(bgr, cv2.COLOR_BGRA2BGR)
        t0 = time.perf_counter()
        tin, batch, ch = self._input()
        x, tf = readers.prepare(bgr, self.meta["input"], ch, batch, tin.elem)
        sess = session_for(self.path)
        names = self.meta.get("outputs") or [o.name for o in sess.get_outputs()]
        outs = sess.run(names, {tin.name: x})
        res = readers.decode(self.meta["reader"], [np.asarray(o) for o in outs], names, tf, self.meta)
        res.ms = (time.perf_counter() - t0) * 1000
        return res

    def describe(self) -> dict:
        m = self.meta
        return {"key": self.key, "id": m["id"], "version": m["version"], "name": m["name"], "task": m["task"],
                "reader": m["reader"], "classes": m["classes"], "run_on": m["run_on"], "licence": m["licence"],
                "authors": m["authors"], "link": m["link"], "trained_on": m["trained_on"],
                "description": m["description"], "sha256": self.sha256}


def find_sample(folder: Path) -> Optional[Path]:
    for n in SAMPLE_NAMES:
        p = folder / n
        if _regular(p):
            return p
    return None


def read_image(path: Path) -> Optional[np.ndarray]:
    try:
        buf = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    return cv2.imdecode(buf, cv2.IMREAD_COLOR) if buf.size else None


def open_folder(folder: Path, hash_file: bool = True, max_bytes: Optional[int] = None) -> Tuple[Optional[Model], Report]:
    """Check a model folder: the files, model.json and the ONNX file. Nothing is run yet."""
    folder = Path(folder)
    rep = Report()
    if not folder.is_dir():
        rep.problems.append("The folder was not found.")
        return None, rep
    from . import sam                       # a prompted model: encoder.onnx + decoder.onnx (sam.py)
    if sam.is_sam_folder(folder):
        return sam.open_folder(folder, hash_file, max_bytes)
    mj, mo = folder / META_FILE, folder / MODEL_FILE
    for p, what in ((mo, "model.onnx (the model, exported to ONNX)"), (mj, "model.json (what the model is)")):
        if p.is_symlink():
            rep.problems.append(f"{p.name} is a link to another file; put the file itself in the folder.")
        elif not p.is_file():
            rep.problems.append(f"The folder has no {what}.")
    for p in sorted(folder.iterdir()):
        if _regular(p) and not p.name.startswith("."):
            rep.files.append({"name": p.name, "size": p.stat().st_size})
    info = None
    if _regular(mo):
        try:
            info = onnxfile.read(mo)
        except (onnxfile.OnnxFormatError, OSError, ValueError) as e:
            rep.problems.append(f"model.onnx is not an ONNX model the app can read ({e}).")
        if info is not None:
            rep.problems += onnxfile.problems(info, folder, max_bytes or onnxfile.env_max_bytes())
            rep.onnx = info.summary()
            rep.size = onnxfile.total_size(info, folder) if not rep.problems else info.size
    raw = None
    if _regular(mj):
        if mj.stat().st_size > MAX_JSON_BYTES:
            rep.problems.append("model.json is too big (over 1 MB).")
        else:
            raw, err = schema.load_json(mj.read_text(encoding="utf-8", errors="replace"))
            if err:
                rep.problems.append(err)
    if raw is not None:
        meta, P, W, G = schema.validate(raw, info)
        rep.meta, rep.guessed = meta, G
        rep.problems += P
        rep.warnings += W
    sample = find_sample(folder)
    rep.sample = sample.name if sample else None
    ex = folder / EXPECTED_FILE
    if _regular(ex) and ex.stat().st_size <= MAX_JSON_BYTES:
        d, err = schema.load_json(ex.read_text(encoding="utf-8", errors="replace"))
        if err:
            rep.warnings.append(err.replace("model.json", EXPECTED_FILE))
        else:
            rep.expected = d
    for n in LICENCE_NAMES:
        p = folder / n
        if _regular(p):
            rep.licence_text = p.read_text(encoding="utf-8", errors="replace")[:20000]
            break
    if not onnxruntime_available():
        rep.problems.append("This copy of the app cannot run models: onnxruntime is not installed "
                            "(pip install onnxruntime).")
    if rep.problems or info is None:
        return None, rep
    if hash_file:
        rep.sha256 = sha256(mo)
    rep.ok = True
    return Model(folder, rep.meta, info, rep.sha256), rep


def load_session(model: Model, rep: Report) -> bool:
    """Load the model into onnxruntime; a failure is a problem in the report."""
    if hasattr(model, "load_sessions"):     # a SAM model: two files (sam.SamModel)
        return model.load_sessions(rep)
    try:
        sess = session_for(model.path)
    except Exception as e:  # noqa: BLE001 - onnxruntime's own words, as a sentence
        rep.problems.append("onnxruntime could not load the model: " + str(e).strip().splitlines()[0][:400])
        rep.ok = False
        return False
    names = [o.name for o in sess.get_outputs()]
    if model.meta.get("outputs"):
        missing = [n for n in model.meta["outputs"] if n not in names]
        if missing:
            rep.problems.append("The model has no output named " + ", ".join(missing) + ".")
            rep.ok = False
            return False
    return True


def compare_expected(res: readers.Result, expected: dict) -> List[str]:
    """Differences between a result and sample_expected.json, as sentences (empty: as expected)."""
    out = []
    tol = expected.get("tolerance", 0.1)
    ctol = expected.get("count_tolerance", 0)
    for name, want in (expected.get("counts") or {}).items():
        got = res.counts.get(name)
        if got is None:
            out.append(f"expected {want} × {name}, but the model has no class {name}")
        elif abs(got - want) > ctol:
            out.append(f"expected {want} × {name}, found {got}")
    for name, want in (expected.get("class_areas") or {}).items():
        got = res.class_areas.get(name)
        if got is None:
            out.append(f"expected an area for {name}, but the model has no class {name}")
        elif want and abs(got - want) > tol * want:
            out.append(f"expected about {want} px of {name}, found {got} px")
    top = expected.get("top")
    if top is not None and (res.top or {}).get("class") != top:
        out.append(f"expected the picture to be {top}, the model says {(res.top or {}).get('class')}")
    return out


def expected_from(res: readers.Result) -> dict:
    d = {"counts": res.counts, "class_areas": res.class_areas, "tolerance": 0.1, "count_tolerance": 0}
    if res.top:
        d["top"] = res.top["class"]
    return d


def write_json(path: Path, data) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
