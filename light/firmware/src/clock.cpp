#include "clock.h"

#include <Preferences.h>
#include <esp_sntp.h>
#include <sys/time.h>
#include <time.h>

#include "storage.h"

// Survives soft restarts (panic, watchdog, OTA, restart command) but not a power cut.
struct RtcClock {
  uint32_t magic;
  uint8_t source;
  int64_t set_epoch;
};
static RTC_NOINIT_ATTR RtcClock s_rtc;
static constexpr uint32_t RTC_MAGIC = 0x7E11C10C;

static TimeSource s_source = TS_UNSET;
static bool s_ever_set = false;
static int64_t s_set_epoch = 0;
static uint32_t s_last_persist_ms = 0;
static constexpr uint32_t PERSIST_EVERY_MS = 10 * 60 * 1000;

const char* clock_source_name(TimeSource s) {
  switch (s) {
    case TS_UNSET: return "unset";
    case TS_ESTIMATED: return "estimated";
    case TS_PHONE: return "phone";
    case TS_NTP: return "ntp";
  }
  return "?";
}

static void set_system_time(int64_t epoch, int32_t usec = 0) {
  struct timeval tv;
  tv.tv_sec = (time_t)epoch;
  tv.tv_usec = usec;
  settimeofday(&tv, nullptr);
}

int64_t clock_now() { return (int64_t)time(nullptr); }
bool clock_usable() { return s_source != TS_UNSET; }
bool clock_valid() { return s_source == TS_PHONE || s_source == TS_NTP; }
bool clock_ever_set() { return s_ever_set; }
TimeSource clock_source() { return s_source; }
int64_t clock_set_epoch() { return s_set_epoch; }

static void remember(TimeSource src) {
  s_source = src;
  s_rtc.magic = RTC_MAGIC;
  s_rtc.source = (uint8_t)src;
  s_rtc.set_epoch = s_set_epoch;
}

void clock_begin(esp_reset_reason_t reason) {
  Preferences p;
  p.begin("clock", true);
  int64_t last = p.getLong64("last", 0);
  s_ever_set = p.getBool("ever", false);
  p.end();
  const bool soft = reason == ESP_RST_SW || reason == ESP_RST_PANIC || reason == ESP_RST_INT_WDT ||
                    reason == ESP_RST_TASK_WDT || reason == ESP_RST_WDT || reason == ESP_RST_DEEPSLEEP;
  const int64_t now = clock_now();
  if (soft && s_rtc.magic == RTC_MAGIC && now >= tl::MIN_PLAUSIBLE_EPOCH && now >= last - 5) {
    // ESP-IDF keeps the system time across a soft restart: trust it with its old source
    s_set_epoch = s_rtc.set_epoch;
    remember((TimeSource)s_rtc.source);
  } else if (last >= tl::MIN_PLAUSIBLE_EPOCH && s_ever_set) {
    // power cut: continue from the last saved time (+ the boot); flagged until a phone sets it
    set_system_time(last + 2);
    s_set_epoch = 0;
    remember(TS_ESTIMATED);
  } else {
    remember(TS_UNSET);
  }
  s_last_persist_ms = millis();
}

void clock_apply_tz(const char* posix) {
  setenv("TZ", (posix && *posix) ? posix : "UTC0", 1);
  tzset();
}

int32_t clock_offset_at(int64_t epoch) {
  time_t t = (time_t)epoch;
  struct tm lt;
  localtime_r(&t, &lt);
  int64_t local = tl::days_from_civil(lt.tm_year + 1900, lt.tm_mon + 1, lt.tm_mday) * 86400 +
                  lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec;
  return (int32_t)(local - epoch);
}

int32_t tl_offset_fn(int64_t epoch, void*) { return clock_offset_at(epoch); }

void clock_persist() {
  if (s_source == TS_UNSET) return;
  Preferences p;
  if (!p.begin("clock", false)) return;
  p.putLong64("last", clock_now());
  if (s_ever_set) p.putBool("ever", true);
  p.end();
  s_last_persist_ms = millis();
}

static void mark_set(TimeSource src) {
  s_ever_set = true;
  s_set_epoch = clock_now();
  remember(src);
  clock_persist();
}

ClockSetResult clock_set_from_phone(int64_t epoch_ms, bool confirm_back, bool confirm_ahead, int64_t last_photo) {
  ClockSetResult r;
  struct timeval tv;
  gettimeofday(&tv, nullptr);
  const double now_f = tv.tv_sec + tv.tv_usec / 1e6;
  const int64_t phone_s = epoch_ms / 1000;
  r.drift_s = epoch_ms / 1000.0 - now_f;
  if (s_source == TS_NTP) {
    r.reason = "Clock is NTP-synchronised; not changed.";
    return r;
  }
  r.decision = tl::decide_clock(phone_s, (int64_t)now_f, clock_valid(), s_ever_set || s_source != TS_UNSET,
                                last_photo, confirm_back, confirm_ahead);
  switch (r.decision) {
    case tl::ClockDecision::Implausible:
      r.http = 400;
      r.reason = "Phone clock looks wrong; refusing to set.";
      return r;
    case tl::ClockDecision::AlreadyOk:
      r.reason = "Clock already within tolerance.";
      return r;
    case tl::ClockDecision::NeedConfirmBack:
      r.http = 409;
      r.reason = "This would set the camera clock back (before its clock or its last photo); confirm to set it.";
      return r;
    case tl::ClockDecision::NeedConfirmAhead:
      r.http = 409;
      r.reason = "The phone clock is more than a day ahead of the camera clock and its last photo; confirm to set it.";
      return r;
    case tl::ClockDecision::Set: break;
  }
  const TimeSource before = s_source;
  const int64_t old = (int64_t)now_f;
  set_system_time(epoch_ms / 1000, (int32_t)((epoch_ms % 1000) * 1000));
  mark_set(TS_PHONE);
  r.set = true;
  char b[96];
  snprintf(b, sizeof b, "Clock set from phone (was off by %+.0f s).", r.drift_s);
  r.reason = b;
  String d = String("{\"old_utc\": \"") + tl::fmt_utc_iso(old).c_str() + "\", \"new_utc\": \"" +
             tl::fmt_utc_iso(phone_s).c_str() + "\", \"drift_seconds\": " + String(r.drift_s, 3) +
             ", \"source\": \"phone\", \"previous_source\": \"" + clock_source_name(before) + "\"}";
  event_log("clock_set", d);
  return r;
}

static void on_ntp_sync(struct timeval*) {
  const TimeSource before = s_source;
  mark_set(TS_NTP);
  if (before != TS_NTP) {
    event_log("clock_set", String("{\"source\": \"ntp\", \"previous_source\": \"") + clock_source_name(before) +
                               "\", \"new_utc\": \"" + tl::fmt_utc_iso(clock_now()).c_str() + "\"}");
  }
}

void clock_start_ntp() {
  static bool started = false;
  if (started) return;
  started = true;
  sntp_set_time_sync_notification_cb(on_ntp_sync);
  configTzTime(getenv("TZ") ? getenv("TZ") : "UTC0", "pool.ntp.org", "time.google.com");
}

void clock_tick() {
  if (s_source != TS_UNSET && millis() - s_last_persist_ms > PERSIST_EVERY_MS) clock_persist();
}
