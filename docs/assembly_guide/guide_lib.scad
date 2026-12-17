// =====================================================================
//  Trellis Cam assembly guide -- scene parts for the OpenSCAD renders.
//  Included by the view files that make_assembly_pdf.py writes to cache/,
//  AFTER cache/case_lib.scad (trellis_case.scad without its OUTPUT block),
//  so every derived case variable (cam_holes, pi_holes, lid_screws, ...)
//  of the chosen variant is visible here.  Assembled coordinates:
//  X = toward the lens, Y = across (0 = GPIO side), Z = up.
// =====================================================================

BODY_STL = "";      // set by the view file (assembled-orientation binary STL)
LID_STL  = "";

// insert & screw key colours (kept in step with KEY in make_assembly_pdf.py)
C_M2  = "#2f6fd0";  // blue   - M2   (camera bosses)
C_M25 = "#e08a00";  // orange - M2.5 (Pi standoffs)
C_M3  = "#2b8040";  // green  - M3   (lid blocks)
C_GREY = "#d4d0ca";
C_SCREW = "#8c8f94";

// ruthex inserts: [OD, length]
INS_M2  = [3.6, 4.0];
INS_M25 = [4.6, 5.7];
INS_M3  = [4.6, 5.7];

module body_part(c=C_GREY, a=1) color(c, a) import(BODY_STL, convexity=6);
module lid_part(c=C_GREY, a=1)  color(c, a) import(LID_STL, convexity=6);

// knurled-looking insert along +Z, base at z=0
module insert_shape(od, l, id) difference() {
    union() {
        cylinder(d=od, h=l, $fn=24);
        for (z = [l*0.25, l*0.62]) translate([0, 0, z]) cylinder(d=od + 0.35, h=l*0.18, $fn=24);
    }
    translate([0, 0, -1]) cylinder(d=id, h=l + 2, $fn=16);
}

// A: M2 inserts in the camera bosses; open end flush with the boss tip (x = cam_xf), pressed toward +X
module insert_A(i, off=0, c=C_M2) let(h = cam_holes[i])
    color(c) translate([cam_xf - off, h[0], h[1]]) rotate([0, 90, 0]) insert_shape(INS_M2[0], INS_M2[1], 1.6);
// B: M2.5 inserts in the Pi standoffs; open end flush with the standoff tip (x = pcb_back), pressed toward -X
module insert_B(i, off=0, c=C_M25) let(h = pi_holes[i])
    color(c) translate([pcb_back + off, h[0], h[1]]) rotate([0, -90, 0]) insert_shape(INS_M25[0], INS_M25[1], 2.1);
// C: M3 inserts in the lid blocks; open end flush with the block underside (z = floor_t), pressed toward +Z
module insert_C(i, off=0, c=C_M3) let(s = lid_screws[i])
    color(c) translate([s[0], s[1], floor_t - off]) insert_shape(INS_M3[0], INS_M3[1], 2.5);

module inserts_A(off=0, c=C_M2)  for (i = [0:3]) insert_A(i, off, c);
module inserts_B(off=0, c=C_M25) for (i = [0:3]) insert_B(i, off, c);
module inserts_C(off=0, c=C_M3)  for (i = [0:2]) insert_C(i, off, c);

// screws, head + shank along +Z, head below z=0
module pan_screw(d, l, hd, hh) {
    translate([0, 0, -hh]) cylinder(d=hd, h=hh, $fn=24);
    cylinder(d=d*0.9, h=l, $fn=16);
}
module button_screw(d, l, hd, hh) {
    translate([0, 0, -hh]) cylinder(d1=hd*0.6, d2=hd, h=hh, $fn=24);
    cylinder(d=d*0.9, h=l, $fn=16);
}
// M2 x 5 through the camera PCB (head behind the PCB) into the bosses
module screw_A(i, off=0, c=C_SCREW) let(h = cam_holes[i])
    color(c) translate([cam_xb - off, h[0], h[1]]) rotate([0, 90, 0]) pan_screw(2, 5, 3.8, 1.3);
// M2.5 x 6 through the Pi PCB (heads on the component side) into the standoffs
module screw_B(i, off=0, c=C_SCREW) let(h = pi_holes[i])
    color(c) translate([pcb_front + off, h[0], h[1]]) rotate([0, -90, 0]) pan_screw(2.5, 6, 4.5, 1.7);
// M3 x 8 button head from under the floor into the lid blocks
module screw_C(i, off=0, c=C_SCREW) let(s = lid_screws[i])
    color(c) translate([s[0], s[1], -off]) button_screw(3, 8, 5.7, 1.65);

module screws_A(off=0, c=C_SCREW) for (i = [0:3]) screw_A(i, off, c);
module screws_B(off=0, c=C_SCREW) for (i = [0:3]) screw_B(i, off, c);
module screws_C(off=0, c=C_SCREW) for (i = [0:2]) screw_C(i, off, c);

// ---- boards (simplified, after pi_placeholder / cam_placeholder in the case) ----
module pi_board(hs=true, hs_c="LightSteelBlue", pcb_c="ForestGreen", dx=0) translate([dx, 0, 0]) {
    pbox([0, 0, pi_l, pi_w], pi_t, pcb_c, pcb_back);
    pbox([usbc_x - 4.5, -usbc_over, usbc_x + 4.5, 7.4], usbc_h);
    for (hx = hdmi_x) pbox([hx - 3.6, -hdmi_over, hx + 3.6, 6.0], hdmi_h);
    for (mx = mipi_bx) pbox([mx - 1.5, mipi_by[0], mx + 1.5, mipi_by[1]], mipi_h, "Tan");
    pbox([bat_b[0] - 2.2, bat_b[1] - 1.5, bat_b[0] + 2.2, bat_b[1] + 1.5], 4.3, "Ivory");
    pbox([stack_bx[0], 1.2, stack_bx[1], 18.2], 13.5);                        // Ethernet
    pbox([stack_bx[0], 20.5, stack_bx[1], 37.7], eth_h, "RoyalBlue");          // USB 3
    pbox([stack_bx[0], 38.5, stack_bx[1], 55.5], eth_h);                       // USB 2
    pbox(gpio_b, 8.5, "Black");
    pbox(poe_b, 8.5, "Black");
    pbox([-btn_protrude, btn_by - 1.5, 3.5, btn_by + 1.5], 3.5, "White");
    if (hs) heatsink(0, hs_c);
}
module heatsink(off=0, c="LightSteelBlue") translate([off, 0, 0]) {
    // BOM heatsink: 17 x 12 x 5 mm finned block + thermal pad on the SoC (centre of the hs_b envelope)
    m = pmap((hs_b[0] + hs_b[2])/2, (hs_b[1] + hs_b[3])/2);
    color(c) translate([pcb_front + 0.5, m[0] - 6, m[1] - 8.5]) {
        cube([1.5, 12, 17]);
        for (k = [0:5]) translate([0, k*(12 - 1.0)/5, 0]) cube([4.5, 1.0, 17]);
    }
    color("#555") translate([pcb_front, m[0] - 6, m[1] - 8.5]) cube([0.5, 12, 17]);
}
module camera_board(off=0) translate([-off, 0, 0]) cam_placeholder();
module rtc_cell(off=0, c="Silver") {
    color(c) translate([bat_c[0], OW - wall - 1 - off, bat_c[1]]) rotate([90, 0, 0]) cylinder(d=bat_d, h=bat_t - 0.5);
    // lead down toward J5
    color("Red") translate([bat_c[0] - 0.6, OW - wall - 2.2 - off, pi_z0 + bat_b[0]])
        cube([1.2, 0.8, bat_c[1] - bat_d/2 - pi_z0 - bat_b[0]]);
}
module window_disc(off=0, c="LightCyan")
    color(c, 0.9) translate([OL - (window_t + 0.2) + off, cam_yc, lens_z]) rotate([0, 90, 0]) cylinder(d=window_d, h=window_t);
// low-profile USB stick (SanDisk Ultra Fit size stand-in) in the outer USB 3.0 port
module usb_stick(off=0, c="#555a60") let(u = pmap(stack_bx[1], usb3_by)) {
    color("Silver") translate([pcb_front + usb_up_cz - 2.25, u[0] - 6, ceil_z - 3 + off]) cube([4.5, 12, 8]);
    color(c) translate([pcb_front + usb_up_cz - 2.45, u[0] - 7.15, ceil_z + 2 + off]) cube([4.9, 14.3, 13.2 + 2]);
}
module ribbon_z() ribbon_fold(t=0.6);

// marker for label placement (rendered alone, located by make_assembly_pdf.py)
module mark(p) translate(p) sphere(d=1.2, $fn=12);

// arrow whose TIP is at p, pointing along d ("+x", "-x", "+z", "-z", "+y", "-y")
module arrow_to(p, d="+z", l=10, c="Red") {
    R = d == "+x" ? [0, 90, 0] : d == "-x" ? [0, -90, 0] : d == "-z" ? [180, 0, 0]
      : d == "+y" ? [-90, 0, 0] : d == "-y" ? [90, 0, 0] : [0, 0, 0];
    color(c) translate(p) rotate(R) {
        translate([0, 0, -l]) cylinder(d=1.3, h=l - 3, $fn=12);
        translate([0, 0, -3.2]) cylinder(d1=3.4, d2=0, h=3.2, $fn=16);
    }
}
