// =====================================================================
//  Trellis Cam -- bio-inspired style (style = "bio").  OpenSCAD 2021.01+.
//  INCLUDED by trellis_case.scad (include <bio/bio.scad>) after the derived
//  layout, so every case variable is visible here.  Data: bio_patterns.scad
//  (written by generate.py, fixed seed).
// ---------------------------------------------------------------------
//  What it changes (the inside of the case -- cavity, standoffs, bosses,
//  cage, screw blocks, every opening -- is the classic geometry):
//   * SHELL  the lid's outside becomes a soft "seed pod": side and back walls
//     grow outward by bio_g (2 mm) and every edge rolls in.  Top edges roll
//     from a 45 deg start (the lid prints top-down: no overhang); vertical
//     back corners r = bio_rb; bottom edges roll back to the classic outline
//     (that is all the 2 mm of extra wall allows); the front corners roll
//     into the flat front "face plate" so the lid's front end is the classic
//     2 mm frame.  The lid top (badge) and the back (label pad, levelling
//     datum when hanging lens-down) stay flat.
//   * VENTS  vent_pattern = "leaf" | "voronoi" | "slots" on the lid sides
//     (same zones and keep-outs as the classic slots; every channel is the
//     classic 45 deg rain-shedding shear, clamped so that no straight line
//     of sight goes through) and on the floor (straight drain holes).
//   * TEXTURE  texture = "veins": the leaf's veins continue as 0.5 mm
//     grooves outside the vent zones (one leaf per side wall).
//   * STRUCTURE  under the floor: a root collar along the front edge and
//     tapered branching root ribs that spread the GoPro load into the
//     floor; fillets / root flares at the finger roots, all inside the
//     GoPro clearance envelope; a 45 deg gusset in the floor/front-wall
//     corner inside.  All of it prints front-face-down without support.
// =====================================================================
use <bio_patterns.scad>

is_bio = style == "bio";
vpat = vent_pattern == "auto" ? (is_bio ? "leaf" : "slots") : vent_pattern;
tex  = texture == "auto" ? (is_bio ? "veins" : "none") : texture;
assert(style == "classic" || style == "bio", "style must be classic or bio");
assert(vpat == "slots" || vpat == "leaf" || vpat == "voronoi", "vent_pattern must be auto, slots, leaf or voronoi");
assert(tex == "none" || tex == "veins", "texture must be auto, none or veins");

// ---- shell ----
bio_g   = is_bio ? bio_grow : 0;      // outward growth of the lid side and back walls
wall_t  = wall + bio_g;          // lid side/back wall thickness (classic: wall)
bio_rb  = min(8.0, (sqrt(2)*wall_t - 2.0)/(sqrt(2) - 1));   // vertical back corners: as round as >= 2 mm of wall on the diagonal allows
bio_rf  = 6.0;                   // front corner roll radius
bio_kt  = 2.0;  bio_dt = 4.0;    // top-edge roll: inset at the top face, height (2*kt: 45 deg start)
bio_kb  = bio_g - 0.05; bio_db = 7.0;  // bottom-edge roll: back to the classic outline at z = 0
bio_jt  = 0.8;                   // 45 deg chamfer on the lid's front top edge
bio_na  = 14;  bio_nf = 6;       // facets per back / front corner

// ---- vents / texture ----
bio_k     = 1.0;                 // channel shear dz/dy (45 deg, as the classic slots)
bio_s     = (wall_t + 0.2) * bio_k;   // channel rise through the wall
bio_los   = 0.5;                 // keep every vertical chord of a vent this much below bio_s
bio_tex_d = 0.5;                 // groove depth (texture)
bio_tex_w = 0.2;                 // groove half width / vein width (secondary grooves ~1.0 -> 0.7 mm)
bio_vfn   = 10;

// ---- floor structure ----
bio_mate_hw = (3*prong_t + 2*prong_gap)/2 + 1.5;   // half width of a 3-prong GoPro buckle + margin
bio_mate_cl = mount_pad + mount_hole_h - prong_r - 0.3;   // bottom mount: nothing of ours below this, in the buckle's slab
bio_root_d  = 2.5;               // root collar / rib depth below the floor
bio_collar_l = 9;                // root collar: flare length behind the front face
bio_flare_r = 4.0;               // root flare behind each finger (inside the finger's own slab)
bio_fil_r   = min(1.2, bio_mate_cl);   // fillets along the finger roots
bio_gusset  = 3.0;               // inside floor / front-wall corner (45 deg)

// =====================================================================
//  ENVELOPE  (outer skin of the lid; rings of a rounded plan outline, z-stacked)
// =====================================================================
function bio_inset(z) =
    (z > H - bio_dt ? bio_kt * pow(1 - (H - z)/bio_dt, 2) : 0) +
    (z < bio_db ? bio_kb * pow(1 - z/bio_db, 2) : 0);
bio_tmin = 2.0;                  // minimum lid wall (classic wall)
function bio_treq(z) = z <= ceil_z ? bio_tmin : 0.4 + sqrt(max(0, bio_tmin*bio_tmin - pow(z - ceil_z, 2)));
function bio_arc(c, r, a0, a1, n) = [for (k = [0:n]) let(a = a0 + (a1 - a0)*k/n) [c[0] + r*cos(a), c[1] + r*sin(a)]];
function bio_ring(z) = let(
        i  = bio_inset(z),
        x0 = -bio_g + i,  x1 = OL - max(0, bio_jt - (H - z)),
        y0 = -bio_g + i,  y1 = OW + bio_g - i,
        // corner radius: as large as bio_rb, but the wall on the corner diagonal must keep the
        // required clearance to the cavity (2 mm; above the cavity: to its top corner edge)
        rb = max(0.6, min(bio_rb - i, (sqrt(2)*(wall_t - i) - bio_treq(z) - 0.15)/(sqrt(2) - 1))),
        jf = max(0.05, bio_g - i),                 // front corner: roll in to the classic outline
        lf = sqrt(2*bio_rf*jf - jf*jf),  al = asin(lf/bio_rf))
    concat(bio_arc([x0 + rb, y0 + rb], rb, 180, 270, bio_na),
           bio_arc([x1 - lf, y0 + bio_rf], bio_rf, 270, 270 + al, bio_nf),
           bio_arc([x1 - lf, y1 - bio_rf], bio_rf, 90 - al, 90, bio_nf),
           bio_arc([x0 + rb, y1 - rb], rb, 90, 180, bio_na));
function bio_zs() = concat(
    [for (k = [0:10]) bio_db * k/10],
    [for (k = [0:9]) H - bio_dt + (bio_dt - bio_jt) * k/9],
    [H - bio_jt/2, H]);

module bio_envelope() {
    zs = bio_zs();  m = len(zs);
    n = len(bio_ring(0));
    pts = [for (z = zs) for (p = bio_ring(z)) [p[0], p[1], z]];
    faces = concat(
        [for (j = [0:m-2], k = [0:n-1]) each [
            [j*n + k, (j+1)*n + (k+1)%n, j*n + (k+1)%n],
            [j*n + k, (j+1)*n + k, (j+1)*n + (k+1)%n]]],
        [[for (k = [0:n-1]) k]],                        // bottom (seen from below: clockwise)
        [[for (k = [n-1:-1:0]) (m-1)*n + k]]);          // top
    polyhedron(points = pts, faces = faces, convexity = 2);
}

// =====================================================================
//  SIDE-WALL VENTS AND TEXTURE  (2D in the wall plane: [x, z])
// =====================================================================
function bio_lastx(x1) = wall + 1.5 + 7.5*floor((x1 - wall - 1.5)/7.5) + 6;   // end of the last classic slot
// outer-opening zones [x0, z0, x1, z1]: exactly where the classic slots are
function bio_vzones() = concat(
    [[wall + 1.5, 4.5, bio_lastx(fblk_x - 6.5), 10.5 + 1.8]],
    cooling == "active" ? [[wall + 1.5, 32, bio_lastx(front_in - tol - 7), 56 + 1.8]] : [],
    [[wall + 1.5, ceil_z - 34, bio_lastx(front_in - tol - 7), ceil_z - 10 + 1.8]]);
// keep-outs [x0, z0, x1, z1] (USB-C side only), as the classic in_usbc / in_bat / in_blk tests
function bio_vko(right) = !right ? [] : concat(
    [[usbc_c[0] - usbc_cut[0]/2 - 2, usbc_c[1] - usbc_cut[1]/2 - 2, usbc_c[0] + usbc_cut[0]/2 + 2, usbc_c[1] + usbc_cut[1]/2 + 2]],
    rtc_battery ? [[-50, bat_c[1] - bat_d/2 - 2, bat_c[0] + bat_d/2 + 2, bat_c[1] + bat_d/2 + 2]] : [],
    [[-50, -50, wall + bblk_l + 1, floor_t + blk_h + bblk_l + 1]],
    [[mblk_x - 1, -50, mblk_x + mblk_l + 1, floor_t + blk_h + blk_w + 1]]);   // mid lid-screw block
function bio_inbox(p, r, b) = p[0] - r >= b[0] && p[0] + r <= b[2] && p[1] - r >= b[1] && p[1] + r <= b[3];
// the channel of a vent at p (radius r) spans z - r .. z + bio_s + r
function bio_hitko(p, r, b) = p[0] + r > b[0] && p[0] - r < b[2] && p[1] + bio_s + r > b[1] && p[1] - r < b[3];
function bio_vopen(p, r, right) =
    len([for (b = bio_vzones()) if (bio_inbox(p, r, b)) 1]) > 0 &&
    len([for (b = bio_vko(right)) if (bio_hitko(p, r, b)) 1]) == 0;

// leaf veins mapped onto this case's side face
bio_sx = OL / bio_leaf_ref()[0];  bio_sz = H / bio_leaf_ref()[1];
function bio_map(q) = [q[0]*bio_sx, q[1]*bio_sz, q[2]];
function bio_veins() = [for (v = bio_leaf_veins()) [v[0], [for (q = v[1]) bio_map(q)]]];
// vent radius of a segment: vertical chord w/cos(a) must stay below bio_s - bio_los
function bio_rlos(p, q, w) = let(a = atan2(q[1] - p[1], q[0] - p[0]))
    min(w/2, (bio_s - bio_los) * abs(cos(a)) / 2);

module bio_seg(p, q, rp, rq) hull() {
    translate([p[0], p[1]]) circle(r = rp, $fn = bio_vfn);
    translate([q[0], q[1]]) circle(r = rq, $fn = bio_vfn);
}

// open (through) parts of the secondary veins
// Open runs of each secondary vein: a point is open if its full-width opening (and its channel)
// fits the zones / keep-outs.  Along a run the width tapers (spindle) over bio_taper points at
// both ends, so a vent swells out of its groove and closes again like a vein.
bio_taper = 4;
function bio_vrad(v, k) = let(n = len(v), j = min(k, n - 2)) bio_rlos(v[j], v[j+1], v[k][2]);
function bio_vflags(v, right) = [for (k = [0:len(v) - 1]) bio_vopen(v[k], bio_vrad(v, k), right)];
function bio_vdist(o, k) = min(concat([k + 1, len(o) - k], [for (j = [0:len(o) - 1]) if (!o[j]) abs(j - k)]));
function bio_vr(v, o, k) = bio_vrad(v, k) * min(1, 0.3 + 0.7*(bio_vdist(o, k) - 1)/bio_taper);
function bio_vsegs(v, right) = let(o = bio_vflags(v, right))
    [for (k = [0:len(v) - 2]) if (o[k] && o[k+1]) [v[k], v[k+1], bio_vr(v, o, k), bio_vr(v, o, k + 1)]];
function bio_lvsegs(right) = [for (v = bio_veins()) if (v[0] == 1) each bio_vsegs(v[1], right)];
module bio_leaf_vents2d(right) for (g = bio_lvsegs(right)) bio_seg(g[0], g[1], g[2], g[3]);
function bio_leaf_area(right) = let(s = [for (g = bio_lvsegs(right)) norm([g[1][0] - g[0][0], g[1][1] - g[0][1]]) * (g[2] + g[3])])
    len(s) ? [for (a = s) 1] * s : 0;

// Voronoi cells (wall)
function bio_cell_r(c) = let(xs = [for (p = c) p[0]], zs = [for (p = c) p[1]])
    [(min(xs) + max(xs))/2, (min(zs) + max(zs))/2, (max(xs) - min(xs))/2, (max(zs) - min(zs))/2];
function bio_cell_open(c, right) = let(b = bio_cell_r(c), r = max(b[2], b[3]))
    len([for (z = bio_vzones()) if (b[0] - b[2] >= z[0] && b[0] + b[2] <= z[2] && b[1] - b[3] >= z[1] && b[1] + b[3] <= z[3]) 1]) > 0 &&
    len([for (k = bio_vko(right)) if (b[0] + b[2] > k[0] && b[0] - b[2] < k[2] && b[1] + b[3] + bio_s > k[1] && b[1] - b[3] < k[3]) 1]) == 0;
function bio_parea(c) = let(n = len(c)) abs([for (k = [0:n-1]) c[k][0]*c[(k+1)%n][1] - c[(k+1)%n][0]*c[k][1]] * [for (k = [0:n-1]) 1]) / 2;
module bio_vor_vents2d(right)
    for (c = bio_wall_cells()) if (bio_cell_open(c, right)) offset(r = 0.5) offset(delta = -0.5) polygon(c);
function bio_vor_area(right) = let(s = [for (c = bio_wall_cells()) if (bio_cell_open(c, right)) bio_parea(c)])
    len(s) ? [for (a = s) 1] * s : 0;

// classic slot area (for the >= check)
function bio_slot_count(right) = let(
        lows  = [4.5, 10.5],
        mids  = cooling == "active" ? [32, 38, 44, 50, 56] : [],
        highs = [for (i = [0:4]) ceil_z - 34 + 6*i])
    len([for (z0 = concat(lows, mids, highs),
              vx = [wall + 1.5 : 7.5 : (z0 < floor_t + blk_h + blk_w + 1 ? fblk_x - 6.5 : front_in - tol - 7)])
         let(xr = [vx, vx + 6], zr = [z0, z0 + 1.8 + wall + 0.2],
             in_usbc = right && xr[1] > usbc_c[0] - usbc_cut[0]/2 - 2 && xr[0] < usbc_c[0] + usbc_cut[0]/2 + 2
                             && zr[1] > usbc_c[1] - usbc_cut[1]/2 - 2 && zr[0] < usbc_c[1] + usbc_cut[1]/2 + 2,
             in_bat = right && rtc_battery && xr[0] < bat_c[0] + bat_d/2 + 2
                            && zr[1] > bat_c[1] - bat_d/2 - 2 && zr[0] < bat_c[1] + bat_d/2 + 2,
             in_blk = right && zr[0] < floor_t + blk_h + bblk_l + 1 && xr[0] < wall + bblk_l + 1,
             in_mblk = right && zr[0] < floor_t + blk_h + blk_w + 1 && xr[1] > mblk_x - 1 && xr[0] < mblk_x + mblk_l + 1)
         if (!in_usbc && !in_bat && !in_blk && !in_mblk) 1]);
function bio_slot_area(right) = bio_slot_count(right) * 6 * 1.8;
function bio_side_area(right) = vpat == "leaf" ? bio_leaf_area(right) : vpat == "voronoi" ? bio_vor_area(right) : bio_slot_area(right);

// grooves: every vein, narrower than the vents; kept off the USB-C opening and the side badge
module bio_grooves2d(right) {
    difference() {
        for (v = bio_veins()) if (v[0] == 1)
            for (k = [0:len(v[1]) - 2]) let(p = v[1][k], q = v[1][k+1])
                bio_seg(p, q, p[2]*bio_tex_w, q[2]*bio_tex_w);
        bio_groove_ko2d(right);
    }
}
module bio_midrib2d(right) difference() {
    for (v = bio_veins()) if (v[0] == 0)
        for (k = [0:len(v[1]) - 2]) let(p = v[1][k], q = v[1][k+1]) bio_seg(p, q, p[2]*0.45, q[2]*0.45);
    bio_groove_ko2d(right);
}
module bio_groove_ko2d(right) {
    if (right) translate([usbc_c[0], usbc_c[1]]) offset(r = 1.5)
        square([usbc_cut[0], usbc_cut[1]], center = true);
    if (!right && brand_on && branding_face == "side")
        translate([brand_c[0], brand_c[1]]) square([brand_dims[1] + 6, brand_dims[0] + 6], center = true);
}

// 2D [x, z] pattern -> cutter through the LEFT wall (y = -bio_g ... y_in), sheared so that the
// inner end is higher (+Z) by k per mm of depth.  Right wall: mirrored about y = OW/2.
module bio_wall_cut(depth, k, right, kx = 0) {
    yo = -bio_g;
    module one() multmatrix([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])
        multmatrix([[1, -kx, 0, kx*yo], [0, 1, 0, 0], [0, k, 1, -k*yo], [0, 0, 0, 1]])
            translate([0, yo + depth, 0]) rotate([90, 0, 0]) linear_extrude(depth + 1.2) children();
    if (right) translate([0, OW, 0]) mirror([0, 1, 0]) one() children();
    else one() children();
}

module bio_side_vents() {
    for (right = [false, true])
        bio_wall_cut(wall_t + 0.1, bio_k, right) {
            if (vpat == "leaf") bio_leaf_vents2d(right);
            else if (vpat == "voronoi") bio_vor_vents2d(right);
        }
}

module bio_texture() if (tex == "veins") {
    for (right = [false, true]) {
        bio_wall_cut(bio_tex_d, 1.0, right) bio_grooves2d(right);
        bio_wall_cut(bio_tex_d, 0, right, kx = 1.0) bio_midrib2d(right);   // midrib drains toward the lens when hanging
    }
}

// =====================================================================
//  FLOOR VENTS  (straight drain holes; same free area as the classic slots)
// =====================================================================
function bio_floor_r() = [wall + 1.5, wall + 4, front_in - 2, OW - wall - 4];
function bio_ffree(p, r) = let(fr = bio_floor_r(), b = [p[0] - r, p[1] - r, p[0] + r, p[1] + r])
    b[0] >= fr[0] && b[2] <= fr[2] && b[1] >= fr[1] && b[3] <= fr[3] && free(b) && bio_rib_clear(p, r + 1.0);
// a floor segment is cut if both ends are free and it is not an isolated stub (>= 2 segments long)
function bio_fok(v, k) = k >= 0 && k < len(v) - 1 && bio_ffree(v[k], v[k][2]/2) && bio_ffree(v[k+1], v[k+1][2]/2);
function bio_fseg(v, k) = bio_fok(v, k) && (bio_fok(v, k - 1) || bio_fok(v, k + 1));
bio_floor_off = [6, 0];         // phase of the floor leaflet tile (chosen for the most open area)
function bio_fveins() = [for (v = bio_floor_veins()) [v[0], [for (q = v[1]) [q[0] + bio_floor_off[0], q[1] + bio_floor_off[1], q[2]]]]];
module bio_floor_vents2d() {
    if (vpat == "leaf")
        for (v = bio_fveins()) for (k = [0:len(v[1]) - 2]) if (bio_fseg(v[1], k)) let(p = v[1][k], q = v[1][k+1])
            bio_seg(p, q, p[2]/2, q[2]/2);
    if (vpat == "voronoi")
        for (c = bio_floor_cells()) let(b = bio_cell_r(c))
            if (bio_ffree([b[0], b[1]], max(b[2], b[3]))) offset(r = 0.5) offset(delta = -0.5) polygon(c);
}
function bio_floor_area() = let(s = vpat == "leaf"
        ? [for (v = bio_fveins()) for (k = [0:len(v[1]) - 2]) if (bio_fseg(v[1], k)) let(p = v[1][k], q = v[1][k+1])
              norm([q[0] - p[0], q[1] - p[1]]) * (p[2] + q[2])/2]
        : vpat == "voronoi" ? [for (c = bio_floor_cells()) let(b = bio_cell_r(c))
              if (bio_ffree([b[0], b[1]], max(b[2], b[3]))) bio_parea(c)]
        : [for (r = floor_vents) (r[2] - r[0]) * (r[3] - r[1])])
    len(s) ? [for (a = s) 1] * s : 0;

// =====================================================================
//  ROOTS  (under the floor; body)
// =====================================================================
bio_fx = OL - prong_r + 0.3;                 // finger centre x (bolt axis)
bio_cy = OW/2;
bio_rs = bio_mate_hw + 1.6;                  // root start, just outside the buckle slab
function bio_dir(a) = [-cos(a), sin(a)];     // a = angle from -X toward +Y
// [p0, p1, w0, w1, d0, d1]  (floor x, y; width; depth below the floor).  Two main roots leave
// the collar just outside the buckle slab and run back at 30 deg (<= 45 deg from X: they print
// front-face-down without overhang), each with one branch; a shallow tap root runs straight
// back behind the fingers inside the slab (buckle clearance bio_mate_cl).
function bio_roots() = let(
        p0l = [OL - 4, bio_cy - bio_rs],  p0r = [OL - 4, bio_cy + bio_rs],
        L = min(15, (OL - 24)/cos(30)),
        p1l = p0l + L*bio_dir(-30),  p1r = p0r + L*bio_dir(30),
        ml = p0l + 0.35*L*bio_dir(-30),  mr = p0r + 0.35*L*bio_dir(30),
        bl = ml + 0.6*L*bio_dir(-6),   br = mr + 0.6*L*bio_dir(6),
        t0 = [OL - 2*prong_r - 1, bio_cy],  t1 = [max(OL - 2*prong_r - 10, sd_xy[0] + 12), bio_cy])
    [[p0l, p1l, 8.0, 3.0, bio_root_d*0.8, 0.12],
     [p0r, p1r, 8.0, 3.0, bio_root_d*0.8, 0.12],
     [ml, bl, 5.6, 2.4, bio_root_d*0.56, 0.1],
     [mr, br, 5.6, 2.4, bio_root_d*0.56, 0.1],
     [t0, t1, 6.0, 2.8, min(bio_mate_cl, bio_root_d*0.8), 0.1]];
function bio_pseg(p, a, b) = let(ab = b - a, t = max(0, min(1, (p - a)*ab / (ab*ab)))) norm(p - (a + t*ab));
// distance from p to a tapered root's edge (negative inside); r = [p0, p1, w0, w1, ...]
function bio_rdist(p, r) = let(ab = r[1] - r[0], t = max(0, min(1, (p - r[0])*ab / (ab*ab))))
    norm(p - (r[0] + t*ab)) - (r[2] + t*(r[3] - r[2]))/2;
function bio_collar_y() = [max(lid_screws[0][1], wall + tol) + 5.5, min(lid_screws[1][1], OW - wall - tol) - 5.5];
function bio_rib_clear(p, m) = !is_bio || mount_pos != "bottom" ? true :
    len([for (r = bio_roots()) if (bio_rdist([p[0], p[1]], r) < m) 1]) == 0
    && !(p[0] + m > OL - bio_collar_l && p[1] > bio_collar_y()[0] - m && p[1] < bio_collar_y()[1] + m);

module bio_halfdrop(p, w, d) translate([p[0], p[1], 0]) scale([w/2, w/2, d]) sphere(r = 1, $fn = 16);
module bio_collar() {
    cy = bio_collar_y();
    // depth profile across the case: [y, d]; shallow (buckle clearance) inside the slab
    prof = [[cy[0], 0.01], [cy[0] + 4, bio_root_d], [bio_cy - bio_mate_hw - 1.5, bio_root_d],
            [bio_cy - bio_mate_hw, bio_mate_cl], [bio_cy + bio_mate_hw, bio_mate_cl],
            [bio_cy + bio_mate_hw + 1.5, bio_root_d], [cy[1] - 4, bio_root_d], [cy[1], 0.01]];
    // flare: full depth at the front face, easing into the floor bio_collar_l behind it
    module sec(y, d) translate([0, y, 0]) rotate([90, 0, 0]) linear_extrude(0.01, center = true)
        polygon(concat([[OL, 0.5], [OL, -d]],
                       [for (k = [0:8]) let(t = k/8) [OL - 1.5 - t*(bio_collar_l - 1.5), -d*pow(1 - t, 1.7)]],
                       [[OL - bio_collar_l, 0.5]]));
    for (k = [0:len(prof) - 2]) hull() { sec(prof[k][0], prof[k][1]); sec(prof[k+1][0], prof[k+1][1]); }
}
module bio_root_ribs() {
    for (r = bio_roots()) hull() { bio_halfdrop(r[0], r[2], r[4]); bio_halfdrop(r[1], r[3], r[5]); }
}
// fillets along both faces of every finger (<= bio_mate_cl), and a flare behind each finger
module bio_finger_roots() {
    tot = mount_prongs*prong_t + (mount_prongs - 1)*prong_gap;
    x0 = OL - 2*prong_r + 0.3;
    for (i = [0:mount_prongs - 1]) let(y0 = bio_cy - tot/2 + i*(prong_t + prong_gap)) {
        for (s = [[y0, -1], [y0 + prong_t, 1]])
            translate([x0, s[0], 0]) rotate([90, 0, 90]) linear_extrude(OL - x0)
                difference() {
                    polygon([[0, eps], [s[1]*bio_fil_r, eps], [0, -bio_fil_r]]);
                    translate([s[1]*bio_fil_r, -bio_fil_r]) circle(r = bio_fil_r, $fn = 24);
                }
        // flare behind the finger, in its own slab (the buckle's prongs never enter it)
        translate([x0 + eps, y0 + prong_t, 0]) rotate([90, 0, 0]) linear_extrude(prong_t)
            difference() {
                polygon([[0, eps], [-bio_flare_r, eps], [0, -bio_flare_r]]);
                translate([-bio_flare_r, -bio_flare_r]) circle(r = bio_flare_r, $fn = 32);
            }
    }
}
module bio_gusset() {
    y0 = wall + blk_w + 0.75;  y1 = OW - wall - blk_w - 0.75;
    translate([0, y1, 0]) rotate([90, 0, 0]) linear_extrude(y1 - y0)
        polygon([[front_in + eps, floor_t - eps], [front_in - bio_gusset, floor_t - eps], [front_in + eps, floor_t + bio_gusset]]);
}
module bio_floor_structure() if (is_bio && mount_pos == "bottom") {
    difference() {
        intersection() {
            union() { bio_collar(); bio_root_ribs(); }
            translate([wall + tol, wall + tol, -bio_root_d - 1]) cube([OL - wall - tol, OW - 2*wall - 2*tol, bio_root_d + 1 + floor_t/2]);
        }
        // GoPro buckle: nothing of the roots below -bio_mate_cl inside its slab
        translate([0, bio_cy - bio_mate_hw, -bio_root_d - 2]) cube([OL + 1, 2*bio_mate_hw, bio_root_d + 2 - bio_mate_cl]);
    }
}

// =====================================================================
//  ROOTS on the back wall  (lid; back GoPro mount)
// =====================================================================
// The back mount's doubler pad (main scad: pad_w x bpad_z, mount_pad thick, 45 deg edges) sits
// on the grown back face x = -bio_g.  Four tapered roots leave the pad's top and bottom edges
// and run out at bio_broot_a from the Z axis: they stiffen the back wall in Z, the direction in
// which it bends across the print layers under the bolt moment (lid prints top down), and carry
// the load toward the lid top and the screw joint.  Each <= 45 deg from Z, so every flank faces
// at most ~25 deg downward in print.  They stay on the flat part of the back face and, inside
// the buckle's slab, below the pad face (the mating arm swings clear of the pad by 1.5 mm).
bio_broot_a = 24;
bio_broot_d = 2.0;                    // root height at the pad (< mount_pad)
function bio_back_roots() = let(
        cy = OW/2, yi = pad_w/2 - 3,
        zt = bpad_z[1] - 4, zb = bpad_z[0] + 4,
        ztop = H - bio_dt - 2.5, zbot = bio_db + 2.5,
        Lt = (ztop - zt)/cos(bio_broot_a), Lb = (zb - zbot)/cos(bio_broot_a),
        ut = [sin(bio_broot_a), cos(bio_broot_a)], ub = [sin(bio_broot_a), -cos(bio_broot_a)],
        m = [-1, 1])
    concat(
      [for (s = [-1, 1]) [[cy + s*yi, zt], [cy + s*(yi + Lt*ut[0]), zt + Lt*ut[1]], 7.0, 2.6, bio_broot_d, 0.1]],
      [for (s = [-1, 1]) [[cy + s*yi, zb], [cy + s*(yi + Lb*ub[0]), zb + Lb*ub[1]], 7.5, 2.6, bio_broot_d, 0.1]],
      // one branch on each lower root, leaving at 40 % and bending 16 deg further out
      [for (s = [-1, 1]) let(q = [cy + s*(yi + 0.4*Lb*ub[0]), zb + 0.4*Lb*ub[1]], a = bio_broot_a + 16)
          [q, [q[0] + s*0.5*Lb*sin(a), q[1] - 0.5*Lb*cos(a)], 4.8, 2.2, bio_broot_d*0.6, 0.1]]);
// [y, z] on the back face; half-ellipsoid toward -x (the inner half stays buried in the
// wall_t thick back wall: d <= bio_broot_d < wall_t - wall, so the cavity is untouched)
module bio_bdrop(q, w, d) translate([-bio_g, q[0], q[1]]) scale([d, w/2, w/2]) sphere(r = 1, $fn = 20);
module bio_back_structure() if (is_bio && mount_pos == "back") {
    for (rt = bio_back_roots()) hull() { bio_bdrop(rt[0], rt[2], rt[4]); bio_bdrop(rt[1], rt[3], rt[5]); }
}

// =====================================================================
//  USB-A opening in the lid top (usb_a_cutout = true; USB stick in the outer USB 3.0 port)
// =====================================================================
// Bigger than the classic 15 x 8.5 so that low-profile sticks with a wide head pass:
// Samsung FIT Plus head ~18.7 x 7.5, SanDisk Ultra Fit ~14.3 x 5.0 (makers' data, from memory:
// measure yours).  Rounded corners; a 0.8 mm 45 deg flare on the outer edge gives the
// fingertips an edge to pull on.  The lid top is the first layer (printed top down), so a raised
// drip hood is not printable without supports.
bio_usba = [11, 21];             // opening [x, y]
bio_usba_f = 0.8;                // outer-edge flare (45 deg)
module bio_usba_2d(grow = 0) let(c = [pcb_front + usb_up_cz, pmap(stack_bx[1], usb3_by)[0]])
    translate(c) offset(r = 2 + grow) square([bio_usba[0] - 4, bio_usba[1] - 4], center = true);
module bio_usba_cut() {
    translate([0, 0, ceil_z - 1]) linear_extrude(top_t + 2) bio_usba_2d();
    hull() {
        translate([0, 0, H - bio_usba_f]) linear_extrude(eps) bio_usba_2d();
        translate([0, 0, H - eps]) linear_extrude(1) bio_usba_2d(bio_usba_f + eps);
    }
}

// ---- checks / report ----
bio_strict = true;               // false: report the vent areas but do not stop (design iterations)
bio_areas = [bio_side_area(false), bio_side_area(true), bio_slot_area(false), bio_slot_area(true),
             bio_floor_area(), len(floor_vents) * vent_l * vent_w];
if (vpat != "slots")
    echo(str("BIO VENTS (", vpat, "): side open area L/R = ", bio_areas[0], " / ", bio_areas[1],
             " mm^2 (slots: ", bio_areas[2], " / ", bio_areas[3], "), floor ", bio_areas[4], " mm^2 (slots: ", bio_areas[5], ")"));
assert(!bio_strict || vpat == "slots" || !vents || (bio_areas[0] >= bio_areas[2] && bio_areas[1] >= bio_areas[3]),
       "bio vents: less side open area than the classic slots");
assert(!bio_strict || vpat == "slots" || !vents || bio_areas[4] >= bio_areas[5], "bio vents: less floor open area than the classic slots");
assert(!is_bio || bio_g <= 3, "bio shell grows more than 3 mm per side");
assert(!is_bio || sqrt(2)*wall_t - (sqrt(2) - 1)*bio_rb >= 2.0, "bio back corners leave < 2 mm of wall");
assert(!is_bio || bio_kb <= wall_t - 2.0, "bio bottom roll leaves < 2 mm of wall");
if (is_bio) echo(str("BIO SHELL: outer ", OL + bio_g, " x ", OW + 2*bio_g, " x ", H, " mm (+", bio_g,
                     " per side/back); lid top flat ", OL - bio_jt - (bio_kt - bio_g) , " x ", OW + 2*bio_g - 2*bio_kt,
                     "; back flat ", OW + 2*bio_g - 2*bio_rb, " x ", H - bio_dt - bio_db));
