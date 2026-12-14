# Digital stress test (FEA) of the GoPro mount

A linear finite-element check of the case's GoPro fingers and the wall or floor they grow from.
It runs on any of the case scads (or a modified copy), with `-D` overrides.
Results go to `results/` (one JSON plus heat-map PNGs per run, and `summary.md`). Design advice and the iteration history are in `RECOMMENDATIONS.md`.

> This is a screening tool. It does not replace the physical hang, twist and clamp tests in `PRINTING.md`.

## Quick start

```powershell
# from the repo root (Windows venv shown; any OS works the same)
.venv\Scripts\python hardware\case\fea\run_fea.py --variant main --tag main_baseline
.venv\Scripts\python hardware\case\fea\run_fea.py --variant hq   --tag hq_baseline

# any scad + overrides + own output folder (e.g. the bio style)
.venv\Scripts\python hardware\case\fea\run_fea.py hardware\case\trellis_case.scad `
    -D cable=fold -D cable_len=200 -D cam_variant=wide -D style=bio `
    --mass-model main --out hardware\case\fea\results\bio --tag bio1 --margin 16 --note "bio ribs"

# mesh-convergence study at the hot spot (no images)
.venv\Scripts\python hardware\case\fea\run_fea.py --variant main --converge --cases LC5

# rebuild a summary table from all JSONs under a folder
.venv\Scripts\python hardware\case\fea\run_fea.py --summarize hardware\case\fea\results
```

The first run of a design takes about 5 to 10 minutes: OpenSCAD renders the region plus the full body and lid for the centre of mass, then the solve runs.
Reruns reuse the cached STLs from `%USERPROFILE%\.cache\trellis_fea` (override with `FEA_WORK=...`).
The unit tests are in `tests/test_fea.py`.

### CLI

| option | meaning |
|---|---|
| `scad` | scad file; optional when `--variant` is given |
| `-D name=value` | OpenSCAD override, repeatable. Strings need no quotes: `-D mount_pos=back` |
| `--variant main\|hq` | scad, defines and mass model from `load_cases.yaml` (`main` = Wide + fold-200; `hq` = HQ + heaviest C lens) |
| `--mass-model` | mass model in `load_cases.yaml` (`main`, `hq`) |
| `--out DIR` / `--tag NAME` / `--note TEXT` | output folder, file prefix, and a note for the summary table |
| `--cases LC1,LC5` | run only these load cases |
| `--margin MM` | how much floor or wall around the fingers is kept (default 12). Raise it when ribs or blocks reach further out. |
| `--depth MM` | bottom mount: how far up the front wall the region goes (default 12) |
| `--h-root / --h-hole / --h-max` | element size at the finger roots, at the hole, and far away (mm; default 0.4 / 0.6 / 2.2) |
| `--converge` / `--levels F,F,..` | rerun at h_root x each level (default 1,0.7,0.5,0.35) and write `<tag>_convergence.json` |
| `--mesher auto\|reparam\|fixed` | gmsh strategy (see Pipeline step 3). `fixed` skips straight to the keep-the-STL-surface mesher, for geometry whose STL is full of slivers (the filleted back mount) |
| `--part NAME` | write `<tag>__NAME.json` only, so that load-case groups can run in parallel processes (the mesh is cached, so only the first process meshes) |
| `--merge TAG` | merge `<out>/TAG__*.json` into `<out>/TAG.json` (added to an existing `TAG.json`, so delete that first to start fresh), delete the part files and refresh `summary.md` |
| `--rerender JSON` | rebuild the PNGs of a result from the fields saved in the work directory (no re-solve) |
| `--summarize DIR` | rebuild `summary.md` from every result JSON under DIR |
| `--no-png` | skip the images |

Parallel example (4 processes, about 4x faster on a multi-core machine):

```
for p in "a LC1,LC2" "b LC3" "c LC4" "d LC5,LC6"; do set -- $p
  .venv/Scripts/python hardware/case/fea/run_fea.py --variant main --tag my_run --part $1 --cases $2 &
done; wait
.venv/Scripts/python hardware/case/fea/run_fea.py --merge my_run
```
Start the first one alone and launch the others once it prints `mesh:`, or they all mesh at once.

Result JSONs store the scad path relative to the repo root. A scad outside the repo (a scratch copy) is stored as `<outside repo>/<last folders>`, never as a local absolute path.

## Pipeline

1. **Private scad copy** (`fea_geom.py`). The scad's folder is copied to the work directory. The copy gets an FEA output block spliced in just before the `if (part == "body")` output chain. That block adds the parts `fea_echo`, `fea_body`/`fea_lid` (the part intersected with a box) and `fea_body_full`/`fea_lid_full`. Project files are never modified. A scad works with the tool if it keeps the following interface:
   * `body()` and `lid()` modules, and a `part` variable whose output chain starts with `if (part == "body")`;
   * the variables `mount_pos` (`bottom` or `back`), `mount_p` (bolt centre `[x, y, z]`), `mount_prongs`, `prong_t`, `prong_gap`, `prong_r`, `mount_hole_d`, `mount_hole_h`, `OL`, `OW`, `H`, `wall` and `floor_t`.
   Extras such as pads, fillets, gussets and ribs need no support from the tool: whatever geometry falls inside the box is analysed.
2. **Mount region.** The box extracted around the fingers depends on the mount:
   * **Bottom mount (body):** the fingers, plus the floor `--margin` mm behind and beside them, plus the front wall up to `--depth` mm. The clamped (fixed) faces are the floor's back cut (x = const), the two side cuts (y = const) and the wall's top cut (z = const). The front face and the underside are free.
   * **Back mount (lid):** the fingers, plus any pad, plus the back wall `--margin` mm around them, and everything up to 0.5 mm inside the wall. The clamped faces are the side cuts (y = const) and the top/bottom cuts (z = const). The inside slice is free, so standoff stubs are not anchored.
   * In both cases the bolt centre is re-fitted to the meshed hole wall (least-squares circle). This matters because the current scad's fingers stand 0.3 mm proud of `mount_p`.
3. **Mesh** (gmsh, every attempt in a child process because gmsh can abort() the whole interpreter). The element size is ~0.4 mm in a thin slab at the finger roots (from 2.5 mm below to 1 mm above the root plane, over the root box), ~0.7 mm in the rest of the root box (fillets, pad, floor or wall under the root) and ~0.6 mm on the hole wall. It grows by 0.45 mm per mm of distance, up to 2.2 mm. Strategies, tried in order until one works:
   1. *reparam*: the STL is classified into smooth patches (35 degree feature angle), reparametrised and remeshed, then filled (Delaunay, then HXT). Best quality, but it fails on STLs with sliver triangles, and it can hang (each attempt is killed after 5 minutes).
   2. *fixed*: the STL triangles are kept and split conformingly (red-green refinement) down to the size field, then the volume is filled (Delaunay, then HXT). It always works on a closed STL. The tet volume can come out up to ~0.7 % below the STL volume (sliver triangles are left out); the log prints both volumes.
   The mesh is cached in the work directory (`mesh_<hash>.npz`, keyed by the STL, size settings and root box), so rerunning other load cases on the same geometry skips meshing.
4. **FEA** (`fea_solve.py`, scikit-fem). Linear elasticity on **quadratic (P2, 10-node) tetrahedra**. The stiffness is assembled with a vectorised kernel and solved by conjugate gradients with a small smoothed-aggregation AMG preconditioner (`fea_amg.py`). scipy's SuperLU took more than 10 minutes on a 40k-DOF P2 system, and pyamg is not installed.
5. **Stress.** The stress tensor is evaluated at every element vertex and averaged at the nodes. For each load case the tool reports:
   * von Mises stress;
   * the maximum principal stress;
   * the **interlayer normal stress** σn = n·σ·n, where n is the print layer normal (print Z) in case coordinates, plus the interlayer shear;
   * the **in-layer principal stress** (principal stress of the 2-D stress in the layer plane).
6. **Safety factor** at each node: SF = 1 / max( σn⁺ / 15 MPa , |σ_in-layer| / 45 MPa ). The governing criterion (`interlayer` or `in-layer`) and the hot-spot coordinates are recorded. Each load case is evaluated for all of its sign and direction variants, and the worst one counts.
7. **Output.** `<tag>.json` holds the parameters, region, mass and CoM, mesh, each variant's bolt force and moment, the peaks with their locations, the safety factors and pass/fail. `<tag>_<LC>_<field>_<view>.png` are heat maps with a colour bar in MPa and a circle on the hot spot. For the worst case there are 4 views plus a close-up of the root.

## Print orientation, and why it matters

| part | printed | layer normal (print Z) in case axes | fingers |
|---|---|---|---|
| body (bottom fingers) | front face down | **case X** | The finger plates stand on edge and the finger length runs in the layer plane: finger bending is **in-layer**. The **floor** under the fingers bends with σxx, which is **across the layers**. |
| lid (back fingers) | top down | **case Z** | The finger length (case X) runs in the layer plane: finger bending is **in-layer**. The **back wall** bends with σzz, which is **across the layers**. |

## Loads (all in `load_cases.yaml`)

The camera hangs **lens down**, so gravity acts along case **+X**. A load vector g (in g) acts on the design mass at its centre of mass. The arm reacts at the bolt centre with
F = −m·g·9.81 and M = −(r_CoM − r_bolt) × F_body, plus any pure torque.

* **Mass, main case** (Wide + fold-200): body 29.4 g + lid 46.7 g (slicer), Pi 5 46 g, heatsink 8 g, CM3 Wide 4 g, RTC cell 3 g, ribbon 3 g, screws and inserts 6 g, for a sum of 146 g. Multiplied by 1.10 for unknowns, the design mass is **161 g**. The CoM of each printed part is the centroid of its rendered solid.
* **Mass, HQ:** the scad's own estimates (case 100 g, Pi + heatsink 58 g, HQ camera 30 g) plus the heaviest lens preset (`c_45x59`, 145 g with the C-CS adapter), multiplied by 1.10.

| LC | load | target SF |
|---|---|---|
| LC1 | 1 g static weight (sustained, so creep) | ≥ 5 (stress ≤ 20 % of strength) |
| LC2 | ±5 g vertical knock (X) | ≥ 3 |
| LC3 | 1 g weight + 3 g lateral knock (±Y, ±Z), including the CoM moment | ≥ 3 |
| LC4 | 1 g weight + 0.5 N·m twist about the bolt axis (Y), the hanging axis (X) and Z, both senses | ≥ 3 |
| LC5 | thumb-screw clamp: 1 N·m on M5 with K = 0.2 gives **1000 N** across the stack, plus gap closing δ = (3.2 − 3.0)/2 = **0.1 mm** per finger onto the arm's middle prong. A worn or thin 2.8 mm prong (δ = 0.2 mm) is reported as a sensitivity case, not used for pass/fail. | ≥ 2 |
| LC6 | LC5 (nominal) ± 5 g vertical knock | ≥ 2 |

**How the bolt loads are applied** (each traction is rescaled numerically so its resultant is exact):

* **In-plane bolt force on finger i.** Cosine bearing pressure p0·cos θ over the half of the hole wall the bolt presses on. A force along the bolt axis is applied as uniform pressure on the contact annulus of the face it pushes on.
* **Moment about the bolt axis.** Uniform tangential (friction) traction on all four contact annuli.
* **Moments about X or Z.** Opposite bearing forces on the two fingers, as a couple across the 6.2 mm finger pitch.
* **Contact annulus.** The hole radius (2.6 mm) out to 0.8·prong_r = 6 mm. The prong edges are chamfered and rounded, so the full 7.5 mm disc does not bear.
* **Clamp (LC5/LC6).** The inner-face annulus of each finger gets a prescribed displacement of δ toward the gap centre, on the normal component only; in-plane it slides freely (a rigid middle prong). The outer-face annulus carries the 1000 N clamp pressure.

## Assumptions and limits (read these before trusting a number)

* **PETG is modelled as isotropic and linear-elastic** (E = 2.0 GPa, ν = 0.38). Anisotropy is only accounted for in the strength check: the interlayer allowable is 15 MPa (conservative), the in-layer allowable 45 MPa. Interlayer shear is reported but not used in the safety factor.
* **Creep** (LC1): the sustained stress must stay ≤ 20 % of the governing strength (SF ≥ 5) for a 20–30 °C humid grow room. PETG creep rupture at ~25 % of the short-term strength over months is plausible. Treat 20–25 % as a band, not a hard line.
* **The bolt contact is a prescribed traction**, not a contact solution: no friction slip, no washer, and the arm's prongs are rigid. Peak stresses at the edges of the loaded patches are artefacts. Nodes within 0.75 mm of any loaded or prescribed surface, and within 2 mm of the clamped cut faces, are excluded from the hot-spot search. Bearing stress on the hole wall is reported separately (`bearing_min_principal`).
* **The clamp case (LC5) imposes the gap closure as a rigid, flat displacement** of the contact disc (r = 0.8 x prong_r) on the inner faces. The edge of that disc on the finger neck produces an interlayer stress peak that depends on this idealisation; a real arm prong is plastic and the contact spreads. `RECOMMENDATIONS.md` reports the root and the contact edge separately. Because the load is a displacement, a stiffer finger sees *more* stress: bigger fillets do not always help here.
* **In-plane bolt loads go into the hole wall as bearing, with no friction credit.** A tight thumb screw (about 1000 N preload) can carry far more by face friction, so the finger-tip lug stresses under side knocks are an upper bound for a loose screw.
* **Cut-face clamping.** The rest of the case is replaced by fixed cut faces 12 mm away. Real cases are somewhat softer there. This mainly affects stresses near the cut, not at the finger roots.
* **Sharp re-entrant corners are singular.** The peak grows without bound as the mesh is refined, so a sharp-corner peak is not a real stress. `SF_avg04` gives the stress averaged over a 0.4 mm sphere (about one extrusion width) around the hot spot, a critical-distance style value. Use it to judge sharp designs. For filleted designs the plain peak converges and governs (see the `--converge` output).
* **The 1.10 mass factor and the 5 g / 3 g / 0.5 N·m knock levels are engineering guesses.** Everything is linear, so an SF scales inversely with the load: twice the knock gives half the SF.
* **Real prints vary.** Layer adhesion depends on temperature, cooling and moisture in the filament; voids and seams add more scatter. **Still do the physical tests:** hang about 5x the weight for 24 h, twist by hand, tighten the clamp with a thin mating mount, then check the roots for whitening.
