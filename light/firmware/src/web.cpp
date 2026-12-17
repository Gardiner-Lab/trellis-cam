#include "web.h"

#include <ArduinoJson.h>
#include <Update.h>
#include <WiFi.h>
#include <dirent.h>
#include <esp_http_server.h>
#include <sys/stat.h>

#include <algorithm>
#include <string>
#include <vector>

#include "cam.h"
#include "clock.h"
#include "config.h"
#include "generated/web_assets.h"
#include "logic/logic.h"
#include "net.h"
#include "storage.h"
#include "timelapse.h"

static httpd_handle_t s_http = nullptr;
static httpd_handle_t s_stream = nullptr;
static volatile bool s_restart = false;
static int s_reset_reason = 0;
static uint32_t s_boots = 0;
static uint8_t s_io[4096];  // file transfer buffer (port-80 handlers run in one task)

bool web_restart_pending() { return s_restart; }
uint32_t boot_count() { return s_boots; }
void web_set_boot_info(int rr, uint32_t boots) {
  s_reset_reason = rr;
  s_boots = boots;
}

const char* reset_reason_name(int r) {
  switch ((esp_reset_reason_t)r) {
    case ESP_RST_POWERON: return "power_on";
    case ESP_RST_EXT: return "external";
    case ESP_RST_SW: return "software";
    case ESP_RST_PANIC: return "crash";
    case ESP_RST_INT_WDT: return "interrupt_watchdog";
    case ESP_RST_TASK_WDT: return "task_watchdog";
    case ESP_RST_WDT: return "watchdog";
    case ESP_RST_DEEPSLEEP: return "deep_sleep";
    case ESP_RST_BROWNOUT: return "brownout";
    case ESP_RST_SDIO: return "sdio";
    default: return "unknown";
  }
}

// ---------------------------------------------------------------------------- helpers

static esp_err_t send_json(httpd_req_t* req, JsonDocument& doc, int status = 200) {
  String out;
  serializeJson(doc, out);
  if (status != 200) {
    const char* st = status == 400 ? "400 Bad Request"
                     : status == 404 ? "404 Not Found"
                     : status == 409 ? "409 Conflict"
                     : status == 413 ? "413 Payload Too Large"
                     : status == 503 ? "503 Service Unavailable"
                                     : "500 Internal Server Error";
    httpd_resp_set_status(req, st);
  }
  httpd_resp_set_type(req, "application/json");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  return httpd_resp_send(req, out.c_str(), out.length());
}

static esp_err_t send_error(httpd_req_t* req, int status, const String& msg) {
  JsonDocument d;
  d["ok"] = false;
  d["error"] = msg;
  return send_json(req, d, status);
}

static bool read_body(httpd_req_t* req, String& body, size_t max) {
  if (req->content_len > max) return false;
  body = "";
  body.reserve(req->content_len + 1);
  size_t left = req->content_len;
  char buf[512];
  while (left > 0) {
    int r = httpd_req_recv(req, buf, std::min(left, sizeof buf));
    if (r == HTTPD_SOCK_ERR_TIMEOUT) continue;
    if (r <= 0) return false;
    body.concat(buf, r);
    left -= r;
  }
  return true;
}

static bool parse_body(httpd_req_t* req, JsonDocument& doc, String& err, size_t max = 4096) {
  String body;
  if (!read_body(req, body, max)) {
    err = "request body too large or unreadable";
    return false;
  }
  if (deserializeJson(doc, body) != DeserializationError::Ok || !doc.is<JsonObject>()) {
    err = "JSON object expected";
    return false;
  }
  return true;
}

static String query_param(httpd_req_t* req, const char* key) {
  char q[160], v[96];
  if (httpd_req_get_url_query_str(req, q, sizeof q) != ESP_OK) return "";
  if (httpd_query_key_value(q, key, v, sizeof v) != ESP_OK) return "";
  return v;
}

static bool is_day(const String& s) {
  if (s.length() != 10) return false;
  for (int i = 0; i < 10; i++) {
    char c = s[i];
    if (i == 4 || i == 7) {
      if (c != '-') return false;
    } else if (c < '0' || c > '9') {
      return false;
    }
  }
  return true;
}

static bool safe_name(const String& s) {
  if (s.length() == 0 || s.length() > 120 || s[0] == '.') return false;
  for (size_t i = 0; i < s.length(); i++) {
    char c = s[i];
    if (!(isalnum((unsigned char)c) || c == '.' || c == '_' || c == '-')) return false;
  }
  return s.indexOf("..") < 0;
}

static void lock_cfg() { xSemaphoreTake(g_cfg_mutex, portMAX_DELAY); }
static void unlock_cfg() { xSemaphoreGive(g_cfg_mutex); }

// ---------------------------------------------------------------------------- static assets

static const WebAsset* find_asset(const char* path) {
  for (size_t i = 0; i < WEB_ASSET_COUNT; i++)
    if (strcmp(WEB_ASSETS[i].path, path) == 0) return &WEB_ASSETS[i];
  return nullptr;
}

static esp_err_t send_asset(httpd_req_t* req, const WebAsset* a) {
  char inm[48];
  if (httpd_req_get_hdr_value_str(req, "If-None-Match", inm, sizeof inm) == ESP_OK && strcmp(inm, a->etag) == 0) {
    httpd_resp_set_status(req, "304 Not Modified");
    return httpd_resp_send(req, nullptr, 0);
  }
  httpd_resp_set_type(req, a->mime);
  httpd_resp_set_hdr(req, "Content-Encoding", "gzip");
  httpd_resp_set_hdr(req, "ETag", a->etag);
  httpd_resp_set_hdr(req, "Cache-Control", "no-cache");
  return httpd_resp_send(req, (const char*)a->data, a->len);
}

static esp_err_t h_captive(httpd_req_t* req);
static bool foreign_host(httpd_req_t* req);
static esp_err_t h_index(httpd_req_t* req) {
  if (foreign_host(req)) return h_captive(req);  // e.g. http://example.com/ typed while on the hotspot
  return send_asset(req, find_asset("/index.html"));
}
static esp_err_t h_setup(httpd_req_t* req) { return send_asset(req, find_asset("/setup.html")); }

static esp_err_t h_static(httpd_req_t* req) {
  char path[96];
  strlcpy(path, req->uri, sizeof path);
  char* q = strchr(path, '?');
  if (q) *q = 0;
  const WebAsset* a = find_asset(path);
  if (!a) return send_error(req, 404, "not found");
  return send_asset(req, a);
}

// Captive portal. Phones probe fixed URLs (generate_204, hotspot-detect.html, connecttest.txt,
// ncsi.txt...) and the captive DNS sends every other name here too. The answer sends the phone to
// http://<hostname>.local/ (hostname from the camera name). Not every phone resolves .local
// (Android with Private DNS, older Android), so instead of a bare 302 the answer is a tiny page
// that loads a picture from the .local address and goes there if it loads, else to the IP. Any
// answer other than the expected "success" makes the phone open its sign-in window.
static esp_err_t h_captive(httpd_req_t* req) {
  String local = "http://" + String(config_hostname().c_str()) + ".local/";
  String ip = "http://" + net_ip() + "/";
  String html =
      "<!DOCTYPE html><html><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width\">"
      "<title>Trellis camera</title></head><body style=\"font:17px system-ui,sans-serif;margin:24px\">"
      "<p>Opening the camera page&hellip;</p><p><a href=\"" + local + "\">" + local + "</a><br>or <a href=\"" + ip +
      "\">" + ip + "</a></p><script>(function(){var L=\"" + local + "\",I=\"" + ip +
      "\",d=0;function go(u){if(!d){d=1;location.replace(u);}}var i=new Image();"
      "i.onload=function(){go(L);};i.onerror=function(){go(I);};"
      "i.src=L+\"static/favicon.svg?\"+Date.now();setTimeout(function(){go(I);},2500);})();</script></body></html>";
  httpd_resp_set_status(req, "200 OK");
  httpd_resp_set_type(req, "text/html; charset=utf-8");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  return httpd_resp_send(req, html.c_str(), html.length());
}

// True when the request was addressed to some other site (a name the captive DNS answered).
// The camera's own names - <hostname>.local, the hotspot IP, the client-Wi-Fi IP - are never
// redirected, so http://192.168.4.1/ always keeps working.
static bool foreign_host(httpd_req_t* req) {
  if (!net_ap_active()) return false;
  char host[96] = "";
  if (httpd_req_get_hdr_value_str(req, "Host", host, sizeof host) != ESP_OK || !host[0]) return false;
  String h(host);
  int colon = h.indexOf(':');
  if (colon >= 0) h = h.substring(0, colon);
  if (h.endsWith(".")) h.remove(h.length() - 1);
  String hn = config_hostname().c_str();
  return !(h == net_ip() || h == WiFi.softAPIP().toString() || h.equalsIgnoreCase(hn + ".local") ||
           h.equalsIgnoreCase(hn));
}

static esp_err_t h_404(httpd_req_t* req, httpd_err_code_t) {
  if (foreign_host(req)) return h_captive(req);
  httpd_resp_send_err(req, HTTPD_404_NOT_FOUND, "Not found");
  return ESP_FAIL;
}

// ---------------------------------------------------------------------------- status

static void add_alert(JsonArray a, const char* level, const char* code, const String& msg) {
  JsonObject o = a.add<JsonObject>();
  o["level"] = level;
  o["code"] = code;
  o["message"] = msg;
}

static esp_err_t h_status(httpd_req_t* req) {
  JsonDocument d;
  Settings cfg;
  lock_cfg();
  cfg = g_cfg;
  unlock_cfg();
  const int64_t now = clock_now();
  struct timeval tv;
  gettimeofday(&tv, nullptr);
  d["device"] = "Trellis-CAM Light";
  d["version"] = TRELLIS_LIGHT_VERSION;
  d["build"] = TRELLIS_BUILD_ID;
  d["camera_id"] = cfg.camera_id;
  d["state"] = timelapse_state();
  d["enabled"] = cfg.enabled;
  d["setup_done"] = cfg.setup_done;
  String blk = timelapse_blocker();
  if (blk.length()) d["blocker"] = blk;
  // clock
  d["server_epoch_ms"] = (double)tv.tv_sec * 1000.0 + tv.tv_usec / 1000;
  d["now_utc"] = tl::fmt_utc_iso(now);
  const int32_t off = clock_offset_at(now);
  d["now_local"] = tl::fmt_local_iso(now, off);
  d["utc_offset_min"] = off / 60;
  d["time_source"] = clock_source_name(clock_source());
  d["time_valid"] = clock_valid();
  d["time_usable"] = clock_usable();
  d["time_synced"] = clock_source() == TS_NTP;
  d["rtc_present"] = false;
  if (clock_set_epoch() > 0) d["clock_set_utc"] = tl::fmt_utc_iso(clock_set_epoch());
  d["tz_name"] = cfg.tz_name;
  d["tz_posix"] = cfg.tz_posix;
  // schedule
  d["interval_seconds"] = cfg.interval_s;
  if (cfg.active_enabled) {
    JsonArray ah = d["active_hours"].to<JsonArray>();
    char b[8];
    snprintf(b, sizeof b, "%02d:%02d", cfg.active_start / 60, cfg.active_start % 60);
    ah.add(b);
    snprintf(b, sizeof b, "%02d:%02d", cfg.active_end / 60, cfg.active_end % 60);
    ah.add(b);
  } else {
    d["active_hours"] = nullptr;
  }
  int64_t nx = timelapse_next_epoch();
  if (nx > 0) {
    d["next_capture_utc"] = tl::fmt_utc_iso(nx);
    d["next_capture_local"] = tl::fmt_local_iso(nx, clock_offset_at(nx));
  } else {
    d["next_capture_utc"] = nullptr;
  }
  LastCapture lc = timelapse_last();
  if (lc.valid) {
    JsonObject l = d["last_capture"].to<JsonObject>();
    l["file"] = lc.rel;
    l["timestamp_utc"] = tl::fmt_utc_iso(lc.epoch);
    l["timestamp_local"] = tl::fmt_local_iso(lc.epoch, clock_offset_at(lc.epoch));
    l["trigger"] = lc.trigger;
    l["skipped"] = lc.skipped;
    if (lc.skipped) l["reason"] = lc.reason;
    if (lc.brightness >= 0) l["brightness"] = serialized(String(lc.brightness, 1));
    if (lc.bytes) l["bytes"] = lc.bytes;
    if (lc.time_source[0]) l["time_source"] = lc.time_source;
    if (lc.width) {
      l["width"] = lc.width;
      l["height"] = lc.height;
    }
    if (lc.ms_taken) l["ms"] = lc.ms_taken;
  } else {
    d["last_capture"] = nullptr;
  }
  d["photos_total"] = timelapse_photos_total();
  d["photos_boot"] = timelapse_photos_boot();
  d["skipped_dark"] = timelapse_skipped_dark();
  // storage
  SdInfo sd = storage_info();
  JsonObject s = d["sd"].to<JsonObject>();
  s["mounted"] = sd.mounted;
  s["card"] = sd.name;
  s["total_mb"] = serialized(String(sd.total_bytes / 1048576.0, 0));
  s["free_mb"] = serialized(String(sd.free_bytes / 1048576.0, 0));
  s["full"] = sd.full;
  s["write_error"] = sd.write_error;
  s["error"] = sd.error;
  tl::StorageEstimate e = tl::storage_estimate(sd.mounted ? sd.free_bytes / 1048576.0 : -1, cfg.interval_s,
                                               config_active_hours(cfg), timelapse_avg_bytes(),
                                               SD_FLOOR_BYTES / 1048576.0);
  JsonObject es = d["estimate"].to<JsonObject>();
  es["shots_per_day"] = serialized(String(e.shots_per_day, 1));
  es["mb_per_day"] = serialized(String(e.mb_per_day, 1));
  es["photo_kb"] = (int)(timelapse_avg_bytes() / 1000);
  if (e.days_remaining >= 0)
    es["days_remaining"] = serialized(String(e.days_remaining, 1));
  else
    es["days_remaining"] = nullptr;
  // camera
  JsonObject c = d["camera"].to<JsonObject>();
  c["ok"] = cam_ok();
  c["sensor"] = cam_sensor_name();
  c["pid"] = cam_pid();
  c["error"] = cam_error();
  c["failures"] = cam_total_failures();
  c["reinits"] = cam_reinits();
  // system
  JsonObject sy = d["system"].to<JsonObject>();
  sy["uptime_s"] = (uint32_t)(esp_timer_get_time() / 1000000ULL);
  sy["heap_free"] = ESP.getFreeHeap();
  sy["heap_min"] = ESP.getMinFreeHeap();
  sy["psram_size"] = ESP.getPsramSize();
  sy["psram_free"] = ESP.getFreePsram();
  sy["reset_reason"] = reset_reason_name(s_reset_reason);
  sy["boot_count"] = s_boots;
  sy["chip"] = ESP.getChipModel();
  JsonObject w = d["wifi"].to<JsonObject>();
  net_status_json(w);
  // alerts (the page shows them as banners)
  JsonArray al = d["alerts"].to<JsonArray>();
  if (!cam_ok()) add_alert(al, "critical", "camera_error", String("Camera not working: ") + cam_error());
  if (!sd.mounted)
    add_alert(al, cfg.enabled ? "critical" : "warning", "no_card",
              String(sd.error[0] ? sd.error : "No microSD card") + (cfg.enabled ? " - no photos are being saved." : "."));
  else if (sd.full)
    add_alert(al, "critical", "card_full", "microSD card is full - no photos are being saved.");
  else if (sd.write_error)
    add_alert(al, "warning", "sd_write_error", String(sd.error));
  if (sd.mounted && !sd.full && cfg.enabled && e.days_remaining >= 0 && e.days_remaining < 2)
    add_alert(al, "warning", "card_nearly_full",
              String("microSD card nearly full: about ") + String(e.days_remaining * 24, 0) + " h of photos left.");
  if (clock_source() == TS_UNSET)
    add_alert(al, "warning", "clock_unset", "The camera clock is not set. Open this page on your phone to set it.");
  else if (clock_source() == TS_ESTIMATED)
    add_alert(al, "warning", "clock_estimated",
              "The camera restarted after a power cut and guessed the time. Set the clock from this phone.");
  if (s_reset_reason == ESP_RST_BROWNOUT)
    add_alert(al, "warning", "brownout",
              "The camera restarted after a power dip (brown-out). Use a good 5 V / 2 A USB supply and a short cable.");
  if (ESP.getMinFreeHeap() < 20000) add_alert(al, "warning", "low_memory", "Low memory - restart the camera.");
  return send_json(req, d);
}

// ---------------------------------------------------------------------------- config

static esp_err_t h_config_get(httpd_req_t* req) {
  JsonDocument d;
  lock_cfg();
  config_to_json(g_cfg, d.to<JsonObject>());
  unlock_cfg();
  d["limits"]["min_interval_seconds"] = MIN_INTERVAL_S;
  d["password_source"] = net_password_source();
  return send_json(req, d);
}

static bool has_item(const String& list, const char* item) {
  String l = "," + list + ",";
  return l.indexOf(String(",") + item + ",") >= 0;
}

static void apply_changes(const String& changed) {
  if (has_item(changed, "camera")) cam_apply(g_cfg);
  if (has_item(changed, "time")) clock_apply_tz(g_cfg.tz_posix);
  if (has_item(changed, "network")) net_restart_soon();
  timelapse_kick();
}

static esp_err_t h_config_post(httpd_req_t* req) {
  JsonDocument in;
  String err;
  if (!parse_body(req, in, err)) return send_error(req, 400, err);
  if (!in["schedule"]["enabled"].isNull()) return send_error(req, 400, "use /api/schedule to pause or resume");
  String changed;
  lock_cfg();
  bool ok = config_apply_json(g_cfg, in.as<JsonObjectConst>(), err, changed);
  if (ok && changed.length()) config_save();
  unlock_cfg();
  if (!ok) return send_error(req, 400, err);
  if (changed.length()) {
    apply_changes(changed);
    // never log passwords: only which parts changed
    event_log("settings_changed", String("{\"changed\": \"") + changed + "\"}");
  }
  JsonDocument d;
  d["ok"] = true;
  d["changed"] = changed;
  if (changed.indexOf("network") >= 0)
    d["note"] = "Wi-Fi restarts in 2 s: reconnect your phone to the new hotspot name / password if you changed them.";
  config_to_json(g_cfg, d["config"].to<JsonObject>());
  return send_json(req, d);
}

// ---------------------------------------------------------------------------- time, schedule, capture

static esp_err_t h_time(httpd_req_t* req) {
  JsonDocument in;
  String err;
  if (!parse_body(req, in, err)) return send_error(req, 400, err);
  if (!(in["epoch_ms"].is<double>() || in["epoch_ms"].is<int64_t>())) return send_error(req, 400, "epoch_ms (integer milliseconds) required");
  int64_t ms = in["epoch_ms"].as<int64_t>();
  // the phone's time zone (POSIX rule built by the page) - saved, used for local dates / active hours
  const char* tz = in["tz_posix"] | "";
  const char* tzn = in["tz_name"] | "";
  if (tz[0] && tl::valid_posix_tz(tz) && (strcmp(tz, g_cfg.tz_posix) || strcmp(tzn, g_cfg.tz_name))) {
    lock_cfg();
    strlcpy(g_cfg.tz_posix, tz, sizeof g_cfg.tz_posix);
    strlcpy(g_cfg.tz_name, tzn, sizeof g_cfg.tz_name);
    config_save();
    unlock_cfg();
    clock_apply_tz(g_cfg.tz_posix);
    event_log("timezone_set", String("{\"tz_name\": \"") + tl::json_escape(tzn).c_str() + "\", \"tz_posix\": \"" +
                                  tl::json_escape(tz).c_str() + "\"}");
    timelapse_kick();
  }
  ClockSetResult r = clock_set_from_phone(ms, in["confirm_backwards"] | false, in["confirm_forward"] | false,
                                          timelapse_last_photo_epoch());
  JsonDocument d;
  d["ok"] = r.http == 200;
  d["set"] = r.set;
  d["drift_seconds"] = serialized(String(r.drift_s, 3));
  d["reason"] = r.reason;
  d["time_source"] = clock_source_name(clock_source());
  if (r.http != 200) d["error"] = r.reason;
  if (r.http == 409) d["need_confirm"] = tl::clock_decision_name(r.decision);
  if (r.set) {
    timelapse_kick();
    events_flush();
  }
  return send_json(req, d, r.http);
}

static esp_err_t h_schedule(httpd_req_t* req) {
  JsonDocument in;
  String err;
  if (!parse_body(req, in, err)) return send_error(req, 400, err);
  if (!in["enabled"].is<bool>()) return send_error(req, 400, "enabled: true or false required");
  bool en = in["enabled"];
  if (en) {
    String blk = timelapse_blocker();
    if (blk.length()) return send_error(req, 409, "Cannot start photos: " + blk);
  }
  bool was;
  lock_cfg();
  was = g_cfg.enabled;
  g_cfg.enabled = en;
  config_save();
  unlock_cfg();
  if (was != en) {
    event_log(en ? "schedule_resumed" : "schedule_paused",
              String("{\"interval_seconds\": ") + g_cfg.interval_s + "}");
    timelapse_kick();
  }
  JsonDocument d;
  d["ok"] = true;
  d["enabled"] = en;
  return send_json(req, d);
}

static esp_err_t h_capture(httpd_req_t* req) {
  String trig = query_param(req, "trigger");
  const char* t = trig == "setup" ? "setup" : "manual";
  CaptureResult r = timelapse_capture(t, false);
  JsonDocument d;
  d["ok"] = r.ok;
  if (!r.ok) {
    d["error"] = r.error;
    return send_json(req, d, r.http);
  }
  d["file"] = r.rec.rel;
  d["timestamp_utc"] = tl::fmt_utc_iso(r.rec.epoch);
  d["brightness"] = serialized(String(r.rec.brightness, 1));
  d["bytes"] = r.rec.bytes;
  d["width"] = r.rec.width;
  d["height"] = r.rec.height;
  d["ms"] = r.rec.ms_taken;
  return send_json(req, d);
}

static esp_err_t h_snapshot(httpd_req_t* req) {
  String sz = query_param(req, "size");
  int fs = sz == "qvga" ? FRAMESIZE_QVGA : sz == "svga" ? FRAMESIZE_SVGA : FRAMESIZE_VGA;
  uint8_t* jpg = nullptr;
  size_t n = timelapse_snapshot(&jpg, fs);
  if (!n) {
    if (jpg) free(jpg);
    return send_error(req, 503, "Camera busy or not working");
  }
  httpd_resp_set_type(req, "image/jpeg");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  esp_err_t e = httpd_resp_send(req, (const char*)jpg, n);
  free(jpg);
  return e;
}

static esp_err_t h_focus(httpd_req_t* req) {
  FocusResult f = timelapse_measure(FRAMESIZE_VGA);
  JsonDocument d;
  d["ok"] = f.ok;
  if (!f.ok) {
    d["error"] = f.error;
    return send_json(req, d, 503);
  }
  d["score"] = serialized(String(f.score, 1));
  d["brightness"] = serialized(String(f.brightness, 1));
  d["clipped_high_pct"] = serialized(String(f.clipped_high, 2));
  d["clipped_low_pct"] = serialized(String(f.clipped_low, 2));
  d["ms"] = f.ms;
  String warn;
  if (f.brightness < 25) warn = "Too dark: add light, or raise the exposure level.";
  else if (f.clipped_high > 2) warn = "Too bright: highlights are clipped - lower the exposure level.";
  if (warn.length()) d["warning"] = warn;
  return send_json(req, d);
}

static esp_err_t h_storage_test(httpd_req_t* req) {
  String msg;
  bool ok = storage_test_write(msg);
  SdInfo sd = storage_info();
  JsonDocument d;
  d["ok"] = ok;
  d["message"] = msg;
  d["mounted"] = sd.mounted;
  d["card"] = sd.name;
  d["total_mb"] = serialized(String(sd.total_bytes / 1048576.0, 0));
  d["free_mb"] = serialized(String(sd.free_bytes / 1048576.0, 0));
  return send_json(req, d);
}

// POST /api/camera/lock {"lock": true}: freeze exposure, gain and white balance at their current
// automatic values (read back from the sensor); {"lock": false}: automatic again.
static esp_err_t h_cam_lock(httpd_req_t* req) {
  JsonDocument in;
  String err;
  if (!parse_body(req, in, err)) return send_error(req, 400, err);
  bool lock = in["lock"] | false;
  int aec = 0, gain = 0;
  if (lock) {
    if (!cam_lock_timeout(5000)) return send_error(req, 503, "Camera busy");
    bool ok = cam_read_exposure(&aec, &gain);
    cam_unlock();
    if (!ok) return send_error(req, 500, "Could not read the exposure from the camera");
  }
  lock_cfg();
  g_cfg.aec = !lock;
  g_cfg.agc = !lock;
  g_cfg.awb = !lock;
  if (lock) {
    g_cfg.aec_value = aec;
    g_cfg.agc_gain = gain;
  }
  config_save();
  unlock_cfg();
  cam_apply(g_cfg);
  event_log("settings_changed", String("{\"changed\": \"camera\", \"exposure_lock\": ") + (lock ? "true" : "false") +
                                    (lock ? String(", \"aec_value\": ") + aec + ", \"agc_gain\": " + gain : String("")) + "}");
  JsonDocument d;
  d["ok"] = true;
  d["locked"] = lock;
  d["aec_value"] = aec;
  d["agc_gain"] = gain;
  return send_json(req, d);
}

// ---------------------------------------------------------------------------- gallery + files

static esp_err_t h_days(httpd_req_t* req) {
  JsonDocument d;
  JsonArray days = d["days"].to<JsonArray>();
  if (!storage_info().mounted) {
    d["error"] = "No microSD card";
    return send_json(req, d);
  }
  std::vector<std::string> names;
  storage_lock();
  String dir = storage_cam_dir();
  DIR* dp = opendir(dir.c_str());
  if (dp) {
    struct dirent* e;
    while ((e = readdir(dp)) != nullptr)
      if (is_day(e->d_name)) names.push_back(e->d_name);
    closedir(dp);
  }
  std::sort(names.begin(), names.end(), std::greater<std::string>());
  for (auto& n : names) {
    int count = 0;
    DIR* dd = opendir((dir + "/" + n.c_str()).c_str());
    if (dd) {
      struct dirent* e;
      while ((e = readdir(dd)) != nullptr) {
        size_t l = strlen(e->d_name);
        if (l > 4 && strcasecmp(e->d_name + l - 4, ".jpg") == 0 && e->d_name[0] != '.') count++;
      }
      closedir(dd);
    }
    JsonObject o = days.add<JsonObject>();
    o["day"] = n;
    o["count"] = count;
  }
  storage_unlock();
  return send_json(req, d);
}

static esp_err_t h_day(httpd_req_t* req) {
  String day = query_param(req, "d");
  if (!is_day(day)) return send_error(req, 400, "d=YYYY-MM-DD required");
  JsonDocument d;
  d["day"] = day;
  JsonArray files = d["files"].to<JsonArray>();
  std::vector<std::string> names;
  storage_lock();
  String dir = storage_cam_dir() + "/" + day;
  DIR* dp = opendir(dir.c_str());
  if (dp) {
    struct dirent* e;
    while ((e = readdir(dp)) != nullptr) {
      size_t l = strlen(e->d_name);
      if (l > 4 && strcasecmp(e->d_name + l - 4, ".jpg") == 0 && e->d_name[0] != '.') names.push_back(e->d_name);
    }
    closedir(dp);
  }
  storage_unlock();
  std::sort(names.begin(), names.end());
  for (auto& n : names) files.add(n);
  return send_json(req, d);
}

static esp_err_t send_file(httpd_req_t* req, const String& path, const char* mime, const String& dl_name) {
  storage_lock();
  FILE* f = fopen(path.c_str(), "rb");
  if (!f) {
    storage_unlock();
    return send_error(req, 404, "not found");
  }
  httpd_resp_set_type(req, mime);
  httpd_resp_set_hdr(req, "Cache-Control", "max-age=86400");
  String cd;
  if (dl_name.length()) {
    cd = "attachment; filename=\"" + dl_name + "\"";
    httpd_resp_set_hdr(req, "Content-Disposition", cd.c_str());
  }
  esp_err_t err = ESP_OK;
  size_t n;
  while ((n = fread(s_io, 1, sizeof s_io, f)) > 0) {
    if (httpd_resp_send_chunk(req, (const char*)s_io, n) != ESP_OK) {
      err = ESP_FAIL;
      break;
    }
  }
  fclose(f);
  storage_unlock();
  if (err == ESP_OK) httpd_resp_send_chunk(req, nullptr, 0);
  return err;
}

// /photos/YYYY-MM-DD/<name>.jpg|.json   /thumbs/YYYY-MM-DD/<name>.jpg   (?dl=1: download)
static esp_err_t h_photo(httpd_req_t* req) {
  String uri = req->uri;
  int q = uri.indexOf('?');
  bool dl = q >= 0 && uri.indexOf("dl=1", q) > 0;
  if (q >= 0) uri = uri.substring(0, q);
  bool thumb = uri.startsWith("/thumbs/");
  String rest = uri.substring(thumb ? 8 : 8);  // "/photos/" and "/thumbs/" are both 8 chars
  int slash = rest.indexOf('/');
  if (slash != 10) return send_error(req, 400, "bad path");
  String day = rest.substring(0, 10), name = rest.substring(11);
  if (!is_day(day) || !safe_name(name)) return send_error(req, 400, "bad path");
  bool json = name.endsWith(".json");
  if (!json && !name.endsWith(".jpg")) return send_error(req, 400, "bad path");
  if (!storage_info().mounted) return send_error(req, 404, "No microSD card");
  String path = storage_cam_dir() + (thumb ? "/.thumbs/" : "/") + day + "/" + name;
  return send_file(req, path, json ? "application/json" : "image/jpeg", dl ? name : String());
}

// /files/captures.csv | events.csv | skipped.csv | setup_report.json
static esp_err_t h_files(httpd_req_t* req) {
  String uri = req->uri;
  int q = uri.indexOf('?');
  if (q >= 0) uri = uri.substring(0, q);
  String name = uri.substring(7);
  if (!(name == "captures.csv" || name == "events.csv" || name == "skipped.csv" || name == "setup_report.json"))
    return send_error(req, 404, "not found");
  if (!storage_info().mounted) return send_error(req, 404, "No microSD card");
  String dl = String(g_cfg.camera_id) + "_" + name;
  return send_file(req, storage_cam_dir() + "/" + name, name.endsWith(".csv") ? "text/csv" : "application/json", dl);
}

// last N rows of events.csv
static esp_err_t h_events(httpd_req_t* req) {
  int n = query_param(req, "n").toInt();
  if (n <= 0 || n > 100) n = 30;
  events_flush();
  JsonDocument d;
  JsonArray arr = d["events"].to<JsonArray>();
  if (storage_info().mounted) {
    storage_lock();
    String path = storage_cam_dir() + "/events.csv";
    FILE* f = fopen(path.c_str(), "rb");
    if (f) {
      fseek(f, 0, SEEK_END);
      long size = ftell(f);
      long start = size > 6000 ? size - 6000 : 0;
      fseek(f, start, SEEK_SET);
      size_t got = fread(s_io, 1, sizeof s_io - 1 < 6000 ? sizeof s_io - 1 : 6000, f);
      fclose(f);
      s_io[got] = 0;
      // split into lines, skip the header and a partial first line
      std::vector<String> lines;
      String all((const char*)s_io);
      int pos = 0;
      if (start > 0) pos = all.indexOf('\n') + 1;
      while (pos < (int)all.length()) {
        int e = all.indexOf('\n', pos);
        if (e < 0) e = all.length();
        String line = all.substring(pos, e);
        line.trim();
        if (line.length() && !line.startsWith("timestamp_utc,")) lines.push_back(line);
        pos = e + 1;
      }
      int from = lines.size() > (size_t)n ? lines.size() - n : 0;
      for (size_t i = from; i < lines.size(); i++) {
        // timestamp_utc,timestamp_local,event,details(quoted JSON)
        const String& l = lines[i];
        int c1 = l.indexOf(','), c2 = l.indexOf(',', c1 + 1), c3 = l.indexOf(',', c2 + 1);
        if (c1 < 0 || c2 < 0 || c3 < 0) continue;
        JsonObject o = arr.add<JsonObject>();
        o["timestamp_utc"] = l.substring(0, c1);
        o["timestamp_local"] = l.substring(c1 + 1, c2);
        o["event"] = l.substring(c2 + 1, c3);
        String det = l.substring(c3 + 1);
        if (det.startsWith("\"") && det.endsWith("\"")) {
          det = det.substring(1, det.length() - 1);
          det.replace("\"\"", "\"");
        }
        o["details"] = det;
      }
    }
    storage_unlock();
  }
  return send_json(req, d);
}

static esp_err_t h_setup_report(httpd_req_t* req) {
  JsonDocument in;
  String err;
  if (!parse_body(req, in, err, 8192)) return send_error(req, 400, err);
  in["saved_utc"] = tl::fmt_utc_iso(clock_now());
  in["device"] = "Trellis-CAM Light";
  in["software_version"] = "light-" TRELLIS_LIGHT_VERSION;
  in["camera_id"] = g_cfg.camera_id;
  in["sensor"] = cam_sensor_name();
  String out;
  serializeJsonPretty(in, out);
  bool saved = false;
  if (storage_info().mounted) {
    storage_mkdirs(storage_cam_dir());
    saved = storage_write_file(storage_cam_dir() + "/setup_report.json", (const uint8_t*)out.c_str(), out.length());
  }
  lock_cfg();
  g_cfg.setup_done = true;
  config_save();
  unlock_cfg();
  event_log("setup_complete", String("{\"report_saved\": ") + (saved ? "true" : "false") + "}");
  JsonDocument d;
  d["ok"] = true;
  d["saved"] = saved;
  return send_json(req, d);
}

// OTA: POST /api/ota with the raw firmware.bin as the body
static esp_err_t h_ota(httpd_req_t* req) {
  size_t len = req->content_len;
  if (len < 100000 || len > 0x1E0000) return send_error(req, 400, "That is not a Trellis-CAM Light firmware .bin");
  bool was_enabled = g_cfg.enabled;
  (void)was_enabled;
  if (!Update.begin(len, U_FLASH)) return send_error(req, 500, String("Update failed to start: ") + Update.errorString());
  size_t left = len, done = 0;
  bool first = true;
  while (left > 0) {
    int r = httpd_req_recv(req, (char*)s_io, std::min(left, sizeof s_io));
    if (r == HTTPD_SOCK_ERR_TIMEOUT) continue;
    if (r <= 0) {
      Update.abort();
      return send_error(req, 400, "Upload interrupted");
    }
    if (first) {
      first = false;
      if (s_io[0] != 0xE9) {
        Update.abort();
        return send_error(req, 400, "That is not an ESP32 firmware image (.bin from 'pio run')");
      }
    }
    if (Update.write(s_io, r) != (size_t)r) {
      Update.abort();
      return send_error(req, 500, String("Writing the update failed: ") + Update.errorString());
    }
    left -= r;
    done += r;
  }
  if (!Update.end(true)) return send_error(req, 500, String("Update check failed: ") + Update.errorString());
  event_log("ota_update", String("{\"bytes\": ") + done + ", \"from_version\": \"" TRELLIS_LIGHT_VERSION "\"}");
  events_flush();
  JsonDocument d;
  d["ok"] = true;
  d["message"] = "Update installed. The camera restarts now (about 10 s).";
  send_json(req, d);
  s_restart = true;
  return ESP_OK;
}

static esp_err_t h_restart(httpd_req_t* req) {
  event_log("restart", "{\"reason\": \"web\"}");
  events_flush();
  JsonDocument d;
  d["ok"] = true;
  send_json(req, d);
  s_restart = true;
  return ESP_OK;
}

static esp_err_t h_scan(httpd_req_t* req) {
  JsonDocument d;
  net_scan_json(d["networks"].to<JsonArray>());
  return send_json(req, d);
}

// ---------------------------------------------------------------------------- MJPEG (port 81)

#define PART_BOUNDARY "trellislightframe"
static const char* STREAM_CT = "multipart/x-mixed-replace;boundary=" PART_BOUNDARY;
static const char* STREAM_SEP = "\r\n--" PART_BOUNDARY "\r\n";
static uint8_t* s_streambuf = nullptr;
static constexpr size_t STREAM_CAP = 200 * 1024;
static constexpr uint32_t STREAM_MAX_MS = 10 * 60 * 1000;  // forgotten tabs: stop after 10 min

static esp_err_t h_stream(httpd_req_t* req) {
  if (!cam_ok()) return httpd_resp_send_500(req);
  httpd_resp_set_type(req, STREAM_CT);
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  timelapse_set_stream_active(true);
  const uint32_t start = millis();
  uint32_t last = 0;
  esp_err_t res = ESP_OK;
  while (res == ESP_OK && millis() - start < STREAM_MAX_MS && !s_restart) {
    uint32_t since = millis() - last;
    if (since < 110) vTaskDelay(pdMS_TO_TICKS(110 - since));  // <= ~9 fps
    last = millis();
    size_t n = 0;
    if (cam_lock_timeout(3000)) {
      camera_fb_t* fb = cam_grab_fb(FRAMESIZE_VGA, 12, 0);
      if (fb && fb->len <= STREAM_CAP) {
        memcpy(s_streambuf, fb->buf, fb->len);
        n = fb->len;
      }
      cam_return(fb);
      cam_unlock();
    }
    if (!n) {
      vTaskDelay(pdMS_TO_TICKS(200));  // a photo is being taken: try again
      continue;
    }
    char hdr[96];
    int hl = snprintf(hdr, sizeof hdr, "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n", (unsigned)n);
    res = httpd_resp_send_chunk(req, STREAM_SEP, strlen(STREAM_SEP));
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, hdr, hl);
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, (const char*)s_streambuf, n);
  }
  timelapse_set_stream_active(false);
  return res;
}

// ---------------------------------------------------------------------------- start

static void reg(httpd_handle_t h, const char* uri, httpd_method_t m, esp_err_t (*fn)(httpd_req_t*)) {
  httpd_uri_t u = {};
  u.uri = uri;
  u.method = m;
  u.handler = fn;
  httpd_register_uri_handler(h, &u);
}

void web_begin() {
  s_streambuf = (uint8_t*)ps_malloc(STREAM_CAP);
  httpd_config_t c = HTTPD_DEFAULT_CONFIG();
  c.server_port = 80;
  c.ctrl_port = 32768;
  c.max_uri_handlers = 40;
  c.max_open_sockets = 7;
  c.lru_purge_enable = true;
  c.stack_size = 12288;
  c.uri_match_fn = httpd_uri_match_wildcard;
  c.recv_wait_timeout = 10;
  c.send_wait_timeout = 10;
  c.core_id = 0;
  if (httpd_start(&s_http, &c) == ESP_OK) {
    reg(s_http, "/", HTTP_GET, h_index);
    reg(s_http, "/index.html", HTTP_GET, h_index);
    reg(s_http, "/setup", HTTP_GET, h_setup);
    reg(s_http, "/static/*", HTTP_GET, h_static);
    reg(s_http, "/api/status", HTTP_GET, h_status);
    reg(s_http, "/api/config", HTTP_GET, h_config_get);
    reg(s_http, "/api/config", HTTP_POST, h_config_post);
    reg(s_http, "/api/time", HTTP_POST, h_time);
    reg(s_http, "/api/schedule", HTTP_POST, h_schedule);
    reg(s_http, "/api/capture", HTTP_POST, h_capture);
    reg(s_http, "/api/snapshot.jpg", HTTP_GET, h_snapshot);
    reg(s_http, "/api/focus", HTTP_GET, h_focus);
    reg(s_http, "/api/camera/lock", HTTP_POST, h_cam_lock);
    reg(s_http, "/api/storage/test", HTTP_POST, h_storage_test);
    reg(s_http, "/api/days", HTTP_GET, h_days);
    reg(s_http, "/api/day", HTTP_GET, h_day);
    reg(s_http, "/api/events", HTTP_GET, h_events);
    reg(s_http, "/api/setup/report", HTTP_POST, h_setup_report);
    reg(s_http, "/api/ota", HTTP_POST, h_ota);
    reg(s_http, "/api/restart", HTTP_POST, h_restart);
    reg(s_http, "/api/wifi/scan", HTTP_GET, h_scan);
    reg(s_http, "/photos/*", HTTP_GET, h_photo);
    reg(s_http, "/thumbs/*", HTTP_GET, h_photo);
    reg(s_http, "/files/*", HTTP_GET, h_files);
    // captive-portal probes (Android, iOS/macOS, Windows, Firefox)
    for (const char* u : {"/generate_204", "/gen_204", "/hotspot-detect.html", "/library/test/success.html",
                          "/connecttest.txt", "/ncsi.txt", "/redirect", "/canonical.html", "/success.txt"})
      reg(s_http, u, HTTP_GET, h_captive);
    httpd_register_err_handler(s_http, HTTPD_404_NOT_FOUND, h_404);
    Serial.printf("[http] web server on port 80 (%u assets, %u bytes gzip)\n", (unsigned)WEB_ASSET_COUNT,
                  (unsigned)WEB_ASSETS_TOTAL);
  } else {
    Serial.println("[http] web server FAILED to start");
  }
  httpd_config_t sc = HTTPD_DEFAULT_CONFIG();
  sc.server_port = 81;
  sc.ctrl_port = 32769;
  sc.max_open_sockets = 3;
  sc.lru_purge_enable = true;
  sc.stack_size = 6144;
  sc.core_id = 1;
  sc.send_wait_timeout = 5;
  if (httpd_start(&s_stream, &sc) == ESP_OK) {
    reg(s_stream, "/stream", HTTP_GET, h_stream);
    Serial.println("[http] live view on port 81 (/stream)");
  }
}
