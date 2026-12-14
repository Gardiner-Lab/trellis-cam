"""Geometry side of the Trellis Cam mount FEA.

scad file + -D overrides  ->  patched private copy  ->  OpenSCAD echo of the
mount parameters  ->  STL of the mount region (fingers + a slab of the
supporting wall/floor, cut by a box)  ->  gmsh tetra mesh with local
refinement at the finger roots and the bolt hole.

The project scad files are never modified: the whole folder's *.scad (and
assets) is copied to a private work dir and the copy gets a small FEA
output block spliced in front of the `if (part == "body")` output chain.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

OPENSCAD_CANDIDATES = [
    os.environ.get("OPENSCAD", ""),
    r"C:/Program Files/OpenSCAD/openscad.exe",
    "/usr/bin/openscad",
    "/Applications/OpenSCAD.app/Contents/MacOS/OpenSCAD",
]


def find_openscad() -> str:
    for c in OPENSCAD_CANDIDATES:
        if c and Path(c).exists():
            return c
    w = shutil.which("openscad")
    if w:
        return w
    raise FileNotFoundError("OpenSCAD not found (set OPENSCAD=...)")


# Everything the FEA needs from the scad.  Unknown names just echo `undef`.
ECHO_VARS = [
    "OL", "OW", "H", "wall", "floor_t", "front_t", "top_t", "tol", "front_in",
    "mount_pos", "mount_prongs", "prong_t", "prong_gap", "prong_r", "mount_hole_d",
    "mount_hole_h", "mount_p", "prong_tot", "back_pad", "mnt_y", "bmz",
    # mass model helpers
    "pcb_back", "pcb_front", "pi_t", "pi_z0", "y_usb", "cam_xf", "cam_xb", "cam_yc",
    "lens_z", "bat_c", "hs_h", "hs_b", "x_run2", "fold_zt", "fold_zb", "is_fold",
    "lens_len", "lens_mass", "hq_mass", "pi_mass", "case_mass", "m_tot", "com_y", "com_z",
    "front_out", "lens_d", "cam_zt", "cam_zb", "hq_ring_u", "lens_adapter",
    # optional parameters a strengthened mount may introduce
    "mount_fillet_r", "mount_web_t", "mount_rib", "mount_block", "mount_pad", "prong_fillet",
    "prong_gusset", "prong_end_fillet", "prong_fillet_out", "ef_chamfer", "style",
]

FEA_BLOCK = r"""
// ---- FEA extraction block (inserted by hardware/case/fea/fea_geom.py; private copy only) ----
fea_box = [0, 0, 0, 1, 1, 1];
if (part == "fea_echo") {
    echo(str("FEA_PARAMS_BEGIN"));
@@ECHOS@@
    echo(str("FEA_PARAMS_END"));
} else if (part == "fea_body") {
    intersection() { body(); translate([fea_box[0], fea_box[1], fea_box[2]])
        cube([fea_box[3] - fea_box[0], fea_box[4] - fea_box[1], fea_box[5] - fea_box[2]]); }
} else if (part == "fea_lid") {
    intersection() { lid(); translate([fea_box[0], fea_box[1], fea_box[2]])
        cube([fea_box[3] - fea_box[0], fea_box[4] - fea_box[1], fea_box[5] - fea_box[2]]); }
} else if (part == "fea_body_full") { body();
} else if (part == "fea_lid_full") { lid();
} else
"""


def _patch_scad(text: str) -> str:
    m = re.search(r'^if\s*\(\s*part\s*==\s*"body"\s*\)', text, re.M)
    if not m:
        raise ValueError('could not find the top-level `if (part == "body")` output chain')
    echos = "\n".join(f'    echo(str("FEA:{v}=", {v}));' for v in ECHO_VARS)
    return text[:m.start()] + FEA_BLOCK.replace("@@ECHOS@@", echos) + text[m.start():]


def _scad_value(s: str):
    s = s.strip()
    if s == "undef":
        return None
    if s in ("true", "false"):
        return s == "true"
    try:
        return json.loads(s.replace("undef", "null").replace("nan", "null").replace("inf", "1e308"))
    except json.JSONDecodeError:
        return s  # strings come out unquoted from str()


def _scad_deps(scad: Path) -> list:
    """The scad plus every file it (recursively) use<>s, include<>s or import()s."""
    seen, todo = [], [scad.resolve()]
    pat = re.compile(r'(?:use|include)\s*<([^>]+)>|import\s*\(\s*(?:file\s*=\s*)?"([^"]+)"')
    while todo:
        p = todo.pop()
        if p in seen or not p.exists():
            continue
        seen.append(p)
        if p.suffix.lower() != ".scad":
            continue
        txt = re.sub(r"//[^\n]*", "", p.read_text(encoding="utf-8", errors="replace"))
        for m in pat.finditer(txt):
            ref = m.group(1) or m.group(2)
            q = (p.parent / ref).resolve()
            if q.exists():
                todo.append(q)
    return seen


def _define_args(defines: dict) -> list[str]:
    out = []
    for k, v in defines.items():
        if isinstance(v, bool):
            vs = "true" if v else "false"
        elif isinstance(v, str) and not (v.startswith("[") or re.fullmatch(r"-?[\d.eE+-]+", v)):
            vs = '"' + v + '"'
        elif isinstance(v, (list, tuple)):
            vs = "[" + ",".join(repr(float(x)) for x in v) + "]"
        else:
            vs = str(v)
        out += ["-D", f"{k}={vs}"]
    return out


@dataclass
class ScadModel:
    scad: Path
    defines: dict = field(default_factory=dict)
    work: Path = None

    def __post_init__(self):
        self.scad = Path(self.scad).resolve()
        deps = _scad_deps(self.scad)
        root = Path(os.path.commonpath([str(d.parent) for d in deps]))
        h = hashlib.sha1()
        for p in sorted(deps):
            h.update(str(p.relative_to(root)).encode())
            h.update(p.read_bytes())
        h.update(json.dumps(self.defines, sort_keys=True).encode())
        h.update(FEA_BLOCK.encode())
        self.key = h.hexdigest()[:12]
        if self.work is None:
            base = Path(os.environ.get("FEA_WORK", Path.home() / ".cache" / "trellis_fea"))
            self.work = base / f"{self.scad.stem}_{self.key}"
        self.work.mkdir(parents=True, exist_ok=True)
        # mirror the scad and everything it use<>/include<>/import()s, keeping relative paths
        for p in deps:
            dst = self.work / "src" / p.relative_to(root)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)
        self.patched = self.work / "src" / self.scad.relative_to(root).parent / ("_fea_" + self.scad.name)
        self.patched.write_text(_patch_scad(self.scad.read_text(encoding="utf-8")), encoding="utf-8")
        self._params = None

    def run(self, out: Path, extra: dict, timeout=900):
        cmd = [find_openscad(), "-o", str(out)] + _define_args({**self.defines, **extra}) + [str(self.patched)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0 or not Path(out).exists():
            raise RuntimeError("OpenSCAD failed:\n" + r.stderr[-3000:])
        return r.stderr

    @property
    def params(self) -> dict:
        if self._params is None:
            cache = self.work / ("params_" + hashlib.sha1(",".join(ECHO_VARS).encode()).hexdigest()[:8] + ".json")
            if cache.exists():
                self._params = json.loads(cache.read_text())
            else:
                out = self.work / "params.echo"
                log = self.run(out, {"part": "fea_echo"})
                txt = out.read_text() + "\n" + log
                p = {}
                for m in re.finditer(r'ECHO: "FEA:(\w+)=(.*)"\s*$', txt, re.M):
                    p[m.group(1)] = _scad_value(m.group(2))
                if "OL" not in p:
                    raise RuntimeError("parameter echo failed:\n" + txt[-2000:])
                cache.write_text(json.dumps(p, indent=1))
                self._params = p
        return self._params

    def stl(self, part: str, box=None) -> Path:
        tag = part if box is None else part + "_" + hashlib.sha1(np.round(box, 3).tobytes()).hexdigest()[:8]
        out = self.work / f"{tag}.stl"
        if not out.exists():
            extra = {"part": part, "print_orient": False}
            if box is not None:
                extra["fea_box"] = list(box)
            self.run(out, extra)
        return out


# ---------------------------------------------------------------------------
#  Mount region definition
# ---------------------------------------------------------------------------
@dataclass
class MountRegion:
    part: str            # "body" (bottom fingers) or "lid" (back fingers)
    box: np.ndarray      # [x0, y0, z0, x1, y1, z1]  extraction box (case coords)
    fixed_planes: list   # [(axis, value)] cut faces that are clamped
    bolt: np.ndarray     # point on the bolt axis (case coords); axis = +Y
    finger_y: list       # centre-plane y of each finger
    prong_t: float
    hole_r: float
    pad_r: float         # outer radius of the finger end (contact annulus)
    root_plane: tuple    # (axis, value) where the fingers meet the case
    root_box: np.ndarray # refinement box around the finger roots
    layer_normal: np.ndarray  # print layer normal in case coords
    print_note: str


def mount_region(p: dict, margin=12.0, depth=12.0) -> MountRegion:
    pos = p["mount_pos"]
    n = int(p["mount_prongs"]); t = p["prong_t"]; g = p["prong_gap"]; r = p["prong_r"]
    hh = p["mount_hole_h"]; tot = n * t + (n - 1) * g
    mp = p["mount_p"]
    if pos == "bottom":
        # bolt: mount_p gives z and y; the fingers stand 0.3 mm proud of the front face in the
        # current scad, so x is refined from the hole surface by MountFEA (circle fit)
        pad = max(0.0, -(mp[2] + hh))
        cy = mp[1]
        bolt = np.array([mp[0] + 0.3, cy, mp[2]])
        x1 = p["OL"] + 1
        box = np.array([bolt[0] - r - margin, cy - tot / 2 - margin, -pad - hh - r - 6, x1,
                        cy + tot / 2 + margin, depth])
        fixed = [(0, box[0]), (1, box[1]), (1, box[4]), (2, box[5])]
        root_plane = (2, -pad)
        root_box = np.array([bolt[0] - r - 2.5, cy - tot / 2 - 2.5, -pad - 2.5, p["OL"] + 1, cy + tot / 2 + 2.5,
                             p["floor_t"] + 1.0])
        part = "body"
        ln = np.array([1.0, 0, 0])
        note = "body prints FRONT FACE DOWN: layer planes are x = const (case), layer normal = case X"
    elif pos == "back":
        pad = max(0.0, -(mp[0] + hh))
        cy = mp[1]
        bz = mp[2]
        bolt = np.array([mp[0], cy, bz])
        box = np.array([-pad - hh - r - 1, cy - tot / 2 - margin, bz - r - margin,
                        p["wall"] + 0.5, cy + tot / 2 + margin, bz + hh + 1.4143 * r + margin])
        box[2] = max(box[2], -1.0)
        box[5] = min(box[5], p["H"] + 1)  # never past the lid top
        fixed = [(1, box[1]), (1, box[4])] + ([(2, box[2])] if box[2] > 0 else []) \
            + ([(2, box[5])] if box[5] < p["H"] else [])
        root_plane = (0, -pad)
        root_box = np.array([-pad - 2.5, cy - tot / 2 - 2.5, bz - r - 2.5, p["wall"] + 0.6, cy + tot / 2 + 2.5,
                             bz + hh + 1.4143 * r + 2.5])
        part = "lid"
        ln = np.array([0, 0, 1.0])
        note = "lid prints TOP DOWN: layer planes are z = const (case), layer normal = case Z"
    else:
        raise ValueError(f"mount_pos {pos!r} has no GoPro fingers")
    fy = [cy - tot / 2 + t / 2 + i * (t + g) for i in range(n)]
    return MountRegion(part, box, fixed, bolt, fy, t, p["mount_hole_d"] / 2, r, root_plane, root_box, ln, note)


# ---------------------------------------------------------------------------
#  Meshing (gmsh): STL -> reparametrised surfaces -> volume tets
# ---------------------------------------------------------------------------
def mesh_stl(stl: Path, region: MountRegion, h_max=2.2, h_root=0.4, h_hole=0.6, grow=0.45,
             msh_out: Path | None = None, verbose=False, mesher="auto"):
    """Return (points[N,3], tets[M,4]) linear tets; P2 is added by scikit-fem.

    Retries with other 3D algorithms / feature angles if gmsh fails on an awkward STL."""
    # gmsh can abort() the process (HXT and Delaunay 'Jump-and-walk failed'), so every attempt runs in a child
    attempts = [("reparam", 1, 35), ("reparam", 10, 35), ("fixed", 1, 0), ("fixed", 10, 0)]
    if mesher != "auto":
        attempts = [a for a in attempts if a[0] == mesher]
    errs = []
    for kind, algo3d, angle in attempts:
        try:
            return _mesh_in_child(kind, stl, region, h_max, h_root, h_hole, grow, msh_out, verbose, algo3d, angle)
        except Exception as ex:
            errs.append(f"{kind} algo3d={algo3d} angle={angle}: {ex}")
    raise RuntimeError("gmsh failed:\n" + "\n".join(errs))


def _mesh_in_child(kind, stl, region, h_max, h_root, h_hole, grow, msh_out, verbose, algo3d, angle):
    """gmsh can abort() the whole process on awkward input (HXT 'Jump-and-walk failed'),
    so every attempt runs in a child Python process."""
    import pickle
    import sys
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        job = Path(td) / "job.pkl"; res = Path(td) / "res.npz"
        job.write_bytes(pickle.dumps(dict(kind=kind, stl=str(stl), region=region, h_max=h_max, h_root=h_root,
                                          h_hole=h_hole, grow=grow, msh_out=msh_out, verbose=verbose,
                                          algo3d=algo3d, angle=angle, res=str(res))))
        code = ("import sys, pickle, numpy as np; sys.path.insert(0, %r); import fea_geom as g; "
                "j = pickle.loads(open(%r, 'rb').read()); g._mesh_job(j)" % (str(Path(__file__).parent), str(job)))
        try:
            r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                               timeout=300 if kind == "reparam" else 1500)
        except subprocess.TimeoutExpired:
            raise RuntimeError("timed out")
        if r.returncode != 0 or not res.exists():
            tail = (r.stderr or r.stdout or "").strip().splitlines()[-3:]
            raise RuntimeError(f"child exit {r.returncode}: {' | '.join(tail)}")
        with np.load(res) as z:
            pts, tets = z["pts"].copy(), z["tets"].copy()
        return pts, tets


def _mesh_job(j):
    args = (j["stl"], j["region"], j["h_max"], j["h_root"], j["h_hole"], j["grow"], j["msh_out"], j["verbose"], j["algo3d"])
    if j["kind"] == "reparam":
        pts, tets = _mesh_stl_once(*args, j["angle"])
    else:
        pts, tets = _mesh_stl_fixed_surface(*args)
    np.savez(j["res"], pts=pts, tets=tets)


def _size_fn(region, h_max, h_root, h_hole, grow, h_mid=None):
    """Element size field (vectorised over x, y, z arrays):
       h_root in a slab hugging the root plane (-1 .. +2.5 mm, i.e. wall surface to fillet tops)
              over the finger footprint, h_mid (default 1.75*h_root) in the rest of the root box,
       h_hole on the hole wall, growing by `grow` per mm, capped at h_max."""
    rb = region.root_box
    ax, val = region.root_plane
    sgn = 1.0 if region.part == "lid" else 1.0  # fingers on the -axis side for both mounts
    h_mid = h_mid or 1.75 * h_root
    slab = rb.copy()
    # fingers extend toward -axis from the root plane in both mounts (bottom: -z, back: -x)
    slab[ax] = val - 2.5
    slab[ax + 3] = val + 1.0
    bolt = region.bolt

    def dist_box(b, x, y, z):
        dx = np.maximum.reduce([b[0] - x, np.zeros_like(x), x - b[3]])
        dy = np.maximum.reduce([b[1] - y, np.zeros_like(y), y - b[4]])
        dz = np.maximum.reduce([b[2] - z, np.zeros_like(z), z - b[5]])
        return np.sqrt(dx * dx + dy * dy + dz * dz)

    def size(x, y, z):
        x = np.asarray(x, float); y = np.asarray(y, float); z = np.asarray(z, float)
        rr = np.sqrt((x - bolt[0]) ** 2 + (z - bolt[2]) ** 2)
        d_hole = np.abs(rr - region.hole_r)
        return np.minimum.reduce([np.full_like(x, h_max), h_root + grow * dist_box(slab, x, y, z),
                                  h_mid + grow * dist_box(rb, x, y, z), h_hole + grow * d_hole])
    return size


def refine_surface(V, F, size, max_iter=12):
    """Conforming red-green refinement: split every edge longer than size(midpoint)."""
    V = np.asarray(V, float).copy(); F = np.asarray(F, np.int64).copy()
    for _ in range(max_iter):
        E = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
        Eu, inv = np.unique(E, axis=0, return_inverse=True)
        inv = inv.ravel()
        mid = 0.5 * (V[Eu[:, 0]] + V[Eu[:, 1]])
        L = np.linalg.norm(V[Eu[:, 0]] - V[Eu[:, 1]], axis=1)
        mark = L > 1.0 * size(mid[:, 0], mid[:, 1], mid[:, 2])
        if not mark.any():
            break
        newid = -np.ones(len(Eu), np.int64)
        newid[mark] = len(V) + np.arange(mark.sum())
        V = np.vstack([V, mid[mark]])
        nf = len(F)
        m = newid[inv].reshape(3, nf).T  # midpoint ids of edges (01, 12, 20), -1 = not split
        out = []
        a, b, c = F[:, 0], F[:, 1], F[:, 2]
        k = (m >= 0).sum(axis=1)
        # 0 split
        s = k == 0
        out.append(F[s])
        # 3 splits (red)
        s = k == 3
        m01, m12, m20 = m[s, 0], m[s, 1], m[s, 2]
        out += [np.c_[a[s], m01, m20], np.c_[m01, b[s], m12], np.c_[m20, m12, c[s]], np.c_[m01, m12, m20]]
        # 1 split (green): rotate so the split edge is (p0, p1)
        for e in range(3):
            s = (k == 1) & (m[:, e] >= 0)
            p0, p1, p2 = F[s, e], F[s, (e + 1) % 3], F[s, (e + 2) % 3]
            q = m[s, e]
            out += [np.c_[p0, q, p2], np.c_[q, p1, p2]]
        # 2 splits: the unsplit edge is e; split into 3 triangles
        for e in range(3):
            s = (k == 2) & (m[:, e] < 0)
            p0, p1, p2 = F[s, e], F[s, (e + 1) % 3], F[s, (e + 2) % 3]
            q12, q20 = m[s, (e + 1) % 3], m[s, (e + 2) % 3]
            out += [np.c_[q12, p2, q20], np.c_[p0, p1, q12], np.c_[p0, q12, q20]]
        F = np.vstack([o for o in out if len(o)])
    return V, F


def _mesh_stl_fixed_surface(stl, region, h_max, h_root, h_hole, grow, msh_out, verbose, algo3d):
    import gmsh
    import trimesh
    tm = trimesh.load(str(stl), process=True)
    size = _size_fn(region, h_max, h_root, h_hole, grow)
    V, F = refine_surface(tm.vertices, tm.faces, size)
    tmp = Path(str(stl)).with_suffix(".refined.stl")
    trimesh.Trimesh(V, F, process=False).export(str(tmp))
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 1 if verbose else 0)
        gmsh.merge(str(tmp))
        gmsh.model.mesh.removeDuplicateNodes()
        gmsh.model.mesh.classifySurfaces(np.radians(40), True, False, np.radians(180))
        gmsh.model.mesh.createGeometry()
        surfs = [s[1] for s in gmsh.model.getEntities(2)]
        loop = gmsh.model.geo.addSurfaceLoop(surfs)
        gmsh.model.geo.addVolume([loop])
        gmsh.model.geo.synchronize()
        gmsh.model.mesh.setSizeCallback(lambda dim, tag, x, y, z, lc: float(size(np.array([x]), np.array([y]), np.array([z]))[0]))
        gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
        gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)
        gmsh.option.setNumber("Mesh.Algorithm3D", algo3d)
        gmsh.option.setNumber("Mesh.Optimize", 1)
        gmsh.model.mesh.generate(3)
        if msh_out:
            gmsh.write(str(msh_out))
        return _collect_tets(gmsh)
    finally:
        gmsh.finalize()


def _collect_tets(gmsh):
    tags, coords, _ = gmsh.model.mesh.getNodes()
    pts = coords.reshape(-1, 3)
    idx = {int(t): i for i, t in enumerate(tags)}
    etypes, etags, enodes = gmsh.model.mesh.getElements(3)
    tets = None
    for et, en in zip(etypes, enodes):
        if et == 4:
            tets = np.array([idx[int(n)] for n in en], dtype=np.int64).reshape(-1, 4)
    if tets is None or len(tets) == 0:
        raise RuntimeError("gmsh produced no tetrahedra")
    used = np.unique(tets)
    remap = -np.ones(len(pts), dtype=np.int64); remap[used] = np.arange(len(used))
    return pts[used], remap[tets]


def _mesh_stl_once(stl, region, h_max, h_root, h_hole, grow, msh_out, verbose, algo3d, angle, algo2d=6):
    import gmsh
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 1 if verbose else 0)
        gmsh.option.setNumber("General.NumThreads", 0)
        gmsh.merge(str(stl))
        gmsh.model.mesh.removeDuplicateNodes()
        # split the faceted STL into smooth patches (cylinders of 48 facets -> one patch)
        gmsh.model.mesh.classifySurfaces(np.radians(angle), True, True, np.radians(180))
        gmsh.model.mesh.createGeometry()
        surfs = [s[1] for s in gmsh.model.getEntities(2)]
        loop = gmsh.model.geo.addSurfaceLoop(surfs)
        gmsh.model.geo.addVolume([loop])
        gmsh.model.geo.synchronize()

        size = _size_fn(region, h_max, h_root, h_hole, grow)

        def size_cb(dim, tag, x, y, z, lc):
            return float(size(np.array([x]), np.array([y]), np.array([z]))[0])

        gmsh.model.mesh.setSizeCallback(size_cb)
        gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
        gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)
        gmsh.option.setNumber("Mesh.Algorithm", algo2d)
        gmsh.option.setNumber("Mesh.Algorithm3D", algo3d)  # 10 = HXT (parallel), 1 = Delaunay, 4 = Frontal
        gmsh.option.setNumber("Mesh.Optimize", 1)
        gmsh.model.mesh.generate(3)
        if msh_out:
            gmsh.write(str(msh_out))
        tags, coords, _ = gmsh.model.mesh.getNodes()
        pts = coords.reshape(-1, 3)
        idx = {int(t): i for i, t in enumerate(tags)}
        etypes, etags, enodes = gmsh.model.mesh.getElements(3)
        tets = None
        for et, en in zip(etypes, enodes):
            if et == 4:
                tets = np.array([idx[int(n)] for n in en], dtype=np.int64).reshape(-1, 4)
        if tets is None or len(tets) == 0:
            raise RuntimeError("gmsh produced no tetrahedra")
    finally:
        gmsh.finalize()
    used = np.unique(tets)
    remap = -np.ones(len(pts), dtype=np.int64); remap[used] = np.arange(len(used))
    return pts[used], remap[tets]
