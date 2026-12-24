"""Tiny ONNX models written at run time, for tests: no model files are kept in this repository.

A small protocol-buffer encoder for the part of the ONNX format (onnx.proto, ``ModelProto``) that a
few-node graph needs: nodes with attributes, initialisers, typed inputs and outputs. The ``onnx``
package is not needed. Models built here are run by onnxruntime in tests/test_byom.py.

    g = Graph()
    x = g.input("images", [1, 3, 64, 64])
    y = g.node("Sigmoid", [x])
    g.output(y, [1, 3, 64, 64])
    Path("model.onnx").write_bytes(g.model())
"""
from __future__ import annotations

import struct
from typing import Iterable, List, Optional, Sequence

import numpy as np

# TensorProto.DataType
FLOAT, UINT8, INT32, INT64, BOOL, FLOAT16 = 1, 2, 6, 7, 9, 10
DTYPES = {np.dtype("float32"): FLOAT, np.dtype("uint8"): UINT8, np.dtype("int32"): INT32,
          np.dtype("int64"): INT64, np.dtype("bool"): BOOL, np.dtype("float16"): FLOAT16}


# -- wire format --------------------------------------------------------------------------------

def varint(n: int) -> bytes:
    if n < 0:
        n += 1 << 64
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def key(field: int, wire: int) -> bytes:
    return varint((field << 3) | wire)


def f_int(field: int, n: int) -> bytes:
    return key(field, 0) + varint(int(n))


def f_bytes(field: int, data) -> bytes:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return key(field, 2) + varint(len(data)) + bytes(data)


def f_float(field: int, v: float) -> bytes:
    return key(field, 5) + struct.pack("<f", float(v))


def f_packed_ints(field: int, values: Iterable[int]) -> bytes:
    return f_bytes(field, b"".join(varint(int(v)) for v in values))


# -- ONNX messages ------------------------------------------------------------------------------

def tensor(name: str, array: np.ndarray, external: Optional[dict] = None) -> bytes:
    """TensorProto: dims 1, data_type 2, name 8, raw_data 9, external_data 13, data_location 14."""
    a = np.ascontiguousarray(array)
    out = f_packed_ints(1, a.shape) + f_int(2, DTYPES[a.dtype]) + f_bytes(8, name)
    if external is not None:
        for k, v in external.items():
            out += f_bytes(13, f_bytes(1, k) + f_bytes(2, str(v)))
        out += f_int(14, 1)
    else:
        out += f_bytes(9, a.tobytes())
    return out


def value_info(name: str, shape: Sequence, elem: int = FLOAT) -> bytes:
    """ValueInfoProto name 1, type 2 -> TypeProto.tensor_type 1 -> elem_type 1, shape 2 -> dim 1."""
    dims = b""
    for d in shape:
        dims += f_bytes(1, f_bytes(2, d) if isinstance(d, str) else f_int(1, d))
    ttype = f_int(1, elem) + f_bytes(2, dims)
    return f_bytes(1, name) + f_bytes(2, f_bytes(1, ttype))


def attribute(name: str, value) -> bytes:
    """AttributeProto: name 1, f 2, i 3, s 4, t 5, floats 7, ints 8, type 20."""
    out = f_bytes(1, name)
    if isinstance(value, np.ndarray):
        return out + f_bytes(5, tensor("", value)) + f_int(20, 4)
    if isinstance(value, bool) or isinstance(value, int):
        return out + f_int(3, int(value)) + f_int(20, 2)
    if isinstance(value, float):
        return out + f_float(2, value) + f_int(20, 1)
    if isinstance(value, (str, bytes)):
        return out + f_bytes(4, value) + f_int(20, 3)
    if isinstance(value, (list, tuple)) and all(isinstance(v, int) for v in value):
        return out + f_packed_ints(8, value) + f_int(20, 7)
    if isinstance(value, (list, tuple)):
        return out + f_bytes(7, b"".join(struct.pack("<f", float(v)) for v in value)) + f_int(20, 6)
    raise TypeError(f"attribute {name}: {type(value)}")


class Graph:
    def __init__(self, name: str = "tiny"):
        self.name = name
        self.nodes: List[bytes] = []
        self.inits: List[bytes] = []
        self.inputs: List[bytes] = []
        self.outputs: List[bytes] = []
        self.n = 0
        self.domains = {"": 17}

    def _name(self, prefix: str) -> str:
        self.n += 1
        return f"{prefix}{self.n}"

    def input(self, name: str, shape: Sequence, elem: int = FLOAT) -> str:
        self.inputs.append(value_info(name, shape, elem))
        return name

    def output(self, name: str, shape: Sequence, elem: int = FLOAT) -> str:
        self.outputs.append(value_info(name, shape, elem))
        return name

    def const(self, array, name: Optional[str] = None, external: Optional[dict] = None) -> str:
        name = name or self._name("c")
        self.inits.append(tensor(name, np.asarray(array), external))
        return name

    def node(self, op: str, inputs: Sequence[str], outputs: Optional[Sequence[str]] = None, domain: str = "",
             **attrs) -> str:
        outputs = list(outputs or [self._name(op.lower())])
        msg = b"".join(f_bytes(1, i) for i in inputs) + b"".join(f_bytes(2, o) for o in outputs)
        msg += f_bytes(3, self._name("n")) + f_bytes(4, op)
        msg += b"".join(f_bytes(5, attribute(k, v)) for k, v in attrs.items())
        if domain:
            msg += f_bytes(7, domain)
            self.domains.setdefault(domain, 1)
        self.nodes.append(msg)
        return outputs[0]

    def model(self, ir_version: int = 8) -> bytes:
        graph = b"".join(f_bytes(1, n) for n in self.nodes) + f_bytes(2, self.name)
        graph += b"".join(f_bytes(5, t) for t in self.inits)
        graph += b"".join(f_bytes(11, v) for v in self.inputs) + b"".join(f_bytes(12, v) for v in self.outputs)
        opsets = b"".join(f_bytes(8, f_bytes(1, d) + f_int(2, v)) for d, v in self.domains.items())
        return f_int(1, ir_version) + f_bytes(2, "trellis-tests") + f_bytes(7, graph) + opsets


# -- ready-made test models ---------------------------------------------------------------------

def constant_outputs(input_name: str, input_shape: Sequence, outputs: dict, elem: int = FLOAT) -> bytes:
    """A model that ignores its picture and always gives ``outputs`` ({name: array}).

    The input still reaches the graph (through a zero-weight sum) so it is a real input."""
    g = Graph()
    x = g.input(input_name, input_shape, elem)
    xf = x if elem == FLOAT else g.node("Cast", [x], to=FLOAT)
    zero = g.node("Mul", [g.node("ReduceMean", [xf], keepdims=0), g.const(np.array(0, np.float32))])
    for name, arr in outputs.items():
        arr = np.asarray(arr)
        if arr.dtype == np.float32:
            g.node("Add", [g.const(arr), zero], [name])
        else:
            g.node("Identity", [g.const(arr)], [name])
        g.output(name, list(arr.shape), DTYPES[arr.dtype])
    return g.model()


def green_segmenter(size: int = 64, dynamic: bool = False) -> bytes:
    """Semantic segmentation [1, 2, H, W]: class 1 ("plant") where green beats red and blue.

    Input RGB 0-1, NCHW. logit(plant) = G - (R + B) / 2 - 0.05; logit(background) = -logit(plant)."""
    g = Graph()
    shape = [1, 3, "height", "width"] if dynamic else [1, 3, size, size]
    x = g.input("images", shape)

    def channel(c):
        return g.node("Slice", [x, g.const(np.array([c], np.int64)), g.const(np.array([c + 1], np.int64)),
                                g.const(np.array([1], np.int64))])
    r, gr, b = channel(0), channel(1), channel(2)
    rb = g.node("Mul", [g.node("Add", [r, b]), g.const(np.array(0.5, np.float32))])
    plant = g.node("Sub", [g.node("Sub", [gr, rb]), g.const(np.array(0.05, np.float32))])
    bg = g.node("Neg", [plant])
    g.node("Concat", [bg, plant], ["logits"], axis=1)
    g.output("logits", [1, 2, "height", "width"] if dynamic else [1, 2, size, size])
    return g.model()


def channel_classifier(size: int = 32) -> bytes:
    """Classification [1, 3]: the mean of each colour channel (RGB 0-1) as logits."""
    g = Graph()
    x = g.input("input", [1, 3, size, size])
    m = g.node("ReduceMean", [x], axes=[2, 3], keepdims=0)
    g.node("Mul", [m, g.const(np.array(10.0, np.float32))], ["logits"])
    g.output("logits", [1, 3])
    return g.model()


# -- SAM-shaped models (trellis_byom/sam.py): the official segment-anything ONNX interface ----------

def sam_encoder(size: int = 64, patch: int = 16, extra_output: str = "", domain: str = "") -> bytes:
    """A stand-in SAM image encoder: images [1, 3, S, S] -> image_embeddings [1, 3, S/16, S/16] (an average).
    ``extra_output``: a second output of the same values (as SAM-HQ's interm_embeddings)."""
    g = Graph("sam-encoder")
    x = g.input("images", [1, 3, size, size])
    g.node("AveragePool", [x], ["image_embeddings"], kernel_shape=[patch, patch], strides=[patch, patch])
    g.output("image_embeddings", [1, 3, size // patch, size // patch])
    if extra_output:
        g.node("Identity", ["image_embeddings"], [extra_output])
        g.output(extra_output, [1, 3, size // patch, size // patch])
    if domain:
        g.node("Custom", ["image_embeddings"], ["unused"], domain=domain)
    return g.model()


def sam_decoder(size: int = 64, radius: float = 8.0, orig_size: bool = False, masks: int = 1, low: int = 32,
                emb: int = 4, extra_input: str = "") -> bytes:
    """A stand-in SAM mask decoder with the official export's inputs and outputs: its mask is a disc of
    ``radius`` (pixels of the S×S input) around the first point (point_coords, in input pixels).

    orig_size=False: masks [1, M, low, low] covering the padded S×S input (as low_res_masks);
    orig_size=True: masks [1, M, H, W] at orig_im_size, as the official export with orig_im_size.
    masks=4: four masks, of radius r/2, r, 1.5 r, 2 r, with iou_predictions [0.5, 0.9, 0.6, 0.7]."""
    g = Graph("sam-decoder")
    e = g.input("image_embeddings", [1, 3, emb, emb])
    pc = g.input("point_coords", [1, "n", 2])
    pl = g.input("point_labels", [1, "n"])
    mi = g.input("mask_input", [1, 1, 256, 256])
    hm = g.input("has_mask_input", [1])
    os_ = g.input("orig_im_size", [2])
    zero = g.const(np.array(0, np.float32))
    unused = [e, pl, mi, hm, os_] + ([g.input(extra_input, [1, 3, emb, emb])] if extra_input else [])
    z = None
    for t in unused:                                       # every input reaches the graph (times zero)
        term = g.node("Mul", [g.node("ReduceSum", [t], keepdims=0), zero])
        z = term if z is None else g.node("Add", [z, term])
    # (index tensors of shape [1], then Reshape: this encoder writes no rank-0 tensors)
    first = g.node("Gather", [pc, g.const(np.array([0], np.int64))], axis=1)      # [1, 1, 2]
    px = g.node("Reshape", [g.node("Gather", [first, g.const(np.array([0], np.int64))], axis=2), g.const(np.array([1, 1, 1, 1], np.int64))])
    py = g.node("Reshape", [g.node("Gather", [first, g.const(np.array([1], np.int64))], axis=2), g.const(np.array([1, 1, 1, 1], np.int64))])
    if orig_size:
        scalar = g.const(np.zeros(0, np.int64))
        hh = g.node("Reshape", [g.node("Gather", [os_, g.const(np.array([0], np.int64))], axis=0), scalar])
        ww = g.node("Reshape", [g.node("Gather", [os_, g.const(np.array([1], np.int64))], axis=0), scalar])
        s = g.node("Div", [g.const(np.array(float(size), np.float32)), g.node("Max", [hh, ww])])
        one, half = g.const(np.array(1.0, np.float32)), g.const(np.array(0.5, np.float32))
        gx = g.node("Mul", [g.node("Add", [g.node("Range", [g.const(np.array(0.0, np.float32)), ww, one]), half]), s])
        gy = g.node("Mul", [g.node("Add", [g.node("Range", [g.const(np.array(0.0, np.float32)), hh, one]), half]), s])
        gx = g.node("Reshape", [gx, g.const(np.array([1, 1, 1, -1], np.int64))])
        gy = g.node("Reshape", [gy, g.const(np.array([1, 1, -1, 1], np.int64))])
        shape = [1, masks, "h", "w"]
    else:
        c = (np.arange(low, dtype=np.float32) + 0.5) * (size / low)
        gx = g.const(c.reshape(1, 1, 1, low))
        gy = g.const(c.reshape(1, 1, low, 1))
        shape = [1, masks, low, low]
    dx = g.node("Sub", [gx, px])
    dy = g.node("Sub", [gy, py])
    d2 = g.node("Add", [g.node("Mul", [dx, dx]), g.node("Mul", [dy, dy])])
    radii = [radius] if masks == 1 else [radius * k for k in (0.5, 1.0, 1.5, 2.0)][:masks]
    outs = [g.node("Add", [g.node("Sub", [g.const(np.array(r * r, np.float32)), d2]), z]) for r in radii]
    if len(outs) == 1:
        g.node("Identity", [outs[0]], ["masks"])
    else:
        g.node("Concat", outs, ["masks"], axis=1)
    g.output("masks", shape)
    iou = np.array([[0.95]], np.float32) if masks == 1 else np.array([[0.5, 0.9, 0.6, 0.7][:masks]], np.float32)
    g.node("Add", [g.const(iou), z], ["iou_predictions"])
    g.output("iou_predictions", [1, masks])
    return g.model()
