// Wall clock without an RTC: set from the phone (/api/time) or NTP (client Wi-Fi with
// internet); kept across soft restarts; after a power cut it restarts from the last time saved
// in NVS and is flagged "estimated" until a phone sets it again.
#pragma once

#include <Arduino.h>
#include <esp_system.h>

#include "logic/logic.h"

enum TimeSource : uint8_t {
  TS_UNSET = 0,      // never set: the timelapse waits
  TS_ESTIMATED = 1,  // restarted from the last saved time after a power cut (too early by the off time)
  TS_PHONE = 2,      // set from a phone's browser
  TS_NTP = 3,        // synchronised over the internet
};

void clock_begin(esp_reset_reason_t reason);
int64_t clock_now();
bool clock_usable();    // photos may be taken (phone, NTP or estimated)
bool clock_valid();     // phone or NTP (this boot, or kept across a soft restart)
bool clock_ever_set();  // a phone / NTP ever set it (NVS)
TimeSource clock_source();
const char* clock_source_name(TimeSource s);
int64_t clock_set_epoch();  // when the clock was last set (0: never)

void clock_apply_tz(const char* posix);
int32_t clock_offset_at(int64_t epoch);  // local minus UTC, seconds
int32_t tl_offset_fn(int64_t epoch, void* ctx);  // tl::OffsetFn wrapper

struct ClockSetResult {
  int http = 200;
  bool set = false;
  tl::ClockDecision decision = tl::ClockDecision::AlreadyOk;
  double drift_s = 0;
  String reason;
};
ClockSetResult clock_set_from_phone(int64_t epoch_ms, bool confirm_back, bool confirm_ahead, int64_t last_photo);
void clock_start_ntp();   // when the client Wi-Fi has an IP
void clock_persist();     // save the current time to NVS (each photo, every 10 min)
void clock_tick();        // call about once a second
