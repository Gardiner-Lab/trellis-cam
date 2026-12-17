// =====================================================================
//  Trellis-CAM Light -- fit-test coupon  (~1 h 22 min, ~11.5 g PETG, no brim)
//  Print this before the full case to check, on YOUR printer, filament and
//  boards, every tolerance-critical feature.  Each piece is cut straight
//  out of the real parts in trellis_light_case.scad (include below), so the
//  coupon always matches the current parameters, and each piece lies in the
//  same print orientation as on the real part:
//
//   1  CAP, SD end + lens: window pocket (15.4) + hood socket, lens bore,
//      camera seat + square clip (holder 8.5 + 0.3), the two SD-end board
//      posts, two M3 clearance holes (3.4), lip.
//   2  BODY, SD end: the two cap-insert shoulders (ruthex M3 x 5.7 in
//      4.0 x 6.7 holes, from below) and the SD slot with its drip brow.
//      Screw piece 1 onto piece 2 with 2 x M3 x 8: that is the real cap joint.
//   3  BODY, USB end + IO0 side: micro-USB opening (12.5 x 8.5) + brow, IO0
//      button slot and pin hole, MB stop ledge.
//   4  BODY, top boss: stem insert (M3 x 5.7 in 4.0 x 6.7, from above).
//   5  HOOD, DOOR, PLUG: the real small parts (test the hood spigot in the
//      window pocket of 1, the door in the SD slot of 2, the plug in 1's
//      light-pipe hole is not on the coupon: check it on the cap).
//   6  LOGO: lower half of the RST-wall deboss (upright, on a foot) + the
//      matching inlay pieces face down: checks inlay_clearance / inlay_efoot.
//  The GoPro fingers are the same as the Pi case's (hardware/case
//  test_coupon F); the stem itself is ~8.4 g (56 min), print it to test the mount.
//
//  Export light_body.stl first (see README), then:
//  openscad -o test_coupon_light.stl test_coupon_light.scad
// =====================================================================
include <trellis_light_case.scad>
part = "none";          // suppress the main file's own output
body_stl = "light_body.stl";   // cut the body pieces from the exported body (the CGAL body takes ~20 min); "" = recompute

module piece(box) intersection() {
    children();
    translate([box[0], box[1], box[2]]) cube([box[3] - box[0], box[4] - box[1], box[5] - box[2]]);
}
gap = 6;

// 1  cap, SD end + lens (prints face down, as the cap)
translate([0, 0, 0]) piece([-8, -7, -1, 21.5, 34, 30]) cap();

// 2  body, SD end (prints upright, open side down, as the body)
translate([0, 45, -cap_t]) piece([-8, -7, cap_t, 5, 34, 14.5]) body_g();

// 3  body, USB end + IO0 side
translate([0, 0, -14]) piece([31, -5, 14, 48, 21, H + 1]) body_g();

// 4  body, top boss for the stem insert
translate([25, 31, -z_ceil]) piece([stem_x - 6, stem_bosses[0][1] - 5, z_ceil, stem_x + 6, stem_bosses[0][1] + 6, H + boss_h + 1]) body_g();

// 5  small parts (print orientation)
translate([22, 58, hood_h]) translate([-lens_xy[0], -lens_xy[1], 0]) hood();
translate([42, 78, -(ox0 - 1.4)]) rotate([0, -90, 0]) door();
translate([-10, 90, 1.2]) translate([-flash_xy[0], -flash_xy[1], 0]) plug();

// 6  logo fit: lower half of the RST-wall deboss, upright as on the body, on a foot (no brim),
//    + the matching inlay pieces face down (test inlay_clearance / inlay_efoot)
lg_box = [logo_c[0] - 12, oy1 - wall - 0.05, cap_t, logo_c[0] + 12, oy1 + 1, logo_c[1] + 1];
translate([-logo_c[0] + 70, -oy1 + 10, -cap_t]) {
    piece(lg_box) body_g();
    translate([lg_box[0], oy1 - wall - 8, cap_t]) cube([24, 8 + 0.05 + 0.01, 1.2]);   // foot on the inner side
}
translate([70 - logo_c[0], 30, 0]) rotate([-90, 0, 0]) translate([0, -oy1, 0])
    intersection() { inlay(); translate([lg_box[0], oy1 - 2, lg_box[2]]) cube([24, 3, lg_box[5] - lg_box[2]]); }
