// =====================================================================
//  Trellis-CAM Lite -- fit-test coupon  (print time / filament: see README, no brim)
//  Print this before the full case to check, on YOUR printer, filament and
//  boards, the features where size matters.  The case has no press, snap
//  or friction fit any more (every joint is an M3 screw into an insert), so
//  the coupon only checks clearances and the inserts.  Each piece is cut
//  straight out of the real parts in trellis_lite_case.scad (include below),
//  so the coupon always matches the current parameters, and each piece lies
//  in the same print orientation as on the real part:
//
//   1  CAP, SD end + lens: the sunk hood cone, lens bore, camera seat and
//      square clip (holder 8.5 + 2 x 0.35), the two SD-end board posts, the
//      lip, two M3 clearance holes (3.6).
//   2  BODY, SD end: the two SD-end cap-insert shoulders (ruthex M3 x 5.7 in
//      4.0 x 6.7 holes, from below) and the open microSD slot with its flare
//      and drip brow.  Screw piece 1 onto piece 2 with 2 x M3 x 8: that is
//      the real cap joint (lip 0.4 clear of the walls).
//   3  BODY, USB end + IO0 side: micro-USB opening (12.5 x 8.5) + brow, IO0
//      button slot and pin hole, MB stop ledge, and the angled channel to
//      the ESP32-CAM's own RST button (cam_rst_pos).  Hold the plugged-
//      together boards in it (IO0 button in its slot, MB edge under the
//      ledge) and push a paper clip down the channel: it must click RST.
//   4  BODY, top boss: stem insert B (M3 x 5.7 in 4.0 x 6.7, from above).
//  The GoPro fingers are the same as the Pi case's (hardware/case
//  test_coupon F); the stem itself is small, print it to test the mount.
//
//  Export lite_body.stl first (see README), then:
//  openscad -o test_coupon_lite.stl test_coupon_lite.scad
// =====================================================================
include <trellis_lite_case.scad>
part = "none";          // suppress the main file's own output
body_stl = "lite_body.stl";   // cut the body pieces from the exported body (the CGAL body takes ~20 min); "" = recompute

module piece(box) intersection() {
    children();
    translate([box[0], box[1], box[2]]) cube([box[3] - box[0], box[4] - box[1], box[5] - box[2]]);
}
c2_top = sd_c[1] + 4.6 + 3.8;     // piece 2: up to just over the SD brow
c3_z0 = z_btn - 7.3;              // piece 3: cut below the USB opening and the IO0 slot
c3_x0 = min(31, rst_wall_x[0] - 2);   // ... and long enough to hold the CAM RST channel

// 1  cap, SD end + lens (prints face down, as the cap)
translate([0, 0, 0]) piece([-8, -7, -1, 21.5, 34, 30]) cap();

// 2  body, SD end (prints upright, open side down, as the body)
translate([0, 45, -cap_t]) piece([-8, -7, cap_t, 5, 34, c2_top]) body_g();

// 3  body, USB end + IO0 side
translate([0, 0, -c3_z0]) piece([c3_x0, -5, c3_z0, 48, 21, H + 1]) body_g();

// 4  body, top boss for the stem insert
translate([25, 31, -z_ceil]) piece([stem_x - 6, stem_bosses[0][1] - 5, z_ceil, stem_x + 6, stem_bosses[0][1] + 6, H + boss_h + 1]) body_g();
