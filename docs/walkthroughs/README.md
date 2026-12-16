# Walkthroughs

How the work of 16 December 2026 was done (start with 05 for the current state): what was decided, the commands, the scripts and what
was and was not verified. Each document was checked against the code, logs and data on that day;
anything that could not be re-checked is marked in the text.

| Document | Covers |
| --- | --- |
| [01 SAM pot detection tuning](01-sam-pot-detection-tuning.md) | Making the SAM 3.1 pot labeller robust to camera distance and pot rotation: baseline, stress tests, changes kept and dropped, the v2 label runs |
| [02 Per-pot crops and margin](02-per-pot-crops-and-margin.md) | The crop rule, the neighbouring-pot problem, the three variants compared and the switch to margin 0 |
| [03 Leaf tracing and LeafNet](03-leaf-tracing-and-leafnet.md) | Full-resolution crops and batches, CVAT tasks, SAM draft outlines, a tracing guide, the DenseNet-121 Mask R-CNN trainer, the Pi question |
| [04 Workspace reorganization](04-workspace-reorganization.md) | Moving the repos into three group folders, what broke, the fixes and the virtual environment rebuild |
| [05 Leaf model results and Pi plan](05-leaf-model-results-and-pi-plan.md) | Training results, flagging pots to check, the Leaf check page on the camera, memory and speed measurements, the Pi test package and what to do when the Pi arrives |

## Folders

- `scripts/<topic>/`: the scripts used, copied unchanged from the session's scratch folder. Many
  are one-off experiments; each document has a table saying what every script does and whether it
  is reusable. Scripts in `scripts/pot-detection/` still contain the folder paths from before the
  reorganization (document 01 gives the fix).
- `img/<topic>/`: contact sheets and overlays the documents refer to. The overlays in
  `img/pot-detection/` show people in the greenhouse from above.

The maintained code is not here: the pot labeller is `desktop/trellis_pots/`, the leaf pipeline is
`desktop/trellis_leaves/`, and the device crop code is `device/trellis_cam/pots.py`.
