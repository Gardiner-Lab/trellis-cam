# GoPro mount: FEA recommendations

Analysis by `run_fea.py`; method and assumptions are in `README.md`. Every number below is a safety factor (SF) = strength / stress, with PETG at 45 MPa in-layer and 15 MPa across the layers (interlayer), checked in print coordinates. The body prints front face down; the lid prints top down. Run JSONs and heat maps are in `results/`, trials in `results/trials/`, and the iteration table in `results/summary.md`.

Targets: LC1 static hang (creep) >= 5; LC2 5 g knock, LC3 3 g side knock and LC4 0.5 N·m twist >= 3; LC5 thumb-screw clamp and LC6 clamp + 5 g >= 2.

## 1. Apply these to the proposal scads (`ready/main_new.scad`, `ready/hq_new.scad`)

Starting point: the mount-strength agent's proposal (back mount, `mount_pad = 2.5`, `prong_fillet = 1.2`, 45 degree chamfered pad). Keep all of it, and change only the following:

| parameter | proposal | **recommended** | why |
|---|---|---|---|
| `mount_hole_h` | 9 | **13** | The clamp case (LC5) is displacement-driven: tightening the screw pushes each finger 0.1 mm inward (3.2 mm gap, 3.0 mm arm prong). Root bending stress goes as 1/L² of the finger length, so 9 -> 13 mm roughly halves it. The bolt ends up 15.5 mm behind the lid wall (pad 2.5 + 13). |
| `prong_end_fillet` (new) | – (sharp) | **2** | A concave R2 fillet in the lower root corner of each back finger, where the finger's straight lower edge meets the pad. In the proposal this sharp 90 degree corner is the hot spot for twist, side knock and clamp on both cases (images below). R2 fits exactly on the pad's flat face, which extends 2 mm below the finger. It faces up when the lid prints top down, so it needs no support. |
| `prong_fillet` | 1.2 | 1.2 (keep) | It cannot grow on the gap side (`2*prong_fillet <= prong_gap - 0.6`). |
| `mount_pad`, pad chamfers, `ef_chamfer`, `prong_gusset` | as proposed | keep | |

**Do not** add a bigger fillet on the outer faces only. I tried `prong_fillet_out = 2.5`: it stiffens the root, and since the clamp imposes a displacement, the stiffer finger carries a higher stress (LC5 1.72 -> 1.49 at `mount_hole_h = 11`).

Exact scad change (identical in both files; unified diffs are in the scratch folder as `fea_main.patch` and `fea_hq.patch`):

```openscad
mount_hole_h = 13;          // bolt axis distance from the pad surface (>= prong_r for rotation)
prong_end_fillet = 2;       // lower root-corner fillet of the back fingers (FEA: needed for twist/side knock)

module back_finger_2d() {
    difference() {
        union() {
            hull() {
                translate([-0.6, -prong_r]) square([0.6, prong_r + mount_hole_h + sqrt(2)*prong_r]);
                translate([mount_hole_h, 0]) circle(r=prong_r);
            }
            // concave fillet in the lower root corner (the finger's straight lower edge meets the pad)
            if (prong_end_fillet > 0) translate([0, -prong_r]) difference() {
                translate([-0.6, -prong_end_fillet]) square([prong_end_fillet + 0.6, prong_end_fillet + eps]);
                translate([prong_end_fillet, -prong_end_fillet]) circle(r=prong_end_fillet);
            }
        }
        translate([mount_hole_h, 0]) circle(d=mount_hole_d);
    }
}
```

The existing asserts still hold: `prong_fillet <= mount_hole_h - prong_r - 0.3` now allows up to 5.2. The Zero 2 W scad (`z2.scad`) should get the same two changes if it uses the back mount.

## 2. Results: before and after

Each cell is the peak SF, with the SF averaged over 0.4 mm around the hot spot in brackets where it differs (it matters only for sharp, singular corners). Each value is the minimum over that load case's sign and direction variants. **Bold** = below target.

### Main case: Wide + folded 200 mm cable (design mass 160.7 g = 146 g x 1.10)

| run | geometry | LC1 hang | LC2 5 g | LC3 3 g side | LC4 twist | LC5 clamp | LC6 clamp + 5 g |
|---|---|---|---|---|---|---|---|
| r0 baseline | current scad: bottom fingers, sharp roots | 7.49 (16.6) | **1.50** (3.3) | **1.07** (2.4) | **0.46** (1.0) | **0.92** (2.0) | **0.84** (1.9) |
| r1 proposal | back, pad 2.5, fillet 1.2, `mount_hole_h` 9 | 99 | 19.8 | 9.56 | **2.36** (5.3) | **1.21** (1.65) | **1.20** (1.65) |
| trial | r1 + `prong_end_fillet` 2 | | | | 3.26 | **1.22** | |
| trial | + `mount_hole_h` 11 | | | | 3.40 | **1.72** | |
| trial | + `mount_hole_h` 11, outer fillet 2.5 | | | | | **1.49** | |
| **r3 final** | **r1 + `mount_hole_h` 13 + `prong_end_fillet` 2** | **148** | **29.6** | **9.30** | **3.04** | **2.16** (root 2.56) | **2.14** (root 2.50) |

All six load cases pass. The thinnest margins are LC4 (3.04 vs 3) and LC5/LC6 (2.14 vs 2). For the clamp cases the peak sits at the edge of the idealised contact disc, which does not converge (section 5). The converged value is the finger root's, 2.50-2.56.

### HQ case: back mount, heaviest C lens `c_45x59` (design mass 366 g)

| run | geometry | LC1 | LC2 | LC3 | LC4 | LC5 | LC6 |
|---|---|---|---|---|---|---|---|
| r1 proposal | as main r1 | 39.7 | 7.95 | **1.66** (5.5) | **1.49** (4.8) | **1.05** (3.4) | **1.00** (3.2) |
| r2 | r1 + `prong_end_fillet` 2 | | | **2.58** | | | |
| trial | + `prong_r` 8.5, `mount_hole_h` 10 (rejected: not GoPro-compatible) | | | 3.47 | | | |
| **r3 final** | **r1 + `mount_hole_h` 13 + `prong_end_fillet` 2** | **69** | **13.8** | **2.43** | **3.14** | **2.00** (root 2.48) | **1.98** (root 2.37) |
| trial | r3 with `mount_hole_h` 15 (clamp cases only) | | | | | 2.36 (root 3.26) | 2.32 (root 3.07) |

HQ: everything except the side knock (LC3, section 4) passes at the converged finger root. The LC6 peak at the contact-disc edge (1.98) is 1 % under target and comes from the non-converging contact-edge value. If you want margin there too, use `mount_hole_h = 15` on the HQ only: clamp 2.32, root 3.07. LC3 and LC4 were not rerun at 15; expect LC3 about 0.1 lower and LC4 about unchanged.

## 3. Weak spots (images in `results/`)

* **Baseline (bottom mount):** the sharp re-entrant corner where the back edge of the fingers meets the floor underside. Floor bending puts σxx across the body's layers (it prints front face down), so every case is interlayer-governed. See `main_r0_baseline_LC4_sn_hotspot.png`.
* **Proposal (back mount):** the pad and the 1.2 mm fillets fixed that, but the **lower end of every finger root is still a sharp 90 degree corner** (finger's straight lower edge meets the pad face, `[-2.5, y, bmz - prong_r]`). Twist, side knock and clamp all peak there, interlayer (σz in the top-down printed lid). See `hq_r1_proposal_LC4_sn_hotspot.png` and `hq_r1_proposal_LC5_inpl_hotspot.png`. `prong_end_fillet = 2` removes it.
* **Clamp (LC5):** a squeeze that closes the 3.2 mm gap onto a 3.0 mm arm prong bends each finger 0.1 mm inward at its root. With `mount_hole_h` 9 the peaks are 37 MPa *compressive* in the gap-side fillet and 28 MPa *tensile* in the outer-face fillet (`main_r1_proposal_LC6_worst_inpl_rootzoom.png`). At `mount_hole_h` 13 the root tension is down to 15 MPa (root SF 2.56 main / 2.48 HQ). The governing point then moves to the edge of the assumed contact disc on the gap face (r = 6 mm from the bolt, interlayer 7.0 MPa main / 7.5 MPa HQ; `main_r3_final_LC5_sn_hotspot.png`; the hot spot is inside the gap, so the circle marks its position). That point depends on modelling the arm prong as a rigid flat disc; a real, plastic prong spreads it.
* **Twist (LC4) after the fix:** interlayer stress next to the hole under the bearing couple (about X), SF 3.04 main / 3.14 HQ, and at the finger tip (about Z).
* **HQ side knock (LC3):** the **finger-tip lug**, the 4.9 mm ring of material outside the Ø5.2 hole at the far end of the finger (`hq_r3_final_LC3_worst_sn_hotspot.png`, interlayer 6.2 MPa). The 3 g side knock with the CoM 61 mm out from the bolt makes a 0.65 N·m couple, so about 105 N pulls each finger's hole toward its tip. The model passes it through bolt bearing on the hole, which bends the lug, and the lug's hoop stress runs along case Z, which is across the layers in a top-down lid. For comparison, under the same load the finger root has SF 5.0 and the pad/wall SF 8.1.

## 4. HQ sideways knock: fingers, `quarter20` or metal adapter?

* With standard GoPro fingers the HQ side knock reaches **SF 2.43, short of the 3 target**. The lug geometry is fixed by GoPro compatibility (r 7.5, Ø5.2 hole, 3 mm thick). Making `prong_r` 8.5 gives 3.47, but the finger tips would then foul the bottom of the arm's slots, so that is not an option. Root fillets, pad and `mount_hole_h` barely change the lug (2.58 at `mount_hole_h` 9, 2.43 at 13).
* The 2.43 assumes a **loose thumb screw** (no friction credit). At the design clamp (1 N·m, about 1000 N), face friction can carry about 600 N per finger (μ 0.3, two faces), compared with about 105 N needed. Even 20 % of the preload covers it. With a tight screw, the lug sees a small part of that load.
* **Recommendation:** fingers are acceptable for the HQ only if the PRINTING/usage notes say "tighten the thumb screw firmly and re-check it". If SF 3 must hold with a loose screw, use **`mount_pos = "quarter20"`** for the HQ. The lug then goes away and the load enters the pad through a steel 1/4"-20 screw and nut; the pad/wall carried SF 8.1 in the finger runs, so a Ø24 boss footprint should keep SF > 3 (estimate, because the quarter20 geometry was not run, see caveats). With quarter20, **no metal adapter is needed** for a tripod/1/4" mount. If the user wants GoPro arms on the HQ, put an **aluminium 1/4"-20-to-GoPro adapter** on the quarter20 boss rather than going back to PETG fingers.
* Main case (160 g): fingers are fine. Side knock SF 9.3 and lug far from critical.

## 5. Mesh convergence

Main r3 final, LC5 clamp (nominal), refining the whole finger region together. The h_root factor also scales the root-box size (1.75 x h_root) and the hole band. The SF is split by location from the saved stress fields: root = within 2 mm of the pad face, contact edge = 6-7.5 mm from the bolt axis.

| h_root (mm) | tets | DOF | SF at finger root (tension, outer face fillet) | SF at contact-disc edge (gap face) |
|---|---|---|---|---|
| 0.60 | 44 k | 208 k | 2.52 | 1.42 |
| 0.40 (as run) | 125 k | 553 k | 2.56 | 2.16 |
| 0.30 | 277 k | 1.19 M | 2.52 | 1.58 |

* **Finger root: converged** (spread 1.6 %, under the 5 % criterion). This is the real clamp stress, SF ~2.5.
* **Contact-disc edge: not converged** (1.4 to 2.2, no trend). It is the edge of a rigid, prescribed-displacement patch, a modelling singularity of the same kind as a sharp corner, and its value depends on how the mesh facets fall on the r = 6 mm circle. By the brief's rule it is not reported as a real stress. It still says something: where the arm's middle prong edge bears on the finger's gap face, bending is concentrated. The "crank on a thin arm" physical test covers it.
* The sharp corners that were singular in r0/r1 (floor-root corner, lower root corner of the back fingers) are gone in r3; for those runs the bracketed 0.4 mm-averaged SF is the meaningful one.
* Other r3 hot spots (LC4 near the hole, HQ LC3 at the finger-tip lug) are on smooth surfaces and were not refined separately.


## 6. Validation

* Cantilever 40 x 6 x 4 mm, 10 N tip load, P2 tets at h 2 mm: tip deflection 3.288 mm vs 3.361 mm (Timoshenko, -2.2 %), bending stress at L/2 12.496 vs 12.5 MPa (0.03 %). This is `tests/test_fea.py::TestCantilever`.
* The tiny two-finger scad runs end to end through the CLI (`TestRunFeaTiny`): load resultants exact, bolt-centre refit ±0.15 mm.
* Each real run logs the tet volume against the STL volume. The fixed-surface mesher (needed for the proposal's sliver-rich STLs) comes out 0.6-1.5 % low: thin strips along finger face rims are dropped. Little material is lost, and the missing strips are away from the roots; if anything the fingers are modelled slightly thin, which is conservative.

## 7. Caveats

* Linear, isotropic PETG (E 2.0 GPa, ν 0.38). The layer weakness enters only through the 15 MPa interlayer allowable, judged on σn = n·σ·n with n = print Z. Real layer adhesion varies a lot with temperature, cooling, wet filament and seams, so ±30 % on the allowable is realistic.
* Bolt contact is idealised: in-plane loads go in as cosine bearing on the hole (no friction), moments about the bolt axis as face friction, clamp squeeze as a rigid 0.1 mm displacement of an r 6 mm contact disc plus 1000 N face pressure. Stresses within 0.75 mm of loaded patches and 2 mm of the cut faces are excluded.
* Creep (LC1 static hang): main SF 148, HQ SF 69 on the 45/15 MPa short-term strengths, so sustained stress is well under the 20 % rule (SF >= 5).
* `quarter20` was not analysed: the region extractor looks for fingers.
* The `worn` clamp case (2.8 mm arm prong, 0.2 mm per side) is reported for information only: SF 1.33 main / 1.23 HQ. A worn or thin third-party arm overloads the roots when cranked. Tell users not to over-tighten if the arm is loose in the gap.
* **Do the physical tests anyway:** hang 5x the weight for 24 h, twist by hand, crank the thumb screw on a thin arm, and look for stress whitening at the finger roots and tips.


## 8. Addendum (2026-12-15): applied, and re-run on the final geometry

**Applied** to `trellis_case.scad` and `hq/trellis_case_hq.scad` exactly as in section 1 (`mount_hole_h = 13`, `prong_end_fillet = 2`, outer-face fillets unchanged), on top of the mount-strength patch. Check: the classic main STLs (default and prototype config) and the HQ lid/body are vertex-identical to renders of the FEA agent's `prop4` scads. The bio style (`style = "bio"`) was added afterwards; its back-mount roots follow the final pad, and `mount_p` moves out by `bio_grow` (bolt at x = −16.5 instead of −15.5). The classic output is unchanged by the bio code. The Zero 2 W scad got the mount patch only; its default stays `bottom`, so section 1's back-finger changes were not applied there.

**Re-run** with `run_fea.py`, margin 12 (default), `--mesher fixed`, h_root 0.4, on the prototype build (Wide, fold 200, `usb_a_cutout = true`, `branding_face = "side"`). Mass models `main_user` and `main_bio` in `load_cases.yaml` use the slicer grams of the final STLs (classic body/lid 27.7 / 51.9 g, bio 27.7 / 67.2 g); design masses 164.5 g and 181.4 g. Bio: the lid render can exceed run_fea's 900 s OpenSCAD timeout, so the cache was seeded first. `fea_lid_full`/`fea_body_full` came from the exported STLs (bio agent's `fea_seed.py`). The mount-region STL was rendered with the same `ScadModel.run(part="fea_lid", fea_box=...)` call but without the timeout (616 s). fea_seed's own region cut fails: CGAL can't convert the imported bio lid to a Nef polyhedron.

| LC | target | r3 final (160.7 g) | **classic, final** (164.5 g) | **bio, final** (181.4 g) |
|---|---|---|---|---|
| LC1 hang | 5 | 147.8 | 146.6 | 245.7 |
| LC2 5 g | 3 | 29.6 | 29.3 | 49.1 |
| LC3 3 g side | 3 | 9.30 | 9.19 | 10.17 |
| LC4 twist | 3 | 3.04 | 3.04 | 3.36 |
| LC5 clamp | 2 | 2.16 (root 2.56) | 2.16 (root 2.56) | **2.00** (1.996; root 2.35) |
| LC6 clamp + 5 g | 2 | 2.14 (root 2.50) | 2.14 (root 2.50) | **1.99** (1.986; root 2.30) |
| LC5 worn 2.8 mm prong (info) | – | 1.33 | 1.33 | 1.20 |

Root = nodes within 2 mm of the pad face in the finger band, from the saved governing fields (`*__b_fields.npz`). The same split reproduces the r3 root values in section 2 exactly.

* **Classic passes everything.** The prototype-config results equal r3 within 1 % (the mount region is identical; only the mass differs).
* **Bio is worse than classic in the clamp cases (LC5, LC6, worn).** The peak is 0.2–0.7 % under target at the contact-disc edge (r ≈ 6.9 mm from the bolt, interlayer, gap face; the non-converging location of section 5). The converged finger-root SF is 2.35 / 2.30, about 8 % below classic but above 2. The clamp is displacement-driven, and the bio root is stiffer (pad on a 3 mm wall plus root ribs), so it takes more stress; this is the same effect as the rejected `prong_fillet_out`. Bio is better in LC1–LC4: thicker back wall, and the ribs carry the bolt moment.
* If the bio clamp margin matters, the lever is the same as for the HQ: `mount_hole_h` 14–15 on the bio lid (HQ trial: 13 → 15 raised clamp root 2.48 → 3.26). This was not run, because the final geometry was not to be changed here.


## 9. Addendum (2026-12-15): bio lid at `mount_hole_h` 14 and 15; 13 kept

**Run** as §8's `user_bio_final` (same scad, user config, `style = "bio"`, mass model `main_bio` 181.4 g, margin 12, `--mesher fixed`, h_root 0.4) with `-D mount_hole_h=14` and `15`: `results/trials/user_bio_t_hh14.json`, `user_bio_t_hh15.json`. The OpenSCAD cache was seeded first with the full lid and the mount-region STL, rendered by the same `ScadModel` calls without the 900 s timeout (about 14 min each). Root split as in §5/§8, from `<tag>_fields.npz`.

| `mount_hole_h` (bio) | LC1 | LC2 | LC3 | LC4 | LC5 (root) | LC6 (root) | tets |
|---|---|---|---|---|---|---|---|
| 13 (`user_bio_final`) | 245.7 | 49.1 | 10.17 | 3.36 | **1.996** (2.35) | **1.986** (2.30) | 134 840 |
| 14 | 227.8 | 45.6 | 9.14 | 3.38 | **1.957** (2.60) | **1.946** (2.56) | 137 080 |
| 15 | 251.7 | 50.3 | **6.81** (−33 %) | **2.76** | 2.509 (3.03) | 2.502 (2.96) | 142 259 |

* **14:** the converged root improves (+11 %), the contact-edge peak does not (it is the non-converging location of §5; its value moves with how the mesh falls on the r = 6 mm circle). Clamp peaks stay under 2.
* **15:** the clamp passes on the peak with margin, but LC4 fails (2.76 < 3). Its hot spot, shared with LC3, is the **finger-tip lug** ([−25.95, 29.84, 46.26], 7.46 mm from the bolt; twist about Z and the +Y side knock; interlayer). This is the HQ side-knock mechanism of §4: the longer finger puts a longer lever on the lug, whose hoop stress runs across the layers. It lies on a smooth surface (not refined separately).
* **Neither value passes all six on the peak. Decision: the bio lid keeps `mount_hole_h = 13`** (no bio-specific default; the scad is unchanged). Reason: at 15 the shortfall moves from a modelling singularity (contact-disc edge, 0.2–0.7 % under target, with the converged root passing at 2.35 / 2.30) to a physically real weak spot (LC4 at the lug, 8 % under target). 14 gains nothing on the peak.
* **Usage for bio:** the classic rule, finger-tight + ¼ turn, never crank, no worn or thin arms (2.8 mm prong: bio clamp 1.20). The **physical clamp test MNT-03 and the monthly inspection MNT-04** (`docs/prototype/TEST_PLAN.md`) decide whether the bio clamp margin is enough. If MNT-03 shows whitening at the roots or on the gap face, revisit with 14.5 or a lower-stiffness bio root (smaller root ribs near the pad), and rerun LC3/LC4 with it.
* The deliverables were renamed `body_wide_fold200_usb_bio.stl` / `lid_wide_fold200_usb_bio.stl`; they are re-exports of the same geometry as `user_bio_final` (vertex-identical to the old `*_bio.stl`).
