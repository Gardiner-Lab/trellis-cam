# FEA iteration summary

Safety factor per load case: peak SF, then (SF averaged over 0.4 mm at the hot spot). Both are the minimum over the sign and direction variants. `x` = peak below target, `-` = not run.
Targets: LC1 >= 5 (creep), LC2-LC4 >= 3, LC5/LC6 >= 2. The plain peak governs for filleted corners; for sharp (singular) corners use the 0.4 mm value, see README.

| run | model | change | LC1 | LC2 | LC3 | LC4 | LC5 | LC6 | all run cases pass | tets |
|---|---|---|---|---|---|---|---|---|---|---|
| hq_t_hh15_ef2 | hq | trial: hole_h 15, end fillet 2 (clamp only) | - | - | - | - | 2.36 (2.4) | 2.32 (2.3) | yes | 132942 |
| main_t_hh11_ef2 | main | trial: hole_h 11, end fillet 2 | - | - | - | 3.40 (3.4) | 1.72 (1.7) x | - | no | 119283 |
| main_t_hh11_ef2_fo25 | main | trial: hole_h 11, end fillet 2, outer fillet 2.5 | - | - | - | - | 1.49 (1.5) x | - | no | 122654 |
| main_t_hh13_ef2 | main | trial: hole_h 13, end fillet 2 | - | - | - | 3.04 (3.0) | 2.16 (2.2) | - | yes | 125110 |
| main_t_hh9_ef2 | main | trial: hole_h 9, end fillet 2 | - | - | - | 3.26 (3.3) | 1.22 (1.6) x | - | no | 111611 |
| user_bio_t_hh14 | main_bio | trial: user bio config, mount_hole_h 14 | 227.75 (227.8) | 45.55 (45.6) | 9.14 (9.1) | 3.38 (4.2) | 1.96 (2.0) x | 1.95 (1.9) x | no | 137080 |
| user_bio_t_hh15 | main_bio | trial: user bio config, mount_hole_h 15 | 251.69 (251.7) | 50.34 (50.3) | 6.81 (6.8) | 2.76 (2.8) x | 2.51 (2.5) | 2.50 (2.5) | no | 142259 |
