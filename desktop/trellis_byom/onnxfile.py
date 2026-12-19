"""Read what an ONNX file says about itself, without running it, and check it is safe to load.

A small reader of the protocol-buffer wire format, for the parts of ``onnx.proto`` that matter
here: the inputs and outputs with their shapes, the operator domains every node uses (also inside
sub-graphs and model-local functions), where tensors keep their data (inside the file, or in
"external data" files next to it) and the metadata an exporter wrote (Ultralytics writes the class
names, the picture size and the task there). The file is memory-mapped and large tensor data is
skipped over, never copied, so a 2 GB model is read in a moment.

Nothing in the file is executed here. ``problems()`` lists, in plain sentences, why a file must
not be loaded: custom operator domains, external data outside the model's folder, a model bigger
than the size cap, or something that is not an ONNX file at all.
"""
from __future__ import annotations

import mmap
import os
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional, Tuple

MAX_MODEL_BYTES = 2 * 1024 ** 3   # model.onnx plus its external data
# Operator domains onnxruntime has built in: standard ONNX, ONNX-ML, and Microsoft's own contrib
# operators (exporters and onnxruntime's optimiser write some of these). Anything else needs a
# custom-operator library loaded into onnxruntime, which the app never does.
ALLOWED_DOMAINS = {"", "ai.onnx", "ai.onnx.ml", "com.microsoft"}
ELEM_TYPES = {1: "float32", 2: "uint8", 3: "int8", 4: "uint16", 5: "int16", 6: "int32", 7: "int64", 8: "string",
              9: "bool", 10: "float16", 11: "float64", 12: "uint32", 13: "uint64", 16: "bfloat16"}


class OnnxFormatError(ValueError):
    pass


@dataclass
class Tensor:
    name: str
    elem: str
    shape: List          # ints, names of free dimensions (str) or None


@dataclass
class OnnxInfo:
    ir_version: int = 0
    producer: str = ""
    opsets: Dict[str, int] = field(default_factory=dict)
    inputs: List[Tensor] = field(default_factory=list)
    outputs: List[Tensor] = field(default_factory=list)
    node_domains: Dict[str, int] = field(default_factory=dict)    # domain -> number of nodes
    op_types: Dict[str, int] = field(default_factory=dict)
    function_domains: List[str] = field(default_factory=list)
    external: List[str] = field(default_factory=list)              # external data locations, as written
    metadata: Dict[str, str] = field(default_factory=dict)
    nodes: int = 0
    size: int = 0

    def summary(self) -> dict:
        return {"ir_version": self.ir_version, "producer": self.producer, "opsets": self.opsets,
                "inputs": [t.__dict__ for t in self.inputs], "outputs": [t.__dict__ for t in self.outputs],
                "nodes": self.nodes, "domains": sorted(self.node_domains), "external_data": sorted(set(self.external)),
                "metadata": {k: v[:300] for k, v in self.metadata.items()}, "size": self.size}


# -- wire format --------------------------------------------------------------------------------

def _varint(buf, pos: int, end: int) -> Tuple[int, int]:
    result = shift = 0
    while True:
        if pos >= end or shift > 63:
            raise OnnxFormatError("truncated or damaged file")
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7


def _fields(buf, start: int, end: int):
    """(field number, wire type, value) of one message: ints for varints, (start, end) for bytes."""
    pos = start
    while pos < end:
        k, pos = _varint(buf, pos, end)
        num, wire = k >> 3, k & 7
        if num == 0:
            raise OnnxFormatError("not a protocol-buffer message")
        if wire == 0:
            v, pos = _varint(buf, pos, end)
            yield num, wire, v
        elif wire == 1:
            pos += 8
            yield num, wire, None
        elif wire == 2:
            n, pos = _varint(buf, pos, end)
            if pos + n > end:
                raise OnnxFormatError("truncated or damaged file")
            yield num, wire, (pos, pos + n)
            pos += n
        elif wire == 5:
            pos += 4
            yield num, wire, None
        else:
            raise OnnxFormatError("not a protocol-buffer message")
    if pos != end:
        raise OnnxFormatError("truncated or damaged file")


def _str(buf, span) -> str:
    return bytes(buf[span[0]:span[1]]).decode("utf-8", "replace")


# -- ONNX messages ------------------------------------------------------------------------------

def _value_info(buf, span) -> Tensor:
    name, elem, shape = "", "?", []
    for num, wire, v in _fields(buf, *span):
        if num == 1 and wire == 2:
            name = _str(buf, v)
        elif num == 2 and wire == 2:                       # TypeProto
            for n2, w2, v2 in _fields(buf, *v):
                if n2 == 1 and w2 == 2:                    # tensor_type
                    for n3, w3, v3 in _fields(buf, *v2):
                        if n3 == 1 and w3 == 0:
                            elem = ELEM_TYPES.get(v3, str(v3))
                        elif n3 == 2 and w3 == 2:          # TensorShapeProto
                            for n4, w4, v4 in _fields(buf, *v3):
                                if n4 == 1 and w4 == 2:    # Dimension
                                    d = None
                                    for n5, w5, v5 in _fields(buf, *v4):
                                        if n5 == 1 and w5 == 0:
                                            d = v5 if v5 < (1 << 63) else v5 - (1 << 64)
                                        elif n5 == 2 and w5 == 2:
                                            d = _str(buf, v5) or None
                                    shape.append(d)
    return Tensor(name, elem, shape)


def _tensor(buf, span, info: OnnxInfo) -> str:
    """A TensorProto: note where its data lives. Returns its name."""
    name, location, external = "", None, False
    for num, wire, v in _fields(buf, *span):
        if num == 8 and wire == 2:
            name = _str(buf, v)
        elif num == 13 and wire == 2:                      # external_data: StringStringEntryProto
            k = val = ""
            for n2, w2, v2 in _fields(buf, *v):
                if n2 == 1 and w2 == 2:
                    k = _str(buf, v2)
                elif n2 == 2 and w2 == 2:
                    val = _str(buf, v2)
            if k == "location":
                location = val
        elif num == 14 and wire == 0 and v == 1:
            external = True
    if external or location is not None:
        info.external.append(location if location is not None else "")
    return name


def _node(buf, span, info: OnnxInfo) -> None:
    domain, op = "", ""
    for num, wire, v in _fields(buf, *span):
        if num == 4 and wire == 2:
            op = _str(buf, v)
        elif num == 7 and wire == 2:
            domain = _str(buf, v)
        elif num == 5 and wire == 2:                       # AttributeProto
            for n2, w2, v2 in _fields(buf, *v):
                if n2 in (6, 11) and w2 == 2:              # g, graphs: sub-graphs (If, Loop, Scan)
                    _graph(buf, v2, info, top=False)
                elif n2 in (5, 10) and w2 == 2:            # t, tensors
                    _tensor(buf, v2, info)
                elif n2 in (22, 23) and w2 == 2:           # sparse_tensor(s)
                    _sparse(buf, v2, info)
    info.nodes += 1
    info.node_domains[domain] = info.node_domains.get(domain, 0) + 1
    info.op_types[op] = info.op_types.get(op, 0) + 1


def _sparse(buf, span, info: OnnxInfo) -> None:
    for num, wire, v in _fields(buf, *span):
        if num in (1, 2) and wire == 2:
            _tensor(buf, v, info)


def _graph(buf, span, info: OnnxInfo, top: bool) -> None:
    inits, inputs = set(), []
    for num, wire, v in _fields(buf, *span):
        if wire != 2:
            continue
        if num == 1:
            _node(buf, v, info)
        elif num == 5:
            inits.add(_tensor(buf, v, info))
        elif num == 15:
            _sparse(buf, v, info)
        elif num == 11 and top:
            inputs.append(_value_info(buf, v))
        elif num == 12 and top:
            info.outputs.append(_value_info(buf, v))
    if top:
        info.inputs = [t for t in inputs if t.name not in inits]   # old exporters list weights as inputs


def _function(buf, span, info: OnnxInfo) -> None:
    for num, wire, v in _fields(buf, *span):
        if num == 7 and wire == 2:
            _node(buf, v, info)
        elif num == 10 and wire == 2:
            info.function_domains.append(_str(buf, v))


def read(path: Path) -> OnnxInfo:
    """What the ONNX file at ``path`` says about itself. Raises OnnxFormatError if it is not one."""
    path = Path(path)
    info = OnnxInfo(size=path.stat().st_size)
    if info.size == 0:
        raise OnnxFormatError("the file is empty")
    with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as buf:
        graph = False
        for num, wire, v in _fields(buf, 0, len(buf)):
            if num == 1 and wire == 0:
                info.ir_version = v
            elif num == 2 and wire == 2:
                info.producer = _str(buf, v)
            elif num == 7 and wire == 2:
                _graph(buf, v, info, top=True)
                graph = True
            elif num == 8 and wire == 2:
                d, ver = "", 0
                for n2, w2, v2 in _fields(buf, *v):
                    if n2 == 1 and w2 == 2:
                        d = _str(buf, v2)
                    elif n2 == 2 and w2 == 0:
                        ver = v2
                info.opsets[d] = ver
            elif num == 14 and wire == 2:
                k = val = ""
                for n2, w2, v2 in _fields(buf, *v):
                    if n2 == 1 and w2 == 2:
                        k = _str(buf, v2)
                    elif n2 == 2 and w2 == 2:
                        val = _str(buf, v2)
                if k:
                    info.metadata[k] = val
            elif num == 25 and wire == 2:
                _function(buf, v, info)
        if not graph or info.ir_version <= 0:
            raise OnnxFormatError("no ONNX graph in the file")
    return info


# -- safety -------------------------------------------------------------------------------------

def external_path(folder: Path, location: str) -> Optional[Path]:
    """The file an external-data ``location`` names, if it is a plain relative path inside ``folder``."""
    if not location or "\x00" in location:
        return None
    norm = location.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        return None
    parts = PurePosixPath(norm).parts
    if not parts or any(p in ("..", "") for p in parts):
        return None
    base = Path(folder).resolve()
    target = (base / Path(*parts)).resolve()
    if not target.is_relative_to(base) or target == base:
        return None
    return target


def problems(info: OnnxInfo, folder: Path, max_bytes: int = MAX_MODEL_BYTES) -> List[str]:
    """Why this model must not be loaded, in sentences; empty when it may be."""
    out: List[str] = []
    allowed = ALLOWED_DOMAINS | {d for d in info.function_domains if d}
    custom = sorted(d for d in info.node_domains if d not in allowed)
    if custom:
        out.append("The model uses custom operators (from " + ", ".join(f"'{d}'" for d in custom) +
                   "). The app runs only standard ONNX operators: export the model without custom operators.")
    total = info.size
    seen = set()
    for loc in info.external:
        target = external_path(folder, loc)
        if target is None:
            out.append(f"The model keeps some of its weights in '{loc}', which is not a file inside the model's "
                       "folder. Only files in the same folder as model.onnx are allowed.")
            continue
        if target in seen:
            continue
        seen.add(target)
        if not target.is_file():
            out.append(f"The model keeps some of its weights in '{loc}', but that file is not in the folder.")
            continue
        total += target.stat().st_size
    if total > max_bytes:
        out.append(f"The model is {total / 1024 ** 3:.1f} GB; the app takes models up to "
                   f"{max_bytes / 1024 ** 3:.0f} GB.")
    if not info.inputs:
        out.append("The model has no picture input.")
    if not info.outputs:
        out.append("The model has no outputs.")
    return out


def external_files(info: OnnxInfo, folder: Path) -> List[Path]:
    """The external-data files of the model that are inside ``folder`` (call after problems())."""
    out = []
    for loc in info.external:
        p = external_path(folder, loc)
        if p is not None and p.is_file() and p not in out:
            out.append(p)
    return out


def total_size(info: OnnxInfo, folder: Path) -> int:
    return info.size + sum(p.stat().st_size for p in external_files(info, folder))


def env_max_bytes() -> int:
    try:
        return int(float(os.environ.get("TRELLIS_BYOM_MAX_GB", "")) * 1024 ** 3) or MAX_MODEL_BYTES
    except ValueError:
        return MAX_MODEL_BYTES
