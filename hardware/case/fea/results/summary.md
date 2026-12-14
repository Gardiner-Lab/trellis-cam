# FEA iteration summary

Safety factor per load case (min over sign/direction variants; `x` = below target).
Targets: LC1 >= 5 (creep), LC2-LC4 >= 3, LC5/LC6 >= 2.

| run | variant | change | LC1 | LC2 | LC3 | LC4 | LC5 | LC6 | all pass | tets |
|---|---|---|---|---|---|---|---|---|---|---|
| hq_r1_proposal |  | mount agent proposal (ready/hq_new): back, pad 2.5, fillet 1.2 | 39.73 | 7.95 | 1.66 x | 1.49 x | 1.05 x | 1.00 x | no | 111825 |
| hq_r2_endfillet2 |  | proposal + lower root-corner fillet 2 mm (LC3 only) | 2.58 x | no | 111602 |
| main_r0_baseline | main | current design: bottom fingers, sharp roots | 7.49 | 1.50 x | 1.07 x | 0.46 x | 0.92 x | 0.84 x | no | 83996 |
| main_r1_proposal |  | mount agent proposal (ready/main_new): back, pad 2.5, fillet 1.2 | 98.96 | 19.79 | 9.56 | 2.36 x | 1.21 x | 1.20 x | no | 110863 |
| main_t_hh11_ef2 |  | trial: hole_h 11, end fillet 2 | 3.40 | 1.72 x | no | 119283 |
| main_t_hh9_ef2 |  | trial: hole_h 9, end fillet 2 | 3.26 | 1.22 x | no | 111611 |
