# Trellis Cam: GoPro mount stress test report

**Scope:** the 2-finger GoPro-style mount on the back of the Trellis Cam PETG case: the main case in the prototype configuration (Pi 5 + Camera Module 3 Wide, 200 mm folded cable, USB-A opening, side badge) in the **classic** and **bio** styles, and the **HQ** camera case (`hq/`) with its heaviest lens. **Type:** digital (finite-element analysis, FEA); **no physical test has been done yet** (section 7). **Date:** 2026-12-15. **Sources:** `hardware/case/fea/` (README, RECOMMENDATIONS incl. §8, `load_cases.yaml`, `results/`), `hardware/case/README.md`, `hardware/case/PRINTING.md`, `docs/prototype/TEST_PLAN.md`. Numbers that were never calculated are marked **not computed**.

## 1. Summary

**What was tested.** The camera hangs lens-down from a GoPro arm by two 3 mm printed fingers. We checked by computer whether the fingers and the wall they grow from survive six loads: the weight held for months (LC1), knocks (LC2, LC3), a twist by hand (LC4) and tightening the thumb screw (LC5, LC6). The result is a **safety factor (SF)**: the strength of the plastic divided by the highest stress the load causes. SF 2 means the load could double before the calculated stress reaches the strength of the plastic. Each load case has a target SF (5 for the long-term hang; 3 for knocks and twist; 2 for the clamp).

**Verdict per build:**

| Build | Verdict | What to do |
|---|---|---|
| **Main case, classic style** | **Passes all six load cases.** Thinnest margins: twist LC4 3.04 (target 3) and clamp LC5/LC6 2.16/2.14 (target 2). | Use as designed. Tighten the thumb screw finger-tight + ¼ turn. |
| **Main case, bio style** | **Better than classic in LC1–LC4. Clamp cases LC5/LC6 peak at 1.996 / 1.986, just under the target of 2.** That peak sits at the edge of the modelled clamp contact, a point whose value changes with the mesh (it does not converge), so it is not trusted as a real stress. The trusted finger-root values are **2.35 / 2.30**: they pass, but they are about 8 % below classic. | **Final: keep `mount_hole_h` 13** (shipped as `*_wide_fold200_usb_bio.stl`). Longer fingers were run and rejected (section 5.4): 14 leaves the clamp peaks under 2 (1.957 / 1.946); 15 passes the clamp (2.51 / 2.50) but drops the twist LC4 to **2.76** at the finger-tip ring. Same tightening rule as classic (finger-tight + ¼ turn, never crank, no worn arms); the physical clamp test MNT-03 and inspection MNT-04 decide. |
| **HQ case** (heaviest lens, 366 g design mass) | **Fails the 3 g side knock (LC3): SF 2.43 against 3**, at the finger-tip ring, assuming a loose thumb screw. Also, its LC6 peak is 1.98 (target 2) at the same non-converging contact edge; its root value 2.37 passes. Everything else passes. | **Tighten the thumb screw firmly** (friction then carries the side load), or use `mount_pos = "quarter20"` (a steel 1/4"-20 nut; **not analysed**). |

**Before → after** (peak SF, minimum over all directions of each load case; **bold** = below target):

| LC | Target | Main: original bottom mount (r0) | **Main classic, final** | **Main bio, final** | HQ: first back-mount proposal (r1) | **HQ, final (r3)** |
|---|---|---|---|---|---|---|
| LC1 hang (creep) | 5 | 7.49 | 146.6 | 245.7 | 39.7 | 69.0 |
| LC2 knock 5 g | 3 | **1.50** | 29.3 | 49.1 | 7.95 | 13.8 |
| LC3 side 3 g | 3 | **1.07** | 9.19 | 10.17 | **1.66** | **2.43** |
| LC4 twist | 3 | **0.46** | 3.04 | 3.36 | **1.49** | 3.14 |
| LC5 clamp | 2 | **0.92** | 2.16 (root 2.56) | **2.00** (1.996; root 2.35) | **1.05** | 2.00 (2.003; root 2.48) |
| LC6 clamp + 5 g | 2 | **0.84** | 2.14 (root 2.50) | **1.99** (1.986; root 2.30) | **1.00** | **1.98** (root 2.37) |

Section 4 gives the design steps from the failing original to the final geometry. **Not yet confirmed by a physical test** (MNT-01…04 pending); model limits are in section 6.

## 2. Method <!--pb-->

### 2.1 What is modelled

The case is a parametric OpenSCAD model (`hardware/case/trellis_case.scad`, HQ: `hardware/case/hq/trellis_case_hq.scad`). The FEA tool `hardware/case/fea/run_fea.py` works directly from the scad file:

1. It copies the scad (project files are never modified) and has OpenSCAD render the **mount region**: the two fingers, the doubler pad and the back wall up to `--margin` = 12 mm around them, cut out of the lid. It also renders the full body and lid to find the centre of mass.
2. **Mesh.** gmsh meshes that region with **quadratic 10-node tetrahedra (P2)**. Element size is about 0.4 mm at the finger roots, about 0.6 mm on the bolt hole wall and up to 2.2 mm far away. The final runs used the "fixed" strategy, which keeps the STL surface triangles and splits them down to size. The final meshes have 125 000–135 000 elements and 0.55–0.59 million degrees of freedom.
3. **Solve.** Linear elasticity with scikit-fem, conjugate gradients with an algebraic-multigrid preconditioner.
4. **Stress.** Stresses are averaged at the nodes. For each node the tool computes the von Mises stress, the tension **across** the print layers (σn, along the print Z direction) and the largest stress **within** the layer plane.
5. The bolt centre is re-fitted to the meshed hole (least-squares circle) before loads are applied.

**Print orientation sets the layer direction.** The lid prints top down, so its layers are horizontal planes in case coordinates (layer normal = case Z). The finger plates stand on edge, so finger bending runs along the layers (strong), but bending of the back wall under the bolt runs across the layers (weak). The original bottom mount was on the body, which prints front face down; there, the floor under the fingers bent across the layers.

### 2.2 Material

| Property | Value used | Note |
|---|---|---|
| Material | PETG, isotropic, linear-elastic | Same stiffness in all directions |
| Young's modulus E | 2000 MPa | |
| Poisson's ratio ν | 0.38 | |
| Strength along the layers (in-layer) | 45 MPa | tension or compression |
| Strength across the layers (interlayer) | **15 MPa** | tension only; called "conservative" in the source |
| Creep limit for sustained load | 20 % of strength (hence LC1 target 5) | for a 20–30 °C humid grow room |

**Interlayer knock-down.** No knock-down is applied to the stiffness. The layer weakness is represented only by the interlayer allowable of 15 MPa, one third of the in-layer 45 MPa. No further factor for print quality is applied to either allowable; the sources call ±30 % on the allowable realistic (section 6). Interlayer shear is computed but not used in the safety factor.

### 2.3 Masses

The camera's mass acts at its centre of mass. Design mass = sum of parts × 1.10 for unknowns (wires, labels, glue).

| Mass model | Used by | Parts | Sum | Design mass |
|---|---|---|---|---|
| `main` | r0, r1, r3 and trials | body 29.4 g + lid 46.7 g (slicer), Pi 5 46 g, heatsink 8 g, CM3 Wide 4 g, RTC cell 3 g, ribbon 3 g, screws and inserts 6 g | 146.1 g | 160.7 g |
| `main_user` | classic final | as `main`, but body 27.73 g + lid 51.86 g (slicer grams of the final STLs) | 149.6 g | **164.5 g** |
| `main_bio` | bio final | as `main`, but body 27.67 g + lid 67.22 g | 164.9 g | **181.4 g** |
| `hq` | all HQ runs | case, Pi + heatsink and HQ camera (scad estimates) + heaviest lens preset `c_45x59` (145 g with the C-CS adapter) | 333.0 g | **366.3 g** |

### 2.4 Load cases

Coordinates: X points toward the lens, so **+X is down** when the camera hangs lens-down; Y is across; Z is "up" as drawn (horizontal in use). Each load case is solved for every listed direction and sign, and the worst one counts.

| LC | Load | Physical meaning | Target SF |
|---|---|---|---|
| LC1 | 1 g along +X (weight) | Camera hanging still, for months: the creep case | **5** |
| LC2 | ±5 g along X | A vertical knock (bump or jolt of the arm) | **3** |
| LC3 | 1 g weight + 3 g sideways (±Y or ±Z), including the moment from the offset centre of mass | A sideways knock against the case | **3** |
| LC4 | 1 g weight + 0.5 N·m twist about Y (bolt axis), X (hanging axis) or Z, both senses | Twisting the camera by hand to aim it | **3** |
| LC5 | Thumb-screw clamp: 1 N·m on the M5 screw with nut factor K = 0.2 gives **1000 N** across the stack; the 3.2 mm gap closes onto the arm's 3.0 mm middle prong, so each finger is pushed **0.1 mm** inward | Tightening the thumb screw | **2** |
| LC5 worn (info) | As LC5 with a worn or thin 2.8 mm arm prong: 0.2 mm per finger | A worn or third-party arm, cranked tight. **Reported only, not pass/fail** | – |
| LC6 | LC5 (nominal) ± 5 g along X | A knock while clamped | **2** |

For the classic final build, the 1 g weight is a 1.61 N pull at the bolt; the 3 g side knock adds 4.84 N and a 0.17 N·m moment. For the HQ case the same knock gives 10.8 N and 0.65 N·m.

### 2.5 Boundary conditions and how the loads are applied

* **Fixed faces.** The cut faces of the back-wall region (the side cuts and the top and bottom cuts) are fully fixed. The inside surface of the wall is free. The real case is somewhat softer there than a fixed cut, which mainly affects stresses near the cut, not at the finger roots.
* **Bolt loads.** A force in the plane of the fingers enters the hole wall as cosine bearing pressure (no friction credit). A force along the bolt axis is uniform pressure on the contact ring of the face it pushes on. A moment about the bolt axis is uniform friction traction on the four contact rings. Moments about X or Z are opposite bearing forces on the two fingers. Each traction is scaled so that its resultant is exact.
* **Contact ring.** From the hole radius (2.6 mm) out to 0.8 × finger radius = **6 mm**, because the finger edges are chamfered and rounded.
* **Clamp (LC5/LC6).** The inner-face contact ring of each finger is moved 0.1 mm toward the gap centre (normal direction only; free to slide in-plane, like a rigid middle prong). The outer-face ring carries the 1000 N clamp pressure.
* **Excluded zones.** Nodes within 0.75 mm of a loaded or prescribed surface, and within 2 mm of a fixed cut face, are left out of the peak search, because peaks there are artefacts of the idealised loading. Bearing stress on the hole wall is reported separately.

### 2.6 Safety factor and targets

At every node: **SF = 1 / max( σn⁺ / 15 MPa , |σ in-layer| / 45 MPa )**. σn⁺ is the tension across the layers; compression across the layers is not counted. The reported SF is the minimum over the nodes and over all directions of the load case. For sharp corners, where the peak keeps rising as the mesh is refined, the tool also gives the SF averaged over a 0.4 mm sphere (about one extrusion width) at the hot spot; this matters only for the original and proposal designs. In every final design the plain peak governs, and the averaged value equals it.

**Why these targets:**

* **LC1 ≥ 5:** the weight is a sustained load. A sustained stress of at most 20 % of the strength (SF ≥ 5) is the creep rule for a 20–30 °C humid grow room. The sources call creep rupture at about 25 % of short-term strength over months plausible, so 20–25 % is a band, not a hard line.
* **LC2–LC4 ≥ 3:** these are short knocks and twists, and their sizes (5 g, 3 g, 0.5 N·m) are engineering guesses. The model is linear, so the SF scales inversely with the load: SF 3 means a knock three times the assumed one would reach the allowable. The sources give no other written reason for 3.
* **LC5/LC6 ≥ 2:** the sources set 2 for the clamp cases but do not record why.

### 2.7 Print settings the results assume

The allowables assume well-bonded PETG printed as `PRINTING.md` specifies: PETG dried at 65 °C for 4–6 h; 0.2 mm layers; 4 perimeters, so the 3 mm fingers print 100 % solid; lid printed **top down**, so the finger layers run root to tip. For the mount region, PRINTING §2.5 adds a modifier with 6 perimeters and 100 % infill, the nozzle 5 °C hotter (245–250 °C), the fan at most 30 % over the finger layers, outer walls at most 25 mm/s, and no seam on a finger face. A print that is rotated, made from wet filament or cooled too hard will have weaker layers than the 15 MPa assumed.

## 3. Validation

**Against a hand calculation.** `tests/test_fea.py::TestCantilever` runs a 40 × 6 × 4 mm PETG cantilever with a 10 N tip load, with the same P2 elements and solver (element size 2 mm):

| Quantity | FEA | Theory (Timoshenko beam) | Difference |
|---|---|---|---|
| Tip deflection | 3.288 mm | 3.361 mm | −2.2 % |
| Bending stress at mid-length | 12.496 MPa | 12.5 MPa | −0.03 % |

The test's own pass limit is 10 %. A second test (`TestRunFeaTiny`) runs a small two-finger scad end to end through the command line: the load resultants come out exact and the bolt-centre refit is within ±0.15 mm.

**Mesh convergence.** The main final design (r3) was re-solved for the clamp case LC5 at three mesh sizes. Root and contact-edge values were split out of the saved stress fields: "root" = within 2 mm of the pad face; "contact edge" = 6–7.5 mm from the bolt axis on the gap face.

| Root element size | Elements | Degrees of freedom | SF at finger root | SF at contact-ring edge |
|---|---|---|---|---|
| 0.60 mm | 44 k | 208 k | 2.52 | 1.42 |
| **0.40 mm (as run)** | 125 k | 553 k | **2.56** | 2.16 |
| 0.30 mm | 277 k | 1.19 M | 2.52 | 1.58 |

* **The finger root converges.** The three values are within 1.6 % (criterion 5 %). This is the real clamp stress: SF about 2.5.
* **The contact-ring edge does not converge.** Its values (1.42, 2.16, 1.58) show no trend. It is the edge of a rigid patch with a prescribed displacement, a modelling singularity of the same kind as a sharp corner. Its value depends on how the mesh facets fall on the 6 mm circle.
* **Why the root values are the ones trusted.** A real arm prong is plastic and its contact spreads, so the sharp edge in the model does not exist in the real part. The edge value is still a warning that bending is concentrated where the arm's middle prong bears on our finger's gap face. The physical clamp test MNT-03 covers that point.
* **What was not checked.** The convergence study covers main r3 LC5 only. The HQ and bio clamp values, the LC4 hot spot next to the hole and the HQ LC3 finger-tip hot spot lie on smooth surfaces and were **not** refined separately (**not computed**).

**Mesh volume.** Each run logs the meshed volume against the STL volume. The "fixed" mesher drops thin strips along the finger face rims. The final meshes are **0.8–1.5 % light** (classic −1.43 %, bio −0.82 %, HQ −1.50 %; across all runs from −0.01 % to −1.54 %). The missing strips are away from the roots, so the fingers are modelled slightly thin, which errs on the safe side.

## 4. Design iterations

### 4.1 Steps and their effect (main case unless stated)

| Step | Change | Effect (peak SF) | Why |
|---|---|---|---|
| r0 baseline | Original design: fingers on the **bottom** (body floor), sharp root corners | Fails LC2–LC6. LC4 twist 0.46 (0.4 mm average 1.02); LC3 1.07 | The sharp corner where the fingers meet the floor underside. The floor bends across its layers (the body prints front face down), so every case is interlayer-governed. Fig. 1. |
| r1 proposal | Mount-strength proposal: fingers on the **lid back wall** near the centre of mass, 2.5 mm doubler pad, 1.2 mm root fillets, 45° chamfered pad, `mount_hole_h` 9 | LC1–LC3 now large (99 / 19.8 / 9.56). LC4 2.36, LC5 1.21, LC6 1.20 still fail. HQ: LC3 1.66, LC4 1.49, LC5 1.05, LC6 1.00 | Two remaining problems: (1) the **lower end of each finger root is a sharp 90° corner**, the hot spot for twist, side knock and clamp (Fig. 2); (2) the clamp bends the short fingers hard at the root (in-layer 37 MPa compressive in the gap-side fillet, 28 MPa tensile in the outer fillet; Fig. 3). |
| trial | r1 + `prong_end_fillet` = 2 (R2 fillet at the lower root corner) | LC4 2.36 → 3.26; LC5 1.21 → 1.22. HQ LC3 1.66 → 2.58 | The fillet removes the sharp corner. The clamp barely changes, because it is set by finger length. |
| trial | + `mount_hole_h` 11 | LC4 3.40; LC5 1.72 | Longer finger, lower root stress from the clamp |
| trial (rejected) | + `mount_hole_h` 11 + **outer-face fillet 2.5 mm** (`prong_fillet_out`) | LC5 1.72 → **1.49** (worse) | See 4.2 |
| **r3 recommended** | r1 + `mount_hole_h` **13** + `prong_end_fillet` **2** | **All six pass:** 148 / 29.6 / 9.30 / 3.04 / 2.16 (root 2.56) / 2.14 (root 2.50) | The bolt now sits 13 mm from the pad (15.5 mm behind the lid wall). The clamp imposes a fixed squeeze, and the root bending stress from it goes as 1/length², so 9 → 13 mm roughly halves it. |
| HQ trial | r3 HQ with `mount_hole_h` 15 (clamp cases only) | LC5 2.36 (root 3.26), LC6 2.32 (root 3.07) | More clamp margin. LC1–LC4 were **not computed** at 15; the source expects LC3 about 0.1 lower and LC4 about unchanged. |
| HQ trial (rejected) | `prong_r` 8.5, `mount_hole_h` 10 | LC3 3.47 | Larger finger tips would foul the bottom of the arm's slots: not GoPro-compatible |
| Final, applied | r3 changes applied to `trellis_case.scad` and `hq/trellis_case_hq.scad`, then re-run on the prototype build (classic and bio) | Classic equals r3 within 1 % (only the mass differs); bio see section 5.2 | |
| Bio trials (rejected) | bio user config with `mount_hole_h` 14 / 15 (`user_bio_t_hh14`, `user_bio_t_hh15`) | 14: LC5/LC6 1.957 / 1.946 (root 2.60 / 2.56); 15: LC5/LC6 2.51 / 2.50 (root 3.03 / 2.96) but LC4 **2.76**, LC3 6.81 | At 15 the longer lever loads the finger-tip ring in twist and side knock. Bio keeps 13 (section 5.4) |

![Baseline weak spot](../../hardware/case/fea/results/main_r0_baseline_LC4_sn_hotspot.png)

*Figure 1. Original bottom mount (r0), LC4 twist about Z: tension across the layers. The hot spot (circle, SF 0.46) is the sharp corner where the back edge of the fingers meets the floor underside. The colour scale ends at 23.8 MPa, below the 32.9 MPa peak.*

![Proposal lower root corner](../../hardware/case/fea/results/hq_r1_proposal_LC4_sn_hotspot.png)

*Figure 2. HQ proposal (r1), LC4 twist: the sharp lower root corner, where the straight lower edge of the finger meets the pad, is the hot spot (SF 1.49). The R2 `prong_end_fillet` removes it.*

![Proposal clamp root stress](../../hardware/case/fea/results/main_r1_proposal_LC6_worst_inpl_rootzoom.png)

*Figure 3. Main proposal (r1, `mount_hole_h` 9), LC6 clamp + knock: in-layer stress at the finger roots, seen end-on into the gap. The short fingers bend hard at the root under the 0.1 mm squeeze (SF 1.2). Lengthening the fingers to 13 mm brought the root SF to about 2.5.*

### 4.2 Why the 2.5 mm outer fillet made things worse

A bigger fillet on the outer faces stiffens the finger root. Most loads are forces, and a stiffer root under a force sees less stress. The clamp is different: tightening the screw **imposes a displacement** (each finger is pushed 0.1 mm inward until it meets the arm's prong), whatever the finger's stiffness. A stiffer finger needs more force to bend by the same 0.1 mm, so it carries **more** stress: LC5 went from 1.72 to 1.49 at `mount_hole_h` 11. The fillet on the gap side can't grow anyway, because the 3.2 mm gap must stay open (`2*prong_fillet <= prong_gap - 0.6`). The bio style shows the same effect (section 5.2): its stiffer root gives a lower clamp SF.

**Caveat on these two numbers.** In both trials the peak sits at the contact-ring edge (about 6.7–6.9 mm from the bolt on the gap face), which section 3 shows does not converge. The root-only values were **not computed** for these trials. The direction of the effect matches the bio result, where the converged root value also drops (about 8 %).

### 4.3 Sensitivity: worn or thin 2.8 mm arm prong

If the arm's middle prong is 2.8 mm instead of 3.0 mm (worn, or a thin third-party arm), tightening closes 0.2 mm per finger instead of 0.1 mm. Because the load is a displacement, the stress roughly doubles:

| Build | LC5 nominal (3.0 mm prong) | LC5 worn (2.8 mm prong), information only |
|---|---|---|
| Main classic final | 2.16 | **1.33** (0.4 mm average 1.87) |
| Main bio final | 2.00 | **1.20** |
| HQ final (r3) | 2.00 | **1.23** |
| HQ, `mount_hole_h` 15 trial | 2.36 | 1.38 |
| Main original bottom mount (r0) | 0.92 | 0.48 |

A worn or thin arm overloads the finger roots when it is cranked tight. This drives the usage rule in section 8: don't crank the screw on a worn arm; shim it or replace the arm. The root-only split for the worn case was **not computed**.

## 5. Results per build and load case <!--pb-->

In the tables, σn is the peak tension across the layers and σ in-layer is the peak in-layer stress, both for the worst direction. In all three final designs every load case is governed by the interlayer criterion (tension across the layers).

### 5.1 Main case, classic style, prototype configuration (`user_classic_final`)

Design mass 164.5 g; 125 117 elements, 553 296 degrees of freedom; bolt refitted at x = −15.49 mm.

| LC | Target | SF | Pass | Worst direction | σn (MPa) | σ in-layer (MPa) | Where |
|---|---|---|---|---|---|---|---|
| LC1 | 5 | 146.6 | yes | 1 g down | 0.10 | 0.13 | back wall just below the pad |
| LC2 | 3 | 29.3 | yes | 5 g down | 0.51 | 0.66 | same |
| LC3 | 3 | 9.19 | yes | 1 g + 3 g along −Y | 1.63 | 2.74 | finger-tip ring (7.5 mm from the bolt) |
| LC4 | 3 | **3.04** | yes | twist −0.5 N·m about X | 4.93 | 8.24 | next to the hole (3.3 mm from the bolt) |
| LC5 | 2 | 2.16 | yes | nominal clamp | 6.95 | 16.20 | contact-ring edge, gap face (6.9 mm from the bolt). Finger root: **2.56** |
| LC6 | 2 | 2.14 | yes | clamp + 5 g down | 7.00 | 16.49 | same. Finger root: **2.50** |

The other LC4 directions give 3.20 (about −Z), 3.62 (about +X), 4.23 (about +Z) and 9.4–10.1 (about Y). The prototype-configuration results match r3 within 1 %: the mount region is the same and only the mass differs.

![Classic LC4](../../hardware/case/fea/results/user_classic_final_LC4_worst_sn_iso_back.png)

*Figure 4. Classic final, LC4 twist about X: tension across the layers, back view. The hot spot (SF 3.04) is next to the bolt hole, where the two fingers bear against the bolt as a couple. The colour scale ends at 3.3 MPa, below the 4.9 MPa peak.*

![Classic LC5](../../hardware/case/fea/results/user_classic_final_LC5_sn_hotspot.png)

*Figure 5. Classic final, LC5 clamp: tension across the layers, seen end-on into the finger gap. The circle marks the contact-ring edge on the gap face (SF 2.16); it lies inside the gap, so only its position is visible. The converged finger-root value is 2.56. The colour scale ends at 5.7 MPa, below the 6.95 MPa peak.*

### 5.2 Main case, bio style (`user_bio_final`)

Design mass 181.4 g; 134 840 elements, 593 745 degrees of freedom; bolt at x = −16.49 mm (the bio wall grows 1 mm outward and the mount moves with it).

| LC | Target | SF | vs classic | Pass | Worst direction | σn (MPa) | σ in-layer (MPa) | Where |
|---|---|---|---|---|---|---|---|---|
| LC1 | 5 | 245.7 | +68 % | yes | 1 g down | 0.06 | 0.12 | back wall below the pad |
| LC2 | 3 | 49.1 | +68 % | yes | 5 g down | 0.31 | 0.62 | same |
| LC3 | 3 | 10.17 | +11 % | yes | 1 g + 3 g along −Y | 1.47 | 3.50 | finger-tip ring |
| LC4 | 3 | 3.36 | +10 % | yes | twist −0.5 N·m about X | 4.47 | 7.93 | next to the hole |
| LC5 | 2 | **1.996** | −7.5 % | peak: no; root: yes | nominal clamp | 7.51 | 16.97 | contact-ring edge, gap face (6.9 mm). Finger root: **2.35** (classic 2.56, −8 %) |
| LC6 | 2 | **1.986** | −7.4 % | peak: no; root: yes | clamp + 5 g down | 7.55 | 17.25 | same. Finger root: **2.30** (classic 2.50, −8 %) |

**Reading the bio result.** The bio lid has a 3 mm back wall instead of 2 mm, and four tapered root ribs run from the pad into the wall. They carry the bolt moment, so bio is stronger in LC1–LC4. In the clamp cases the stiffer root carries more stress under the same fixed 0.1 mm squeeze (the effect of section 4.2). The peak is 0.2 % (LC5) and 0.7 % (LC6) under target, at the non-converging contact-ring edge. The converged root values (2.35 / 2.30) pass, with about 8 % less margin than classic. The candidate fix, `mount_hole_h` 14–15 on the bio lid, was run afterwards and rejected (section 5.4).

![Bio LC5](../../hardware/case/fea/results/user_bio_final_LC5_sn_hotspot.png)

*Figure 6. Bio final, LC5 clamp: tension across the layers. The hot spot (SF 2.00, exactly 1.996) is at the edge of the modelled contact ring on the gap face of the finger. The colour scale ends at 6.2 MPa, below the 7.5 MPa peak.*

### 5.3 HQ case, heaviest lens (`hq_r3_final`)

Design mass 366.3 g; 125 410 elements, 554 565 degrees of freedom; bolt at x = −15.49 mm. The result is from the r3 scratch copy of the HQ scad; the source states that the applied HQ geometry is vertex-identical to it (Appendix A).

| LC | Target | SF | Pass | Worst direction | σn (MPa) | σ in-layer (MPa) | Where |
|---|---|---|---|---|---|---|---|
| LC1 | 5 | 69.0 | yes | 1 g down | 0.22 | 0.25 | back wall below the pad |
| LC2 | 3 | 13.8 | yes | 5 g down | 1.09 | 1.27 | same |
| LC3 | 3 | **2.43** | **no** | 1 g + 3 g along −Y | 6.17 | 8.99 | **finger-tip ring** (7.5 mm from the bolt) |
| LC4 | 3 | 3.14 | yes | twist −0.5 N·m about Z | 4.78 | 5.06 | finger-tip ring |
| LC5 | 2 | 2.003 | yes | nominal clamp | 7.49 | 16.37 | contact-ring edge (6.7 mm). Finger root: **2.48** |
| LC6 | 2 | **1.98** | peak: no; root: yes | clamp + 5 g down | 7.58 | 16.95 | same. Finger root: **2.37** |

**HQ side knock (LC3).** With the heavy lens, the centre of mass is 61 mm out from the bolt. The 3 g knock makes a 0.65 N·m couple, so about 105 N pulls each finger's hole toward its tip. The model passes all of it through bolt bearing on the hole (no friction), which bends the 4.9 mm ring of plastic outside the Ø5.2 hole. The hoop stress in that ring runs across the layers of the top-down printed lid. Under the same load the finger root has SF 5.0 and the pad and wall SF 8.1. The ring's size is fixed by GoPro compatibility (r 7.5, Ø5.2 hole, 3 mm thick); fillets, pad and `mount_hole_h` barely change it (2.58 at `mount_hole_h` 9, 2.43 at 13).

**Why a firm screw fixes it.** The 2.43 assumes a loose thumb screw. At the design clamp (1 N·m, about 1000 N), face friction can carry about 600 N per finger (friction coefficient 0.3, two faces) against the 105 N needed. Even 20 % of that preload covers it. **The alternative** is `mount_pos = "quarter20"`: a steel 1/4"-20 screw and nut in a Ø24 boss on the pad. The pad and wall carried SF 8.1 in the finger runs, so the source estimates SF > 3. That geometry was **not analysed**: the region extractor looks for fingers.

![HQ LC3](../../hardware/case/fea/results/hq_r3_final_LC3_worst_sn_hotspot.png)

*Figure 7. HQ final, LC3 side knock (−Y): tension across the layers, side view. The hot spot (SF 2.43) is the finger-tip ring beyond the bolt hole. The colour scale ends at 2.7 MPa, below the 6.2 MPa peak.*

### 5.4 Bio lid with longer fingers (`user_bio_t_hh14`, `user_bio_t_hh15`)

Same config, mass model (`main_bio`, 181.4 g), margin and mesher as `user_bio_final`, with `-D mount_hole_h=14` and `15` (results in `fea/results/trials/`). Root = finger root within 2 mm of the pad face, as in section 3.

| `mount_hole_h` | LC1 | LC2 | LC3 | LC4 | LC5 (root) | LC6 (root) | All six pass | Elements |
|---|---|---|---|---|---|---|---|---|
| **13 (`user_bio_final`, kept)** | 245.7 | 49.1 | 10.17 | 3.36 | **1.996** (2.35) | **1.986** (2.30) | no (clamp peak) | 134 840 |
| 14 | 227.8 | 45.6 | 9.14 | 3.38 | **1.957** (2.60) | **1.946** (2.56) | no (clamp peak) | 137 080 |
| 15 | 251.7 | 50.3 | 6.81 | **2.76** | 2.509 (3.03) | 2.502 (2.96) | no (LC4) | 142 259 |

* **14** improves the converged root (+11 %) but not the contact-edge peak, which does not converge (section 3).
* **15** passes the clamp on the peak, but LC4 (twist about Z) drops to 2.76 and LC3 to 6.81. Both hot spots are the **finger-tip ring** 7.46 mm from the bolt (interlayer tension): the HQ side-knock mechanism of section 5.3, with a longer lever. It lies on a smooth surface and was not refined separately.
* **Decision: the bio lid keeps `mount_hole_h` 13.** At 15 the shortfall moves from a modelling singularity (0.2–0.7 % under target, converged root passing) to a real weak spot (8 % under target). The physical clamp test MNT-03 and the monthly inspection MNT-04 decide whether the bio clamp margin is enough; if MNT-03 shows whitening, revisit (for example 14.5, or smaller root ribs next to the pad) and rerun LC3/LC4.

## 6. Limitations

* **Isotropic model, real layer adhesion.** PETG is modelled with one stiffness in all directions. Layer weakness enters only through the 15 MPa interlayer allowable, judged on the stress across the print Z direction. Real layer adhesion varies a lot with nozzle temperature, cooling, wet filament and seams; the sources call ±30 % on the allowable realistic. Every final design is interlayer-governed, so a 30 % weaker layer bond would lower their SFs by up to 30 %: for example, the classic LC4 would go from 3.04 to about 2.1 (linear scaling of the reported interlayer-governed SF; **not computed** as a separate run). Interlayer shear is not used in the SF.
* **Idealised bolt contact.** There is no contact solution: no friction slip, no washer, and the arm's prongs are rigid. In-plane loads enter as bearing with no friction credit, so the finger-tip stresses under side knocks (HQ LC3) are an upper bound for a loose screw. The clamp is a rigid, flat 0.1 mm displacement of a 6 mm contact ring, which creates the non-converging contact-edge peak. The rest of the case is replaced by fixed cut faces 12 mm away.
* **Load sizes are guesses.** The 1.10 mass factor and the 5 g / 3 g / 0.5 N·m knock levels are engineering guesses. The SF scales inversely with the load: twice the knock gives half the SF.
* **PETG batch variation.** Only one set of nominal properties (E 2.0 GPa, 45/15 MPa) is used. Brand-to-brand and spool-to-spool variation was **not computed**.
* **Creep under sustained clamp.** LC1 covers creep of the hanging weight (SF 147 classic, 69 HQ, far above 5). The clamp preload (LC5) is also sustained for as long as the screw is tight, but it is checked against short-term strength with target 2; no creep check of the clamp was made (**not computed**). Relaxation of the preload would loosen the screw. That is why the monthly inspection checks screw tightness, and why the HQ rule says to re-check it.
* **Temperature and humidity in the grow room.** The strengths are room-temperature short-term values. The 20 % creep rule is chosen for a 20–30 °C humid room, and PRINTING.md notes PETG's glass transition at about 75–80 °C and low water uptake. No temperature- or humidity-dependent properties were modelled (**not computed**).
* **Fatigue.** Repeated knocks or repeated tightening cycles were not analysed (**not computed**).
* **Mesh.** The final meshes are 0.8–1.5 % lighter than the STL (thin strips at the finger face rims dropped). The convergence study covers one case and location (main r3 LC5).
* **Scope.** `quarter20`, the Zero 2 W case and the bottom mount on the final geometry were not analysed.

## 7. Physical verification plan

**Status: all four mount tests are PENDING. No physical test has been done.** The tests are defined in [`docs/prototype/TEST_PLAN.md`](../prototype/TEST_PLAN.md), Phase 1 (MNT-01…04). They should run on the printed prototype before it is left hanging unattended in the grow room. Before them, FIT-12 in the same plan checks that the fingers fit 2–3 real mounts.

| Test | FEA cases it checks | What is done | Pass criteria | Result |
|---|---|---|---|---|
| **MNT-01** Hang test, 5× weight | LC1 (creep), LC2 | Hang the case lens-down from the arm; tighten finger-tight + ¼ turn (HQ: firmly); add sand or water to 5× the case mass (Wide fold: ~0.75 kg; HQ: ~1.5 kg); hold 24 h, ideally in the grow room. Mark the joint with a pen line first. | No cracking or whitening at the finger roots or pad edges; no visible bending; the pen line has not moved; lid screws unchanged | **Pending** |
| **MNT-02** Twist / knock | LC3, LC4 | Push the lens end sideways (across the finger plane) to 20 N with a scale and release, 10× each side; then 10× along the other horizontal axis | No crack or whitening at the roots; the case returns to plumb with no permanent set (slip in the hinge direction is fine) | **Pending** |
| **MNT-03** Clamp-crack check | LC5, LC6, worn-prong sensitivity | For every clamp or arm to be used: measure the mating middle prong and the outer gap; tighten finger-tight + ¼ turn and look end-on for bowing; then ½ turn more, once, and inspect the roots | No whitening at finger-tight + ¼ turn; fingers don't bow visibly. A mating prong under 2.9 mm: shim it with a 0.2 mm washer or don't use that clamp | **Pending** |
| **MNT-04** Monthly in-service inspection | LC1 creep, clamp relaxation | Monthly: inspect the finger roots and pad edges in good light from both sides; check that the case hangs plumb and the screw hasn't backed off | No whitening or cracks; hangs plumb; screw still tight | **Pending** (recurring) |

**Record for each test:** case variant (classic, bio or HQ), mass, duration or force, room temperature, the clamp brand and prong thickness, and photos of the roots before and after. The FEA predicts no visible damage in any of these tests for classic and bio. For the HQ, MNT-02 is the critical one if the screw is not tight. If a test fails, the test plan points to TROUBLESHOOTING.md §11.3, `mount_pos = "quarter20"` and the mount print settings in PRINTING §2.5.

## 8. Recommendations and usage guidance

1. **Tightening, main case (classic and bio):** finger-tight, then **¼ turn** more, and no more. That already holds about 1–3 N·m of friction, 10× or more what the hanging case needs. Never use pliers.
2. **Tightening, HQ case:** tighten the thumb screw **firmly** and re-check it at every inspection, **or** build it with `mount_pos = "quarter20"`. Add an aluminium 1/4"-20-to-GoPro adapter if GoPro arms are needed; don't go back to PETG fingers.
3. **Don't crank the screw on a worn or thin arm.** If the joint still slips at finger-tight + ¼ turn, the arm is worn or the wrong size: shim it (0.2 mm washer) or replace it. A 2.8 mm prong cranked tight brings the clamp SF down to 1.2–1.3 (section 4.3).
4. **Monthly inspection** (at setup, then monthly in the grow room; MNT-04): look at the finger roots and pad edges from both sides in good light. A pale line (stress whitening) or a hairline crack means **reprint; don't glue**. Check that the camera still hangs plumb and that the screw hasn't backed off.
5. **Print the mount as specified** (PRINTING §2.5 and section 2.7 here): lid top down, dried PETG, 4 perimeters (6 with 100 % infill in a modifier around the mount), nozzle +5 °C, fan at most 30 % over the fingers, seam off the finger faces. Check the roots against the light after printing.
6. **Bio style:** fine to use with rules 1, 3 and 4, at `mount_hole_h` 13 (14 and 15 were run and rejected, section 5.4). MNT-03 and MNT-04 decide on the clamp margin.
7. **Run MNT-01…03 on the first print** and add the results to this report (section 7) before calling the mount verified.

## 9. Appendix <!--pb-->

### A. Which geometry each result belongs to

The previous agent's hash snapshot (`baseline/hashes.txt`, taken 2026-12-14 19:45, before the mount changes) **does not match** any geometry used for the results: every scad and every case STL has changed since, except `test_coupon.stl`, `hq/collar.stl` and `hq/hood.stl`. It also does not match the scad the r0 baseline was run on. So the table below records the hashes actually used. Each run copies its scad into an FEA work folder; these were hashed, and today's repository files were hashed on 2026-12-15 for comparison.

| Result | Scad used (SHA-256, first 16 hex) | Same as today's repo file? | Defines |
|---|---|---|---|
| `user_classic_final` | `trellis_case.scad` 5c535adc5946a184; `bio/bio.scad` bb2a5e69f77f3145; `bio/bio_patterns.scad` 37faa13aca53ff65 | **yes** (all three) | `cam_variant=wide cable=fold cable_len=200 usb_a_cutout=true branding_face=side` |
| `user_bio_final` | same three files | **yes** | as above + `style=bio`. Full lid geometry from the then-exported `lid_wide_fold200_bio.stl` (hash below). Today's deliverable `lid_wide_fold200_usb_bio.stl` is a re-export from the same, unchanged scad: vertex-identical geometry, different bytes (triangle order) |
| `user_bio_t_hh14`, `user_bio_t_hh15` | same three files (unchanged) | **yes** | as `user_bio_final` + `mount_hole_h=14` / `15` |
| `main_r3_final`, trials `hh13`, `fo25` | scratch copy `prop3/case/trellis_case.scad` 7f7933e50d5365e7 | no (scratch copy) | `cable=fold cable_len=200 cam_variant=wide mount_hole_h=13 prong_end_fillet=2` (trials: their own values) |
| trials `hh9`, `hh11` | scratch copy 1f98e97f9179a6a8 | no | as named |
| `main_r1_proposal` | scratch copy `prop2` f92a366232fda60e | no | `cable=fold cable_len=200 cam_variant=wide` |
| `main_r0_baseline` | `hardware/case/trellis_case.scad` as of 2026-12-14 ~21:09 (copy in the FEA work folder that holds the r0 stress fields): 252f1b43cb7f0ef8 | no (pre-change) | `cable=fold cable_len=200 cam_variant=wide`, `mount_pos=bottom` |
| `hq_r3_final`, HQ trial `hh15` | scratch copy `prop3/case/hq/trellis_case_hq.scad` 81cd7ce5a3081197 | no; today's HQ scad is 18342584… | `lens_preset=c_45x59 mount_hole_h=13 prong_end_fillet=2` (trial: 15) |
| `hq_r1_proposal` | scratch copy `prop2` a28657e169167eb8 | no | `lens_preset=c_45x59` |
| `hq_r2_endfillet2` | scratch copy 728fd5546c30c27a | no | `lens_preset=c_45x59 prong_end_fillet=2` |

The r3 classic and HQ results come from scratch copies, not today's files. The source (RECOMMENDATIONS §8) states that the classic main STLs and the HQ lid and body from today's scads are **vertex-identical** to renders of the `prop4` scratch scads. `prop4` differs from `prop3` only in having `mount_hole_h = 13` and `prong_end_fillet = 2` as defaults, and in the removal of the unused `prong_fillet_out` option. This report did not re-check that claim. The classic final run, which uses today's file, reproduces r3 within 1 %.

Full SHA-256 of the files the results rest on and of today's shipped STLs. Paths are under `hardware/case/`; `prop3/` is the FEA agent's scratch copy and `r0/` the copy in the r0 FEA work folder. The first three files are byte-identical to the ones the final runs used (and to the bio trials'). `body_wide_fold200_bio.stl` / `lid_wide_fold200_bio.stl` were the bio deliverables the bio final run used; they were renamed to `*_wide_fold200_usb_bio.stl` on 2026-12-15 and removed. The new files are re-exports with vertex-identical geometry (checked triangle by triangle) but different bytes.

```
trellis_case.scad
  5c535adc5946a184ac76a2452211cd3dd9ba250b5e47b15c53bc5a9b6fd663a2
bio/bio.scad
  bb2a5e69f77f31458332c683b7de940c57f37c18bbcec3b1f90b1c1fe77f8284
bio/bio_patterns.scad
  37faa13aca53ff65142ea1f8403254e894b6c9edcd9144582fae09adc825c1d8
hq/trellis_case_hq.scad
  18342584449230d3f75b50894ed2079c82314d75e392cd59131f37dd396756cd
prop3/hq/trellis_case_hq.scad
  81cd7ce5a30811972fbbddeae5c5817e131144b97fe4b7a275d9b554c9eba220
prop3/trellis_case.scad
  7f7933e50d5365e7b1e8c3ab3da7d097e1284838856e9182ad454b1a6ad7d5e7
r0/trellis_case.scad
  252f1b43cb7f0ef888a473e57f75babe0f232b1a4461b728086af8f1ecfb4c68
body_wide_fold200_usb.stl
  02165fd036eda3be70aa6e613771ed5ea7c7417cf68d0e5464173b073b526360
lid_wide_fold200_usb.stl
  cb63ed4bdfa084c5fe6df62b7167b300b84344221595ee9aab3a59ec52fd81da
body_wide_fold200_bio.stl   (removed)
  094954b8487df28073ed068980e02d0e00ded1198872ad26dbe906a3657ac5cd
lid_wide_fold200_bio.stl   (removed; used by user_bio_final)
  0d96c8ee5be4bf8d3c389a0f82ef81892b06231035664d18de2b3ebafae6bbf0
body_wide_fold200_usb_bio.stl   (shipped, bio prototype print)
  cda9cdb63244ac96fe16a8bd1b0282dd6281680c02b80e15d537d25185062b63
lid_wide_fold200_usb_bio.stl   (shipped, bio prototype print)
  942bfdb4b3c1f473b73f01ebd8aafe448e53606684b4b1bfa3f5b3ea341bce2a
hq/body.stl
  e6884c5f15b72a33a251b179de9163452aec7065bb8e1f46e2d1da1127c2d01e
hq/lid.stl
  4c303a9e30380ac08e16dcce6e37169e2875c07c43ae09b0043eb1a81d2a0707
body_wide_fold200.stl
  913d73ba2a381b3a50181d707736014ce60e48dbe68767640677b735e0278739
lid_wide_fold200.stl
  4b6cfce076f38b34c2a7bf5c0876d193fd750b8eab87535c2a4e649bfa2b9c78
```

The shipped `_usb` STLs are renders of the same scad and defines as `user_classic_final`. Their bytes were not compared with the FEA's own render.

### B. Result files

| File (`hardware/case/fea/results/`) | Content |
|---|---|
| `main_r0_baseline.json` | Original bottom mount, all LCs |
| `main_r1_proposal.json`, `hq_r1_proposal.json` | Back-mount proposal |
| `hq_r2_endfillet2.json` | HQ proposal + end fillet (LC3 only) |
| `main_r3_final.json`, `hq_r3_final.json` | Recommended geometry |
| `main_r3_final_convergence.json` | Mesh study, LC5 |
| `user_classic_final.json`, `user_bio_final.json` | Applied geometry, prototype build |
| `trials/*.json`, `trials/summary.md` | `mount_hole_h` 9/11/13, outer fillet 2.5, HQ `mount_hole_h` 15, bio `mount_hole_h` 14/15 (`user_bio_t_hh14`, `user_bio_t_hh15`) |
| `summary.md` | Iteration table (+ final-geometry block) |
| `*_LC?_*.png` | Heat maps: `vm` = von Mises, `sn` = tension across layers, `inpl` = in-layer, `s1` = max principal |

HQ r0 (original HQ mount) has only LC1 images (`hq_r0_baseline_LC1_*.png`, SF 35.25 in the image title) and no result JSON. Its LC2–LC6 were **not computed**.

### C. Tool versions

OpenSCAD 2021.01; Python 3.9.6 (`.venv`); numpy 2.0.2; scipy 1.13.1; scikit-fem 11.0.0; gmsh 4.15.2; meshio 5.3.5; trimesh 4.12.2; PyYAML 6.0.3; OpenCV 5.1.0 (image rendering). These are the versions installed in the project's `.venv` on 2026-12-15; the result JSONs do not record versions. The STL masses come from PrusaSlicer 2.9.7 (PRINTING.md §7).

### D. How to reproduce

From the repository root (Windows paths shown; one run takes roughly 20–45 min).

```
# validation tests (cantilever + tiny end-to-end run)
.venv\Scripts\python -m unittest discover -s tests -p "test_fea.py"

# classic final, prototype build (as run: margin 12 default, fixed mesher)
.venv\Scripts\python hardware\case\fea\run_fea.py hardware\case\trellis_case.scad -D cam_variant=wide -D cable=fold -D cable_len=200 -D usb_a_cutout=true -D branding_face=side --mass-model main_user --tag user_classic_final --note "final user config, classic (wide, fold 200, usb_a_cutout, side badge)" --mesher fixed

# bio final (same + style=bio). The lid render can exceed the 900 s OpenSCAD timeout;
# the original run seeded the work cache first (see RECOMMENDATIONS §8).
.venv\Scripts\python hardware\case\fea\run_fea.py hardware\case\trellis_case.scad -D cam_variant=wide -D cable=fold -D cable_len=200 -D usb_a_cutout=true -D branding_face=side -D style=bio --mass-model main_bio --tag user_bio_final --note "final user config, style=bio (wide, fold 200, usb_a_cutout, side badge)" --mesher fixed

# bio trials at mount_hole_h 14 / 15 (seed the cache as above first)
.venv\Scripts\python hardware\case\fea\run_fea.py hardware\case\trellis_case.scad -D cam_variant=wide -D cable=fold -D cable_len=200 -D usb_a_cutout=true -D branding_face=side -D style=bio -D mount_hole_h=14 --mass-model main_bio --mesher fixed --out hardware\case\fea\results\trials --tag user_bio_t_hh14

# HQ final (today's HQ scad already has mount_hole_h 13 and prong_end_fillet 2)
.venv\Scripts\python hardware\case\fea\run_fea.py --variant hq --tag hq_r3_final --mesher fixed

# HQ clamp trial at mount_hole_h 15
.venv\Scripts\python hardware\case\fea\run_fea.py --variant hq -D mount_hole_h=15 --cases LC5,LC6 --out hardware\case\fea\results\trials --tag hq_t_hh15_ef2 --mesher fixed

# mesh convergence, main, LC5 (levels used: 1.5, 1, 0.75 x h_root 0.4)
.venv\Scripts\python hardware\case\fea\run_fea.py --variant main --converge --levels 1.5,1,0.75 --cases LC5 --tag main_r3_final --mesher fixed

# rebuild the summary table
.venv\Scripts\python hardware\case\fea\run_fea.py --summarize hardware\case\fea\results
```

The original runs were split into two parallel processes, `--part a --cases LC1,LC2,LC3` and `--part b --cases LC4,LC5,LC6`, then merged with `--merge <tag>`. The r3 and trial runs used the scratch scads of Appendix A with the listed `-D` values. Running `--variant main` on today's scad gives the r3 mount region (per RECOMMENDATIONS §8), with the default lid top badge.

**Root versus contact-edge split.** The finger-root SFs (2.56/2.50, 2.35/2.30, 2.48/2.37) are not printed by `run_fea.py`. They were computed from the saved stress fields (`<tag>__b_fields.npz` in the FEA work folder) by a scratch script outside the repository. Root = nodes within 2 mm of the pad face inside the finger band; contact edge = 6–7.5 mm from the bolt axis on the gap face. SF = min(15/σn, 45/|σ in-layer|). The source states that the same split reproduces the r3 values exactly. To reproduce it, the script would have to be added to the repository (not done here).

### E. Inconsistencies found between the sources

1. **HQ LC6.** The HQ final LC6 peak is 1.98, under the target of 2 (`summary.md` marks it failed; RECOMMENDATIONS §2 discusses it). The case README says the HQ "passes everything except the 3 g side knock", which leaves this out. The converged root value (2.37) passes.
2. **HQ mass in MNT-01.** The test plan uses ~1.5 kg (5 × ~300 g) for the HQ hang. The FEA HQ mass is 333 g before the 1.10 factor (366 g design), so 5× is 1.67–1.83 kg. The ~300 g also appears in the case README's mount table.
3. **Main mass.** The case README's mount table uses ~145 g for the main case; the final FEA uses 149.6 g (164.5 g design).
4. **Mesh volume loss.** The FEA README says the fixed mesher's volume can come out "up to ~0.7 %" low; RECOMMENDATIONS §6 and the run JSONs show 0.6–1.5 % (up to 1.54 % in the HQ `mount_hole_h` 15 trial).
5. **Convergence levels.** The README's default `--levels` is 1, 0.7, 0.5, 0.35; the study used 1.5, 1, 0.75 (h_root 0.6 / 0.4 / 0.3), as recorded in the convergence JSON.
6. **Hash snapshot.** The previous agent's baseline hashes do not match the scad that r0 was run on (Appendix A).
7. **Outer-fillet evidence.** The rejected-fillet numbers (1.72 → 1.49) are contact-edge peaks, the location that does not converge (section 4.2). The sources present them as a root-stiffness effect without that caveat.
8. **Traceability.** The HQ `mount_hole_h` 15 root values (3.26 / 3.07) and all root/contact-edge splits appear only in RECOMMENDATIONS, not in the result JSONs.
9. **Bio LC5 rounding.** The bio LC5 peak (1.996) is shown as "2.00" in bold in the case README and RECOMMENDATIONS but is a fail by peak in `summary.md`. This report gives both values.

### F. Not computed

`quarter20` mount; bio `mount_hole_h` 14.5; mesh convergence of the finger-tip ring at bio `mount_hole_h` 15; HQ `mount_hole_h` 15 for LC1–LC4; HQ original mount (r0) LC2–LC6; root-only SFs for the trials and for the worn-prong case; mesh convergence for anything other than main r3 LC5; interlayer shear in the SF; creep of the clamp preload; fatigue; temperature and humidity effects; PETG batch variation; the Zero 2 W case; all physical tests (MNT-01…04, pending).
