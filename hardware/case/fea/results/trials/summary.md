# FEA iteration summary

Safety factor per load case: peak SF, then (SF averaged over 0.4 mm at the hot spot). Both are the minimum over the sign and direction variants. `x` = peak below target, `-` = not run.
Targets: LC1 >= 5 (creep), LC2-LC4 >= 3, LC5/LC6 >= 2. The plain peak governs for filleted corners; for sharp (singular) corners use the 0.4 mm value, see README.

| run | model | change | LC4 | LC5 | LC6 | all run cases pass | tets |
|---|---|---|---|---|---|---|---|
| hq_t_hh15_ef2 | hq | trial: hole_h 15, end fillet 2 (clamp only) | - | 2.36 (2.4) | 2.32 (2.3) | yes | 132942 |
| main_t_hh11_ef2 | main | trial: hole_h 11, end fillet 2 | 3.40 (3.4) | 1.72 (1.7) x | - | no | 119283 |
| main_t_hh11_ef2_fo25 | main | trial: hole_h 11, end fillet 2, outer fillet 2.5 | - | 1.49 (1.5) x | - | no | 122654 |
| main_t_hh13_ef2 | main | trial: hole_h 13, end fillet 2 | 3.04 (3.0) | 2.16 (2.2) | - | yes | 125110 |
| main_t_hh9_ef2 | main | trial: hole_h 9, end fillet 2 | 3.26 (3.3) | 1.22 (1.6) x | - | no | 111611 |
