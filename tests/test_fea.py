"""Tests for hardware/case/fea (GoPro-mount stress test).

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_fea.py"

1. Cantilever beam (P2 tets, AMG-CG) vs Euler-Bernoulli/Timoshenko:
   tip deflection and bending stress within 10 %.
2. run_fea end to end on a tiny scad (plate + wall + two GoPro fingers),
   coarse mesh, two load cases.  Skipped when OpenSCAD/gmsh are missing.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
FEA = ROOT / "hardware" / "case" / "fea"
if str(FEA) not in sys.path:
    sys.path.insert(0, str(FEA))

try:
    import gmsh  # noqa: F401
    import skfem  # noqa: F401
    HAVE_FEA = True
except ImportError:  # pragma: no cover
    HAVE_FEA = False


def _have_openscad():
    try:
        from fea_geom import find_openscad
        find_openscad()
        return True
    except Exception:
        return False


TINY_SCAD = r"""
part = "assembly";  print_orient = true;
mount_pos = "bottom";  mount_prongs = 2;
prong_t = 3.0;  prong_gap = 3.2;  prong_r = 7.5;  mount_hole_d = 5.2;  mount_hole_h = 9;
OL = 24;  OW = 26;  H = 16;  wall = 2;  floor_t = 2;  front_t = 3;  top_t = 2;  tol = 0.25;
front_in = OL - front_t;
prong_tot = mount_prongs*prong_t + (mount_prongs-1)*prong_gap;
mount_p = [OL - prong_r, OW/2, -mount_hole_h];
$fn = 24;  eps = 0.01;
module prongs(n) {
    tot = n*prong_t + (n-1)*prong_gap;
    for (i = [0:n-1]) translate([0, -tot/2 + i*(prong_t + prong_gap) + prong_t, 0])
        rotate([90,0,0]) linear_extrude(prong_t) children();
}
module bottom_finger_2d() difference() {
    hull() { translate([-prong_r, -eps]) square([2*prong_r, 0.6]);
             translate([0, -mount_hole_h]) circle(r=prong_r); }
    translate([0, -mount_hole_h]) circle(d=mount_hole_d);
}
module body() intersection() {
    translate([-1, -50, -50]) cube([OL + 1, OW + 100, H + 100]);
    union() {
        cube([OL, OW, floor_t]);
        translate([front_in, 0, 0]) cube([front_t, OW, H]);
        translate([OL - prong_r + 0.3, OW/2, eps]) prongs(mount_prongs) bottom_finger_2d();
    }
}
module lid() cube([1, 1, 1]);
if (part == "body") body();
else lid();
"""


@unittest.skipUnless(HAVE_FEA, "scikit-fem / gmsh not installed")
class TestCantilever(unittest.TestCase):
    def test_beam_vs_analytic(self):
        import gmsh
        from fea_geom import MountRegion
        from fea_solve import MountFEA

        L, b, h, P, E, nu = 40.0, 6.0, 4.0, 10.0, 2000.0, 0.38
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.model.occ.addBox(0, 0, 0, L, b, h)
            gmsh.model.occ.synchronize()
            gmsh.option.setNumber("Mesh.MeshSizeMax", 2.0)
            gmsh.model.mesh.generate(3)
            tags, c, _ = gmsh.model.mesh.getNodes()
            pts = c.reshape(-1, 3)
            idx = {int(t): i for i, t in enumerate(tags)}
            _, _, en = gmsh.model.mesh.getElements(3)
            T = np.array([idx[int(n)] for n in en[0]]).reshape(-1, 4)
        finally:
            gmsh.finalize()
        R = MountRegion("body", None, [(0, 0.0)], np.array([L, b / 2, h / 2]), [], 3, 2.6, 7.5, (0, 0), None,
                        np.array([1.0, 0, 0]), "")
        fea = MountFEA(pts, T, R, E, nu)
        p = fea.mesh.p
        end = fea.bf[np.all(np.abs(p[0, fea.mesh.facets[:, fea.bf]] - L) < 1e-6, axis=0)]
        f, res, _ = fea._traction_vec(end, lambda x, n: np.array([0 * x[0], 0 * x[0], -np.ones_like(x[0])]))
        f *= P / abs(res[2])
        u = fea.solve(f, "free")
        d = fea.displacement_vertices(u)
        tip = -d[np.abs(p[0] - L) < 1e-6, 2].mean()
        I = b * h ** 3 / 12
        G = E / (2 * (1 + nu))
        timo = P * L ** 3 / (3 * E * I) + P * L / (5 / 6 * G * b * h)
        self.assertLess(abs(tip - timo) / timo, 0.10, f"tip {tip:.3f} vs {timo:.3f}")
        _, Sn = fea.stress_vertices(u)
        sel = (np.abs(p[0] - L / 2) < 1e-6) & (np.abs(p[2] - h) < 1e-6)
        self.assertTrue(sel.any())
        sx = Sn[0, 0][sel].mean()
        sa = P * (L / 2) * (h / 2) / I
        self.assertLess(abs(sx - sa) / sa, 0.10, f"sigma {sx:.2f} vs {sa:.2f}")


@unittest.skipUnless(HAVE_FEA and _have_openscad(), "OpenSCAD / FEA stack not available")
class TestRunFeaTiny(unittest.TestCase):
    def test_tiny_mount(self):
        import yaml
        import run_fea
        tmp = Path(tempfile.mkdtemp(prefix="fea_test_"))
        try:
            (tmp / "tiny.scad").write_text(TINY_SCAD)
            cfg = yaml.safe_load((FEA / "load_cases.yaml").read_text())
            cfg["mass_models"] = {"tiny": {"mass_factor": 1.0, "items": [{"name": "m", "g": 150, "at": "[OL/2, OW/2, 40]"}]}}
            cfg["load_cases"] = {"LC2": {"title": "knock", "variants": [{"g": [5, 0, 0]}]},
                                 "LC5": {"title": "clamp", "variants": [{"clamp": "nominal"}]}}
            (tmp / "cases.yaml").write_text(yaml.safe_dump(cfg))
            os.environ["FEA_WORK"] = str(tmp / "work")
            rc = run_fea.main([str(tmp / "tiny.scad"), "--config", str(tmp / "cases.yaml"), "--mass-model", "tiny",
                               "--out", str(tmp / "out"), "--tag", "tiny", "--margin", "4", "--depth", "6",
                               "--h-max", "3.0", "--h-root", "1.6", "--h-hole", "1.4", "--no-png"])
            self.assertEqual(rc, 0)
            d = json.loads((tmp / "out" / "tiny.json").read_text())
            self.assertEqual(d["region"]["part"], "body")
            for lc in ("LC2", "LC5"):
                sf = d["cases"][lc]["SF"]
                self.assertTrue(np.isfinite(sf) and 0.05 < sf < 1e4, f"{lc} SF {sf}")
            # bolt reaction: 5 g on 150 g along X
            row = d["cases"]["LC2"]["variants"][0]
            self.assertAlmostEqual(abs(row["F_N"][0]), 0.150 * 9.81 * 5, places=1)
            # hole centre fitted at the finger centre (x = OL - r + 0.3, z = -9)
            self.assertAlmostEqual(d["region"]["bolt"][0], 24 - 7.5 + 0.3, delta=0.15)
            self.assertAlmostEqual(d["region"]["bolt"][2], -9, delta=0.15)
            self.assertTrue((tmp / "out" / "summary.md").exists())
        finally:
            os.environ.pop("FEA_WORK", None)
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
