// Host unit tests for the Lite's pure logic: `pio test -e native` (needs a host g++).
#include <unity.h>

#include <math.h>
#include <string.h>

#include <string>
#include <vector>

#include "logic/logic.h"

using namespace tl;

void setUp() {}
void tearDown() {}

// ---------------------------------------------------------------- calendar / formatting

static void test_civil_roundtrip() {
  TEST_ASSERT_EQUAL_INT64(0, days_from_civil(1970, 1, 1));
  TEST_ASSERT_EQUAL_INT64(20439, days_from_civil(2025, 12, 17));
  for (int64_t d = -1000; d < 80000; d += 37) {
    int y;
    unsigned m, dd;
    civil_from_days(d, &y, &m, &dd);
    TEST_ASSERT_EQUAL_INT64(d, days_from_civil(y, m, dd));
  }
}

static void test_formats() {
  const int64_t t = 1797461100;  // 2026-12-16T22:45:00Z
  TEST_ASSERT_EQUAL_STRING("2026-12-16T22:45:00Z", fmt_utc_iso(t).c_str());
  TEST_ASSERT_EQUAL_STRING("2026-12-16T14:45:00-08:00", fmt_local_iso(t, -8 * 3600).c_str());
  TEST_ASSERT_EQUAL_STRING("2026-12-17T08:15:00+09:30", fmt_local_iso(t, 9 * 3600 + 1800).c_str());
  // the day folder is the LOCAL date, the file name is UTC (Pi convention)
  TEST_ASSERT_EQUAL_STRING("2026-12-17", fmt_day(t, 3600 * 2).c_str());
  TEST_ASSERT_EQUAL_STRING("2026-12-16", fmt_day(t, 0).c_str());
  TEST_ASSERT_EQUAL_STRING("Trellis-LITE1_20261216T224500Z", file_stem("Trellis-LITE1", t).c_str());
  CivilTime c = civil_at(t, 0);
  TEST_ASSERT_EQUAL_INT(3, c.wday);  // Wednesday
}

// ---------------------------------------------------------------- schedule

static void test_parse_hhmm() {
  int m = -1;
  TEST_ASSERT_TRUE(parse_hhmm("07:30", &m));
  TEST_ASSERT_EQUAL_INT(450, m);
  TEST_ASSERT_TRUE(parse_hhmm("7:05", &m));
  TEST_ASSERT_EQUAL_INT(425, m);
  TEST_ASSERT_TRUE(parse_hhmm("23:59", &m));
  TEST_ASSERT_FALSE(parse_hhmm("24:00", &m));
  TEST_ASSERT_FALSE(parse_hhmm("12:60", &m));
  TEST_ASSERT_FALSE(parse_hhmm("12:5", &m));
  TEST_ASSERT_FALSE(parse_hhmm("x", &m));
  TEST_ASSERT_FALSE(parse_hhmm("", &m));
  TEST_ASSERT_FALSE(parse_hhmm(nullptr, &m));
}

static void test_active_hours() {
  ActiveHours day{true, 6 * 60, 22 * 60};
  TEST_ASSERT_TRUE(in_active_hours(6 * 3600, day));
  TEST_ASSERT_FALSE(in_active_hours(22 * 3600, day));
  TEST_ASSERT_FALSE(in_active_hours(3 * 3600, day));
  ActiveHours night{true, 22 * 60, 6 * 60};  // wraps midnight
  TEST_ASSERT_TRUE(in_active_hours(23 * 3600, night));
  TEST_ASSERT_TRUE(in_active_hours(1 * 3600, night));
  TEST_ASSERT_FALSE(in_active_hours(12 * 3600, night));
  ActiveHours same{true, 300, 300};
  TEST_ASSERT_TRUE(in_active_hours(0, same));
  ActiveHours off{false, 0, 0};
  TEST_ASSERT_TRUE(in_active_hours(12345, off));
  TEST_ASSERT_EQUAL_DOUBLE(1.0, active_fraction(off));
  TEST_ASSERT_DOUBLE_WITHIN(1e-9, 16.0 / 24.0, active_fraction(day));
  TEST_ASSERT_DOUBLE_WITHIN(1e-9, 8.0 / 24.0, active_fraction(night));
}

static int32_t fixed_offset(int64_t, void* ctx) { return *static_cast<int32_t*>(ctx); }

// Fake DST: +1 h between two instants
struct Dst {
  int64_t on, off;
  int32_t std_off;
};
static int32_t dst_offset(int64_t t, void* ctx) {
  Dst* d = static_cast<Dst*>(ctx);
  return (t >= d->on && t < d->off) ? d->std_off + 3600 : d->std_off;
}

static void test_next_slot() {
  TEST_ASSERT_EQUAL_INT64(600, next_slot(1, 600));
  TEST_ASSERT_EQUAL_INT64(600, next_slot(600, 600));
  TEST_ASSERT_EQUAL_INT64(1200, next_slot(601, 600));
}

static void test_next_capture_time() {
  int32_t off = -5 * 3600;  // UTC-5
  ActiveHours ah{true, 8 * 60, 20 * 60};
  // 2026-12-16 06:00 local = 11:00Z
  const int64_t day0 = days_from_civil(2026, 12, 16) * 86400;
  int64_t now = day0 + 11 * 3600;
  int64_t t = next_capture_time(now, 600, ah, fixed_offset, &off);
  TEST_ASSERT_EQUAL_INT64(day0 + 13 * 3600, t);  // 08:00 local
  // inside the window: next aligned slot
  now = day0 + 15 * 3600 + 1;
  t = next_capture_time(now, 600, ah, fixed_offset, &off);
  TEST_ASSERT_EQUAL_INT64(day0 + 15 * 3600 + 600, t);
  // at 20:00 local (01:00Z next day) the window closed: next day 08:00 local
  now = day0 + 25 * 3600;
  t = next_capture_time(now, 600, ah, fixed_offset, &off);
  TEST_ASSERT_EQUAL_INT64(day0 + 24 * 3600 + 13 * 3600, t);
  // no active hours: every slot
  ActiveHours all{false, 0, 0};
  TEST_ASSERT_EQUAL_INT64(next_slot(now, 30), next_capture_time(now, 30, all, fixed_offset, &off));
  // odd interval (7 min) aligned to the epoch, still inside the window
  t = next_capture_time(day0 + 11 * 3600, 420, ah, fixed_offset, &off);
  TEST_ASSERT_TRUE(t >= day0 + 13 * 3600 && t < day0 + 13 * 3600 + 420);
  TEST_ASSERT_EQUAL_INT64(0, t % 420);
}

static void test_next_capture_dst() {
  // window 08:00-09:00 local; DST starts at 2026-03-08T07:00Z (02:00 local, UTC-5 -> UTC-4)
  const int64_t on = days_from_civil(2026, 3, 8) * 86400 + 7 * 3600;
  Dst d{on, on + 200 * 86400, -5 * 3600};
  ActiveHours ah{true, 8 * 60, 9 * 60};
  int64_t now = days_from_civil(2026, 3, 8) * 86400 + 5 * 3600;  // 00:00 local (EST)
  int64_t t = next_capture_time(now, 600, ah, dst_offset, &d);
  // 08:00 EDT = 12:00Z
  TEST_ASSERT_EQUAL_INT64(days_from_civil(2026, 3, 8) * 86400 + 12 * 3600, t);
}

// ---------------------------------------------------------------- clock

static void test_decide_clock() {
  const int64_t now = 1797461100;
  // implausible phone clocks
  TEST_ASSERT_EQUAL(ClockDecision::Implausible, decide_clock(1000, now, true, true, 0, true, true));
  TEST_ASSERT_EQUAL(ClockDecision::Implausible, decide_clock(MAX_PLAUSIBLE_EPOCH, now, false, false, 0, 1, 1));
  // never set: anything plausible is taken
  TEST_ASSERT_EQUAL(ClockDecision::Set, decide_clock(now, 100, false, false, 0, false, false));
  // agrees
  TEST_ASSERT_EQUAL(ClockDecision::AlreadyOk, decide_clock(now + 3, now, true, true, 0, false, false));
  // agrees but the clock is only estimated: set it (becomes "phone")
  TEST_ASSERT_EQUAL(ClockDecision::Set, decide_clock(now + 3, now, false, true, 0, false, false));
  // backwards needs a confirm
  TEST_ASSERT_EQUAL(ClockDecision::NeedConfirmBack, decide_clock(now - 60, now, true, true, 0, false, false));
  TEST_ASSERT_EQUAL(ClockDecision::Set, decide_clock(now - 60, now, true, true, 0, true, false));
  // behind the last photo needs a confirm even when the clock is estimated
  TEST_ASSERT_EQUAL(ClockDecision::NeedConfirmBack,
                    decide_clock(now + 100, now, false, true, now + 500, false, false));
  // a valid clock jumping 2 days ahead: confirm
  TEST_ASSERT_EQUAL(ClockDecision::NeedConfirmAhead,
                    decide_clock(now + 2 * 86400, now, true, true, now - 10, false, false));
  TEST_ASSERT_EQUAL(ClockDecision::Set, decide_clock(now + 2 * 86400, now, true, true, 0, false, true));
  // an estimated clock after a power cut: a big forward jump is expected
  TEST_ASSERT_EQUAL(ClockDecision::Set, decide_clock(now + 5 * 86400, now, false, true, now - 10, false, false));
  TEST_ASSERT_EQUAL_STRING("backwards", clock_decision_name(ClockDecision::NeedConfirmBack));
}

// ---------------------------------------------------------------- CSV

static int count_char(const std::string& s, char c) {
  int n = 0;
  bool q = false;
  for (char x : s) {
    if (x == '"') q = !q;
    if (x == c && !q) n++;
  }
  return n;
}

static void test_csv() {
  TEST_ASSERT_EQUAL_size_t(29, CAPTURE_CSV_FIELD_COUNT);
  std::string h = csv_header(CAPTURE_CSV_FIELDS, CAPTURE_CSV_FIELD_COUNT);
  TEST_ASSERT_EQUAL_STRING(
      "timestamp_utc,timestamp_local,file,trigger,exposure_time_us,analogue_gain,colour_gain_r,"
      "colour_gain_b,lens_position,lux,colour_temperature,sensor_temperature,clipped_high_pct,"
      "storage,volume_label,volume_uuid,migrated_utc,wb_mode,exposure_mode,focus_mode,patch_r,"
      "patch_g,patch_b,patch_error_pct,asshot_neutral_r,asshot_neutral_b,sharpness_drop_pct,"
      "wb_referenced,auto_adjust_changes\r\n",
      h.c_str());
  CaptureRow r;
  r.epoch = 1797461100;
  r.offset_s = -8 * 3600;
  r.file = "2026-12-16/Trellis-LITE1_20261216T224500Z.jpg";
  r.trigger = "schedule";
  r.clipped_high_pct = 0.25;
  r.wb_mode = "auto";
  r.exposure_mode = "auto";
  std::string row = capture_csv_row(r);
  TEST_ASSERT_EQUAL_INT(28, count_char(row, ','));
  TEST_ASSERT_EQUAL_STRING(
      "2026-12-16T22:45:00Z,2026-12-16T14:45:00-08:00,2026-12-16/Trellis-LITE1_20261216T224500Z.jpg,"
      "schedule,,,,,,,,,0.25,sd,,,,auto,auto,manual,,,,,,,,,\r\n",
      row.c_str());
  TEST_ASSERT_EQUAL_STRING("a", csv_field("a").c_str());
  TEST_ASSERT_EQUAL_STRING("\"a,b\"", csv_field("a,b").c_str());
  TEST_ASSERT_EQUAL_STRING("\"{\"\"k\"\": 1}\"", csv_field("{\"k\": 1}").c_str());
  std::string ev = event_csv_row(1797461100, 0, "clock_set", "{\"drift_seconds\": 3, \"source\": \"phone\"}");
  TEST_ASSERT_EQUAL_STRING(
      "2026-12-16T22:45:00Z,2026-12-16T22:45:00+00:00,clock_set,\"{\"\"drift_seconds\"\": 3, "
      "\"\"source\"\": \"\"phone\"\"}\"\r\n",
      ev.c_str());
  std::string sk = skip_csv_row(1797461100, 0, "brightness 4.2 < 10", 4.2);
  TEST_ASSERT_EQUAL_STRING("2026-12-16T22:45:00Z,2026-12-16T22:45:00+00:00,brightness 4.2 < 10,4.2,,,\r\n",
                           sk.c_str());
  TEST_ASSERT_EQUAL_STRING("a\\\"b\\\\c\\n", json_escape("a\"b\\c\n").c_str());
}

// ---------------------------------------------------------------- image statistics

static std::vector<uint8_t> make_rgb565(int w, int h, bool swapped, int (*f)(int, int)) {
  std::vector<uint8_t> b(static_cast<size_t>(w) * h * 2);
  for (int y = 0; y < h; y++)
    for (int x = 0; x < w; x++) {
      int v = f(x, y);  // gray 0..255
      uint16_t p = static_cast<uint16_t>(((v >> 3) << 11) | ((v >> 2) << 5) | (v >> 3));
      size_t i = (static_cast<size_t>(y) * w + x) * 2;
      if (swapped) {
        b[i] = p >> 8;
        b[i + 1] = p & 0xff;
      } else {
        b[i] = p & 0xff;
        b[i + 1] = p >> 8;
      }
    }
  return b;
}

static void test_luma_and_focus() {
  auto flat = make_rgb565(64, 48, true, [](int, int) { return 128; });
  LumaStats s = luma_stats_rgb565(flat.data(), 64, 48, true);
  TEST_ASSERT_DOUBLE_WITHIN(2.0, 128.0, s.mean);
  TEST_ASSERT_EQUAL_DOUBLE(0.0, s.clipped_high_pct);
  TEST_ASSERT_EQUAL_DOUBLE(0.0, focus_score_rgb565(flat.data(), 64, 48, true));

  auto white = make_rgb565(10, 10, false, [](int, int) { return 255; });
  s = luma_stats_rgb565(white.data(), 10, 10, false);
  TEST_ASSERT_DOUBLE_WITHIN(0.01, 100.0, s.clipped_high_pct);
  auto black = make_rgb565(10, 10, false, [](int, int) { return 0; });
  s = luma_stats_rgb565(black.data(), 10, 10, false);
  TEST_ASSERT_DOUBLE_WITHIN(0.01, 100.0, s.clipped_low_pct);
  TEST_ASSERT_DOUBLE_WITHIN(0.01, 0.0, s.mean);

  // a sharp checkerboard scores higher than a blurred (ramped) one
  auto sharp = make_rgb565(64, 48, true, [](int x, int y) { return ((x / 4 + y / 4) & 1) ? 220 : 30; });
  auto soft = make_rgb565(64, 48, true, [](int x, int y) {
    // smooth sinusoid of the same period
    return static_cast<int>(125 + 95 * sin(x * 3.14159 / 4) * sin(y * 3.14159 / 4));
  });
  double fs = focus_score_rgb565(sharp.data(), 64, 48, true);
  double fb = focus_score_rgb565(soft.data(), 64, 48, true);
  TEST_ASSERT_TRUE(fs > 0);
  TEST_ASSERT_TRUE(fs > fb * 1.5);
  // swapped flag matters (a wrong byte order would give a different, noisy luma)
  auto sharp_le = make_rgb565(64, 48, false, [](int x, int y) { return ((x / 4 + y / 4) & 1) ? 220 : 30; });
  TEST_ASSERT_DOUBLE_WITHIN(1e-6, fs, focus_score_rgb565(sharp_le.data(), 64, 48, false));
  // gray buffer version agrees with a gray image
  std::vector<uint8_t> g(64 * 48);
  for (int y = 0; y < 48; y++)
    for (int x = 0; x < 64; x++) g[y * 64 + x] = ((x / 4 + y / 4) & 1) ? 220 : 30;
  double fg = focus_score_gray(g.data(), 64, 48, 64);
  TEST_ASSERT_DOUBLE_WITHIN(fs * 0.10, fs, fg);  // RGB565 quantises 220/30 to 222/24
}

static void test_dark_reason() {
  TEST_ASSERT_EQUAL_STRING("brightness 4.2 < 10", dark_reason(4.2, true, 10).c_str());
  TEST_ASSERT_EQUAL_STRING("", dark_reason(40, true, 10).c_str());
  TEST_ASSERT_EQUAL_STRING("", dark_reason(1, false, 10).c_str());
}

static void test_storage_estimate() {
  ActiveHours all{false, 0, 0};
  StorageEstimate e = storage_estimate(1000.0, 600, all, 224000.0, 50.0);
  TEST_ASSERT_DOUBLE_WITHIN(1e-6, 144.0, e.shots_per_day);
  TEST_ASSERT_DOUBLE_WITHIN(0.01, 144.0 * 0.25, e.mb_per_day);
  TEST_ASSERT_DOUBLE_WITHIN(0.01, 950.0 / 36.0, e.days_remaining);
  ActiveHours half{true, 6 * 60, 18 * 60};
  e = storage_estimate(-1, 600, half, 224000.0, 50.0);
  TEST_ASSERT_DOUBLE_WITHIN(1e-6, 72.0, e.shots_per_day);
  TEST_ASSERT_EQUAL_DOUBLE(-1.0, e.days_remaining);
  e = storage_estimate(10.0, 600, all, 224000.0, 50.0);
  TEST_ASSERT_EQUAL_DOUBLE(0.0, e.days_remaining);
}

// ---------------------------------------------------------------- names

static uint32_t counter_rnd(void* ctx) {
  uint32_t* c = static_cast<uint32_t*>(ctx);
  *c = *c * 1664525u + 1013904223u;
  return *c;
}

static void test_names() {
  TEST_ASSERT_TRUE(valid_camera_id("Trellis-LITE1"));
  TEST_ASSERT_TRUE(valid_camera_id("a.b_c-d"));
  TEST_ASSERT_FALSE(valid_camera_id("-x"));
  TEST_ASSERT_FALSE(valid_camera_id("has space"));
  TEST_ASSERT_FALSE(valid_camera_id(""));
  TEST_ASSERT_FALSE(valid_camera_id("123456789012345678901234567890123"));  // 33
  TEST_ASSERT_EQUAL_STRING("trellis-lite1", hostname_from_id("Trellis-LITE1").c_str());
  TEST_ASSERT_EQUAL_STRING("lab-cam-2", hostname_from_id("lab_cam.2").c_str());
  TEST_ASSERT_EQUAL_STRING("trellis-lite", hostname_from_id("___").c_str());
  // one-time rename of boards flashed before the product became "Lite"
  std::string to = "untouched";
  TEST_ASSERT_TRUE(rename_legacy_id("Trellis-LIGHT1", to));
  TEST_ASSERT_EQUAL_STRING("Trellis-LITE1", to.c_str());
  TEST_ASSERT_TRUE(rename_legacy_id("Trellis-LIGHT3-lab", to));
  TEST_ASSERT_EQUAL_STRING("Trellis-LITE3-lab", to.c_str());
  TEST_ASSERT_TRUE(rename_legacy_id("Trellis-LIGHT", to));
  TEST_ASSERT_EQUAL_STRING("Trellis-LITE", to.c_str());
  TEST_ASSERT_TRUE(valid_camera_id(to.c_str()));
  to = "untouched";
  TEST_ASSERT_FALSE(rename_legacy_id("Trellis-LITE1", to));     // already renamed: idempotent
  TEST_ASSERT_FALSE(rename_legacy_id("trellis-light1", to));    // only the default spelling
  TEST_ASSERT_FALSE(rename_legacy_id("Lab-Trellis-LIGHT1", to)); // a user's own name is kept
  TEST_ASSERT_FALSE(rename_legacy_id("", to));
  TEST_ASSERT_FALSE(rename_legacy_id(nullptr, to));
  TEST_ASSERT_EQUAL_STRING("untouched", to.c_str());
  std::string longest;  // 32 characters stays valid (one shorter after the rename)
  TEST_ASSERT_TRUE(rename_legacy_id("Trellis-LIGHT1234567890123456789", longest));
  TEST_ASSERT_TRUE(valid_camera_id(longest.c_str()));
  TEST_ASSERT_TRUE(valid_wpa2_password("abcdefgh"));
  TEST_ASSERT_FALSE(valid_wpa2_password("short"));
  uint32_t seed = 42;
  std::string p = make_password(10, counter_rnd, &seed);
  TEST_ASSERT_EQUAL_size_t(10, p.size());
  TEST_ASSERT_TRUE(valid_wpa2_password(p.c_str()));
  for (char c : p) {
    TEST_ASSERT_TRUE(strchr("0O1lI", c) == nullptr);
  }
  std::string p2 = make_password(10, counter_rnd, &seed);
  TEST_ASSERT_TRUE(p != p2);
  TEST_ASSERT_TRUE(valid_posix_tz("STD5DST,M3.2.0/2,M11.1.0/2"));
  TEST_ASSERT_TRUE(valid_posix_tz("UTC0"));
  TEST_ASSERT_TRUE(valid_posix_tz("<+0530>-5:30"));
  TEST_ASSERT_FALSE(valid_posix_tz("a;rm"));
  TEST_ASSERT_FALSE(valid_posix_tz("5DST"));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_civil_roundtrip);
  RUN_TEST(test_formats);
  RUN_TEST(test_parse_hhmm);
  RUN_TEST(test_active_hours);
  RUN_TEST(test_next_slot);
  RUN_TEST(test_next_capture_time);
  RUN_TEST(test_next_capture_dst);
  RUN_TEST(test_decide_clock);
  RUN_TEST(test_csv);
  RUN_TEST(test_luma_and_focus);
  RUN_TEST(test_dark_reason);
  RUN_TEST(test_storage_estimate);
  RUN_TEST(test_names);
  return UNITY_END();
}
