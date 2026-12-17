/* Trellis Cam guided setup wizard (served at /setup).
 *
 * One step per screen: progress bar, Back / Skip / Next, plain-language help, and a check
 * result (OK / warning) per step. The JSON API lives in setup_wizard.py (/api/setup/*); the
 * existing /api/time, /api/preview.jpg and /live.mjpg are reused.
 * Features are detected from /api/setup/state (USB stick, auto-adjust modes, averaging, RAW,
 * autofocus), so the wizard works with and without them.
 * Plain ES5 (old iOS Safari / Android WebView), no external files: the phone is usually offline
 * while it is on the camera's hotspot.
 * All user-visible text is in T (one object, for translation).
 */
(function () {
  "use strict";

  /* ================================================================ strings */
  var T = {
    title: "Trellis Cam setup",
    hdr: "Cam setup",
    expert: "Expert mode",
    loading: "Loading…",
    stepOf: "Step {n} of {total}: {name}",
    back: "Back", next: "Next", skip: "Skip", saving: "Saving…", working: "Working…",
    skipConfirm: "Skip this step?\n\n{warn}\n\nYou can come back later with \"Re-run setup\".",
    skipped: "Skipped: {warn}",
    cannotReach: "Cannot reach the camera: {msg}",
    offline: "Lost connection to the camera. Is your phone still on the camera's Wi-Fi? Then try again.",
    testWorking: "Taking test photo (about {s} s: combining {n} shots)…",
    ok: "✓", warn: "⚠",
    names: { welcome: "Welcome & clock", experiment: "Experiment", storage: "Storage", framing: "Framing",
      focus: "Focus", lights: "Lights & dark-skip", colour: "Colour & exposure", quality: "Image quality",
      schedule: "Schedule", start: "Test & start" },
    skipWarn: {
      welcome: "If the camera clock is wrong, every photo gets a wrong time stamp.",
      experiment: "The camera keeps its current ID and no experiment name is recorded.",
      storage: "You have not checked whether the photos fit on the storage.",
      framing: "No tray outline is saved and the orientation is not checked.",
      focus: "Focus is not locked: photos may be blurred or change sharpness.",
      lights: "Dark-skip keeps its default thresholds, which may skip lit photos or keep dark ones.",
      colour: "Colour and exposure are not locked: they may drift between photos.",
      quality: "Noise reduction, RAW and JPEG quality stay as they are.",
      schedule: "The interval and active hours stay as they are.",
      start: "The experiment is not started."
    },
    /* step 1 */
    w_h: "Set up this camera",
    w_lead: "This takes about 5 minutes. Put the camera in its final place above the seedling tray, with the grow lights at their normal level. Each step checks something and tells you if it is OK (✓) or needs attention (⚠).",
    w_rerun: "This camera was set up before{when}. Your current settings are pre-filled; change only what you need.",
    w_clock_h: "Clock",
    w_clock_ok: "Camera clock agrees with this phone ({drift}).",
    w_clock_synced: "Camera clock is synchronised over the internet (NTP).",
    w_clock_set: "Camera clock was off by {drift} and has been set from this phone.",
    w_clock_bad: "Camera clock differs from this phone by {drift} and could not be set: {msg}",
    w_clock_ask: "Camera clock differs from this phone by {drift}. If this phone shows the right time, set the camera clock from it.",
    w_clock_ntp_diff: "Camera clock is synchronised over the internet (NTP) but differs from this phone by {drift}: check the phone's clock.",
    w_clock_btn: "Set camera clock from this phone",
    w_tz: "Camera time zone", w_tz_phone: "This phone",
    w_tz_diff: "The camera and this phone are in different time zones (UTC{a} vs UTC{b}). Folder dates use the camera's zone.",
    w_rtc: "Real-time clock",
    w_rtc_yes: "present ({battery})", w_rtc_no: "none: after a power cut the clock must be set again from a phone",
    w_now: "Camera time",
    w_pause_q: "Scheduled photos are switched ON. Pause them while you set up? (Recommended: photos taken during setup have changing settings.)",
    w_paused: "Scheduled photos paused for the setup. \"Start experiment\" switches them on again.",
    w_cam: "This camera",
    w_help: "Why the clock matters: the Pi has no internet on its own hotspot. Every file name and the day folders use the camera clock, so it must be right before the experiment starts.",
    /* step 2 */
    e_h: "Experiment",
    e_lead: "Name the camera and the experiment. No personal data is needed.",
    e_id: "Camera ID", e_id_h: "Goes into every file name and onto the printed label. Letters, digits, '-', '_' or '.', at most {max} characters. Example: trellis-cam-03",
    e_name: "Experiment name (optional)", e_name_h: "Example: Drought trial B, tray 2",
    e_notes: "Notes (optional)", e_notes_h: "Treatment, plant IDs, anything you will want to know later. Do not enter passwords.",
    e_op: "Operator initials (optional)", e_op_h: "Initials only, e.g. AB.",
    e_saved: "Saved: camera {id}.",
    e_report_only: "This camera's software keeps the experiment name in the setup report only.",
    /* step 3 */
    s_h: "Storage",
    s_lead: "Will all the photos of this experiment fit?",
    s_days: "Planned duration (days)", s_interval: "Photo every",
    s_usb: "USB stick", s_usb_none: "No USB stick detected yet: plug in any USB stick (exFAT recommended).", s_usb_label: "Stick", s_unnamed: "unnamed",
    s_usb_hint: "Plug in any USB stick - exFAT recommended (FAT32, NTFS and ext4 work too), no label and no formatting needed; files already on it are left alone. Photos go to it from the next shot. With several sticks the one with the most free space is used, and the next one takes over when it is full, removed or ejected. Photos saved to the SD card meanwhile are moved to a stick automatically.",
    s_alert_h: "Storage alert", s_free: "Free space", s_size: "Size",
    s_sd: "SD card (inside the camera)",
    s_fits: "Fits: {left} of space for a {plan}-day experiment ({need} needed, {have} usable).",
    s_nofit: "WILL NOT FIT: space for only {left}, but the experiment is planned for {plan} days ({need} needed, {have} usable).",
    s_nofit_fix: "Fix: use a bigger USB stick, a longer interval, turn RAW off or save RAW less often (step 8), or plan to swap the stick halfway.",
    s_unknown: "Free space unknown.",
    s_per_day: "{mb} per day ({photos} photos/day{raw})",
    s_raw_share: ", of which RAW {mb}",
    s_without_raw: "Without RAW it would last {left}.",
    s_fallback: "If the USB stick is missing, full or pulled out, the camera {fb}. A missing stick is shown as a warning on the camera page.",
    s_fb_sd: "saves to the SD card instead (with a reserve kept free for the system)",
    s_fb_skip: "does NOT save photos until a stick is back (fallback: skip)",
    s_no_usb_feature: "This camera's software saves to the SD card only.",
    s_usb_disabled: "USB-stick storage is not switched on for this camera: photos go to the SD card.",
    s_help: "The estimate is an upper bound: it assumes every photo in the active hours is kept (no dark skips). RAW (DNG) files are about 24 MB each, JPEGs about 3-5 MB.",
    min: "min", hours: "h",
    /* step 4 */
    f_h: "Framing",
    f_lead: "Point the camera straight down at the tray. Drag the 4 yellow corners onto the corners of the tray.",
    f_live_off: "Live view starting…", f_live_err: "Live view unavailable: showing snapshots.",
    f_height: "Suggested height for this camera ({cam}): {h} from lens to tray.",
    f_height_all: "Typical height: Camera Module 3 Wide 30-40 cm, standard Camera Module 3 55-60 cm, HQ Camera 1-2 m (8 mm lens at 0.75-1.15 m, 12 mm at 1.1-1.7 m, 16 mm at 1.45-2 m). Anything from 0.35 to 2 m works.",
    f_dist: "Camera height (lens to soil, cm)", f_dist_h: "Optional. Measure from the front of the lens to the soil surface. Used on the desktop for plant heights and to suggest calibration target sizes.",
    f_lens: "Lens focal length (mm)", f_lens_h: "HQ Camera only: the number on the lens (for a zoom, the setting you use).",
    f_optics: "At {h} cm: the picture covers about {fw} × {fh} cm, {mmpx} mm per pixel; a 1 cm seedling is ~{px} px across, the tray fills ~{fill}% of the width.",
    f_optics_targets: "Calibration targets for this height: {cb} checkerboard, {sb} scale bar.",
    f_upside: "Is the picture upside down?", f_rotate: "Turn picture 180°",
    f_rotated: "Picture turned (flips {state}).",
    f_level_ok: "Looks level: the tray outline is nearly rectangular.",
    f_reset: "Reset outline",
    f_saved: "Tray outline saved.",
    f_saved_report: "Tray outline recorded in the setup report (this software version has no tray_roi setting).",
    f_help: "The outline is saved as tray_roi for later analysis on the desktop. If the outline is a trapezoid (one edge much longer than the opposite one), the camera is tilted: the longer edge is closer to the lens. Check the whole tray stays in the frame, also when the plants grow.",
    /* step 5 */
    fo_h: "Focus",
    fo_lead_af: "Autofocus once with the plants in the picture, then the focus is locked for the whole experiment.",
    fo_lead_hq: "The HQ camera has a manual focus ring. Turn it slowly while watching the sharpness meter; stop at the peak, then tighten the ring's lock screw. At 1-2 m the peak is near the ∞ end of the ring and broad: set the aperture to about f/4-f/5.6 first (a 15 cm plant then stays sharp), then find the middle of the peak.",
    fo_af: "Autofocus & lock", fo_af_done: "Focus locked at {cm} (lens position {lp}).", fo_af_fail: "Autofocus did not report success: check with the meter.",
    fo_meter: "Sharpness meter", fo_meter_start: "Start meter", fo_meter_stop: "Stop meter",
    fo_peak: "peak", fo_measuring: "Measuring…", fo_at_peak: "At the peak: sharpest so far.", fo_below_peak: "Below the peak ({pct}% of the best so far).",
    fo_nudge: "Fine tune (locks focus)", fo_closer: "Closer +0.1", fo_further: "Further −0.1",
    fo_hq_ok: "Sharpness at the peak.", fo_hq_lock: "Now tighten the focus ring's lock screw without turning the ring.",
    fo_help: "The meter measures the contrast in the centre of the full-resolution picture. Higher = sharper; compare only for the same scene and light. Put a plant in the centre.",
    /* step 6 */
    l_h: "Lights & dark-skip",
    l_lead: "The camera skips photos while the grow lights are off. Measure the light once ON and once OFF; the wizard sets the thresholds between them.",
    l_on: "1. Measure with lights ON", l_off: "2. Switch the lights OFF, then measure",
    l_off_skip: "I can't switch them off now",
    l_reading: "Brightness {b} of 255{lux}",
    l_lux: ", {lux} lux",
    l_then_on: "Done. You can switch the lights back ON.",
    l_thr: "Dark-skip thresholds: brightness below {b} or light below {l} lux counts as dark.",
    l_sched: "The lights are on a timer (optional)", l_from: "Lights on at", l_until: "Lights off at",
    l_sched_h: "Photos are then only taken between these times (active hours). Dark-skip still catches a late or early light change.",
    l_help: "Brightness is the mean of the picture (0 = black, 255 = white); lux is the camera's own light estimate. A photo counts as dark if EITHER value is below its threshold.",
    /* step 7 */
    c_h: "Colour & exposure",
    c_lead: "With the lights at their normal level, tap the button once. The camera measures colour (white balance) and exposure and locks them, so every photo of the experiment matches.",
    c_card: "Optional: hold a grey or white card flat under the camera, at plant height, while you tap.",
    c_card_chk: "I am holding a grey/white card under the camera",
    c_btn: "Set colour & lock",
    c_done: "Locked: exposure {us} µs, gain {gain}, colour gains {gains}.",
    c_unsettled: "The camera was still adjusting (flickering or changing light?). Make sure the light is steady and tap again.",
    c_clip_ok: "No clipping: highlights and shadows keep detail.",
    c_card_used: "Colour set from the grey/white card.",
    c_mode: "When the light changes during the experiment",
    c_locked: "Locked (recommended)", c_locked_d: "Settings never change. Best for comparing photos under grow lights.",
    c_daily: "Daily", c_daily_d: "Re-measure once a day after lights-on, then lock. For daylight or mixed light.",
    c_ref: "Reference card (advanced)", c_ref_d: "Keeps a permanent grey card in the picture neutral. Needs the card area set in Expert mode.",
    c_mode_na: "This software version always uses Locked.",
    c_help: "RAW files keep the unprocessed sensor data, so colour can still be corrected later on the desktop.",
    /* step 8 */
    q_h: "Image quality",
    q_avg: "Noise reduction (average frames per photo)",
    q_avg_1: "Off", q_avg_2: "2 frames", q_avg_4: "4 frames (recommended on the Pi 5)", q_avg_8: "8 frames",
    q_avg_h: "Averaging N frames lowers noise by √N (4 frames = half the noise). Each photo then takes about N frame times (~0.1 s each) and plants must be still. Needs locked exposure (step 7).",
    q_raw: "Save RAW (DNG) with every photo (recommended)",
    q_raw_h: "Unprocessed sensor data for later correction: about {mb} MB per photo.",
    q_raw_na: "RAW needs a board with at least 1 GB RAM.",
    q_jpeg: "JPEG quality",
    q_jpeg_h: "93 is the default. Higher = bigger files, rarely visibly better.",
    q_impact: "Storage: {per_day}/day, {total} for {days} days on the {medium}.",
    /* step 9 */
    sc_h: "Schedule",
    sc_interval: "Take a photo every",
    sc_hours: "Only between these times", sc_from: "From", sc_until: "Until",
    sc_start: "Start", sc_now: "Start now (after the test photo)", sc_at: "Start at a set time", sc_at_l: "Start time",
    sc_end: "Planned end: {end} ({days} days).",
    sc_summary: "About {photos} photos ({per_day} per day), {total} in total.",
    sc_help: "Photos are taken on the clock (e.g. every 10 min: hh:00, hh:10, …). Dark-skipped slots are not saved.",
    /* step 10 */
    t_h: "Test & start",
    t_lead: "Take one test photo and check it. Then start the experiment.",
    t_btn: "Take test photo",
    t_meta: { exp: "Exposure", gain: "Gain", focus: "Focus (lens)", fom: "Focus score", bright: "Brightness", medium: "Saved on", raw: "RAW saved", gains: "Colour gains" },
    t_all_ok: "Everything OK.", t_some_warn: "Some checks need attention (see the list). You can still start.",
    t_start: "Start experiment", t_start_at: "Start experiment at {when}",
    t_need_test: "Take a test photo first.",
    t_no_test: "No test photo was taken. Start the experiment anyway?",
    t_started: "Experiment started",
    t_started_at: "Experiment set to start at {when}",
    t_done_lead: "Scheduled photos are running. You can close this page; the camera keeps working without a phone.",
    t_report: "Setup report saved: {paths}",
    t_export: "Export settings (to copy them to another camera)",
    t_label_h: "Print a label",
    t_label: "On the lab PC: add this camera to the label CSV and run the generator (see hardware/label/README.md):",
    t_usb_h: "Swapping the USB stick safely",
    t_usb_api: "On the camera page tap Eject USB stick, wait for \"Safe to remove\", pull the stick and insert the new one (any USB stick, exFAT recommended). Photos go to another stick or the SD card meanwhile and are moved to the new stick automatically.",
    t_usb_noapi: "Pause the schedule (camera page), wait 1 minute, then shut the camera down before pulling the stick.",
    t_rerun: "Re-run setup", t_open: "Open camera page",
    yes: "yes", no: "no", none: "—", usbName: "USB stick", sdName: "SD card",
    /* picture-quality checks (focus_tools.py / image_checks.py via /api/quality/*) */
    q_st: { ok: "Good", warn: "Look at this", bad: "Fix this", dark: "Too dark \u2014 turn lights on", not_checked: "Not checked" },
    q_dark: "Too dark to check \u2014 turn the grow lights on first.",
    fo_sw_dark: "Too dark to set the focus \u2014 turn the grow lights on, then run it again. Nothing was changed.",
    fo_sw_nodetail: "Focus not changed.",
    q_busy: "The camera is busy with another check. Try again in a few seconds.",
    q_failed: "This check could not run: {msg}",
    q_na: "This camera's software has no picture checks yet.",
    /* step 4 */
    fq_h: "Picture check",
    fq_lead: "Checks sharpness across the tray, light evenness and bright reflections (about 5 s).",
    fq_btn: "Check picture", fq_again: "Check again", fq_working: "Checking the picture…",
    fq_show: "Show on the picture", fq_sharp: "Sharpness", fq_light: "Light", fq_off: "Off",
    fq_sharp_t: "Sharpness across the tray", fq_even_t: "Light evenness", fq_glare_t: "Reflections",
    fq_legend_sharp: "Each square: sharpness compared with the sharpest part (green good, amber soft, red very soft, grey too little detail to judge).",
    fq_legend_light: "Each square: light compared with the brightest part. Dashed boxes: bright reflections.",
    /* step 5 */
    fo_lead_sweep: "Focus for the whole tray: the camera tries focus positions from far to near (about 10-20) and picks the one where every part of the tray is sharpest, leaving room for the plants to grow. The grow lights must be on.",
    fo_plant: "How tall will the plants get? (cm)",
    fo_plant_h: "The tallest you expect during this experiment. The focus is set so the soil and the leaves at this height are both sharp.",
    fo_sweep: "Focus for the whole tray",
    fo_sweeping: "Testing focus positions from far to near… about 15 s",
    fo_set: "Focus set", fo_set_v: "{cm} from the lens (focus position {lp})",
    fo_depth: "Sharp from {from} up to {to} above the soil.",
    fo_depth_soil: "Sharp from the soil up to {to} above it.",
    fo_curve_t: "Sharpness of the softest part at each focus position",
    fo_curve_x: "focus position: far ← → near", fo_curve_chosen: "chosen",
    fo_curve_rows: "The numbers", fo_curve_lp: "Focus position", fo_curve_s: "Softest part",
    fo_quick_h: "Quick alternative", fo_quick_d: "Autofocus on the middle of the picture only, then lock.",
    fo_zones_h: "Sharpness across the tray",
    fo_peak: "Focus peaking", fo_peak_d: "Sharp edges turn green on the picture.",
    fo_haze: "The picture looks hazy everywhere",
    fo_hq_h: "Focus by hand",
    fo_hq_steps: "1. Loosen the focus ring's lock screw. 2. Turn the ring slowly; watch the squares below turn green and the peaking edges light up. 3. Stop where most squares are green (the corners count too). 4. Tighten the lock screw without turning the ring.",
    fo_hq_live: "Live sharpness (updates every 2 s)", fo_hq_start: "Start live sharpness", fo_hq_stop: "Stop live sharpness",
    fo_more: "Centre sharpness meter",
    fo_plant_notes: "From your notes: {cm} cm.",
    /* step 6 */
    lf_h: "Grow-light flicker",
    lf_lead: "Some LED drivers flicker too fast to see but cause dark bands or brightness jumps in photos.",
    lf_btn: "Check grow lights for flicker", lf_working: "Checking for flicker… about 2 s",
    lf_use: "Use flicker-safe exposure ({ms} ms)",
    lf_used: "Exposure set to {ms} ms (flicker-safe). Step 7 keeps it when it locks the colour.",
    lf_brighter: "At this exposure the picture is about {pct}% brighter: check for washed-out areas after step 7.",
    lf_darker: "At this exposure the picture is about {pct}% darker (the gain is at its limit): add light if it looks grainy.",
    /* step 7 */
    c_flicker_keep: "Keeps the flicker-safe exposure of {ms} ms from step 6.",
    c_flicker_dark: "The flicker-safe exposure makes the picture about {pct}% darker (the gain is at its limit). Add light, or go back to step 6 and check again.",
    /* step 8 */
    qn_h: "Grain (noise)", qn_working: "Measuring the grain…",
    qn_pre: "Noise reduction set to the recommended {n}.",
    qn_mem: "This board's memory limits noise reduction to {n} frames.",
    qv_h: "Camera shake", qv_lead: "Averaging only works if the camera is perfectly still (fans, pumps, doors).",
    qv_btn: "Check for camera shake", qv_working: "Hold still — checking for camera shake, 2 s",
    /* step 10 */
    rc_h: "Picture quality report",
    rc_all: "All good", rc_n: "{n} things to look at", rc_1: "1 thing to look at", rc_unchecked: "{n} not checked",
    rc_fix: "Fix", rc_run: "Run", rc_never_block: "You can start anyway: nothing here blocks the experiment.",
    rc_back: "Back to the report card",
    rc_names: { focus: "Focus", tilt: "Tilt", haze: "Haze", exposure: "Exposure", glare: "Reflections",
      evenness: "Light evenness", flicker: "Flicker", vibration: "Camera shake", noise: "Grain & averaging" },
    rc_take_test: "Take the test photo below.",
    rc_focus_af: "Focus locked with autofocus (middle of the picture only).",
    rc_focus_af_a: "For the whole tray: run \"Focus for the whole tray\" in step 5.",
    rc_focus_worst: "Softest part {pct}% of its best."
  };

  function t(key, vars) {
    var s = key.indexOf(".") > 0 ? key.split(".").reduce(function (o, k) { return o ? o[k] : undefined; }, T) : T[key];
    if (s == null) { s = key; }
    return String(s).replace(/\{(\w+)\}/g, function (m, k) { return vars && vars[k] != null ? vars[k] : m; });
  }

  /* ================================================================ helpers */
  var BLANK = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";
  var STEP_IDS = ["welcome", "experiment", "storage", "framing", "focus", "lights", "colour", "quality", "schedule", "start"];
  var S = {
    i: 0, st: null, feat: {}, cfg: {}, results: {}, busy: false, rerun: false,
    exp: { camera_id: "", name: "", notes: "", operator: "", planned_days: 21 },
    interval: 600, activeHours: null, lightsOn: null, lightsOff: null,
    on: null, off: null, thr: null, roi: null, rotate: false,
    meter: { on: false, peak: 0, cur: null, n: 0, timer: null }, focusLocked: false,
    colour: null, mode: "locked", card: false,
    quality: { frames: 4, raw: true, jpeg: 93 },
    start: "now", startAt: "", test: null, live: false, liveMode: "mjpeg", pausedBySetup: false,
    clock: null,
    /* picture-quality results by check: zones, sweep, glare, evenness, flicker, vibration, noise */
    q: {}, qLayer: "sharp", plantCm: null, flickerUs: null, peak: { on: false, timer: null },
    hqLive: { on: false, timer: null }, fromCard: false, autoChecked: false
  };

  function $(id) { return document.getElementById(id); }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function api(path, method, body) {
    var opts = { method: method || "GET", cache: "no-store", headers: {} };
    if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    return fetch(path, opts).catch(function () { throw new Error(T.offline); }).then(function (r) {
      return r.text().then(function (txt) {
        var j = null; try { j = txt ? JSON.parse(txt) : null; } catch (e) { j = null; }
        if (!r.ok || (j && j.ok === false)) { throw new Error((j && (j.error || j.reason)) || ("HTTP " + r.status)); }
        return j;
      });
    });
  }
  function fmtMb(mb) {
    if (mb == null || isNaN(mb)) { return T.none; }
    mb = Number(mb);
    return mb >= 1024 ? (mb / 1024).toFixed(1) + " GB" : Math.round(mb) + " MB";
  }
  function fmtInterval(sec) {
    sec = Number(sec) || 0;
    if (sec < 60) { return sec + " s"; }
    if (sec < 3600) { return Math.round(sec / 60) + " " + T.min; }
    return (sec / 3600).toFixed(1).replace(/\.0$/, "") + " " + T.hours;
  }
  function fmtCm(lp) { lp = Number(lp); return lp > 0 ? Math.round(100 / lp) + " cm" : "∞"; }
  /* Same rule everywhere (capture.fmt_left, alerts.js, the camera page): under 1 h "less than 1 h",
     under 2 days "about N h", else "about N days". */
  function fmtLeft(days) {
    if (days == null || isNaN(days)) { return T.none; }
    var h = Number(days) * 24;
    return h < 1 ? "less than 1 h" : days < 2 ? "about " + Math.round(h) + " h" : "about " + Math.floor(days) + " days";
  }
  function num(v, d) { return v == null || isNaN(v) ? T.none : Number(v).toFixed(d == null ? 0 : d); }
  /* A decorative icon from the sprite (static/icons.svg, tools/make_cam_icons.py). */
  var ICONS = "/static/icons.svg?v=" + encodeURIComponent(document.body.getAttribute("data-v") || "");   /* versioned: cached */
  function ic(n) { return "<svg class='ic' aria-hidden='true' focusable='false'><use href='" + ICONS + "#i-" + n + "'/></svg>"; }
  var STEP_ICONS = { welcome: "camera", experiment: "plant", storage: "usb", framing: "frame", focus: "focus", lights: "sun",
                     colour: "chart", quality: "image", schedule: "calendar", start: "play" };
  /* The step's icon before its heading; again whenever a step redraws itself (storage plan, ...). */
  function stepIcon() {
    var h2 = $("step").querySelector("h2"), n = STEP_ICONS[STEP_IDS[S.i]];
    if (h2 && n && !h2.querySelector(".ic")) { h2.insertAdjacentHTML("afterbegin", ic(n)); }
  }
  if (window.MutationObserver) { new MutationObserver(stepIcon).observe($("step"), { childList: true }); }
  function notice(msg, kind) {
    var box = $("notices");
    if (!msg) { box.innerHTML = ""; return; }
    box.innerHTML = "<div class='notice " + (kind || "ok") + "'>" + ic(kind === "warn" || kind === "err" ? "alert" : "shield") + esc(msg) + "</div>";
  }
  function setCheck(kind, text) {
    var c = $("check");
    c.className = "check" + (kind ? " " + kind : "");
    c.textContent = kind ? ((kind === "ok" ? T.ok + " " : kind === "warn" ? T.warn + " " : "") + text) : "";
    S.check = kind ? { kind: kind, text: text } : null;
  }
  function radio(name, value, title, desc, checked, disabled) {
    return "<label class='radio" + (checked ? " on" : "") + (disabled ? " disabled" : "") + "'><input type='radio' name='" + name + "' value='" + esc(value) + "'" +
      (checked ? " checked" : "") + (disabled ? " disabled" : "") + "><span><span class='t'>" + esc(title) + "</span>" +
      (desc ? "<br><span class='d'>" + esc(desc) + "</span>" : "") + "</span></label>";
  }
  function radioVal(name) {
    var r = document.querySelector("input[name='" + name + "']:checked");
    return r ? r.value : null;
  }
  function bindRadios(name, fn) {
    Array.prototype.forEach.call(document.querySelectorAll("input[name='" + name + "']"), function (r) {
      r.addEventListener("change", function () {
        Array.prototype.forEach.call(document.querySelectorAll("input[name='" + name + "']"), function (o) {
          o.parentNode.classList.toggle("on", o.checked); });
        if (fn) { fn(r.value); }
      });
    });
  }
  function help(text) { return "<details class='help'><summary>More help</summary><p>" + esc(text) + "</p></details>"; }
  function intervalOptions(cur) {
    var opts = [60, 120, 300, 600, 900, 1800, 3600];
    if (opts.indexOf(Number(cur)) < 0) { opts.push(Number(cur)); opts.sort(function (a, b) { return a - b; }); }
    return opts.map(function (s) { return "<option value='" + s + "'" + (Number(cur) === s ? " selected" : "") + ">" + fmtInterval(s) + "</option>"; }).join("");
  }
  function histSvg(hist, hi, lo) {
    if (!hist || !hist.length) { return ""; }
    var n = hist.length, max = 0, i, out = [];
    for (i = 0; i < n; i++) { max = Math.max(max, Number(hist[i]) || 0); }
    if (!max) { return ""; }
    for (i = 0; i < n; i++) {
      var v = Math.sqrt((Number(hist[i]) || 0) / max) * 60;
      var clip = (i === n - 1 && hi > 1.0) || (i === 0 && lo > 5.0);
      out.push("<rect" + (clip ? " class='clip'" : "") + " x='" + (i * 256 / n).toFixed(1) + "' y='" + (60 - v).toFixed(1) +
        "' width='" + (256 / n - 0.6).toFixed(2) + "' height='" + Math.max(v, 0.5).toFixed(1) + "'/>");
    }
    return "<svg class='hist' viewBox='0 0 256 60' preserveAspectRatio='none' role='img' aria-label='Brightness histogram'>" + out.join("") + "</svg>";
  }
  function localIso(d) {   /* yyyy-mm-ddThh:mm for <input type=datetime-local> */
    function p(n) { return (n < 10 ? "0" : "") + n; }
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) + "T" + p(d.getHours()) + ":" + p(d.getMinutes());
  }
  function phoneOffset() {
    var m = -new Date().getTimezoneOffset(), s = m >= 0 ? "+" : "-"; m = Math.abs(m);
    return s + (m / 60 < 10 ? "0" : "") + Math.floor(m / 60) + ":" + (m % 60 < 10 ? "0" : "") + (m % 60);
  }

  /* ================================================================ live view (framing) */
  function liveStart(img, msg) {
    S.live = true;
    img.onerror = function () {
      if (!S.live) { return; }
      if (S.liveMode === "mjpeg") { S.liveMode = "snapshot"; if (msg) { msg.textContent = T.f_live_err; } }
      setTimeout(function () { snap(img); }, 800);
    };
    img.onload = function () {
      if (msg) { msg.style.display = "none"; }
      if (S.live && S.liveMode === "snapshot") { setTimeout(function () { snap(img); }, 400); }
    };
    if (S.liveMode === "mjpeg") { img.src = "/live.mjpg?t=" + Date.now(); } else { snap(img); }
  }
  function snap(img) {
    if (!S.live || !img.isConnected) { return; }
    img.src = "/api/preview.jpg?w=640&t=" + Date.now();   /* small: fast on the Pi */
  }
  function liveStop() {
    S.live = false;
    var img = $("fimg");
    if (img) { img.onload = img.onerror = null; img.src = BLANK; }   /* closes the MJPEG stream */
  }
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) { liveStop(); meterStop(); peakStop(); hqLiveStop(); }
    else if ((STEP_IDS[S.i] === "framing" || STEP_IDS[S.i] === "focus") && $("fimg")) { liveStart($("fimg"), $("fmsg")); }
  });
  window.addEventListener("pagehide", function () { liveStop(); meterStop(); peakStop(); hqLiveStop(); });

  /* ================================================================ picture-quality checks (/api/quality/*) */
  /* Which checks this build serves (setup_wizard.detect_features -> quality_api). */
  function hasQ(name) { return (S.feat.quality_api || []).indexOf("/api/quality/" + name) >= 0; }
  /* A check result, or {status:"error", message} instead of throwing (409 = another check runs). */
  /* One check at a time: the focus sweep and the burst checks queue on the camera, so the other
     check buttons are disabled while one runs (the live-sharpness stop button stays usable). */
  var Q_BUTTONS = ["fq-btn", "fo-sweep", "fo-af", "fo-m", "fo-p", "lf-btn", "lf-use", "qv-btn", "c-btn", "t-btn"];
  function qBusy(delta) {
    S.qRunning = Math.max(0, (S.qRunning || 0) + delta);
    var off = S.qRunning > 0;
    Q_BUTTONS.forEach(function (id) { var b = $(id); if (b) { b.disabled = off; } });
    Array.prototype.forEach.call(document.querySelectorAll("#rc [data-run]"), function (b) { b.disabled = off; });
  }
  function qcall(name, method, body) {
    var key = name.split("?")[0];
    qBusy(1);
    return api("/api/quality/" + name, method, body).then(function (r) { S.q[key] = r; r.at = Date.now(); qBusy(-1); return r; },
      function (e) {
        qBusy(-1);
        var busy = /busy/i.test(e.message || "");
        return { status: "error", message: busy ? T.q_busy : t("q_failed", { msg: e.message }), error: e.message };
      });
  }
  /* Relative sharpness (0-1) of the softest zone that has enough detail to judge, or null. */
  function softest(z) {
    if (!z || !z.rel) { return null; }
    var rel = grid2(z.rel), inf = grid2(z.informative || []), lo = null;
    rel.forEach(function (row, i) { row.forEach(function (v, j) {
      if (inf.length && inf[i] && inf[i][j] === false) { return; }
      lo = lo == null ? v : Math.min(lo, v); }); });
    return lo;
  }
  /* "dark" (lights off: the check refused to judge) is its own grey state, never ok/warn/bad. */
  function stKind(s) { return s === "ok" ? "ok" : s === "bad" ? "bad" : s === "warn" ? "warn" : s === "dark" ? "dark" : "na"; }
  /* One result line: dot + status word (never colour alone) + title + message + action. */
  function qRow(title, r, extra) {
    if (!r) { return ""; }
    var k = r.status === "error" ? "warn" : stKind(r.status);
    var word = r.status === "error" ? T.q_st.warn : T.q_st[r.status] || T.q_st.not_checked;
    var act = r.action && r.status !== "ok" && !/^nothing to do/i.test(r.action) ? "<span class='qact'>" + esc(r.action) + "</span>" : "";
    return "<li class='qrow'><span class='qdot " + k + "' aria-hidden='true'></span><span class='qtx'><b>" + esc(title) +
      "</b> <span class='qword " + k + "'>" + esc(word) + "</span><br>" + esc(r.message || "") + (act ? "<br>" + act : "") + (extra || "") + "</span></li>";
  }
  function busyHtml(text) { return "<p class='qwork' role='status'><span class='spin' aria-hidden='true'></span>" + esc(text) + "</p>"; }
  function grid2(v) {   /* [[..],[..]] or a flat n*n list -> rows */
    if (!v || !v.length) { return []; }
    if (Object.prototype.toString.call(v[0]) === "[object Array]") { return v; }
    var n = Math.round(Math.sqrt(v.length)), out = [], i;
    for (i = 0; i < n; i++) { out.push(v.slice(i * n, i * n + n)); }
    return out;
  }
  /* Sharpness / light squares and reflection boxes over the preview (fractions of the frame). */
  function overlayHtml(layer) {
    var html = "", z = S.q.zones, ev = S.q.evenness, gl = S.q.glare;
    if (layer === "sharp" && z && z.rel) {
      var rel = grid2(z.rel), inf = grid2(z.informative || []), n = rel.length;
      rel.forEach(function (row, i) {
        row.forEach(function (v, j) {
          var na = inf.length && inf[i] && inf[i][j] === false;
          var k = na ? "na" : v >= 0.6 ? "ok" : v >= 0.35 ? "warn" : "bad";
          html += "<div class='qcell " + k + "' style='left:" + (j * 100 / n) + "%;top:" + (i * 100 / n) + "%;width:" + (100 / n) + "%;height:" + (100 / n) + "%'>" +
            (na ? "–" : Math.round(v * 100) + "%") + "</div>";
        });
      });
    } else if (layer === "light" && ev && ev.zones) {
      var ez = grid2(ev.zones), m = ez.length;
      ez.forEach(function (row, i) {
        row.forEach(function (v, j) {
          var k = v >= 0.8 ? "ok" : v >= 0.6 ? "warn" : "bad";
          html += "<div class='qcell lt " + k + "' style='left:" + (j * 100 / m) + "%;top:" + (i * 100 / m) + "%;width:" + (100 / m) + "%;height:" + (100 / m) + "%'>" + Math.round(v * 100) + "%</div>";
        });
      });
    }
    if (layer !== "off" && gl && gl.blobs) {
      gl.blobs.forEach(function (b) {
        html += "<div class='qbox' style='left:" + (b.x * 100) + "%;top:" + (b.y * 100) + "%;width:" + Math.max(2, b.w * 100) + "%;height:" + Math.max(2, b.h * 100) + "%'></div>";
      });
    }
    return html;
  }
  function overlayLabel(layer) {
    var z = S.q.zones;
    if (layer === "sharp" && z && z.rel) {
      var lo = softest(z);
      return T.fq_sharp_t + ": " + (z.message || "") + (lo != null ? " (softest square " + Math.round(lo * 100) + "%)" : "");
    }
    if (layer === "light" && S.q.evenness) { return T.fq_even_t + ": " + (S.q.evenness.message || ""); }
    return "";
  }
  function drawOverlay() {
    var ov = $("qov"); if (!ov) { return; }
    ov.innerHTML = overlayHtml(S.qLayer);
    var lab = overlayLabel(S.qLayer);
    ov.setAttribute("aria-label", lab); ov.setAttribute("role", lab ? "img" : "presentation");
    if ($("qlegend")) { $("qlegend").textContent = S.qLayer === "sharp" ? T.fq_legend_sharp : S.qLayer === "light" ? T.fq_legend_light : ""; }
    Array.prototype.forEach.call(document.querySelectorAll(".seg button[data-layer]"), function (b) {
      b.setAttribute("aria-pressed", b.getAttribute("data-layer") === S.qLayer ? "true" : "false"); });
  }
  function layerButtons() {
    return "<div class='seg' role='group' aria-label='" + esc(T.fq_show) + "'><span class='small muted'>" + esc(T.fq_show) + "</span>" +
      [["sharp", T.fq_sharp], ["light", T.fq_light], ["off", T.fq_off]].map(function (x) {
        return "<button type='button' class='btn small' data-layer='" + x[0] + "' aria-pressed='false'>" + esc(x[1]) + "</button>"; }).join("") + "</div>";
  }
  function bindLayers() {
    Array.prototype.forEach.call(document.querySelectorAll(".seg button[data-layer]"), function (b) {
      b.addEventListener("click", function () { S.qLayer = b.getAttribute("data-layer"); drawOverlay(); }); });
    drawOverlay();
  }
  /* The live preview with the quality overlay and the focus-peaking layer (framing and focus steps). */
  function frameHtml(withCorners) {
    var aspect = S.aspect || 16 / 9;
    return "<div class='frame' id='fw' style='padding-top:" + (100 / aspect).toFixed(3) + "%'><img id='fimg' alt='Live view from the camera'>" +
      "<img id='fpeak' class='fpeak' alt='' hidden>" + "<div class='qov' id='qov'></div>" + (withCorners || "") +
      "<div class='msg' id='fmsg'>" + esc(T.f_live_off) + "</div></div>";
  }
  /* Focus peaking: poll the overlay PNG about once a second while switched on. */
  function peakStart() {
    var img = $("fpeak"); if (!img) { return; }
    S.peak.on = true; img.hidden = false;
    img.onload = img.onerror = function () { clearTimeout(S.peak.timer); if (S.peak.on) { S.peak.timer = setTimeout(peakTick, 1000); } };
    peakTick();
    syncPeakBtn();
  }
  function peakTick() {
    var img = $("fpeak");
    if (!S.peak.on || !img || !img.isConnected) { S.peak.on = false; return; }
    img.src = "/api/quality/peaking.png?w=640&t=" + Date.now();
  }
  function peakStop() {
    S.peak.on = false; clearTimeout(S.peak.timer);
    var img = $("fpeak"); if (img) { img.onload = img.onerror = null; img.hidden = true; img.removeAttribute("src"); }
    syncPeakBtn();
  }
  function syncPeakBtn() { var b = $("fo-peak-btn"); if (b) { b.setAttribute("aria-checked", S.peak.on ? "true" : "false"); } }
  function peakSwitch() {
    if (!hasQ("peaking.png")) { return ""; }
    return "<div class='sw-row'><span class='sw-txt'><b>" + esc(T.fo_peak) + "</b><span>" + esc(T.fo_peak_d) + "</span></span>" +
      "<button type='button' class='sw' role='switch' id='fo-peak-btn' aria-checked='false' aria-label='" + esc(T.fo_peak) + "'></button></div>";
  }
  function bindPeak() { if ($("fo-peak-btn")) { $("fo-peak-btn").addEventListener("click", function () { if (S.peak.on) { peakStop(); } else { peakStart(); } }); } }

  /* Step 4's picture check: zones (sharpness/tilt/haze) + glare/evenness (one grab via /quick). */
  function runPictureCheck() {
    var box = $("fq-res"), btn = $("fq-btn");
    if (!box) { return Promise.resolve(); }
    if (btn) { btn.disabled = true; }
    box.innerHTML = busyHtml(T.fq_working);
    var jobs = [];
    if (hasQ("zones")) { jobs.push(qcall("zones?grid=3")); }
    var light = hasQ("quick") ? qcall("quick").then(function (r) {
      if (r.checks) { ["glare", "evenness", "noise"].forEach(function (k) { if (r.checks[k]) { S.q[k] = r.checks[k]; S.q[k].at = Date.now(); } }); }
      return r;
    }) : (hasQ("evenness") ? qcall("evenness") : Promise.resolve(null)).then(function () { return hasQ("glare") ? qcall("glare") : null; });
    jobs.push(light);
    return Promise.all(jobs).then(function (res) {
      runPictureCheckShow(res.filter(function (r) { return r && r.status === "error"; })[0]);
    }).then(function () { if ($("fq-btn")) { $("fq-btn").disabled = false; $("fq-btn").textContent = T.fq_again; } });
  }
  function zonesSummary(z) {   /* the zones result as one row: tilt wins, else the overall verdict (haze has its own row) */
    if (!z) { return null; }
    if (z.tilt && z.tilt.status !== "ok") { return { status: z.tilt.status, message: z.tilt.message }; }
    if (z.haze && z.haze.status !== "ok") { return { status: "ok", message: (z.tilt && z.tilt.message) || "" }; }
    return { status: z.status || "ok", message: z.message };
  }
  function runPictureCheckShow(err) {
      if (!$("fq-res")) { return; }
      var z = S.q.zones;
      var html = "<ul class='qlist'>" +
        (z ? qRow(T.fq_sharp_t, zonesSummary(z)) : "") +
        (z && z.haze && z.haze.status !== "ok" ? qRow(T.rc_names.haze, z.haze) : "") +
        qRow(T.fq_even_t, S.q.evenness) + qRow(T.fq_glare_t, S.q.glare) + "</ul>" +
        (err ? "<div class='notice warn'>" + esc(err.message) + "</div>" : "");
      $("fq-res").innerHTML = html;
      drawOverlay();
  }

  /* Small inline-SVG curve: sharpness of the softest zone (0-1) at each lens position. */
  function curveSvg(sw) {
    var xs = sw.positions || [], ys = sw.worst || [];
    if (xs.length < 2 || ys.length !== xs.length) { return ""; }
    var W = 300, H = 120, L = 30, R = 8, TP = 10, B = 26;
    var x0 = Math.min.apply(null, xs), x1 = Math.max.apply(null, xs);
    function px(v) { return L + (v - x0) / ((x1 - x0) || 1) * (W - L - R); }
    function py(v) { return TP + (1 - Math.max(0, Math.min(1, v))) * (H - TP - B); }
    var pts = xs.map(function (x, i) { return px(x).toFixed(1) + "," + py(ys[i]).toFixed(1); }).join(" ");
    var ch = sw.chosen_lens_position, best = sw.best_lens_position;
    var dots = xs.map(function (x, i) {
      return "<circle class='cv-pt' cx='" + px(x).toFixed(1) + "' cy='" + py(ys[i]).toFixed(1) + "' r='4'><title>" + esc(T.fo_curve_lp + " " + Number(x).toFixed(2) + ": " + Math.round(ys[i] * 100) + "%") + "</title></circle>"; }).join("");
    var cx = ch != null && ch >= x0 - 1e-6 && ch <= x1 + 1e-6 ? px(ch) : null;
    var lo = ys.reduce(function (a, b) { return Math.min(a, b); }, 1);
    var label = T.fo_curve_t + ". " + xs.length + " positions from " + x0.toFixed(2) + " to " + x1.toFixed(2) + "; best " + (best != null ? Number(best).toFixed(2) : "?") +
      ", chosen " + (ch != null ? Number(ch).toFixed(2) : "?") + "; lowest " + Math.round(lo * 100) + "%.";
    return "<figure class='curve'><figcaption class='small'>" + esc(T.fo_curve_t) + "</figcaption>" +
      "<svg viewBox='0 0 " + W + " " + H + "' role='img' aria-label='" + esc(label) + "'>" +
      "<line class='cv-ax' x1='" + L + "' y1='" + py(0) + "' x2='" + (W - R) + "' y2='" + py(0) + "'/>" +
      "<line class='cv-grid' x1='" + L + "' y1='" + py(1) + "' x2='" + (W - R) + "' y2='" + py(1) + "'/>" +
      "<text class='cv-t' x='" + (L - 4) + "' y='" + (py(1) + 4) + "' text-anchor='end'>100%</text>" +
      "<text class='cv-t' x='" + (L - 4) + "' y='" + (py(0) + 4) + "' text-anchor='end'>0</text>" +
      (cx != null ? "<line class='cv-ch' x1='" + cx.toFixed(1) + "' y1='" + TP + "' x2='" + cx.toFixed(1) + "' y2='" + py(0) + "'/>" +
        "<text class='cv-t' x='" + Math.min(W - R - 2, Math.max(L + 2, cx)).toFixed(1) + "' y='" + (TP - 1) + "' text-anchor='middle'>" + esc(T.fo_curve_chosen) + "</text>" : "") +
      "<polyline class='cv-line' points='" + pts + "'/>" + dots +
      "<text class='cv-t' x='" + ((L + W - R) / 2) + "' y='" + (H - 6) + "' text-anchor='middle'>" + esc(T.fo_curve_x) + "</text></svg>" +
      "<details class='help'><summary>" + esc(T.fo_curve_rows) + "</summary><table class='sum'><tr><td><b>" + esc(T.fo_curve_lp) + "</b></td><td><b>" + esc(T.fo_curve_s) + "</b></td></tr>" +
      xs.map(function (x, i) { return "<tr><td>" + Number(x).toFixed(2) + (Math.abs(x - ch) < 1e-3 ? " (" + esc(T.fo_curve_chosen) + ")" : "") + "</td><td>" + Math.round(ys[i] * 100) + "%</td></tr>"; }).join("") +
      "</table></details></figure>";
  }
  function fmtMm(mm) { return mm == null ? T.none : mm >= 1000 ? (mm / 1000).toFixed(2).replace(/0$/, "") + " m" : (mm / 10).toFixed(mm < 200 ? 1 : 0).replace(/\.0$/, "") + " cm"; }
  /* "How tall will the plants get?": a height from the experiment notes ("up to 12 cm tall"), else 5 cm. */
  function plantFromNotes(notes) {
    var m = /(\d+(?:[.,]\d+)?)\s*cm\b[^.\n]{0,25}\b(tall|high|height)|\b(tall|high|height|grow\w*)\b[^.\n\d]{0,25}(\d+(?:[.,]\d+)?)\s*cm\b/i.exec(notes || "");
    if (!m) { return null; }
    var v = parseFloat((m[1] || m[4]).replace(",", "."));
    return v > 0 && v <= 100 ? v : null;
  }

  /* ================================================================ tray outline maths (mirror of setup_wizard.tray_geometry) */
  function trayGeometry(p, aspect) {
    function len(a, b) { return Math.sqrt(Math.pow((b[0] - a[0]) * aspect, 2) + Math.pow(b[1] - a[1], 2)); }
    var top = len(p[0], p[1]), bottom = len(p[3], p[2]), left = len(p[0], p[3]), right = len(p[1], p[2]);
    var ktb = bottom ? top / bottom : 1, klr = right ? left / right : 1;
    var rot = Math.atan2(p[1][1] - p[0][1], (p[1][0] - p[0][0]) * aspect) * 180 / Math.PI;
    var hints = [], notes = [], area = 0;
    for (var i = 0; i < 4; i++) { area += p[i][0] * p[(i + 1) % 4][1] - p[(i + 1) % 4][0] * p[i][1]; }
    area = Math.abs(area) / 2;
    if (area < 0.05) { // too small to judge the level from hand-placed corners (camera high up / wide lens)
      notes.push("The tray fills only " + (area * 100).toFixed(1) + "% of the picture: the outline is too small to judge the level, so check it with a spirit level on the camera. Seedlings get few pixels: see docs/research/MOUNTING_DISTANCE.md.");
      ktb = 1; klr = 1;
    }
    if (ktb > 1.08) { hints.push("The top edge of the tray looks longer: the camera leans toward the top of the picture."); }
    else if (ktb < 1 / 1.08) { hints.push("The bottom edge of the tray looks longer: the camera leans toward the bottom of the picture."); }
    if (klr > 1.08) { hints.push("The left edge looks longer: the camera leans toward the left."); }
    else if (klr < 1 / 1.08) { hints.push("The right edge looks longer: the camera leans toward the right."); }
    if (Math.abs(rot) > 3) { hints.push("The tray is rotated " + (rot > 0 ? "+" : "") + rot.toFixed(0) + " degrees in the picture: turn the camera (or the tray)."); }
    return { hints: hints, ok: !hints.length, notes: notes, area: area };
  }
  function convex(p) {
    for (var i = 0; i < 4; i++) {
      var a = p[i], b = p[(i + 1) % 4], c = p[(i + 2) % 4];
      if ((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]) <= 0) { return false; }
    }
    return true;
  }

  /* ================================================================ steps */
  var STEPS = {};

  /* ---------------------------------------------------------------- 1 welcome & clock */
  STEPS.welcome = {
    render: function (box) {
      var st = S.st || {}, f = S.feat, rtc = S.rtcInfo || {};
      var phoneTz = "";
      try { phoneTz = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) { phoneTz = ""; }
      var cam = [f.height ? f.height.label : (f.mock ? "mock camera" : (f.sensor_model || "camera"))];
      if (f.usb_enabled) { cam.push("USB storage"); }
      if (f.auto_adjust) { cam.push("auto-adjust"); }
      if (f.raw) { cam.push("RAW"); }
      if (f.averaging) { cam.push("noise reduction"); }
      box.innerHTML = "<h2>" + esc(T.w_h) + "</h2><p class='lead'>" + esc(T.w_lead) + "</p>" +
        (S.rerun ? "<div class='notice ok'>" + esc(t("w_rerun", { when: S.prevWhen ? " (" + S.prevWhen + ")" : "" })) + "</div>" : "") +
        "<h3>" + esc(T.w_clock_h) + "</h3><div id='w-clock' class='small'>" + esc(T.loading) + "</div>" +
        "<dl class='kv' style='margin-top:.5rem'>" +
        "<dt>" + esc(T.w_now) + "</dt><dd id='w-now'>" + esc(st.now_utc ? new Date(st.now_utc).toLocaleString() : T.none) + "</dd>" +
        "<dt>" + esc(T.w_tz) + "</dt><dd>" + esc((st.timezone || "?") + (st.utc_offset ? " (UTC" + st.utc_offset + ")" : "")) + "</dd>" +
        "<dt>" + esc(T.w_tz_phone) + "</dt><dd>" + esc((phoneTz || "?") + " (UTC" + phoneOffset() + ")") + "</dd>" +
        "<dt>" + esc(T.w_rtc) + "</dt><dd>" + esc(rtc.present ? t("w_rtc_yes", { battery: "battery " + (rtc.battery || "unknown") }) : T.w_rtc_no) + "</dd>" +
        "<dt>" + esc(T.w_cam) + "</dt><dd>" + cam.map(function (c) { return "<span class='pill'>" + esc(c) + "</span>"; }).join("") + "</dd>" +
        "</dl><div id='w-tz'></div><div id='w-clock-btn'></div>" + help(T.w_help);
      if (st.utc_offset && st.utc_offset !== phoneOffset()) {
        $("w-tz").innerHTML = "<div class='notice warn'>" + esc(t("w_tz_diff", { a: st.utc_offset, b: phoneOffset() })) + "</div>";
      }
      syncClock(false);
    },
    next: function () {
      var c = S.clock || {};
      var p = Promise.resolve();
      if (S.st && S.st.enabled && !S.pausedBySetup && confirm(T.w_pause_q)) {
        p = api("/api/config", "POST", { schedule: { enabled: false } }).then(function () { S.pausedBySetup = true; notice(T.w_paused, "ok"); });
      }
      return p.then(function () {
        return { result: c.ok ? "ok" : "warn", summary: c.text || "", values: { drift_s: c.drift, set: !!c.set, rtc: S.rtcInfo,
          timezone: (S.st || {}).timezone, utc_offset: (S.st || {}).utc_offset, phone_utc_offset: phoneOffset(), paused_for_setup: S.pausedBySetup } };
      });
    }
  };
  /* Camera clock vs this phone (static/clock.js): set on its own only when the camera clock is clearly
     wrong and behind; otherwise the button "Set camera clock from this phone" (syncClock(true)). */
  function syncClock(force) {
    var st = S.st || {};
    var p = window.TrellisClock ? window.TrellisClock.plan(st, Date.now()) : { action: "none", drift: 0, canSet: true, driftText: "" };
    var drift = p.drift || 0, dtxt = p.driftText || "";
    function show(kind, text, extra) {
      S.clock = { ok: kind === "ok", drift: Math.round(drift * 10) / 10, text: text, set: extra && extra.set };
      if ($("w-clock")) { $("w-clock").innerHTML = "<div class='notice " + (kind === "ok" ? "ok" : "warn") + "'>" + esc(text) + "</div>"; }
      setCheck(kind, text);
      if ($("w-clock-btn")) {
        $("w-clock-btn").innerHTML = kind === "ok" || !p.canSet ? "" : "<button class='btn big' id='w-sync'>" + esc(T.w_clock_btn) + "</button>";
        if ($("w-sync")) { $("w-sync").addEventListener("click", function () { syncClock(true); }); }
      }
    }
    if (!force && p.action === "none") {
      show("ok", st.time_synced ? T.w_clock_synced : t("w_clock_ok", { drift: dtxt }));
      return Promise.resolve();
    }
    if (st.time_synced) { show("warn", t("w_clock_ntp_diff", { drift: dtxt })); return Promise.resolve(); }
    if (!force && p.action === "ask") { show("warn", t("w_clock_ask", { drift: dtxt })); return Promise.resolve(); }
    return window.TrellisClock.set(!!force).then(function (r) {
      if (r.set) {
        show("ok", t("w_clock_set", { drift: dtxt }), { set: true });
        return refresh();
      }
      show("warn", r.cancelled ? t("w_clock_ask", { drift: dtxt }) : t("w_clock_bad", { drift: dtxt, msg: r.reason || "" }));
      return null;
    }).catch(function (e) { show("warn", t("w_clock_bad", { drift: dtxt, msg: e.message })); });
  }

  /* ---------------------------------------------------------------- 2 experiment */
  STEPS.experiment = {
    render: function (box) {
      var e = S.exp, max = (S.limits && S.limits.camera_id_max) || 17;
      box.innerHTML = "<h2>" + esc(T.e_h) + "</h2><p class='lead'>" + esc(T.e_lead) + "</p>" +
        "<div class='f'><label for='e-id'>" + esc(T.e_id) + "</label><input type='text' id='e-id' maxlength='64' autocapitalize='off' autocomplete='off' spellcheck='false' value='" + esc(e.camera_id) + "' aria-describedby='e-id-h'>" +
        "<span class='help' id='e-id-h'>" + esc(t("e_id_h", { max: max })) + "</span></div>" +
        "<div class='f'><label for='e-name'>" + esc(T.e_name) + "</label><input type='text' id='e-name' maxlength='80' autocomplete='off' value='" + esc(e.name) + "'><span class='help'>" + esc(T.e_name_h) + "</span></div>" +
        "<div class='f'><label for='e-notes'>" + esc(T.e_notes) + "</label><textarea id='e-notes' maxlength='1000'>" + esc(e.notes) + "</textarea><span class='help'>" + esc(T.e_notes_h) + "</span></div>" +
        "<div class='f'><label for='e-op'>" + esc(T.e_op) + "</label><input type='text' id='e-op' maxlength='6' autocapitalize='characters' autocomplete='off' value='" + esc(e.operator) + "' style='max-width:8rem'><span class='help'>" + esc(T.e_op_h) + "</span></div>";
      function validate() {
        var v = $("e-id").value.trim(), bad = "";
        if (!v) { bad = "required"; }
        else if (!/^[A-Za-z0-9][A-Za-z0-9._-]*$/.test(v)) { bad = "letters, digits, '-', '_' or '.' only"; }
        else if (v.length > max) { bad = v.length + " characters: at most " + max + " fit on the label"; }
        $("e-id").setAttribute("aria-invalid", bad ? "true" : "false");
        setCheck(bad ? "warn" : "info", bad ? "Camera ID: " + bad : "Camera ID: " + v + " (" + v.length + "/" + max + ")");
        return !bad;
      }
      $("e-id").addEventListener("input", validate);
      validate();
    },
    next: function () {
      S.exp.camera_id = $("e-id").value.trim(); S.exp.name = $("e-name").value.trim();
      S.exp.notes = $("e-notes").value.trim(); S.exp.operator = $("e-op").value.trim();
      return saveExperiment().then(function (r) {
        var txt = t("e_saved", { id: r.camera_id }) + (r.stored === "report_only" ? " " + T.e_report_only : "");
        setCheck("ok", txt);
        return { result: "ok", summary: txt, values: { camera_id: r.camera_id, name: S.exp.name, operator: S.exp.operator } };
      });
    }
  };
  function saveExperiment() {
    return api("/api/setup/experiment", "POST", S.exp).then(function (r) { S.exp.camera_id = r.camera_id; $("title").textContent = T.hdr + " · " + r.camera_id; return r; });
  }

  /* ---------------------------------------------------------------- 3 storage */
  STEPS.storage = {
    render: function (box) {
      var f = S.feat, sto = (S.st || {}).storage || null;
      var html = "<h2>" + esc(T.s_h) + "</h2><p class='lead'>" + esc(T.s_lead) + "</p>" +
        "<div class='two'><div class='f'><label for='s-days'>" + esc(T.s_days) + "</label><input type='number' id='s-days' min='1' max='3650' step='1' inputmode='numeric' value='" + esc(S.exp.planned_days) + "'></div>" +
        "<div class='f'><label for='s-int'>" + esc(T.s_interval) + "</label><select id='s-int'>" + intervalOptions(S.interval) + "</select></div></div>";
      if (f.usb && sto) {
        var u = sto.usb;
        if (u) {
          html += "<h3>" + esc(T.s_usb) + "</h3>" + (u.mounted ? "<dl class='kv'><dt>" + esc(T.s_usb_label) + "</dt><dd>" + esc((u.label || T.s_unnamed) + (u.fstype ? " (" + u.fstype + ")" : "")) + "</dd>" +
            "<dt>" + esc(T.s_free) + "</dt><dd>" + esc(fmtMb(u.free_mb)) + "</dd><dt>" + esc(T.s_size) + "</dt><dd>" + esc(fmtMb(u.size_mb)) + "</dd></dl>"
            : "<div class='notice warn'>" + esc(T.s_usb_none) + (u.reason && u.reason !== "missing" ? " (" + esc(u.reason) + ")" : "") + "</div>");
          (sto.alerts || []).forEach(function (a) {
            if ((a.level === "critical" || a.level === "warning") && a.code !== "sharpness_drift") {
              html += "<div class='notice " + (a.level === "critical" ? "err" : "warn") + "'><b>" + esc(T.s_alert_h) + ":</b> " + esc(a.message) + "</div>";
            }
          });
          if (u.capacity_warning) { html += "<div class='notice warn'>" + esc(u.capacity_warning) + "</div>"; }
          html += "<p class='help'>" + esc(T.s_usb_hint) + "</p>";
          html += "<p class='help'>" + esc(t("s_fallback", { fb: u.fallback === "skip" ? T.s_fb_skip : T.s_fb_sd })) + "</p>";
        } else {
          html += "<div class='notice warn'>" + esc(T.s_usb_disabled) + "</div>";
        }
        html += "<h3>" + esc(T.s_sd) + "</h3><dl class='kv'><dt>" + esc(T.s_free) + "</dt><dd>" + esc(fmtMb(sto.sd && sto.sd.free_mb)) + "</dd></dl>";
      } else {
        html += "<div class='notice ok'>" + esc(T.s_no_usb_feature) + "</div><h3>" + esc(T.s_sd) + "</h3><dl class='kv'><dt>" + esc(T.s_free) + "</dt><dd>" + esc(fmtMb((S.st || {}).disk_free_mb)) + "</dd></dl>";
      }
      html += "<div id='s-plan'></div>" + help(T.s_help);
      box.innerHTML = html;
      ["s-days", "s-int"].forEach(function (id) { $(id).addEventListener("change", estimateStorage); $(id).addEventListener("input", estimateStorage); });
      estimateStorage();
    },
    next: function () {
      S.exp.planned_days = Math.max(1, Number($("s-days").value) || 21);
      S.interval = Number($("s-int").value) || 600;
      var p = S.plan || {};
      return Promise.all([
        S.exp.camera_id ? saveExperiment() : Promise.resolve(null),
        api("/api/setup/apply", "POST", { step: "storage", patch: { schedule: { interval_seconds: S.interval } } })
      ]).then(function () {
        return { result: p.fits === false ? "warn" : (p.fits ? "ok" : "warn"), summary: S.planText || "",
          values: { days: S.exp.planned_days, interval_s: S.interval, fits: p.fits, days_fit: p.days_fit, mb_needed: p.mb_needed,
            usable_mb: p.usable_mb, medium: p.medium && p.medium.medium } };
      });
    }
  };
  var estTimer = null;
  function estimateStorage() {
    clearTimeout(estTimer);
    estTimer = setTimeout(function () {
      var days = Math.max(1, Number($("s-days") && $("s-days").value) || S.exp.planned_days);
      var iv = Number($("s-int") && $("s-int").value) || S.interval;
      api("/api/setup/estimate", "POST", { days: days, interval_seconds: iv, active_hours: S.activeHours }).then(function (r) {
        var p = r.plan; S.plan = p;
        var box = $("s-plan"); if (!box) { return; }
        var med = p.medium && p.medium.medium === "usb" ? T.usbName : T.sdName;
        var perDay = t("s_per_day", { mb: fmtMb(p.mb_per_day), photos: Math.round(p.photos_per_day),
          raw: p.raw_mb_per_day ? t("s_raw_share", { mb: fmtMb(p.raw_mb_per_day) }) : "" });
        var html = "<p class='small'>" + esc(med) + ": " + esc(perDay) + "</p>";
        if (p.fits === true) {
          S.planText = t("s_fits", { left: fmtLeft(p.days_fit), plan: days, need: fmtMb(p.mb_needed), have: fmtMb(p.usable_mb) });
          html += "<div class='notice ok big'>" + esc(T.ok + " " + S.planText) + "</div>";
          setCheck("ok", S.planText);
        } else if (p.fits === false) {
          S.planText = t("s_nofit", { left: fmtLeft(p.days_fit || 0), plan: days, need: fmtMb(p.mb_needed), have: fmtMb(p.usable_mb) });
          html += "<div class='notice err big' role='alert'>" + esc(T.warn + " " + S.planText) + "</div><p class='small'>" + esc(T.s_nofit_fix) + "</p>";
          if (p.days_fit_without_raw) { html += "<p class='small'>" + esc(t("s_without_raw", { left: fmtLeft(p.days_fit_without_raw) })) + "</p>"; }
          setCheck("warn", S.planText);
        } else {
          S.planText = T.s_unknown; html += "<div class='notice warn'>" + esc(T.s_unknown) + "</div>"; setCheck("warn", T.s_unknown);
        }
        box.innerHTML = html;
      }).catch(function (e) { setCheck("warn", e.message); });
    }, 200);
  }

  /* ---------------------------------------------------------------- 4 framing */
  STEPS.framing = {
    render: function (box) {
      var res = (S.cfg.camera && S.cfg.camera.resolution) || [4608, 2592];
      S.aspect = res[0] / res[1];
      if (!S.roi) { S.roi = S.cfg.tray_roi ? JSON.parse(JSON.stringify(S.cfg.tray_roi)) : [[0.15, 0.15], [0.85, 0.15], [0.85, 0.85], [0.15, 0.85]]; }
      var f = S.feat;
      var heightTxt = f.height ? t("f_height", { cam: f.height.label, h: f.height.text }) : T.f_height_all;
      var expc = S.cfg.experiment || {};
      var distCm = expc.camera_height_mm ? Math.round(expc.camera_height_mm / 10) : "";
      var lensMm = expc.lens_focal_mm || "";
      var q = hasQ("zones") || hasQ("quick") || hasQ("glare");
      var grid = "";
      [1, 2].forEach(function (k) {
        grid += "<line x1='" + (k * 100 / 3) + "' y1='0' x2='" + (k * 100 / 3) + "' y2='100' stroke='rgba(255,255,255,.45)' stroke-width='.3'/>" +
                "<line x1='0' y1='" + (k * 100 / 3) + "' x2='100' y2='" + (k * 100 / 3) + "' stroke='rgba(255,255,255,.45)' stroke-width='.3'/>";
      });
      box.innerHTML = "<h2>" + esc(T.f_h) + "</h2><p class='lead'>" + esc(T.f_lead) + "</p>" +
        "<div class='frame' id='fw' style='padding-top:" + (100 / S.aspect).toFixed(3) + "%'><img id='fimg' alt='Live view from the camera'>" +
        "<div class='qov' id='qov'></div>" +
        "<svg viewBox='0 0 100 100' preserveAspectRatio='none' aria-hidden='true'>" + grid +
        "<polygon id='fpoly' fill='rgba(255,210,63,.12)' stroke='#ffd23f' stroke-width='.6' vector-effect='non-scaling-stroke'/></svg>" +
        "<div class='msg' id='fmsg'>" + esc(T.f_live_off) + "</div>" +
        [0, 1, 2, 3].map(function (i) { return "<div class='hdl' data-i='" + i + "' tabindex='0' role='slider' aria-label='Tray corner " + ["top-left", "top-right", "bottom-right", "bottom-left"][i] + " (arrow keys move it)'></div>"; }).join("") +
        "</div>" +
        "<div id='flevel' class='small' style='margin-top:.4rem'></div>" +
        "<div class='row' style='margin-top:.5rem'><button class='btn' id='freset'>" + esc(T.f_reset) + "</button></div>" +
        (q ? "<h3>" + esc(T.fq_h) + "</h3><p class='small'>" + esc(T.fq_lead) + "</p>" + layerButtons() + "<p class='hint' id='qlegend'></p>" +
          "<button class='btn big' id='fq-btn' type='button'>" + esc(S.q.zones || S.q.glare ? T.fq_again : T.fq_btn) + "</button><div id='fq-res' aria-live='polite'></div>" : "") +
        "<p class='small'>" + esc(heightTxt) + "</p>" +
        "<div class='two'><div class='f'><label for='f-dist'>" + esc(T.f_dist) + "</label><input type='number' id='f-dist' min='20' max='300' step='1' inputmode='numeric' value='" + esc(distCm) + "'><span class='help'>" + esc(T.f_dist_h) + "</span></div>" +
        (f.variant === "hq" ? "<div class='f'><label for='f-lens'>" + esc(T.f_lens) + "</label><input type='number' id='f-lens' min='2' max='75' step='0.5' inputmode='decimal' value='" + esc(lensMm) + "'><span class='help'>" + esc(T.f_lens_h) + "</span></div>" : "") +
        "</div><div id='f-optics' class='small'></div>" +
        "<h3>" + esc(T.f_upside) + "</h3><div class='row'><button class='btn' id='frot'>" + esc(T.f_rotate) + "</button><span class='small muted' id='frot-s'></span></div>" +
        help(T.f_help);
      var wrap = $("fw"), drag = -1;
      function draw() {
        $("fpoly").setAttribute("points", S.roi.map(function (p) { return (p[0] * 100).toFixed(2) + "," + (p[1] * 100).toFixed(2); }).join(" "));
        Array.prototype.forEach.call(wrap.querySelectorAll(".hdl"), function (h) {
          var p = S.roi[Number(h.getAttribute("data-i"))];
          h.style.left = (p[0] * 100) + "%"; h.style.top = (p[1] * 100) + "%";
          h.setAttribute("aria-valuetext", Math.round(p[0] * 100) + "% across, " + Math.round(p[1] * 100) + "% down");
        });
        var g = trayGeometry(S.roi, S.aspect), ok = convex(S.roi);
        $("flevel").innerHTML = !ok ? "<span style='color:var(--err)'>" + esc("Corners crossed: keep the order top-left, top-right, bottom-right, bottom-left.") + "</span>"
          : (g.ok ? esc(T.ok + " " + (g.notes.length ? "" : T.f_level_ok)) : g.hints.map(function (h) { return esc(T.warn + " " + h); }).join("<br>")) +
            g.notes.map(function (n) { return (g.ok ? "" : "<br>") + esc(n); }).join("<br>");
        setCheck(ok && g.ok ? "ok" : "warn", !ok ? "Outline corners crossed" : g.ok ? T.f_level_ok : g.hints[0]);
      }
      function clamp(v) { return Math.max(0, Math.min(1, v)); }
      wrap.addEventListener("pointerdown", function (e) {
        var h = e.target.closest ? e.target.closest(".hdl") : null;
        if (!h) { return; }
        drag = Number(h.getAttribute("data-i"));
        try { h.setPointerCapture(e.pointerId); } catch (err) { /* old browsers */ }
        e.preventDefault();
      });
      wrap.addEventListener("pointermove", function (e) {
        if (drag < 0) { return; }
        var r = wrap.getBoundingClientRect();
        S.roi[drag] = [clamp((e.clientX - r.left) / r.width), clamp((e.clientY - r.top) / r.height)];
        draw();
      });
      function up() { drag = -1; }
      wrap.addEventListener("pointerup", up); wrap.addEventListener("pointercancel", up);
      wrap.addEventListener("keydown", function (e) {
        var h = e.target.closest ? e.target.closest(".hdl") : null;
        if (!h) { return; }
        var i = Number(h.getAttribute("data-i")), d = e.shiftKey ? 0.05 : 0.01, p = S.roi[i];
        var m = { ArrowLeft: [-d, 0], ArrowRight: [d, 0], ArrowUp: [0, -d], ArrowDown: [0, d] }[e.key];
        if (!m) { return; }
        e.preventDefault(); S.roi[i] = [clamp(p[0] + m[0]), clamp(p[1] + m[1])]; draw();
      });
      $("freset").addEventListener("click", function () { S.roi = [[0.15, 0.15], [0.85, 0.15], [0.85, 0.85], [0.15, 0.85]]; draw(); });
      var cam = S.cfg.camera || {};
      S.rotate = !!(cam.hflip && cam.vflip);
      $("frot-s").textContent = t("f_rotated", { state: S.rotate ? "on" : "off" });
      $("frot").addEventListener("click", function () {
        var b = $("frot"); b.disabled = true;
        api("/api/setup/orientation", "POST", { rotate180: !S.rotate }).then(function (r) {
          S.rotate = !!(r.hflip && r.vflip); S.cfg.camera.hflip = r.hflip; S.cfg.camera.vflip = r.vflip;
          S.roi = S.roi.map(function (p) { return [1 - p[0], 1 - p[1]]; });
          S.roi = [S.roi[2], S.roi[3], S.roi[0], S.roi[1]];
          $("frot-s").textContent = t("f_rotated", { state: S.rotate ? "on" : "off" });
          S.rotated = true; draw(); liveStop(); liveStart($("fimg"), $("fmsg"));
        }).catch(function (e) { notice(e.message, "err"); }).then(function () { b.disabled = false; });
      });
      function optics() {
        var d = Number($("f-dist").value), l = $("f-lens") ? Number($("f-lens").value) : 0;
        if (!(d >= 20 && d <= 300)) { $("f-optics").textContent = ""; return; }
        var q = "?height_mm=" + Math.round(d * 10) + (l > 0 ? "&lens_mm=" + l : "");
        api("/api/setup/optics" + q).then(function (r) {
          var o = r.optics; if (!o) { return; }
          $("f-optics").innerHTML = esc(t("f_optics", { h: Math.round(o.height_mm / 10), fw: Math.round(o.frame_mm[0] / 10), fh: Math.round(o.frame_mm[1] / 10),
            mmpx: o.mm_per_px.toFixed(2), px: Math.round(o.px_1cm), fill: Math.round(o.tray_width_pct) })) + " " +
            esc(t("f_optics_targets", { cb: o.checkerboard.paper + " (" + o.checkerboard.square_mm + " mm squares)", sb: o.scale_bar.paper + " (" + o.scale_bar.bar_mm + " mm)" })) +
            (o.hints || []).map(function (h) { return "<br>" + esc(T.warn + " " + h); }).join("");
        }).catch(function () { $("f-optics").textContent = ""; });
      }
      ["f-dist", "f-lens"].forEach(function (id) { if ($(id)) { $(id).addEventListener("change", optics); } });
      optics();
      draw();
      liveStart($("fimg"), $("fmsg"));
      if (q) {
        bindLayers();
        $("fq-btn").addEventListener("click", runPictureCheck);
        if (S.q.zones || S.q.glare) { runPictureCheckShow(); }
        else if (!S.autoChecked) { S.autoChecked = true; setTimeout(function () { if (STEP_IDS[S.i] === "framing") { runPictureCheck(); } }, 1500); }
      }
    },
    leave: function () { liveStop(); },
    next: function () {
      if (!convex(S.roi)) { return Promise.reject(new Error("Corners crossed: keep the order top-left, top-right, bottom-right, bottom-left.")); }
      var dist = $("f-dist") && $("f-dist").value !== "" ? Math.round(Number($("f-dist").value) * 10) : null;
      var lens = $("f-lens") && $("f-lens").value !== "" ? Number($("f-lens").value) : null;
      var saveHeight = dist == null && lens == null ? Promise.resolve(null)
        : api("/api/setup/camera_height", "POST", { camera_height_mm: dist, lens_focal_mm: lens }).then(function (h) {
          S.cfg.experiment = S.cfg.experiment || {};
          S.cfg.experiment.camera_height_mm = h.camera_height_mm; S.cfg.experiment.lens_focal_mm = h.lens_focal_mm;
          return h;
        });
      return saveHeight.then(function () { return api("/api/setup/tray_roi", "POST", { roi: S.roi }); }).then(function (r) {
        S.cfg.tray_roi = r.tray_roi;
        var g = r.geometry || {};
        var txt = (r.stored === "config" ? T.f_saved : T.f_saved_report) + (g.level_ok === false ? " " + (g.hints || [])[0] : "");
        var ex = S.cfg.experiment || {};
        return { result: g.level_ok === false ? "warn" : "ok", summary: txt, values: { tray_roi: r.tray_roi, geometry: g, rotate180: S.rotate, stored: r.stored,
          camera_height_mm: ex.camera_height_mm || null, lens_focal_mm: ex.lens_focal_mm || null } };
      });
    }
  };

  /* ---------------------------------------------------------------- 5 focus */
  STEPS.focus = {
    render: function (box) {
      var af = !!S.feat.af, fc = (S.cfg.camera || {}).focus || {};
      var zq = hasQ("zones"), sweep = af && hasQ("focus_sweep");
      var res = (S.cfg.camera && S.cfg.camera.resolution) || [4608, 2592];
      S.aspect = res[0] / res[1]; S.qLayer = "sharp";
      if (S.plantCm == null) { S.plantCm = plantFromNotes(S.exp.notes) || 5; }
      var notesCm = plantFromNotes(S.exp.notes);
      var meter = "<div class='row'><span class='big-num' id='fo-val'>" + esc(T.none) + "</span><span class='small muted' id='fo-peak'></span></div>" +
        "<div class='meter' aria-hidden='true'><div class='fill' id='fo-fill' style='width:0'></div><div class='peak' id='fo-pk' style='left:calc(100% - 3px)'></div></div>" +
        "<p class='small' id='fo-state' aria-live='polite'></p>" +
        "<button class='btn big' id='fo-meter' type='button'>" + esc(T.fo_meter_start) + "</button>";
      var afBlock = af ? "<button class='btn " + (sweep ? "" : "primary ") + "big' id='fo-af' type='button'>" + esc(T.fo_af) + "</button><p class='small' id='fo-af-r'>" +
          (fc.mode === "manual" && !S.q.sweep ? esc(t("fo_af_done", { cm: fmtCm(fc.lens_position), lp: num(fc.lens_position, 2) })) : "") + "</p>" +
          "<p class='small muted' style='margin:.6rem 0 .3rem'>" + esc(T.fo_nudge) + "</p><div class='two'><button class='btn' id='fo-m' type='button'>" + esc(T.fo_further) + "</button><button class='btn' id='fo-p' type='button'>" + esc(T.fo_closer) + "</button></div>" : "";
      var html = "<h2>" + esc(T.fo_h) + "</h2><p class='lead'>" + esc(sweep ? T.fo_lead_sweep : af ? T.fo_lead_af : T.fo_lead_hq) + "</p>";
      if (zq) { html += frameHtml() + peakSwitch() + "<div id='fo-haze'></div>"; }
      if (sweep) {
        html += "<div class='f'><label for='fo-plant'>" + esc(T.fo_plant) + "</label><input type='number' id='fo-plant' min='0' max='80' step='0.5' inputmode='decimal' value='" + esc(S.plantCm) + "' aria-describedby='fo-plant-h'>" +
          "<span class='help' id='fo-plant-h'>" + esc(T.fo_plant_h + (notesCm ? " " + t("fo_plant_notes", { cm: notesCm }) : "")) + "</span></div>" +
          "<button class='btn primary big' id='fo-sweep' type='button'>" + esc(T.fo_sweep) + "</button><div id='fo-sw-res' aria-live='polite'></div>";
      }
      if (!af && zq) {
        html += "<h3>" + esc(T.fo_hq_h) + "</h3><p class='small'>" + esc(T.fo_hq_steps) + "</p>" +
          "<button class='btn primary big' id='fo-hq' type='button'>" + esc(T.fo_hq_start) + "</button>";
      }
      if (zq) { html += "<h3>" + esc(!af ? T.fo_hq_live : T.fo_zones_h) + "</h3><p class='hint'>" + esc(T.fq_legend_sharp) + "</p><div id='fo-zones' aria-live='polite'></div>"; }
      if (sweep) { html += "<h3>" + esc(T.fo_quick_h) + "</h3><p class='small'>" + esc(T.fo_quick_d) + "</p>" + afBlock; }
      else { html += afBlock; }
      html += zq ? "<details class='help'><summary>" + esc(T.fo_more) + "</summary>" + meter + "</details>" : "<h3>" + esc(T.fo_meter) + "</h3>" + meter;
      box.innerHTML = html + help(T.fo_help);
      S.focusLocked = af && fc.mode === "manual";
      if (S.q.sweep && S.q.sweep.status !== "error") { showSweep(S.q.sweep); }
      else if (S.focusLocked) { setCheck("ok", t("fo_af_done", { cm: fmtCm(fc.lens_position), lp: num(fc.lens_position, 2) })); }
      else { setCheck("info", sweep ? T.fo_lead_sweep : af ? T.fo_lead_af : T.fo_lead_hq); }
      if (zq) {
        liveStart($("fimg"), $("fmsg")); bindPeak(); showZones();
        if (!S.q.zones) { refreshZones(); }
      }
      if (sweep) {
        $("fo-plant").addEventListener("change", function () { var v = Number($("fo-plant").value); if (v >= 0 && v <= 80) { S.plantCm = v; } });
        $("fo-sweep").addEventListener("click", runSweep);
      }
      if ($("fo-hq")) { $("fo-hq").addEventListener("click", function () { if (S.hqLive.on) { hqLiveStop(); } else { hqLiveStart(); } }); }
      if (af) {
        $("fo-af").addEventListener("click", function () {
          var b = $("fo-af"); b.disabled = true; $("fo-af-r").textContent = T.working;
          api("/api/setup/focus", "POST", { action: "auto" }).then(function (r) {
            S.cfg.camera.focus = r.focus; S.focusLocked = true; S.q.sweep = null;
            if ($("fo-sw-res")) { $("fo-sw-res").innerHTML = ""; }
            var txt = t("fo_af_done", { cm: fmtCm(r.focus.lens_position), lp: num(r.focus.lens_position, 2) });
            var bad = r.calibration && r.calibration.af_success === false;
            $("fo-af-r").textContent = txt + (bad ? " " + T.fo_af_fail : "");
            setCheck(bad ? "warn" : "ok", txt);
            S.meter.peak = 0; S.meter.n = 0;
            if (zq) { refreshZones(); } else if (!S.meter.on) { meterStart(); }
          }).catch(function (e) { $("fo-af-r").textContent = e.message; setCheck("warn", e.message); }).then(function () { b.disabled = false; });
        });
        [["fo-m", -0.1], ["fo-p", 0.1]].forEach(function (x) {
          $(x[0]).addEventListener("click", function () {
            var lp = Math.round(Math.max(0, Math.min(15, (Number(S.cfg.camera.focus.lens_position) || 2) + x[1])) * 100) / 100;
            api("/api/setup/focus", "POST", { action: "lens", lens_position: lp }).then(function (r) {
              S.cfg.camera.focus = r.focus; S.focusLocked = true;
              $("fo-af-r").textContent = t("fo_af_done", { cm: fmtCm(lp), lp: lp.toFixed(2) });
              if (zq) { refreshZones(); } else if (!S.meter.on) { meterStart(); }
            }).catch(function (e) { notice(e.message, "err"); });
          });
        });
      }
      $("fo-meter").addEventListener("click", function () { if (S.meter.on) { meterStop(); } else { meterStart(); } });
      S.meter.peak = 0; S.meter.n = 0;
    },
    leave: function () { meterStop(); peakStop(); hqLiveStop(); liveStop(); },
    next: function () {
      var m = S.meter, atPeak = m.cur != null && m.peak > 0 && m.cur >= 0.9 * m.peak && m.n >= 3;
      var fc = (S.cfg.camera || {}).focus || {}, sw = S.q.sweep, z = S.q.zones;
      var zonesOk = z && z.status === "ok";
      var ok = S.feat.af ? S.focusLocked : (atPeak || zonesOk);
      var txt = sw && sw.message ? sw.message : S.feat.af ? (S.focusLocked ? t("fo_af_done", { cm: fmtCm(fc.lens_position), lp: num(fc.lens_position, 2) }) : "Focus not locked")
        : (atPeak || zonesOk ? T.fo_hq_ok + " " + T.fo_hq_lock : "Sharpness meter not at the peak");
      var res = sw ? (sw.status === "ok" ? "ok" : "warn") : ok ? "ok" : "warn";
      return Promise.resolve({ result: res, summary: txt,
        values: { af: !!S.feat.af, focus: fc, sharpness: m.cur, sharpness_peak: m.peak, samples: m.n,
          plant_height_cm: S.plantCm,
          sweep: sw ? { chosen_lens_position: sw.chosen_lens_position, best_lens_position: sw.best_lens_position,
            focus_distance_mm: sw.focus_distance_mm, dof: sw.dof, status: sw.status } : null,
          zones: z ? { rel: z.rel, status: z.status, tilt: z.tilt && z.tilt.status, haze: z.haze && z.haze.status } : null } });
    }
  };
  function runSweep() {
    var b = $("fo-sweep"), v = Number($("fo-plant").value);
    if (!(v >= 0 && v <= 80)) { $("fo-plant").setAttribute("aria-invalid", "true"); notice("Plant height: 0-80 cm.", "err"); return; }
    $("fo-plant").setAttribute("aria-invalid", "false");
    S.plantCm = v; b.disabled = true; peakStop();
    $("fo-sw-res").innerHTML = busyHtml(T.fo_sweeping);
    var body = { plant_height_mm: Math.round(v * 10) };
    var ch = (S.cfg.experiment || {}).camera_height_mm;
    if (ch) { body.camera_height_mm = ch; }
    qcall("focus_sweep", "POST", body).then(function (r) {
      if (r.status === "error") {
        S.q.sweep = null;
        $("fo-sw-res").innerHTML = "<div class='notice err'>" + esc(r.message) + "</div>"; setCheck("warn", r.message); return null;
      }
      if (r.status === "dark" || r.locked === false) {   /* nothing was moved or locked */
        S.q.sweep = null;
        var msg = r.status === "dark" ? T.fo_sw_dark : r.message + " " + T.fo_sw_nodetail;
        $("fo-sw-res").innerHTML = "<ul class='qlist'>" + qRow(T.fo_sweep, { status: r.status, message: msg, action: r.action }) + "</ul>";
        setCheck(r.status === "dark" ? "info" : "warn", msg);
        return refreshZones();
      }
      S.q.sweep = r;
      if (r.focus) { S.cfg.camera.focus = r.focus; S.focusLocked = true; }
      if ($("fo-af-r")) { $("fo-af-r").textContent = ""; }
      showSweep(r);
      return refreshZones();
    }).then(function () { if ($("fo-sweep")) { $("fo-sweep").disabled = false; } });
  }
  function showSweep(r) {
    if (!$("fo-sw-res")) { return; }
    var d = r.dof || {}, lp = r.chosen_lens_position;
    var dist = r.focus_distance_mm ? fmtMm(r.focus_distance_mm) : fmtCm(lp);
    var depth = d.sharp_to_mm_above_soil == null ? "" : d.sharp_from_mm_above_soil ? t("fo_depth", { from: fmtMm(d.sharp_from_mm_above_soil), to: fmtMm(d.sharp_to_mm_above_soil) })
      : t("fo_depth_soil", { to: fmtMm(d.sharp_to_mm_above_soil) });
    var k = r.status === "ok" ? "ok" : "warn";
    $("fo-sw-res").innerHTML = "<div class='notice " + k + "'>" + esc((k === "ok" ? T.ok : T.warn) + " " + r.message) + "</div>" +
      "<dl class='kv'><dt>" + esc(T.fo_set) + "</dt><dd>" + esc(t("fo_set_v", { cm: dist, lp: num(lp, 2) })) + "</dd></dl>" +
      (depth ? "<p class='big-line'>" + esc(depth) + "</p>" : "") + curveSvg(r);
    setCheck(k, r.message);
  }
  /* The zone grid as a result row + overlay; haze shown prominently above the picture. */
  function showZones() {
    var z = S.q.zones;
    if ($("fo-haze")) {
      $("fo-haze").innerHTML = z && z.haze && z.haze.status && z.haze.status !== "ok"
        ? "<div class='notice err big' role='alert'>" + ic("alert") + "<b>" + esc(T.fo_haze) + "</b><br>" + esc(z.haze.message) + "</div>" : "";
    }
    if (!$("fo-zones")) { return; }
    if (!z) { $("fo-zones").innerHTML = busyHtml(T.fq_working); return; }
    if (z.status === "error") { $("fo-zones").innerHTML = "<div class='notice warn'>" + esc(z.message) + "</div>"; return; }
    var lo = softest(z);
    $("fo-zones").innerHTML = "<ul class='qlist'>" + qRow(T.fq_sharp_t, zonesSummary(z),
      lo != null ? "<br><span class='small muted'>" + esc("Softest square: " + Math.round(lo * 100) + "% of the sharpest.") + "</span>" : "") + "</ul>";
    drawOverlay();
    if (!S.feat.af) { setCheck(z.status === "ok" ? "ok" : z.status === "dark" ? "info" : "warn", z.status === "ok" ? T.fo_hq_ok + " " + T.fo_hq_lock : (zonesSummary(z) || {}).message || z.message); }
  }
  function refreshZones() {
    return qcall("zones?grid=3").then(function (r) { if (r.status === "error") { S.q.zones = r; } showZones(); });
  }
  function hqLiveStart() {
    S.hqLive.on = true; if ($("fo-hq")) { $("fo-hq").textContent = T.fo_hq_stop; }
    (function tick() {
      if (!S.hqLive.on || STEP_IDS[S.i] !== "focus") { return; }
      refreshZones().then(function () { if (S.hqLive.on) { S.hqLive.timer = setTimeout(tick, 2000); } });
    })();
  }
  function hqLiveStop() {
    S.hqLive.on = false; clearTimeout(S.hqLive.timer);
    if ($("fo-hq")) { $("fo-hq").textContent = T.fo_hq_start; }
  }
  function meterStart() {
    S.meter.on = true;
    if ($("fo-meter")) { $("fo-meter").textContent = T.fo_meter_stop; }
    (function tick() {
      if (!S.meter.on || STEP_IDS[S.i] !== "focus") { return; }
      api("/api/setup/sharpness").then(function (r) {
        var v = r.sharpness != null ? r.sharpness : r.fom;
        if (v == null) { return; }
        var m = S.meter; m.cur = v; m.n++; m.peak = Math.max(m.peak, v);
        var pct = m.peak ? Math.round(v * 100 / m.peak) : 0;
        if (!$("fo-val")) { return; }
        $("fo-val").textContent = Math.round(v);
        $("fo-peak").textContent = T.fo_peak + " " + Math.round(m.peak) + (r.lens_position != null ? " · lens " + Number(r.lens_position).toFixed(2) : "");
        $("fo-fill").style.width = pct + "%";
        var at = pct >= 90 && m.n >= 3;
        var stTxt = at ? T.ok + " " + T.fo_at_peak + (S.feat.af ? "" : " " + T.fo_hq_lock) : m.n < 3 ? T.fo_measuring : t("fo_below_peak", { pct: pct });
        $("fo-state").textContent = stTxt;
        if (!S.feat.af) { setCheck(at ? "ok" : m.n < 3 ? "info" : "warn", at ? T.fo_hq_ok : stTxt); }
      }).catch(function () {}).then(function () { S.meter.timer = setTimeout(tick, 1200); });
    })();
  }
  function meterStop() {
    S.meter.on = false; clearTimeout(S.meter.timer);
    if ($("fo-meter")) { $("fo-meter").textContent = T.fo_meter_start; }
  }

  /* ---------------------------------------------------------------- 6 lights & dark-skip */
  STEPS.lights = {
    render: function (box) {
      var ah = S.activeHours || (S.cfg.schedule || {}).active_hours;
      box.innerHTML = "<h2>" + esc(T.l_h) + "</h2><p class='lead'>" + esc(T.l_lead) + "</p>" +
        "<button class='btn primary big' id='l-on'>" + esc(T.l_on) + "</button><p class='small' id='l-on-r'></p>" +
        "<button class='btn primary big' id='l-off' disabled>" + esc(T.l_off) + "</button>" +
        "<button class='btn big' id='l-off-skip' disabled>" + esc(T.l_off_skip) + "</button><p class='small' id='l-off-r'></p>" +
        "<div id='l-thr'></div>" +
        (hasQ("flicker") ? "<h3>" + esc(T.lf_h) + "</h3><p class='small'>" + esc(T.lf_lead) + "</p>" +
          "<button class='btn big' id='lf-btn' type='button'>" + esc(T.lf_btn) + "</button><div id='lf-res' aria-live='polite'></div>" : "") +
        "<h3><label class='chk'><input type='checkbox' id='l-sched'" + (ah ? " checked" : "") + "><span>" + esc(T.l_sched) + "</span></label></h3>" +
        "<div class='two'><div class='f'><label for='l-from'>" + esc(T.l_from) + "</label><input type='time' id='l-from' value='" + esc(ah ? ah[0] : "06:00") + "'></div>" +
        "<div class='f'><label for='l-until'>" + esc(T.l_until) + "</label><input type='time' id='l-until' value='" + esc(ah ? ah[1] : "22:00") + "'></div></div>" +
        "<p class='help'>" + esc(T.l_sched_h) + "</p>" + help(T.l_help);
      function sync() { var on = $("l-sched").checked; $("l-from").disabled = !on; $("l-until").disabled = !on; }
      $("l-sched").addEventListener("change", sync); sync();
      function rtxt(r) { return t("l_reading", { b: num(r.brightness, 0), lux: r.lux != null ? t("l_lux", { lux: num(r.lux, 1) }) : "" }); }
      function measure(phase) {
        var b = $(phase === "on" ? "l-on" : "l-off"); b.disabled = true;
        $("l-" + phase + "-r").textContent = T.working;
        return api("/api/setup/light", "POST", { phase: phase }).then(function (r) {
          S[phase] = r.reading;
          $("l-" + phase + "-r").textContent = rtxt(r.reading) + (phase === "off" ? " · " + T.l_then_on : "");
          if (phase === "on") { $("l-off").disabled = false; $("l-off-skip").disabled = false; }
          return thresholds();
        }).catch(function (e) { $("l-" + phase + "-r").textContent = e.message; }).then(function () { b.disabled = false; });
      }
      $("l-on").addEventListener("click", function () { measure("on"); });
      $("l-off").addEventListener("click", function () { measure("off"); });
      $("l-off-skip").addEventListener("click", function () { S.off = null; $("l-off-r").textContent = T.skipWarn.lights; thresholds(); });
      if (S.on) { $("l-on-r").textContent = rtxt(S.on); $("l-off").disabled = false; $("l-off-skip").disabled = false; }
      if (S.off) { $("l-off-r").textContent = rtxt(S.off); }
      if (S.on) { thresholds(); } else { setCheck("info", T.l_on); }
      if ($("lf-btn")) {
        $("lf-btn").addEventListener("click", runFlicker);
        if (S.q.flicker) { showFlicker(S.q.flicker); }
      }
    },
    next: function () {
      var ah = $("l-sched").checked ? [$("l-from").value, $("l-until").value] : null;
      if (ah && (!ah[0] || !ah[1])) { return Promise.reject(new Error("Enter both times, or untick the timer box.")); }
      S.activeHours = ah;
      if (!S.on) {
        return api("/api/config", "POST", { schedule: { active_hours: ah } }).then(function () {
          return { result: "warn", summary: "Light not measured; thresholds unchanged", values: { active_hours: ah } };
        });
      }
      return api("/api/setup/dark_skip", "POST", { on: S.on, off: S.off, apply: true, active_hours: ah }).then(function (r) {
        var th = r.thresholds;
        var txt = t("l_thr", { b: th.min_brightness, l: th.min_lux });
        return { result: th.ok ? "ok" : "warn", summary: txt + (th.warnings.length ? " " + th.warnings.join(" ") : ""),
          values: { on: S.on, off: S.off, thresholds: th, active_hours: ah } };
      });
    }
  };
  /* The exposure step 7 must keep: chosen in step 6, or (as the flicker check promises) the
     recommended one whenever flicker was detected. */
  function flickerSafe() {
    var f = S.q.flicker && S.q.flicker.status !== "error" ? S.q.flicker : null;
    if (S.flickerUs) { return { us: S.flickerUs, period: f && f.flicker_period_us }; }
    if (f && f.detected && f.recommended_exposure_us) { return { us: f.recommended_exposure_us, period: f.flicker_period_us }; }
    return null;
  }
  function runFlicker() {
    var b = $("lf-btn"); b.disabled = true;
    $("lf-res").innerHTML = busyHtml(T.lf_working);
    qcall("flicker", "POST", {}).then(function (r) {
      if (r.status === "error") { $("lf-res").innerHTML = "<div class='notice warn'>" + esc(r.message) + "</div>"; return; }
      showFlicker(r);
    }).then(function () { if ($("lf-btn")) { $("lf-btn").disabled = false; } });
  }
  function showFlicker(r) {
    if (!$("lf-res")) { return; }
    var rec = r.recommended_exposure_us, ms = rec ? String(Math.round(rec / 100) / 10) : "";
    var used = S.flickerUs && S.flickerUs === rec;
    $("lf-res").innerHTML = "<ul class='qlist'>" + qRow(T.lf_h, r) + "</ul>" +
      ((r.detected || r.exposure_flicker_safe === false) && rec && !used ? "<button class='btn " + (r.detected ? "primary " : "") + "big' id='lf-use' type='button'>" + esc(t("lf_use", { ms: ms })) + "</button>" : "") +
      (used ? "<div class='notice ok'>" + esc(T.ok + " " + t("lf_used", { ms: ms })) + "</div>" : "") +
      (used && S.flickerRatio && Math.abs(S.flickerRatio - 1) > 0.1 ? "<div class='notice warn'>" + esc(T.warn + " " + t(S.flickerRatio > 1 ? "lf_brighter" : "lf_darker",
        { pct: Math.round(Math.abs(S.flickerRatio - 1) * 100) })) + "</div>" : "");
    if ($("lf-use")) {
      $("lf-use").addEventListener("click", function () {
        var b = $("lf-use"); b.disabled = true;
        api("/api/setup/exposure", "POST", { exposure_time_us: rec, flicker_period_us: r.flicker_period_us || undefined }).then(function (x) {
          S.flickerUs = rec; S.flickerRatio = (x.flicker_safe || {}).brightness_ratio; S.cfg.camera.exposure = x.exposure; S.colour = null;   /* colour must be locked again with it */
          showFlicker(r);
        }).catch(function (e) { notice(e.message, "err"); b.disabled = false; });
      });
    }
  }
  function thresholds() {
    if (!S.on) { return Promise.resolve(); }
    return api("/api/setup/dark_skip", "POST", { on: S.on, off: S.off, apply: false }).then(function (r) {
      var th = r.thresholds; S.thr = th;
      var html = "<div class='notice " + (th.ok ? "ok" : "warn") + "'>" + esc((th.ok ? T.ok : T.warn) + " " + t("l_thr", { b: th.min_brightness, l: th.min_lux })) + "</div>" +
        th.warnings.map(function (w) { return "<p class='small'>" + esc(T.warn + " " + w) + "</p>"; }).join("");
      if ($("l-thr")) { $("l-thr").innerHTML = html; }
      setCheck(th.ok ? "ok" : "warn", t("l_thr", { b: th.min_brightness, l: th.min_lux }) + (th.warnings[0] ? " " + th.warnings[0] : ""));
    }).catch(function (e) { setCheck("warn", e.message); });
  }

  /* ---------------------------------------------------------------- 7 colour & exposure */
  STEPS.colour = {
    render: function (box) {
      var f = S.feat, aa = f.auto_adjust, modes = (f.auto_adjust_modes || {}).white_balance || [];
      var refOk = aa && modes.indexOf("reference") >= 0 && S.cfg.camera && S.cfg.camera.auto_adjust && S.cfg.camera.auto_adjust.reference_roi;
      var dailyOk = aa && modes.indexOf("daily") >= 0;
      box.innerHTML = "<h2>" + esc(T.c_h) + "</h2><p class='lead'>" + esc(T.c_lead) + "</p>" +
        "<p class='small'>" + esc(T.c_card) + "</p>" +
        "<label class='chk'><input type='checkbox' id='c-card'" + (S.card ? " checked" : "") + "><span>" + esc(T.c_card_chk) + "</span></label>" +
        (flickerSafe() ? "<p class='small'>" + esc(T.ok + " " + t("c_flicker_keep", { ms: Math.round(flickerSafe().us / 100) / 10 })) + "</p>" : "") +
        "<button class='btn primary big' id='c-btn'>" + esc(T.c_btn) + "</button>" +
        "<div id='c-res'></div>" +
        "<h3>" + esc(T.c_mode) + "</h3>" +
        radio("c-mode", "locked", T.c_locked, T.c_locked_d, S.mode === "locked", false) +
        radio("c-mode", "daily", T.c_daily, T.c_daily_d, S.mode === "daily", !dailyOk) +
        radio("c-mode", "reference", T.c_ref, T.c_ref_d, S.mode === "reference", !refOk) +
        (aa ? "" : "<p class='small muted'>" + esc(T.c_mode_na) + "</p>") + help(T.c_help);
      bindRadios("c-mode", function (v) { S.mode = v; });
      $("c-card").addEventListener("change", function () { S.card = $("c-card").checked; });
      $("c-btn").addEventListener("click", function () {
        var b = $("c-btn"); b.disabled = true; $("c-res").innerHTML = "<p class='small'>" + esc(T.working) + "</p>";
        var cb = { card: S.card }, fs = flickerSafe();
        if (fs) { cb.exposure_time_us = fs.us; if (fs.period) { cb.flicker_period_us = fs.period; } }   /* keep step 6's flicker-safe exposure time */
        api("/api/setup/colour", "POST", cb).then(function (r) {
          S.colour = r; S.cfg.camera.exposure = r.exposure; S.cfg.camera.white_balance = r.white_balance;
          showColour(r);
        }).catch(function (e) { $("c-res").innerHTML = "<div class='notice err'>" + esc(e.message) + "</div>"; setCheck("warn", e.message); })
          .then(function () { b.disabled = false; });
      });
      if (S.colour) { showColour(S.colour); } else { setCheck("info", T.c_lead); }
    },
    next: function () {
      var r = S.colour;
      var p = S.feat.auto_adjust || S.mode !== "locked" ? api("/api/setup/colour_mode", "POST", { mode: S.mode }) : Promise.resolve(null);
      return p.then(function () {
        if (!r) { return { result: "warn", summary: "Colour and exposure not locked in the wizard", values: { mode: S.mode } }; }
        return { result: r.good ? "ok" : "warn", summary: S.colourText || "", values: { method: r.method, mode: S.mode, card: S.card,
          exposure: r.exposure, white_balance: r.white_balance, clipped_high_pct: (r.check || {}).ClippedHighPct, clipped_low_pct: (r.check || {}).ClippedLowPct } };
      });
    }
  };
  function showColour(r) {
    var e = r.exposure || {}, w = r.white_balance || {}, c = r.check || {};
    var gains = (w.colour_gains || []).map(function (g) { return Number(g).toFixed(2); }).join(" / ");
    var txt = t("c_done", { us: e.exposure_time_us, gain: num(e.analogue_gain, 2), gains: gains });
    var unsettled = r.calibration && r.calibration.settled === false;
    var html = "<div class='notice " + (unsettled ? "warn" : "ok") + "'>" + esc((unsettled ? T.warn : T.ok) + " " + txt) + "</div>" +
      (unsettled ? "<p class='small'>" + esc(T.c_unsettled) + "</p>" : "") +
      (r.calibration && r.calibration.referenced === "card" ? "<p class='small'>" + esc(T.ok + " " + T.c_card_used) + "</p>" : "") +
      (r.calibration && r.calibration.warning ? "<div class='notice warn'>" + esc(T.warn + " " + r.calibration.warning) + "</div>" : "") +
      (r.flicker_safe && r.flicker_safe.brightness_ratio < 0.9 ? "<div class='notice warn'>" + esc(T.warn + " " + t("c_flicker_dark", { pct: Math.round((1 - r.flicker_safe.brightness_ratio) * 100) })) + "</div>" : "") +
      histSvg(c.Histogram, c.ClippedHighPct, c.ClippedLowPct) +
      "<p class='small'>" + esc(c.warning ? T.warn + " " + c.warning : T.ok + " " + T.c_clip_ok) +
      (c.ClippedHighPct != null ? " (" + Number(c.ClippedHighPct).toFixed(1) + "% / " + Number(c.ClippedLowPct).toFixed(1) + "%)" : "") + "</p>";
    $("c-res").innerHTML = html;
    S.colourText = txt + (c.warning ? " " + c.warning : "");
    setCheck(r.good ? "ok" : "warn", unsettled ? T.c_unsettled : (c.warning || (r.calibration && r.calibration.warning) || txt));
  }

  /* ---------------------------------------------------------------- 8 image quality */
  STEPS.quality = {
    render: function (box) {
      var f = S.feat, q = S.quality, rawAllowed = f.raw_allowed !== false;
      var res = (S.cfg.camera && S.cfg.camera.resolution) || [4608, 2592];
      var dng = Math.round(res[0] * res[1] * 2 / 1e6);
      var html = "<h2>" + esc(T.q_h) + "</h2>";
      if (f.averaging) {
        html += "<h3>" + esc(T.q_avg) + "</h3>" + [1, 2, 4, 8].map(function (n) {
          return radio("q-avg", String(n), T["q_avg_" + n], "", q.frames === n, false); }).join("") +
          "<p class='help'>" + esc(T.q_avg_h) + "</p>";
      }
      if (f.raw) {
        html += "<h3>RAW</h3><label class='chk'><input type='checkbox' id='q-raw'" + (q.raw && rawAllowed ? " checked" : "") + (rawAllowed ? "" : " disabled") + "><span>" + esc(T.q_raw) + "</span></label>" +
          "<p class='help'>" + esc(rawAllowed ? t("q_raw_h", { mb: dng }) : T.q_raw_na) + "</p>";
      }
      html += "<div class='f'><label for='q-jpeg'>" + esc(T.q_jpeg) + "</label><select id='q-jpeg'>" + [85, 90, 93, 95].concat([85, 90, 93, 95].indexOf(q.jpeg) < 0 ? [q.jpeg] : []).map(function (v) {
        return "<option value='" + v + "'" + (q.jpeg === v ? " selected" : "") + ">" + v + (v === 93 ? " (default)" : "") + "</option>"; }).join("") +
        "</select><span class='help'>" + esc(T.q_jpeg_h) + "</span></div><div id='q-impact'></div>";
      if (f.averaging && hasQ("noise")) { html = html.replace("<p class='help'>" + esc(T.q_avg_h) + "</p>", "<p class='help'>" + esc(T.q_avg_h) + "</p><div id='qn-res' aria-live='polite'></div>"); }
      if (hasQ("vibration")) {
        html += "<h3>" + esc(T.qv_h) + "</h3><p class='small'>" + esc(T.qv_lead) + "</p><button class='btn big' id='qv-btn' type='button'>" + esc(T.qv_btn) + "</button><div id='qv-res' aria-live='polite'></div>";
      }
      box.innerHTML = html;
      bindRadios("q-avg", function (v) { q.frames = Number(v); q.userSet = true; impact(); });
      if ($("qn-res")) { if (S.q.noise && S.q.noise.at && S.q.noiseInQuality) { showNoise(S.q.noise, false); } else { runNoise(); } }
      if ($("qv-btn")) {
        $("qv-btn").addEventListener("click", runVibration);
        if (S.q.vibration) { $("qv-res").innerHTML = "<ul class='qlist'>" + qRow(T.qv_h, S.q.vibration) + "</ul>"; }
      }
      if ($("q-raw")) { $("q-raw").addEventListener("change", function () { q.raw = $("q-raw").checked; impact(); }); }
      $("q-jpeg").addEventListener("change", function () { q.jpeg = Number($("q-jpeg").value); impact(); });
      impact();
    },
    next: function () {
      var f = S.feat, q = S.quality, cam = { jpeg_quality: q.jpeg };
      if (f.averaging) { cam.averaging = { frames: q.frames }; }
      if (f.raw) { cam.raw = { enabled: !!(q.raw && f.raw_allowed !== false), every_n: 1 }; }
      return api("/api/setup/apply", "POST", { step: "quality", patch: { camera: cam } }).then(function () {
        var p = S.qplan || {};
        return { result: p.fits === false ? "warn" : "ok", summary: S.qText || "", values: { camera: cam, fits: p.fits, mb_per_day: p.mb_per_day } };
      });
    }
  };
  function runNoise() {
    $("qn-res").innerHTML = busyHtml(T.qn_working);
    qcall("noise").then(function (r) {
      if (r.status === "error") { $("qn-res").innerHTML = "<div class='notice warn'>" + esc(r.message) + "</div>"; return; }
      S.q.noiseInQuality = true;   /* measured with this step's (locked) exposure */
      showNoise(r, true);
    });
  }
  /* The grain check pre-selects the recommended number of frames (already capped to this board's memory). */
  function showNoise(r, preselect) {
    if (!$("qn-res")) { return; }
    var n = Number(r.recommended_frames) || 0, extra = "";
    if (preselect && n && !S.quality.userSet && [1, 2, 4, 8].indexOf(n) >= 0 && S.quality.frames !== n) {
      S.quality.frames = n;
      var el = document.querySelector("input[name='q-avg'][value='" + n + "']");
      if (el) { el.checked = true; Array.prototype.forEach.call(document.querySelectorAll("input[name='q-avg']"), function (o) { o.parentNode.classList.toggle("on", o.checked); }); }
      impact();
      extra = t("qn_pre", { n: n === 1 ? T.q_avg_1.toLowerCase() : n + " frames" });
    }
    var st = { status: r.status, message: r.message, action: S.quality.frames >= n ? "" : r.action };
    $("qn-res").innerHTML = "<ul class='qlist'>" + qRow(T.qn_h, st, extra ? "<br><span class='small'>" + esc(T.ok + " " + extra) + "</span>" : "") + "</ul>" +
      (r.memory_ok === false ? "<p class='small'>" + esc(t("qn_mem", { n: n })) + (r.memory_note ? " " + esc(r.memory_note) : "") + "</p>" : "");
  }
  function runVibration() {
    var b = $("qv-btn"); b.disabled = true;
    $("qv-res").innerHTML = busyHtml(T.qv_working);
    qcall("vibration", "POST", {}).then(function (r) {
      $("qv-res").innerHTML = r.status === "error" ? "<div class='notice warn'>" + esc(r.message) + "</div>" : "<ul class='qlist'>" + qRow(T.qv_h, r) + "</ul>";
    }).then(function () { if ($("qv-btn")) { $("qv-btn").disabled = false; } });
  }
  function impact() {
    var q = S.quality;
    api("/api/setup/estimate", "POST", { days: S.exp.planned_days, interval_seconds: S.interval, active_hours: S.activeHours,
      raw_enabled: !!(q.raw && S.feat.raw && S.feat.raw_allowed !== false), jpeg_quality: q.jpeg }).then(function (r) {
      var p = r.plan; S.qplan = p;
      var med = p.medium && p.medium.medium === "usb" ? T.usbName : T.sdName;
      S.qText = t("q_impact", { per_day: fmtMb(p.mb_per_day), total: fmtMb(p.mb_needed), days: S.exp.planned_days, medium: med });
      var bad = p.fits === false;
      if ($("q-impact")) {
        $("q-impact").innerHTML = "<div class='notice " + (bad ? "err big" : "ok") + "'>" + esc((bad ? T.warn : T.ok) + " " + S.qText) + "</div>" +
          (bad ? "<p class='small'>" + esc(t("s_nofit", { left: fmtLeft(p.days_fit || 0), plan: S.exp.planned_days, need: fmtMb(p.mb_needed), have: fmtMb(p.usable_mb) })) + "</p>" : "");
      }
      setCheck(bad ? "warn" : "ok", S.qText);
    }).catch(function (e) { setCheck("warn", e.message); });
  }

  /* ---------------------------------------------------------------- 9 schedule */
  STEPS.schedule = {
    render: function (box) {
      var ah = S.activeHours;
      box.innerHTML = "<h2>" + esc(T.sc_h) + "</h2>" +
        "<div class='f'><label for='sc-int'>" + esc(T.sc_interval) + "</label><select id='sc-int'>" + intervalOptions(S.interval) + "</select></div>" +
        "<label class='chk'><input type='checkbox' id='sc-ah'" + (ah ? " checked" : "") + "><span>" + esc(T.sc_hours) + "</span></label>" +
        "<div class='two'><div class='f'><label for='sc-from'>" + esc(T.sc_from) + "</label><input type='time' id='sc-from' value='" + esc(ah ? ah[0] : "06:00") + "'></div>" +
        "<div class='f'><label for='sc-until'>" + esc(T.sc_until) + "</label><input type='time' id='sc-until' value='" + esc(ah ? ah[1] : "22:00") + "'></div></div>" +
        "<h3>" + esc(T.sc_start) + "</h3>" + radio("sc-start", "now", T.sc_now, "", S.start === "now", false) + radio("sc-start", "at", T.sc_at, "", S.start === "at", false) +
        "<div class='f' id='sc-at-w'><label for='sc-at'>" + esc(T.sc_at_l) + "</label><input type='datetime-local' id='sc-at' value='" + esc(S.startAt || localIso(new Date(Date.now() + 3600 * 1000))) + "'></div>" +
        "<div id='sc-sum'></div>" + help(T.sc_help);
      function sync() {
        var on = $("sc-ah").checked; $("sc-from").disabled = !on; $("sc-until").disabled = !on;
        $("sc-at-w").style.display = radioVal("sc-start") === "at" ? "" : "none";
        summary();
      }
      bindRadios("sc-start", function (v) { S.start = v; sync(); });
      ["sc-int", "sc-ah", "sc-from", "sc-until", "sc-at"].forEach(function (id) { $(id).addEventListener("change", sync); });
      sync();
    },
    next: function () {
      S.interval = Number($("sc-int").value) || 600;
      S.activeHours = $("sc-ah").checked ? [$("sc-from").value, $("sc-until").value] : null;
      S.start = radioVal("sc-start") || "now"; S.startAt = $("sc-at").value;
      if (S.start === "at" && (!S.startAt || new Date(S.startAt).getTime() <= Date.now())) {
        return Promise.reject(new Error("Pick a start time in the future."));
      }
      return api("/api/setup/apply", "POST", { step: "schedule", patch: { schedule: { interval_seconds: S.interval, active_hours: S.activeHours } } }).then(function () {
        return { result: S.splan && S.splan.fits === false ? "warn" : "ok", summary: S.sText || "",
          values: { interval_s: S.interval, active_hours: S.activeHours, start: S.start, start_at: S.start === "at" ? new Date(S.startAt).toISOString() : null } };
      });
    }
  };
  function summary() {
    var iv = Number($("sc-int").value) || 600, ah = $("sc-ah").checked ? [$("sc-from").value, $("sc-until").value] : null;
    var startMs = radioVal("sc-start") === "at" && $("sc-at").value ? new Date($("sc-at").value).getTime() : Date.now();
    var end = new Date(startMs + S.exp.planned_days * 86400000);
    api("/api/setup/estimate", "POST", { days: S.exp.planned_days, interval_seconds: iv, active_hours: ah }).then(function (r) {
      var p = r.plan; S.splan = p;
      S.sText = t("sc_summary", { photos: p.photos_total, per_day: Math.round(p.photos_per_day), total: fmtMb(p.mb_needed) });
      var bad = p.fits === false;
      if ($("sc-sum")) {
        $("sc-sum").innerHTML = "<p>" + esc(t("sc_end", { end: end.toLocaleDateString(), days: S.exp.planned_days })) + "</p>" +
          "<div class='notice " + (bad ? "err big" : "ok") + "'>" + esc((bad ? T.warn : T.ok) + " " + S.sText) + "</div>" +
          (bad ? "<p class='small'>" + esc(t("s_nofit", { left: fmtLeft(p.days_fit || 0), plan: S.exp.planned_days, need: fmtMb(p.mb_needed), have: fmtMb(p.usable_mb) })) + "</p>" : "");
      }
      setCheck(bad ? "warn" : "ok", S.sText);
    }).catch(function (e) { setCheck("warn", e.message); });
  }

  /* ---------------------------------------------------------------- 10 test & start */
  STEPS.start = {
    render: function (box) {
      var startTxt = S.start === "at" && S.startAt ? t("t_start_at", { when: new Date(S.startAt).toLocaleString() }) : T.t_start;
      box.innerHTML = "<h2>" + esc(T.t_h) + "</h2><p class='lead'>" + esc(T.t_lead) + "</p>" +
        "<section class='rc' id='rc' aria-labelledby='rc-h'></section>" +
        "<button class='btn big' id='t-btn'>" + esc(T.t_btn) + "</button><div id='t-res'></div>" +
        "<button class='btn primary big' id='t-start' style='margin-top:.8rem'>" + esc(startTxt) + "</button>";
      $("t-btn").addEventListener("click", testCapture);
      $("t-start").addEventListener("click", finish);
      if (S.test) { showTest(S.test); } else { setCheck("info", T.t_need_test); }
      S.fromCard = false;
      renderCard();
    },
    next: null
  };

  /* ---------------------------------------------------------------- report card (step 10) */
  function ok3(v, okAt, warnAt) { return v >= okAt ? "ok" : v >= warnAt ? "warn" : "bad"; }
  function fromQ(r) {   /* an /api/quality result as a card entry ("error" = not checked; "dark" = too dark to check) */
    if (!r || r.status === "error" || !r.status) { return null; }
    var st = r.status === "ok" || r.status === "warn" || r.status === "bad" || r.status === "dark" ? r.status : "warn";
    return { status: st, message: st === "dark" ? T.q_dark : r.message, action: r.action };
  }
  function cardChecks() {
    var c = {}, z = S.q.zones && S.q.zones.status !== "error" ? S.q.zones : null, sw = S.q.sweep, af = !!S.feat.af;
    var lo = softest(z);
    /* focus: the whole-tray sweep, else the zone grid (+ whether autofocus locked it) */
    if (sw) {
      var w = Math.max.apply(null, sw.worst && sw.worst.length ? sw.worst : [1]);
      c.focus = { status: sw.status === "ok" ? "ok" : "warn", message: sw.message,
        numbers: { chosen_lens_position: sw.chosen_lens_position, focus_distance_mm: sw.focus_distance_mm,
          sharp_to_mm_above_soil: (sw.dof || {}).sharp_to_mm_above_soil, softest_zone_at_chosen: Math.round(w * 100) / 100,
          plant_height_cm: S.plantCm } };
    } else if (lo != null || (af && S.focusLocked)) {
      var st = lo != null ? ok3(lo, 0.6, 0.35) : "ok";
      if (af && !S.focusLocked) { st = "warn"; }
      c.focus = { status: st, message: (af && S.focusLocked ? T.rc_focus_af + " " : af ? "Focus not locked. " : "") + (lo != null ? t("rc_focus_worst", { pct: Math.round(lo * 100) }) : ""),
        action: af && hasQ("focus_sweep") ? T.rc_focus_af_a : st !== "ok" ? "Re-run Focus (step 5)." : "",
        numbers: lo != null ? { softest_zone_rel: Math.round(lo * 1000) / 1000, lens_position: ((S.cfg.camera || {}).focus || {}).lens_position } : {} };
    }
    if (sw && sw.tilt) { c.tilt = { status: sw.tilt.status === "ok" ? "ok" : "warn", message: sw.tilt.message, numbers: { dioptres: sw.tilt.dioptres, method: "sweep" } }; }
    else if (z && z.tilt) { c.tilt = { status: z.tilt.status, message: z.tilt.message, numbers: { ratio: z.tilt.ratio, method: "zones" } }; }
    if (z && z.haze) { c.haze = { status: z.haze.status === "ok" ? "ok" : "warn", message: z.haze.message, numbers: { contrast: z.haze.contrast } }; }
    if (z && z.status === "dark") {   /* lights were off: sharpness, tilt and haze not judged */
      ["tilt", "haze"].forEach(function (n) { if (!c[n]) { c[n] = { status: "dark", message: T.q_dark, action: z.action, numbers: { mean_luma: z.mean_luma } }; } });
      if (!c.focus) { c.focus = { status: "dark", message: T.q_dark, action: z.action, numbers: { mean_luma: z.mean_luma } }; }
    }
    /* exposure: the existing clipping check (test photo, else the colour lock's check frame) */
    var md = S.test && S.test.record ? S.test.record.metadata || {} : null, ck = S.colour && S.colour.check;
    var hi = md && md.ClippedHighPct != null ? md.ClippedHighPct : ck ? ck.ClippedHighPct : null;
    var lw = md && md.ClippedLowPct != null ? md.ClippedLowPct : ck ? ck.ClippedLowPct : null;
    if (hi != null || lw != null) {
      hi = Number(hi) || 0; lw = Number(lw) || 0;
      var bad = hi > 5 || lw > 15, warn = hi > 1 || lw > 5;
      c.exposure = { status: bad ? "bad" : warn ? "warn" : "ok",
        message: warn ? "Clipping: " + hi.toFixed(1) + "% highlights, " + lw.toFixed(1) + "% shadows." : T.c_clip_ok,
        action: warn ? "Set colour & lock again (step 7) with the lights at their normal level." : "",
        numbers: { clipped_high_pct: hi, clipped_low_pct: lw, exposure_time_us: ((S.cfg.camera || {}).exposure || {}).exposure_time_us } };
    }
    var g = fromQ(S.q.glare); if (g) { g.numbers = { clipped_pct: S.q.glare.clipped_pct, blobs: (S.q.glare.blobs || []).length }; c.glare = g; }
    var e = fromQ(S.q.evenness); if (e) { e.numbers = { min_rel: S.q.evenness.min_rel, gradient_pct: S.q.evenness.gradient_pct, darkest: S.q.evenness.darkest }; c.evenness = e; }
    var fl = fromQ(S.q.flicker);
    if (fl && fl.status !== "dark") {
      var usedUs = S.flickerUs || (S.colour && S.colour.flicker_safe && S.colour.flicker_safe.exposure_time_us);
      if (usedUs) { fl.status = "ok"; fl.action = t("lf_used", { ms: Math.round(usedUs / 100) / 10 }); fl.message += " Flicker-safe exposure in use."; }
      fl.numbers = { detected: !!S.q.flicker.detected, banding_score: S.q.flicker.banding_score, frame_variation_pct: S.q.flicker.frame_variation_pct,
        recommended_exposure_us: S.q.flicker.recommended_exposure_us, flicker_safe_exposure_used: usedUs || null };
      c.flicker = fl;
    } else if (fl) { fl.numbers = { mean_luma: S.q.flicker.mean_luma }; c.flicker = fl; }
    var v = fromQ(S.q.vibration); if (v) { v.numbers = { shift_px_max: S.q.vibration.shift_px_max, in_full_res_px: S.q.vibration.in_full_res_px }; c.vibration = v; }
    var nz = fromQ(S.q.noise);
    if (nz && nz.status === "dark") { nz.numbers = { mean_luma: S.q.noise.mean_luma }; c.noise = nz; nz = null; }
    if (nz) {
      var rec = Number(S.q.noise.recommended_frames) || 1, fr = S.feat.averaging ? S.quality.frames : 1;
      if (fr >= rec && nz.status === "warn") { nz.status = "ok"; }
      nz.action = fr >= rec ? "" : "Set noise reduction to " + rec + " frames (step 8).";
      nz.message += " Noise reduction: " + (fr > 1 ? fr + " frames" : "off") + ".";
      nz.numbers = { noise_sigma: S.q.noise.noise_sigma, recommended_frames: rec, frames: fr, memory_ok: S.q.noise.memory_ok };
      c.noise = nz;
    }
    return c;
  }
  var CARD_ORDER = ["focus", "tilt", "haze", "exposure", "glare", "evenness", "flicker", "vibration", "noise"];
  var CARD_STEP = { focus: "focus", tilt: "framing", haze: "focus", exposure: "colour", glare: "framing", evenness: "framing",
                    flicker: "lights", vibration: "quality", noise: "quality" };
  /* How "Run" works for a check that was not done: inline where it is quick and changes nothing. */
  function cardRunnable(name) {
    if (name === "exposure") { return true; }
    if (name === "tilt" || name === "haze") { return hasQ("zones"); }
    if (name === "focus") { return !S.feat.af && hasQ("zones"); }   /* the sweep moves the lens: done in step 5 */
    if (name === "glare" || name === "evenness") { return hasQ("quick") || hasQ(name); }
    return hasQ(name);
  }
  function cardRun(name, btn) {
    btn.disabled = true; btn.innerHTML = "<span class='spin' aria-hidden='true'></span>" + esc(T.working);
    var p;
    if (name === "exposure") { testCapture(); return; }
    if (name === "tilt" || name === "haze" || name === "focus") { p = qcall("zones?grid=3").then(function (r) { if (r.status === "error") { notice(r.message, "warn"); } }); }
    else if ((name === "glare" || name === "evenness") && hasQ("quick")) {
      p = qcall("quick").then(function (r) { (["glare", "evenness", "noise"]).forEach(function (k) { if (r.checks && r.checks[k] && !S.q[k]) { S.q[k] = r.checks[k]; } });
        if (r.checks && r.checks[name]) { S.q[name] = r.checks[name]; } if (r.status === "error") { notice(r.message, "warn"); } });
    } else {
      p = qcall(name, name === "flicker" || name === "vibration" ? "POST" : "GET", name === "flicker" || name === "vibration" ? {} : undefined)
        .then(function (r) { if (r.status === "error") { notice(r.message, "warn"); } });
    }
    p.then(renderCard);
  }
  function renderCard() {
    var box = $("rc"); if (!box) { return; }
    var c = cardChecks(), look = 0, nc = 0;
    var rows = CARD_ORDER.map(function (name) {
      var r = c[name], st = r ? r.status : "not_checked", k = stKind(st);
      if (st === "warn" || st === "bad") { look++; } else if (st === "not_checked" || st === "dark") { nc++; }   /* too dark = not checked */
      var btn = st === "warn" || st === "bad" ? "<button type='button' class='btn small' data-fix='" + name + "' aria-label='" + esc(T.rc_fix + ": " + T.rc_names[name]) + "'>" + esc(T.rc_fix) + "</button>"
        : st === "not_checked" || st === "dark" ? (cardRunnable(name) ? "<button type='button' class='btn small' data-run='" + name + "' aria-label='" + esc(T.rc_run + ": " + T.rc_names[name]) + "'>" + esc(T.rc_run) + "</button>"
          : "<button type='button' class='btn small' data-fix='" + name + "' aria-label='" + esc(T.rc_run + ": " + T.rc_names[name]) + "'>" + esc(T.rc_run) + "</button>") : "";
      var line = r ? (r.action && st !== "ok" ? r.action : r.message) : name === "exposure" ? T.rc_take_test : "";
      return "<li class='rc-row'><span class='qdot " + k + "' aria-hidden='true'></span><span class='rc-t'><b>" + esc(T.rc_names[name]) +
        "</b> <span class='qword " + k + "'>" + esc(T.q_st[st]) + "</span>" + (line ? "<br><span class='rc-l'>" + esc(line) + "</span>" : "") + "</span>" + btn + "</li>";
    });
    var sum = look === 0 ? T.rc_all : look === 1 ? T.rc_1 : t("rc_n", { n: look });
    box.innerHTML = "<h3 id='rc-h'>" + ic("steps") + esc(T.rc_h) + "</h3>" +
      "<p class='rc-sum " + (look ? "warn" : "ok") + "' role='status'>" + esc((look ? T.warn : T.ok) + " " + sum) + (nc ? " · " + esc(t("rc_unchecked", { n: nc })) : "") + "</p>" +
      "<ul class='rc-list'>" + rows.join("") + "</ul><p class='hint'>" + esc(T.rc_never_block) + "</p>";
    Array.prototype.forEach.call(box.querySelectorAll("[data-fix]"), function (b) {
      b.addEventListener("click", function () { S.fromCard = true; show(STEP_IDS.indexOf(CARD_STEP[b.getAttribute("data-fix")])); }); });
    Array.prototype.forEach.call(box.querySelectorAll("[data-run]"), function (b) {
      b.addEventListener("click", function () { cardRun(b.getAttribute("data-run"), b); }); });
  }
  function cardPayload() {
    var c = cardChecks(), out = {};
    CARD_ORDER.forEach(function (n) {
      var r = c[n];
      out[n] = r ? { status: r.status, message: r.message || "", action: r.action || "", numbers: r.numbers || {} } : { status: "not_checked" };
    });
    return { checks: out };
  }
  function testCapture() {
    var b = $("t-btn"), go = $("t-start"); b.disabled = true; go.disabled = true; var tn = Math.max(1, Number((S.quality || {}).frames) || 1);
    $("t-res").innerHTML = "<p class='small' role='status'>" + esc(t("testWorking", { n: tn, s: Math.max(3, Math.round(2 + tn * 2)) })) + "</p>";
    api("/api/setup/test_capture", "POST", { phone_epoch_ms: Date.now() }).then(function (r) { S.test = r; showTest(r); renderCard(); })
      .catch(function (e) { $("t-res").innerHTML = "<div class='notice err'>" + esc(e.message) + "</div>"; setCheck("warn", e.message); })
      .then(function () { b.disabled = false; go.disabled = false; });
  }
  function showTest(r) {
    var rec = r.record || {}, m = rec.metadata || {}, L = T.t_meta;
    var rows = [
      [L.exp, m.ExposureTime != null ? m.ExposureTime + " µs" : null],
      [L.gain, m.AnalogueGain != null ? Number(m.AnalogueGain).toFixed(2) : null],
      [L.gains, m.ColourGains ? [].concat(m.ColourGains).map(function (g) { return Number(g).toFixed(2); }).join(" / ") : null],
      [L.focus, m.LensPosition != null ? Number(m.LensPosition).toFixed(2) + " (" + fmtCm(m.LensPosition) + ")" : null],
      [L.fom, m.FocusFoM != null ? m.FocusFoM : null],
      [L.bright, r.brightness != null ? Number(r.brightness).toFixed(0) + " / 255" : null],
      [L.medium, r.storage_medium === "usb" ? T.usbName : T.sdName],
      [L.raw, rec.raw_file ? T.yes + " (" + rec.raw_file + ")" : T.no]
    ].filter(function (x) { return x[1] != null; });
    $("t-res").innerHTML = (rec.thumb_url ? "<a href='" + esc(rec.full_url || rec.thumb_url) + "' target='_blank' rel='noopener'><img class='thumb' src='" + esc(rec.thumb_url) + "' alt='Test photo'></a>" : "") +
      "<dl class='kv'>" + rows.map(function (x) { return "<dt>" + esc(x[0]) + "</dt><dd>" + esc(x[1]) + "</dd>"; }).join("") + "</dl>" +
      (m.Histogram ? histSvg(m.Histogram, m.ClippedHighPct, m.ClippedLowPct) : "") +
      "<ul class='cl'>" + (r.checklist || []).map(function (c) {
        return "<li><span class='i " + (c.ok ? "ok" : "warn") + "'>" + (c.ok ? T.ok : T.warn) + "</span><span>" + esc(c.text) + "</span></li>"; }).join("") + "</ul>";
    setCheck(r.all_ok ? "ok" : "warn", r.all_ok ? T.t_all_ok : T.t_some_warn);
  }
  function finish() {
    if (!S.test && !confirm(T.t_no_test)) { return; }
    var b = $("t-start"); b.disabled = true;
    S.results.start = { result: S.test ? (S.test.all_ok ? "ok" : "warn") : "skipped", summary: S.test ? (S.test.all_ok ? T.t_all_ok : T.t_some_warn) : T.t_need_test,
      values: { checklist: S.test ? S.test.checklist : null } };
    api("/api/setup/step", "POST", { step: "start", result: S.results.start.result, summary: S.results.start.summary }).catch(function () {});
    var body = { start: S.start, results: S.results, report_card: cardPayload() };
    if (S.start === "at") { body.start_at = new Date(S.startAt).toISOString(); }
    api("/api/setup/finish", "POST", body).then(function (r) { S.pausedBySetup = false; done(r); })
      .catch(function (e) { notice(e.message, "err"); b.disabled = false; });
  }
  function done(r) {
    S.i = STEP_IDS.length;
    progress();
    $("prog-text").textContent = T.t_started;
    var u = (S.cfg.storage || {}).usb || {};
    var when = r.start && r.start.mode === "at" ? t("t_started_at", { when: new Date(r.start.start_utc).toLocaleString() }) : T.t_started;
    var cid = S.exp.camera_id || S.cfg.camera_id || "trellis-cam-01";
    $("step").innerHTML = "<h2>" + esc(T.ok + " " + when) + "</h2><p class='lead'>" + esc(T.t_done_lead) + "</p>" +
      "<p class='small muted' style='word-break:break-all'>" + esc(t("t_report", { paths: (r.report_paths || []).join(", ") })) + "</p>" +
      "<a class='btn big' href='/api/config/export' download>" + esc(T.t_export) + "</a>" +
      "<h3>" + esc(T.t_label_h) + "</h3><p class='small'>" + esc(T.t_label) + "</p>" +
      "<pre class='small'><code>camera_id,hotspot_ssid,experiment\n" + esc(cid) + ",Trellis-" + esc(cid) + "," + esc(S.exp.name || "") + "</code></pre>" +
      "<p class='small'><code>python hardware/label/make_labels.py cameras.csv -o labels_out</code></p>" +
      (S.feat.usb ? "<h3>" + esc(T.t_usb_h) + "</h3><p class='small'>" + esc(S.feat.usb_api ? T.t_usb_api : T.t_usb_noapi) + "</p>" : "") +
      "<div class='row' style='margin-top:.8rem'><a class='btn primary grow' href='/?nosetup=1'>" + esc(T.t_open) + "</a><a class='btn grow' href='/setup'>" + esc(T.t_rerun) + "</a></div>";
    setCheck("ok", when);
    notice("");
    $("back").style.display = "none"; $("skip").style.display = "none"; $("next").style.display = "none";
    window.scrollTo(0, 0);
  }

  /* ================================================================ navigation */
  function progress() {
    var n = STEP_IDS.length, i = Math.min(S.i, n - 1);
    $("prog-bar").style.width = Math.round(Math.min(S.i + 1, n) * 100 / n) + "%";
    $("prog").setAttribute("aria-valuenow", String(i + 1));
    $("prog-text").textContent = t("stepOf", { n: i + 1, total: n, name: T.names[STEP_IDS[i]] });
  }
  function show(i) {
    var cur = STEPS[STEP_IDS[S.i]];
    if (cur && cur.leave) { cur.leave(); }
    S.i = Math.max(0, Math.min(STEP_IDS.length - 1, i));
    var id = STEP_IDS[S.i];
    progress();
    setCheck(null); notice("");
    STEPS[id].render($("step"));
    stepIcon();
    if (S.fromCard && id !== "start") {
      $("notices").insertAdjacentHTML("beforeend", "<div class='notice info nbtn-row'><button type='button' class='btn' id='rc-back'>" + ic("steps") + esc(T.rc_back) + "</button></div>");
      $("rc-back").addEventListener("click", function () {
        var cur = STEPS[STEP_IDS[S.i]];
        if (cur.next) {   /* save this step (as Next does), then jump */
          Promise.resolve().then(cur.next).then(function (res) { return record(STEP_IDS[S.i], res); })
            .then(function () { show(STEP_IDS.length - 1); }, function (e) { notice(e.message, "err"); });
        } else { show(STEP_IDS.length - 1); }
      });
    }
    $("back").disabled = S.i === 0;
    $("next").style.display = STEPS[id].next ? "" : "none";
    $("skip").style.display = "";
    try { history.replaceState(null, "", "/setup?step=" + (S.i + 1)); } catch (e) { /* file:// etc. */ }
    window.scrollTo(0, 0);
    var h = $("step").querySelector("h2"); if (h) { h.setAttribute("tabindex", "-1"); h.focus({ preventScroll: true }); }
  }
  function record(id, res) {
    S.results[id] = res;
    /* a failed save is shown and the wizard stays on the step (the result must not be lost silently) */
    return api("/api/setup/step", "POST", { step: id, result: res.result, summary: res.summary, values: res.values });
  }
  $("next").addEventListener("click", function () {
    var id = STEP_IDS[S.i], step = STEPS[id];
    if (S.busy || !step.next) { return; }
    S.busy = true; var btn = $("next"); btn.disabled = true; btn.textContent = T.saving;
    Promise.resolve().then(step.next).then(function (res) {
      return record(id, res).then(function () { show(S.i + 1); });
    }).catch(function (e) { notice(e.message, "err"); setCheck("warn", e.message); })
      .then(function () { S.busy = false; btn.disabled = false; btn.textContent = T.next; });
  });
  $("back").addEventListener("click", function () { if (!S.busy && S.i > 0) { show(S.i - 1); } });
  $("skip").addEventListener("click", function () {
    var id = STEP_IDS[S.i], w = T.skipWarn[id];
    if (S.busy || !confirm(t("skipConfirm", { warn: w }))) { return; }
    S.busy = true;
    record(id, { result: "skipped", summary: w, values: {} }).then(function () {
      if (S.i === STEP_IDS.length - 1) { window.location.href = "/?nosetup=1"; return; }
      show(S.i + 1);
      notice(t("skipped", { warn: w }), "warn");
    }).catch(function (e) { notice(e.message, "err"); }).then(function () { S.busy = false; });
  });

  /* ================================================================ boot */
  function refresh() {
    return api("/api/setup/state").then(function (r) {
      S.st = r.status || {}; S.feat = r.features || {}; S.cfg = r.config || {}; S.rtcInfo = r.rtc; S.limits = r.limits;
      return r;
    });
  }
  function boot() {
    document.title = T.title; $("title").textContent = T.hdr; $("expert").textContent = T.expert;
    $("back").textContent = T.back; $("skip").textContent = T.skip; $("next").textContent = T.next;
    refresh().then(function (r) {
      var c = S.cfg, cam = c.camera || {}, sch = c.schedule || {}, exp = c.experiment || {};
      S.rerun = !!c.setup_completed || !!r.previous_report;
      S.prevWhen = r.previous_report && r.previous_report.written_utc ? new Date(r.previous_report.written_utc).toLocaleString() : "";
      S.exp = { camera_id: c.camera_id || "", name: exp.name || "", notes: exp.notes || "", operator: exp.operator || "",
        planned_days: exp.planned_days || 21 };
      S.interval = S.rerun ? (sch.interval_seconds || 600) : 600;
      S.activeHours = sch.active_hours || null;
      S.mode = cam.auto_adjust && cam.auto_adjust.white_balance && ["locked", "daily", "reference"].indexOf(cam.auto_adjust.white_balance) >= 0 ? cam.auto_adjust.white_balance : "locked";
      S.quality = S.rerun ? { frames: (cam.averaging || {}).frames || 1, raw: !!(cam.raw || {}).enabled, jpeg: cam.jpeg_quality || 93 }
        : { frames: 4, raw: true, jpeg: cam.jpeg_quality || 93 };   /* recommended for this user group */
      S.pausedBySetup = false;
      $("title").textContent = T.hdr + (c.camera_id ? " · " + c.camera_id : "");
      var m = /[?&]step=(\d+)/.exec(window.location.search);
      show(m ? Number(m[1]) - 1 : 0);
    }).catch(function (e) {
      $("step").innerHTML = "<div class='notice err'>" + esc(t("cannotReach", { msg: e.message })) + "</div><button class='btn big' onclick='location.reload()'>Retry</button>";
    });
  }
  boot();
})();
