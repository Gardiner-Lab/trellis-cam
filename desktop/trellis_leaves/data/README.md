# Traced leaf outlines (16 December 2026)

The hand-corrected outlines from the CVAT project "Trellis Cam leaves", kept here because CVAT and
the data folder are local to one Mac.

- `instances_Train.json`: 324 crops, 1,119 leaves. COCO 1.0, polygons in crop pixels.
- `instances_Test.json`: 76 crops, 288 leaves (held-out pots P02, P09, P13, P14).
- `manifest.csv`: the first 320 crops (256 train, 64 test): the photo each was cut from and its
  window, so the crops can be re-cut from the original photos (`001_0004`, `001_0005`).
- `manifest_review_2026-12-16.csv`, `manifest_review_2026-12-16_P03.csv`: the same for the 80
  review crops added later (68 train, 12 test), picked by `review.py` from flagged pots.

The figures in walkthrough 05 section 3 use the first 64 test crops; section 5c compares on both.
Most outlines started as SAM 3.1 or model drafts and were reviewed; some were redrawn or added by
hand. The crops themselves are not in the repo.
