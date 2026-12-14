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

@@RESULTS@@
