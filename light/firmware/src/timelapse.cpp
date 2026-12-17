#include "timelapse.h"

#include <Preferences.h>
#include <esp_task_wdt.h>
#include <img_converters.h>
#include <sys/stat.h>

#include "cam.h"
#include "clock.h"
#include "config.h"
#include "logic/logic.h"
#include "status_led.h"
#include "storage.h"

static uint8_t* s_capbuf = nullptr;  // PSRAM: the photo JPEG
static uint8_t* s_decbuf = nullptr;  // PSRAM: RGB565 decode (1/4-scale photo or a full VGA frame)
static constexpr size_t DEC_CAP = 640 * 480 * 2;
static SemaphoreHandle_t s_cap_mutex = nullptr;  // one capture pipeline at a time (+ s_decbuf)

static LastCapture s_last;
static int64_t s_next = 0;
static volatile bool s_kick = true;
static uint32_t s_photos_boot = 0, s_photos_total = 0, s_skipped = 0;
static double s_avg_bytes = 0;
static bool s_missed_logged = false;
static volatile bool s_stream_active = false;

static constexpr int64_t LATE_SLOT_TOLERANCE_S = 60;
static constexpr uint32_t REINIT_AFTER = 3;   // consecutive capture failures -> camera re-init
static constexpr uint32_t REBOOT_AFTER = 6;   // ... -> restart (at most once an hour, see below)

static RTC_NOINIT_ATTR uint32_t s_rtc_reboot_magic;
static RTC_NOINIT_ATTR int64_t s_rtc_reboot_epoch;

LastCapture timelapse_last() { return s_last; }
int64_t timelapse_next_epoch() { return s_next; }
uint32_t timelapse_photos_boot() { return s_photos_boot; }
uint32_t timelapse_photos_total() { return s_photos_total; }
uint32_t timelapse_skipped_dark() { return s_skipped; }
double timelapse_avg_bytes() { return s_avg_bytes > 0 ? s_avg_bytes : 230000.0; }
void timelapse_kick() { s_kick = true; }
void timelapse_set_stream_active(bool on) { s_stream_active = on; }

String timelapse_blocker() {
  SdInfo sd = storage_info();
  if (!cam_ok()) return String("Camera not working: ") + cam_error();
  if (!sd.mounted) return sd.error[0] ? String(sd.error) + " - insert a FAT32 microSD card" : "No microSD card";
  if (sd.full) return "microSD card is full - copy the photos off and delete them";
  if (!clock_usable()) return "The camera clock is not set - open the page on your phone to set it";
  return "";
}

const char* timelapse_state() {
  if (!cam_ok()) return "camera_error";
  if (!g_cfg.enabled) return "paused";
  SdInfo sd = storage_info();
  if (!sd.mounted) return "no_card";
  if (sd.full) return "card_full";
  if (!clock_usable()) return "waiting_clock";
  return "running";
}

static void maybe_reboot_for_camera() {
  const int64_t now = clock_now();
  if (s_rtc_reboot_magic == 0xCA3E0001 && now > 0 && now - s_rtc_reboot_epoch < 3600) {
    // restarted for the camera less than an hour ago: keep running (status shows the error)
    return;
  }
  s_rtc_reboot_magic = 0xCA3E0001;
  s_rtc_reboot_epoch = now;
  event_log("restart", "{\"reason\": \"camera_failures\"}");
  events_flush();
  delay(300);
  ESP.restart();
}

static void on_capture_failure(const char* why) {
  cam_note_result(false);
  uint32_t n = cam_consecutive_failures();
  event_log("capture_failed", String("{\"error\": \"") + why + "\", \"consecutive\": " + n + "}");
  if (n >= REBOOT_AFTER) {
    maybe_reboot_for_camera();
  } else if (n >= REINIT_AFTER) {
    cam_lock();
    cam_reinit("capture_failures");
    cam_unlock();
  }
}

static String json_num(double v, int d) { return v < 0 ? String("null") : String(v, d); }

CaptureResult timelapse_capture(const char* trigger, bool apply_dark_skip) {
  CaptureResult r;
  if (xSemaphoreTake(s_cap_mutex, pdMS_TO_TICKS(15000)) != pdTRUE) {
    r.http = 503;
    r.error = "Camera busy";
    return r;
  }
  const uint32_t t0 = millis();
  Settings cfg;
  xSemaphoreTake(g_cfg_mutex, portMAX_DELAY);
  cfg = g_cfg;
  xSemaphoreGive(g_cfg_mutex);

  String blk = timelapse_blocker();
  if (blk.length()) {
    r.http = 409;
    r.error = blk;
    xSemaphoreGive(s_cap_mutex);
    return r;
  }
  const int fs = config_framesize(cfg.resolution);
  int w = 0, h = 0;
  size_t n = 0;
  int64_t epoch = 0;
  if (!cam_lock_timeout(10000)) {
    r.http = 503;
    r.error = "Camera busy";
    xSemaphoreGive(s_cap_mutex);
    return r;
  }
  if (cfg.flash_fill) {
    flash_set(true, cfg.flash_duty);
    delay(150);
  }
  for (int attempt = 0; attempt < 2 && n == 0; attempt++) {
    n = cam_grab_copy(fs, cfg.jpeg_quality, cfg.settle_frames, s_capbuf, CAM_JPEG_CAP, &w, &h);
    epoch = clock_now();
    if (n == 0) delay(100);
  }
  if (cfg.flash_fill) flash_set(false, 0);
  cam_unlock();
  if (n == 0) {
    on_capture_failure("no frame");
    r.http = 500;
    r.error = "The camera returned no picture";
    xSemaphoreGive(s_cap_mutex);
    return r;
  }
  cam_note_result(true);

  // 1/4-scale decode: brightness / clipping and the thumbnail (400x300 from UXGA)
  int tw = w / 4, th = h / 4;
  tl::LumaStats st;
  bool dec = jpg2rgb565_bounded(s_capbuf, n, s_decbuf, DEC_CAP, JPEG_IMAGE_SCALE_1_4);
  if (dec) st = tl::luma_stats_rgb565(s_decbuf, tw, th, true, 2);
  const int32_t off = clock_offset_at(epoch);
  LastCapture rec;
  rec.epoch = epoch;
  strlcpy(rec.trigger, trigger, sizeof rec.trigger);
  strlcpy(rec.time_source, clock_source_name(clock_source()), sizeof rec.time_source);
  rec.brightness = dec ? st.mean : -1;
  rec.clipped_high = dec ? st.clipped_high_pct : -1;
  rec.width = w;
  rec.height = h;

  const String camdir = storage_cam_dir();
  std::string reason = dec ? tl::dark_reason(st.mean, cfg.skip_dark && apply_dark_skip, cfg.min_brightness) : "";
  if (!reason.empty()) {
    rec.skipped = true;
    strlcpy(rec.reason, reason.c_str(), sizeof rec.reason);
    storage_mkdirs(camdir);
    storage_append_csv(camdir + "/skipped.csv", tl::csv_header(tl::SKIP_CSV_FIELDS, tl::SKIP_CSV_FIELD_COUNT),
                       tl::skip_csv_row(epoch, off, reason.c_str(), st.mean));
    s_skipped++;
    rec.valid = true;
    rec.ms_taken = millis() - t0;
    s_last = rec;
    r.ok = true;
    r.skipped = true;
    r.rec = rec;
    Serial.printf("[photo] skipped dark slot (%s)\n", reason.c_str());
    xSemaphoreGive(s_cap_mutex);
    return r;
  }

  const std::string day = tl::fmt_day(epoch, off);
  std::string stem = tl::file_stem(cfg.camera_id, epoch);
  const String daydir = camdir + "/" + day.c_str();
  const String thumbdir = camdir + "/.thumbs/" + day.c_str();
  bool ok = storage_mkdirs(daydir) && storage_mkdirs(thumbdir);
  if (ok) {
    struct stat sst;
    int k = 1;
    while (stat((daydir + "/" + stem.c_str() + ".jpg").c_str(), &sst) == 0 && k < 50) {
      k++;  // only if the clock went backwards / two photos in one second
      stem = tl::file_stem(cfg.camera_id, epoch) + "_" + std::to_string(k);
    }
    ok = storage_write_file(daydir + "/" + stem.c_str() + ".jpg", s_capbuf, n);
  }
  if (!ok) {
    r.http = 500;
    r.error = String("Saving to the microSD card failed: ") + storage_info().error;
    event_log("capture_failed", String("{\"error\": \"sd_write\"}"));
    xSemaphoreGive(s_cap_mutex);
    return r;
  }
  const std::string rel = day + "/" + stem + ".jpg";
  // thumbnail (best effort)
  if (dec) {
    uint8_t* tj = nullptr;
    size_t tlen = 0;
    if (fmt2jpg(s_decbuf, (size_t)tw * th * 2, tw, th, PIXFORMAT_RGB565, 80, &tj, &tlen) && tj) {
      storage_write_file(thumbdir + "/" + stem.c_str() + ".jpg", tj, tlen);
    }
    if (tj) free(tj);
  }
  // sidecar JSON (the desktop tools read timestamp_utc / timestamp_local / trigger / resolution from it)
  String side;
  side.reserve(1200);
  side += "{\n  \"camera_id\": \"" + String(tl::json_escape(cfg.camera_id).c_str()) + "\",\n";
  side += "  \"file\": \"" + String(stem.c_str()) + ".jpg\",\n";
  side += "  \"trigger\": \"" + String(trigger) + "\",\n";
  side += "  \"timestamp_utc\": \"" + String(tl::fmt_utc_iso(epoch).c_str()) + "\",\n";
  side += "  \"timestamp_local\": \"" + String(tl::fmt_local_iso(epoch, off).c_str()) + "\",\n";
  side += "  \"timestamp_unix\": " + String((double)epoch, 0) + ",\n";
  side += "  \"time_source\": \"" + String(rec.time_source) + "\",\n";
  side += "  \"ntp_synced\": " + String(clock_source() == TS_NTP ? "true" : "false") + ",\n";
  side += "  \"timezone\": \"" + String(tl::json_escape(cfg.tz_name).c_str()) + "\",\n";
  side += "  \"hostname\": \"" + String(config_hostname().c_str()) + "\",\n";
  side += "  \"device\": \"Trellis-CAM Light\",\n";
  side += "  \"software_version\": \"light-" TRELLIS_LIGHT_VERSION "\",\n";
  side += "  \"resolution\": [" + String(w) + ", " + String(h) + "],\n";
  side += "  \"settings\": {\"resolution\": \"" + String(cfg.resolution) + "\", \"jpeg_quality\": " +
          cfg.jpeg_quality + ", \"awb\": " + (cfg.awb ? "true" : "false") + ", \"wb_mode\": " + cfg.wb_mode +
          ", \"aec\": " + (cfg.aec ? "true" : "false") + ", \"aec_value\": " + cfg.aec_value +
          ", \"ae_level\": " + cfg.ae_level + ", \"agc\": " + (cfg.agc ? "true" : "false") +
          ", \"agc_gain\": " + cfg.agc_gain + ", \"brightness\": " + cfg.brightness + ", \"contrast\": " +
          cfg.contrast + ", \"saturation\": " + cfg.saturation + ", \"vflip\": " + (cfg.vflip ? "true" : "false") +
          ", \"hmirror\": " + (cfg.hmirror ? "true" : "false") + ", \"flash_fill\": " +
          (cfg.flash_fill ? "true" : "false") + "},\n";
  side += "  \"metadata\": {\"Sensor\": \"" + String(cam_sensor_name()) + "\", \"MeanBrightness\": " +
          json_num(rec.brightness, 2) + ", \"ClippedHighPct\": " + json_num(st.clipped_high_pct, 3) +
          ", \"ClippedLowPct\": " + json_num(dec ? st.clipped_low_pct : -1, 3) + ", \"JpegBytes\": " + String(n) +
          "},\n";
  side += "  \"raw_file\": null,\n  \"storage\": \"sd\",\n  \"volume\": {\"label\": null, \"uuid\": null}\n}\n";
  storage_write_file(daydir + "/" + stem.c_str() + ".json", (const uint8_t*)side.c_str(), side.length());
  // captures.csv
  tl::CaptureRow row;
  row.epoch = epoch;
  row.offset_s = off;
  row.file = rel;
  row.trigger = trigger;
  row.clipped_high_pct = dec ? st.clipped_high_pct : -1;
  row.wb_mode = cfg.awb ? "auto" : "manual";
  row.exposure_mode = cfg.aec ? "auto" : "manual";
  storage_append_csv(camdir + "/captures.csv", tl::csv_header(tl::CAPTURE_CSV_FIELDS, tl::CAPTURE_CSV_FIELD_COUNT),
                     tl::capture_csv_row(row));

  strlcpy(rec.rel, rel.c_str(), sizeof rec.rel);
  rec.bytes = n;
  rec.valid = true;
  rec.ms_taken = millis() - t0;
  s_last = rec;
  s_photos_boot++;
  s_photos_total++;
  s_avg_bytes = s_avg_bytes <= 0 ? n : s_avg_bytes * 0.8 + n * 0.2;
  {
    Preferences p;
    if (p.begin("stats", false)) {
      p.putUInt("photos", s_photos_total);
      p.putUInt("avg", (uint32_t)s_avg_bytes);
      p.putString("last", rel.c_str());
      p.putLong64("last_t", epoch);
      p.end();
    }
  }
  clock_persist();
  status_led_blink(1);
  Serial.printf("[photo] %s %ux%u %u bytes, brightness %.1f, %u ms (%s clock)\n", rel.c_str(), w, h, (unsigned)n,
                rec.brightness, (unsigned)rec.ms_taken, rec.time_source);
  r.ok = true;
  r.rec = rec;
  xSemaphoreGive(s_cap_mutex);
  return r;
}

FocusResult timelapse_measure(int framesize) {
  FocusResult f;
  const uint32_t t0 = millis();
  if (xSemaphoreTake(s_cap_mutex, pdMS_TO_TICKS(5000)) != pdTRUE) {
    f.error = "Camera busy";
    return f;
  }
  if (!cam_lock_timeout(5000)) {
    xSemaphoreGive(s_cap_mutex);
    f.error = "Camera busy";
    return f;
  }
  camera_fb_t* fb = cam_grab_fb(framesize, 12, s_stream_active ? 0 : 1);
  bool dec = false;
  int w = 0, h = 0;
  if (fb) {
    w = fb->width;
    h = fb->height;
    dec = (size_t)w * h * 2 <= DEC_CAP && jpg2rgb565_bounded(fb->buf, fb->len, s_decbuf, DEC_CAP, JPEG_IMAGE_SCALE_0);
    cam_return(fb);
  }
  cam_unlock();
  if (!dec) {
    xSemaphoreGive(s_cap_mutex);
    f.error = fb ? "Could not decode the frame" : "The camera returned no picture";
    return f;
  }
  f.score = tl::focus_score_rgb565(s_decbuf, w, h, true, 0.5);
  tl::LumaStats st = tl::luma_stats_rgb565(s_decbuf, w, h, true, 2);
  f.brightness = st.mean;
  f.clipped_high = st.clipped_high_pct;
  f.clipped_low = st.clipped_low_pct;
  f.ok = true;
  f.ms = millis() - t0;
  xSemaphoreGive(s_cap_mutex);
  return f;
}

size_t timelapse_snapshot(uint8_t** out, int framesize) {
  *out = nullptr;
  if (!cam_lock_timeout(5000)) return 0;
  camera_fb_t* fb = cam_grab_fb(framesize, 12, s_stream_active ? 0 : 1);
  size_t n = 0;
  if (fb) {
    uint8_t* b = (uint8_t*)ps_malloc(fb->len);
    if (b) {
      memcpy(b, fb->buf, fb->len);
      n = fb->len;
      *out = b;
    }
    cam_return(fb);
  }
  cam_unlock();
  return n;
}

// ---------------------------------------------------------------------------- scheduler task

static void schedule_task(void*) {
  esp_task_wdt_add(nullptr);
  int64_t last_slot_done = 0;
  for (;;) {
    esp_task_wdt_reset();
    storage_tick();
    clock_tick();
    const bool enabled = g_cfg.enabled;
    if (!enabled || !clock_usable() || !cam_ok()) {
      s_next = 0;
      vTaskDelay(pdMS_TO_TICKS(500));
      continue;
    }
    const int64_t now = clock_now();
    if (s_kick || s_next == 0 || now > s_next + LATE_SLOT_TOLERANCE_S) {
      if (s_next != 0 && !s_kick && now > s_next + LATE_SLOT_TOLERANCE_S) {
        Serial.printf("[schedule] slot %lld missed by %lld s (clock step?) - skipped\n", (long long)s_next,
                      (long long)(now - s_next));
      }
      s_kick = false;
      tl::ActiveHours ah = config_active_hours(g_cfg);
      s_next = tl::next_capture_time(now, g_cfg.interval_s, ah, tl_offset_fn, nullptr);
      if (s_next == last_slot_done) s_next = tl::next_capture_time(now + 1, g_cfg.interval_s, ah, tl_offset_fn, nullptr);
    }
    if (s_next > 0 && now >= s_next) {
      const int64_t slot = s_next;
      last_slot_done = slot;
      if (storage_ok()) {
        s_missed_logged = false;
        CaptureResult r = timelapse_capture("schedule", true);
        if (!r.ok) Serial.printf("[schedule] photo failed: %s\n", r.error.c_str());
      } else if (!s_missed_logged) {
        s_missed_logged = true;
        event_log("photo_missed", String("{\"reason\": \"") + tl::json_escape(timelapse_blocker().c_str()).c_str() +
                                      "\"}");
        status_led_blink(3);
      }
      s_next = tl::next_capture_time(clock_now() + 1, g_cfg.interval_s, config_active_hours(g_cfg), tl_offset_fn,
                                     nullptr);
      if (s_next <= slot) s_next = slot + g_cfg.interval_s;
    }
    vTaskDelay(pdMS_TO_TICKS(250));
  }
}

void timelapse_begin() {
  s_cap_mutex = xSemaphoreCreateMutex();
  s_capbuf = (uint8_t*)ps_malloc(CAM_JPEG_CAP);
  s_decbuf = (uint8_t*)ps_malloc(DEC_CAP);
  Preferences p;
  p.begin("stats", true);
  s_photos_total = p.getUInt("photos", 0);
  s_avg_bytes = p.getUInt("avg", 0);
  String last = p.getString("last", "");
  int64_t last_t = p.getLong64("last_t", 0);
  p.end();
  if (last.length()) {
    strlcpy(s_last.rel, last.c_str(), sizeof s_last.rel);
    s_last.epoch = last_t;
    s_last.valid = true;
    strlcpy(s_last.trigger, "schedule", sizeof s_last.trigger);
  }
  xTaskCreatePinnedToCore(schedule_task, "schedule", 12288, nullptr, 3, nullptr, 1);
}

int64_t timelapse_last_photo_epoch() { return s_last.valid ? s_last.epoch : 0; }
