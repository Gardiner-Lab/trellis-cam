#!/usr/bin/env python
"""Digital stress test (linear FEA) of a Trellis Cam GoPro finger mount.

    python run_fea.py --variant main --tag baseline
    python run_fea.py path/to/case.scad -D cable=fold -D cable_len=200 --out results/bio --tag bio1
    python run_fea.py --variant main --converge          # mesh-convergence study
    python run_fea.py --summarize results                # rebuild results/summary.md

Pipeline: scad (+ -D overrides) -> patched private copy -> parameter echo ->
STL of the mount region (fingers + `--margin` mm of floor/wall around them,
`--depth` mm up the supporting wall) -> gmsh tets (refined at the finger
roots and the hole) -> scikit-fem P2 linear elasticity -> von Mises, max
principal, interlayer normal stress (print orientation) -> JSON + PNGs.
See README.md for the assumptions.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np
import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]


def repo_path(p) -> str:
    """Path for result files: relative to the repo root (POSIX style).  Files outside
    the repo (scratch copies) keep only their last folders, never a local absolute path."""
    p = Path(p).resolve()
    try:
        return p.relative_to(REPO).as_posix()
    except ValueError:
        return "<outside repo>/" + "/".join(p.parts[-3:])

sys.path.insert(0, str(HERE))

from fea_geom import ScadModel, mesh_stl, mount_region  # noqa: E402
from fea_render import render  # noqa: E402
from fea_solve import MountFEA, layer_components, principal, von_mises  # noqa: E402

G0 = 9.81


# ---------------------------------------------------------------------------
def parse_defines(items):
    out = {}
    for it in items or []:
        k, v = it.split("=", 1)
        v = v.strip()
        if v.lower() in ("true", "false"):
            out[k] = v.lower() == "true"
            continue
        try:
            out[k] = int(v) if v.lstrip("-").isdigit() else float(v)
        except ValueError:
            out[k] = v.strip('"')
    return out


def _centroid(model: ScadModel, parts):
    import trimesh
    vol, mom = 0.0, np.zeros(3)
    for part in parts:
        m = trimesh.load(model.stl(f"fea_{part}_full"))
        vol += m.volume
        mom += m.volume * m.center_mass
    return (mom / vol).tolist()


def mass_properties(model: ScadModel, mm: dict):
    p = dict(model.params)
    ns = {k: v for k, v in p.items()}
    ns.update(math=math, min=min, max=max, sqrt=math.sqrt)
    items, mtot, mom = [], 0.0, np.zeros(3)
    for it in mm["items"]:
        g = it["g"]
        g = float(eval(g, {}, ns)) if isinstance(g, str) else float(g)
        at = it["at"]
        if at.startswith("centroid:"):
            pos = _centroid(model, at.split(":", 1)[1].split("+"))
        else:
            pos = [float(v) for v in eval(at, {}, ns)]
        items.append({"name": it["name"], "g": round(g, 2), "at_mm": [round(v, 2) for v in pos]})
        mtot += g; mom += g * np.array(pos)
    com = mom / mtot
    f = float(mm.get("mass_factor", 1.0))
    return {"items": items, "sum_g": round(mtot, 1), "mass_factor": f, "design_mass_g": round(mtot * f, 1),
            "com_mm": [round(v, 2) for v in com]}


# ---------------------------------------------------------------------------
class Study:
    def __init__(self, cfg, model, region, mass, mesh_opts, out, tag, log=print):
        self.cfg, self.model, self.region, self.mass = cfg, model, region, mass
        self.mesh_opts, self.out, self.tag, self.log = mesh_opts, Path(out), tag, log
        self.file_tag = tag
        self.mesher = "auto"
        mat = cfg["material"]
        self.S_in, self.S_il = mat["strength_inlayer"], mat["strength_interlayer"]
        self.E, self.nu = mat["E"], mat["nu"]

    def build(self):
        t0 = time.time()
        stl = self.model.stl("fea_" + self.region.part, self.region.box)
        import hashlib
        mkey = hashlib.sha1((Path(stl).name + json.dumps(self.mesh_opts, sort_keys=True)
                             + json.dumps(np.round(self.region.root_box, 3).tolist())).encode()).hexdigest()[:10]
        mcache = Path(stl).parent / f"mesh_{mkey}.npz"
        if mcache.exists():
            with np.load(mcache) as z:
                pts, tets = z["pts"].copy(), z["tets"].copy()
        else:
            pts, tets = mesh_stl(stl, self.region, mesher=self.mesher, **self.mesh_opts)
            np.savez(mcache, pts=pts, tets=tets)
        self.fea = MountFEA(pts, tets, self.region, self.E, self.nu)
        import trimesh
        X = pts[tets]
        vol_mesh = float(np.abs(np.einsum("ij,ij->i", np.cross(X[:, 1] - X[:, 0], X[:, 2] - X[:, 0]), X[:, 3] - X[:, 0])).sum() / 6)
        vol_stl = float(trimesh.load(stl).volume)
        self.mesh_info = {"tets": int(len(tets)), "dof": int(self.fea.ib.N), "vol_mesh": round(vol_mesh, 1),
                          "vol_stl": round(vol_stl, 1), "hole_fit": [round(float(v), 3) for v in self.fea.hole_fit if v is not None]}
        self.log(f"  mesh: {len(tets)} tets, {self.fea.ib.N} DOF (P2), volume {vol_mesh:.0f} vs STL {vol_stl:.0f} mm3, "
                 f"hole fit {self.mesh_info['hole_fit']}  [{time.time() - t0:.0f}s]")
        P = self.fea.mesh.p
        R = self.region
        # assessment zone: exclude support cut faces (artificial clamping) and the
        # load-application surfaces (bearing/contact edges); those are checked separately
        excl = np.zeros(P.shape[1], bool)
        for ax, val in R.fixed_planes:
            excl |= np.abs(P[ax] - val) < 2.0
        r_out = self.cfg["clamp"]["contact_r_frac"] * R.pad_r
        load_f = np.concatenate([self.fea.hole[i] for i in self.fea.hole]
                                + [self.fea.annulus(i, s, r_out) for (i, s) in self.fea.face])
        lv = np.unique(self.fea.mesh.facets[:, load_f])
        from scipy.spatial import cKDTree
        tree = cKDTree(P.T)
        near = tree.query_ball_point(P[:, lv].T, r=0.75)
        nl = np.zeros(P.shape[1], bool)
        for lst in near:
            nl[lst] = True
        self.zone = ~excl & ~nl
        self.hole_v = np.unique(self.fea.mesh.facets[:, np.concatenate(list(self.fea.hole.values()))])
        self.tree = tree
        # element centroids/volumes for the averaged (critical-distance) stress
        t = self.fea.mesh.t
        X = P[:, t]
        self.el_c = X.mean(axis=1).T
        a, b, c, d = X[:, 0], X[:, 1], X[:, 2], X[:, 3]
        self.el_v = np.abs(np.einsum("ij,ij->j", np.cross((b - a).T, (c - a).T).T, d - a)) / 6
        self.el_tree = cKDTree(self.el_c)
        self.boundary_tris = self.fea.mesh.facets[:, self.fea.bf].T

    # ------------------------------------------------------------------
    def bolt_loads(self, var):
        m = self.mass["design_mass_g"] / 1000.0
        g = np.array(var.get("g", [0, 0, 0]), float)
        body = m * G0 * g                                      # N, on the camera
        r = (np.array(self.mass["com_mm"]) - self.region.bolt)  # mm
        F = -body
        M = -np.cross(r, body)                                  # N*mm
        T = np.array(var.get("torque_Nm", [0, 0, 0]), float) * 1000.0
        return F, M - T

    def clamp_def(self, which):
        c = self.cfg["clamp"]
        R = self.region
        Fc = c["torque_Nm"] * 1000.0 / (c["nut_factor_K"] * c["bolt_d"])
        tmid = c["arm_mid_prong_t" if which == "nominal" else "arm_mid_prong_t_worn"]
        gap = self.model.params["prong_gap"]
        return {"F": Fc, "delta": max(0.0, (gap - tmid) / 2), "r_out": c["contact_r_frac"] * R.pad_r}

    def run_variant(self, var):
        fea = self.fea
        r_out = self.cfg["clamp"]["contact_r_frac"] * self.region.pad_r
        F, M = self.bolt_loads(var)
        f = fea.bolt_load(F, M, r_out)
        clamp = None
        if var.get("clamp"):
            clamp = self.clamp_def(var["clamp"])
            R = self.region
            yc = np.mean(R.finger_y)
            for i, fy in enumerate(R.finger_y):
                side = np.sign(round(fy - yc, 6))
                if side != 0:
                    f += fea.face_pressure(i, int(side), clamp["F"], clamp["r_out"])
        u = fea.solve(f, "free" if clamp is None else ("clamp", round(clamp["r_out"], 3)), clamp)
        Se, Sn = fea.stress_vertices(u)
        return u, Se, Sn, F, M, clamp

    def metrics(self, Sn, Se):
        ln = self.region.layer_normal
        sn, tau, p1, p2 = layer_components(Sn, ln)
        vm = von_mises(Sn)
        pr = principal(Sn)
        s1 = pr[:, 2]
        inpl = np.maximum(np.abs(p1), np.abs(p2))
        z = self.zone
        P = self.fea.mesh.p
        res = {}

        def peak(arr, name):
            k = int(np.argmax(np.where(z, arr, -np.inf)))
            return {"value": float(arr[k]), "at_mm": [round(float(v), 2) for v in P[:, k]], "node": k}

        res["von_mises"] = peak(vm, "vm")
        res["max_principal"] = peak(s1, "s1")
        res["interlayer_normal"] = peak(np.maximum(sn, 0), "sn")
        res["interlayer_shear"] = peak(tau, "tau")
        res["inlayer_principal_abs"] = peak(inpl, "inpl")
        res["peak_all_nodes_von_mises"] = float(vm.max())
        hv = self.hole_v
        res["bearing_min_principal"] = float(pr[hv, 0].min()) if len(hv) else 0.0
        util = np.maximum(np.maximum(sn, 0) / self.S_il, inpl / self.S_in)
        k = int(np.argmax(np.where(z, util, -np.inf)))
        res["util_peak"] = float(util[k])
        res["governing"] = "interlayer" if np.maximum(sn, 0)[k] / self.S_il >= inpl[k] / self.S_in else "in-layer"
        res["hotspot_mm"] = [round(float(v), 2) for v in P[:, k]]
        # critical-distance average (sphere r = 0.4 mm ~ one extrusion width) around the hotspot
        idx = self.el_tree.query_ball_point(P[:, k], r=0.4)
        if idx:
            Sel = Se[:, :, idx, :].mean(axis=3)
            w = self.el_v[idx]
            Sav = (Sel * w).sum(axis=2) / w.sum()
            sn_a, _, p1a, p2a = layer_components(Sav[:, :, None], ln)
            res["util_avg04"] = float(max(max(sn_a[0], 0) / self.S_il, max(abs(p1a[0]), abs(p2a[0])) / self.S_in))
        else:
            res["util_avg04"] = res["util_peak"]
        res["SF"] = 1.0 / max(res["util_peak"], 1e-12)
        res["SF_avg04"] = 1.0 / max(res["util_avg04"], 1e-12)
        fields = {"vm": vm, "sn": np.maximum(sn, 0), "s1": s1, "inpl": inpl, "util": util}
        return res, fields

    # ------------------------------------------------------------------
    def views(self):
        b = self.region.bolt
        if self.region.part == "body":
            return [("iso_front_below", 35, -30), ("iso_back_below", 215, -28), ("side", 90, 0),
                    ("from_below", 0, -89)]
        return [("iso_back", 200, 25), ("iso_back_low", 160, -25), ("side", 90, 0), ("from_top", 180, 89)]

    def hotspot_view(self, hp):
        return hotspot_view(self.fea.mesh.p.T, self.boundary_tris, hp)

    def zoom_box(self):
        R = self.region
        b = R.root_box
        return (b[:3] - 1, b[3:] + 1)

    def images(self, fields, res, lc, var_name, title_extra, full=False):
        imgs = []
        P = self.fea.mesh.p.T
        tris = self.boundary_tris
        gov = "sn" if res["governing"] == "interlayer" else "inpl"
        labels = {"vm": "von Mises stress", "sn": "interlayer normal stress (tension, print Z)",
                  "inpl": "in-layer principal |stress|", "s1": "max principal stress"}
        hp = res["hotspot_mm"]
        hv = self.hotspot_view(hp)
        plan = [("vm", self.views()[0]), (gov, hv), (gov, self.views()[0])]
        if full:
            plan += [("vm", v) for v in self.views()[1:]] + [("s1", self.views()[0])]
        for field, (vn, az, el) in plan:
            fn = self.out / f"{self.tag}_{lc}_{field}_{vn}.png"
            vmax = max(np.percentile(fields[field][self.zone], 99.95), 1e-6)
            render(P, tris, fields[field], fn, az=az, el=el, vmin=0 if field != "s1" else None, vmax=vmax,
                   title=f"{self.tag} {lc} ({var_name}): {labels[field]}",
                   label_lines=[title_extra, f"SF {res['SF']:.2f} ({res['governing']}); hot spot {hp}"],
                   mark=hp, mark_label=f"SF {res['SF']:.1f}",
                   up_hint="case axes; in use +X points DOWN (lens down)")
            imgs.append(fn.name)
        # close-up of the root
        fn = self.out / f"{self.tag}_{lc}_{gov}_rootzoom.png"
        vmax = max(np.percentile(fields[gov][self.zone], 99.95), 1e-6)
        render(P, tris, fields[gov], fn, az=hv[1], el=hv[2], vmin=0, vmax=vmax,
               title=f"{self.tag} {lc}: {labels[gov]} (root close-up)", zoom_box=self.zoom_box(),
               mark=hp, mark_label=f"SF {res['SF']:.1f}")
        imgs.append(fn.name)
        return imgs

    # ------------------------------------------------------------------
    def run(self, cases=None, images=True):
        out = {}
        self._gov_fields = {}
        worst_lc, worst_ratio = None, 1e9
        for lc, spec in self.cfg["load_cases"].items():
            if cases and lc not in cases:
                continue
            best = None
            rows = []
            for vi, var in enumerate(spec["variants"]):
                t0 = time.time()
                u, Se, Sn, F, M, clamp = self.run_variant(var)
                t_solve = time.time() - t0
                res, fields = self.metrics(Sn, Se)
                vname = ",".join(f"{k}={v}" for k, v in var.items())
                disp = self.fea.displacement_vertices(u)
                row = {"variant": vname, "F_N": np.round(F, 2).tolist(), "M_Nmm": np.round(M, 1).tolist(),
                       "clamp": clamp, "max_disp_mm": float(np.linalg.norm(disp, axis=1).max()), **res}
                row.pop("node", None)
                rows.append(row)
                self.log(f"  {lc} [{vname}] SF {res['SF']:.2f} ({res['governing']}) avg0.4 {res['SF_avg04']:.2f} "
                         f"vm {res['von_mises']['value']:.2f} sn+ {res['interlayer_normal']['value']:.2f} "
                         f"inpl {res['inlayer_principal_abs']['value']:.2f} @ {res['hotspot_mm']}  "
                         f"[solve {t_solve:.0f}s + post {time.time() - t0 - t_solve:.0f}s, {self.fea.last_iterations} CG it]")
                if not var.get("info_only") and (best is None or res["SF"] < best[0]["SF"]):
                    best = (res, fields, vname)
            target = self.cfg["targets"].get(lc)
            res, fields, vname = best
            self._gov_fields[lc] = {k: fields[k].astype(np.float32) for k in ("vm", "sn", "inpl", "s1")}
            entry = {"title": spec["title"], "target_SF": target, "SF": res["SF"], "SF_avg04": res["SF_avg04"],
                     "governing": res["governing"], "governing_variant": vname, "pass": res["SF"] >= target,
                     "variants": rows}
            if images:
                entry["images"] = self.images(fields, res, lc, vname, spec["title"])
            out[lc] = entry
            ratio = res["SF"] / target
            if ratio < worst_ratio:
                worst_lc, worst_ratio, worst = lc, ratio, (fields, res, vname, spec["title"])
        try:  # governing fields for re-rendering (work dir, not results)
            np.savez_compressed(self.model.work / f"{self.file_tag}_fields.npz", p=self.fea.mesh.p.T,
                                tris=self.boundary_tris, zone=self.zone,
                                **{f"{lc}_{k}": v for lc, (flds) in self._gov_fields.items() for k, v in flds.items()})
        except Exception as ex:  # pragma: no cover
            self.log(f"  (fields not saved: {ex})")
        if images and worst_lc:
            fields, res, vname, title = worst
            out[worst_lc]["images"] += self.images(fields, res, worst_lc + "_worst", vname, title, full=True)
        return out, worst_lc


def _ray_hits(orig, d, A, B, C, tmax=1e9):
    """Moller-Trumbore: does the ray orig + t d (t > 0) hit any triangle (A, B, C arrays)?"""
    e1, e2 = B - A, C - A
    pv = np.cross(d, e2)
    det = np.einsum("ij,ij->i", e1, pv)
    ok = np.abs(det) > 1e-12
    inv = np.where(ok, 1.0 / np.where(ok, det, 1), 0)
    tv = orig - A
    u = np.einsum("ij,ij->i", tv, pv) * inv
    qv = np.cross(tv, e1)
    v = (qv @ d) * inv
    t = np.einsum("ij,ij->i", e2, qv) * inv
    hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-6) & (t < tmax)
    return hit.any()


def hotspot_view(P, tris, hp):
    """Camera direction from which the hot spot is not hidden: ray-cast from (just outside) the hot
    spot along ~100 directions; prefer unobstructed ones close to a 3/4 view (|elevation| ~ 30 deg)."""
    hp = np.asarray(hp, float)
    A, B, C = P[tris[:, 0]], P[tris[:, 1]], P[tris[:, 2]]
    dist = np.linalg.norm(P - hp, axis=1)
    near = dist < 1.5
    out = hp - P[near].mean(axis=0) if near.sum() > 3 else np.array([0, 0, 1.0])
    out = out / (np.linalg.norm(out) + 1e-12)
    # only triangles not touching the hot spot neighbourhood can occlude it
    far = np.min(np.stack([np.linalg.norm(A - hp, axis=1), np.linalg.norm(B - hp, axis=1),
                           np.linalg.norm(C - hp, axis=1)]), axis=0) > 0.3
    A, B, C = A[far], B[far], C[far]
    best, best_score = None, -1e9
    for el in (-60, -40, -25, -10, 10, 25, 40, 60):
        for az in range(0, 360, 30):
            a, e = np.radians(az), np.radians(el)
            d = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)])
            if d @ out < 0.05:
                continue
            o = hp + 0.15 * out
            if _ray_hits(o, d, A, B, C):
                continue
            score = d @ out - 0.004 * abs(abs(el) - 30)
            if score > best_score:
                best, best_score = (az, el), score
    if best is None:  # fall back to the outward direction
        best = (float(np.degrees(np.arctan2(out[1], out[0]))), float(np.degrees(np.arcsin(np.clip(out[2], -1, 1)))))
    return ("hotspot", float(best[0]), float(np.clip(best[1], -85, 85)))


def rerender(json_path: Path, work_root: Path | None = None):
    """Re-make the PNGs of a finished run from <tag>.json + <tag>_fields.npz (no re-solve)."""
    d = json.loads(Path(json_path).read_text())
    tag = d["tag"]
    out = Path(json_path).parent
    roots = [Path(work_root)] if work_root else [Path(os.environ.get("FEA_WORK", Path.home() / ".cache" / "trellis_fea"))]
    cands = [p for r in roots for p in list(r.rglob(f"{tag}_fields.npz")) + list(r.rglob(f"{tag}__*_fields.npz"))]
    if not cands:
        raise FileNotFoundError(f"{tag}_fields.npz not found under {roots}")
    z = {}
    for c in sorted(cands, key=lambda p: p.stat().st_mtime):
        with np.load(c) as zz:
            z.update({k: zz[k] for k in zz.files})
    P, tris, zone = z["p"], z["tris"], z["zone"]
    part = d["region"]["part"]
    views = ([("iso_front_below", 35, -30), ("iso_back_below", 215, -28), ("side", 90, 0), ("from_below", 0, -89)]
             if part == "body" else
             [("iso_back", 200, 25), ("iso_back_low", 160, -25), ("side", 90, 0), ("from_top", 180, 89)])
    labels = {"vm": "von Mises stress", "sn": "interlayer normal stress (tension, print Z)",
              "inpl": "in-layer principal |stress|", "s1": "max principal stress"}
    for old in out.glob(f"{tag}_LC*.png"):
        old.unlink()
    worst = d.get("worst_case")
    for lc, e in d["cases"].items():
        row = next(v for v in e["variants"] if v["variant"] == e["governing_variant"])
        hp = row["hotspot_mm"]
        gov = "sn" if e["governing"] == "interlayer" else "inpl"
        hv = hotspot_view(P, tris, hp)
        imgs = []
        plan = [("vm", views[0], None), (gov, hv, None), (gov, views[0], None), (gov, hv, "rootzoom")]
        if lc == worst:
            plan += [("vm", v, None) for v in views[1:]] + [("s1", views[0], None)]
        rb = np.array(d["region"].get("root_box", [])) if d["region"].get("root_box") else None
        for field, (vn, az, el), mode in plan:
            f = z[f"{lc}_{field}"]
            vmax = max(float(np.percentile(f[zone], 99.95)), 1e-6)
            name = f"{tag}_{lc}_{field}_{'rootzoom' if mode else vn}.png"
            zb = None
            if mode == "rootzoom":
                c = np.asarray(hp); zb = (c - 9, c + 9)
            render(P, tris, f, out / name, az=az, el=el, vmin=0 if field != "s1" else None, vmax=vmax,
                   title=f"{tag} {lc} ({e['governing_variant']}): {labels[field]}",
                   label_lines=[e["title"], f"SF {e['SF']:.2f} ({e['governing']}), 0.4 mm-avg SF {e['SF_avg04']:.2f}; hot spot {hp}"],
                   mark=hp, mark_label=f"SF {e['SF']:.1f}", zoom_box=zb,
                   up_hint="case axes; in use +X points DOWN (lens down)")
            imgs.append(name)
        e["images"] = imgs
    Path(json_path).write_text(json.dumps(d, indent=1, default=float))
    return d


def merge_parts(out: Path, tag: str, cfg):
    parts = sorted(out.glob(f"{tag}__*.json"))
    if not parts:
        raise FileNotFoundError(f"no {tag}__*.json in {out}")
    docs = [json.loads(p.read_text()) for p in parts]
    prev = out / f"{tag}.json"
    if prev.exists():  # merge into an earlier merge (load-case groups finished at different times)
        docs.insert(0, json.loads(prev.read_text()))
    doc = docs[-1]
    cases = {}
    for d in docs:
        cases.update(d["cases"])
    order = list(cfg["load_cases"].keys())
    doc["cases"] = {k: cases[k] for k in order if k in cases}
    doc["tag"] = tag
    doc["all_pass"] = all(e["pass"] for e in doc["cases"].values())
    worst = min(doc["cases"], key=lambda k: doc["cases"][k]["SF"] / doc["cases"][k]["target_SF"])
    doc["worst_case"] = worst
    doc["runtime_s"] = max(d.get("runtime_s", 0) for d in docs)
    doc["parts"] = sorted(set(docs[0].get("parts", [])) | {p.name for p in parts})
    (out / f"{tag}.json").write_text(json.dumps(doc, indent=1, default=float))
    for p in parts:
        p.unlink()
    summarize(out)
    return out / f"{tag}.json"


# ---------------------------------------------------------------------------
def summarize(results_dir: Path):
    rows = []
    for j in sorted(results_dir.rglob("*.json")):
        if "__" in j.name or j.name.endswith("_convergence.json"):
            continue
        try:
            d = json.loads(j.read_text())
        except Exception:
            continue
        if "cases" not in d:
            continue
        cells = {lc: f"{e['SF']:.2f} ({e.get('SF_avg04', float('nan')):.1f}){'' if e['pass'] else ' x'}"
                 for lc, e in d["cases"].items()}
        model = d.get("variant") or (d.get("mass") or {}).get("model", "")
        rows.append((str(j.relative_to(results_dir).with_suffix("")).replace("\\", "/"), model,
                     d.get("note", ""), cells, d.get("mesh", {}).get("tets", 0), d.get("all_pass")))
    lines = ["# FEA iteration summary", "",
             "Safety factor per load case: peak SF, then (SF averaged over 0.4 mm at the hot spot). Both are the "
             "minimum over the sign and direction variants. `x` = peak below target, `-` = not run.",
             "Targets: LC1 >= 5 (creep), LC2-LC4 >= 3, LC5/LC6 >= 2. The plain peak governs for filleted corners; "
             "for sharp (singular) corners use the 0.4 mm value, see README.", ""]
    if rows:
        lcs = sorted({lc for r_ in rows for lc in r_[3]}, key=lambda s: (len(s), s))
        lines.append("| run | model | change | " + " | ".join(lcs) + " | all run cases pass | tets |")
        lines.append("|---|---|---|" + "---|" * len(lcs) + "---|---|")
        for tag, var, note, cells, nt, ok in rows:
            lines.append(f"| {tag} | {var} | {note} | " + " | ".join(cells.get(lc, "-") for lc in lcs)
                         + f" | {'yes' if ok else 'no'} | {nt} |")
    (results_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return results_dir / "summary.md"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scad", nargs="?", help="scad file (default: from --variant in load_cases.yaml)")
    ap.add_argument("-D", dest="defines", action="append", help="OpenSCAD override name=value (repeatable)")
    ap.add_argument("--variant", default=None, help="variant from load_cases.yaml (main, hq)")
    ap.add_argument("--mass-model", default=None, help="mass model name from load_cases.yaml")
    ap.add_argument("--config", default=str(HERE / "load_cases.yaml"))
    ap.add_argument("--out", default=str(HERE / "results"))
    ap.add_argument("--tag", default=None)
    ap.add_argument("--note", default="", help="free text for the summary table")
    ap.add_argument("--cases", default=None, help="comma list, e.g. LC1,LC5")
    ap.add_argument("--margin", type=float, default=12.0, help="mm of floor/wall kept around the fingers")
    ap.add_argument("--depth", type=float, default=12.0, help="mm of the supporting wall kept (bottom mount)")
    ap.add_argument("--h-max", type=float, default=2.2)
    ap.add_argument("--h-root", type=float, default=0.4)
    ap.add_argument("--h-hole", type=float, default=0.6)
    ap.add_argument("--converge", action="store_true", help="mesh-convergence study at the hot spot")
    ap.add_argument("--levels", default="1,0.7,0.5,0.35", help="--converge: h_root factors")
    ap.add_argument("--mesher", default="auto", choices=["auto", "reparam", "fixed"],
                    help="gmsh strategy: reparametrised remesh, or keep+refine the STL surface (sliver-ridden STLs)")
    ap.add_argument("--no-png", action="store_true")
    ap.add_argument("--summarize", default=None, help="only rebuild <dir>/summary.md")
    ap.add_argument("--rerender", default=None, help="re-make the PNGs of results/<tag>.json from the saved fields")
    ap.add_argument("--part", default=None, help="write <tag>__<part>.json (run load-case groups in parallel; the mesh is cached)")
    ap.add_argument("--merge", default=None, help="merge <out>/<tag>__*.json into <out>/<tag>.json")
    a = ap.parse_args(argv)

    if a.merge:
        print(merge_parts(Path(a.out), a.merge, yaml.safe_load(Path(a.config).read_text())))
        return 0
    if a.rerender:
        rerender(Path(a.rerender))
        print("re-rendered", a.rerender)
        return 0
    if a.summarize:
        print(summarize(Path(a.summarize)))
        return 0
    cfg = yaml.safe_load(Path(a.config).read_text())
    defines, scad, mm_name = {}, a.scad, a.mass_model
    if a.variant:
        v = cfg["variants"][a.variant]
        scad = scad or str((Path(a.config).parent / v["scad"]).resolve())
        defines.update(v.get("defines", {}))
        mm_name = mm_name or v.get("mass_model")
    defines.update(parse_defines(a.defines))
    if not scad:
        ap.error("give a scad file or --variant")
    mm_name = mm_name or "main"
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    tag = a.tag or (a.variant or Path(scad).stem)
    t0 = time.time()
    print(f"[{tag}] {scad} {defines}")
    model = ScadModel(scad, defines)
    p = model.params
    region = mount_region(p, margin=a.margin, depth=a.depth)
    mass = {"model": mm_name, **mass_properties(model, cfg["mass_models"][mm_name])}
    print(f"  mount {p['mount_pos']} x{p['mount_prongs']}, bolt at {np.round(region.bolt, 2).tolist()}, "
          f"mass {mass['design_mass_g']} g, CoM {mass['com_mm']}")
    cases = a.cases.split(",") if a.cases else None
    mesh_opts = dict(h_max=a.h_max, h_root=a.h_root, h_hole=a.h_hole)

    if a.converge:
        conv = []
        for fac in [float(x) for x in a.levels.split(",")]:
            mo = dict(h_max=a.h_max * min(1, fac * 1.4), h_root=a.h_root * fac, h_hole=a.h_hole * min(1, fac * 1.4))
            st = Study(cfg, model, region, mass, mo, out, tag)
            st.mesher, st.file_tag = a.mesher, f"{tag}__conv{fac:g}"
            st.build()
            r, _ = st.run(cases=cases, images=False)
            conv.append({"h_root": mo["h_root"], "tets": len(st.fea.mesh.t.T), "dof": int(st.fea.ib.N),
                         "SF": {k: v["SF"] for k, v in r.items()}, "SF_avg04": {k: v["SF_avg04"] for k, v in r.items()},
                         "hotspot": {k: next(x["hotspot_mm"] for x in v["variants"] if x["variant"] == v["governing_variant"]) for k, v in r.items()}})
            print(json.dumps(conv[-1]))
        (out / f"{tag}_convergence.json").write_text(json.dumps(conv, indent=1))
        return 0

    st = Study(cfg, model, region, mass, mesh_opts, out, tag)
    st.mesher = a.mesher
    if a.part:
        st.file_tag = f"{tag}__{a.part}"
    st.build()
    results, worst = st.run(cases=cases, images=not a.no_png)
    doc = {"tag": tag, "variant": a.variant or "", "note": a.note, "scad": repo_path(scad), "defines": defines,
           "params": {k: p.get(k) for k in ("OL", "OW", "H", "mount_pos", "mount_prongs", "prong_t", "prong_gap",
                                             "prong_r", "mount_hole_d", "mount_hole_h", "floor_t", "front_t", "wall",
                                             "back_pad", "mount_fillet_r", "mount_web_t", "mount_rib", "mount_block",
                                             "mount_pad", "prong_fillet", "prong_fillet_out", "prong_end_fillet",
                                             "prong_gusset", "ef_chamfer", "style")},
           "region": {"part": region.part, "box": np.round(region.box, 2).tolist(), "bolt": region.bolt.tolist(),
                      "fixed_planes": [[int(ax), float(v)] for ax, v in region.fixed_planes],
                      "layer_normal": region.layer_normal.tolist(), "print": region.print_note},
           "mass": mass, "mesh": {**st.mesh_info, **mesh_opts},
           "material": cfg["material"], "clamp": cfg["clamp"], "cases": results, "worst_case": worst,
           "all_pass": all(e["pass"] for e in results.values()), "runtime_s": round(time.time() - t0, 1)}
    ftag = tag if not a.part else f"{tag}__{a.part}"
    (out / f"{ftag}.json").write_text(json.dumps(doc, indent=1, default=float))
    if not a.part:
        summarize(out)
    print(f"  -> {out / (ftag + '.json')}  all pass: {doc['all_pass']}  worst: {worst}  [{time.time() - t0:.0f}s]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
