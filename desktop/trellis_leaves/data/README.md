# Traced leaf outlines (16 December 2026)

The hand-corrected outlines from the CVAT project "Trellis Cam leaves", kept here because CVAT and
the data folder are local to one Mac.

- `instances_Train.json`: 256 crops, 944 leaves (16 pots). COCO 1.0, polygons in crop pixels.
- `instances_Test.json`: 64 crops, 240 leaves (pots P02, P09, P13, P14).
- `manifest.csv`: for every crop, the photo it was cut from and its window, so the crops can be
  re-cut from the original photos (`001_0004`, `001_0005`) with `batches.py`.

Most outlines started as SAM 3.1 drafts and were reviewed; some were redrawn or added by hand.
The crops themselves are not in the repo.
