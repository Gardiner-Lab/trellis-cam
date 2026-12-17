// Trellis-CAM Lite: pure logic (no Arduino / ESP-IDF headers).
//
// Everything here is plain C++17 so it builds and is unit-tested on the host
// (`pio test -e native`). The device code calls these helpers for the schedule,
// clock sanity checks, file names, CSV rows, exposure statistics and the focus score.
// Conventions match the Pi Trellis Cam (device/trellis_cam/capture.py) so the desktop
// dashboard / renderer can ingest Lite data unchanged.
#pragma once

#include <stddef.h>
#include <stdint.h>

#include <string>

namespace tl {

// ---------------------------------------------------------------------------- calendar
// Days since 1970-01-01 for a proleptic Gregorian date (H. Hinnant's algorithm).
int64_t days_from_civil(int64_t y, unsigned m, unsigned d);
void civil_from_days(int64_t z, int* y, unsigned* m, unsigned* d);

struct CivilTime {
  int year;
  int month;   // 1-12
  int day;     // 1-31
  int hour;    // 0-23
  int minute;  // 0-59
  int second;  // 0-59
  int wday;    // 0 = Sunday
};
// Broken-down time of `epoch + offset_s` (offset_s = local minus UTC, seconds).
CivilTime civil_at(int64_t epoch, int32_t offset_s);

// "2026-12-17T08:05:00Z"
std::string fmt_utc_iso(int64_t epoch);
// "2026-12-17T09:05:00+01:00" (local time with its UTC offset, like Python isoformat())
std::string fmt_local_iso(int64_t epoch, int32_t offset_s);
// "2026-12-17" (local date: the day folder, like the Pi)
std::string fmt_day(int64_t epoch, int32_t offset_s);
// "<camera_id>_20261217T080500Z" (UTC, like the Pi) - add ".jpg" / ".json"
std::string file_stem(const char* camera_id, int64_t epoch);

// ---------------------------------------------------------------------------- schedule
// "HH:MM" -> minutes after midnight; false on a bad value. Accepts "7:05" too (Pi regex).
bool parse_hhmm(const char* s, int* minutes);

struct ActiveHours {
  bool enabled = false;  // false: photos all day
  int start_min = 0;     // [start, end) in local minutes; may wrap midnight
  int end_min = 0;       // start == end: all day
};

// Local seconds-of-day inside the window? (Pi: in_active_hours, wraps midnight)
bool in_active_hours(int32_t local_sec_of_day, const ActiveHours& ah);
// Fraction of the day inside the window (1.0 = always).
double active_fraction(const ActiveHours& ah);

// UTC offset (seconds, local minus UTC) at a given UTC epoch. On the device this wraps
// localtime_r() with the phone's POSIX TZ rule; tests pass a fixed offset or a fake DST rule.
typedef int32_t (*OffsetFn)(int64_t epoch, void* ctx);

// First slot aligned to a multiple of `interval_s` since the epoch (like the Pi's next_slot,
// so cameras with the same interval shoot at the same instants) at or after `now`.
int64_t next_slot(int64_t now, int32_t interval_s);
// Next aligned slot at/after `now` inside the active hours; -1 if none within ~2 years.
int64_t next_capture_time(int64_t now, int32_t interval_s, const ActiveHours& ah,
                          OffsetFn offset, void* ctx);

// ---------------------------------------------------------------------------- clock
// The board has no RTC. Its clock comes from the phone (/api/time) or NTP; after a power cut
// it restarts from the last time saved in NVS ("estimated").
constexpr int64_t MIN_PLAUSIBLE_EPOCH = 1735689600;  // 2025-01-01T00:00:00Z
constexpr int64_t MAX_PLAUSIBLE_EPOCH = 4102444800;  // 2100-01-01T00:00:00Z
constexpr int64_t CLOCK_TOLERANCE_S = 5;             // phone vs camera: agree within this
constexpr int64_t CLOCK_MAX_AHEAD_S = 86400;         // a jump beyond this past the last photo needs a confirm

enum class ClockDecision {
  Set,               // set the clock to the phone's time
  AlreadyOk,         // within tolerance: nothing to do
  Implausible,       // phone clock before 2025 / after 2100: refuse
  NeedConfirmBack,   // would step the clock back (photos could sort out of order)
  NeedConfirmAhead,  // more than a day past the camera clock and its last photo
};
// clock_valid: the camera clock was set this boot (phone / NTP) or kept across a soft restart.
// An unset or estimated clock may move freely forward; a backward step always needs a confirm
// unless the clock was never set; a big forward jump needs a confirm when the clock is valid.
ClockDecision decide_clock(int64_t phone_s, int64_t now_s, bool clock_valid, bool clock_ever_set,
                           int64_t last_photo_s, bool confirm_back, bool confirm_ahead);
const char* clock_decision_name(ClockDecision d);

// ---------------------------------------------------------------------------- CSV
// The Pi's captures.csv header (capture.CSV_FIELDS + autoadjust.CSV_FIELDS), unchanged, so the
// desktop tools read Lite files like Pi files. The Lite fills a subset; the rest stay blank.
extern const char* const CAPTURE_CSV_FIELDS[];
extern const size_t CAPTURE_CSV_FIELD_COUNT;
extern const char* const EVENT_CSV_FIELDS[];
extern const size_t EVENT_CSV_FIELD_COUNT;
extern const char* const SKIP_CSV_FIELDS[];
extern const size_t SKIP_CSV_FIELD_COUNT;

std::string csv_header(const char* const* fields, size_t n);  // with trailing "\r\n"
// RFC 4180 quoting (as Python's csv module writes it: quote when , " CR or LF occur).
std::string csv_field(const std::string& v);

struct CaptureRow {
  int64_t epoch = 0;
  int32_t offset_s = 0;
  std::string file;      // "YYYY-MM-DD/<stem>.jpg" relative to the camera folder
  std::string trigger;   // schedule | manual | setup
  double clipped_high_pct = -1;  // < 0: blank
  std::string wb_mode;        // auto | manual
  std::string exposure_mode;  // auto | manual
};
std::string capture_csv_row(const CaptureRow& r);  // with "\r\n"
std::string event_csv_row(int64_t epoch, int32_t offset_s, const char* event,
                          const std::string& details_json);
std::string skip_csv_row(int64_t epoch, int32_t offset_s, const char* reason, double brightness);

// Minimal JSON string escaping (for hand-built JSON: events details, sidecars).
std::string json_escape(const std::string& s);

// ---------------------------------------------------------------------------- image statistics
struct LumaStats {
  double mean = 0;              // 0-255 (Rec.601 luma)
  double clipped_high_pct = 0;  // any channel >= 250
  double clipped_low_pct = 0;   // all channels <= 5
  uint32_t pixels = 0;
};
// From an RGB565 buffer (big-endian pixels as esp32-camera's jpg2rgb565 writes them when
// `swapped` is true; little-endian otherwise). Samples every `step`-th pixel.
LumaStats luma_stats_rgb565(const uint8_t* buf, int w, int h, bool swapped, int step = 1);

// Focus score: mean squared gradient (Tenengrad-like, central differences) of the luma in the
// central `roi_frac` of the frame, scaled so a sharp, textured scene reads in the hundreds.
// Comparable between frames of the same scene and size only (it is for "turn until highest").
double focus_score_rgb565(const uint8_t* buf, int w, int h, bool swapped, double roi_frac = 0.5);
double focus_score_gray(const uint8_t* gray, int w, int h, int stride, double roi_frac = 0.5);

// Dark skip: "brightness 4.2 < 10" or empty (like the Pi's dark_reason without lux).
std::string dark_reason(double brightness, bool enabled, double min_brightness);

// ---------------------------------------------------------------------------- storage estimate
struct StorageEstimate {
  double shots_per_day = 0;
  double mb_per_day = 0;
  double days_remaining = -1;  // -1: unknown
};
StorageEstimate storage_estimate(double free_mb, int32_t interval_s, const ActiveHours& ah,
                                 double avg_photo_bytes, double floor_mb);

// ---------------------------------------------------------------------------- names, passwords
// Same rule as the Pi's CAMERA_ID_RE, but at most 32 characters (it is also the hotspot name).
bool valid_camera_id(const char* s);
// "Trellis-LITE1" -> "trellis-lite1" (mDNS / DHCP host name: a-z 0-9 '-', max 32).
std::string hostname_from_id(const char* id);
// The product was renamed Trellis-CAM Light -> Trellis-CAM Lite. A stored name that starts with
// "Trellis-LIGHT" ("Trellis-LIGHT2", "Trellis-LIGHT2-lab") becomes "Trellis-LITE<rest>"; returns
// false (out untouched) for any other name, so a renamed camera is left alone.
bool rename_legacy_id(const char* id, std::string& out);
// WPA2 passphrase rule: 8-63 printable ASCII characters.
bool valid_wpa2_password(const char* s);
// Random password from an unambiguous alphabet (no 0/O, 1/l/I). `rnd` returns 32 random bits.
typedef uint32_t (*RandomFn)(void* ctx);
std::string make_password(size_t len, RandomFn rnd, void* ctx);
// A POSIX TZ string as the page builds it ("STD-1DST,M3.5.0/2,M10.5.0/3"): sane characters only.
bool valid_posix_tz(const char* s);

}  // namespace tl
