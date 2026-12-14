# Printable calibration targets

These targets go with [CALIBRATION.md](../CALIBRATION.md). They are SVG files: open them in a web browser, Inkscape or Illustrator and print them.

## Printing (applies to both)

1. Print at **100% / "Actual size"**. Turn off "Fit to page" and "Shrink oversized pages".
2. Use **matte** paper. Glossy paper and glossy laminate cause glare under lamps.
3. **Measure the printed target with a steel ruler** and use the **measured** size in your calculations, not the nominal one. Printers often scale by 1-2%.
4. Mount the target on rigid, flat board (foam board, aluminium composite, acrylic) with spray adhesive. A warped target gives wrong results.
5. Humidity makes paper warp. In growth rooms, laminate with **matte** film or replace the target regularly.

## `checkerboard_9x6_25mm_A4.svg`: lens distortion target

- A4 landscape, **10 x 7 squares** of nominal **25.0 mm**, giving **9 x 6 inner corners**. In OpenCV, use `patternSize = (9, 6)`.
- The board has an even number of squares on one side and an odd number on the other, so its orientation is unambiguous.
- Use it for the optional lens calibration in CALIBRATION.md section 6.2. For close working distances (the standard module at under about 25 cm), the board may not fit in the frame. Print it scaled down, for example to 50%, then measure the squares again.

## `scale_bars_120mm_A4.svg`: spatial scale markers

- A4 portrait with 4 cut-out markers. Each has a **120 mm** bar of alternating 10 mm black and white blocks with 1 mm ticks, a **20 x 20 mm** black square, and fields to write the camera ID, experiment, measured length, and the marker's height above the pot rim or bench.
- Place the marker **at plant depth**, facing the camera (CALIBRATION.md section 6.1). In the image, measure the bar's full length in pixels and divide the measured mm by the pixels to get mm per pixel.
- To keep track of scale as the plant grows, you can use two markers at different heights.

## Colour reference

Don't print a colour chart. Printed charts aren't colour-accurate. Use a commercial target such as the Calibrite ColorChecker Classic Mini recommended in [hardware/BOM.md](../../hardware/BOM.md), section 4 ("Optional extras").
