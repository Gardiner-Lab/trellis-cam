// Trellis-CAM Lite: pure logic. See logic.h.
#include "logic.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

namespace tl {

// ---------------------------------------------------------------------------- calendar

int64_t days_from_civil(int64_t y, unsigned m, unsigned d) {
  y -= m <= 2;
  const int64_t era = (y >= 0 ? y : y - 399) / 400;
  const unsigned yoe = static_cast<unsigned>(y - era * 400);
  const unsigned doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
  const unsigned doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
  return era * 146097 + static_cast<int64_t>(doe) - 719468;
}

void civil_from_days(int64_t z, int* y, unsigned* m, unsigned* d) {
  z += 719468;
  const int64_t era = (z >= 0 ? z : z - 146096) / 146097;
  const unsigned doe = static_cast<unsigned>(z - era * 146097);
  const unsigned yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
  const int64_t yy = static_cast<int64_t>(yoe) + era * 400;
  const unsigned doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
  const unsigned mp = (5 * doy + 2) / 153;
  *d = doy - (153 * mp + 2) / 5 + 1;
  *m = mp < 10 ? mp + 3 : mp - 9;
  *y = static_cast<int>(yy + (*m <= 2));
}

static int64_t floor_div(int64_t a, int64_t b) {
  int64_t q = a / b;
  if ((a % b != 0) && ((a < 0) != (b < 0))) q--;
  return q;
}

CivilTime civil_at(int64_t epoch, int32_t offset_s) {
  const int64_t t = epoch + offset_s;
  const int64_t days = floor_div(t, 86400);
  const int64_t sod = t - days * 86400;
  CivilTime c{};
  unsigned m, d;
  civil_from_days(days, &c.year, &m, &d);
  c.month = static_cast<int>(m);
  c.day = static_cast<int>(d);
  c.hour = static_cast<int>(sod / 3600);
  c.minute = static_cast<int>((sod % 3600) / 60);
  c.second = static_cast<int>(sod % 60);
  int64_t wd = (days + 4) % 7;  // 1970-01-01 was a Thursday
  if (wd < 0) wd += 7;
  c.wday = static_cast<int>(wd);
  return c;
}

std::string fmt_utc_iso(int64_t epoch) {
  CivilTime c = civil_at(epoch, 0);
  char b[32];
  snprintf(b, sizeof b, "%04d-%02d-%02dT%02d:%02d:%02dZ", c.year, c.month, c.day, c.hour, c.minute,
           c.second);
  return b;
}

std::string fmt_local_iso(int64_t epoch, int32_t offset_s) {
  CivilTime c = civil_at(epoch, offset_s);
  const char sign = offset_s < 0 ? '-' : '+';
  const int32_t a = offset_s < 0 ? -offset_s : offset_s;
  char b[40];
  snprintf(b, sizeof b, "%04d-%02d-%02dT%02d:%02d:%02d%c%02d:%02d", c.year, c.month, c.day, c.hour,
           c.minute, c.second, sign, static_cast<int>(a / 3600), static_cast<int>((a % 3600) / 60));
  return b;
}

std::string fmt_day(int64_t epoch, int32_t offset_s) {
  CivilTime c = civil_at(epoch, offset_s);
  char b[16];
  snprintf(b, sizeof b, "%04d-%02d-%02d", c.year, c.month, c.day);
  return b;
}

std::string file_stem(const char* camera_id, int64_t epoch) {
  CivilTime c = civil_at(epoch, 0);
  char b[24];
  snprintf(b, sizeof b, "_%04d%02d%02dT%02d%02d%02dZ", c.year, c.month, c.day, c.hour, c.minute,
           c.second);
  return std::string(camera_id) + b;
}

// ---------------------------------------------------------------------------- schedule

bool parse_hhmm(const char* s, int* minutes) {
  if (!s) return false;
  while (*s == ' ') s++;
  int h = 0, m = 0, n = 0;
  if (!(s[0] >= '0' && s[0] <= '9')) return false;
  // ([01]?\d|2[0-3]):([0-5]\d)
  int i = 0;
  while (s[i] >= '0' && s[i] <= '9' && i < 2) h = h * 10 + (s[i++] - '0');
  if (s[i] != ':') return false;
  i++;
  for (n = 0; n < 2; n++) {
    if (!(s[i] >= '0' && s[i] <= '9')) return false;
    m = m * 10 + (s[i++] - '0');
  }
  while (s[i] == ' ') i++;
  if (s[i] != '\0') return false;
  if (h > 23 || m > 59) return false;
  *minutes = h * 60 + m;
  return true;
}

bool in_active_hours(int32_t local_sec_of_day, const ActiveHours& ah) {
  if (!ah.enabled) return true;
  const int32_t start = ah.start_min * 60, end = ah.end_min * 60;
  if (start == end) return true;
  if (start < end) return local_sec_of_day >= start && local_sec_of_day < end;
  return local_sec_of_day >= start || local_sec_of_day < end;
}

double active_fraction(const ActiveHours& ah) {
  if (!ah.enabled) return 1.0;
  int minutes = ((ah.end_min - ah.start_min) % 1440 + 1440) % 1440;
  return minutes == 0 ? 1.0 : minutes / 1440.0;
}

int64_t next_slot(int64_t now, int32_t interval_s) {
  if (interval_s <= 0) return now;
  int64_t q = floor_div(now, interval_s);
  int64_t t = q * interval_s;
  return t < now ? t + interval_s : t;
}

static int32_t sec_of_day(int64_t epoch, int32_t off) {
  int64_t t = epoch + off;
  int64_t r = t % 86400;
  if (r < 0) r += 86400;
  return static_cast<int32_t>(r);
}

int64_t next_capture_time(int64_t now, int32_t interval_s, const ActiveHours& ah, OffsetFn offset,
                          void* ctx) {
  int64_t t = next_slot(now, interval_s);
  if (!ah.enabled || ah.start_min == ah.end_min) return t;
  for (int i = 0; i < 2000; i++) {
    const int32_t off = offset ? offset(t, ctx) : 0;
    const int32_t sod = sec_of_day(t, off);
    if (in_active_hours(sod, ah)) return t;
    // jump to the next window start (local), then align again
    int32_t delta = ah.start_min * 60 - sod;
    if (delta <= 0) delta += 86400;
    int64_t start = t + delta;
    // a DST change between t and start shifts local time: correct once
    const int32_t off2 = offset ? offset(start, ctx) : 0;
    start -= (off2 - off);
    if (start <= t) start = t + 1;
    t = next_slot(start, interval_s);
  }
  return -1;
}

// ---------------------------------------------------------------------------- clock

ClockDecision decide_clock(int64_t phone_s, int64_t now_s, bool clock_valid, bool clock_ever_set,
                           int64_t last_photo_s, bool confirm_back, bool confirm_ahead) {
  if (phone_s < MIN_PLAUSIBLE_EPOCH || phone_s >= MAX_PLAUSIBLE_EPOCH) return ClockDecision::Implausible;
  if (!clock_ever_set && last_photo_s <= 0) return ClockDecision::Set;
  const int64_t drift = phone_s - now_s;
  const int64_t ad = drift < 0 ? -drift : drift;
  if (ad <= CLOCK_TOLERANCE_S) return clock_valid ? ClockDecision::AlreadyOk : ClockDecision::Set;
  // behind the last photo or the running clock: photos could sort out of order
  const int64_t newest = now_s > last_photo_s ? now_s : last_photo_s;
  if ((drift < -CLOCK_TOLERANCE_S || phone_s < last_photo_s) && !confirm_back)
    return ClockDecision::NeedConfirmBack;
  // a valid clock jumping more than a day ahead: is the phone's date right?
  // (an estimated clock after a power cut is expected to jump ahead: no confirm)
  if (clock_valid && phone_s > newest + CLOCK_MAX_AHEAD_S && !confirm_ahead)
    return ClockDecision::NeedConfirmAhead;
  return ClockDecision::Set;
}

const char* clock_decision_name(ClockDecision d) {
  switch (d) {
    case ClockDecision::Set: return "set";
    case ClockDecision::AlreadyOk: return "already_ok";
    case ClockDecision::Implausible: return "implausible";
    case ClockDecision::NeedConfirmBack: return "backwards";
    case ClockDecision::NeedConfirmAhead: return "forward";
  }
  return "?";
}

// ---------------------------------------------------------------------------- CSV

const char* const CAPTURE_CSV_FIELDS[] = {
    "timestamp_utc", "timestamp_local", "file", "trigger", "exposure_time_us", "analogue_gain",
    "colour_gain_r", "colour_gain_b", "lens_position", "lux", "colour_temperature",
    "sensor_temperature", "clipped_high_pct", "storage", "volume_label", "volume_uuid",
    "migrated_utc",
    // autoadjust.CSV_FIELDS
    "wb_mode", "exposure_mode", "focus_mode", "patch_r", "patch_g", "patch_b", "patch_error_pct",
    "asshot_neutral_r", "asshot_neutral_b", "sharpness_drop_pct", "wb_referenced",
    "auto_adjust_changes"};
const size_t CAPTURE_CSV_FIELD_COUNT = sizeof(CAPTURE_CSV_FIELDS) / sizeof(CAPTURE_CSV_FIELDS[0]);

const char* const EVENT_CSV_FIELDS[] = {"timestamp_utc", "timestamp_local", "event", "details"};
const size_t EVENT_CSV_FIELD_COUNT = 4;

const char* const SKIP_CSV_FIELDS[] = {"timestamp_utc",    "timestamp_local", "reason", "brightness",
                                       "lux", "exposure_time_us", "analogue_gain"};
const size_t SKIP_CSV_FIELD_COUNT = 7;

std::string csv_header(const char* const* fields, size_t n) {
  std::string s;
  for (size_t i = 0; i < n; i++) {
    if (i) s += ',';
    s += fields[i];
  }
  s += "\r\n";
  return s;
}

std::string csv_field(const std::string& v) {
  if (v.find_first_of(",\"\r\n") == std::string::npos) return v;
  std::string s = "\"";
  for (char c : v) {
    if (c == '"') s += '"';
    s += c;
  }
  s += '"';
  return s;
}

static std::string fmt_num(double v, int decimals) {
  char b[32];
  snprintf(b, sizeof b, "%.*f", decimals, v);
  // trim trailing zeros like Python's round() output does ("1.5", "0.0" -> "0.0")
  std::string s = b;
  if (s.find('.') != std::string::npos) {
    while (s.size() > 1 && s.back() == '0' && s[s.size() - 2] != '.') s.pop_back();
  }
  return s;
}

std::string capture_csv_row(const CaptureRow& r) {
  // index of each filled column in CAPTURE_CSV_FIELDS
  std::string cols[sizeof(CAPTURE_CSV_FIELDS) / sizeof(CAPTURE_CSV_FIELDS[0])];
  cols[0] = fmt_utc_iso(r.epoch);
  cols[1] = fmt_local_iso(r.epoch, r.offset_s);
  cols[2] = r.file;
  cols[3] = r.trigger;
  if (r.clipped_high_pct >= 0) cols[12] = fmt_num(r.clipped_high_pct, 3);
  cols[13] = "sd";
  cols[17] = r.wb_mode;
  cols[18] = r.exposure_mode;
  cols[19] = "manual";  // the OV2640 lens is focused by hand (turning the barrel)
  std::string s;
  for (size_t i = 0; i < CAPTURE_CSV_FIELD_COUNT; i++) {
    if (i) s += ',';
    s += csv_field(cols[i]);
  }
  s += "\r\n";
  return s;
}

std::string event_csv_row(int64_t epoch, int32_t offset_s, const char* event,
                          const std::string& details_json) {
  std::string s = fmt_utc_iso(epoch) + "," + fmt_local_iso(epoch, offset_s) + "," +
                  csv_field(event ? event : "") + "," + csv_field(details_json) + "\r\n";
  return s;
}

std::string skip_csv_row(int64_t epoch, int32_t offset_s, const char* reason, double brightness) {
  std::string s = fmt_utc_iso(epoch) + "," + fmt_local_iso(epoch, offset_s) + "," +
                  csv_field(reason ? reason : "") + "," + fmt_num(brightness, 2) + ",,,\r\n";
  return s;
}

std::string json_escape(const std::string& s) {
  std::string o;
  o.reserve(s.size() + 8);
  for (unsigned char c : s) {
    switch (c) {
      case '"': o += "\\\""; break;
      case '\\': o += "\\\\"; break;
      case '\n': o += "\\n"; break;
      case '\r': o += "\\r"; break;
      case '\t': o += "\\t"; break;
      default:
        if (c < 0x20) {
          char b[8];
          snprintf(b, sizeof b, "\\u%04x", c);
          o += b;
        } else {
          o += static_cast<char>(c);
        }
    }
  }
  return o;
}

// ---------------------------------------------------------------------------- image statistics

static inline void rgb565_px(const uint8_t* p, bool swapped, int* r, int* g, int* b) {
  const uint16_t v = swapped ? static_cast<uint16_t>((p[0] << 8) | p[1])
                             : static_cast<uint16_t>((p[1] << 8) | p[0]);
  const int r5 = (v >> 11) & 0x1f, g6 = (v >> 5) & 0x3f, b5 = v & 0x1f;
  *r = (r5 << 3) | (r5 >> 2);
  *g = (g6 << 2) | (g6 >> 4);
  *b = (b5 << 3) | (b5 >> 2);
}

static inline int luma8(int r, int g, int b) { return (r * 77 + g * 150 + b * 29) >> 8; }

LumaStats luma_stats_rgb565(const uint8_t* buf, int w, int h, bool swapped, int step) {
  LumaStats s;
  if (!buf || w <= 0 || h <= 0) return s;
  if (step < 1) step = 1;
  uint64_t sum = 0;
  uint32_t n = 0, hi = 0, lo = 0;
  for (int y = 0; y < h; y += step) {
    const uint8_t* row = buf + static_cast<size_t>(y) * w * 2;
    for (int x = 0; x < w; x += step) {
      int r, g, b;
      rgb565_px(row + x * 2, swapped, &r, &g, &b);
      sum += luma8(r, g, b);
      int mx = r > g ? (r > b ? r : b) : (g > b ? g : b);
      if (mx >= 250) hi++;
      if (mx <= 5) lo++;
      n++;
    }
  }
  s.pixels = n;
  if (n) {
    s.mean = static_cast<double>(sum) / n;
    s.clipped_high_pct = 100.0 * hi / n;
    s.clipped_low_pct = 100.0 * lo / n;
  }
  return s;
}

template <typename LumaAt>
static double tenengrad(int w, int h, double roi_frac, LumaAt luma) {
  if (w < 3 || h < 3) return 0;
  if (roi_frac <= 0 || roi_frac > 1) roi_frac = 1;
  int rw = static_cast<int>(w * roi_frac), rh = static_cast<int>(h * roi_frac);
  if (rw < 3) rw = 3;
  if (rh < 3) rh = 3;
  int x0 = (w - rw) / 2, y0 = (h - rh) / 2;
  if (x0 < 1) x0 = 1;
  if (y0 < 1) y0 = 1;
  int x1 = x0 + rw, y1 = y0 + rh;
  if (x1 > w - 1) x1 = w - 1;
  if (y1 > h - 1) y1 = h - 1;
  uint64_t acc = 0;
  uint32_t n = 0;
  for (int y = y0; y < y1; y++) {
    for (int x = x0; x < x1; x++) {
      const int gx = luma(x + 1, y) - luma(x - 1, y);
      const int gy = luma(x, y + 1) - luma(x, y - 1);
      acc += static_cast<uint64_t>(gx * gx + gy * gy);
      n++;
    }
  }
  return n ? static_cast<double>(acc) / n : 0.0;
}

double focus_score_rgb565(const uint8_t* buf, int w, int h, bool swapped, double roi_frac) {
  if (!buf) return 0;
  return tenengrad(w, h, roi_frac, [&](int x, int y) {
    int r, g, b;
    rgb565_px(buf + (static_cast<size_t>(y) * w + x) * 2, swapped, &r, &g, &b);
    return luma8(r, g, b);
  });
}

double focus_score_gray(const uint8_t* gray, int w, int h, int stride, double roi_frac) {
  if (!gray) return 0;
  return tenengrad(w, h, roi_frac,
                   [&](int x, int y) { return static_cast<int>(gray[static_cast<size_t>(y) * stride + x]); });
}

std::string dark_reason(double brightness, bool enabled, double min_brightness) {
  if (!enabled || brightness < 0) return "";
  if (brightness < min_brightness) {
    char b[64];
    snprintf(b, sizeof b, "brightness %.1f < %g", brightness, min_brightness);  // Python: f"{v:g}"
    return b;
  }
  return "";
}

// ---------------------------------------------------------------------------- storage estimate

StorageEstimate storage_estimate(double free_mb, int32_t interval_s, const ActiveHours& ah,
                                 double avg_photo_bytes, double floor_mb) {
  StorageEstimate e;
  if (interval_s < 1) interval_s = 1;
  e.shots_per_day = 86400.0 * active_fraction(ah) / interval_s;
  // photo + thumbnail (~25 kB) + sidecar (~1 kB) + CSV row
  const double per_shot_mb = (avg_photo_bytes + 26000.0) / 1e6;
  e.mb_per_day = e.shots_per_day * per_shot_mb;
  if (free_mb >= 0 && e.mb_per_day > 0) {
    double usable = free_mb - floor_mb;
    if (usable < 0) usable = 0;
    e.days_remaining = usable / e.mb_per_day;
  }
  return e;
}

// ---------------------------------------------------------------------------- names, passwords

bool valid_camera_id(const char* s) {
  if (!s || !*s) return false;
  size_t n = strlen(s);
  if (n > 32) return false;
  auto alnum = [](char c) {
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9');
  };
  if (!alnum(s[0])) return false;
  for (size_t i = 1; i < n; i++) {
    char c = s[i];
    if (!(alnum(c) || c == '.' || c == '_' || c == '-')) return false;
  }
  return true;
}

std::string hostname_from_id(const char* id) {
  std::string h;
  for (const char* p = id; p && *p && h.size() < 32; p++) {
    char c = *p;
    if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9'))) c = '-';
    if (c == '-' && (h.empty() || h.back() == '-')) continue;
    h += c;
  }
  while (!h.empty() && h.back() == '-') h.pop_back();
  if (h.empty()) h = "trellis-lite";
  return h;
}

bool rename_legacy_id(const char* id, std::string& out) {
  static const char kOld[] = "Trellis-LIGHT";
  static const size_t kOldLen = sizeof kOld - 1;
  if (!id || strncmp(id, kOld, kOldLen) != 0) return false;
  out = std::string("Trellis-LITE") + (id + kOldLen);
  return true;
}

bool valid_wpa2_password(const char* s) {
  if (!s) return false;
  size_t n = strlen(s);
  if (n < 8 || n > 63) return false;
  for (size_t i = 0; i < n; i++)
    if (s[i] < 0x20 || s[i] > 0x7e) return false;
  return true;
}

std::string make_password(size_t len, RandomFn rnd, void* ctx) {
  static const char alphabet[] = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  const uint32_t n = sizeof(alphabet) - 1;  // 56
  const uint32_t limit = 0xFFFFFFFFu - (0xFFFFFFFFu % n);  // rejection sampling: no modulo bias
  std::string s;
  while (s.size() < len) {
    uint32_t v = rnd(ctx);
    if (v >= limit) continue;
    s += alphabet[v % n];
  }
  return s;
}

bool valid_posix_tz(const char* s) {
  if (!s) return false;
  size_t n = strlen(s);
  if (n < 4 || n > 60) return false;
  for (size_t i = 0; i < n; i++) {
    char c = s[i];
    bool ok = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') ||
              c == ',' || c == '.' || c == '/' || c == ':' || c == '+' || c == '-' || c == '<' ||
              c == '>';
    if (!ok) return false;
  }
  // must start with a 3+ letter name (or <...>) followed by an offset
  return (s[0] == '<') || ((s[0] >= 'A' && s[0] <= 'Z') || (s[0] >= 'a' && s[0] <= 'z'));
}

}  // namespace tl
