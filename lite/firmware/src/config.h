// Settings: defaults, NVS persistence, JSON (the /api/config shape follows the Pi's config
// names where they exist: schedule.interval_seconds, schedule.active_hours, schedule.skip_dark).
#pragma once

#include <Arduino.h>
#include <ArduinoJson.h>

#include "generated/build_info.h"
#include "logic/logic.h"

#ifndef TRELLIS_LITE_VERSION
#define TRELLIS_LITE_VERSION "0.1.0"
#endif

constexpr int32_t MIN_INTERVAL_S = 30;
constexpr int32_t MAX_INTERVAL_S = 86400;

struct Settings {
  char camera_id[33] = "Trellis-LITE1";
  // schedule
  bool enabled = false;  // timelapse running; false = paused / not started
  int32_t interval_s = 600;
  bool active_enabled = false;
  int active_start = 6 * 60;  // minutes, local
  int active_end = 22 * 60;
  bool skip_dark = true;
  float min_brightness = 10.0f;
  // camera (OV2640)
  char resolution[8] = "UXGA";  // UXGA SXGA XGA SVGA VGA
  int jpeg_quality = 10;        // 4-63, lower = better
  bool vflip = false;
  bool hmirror = false;
  int brightness = 0;  // -2..2
  int contrast = 0;
  int saturation = 0;
  bool awb = true;     // auto white balance
  int wb_mode = 0;     // 0 auto, 1 sunny, 2 cloudy, 3 office, 4 home
  bool awb_gain = true;
  bool aec = true;     // auto exposure
  int aec_value = 300; // 0-1200 (manual exposure)
  int ae_level = 0;    // -2..2
  bool aec2 = false;   // DSP night mode
  bool agc = true;     // auto gain
  int agc_gain = 0;    // 0-30 (manual gain)
  int gainceiling = 2; // 0..6 = 2x..128x
  bool lenc = true;    // lens shading correction
  int settle_frames = 2;  // frames thrown away before each photo (exposure / size change)
  bool flash_fill = false;  // the white LED on GPIO4 as fill light during photos (default OFF)
  int flash_duty = 30;      // % (it is very bright and hot)
  // device
  bool status_led = true;   // red LED on the back: blinks once per photo, fast on errors
  // network
  char ap_ssid[33] = "";    // empty: camera_id
  int ap_channel = 6;
  char ap_password[64] = "";
  char sta_ssid[33] = "";
  char sta_password[64] = "";
  // time zone (built by the phone's browser from its own zone)
  char tz_posix[64] = "UTC0";
  char tz_name[48] = "";
  // wizard
  bool setup_done = false;
};

extern Settings g_cfg;
extern SemaphoreHandle_t g_cfg_mutex;

void config_begin();          // load from NVS (creates the hotspot password on first boot)
bool config_save();           // write to NVS
bool config_first_boot();     // true if the password was generated this boot
// JSON details of the one-time Light -> Lite rename done at this boot ({"camera_id": {"from",
// "to"}, ...}), or "" if nothing was renamed. main.cpp logs it as a "camera_renamed" event.
const String& config_renamed();
const char* config_ap_ssid(); // effective hotspot name
std::string config_hostname();
tl::ActiveHours config_active_hours(const Settings& s);

// JSON views. `with_secrets` never sends passwords; it reports *_password_set instead.
void config_to_json(const Settings& s, JsonObject out);
// Apply a partial patch; returns false + message on invalid input (nothing changed then).
// `changed` lists top-level things that changed ("camera", "schedule", "network", "camera_id", ...)
bool config_apply_json(Settings& s, JsonObjectConst patch, String& err, String& changed);

// framesize helpers
int config_framesize(const char* res);  // FRAMESIZE_* or -1
void config_resolution_wh(const char* res, int* w, int* h);
