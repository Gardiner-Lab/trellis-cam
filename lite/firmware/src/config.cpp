// Settings persistence (NVS namespace "trellis") and the /api/config JSON shape.
#include "config.h"

#include <Preferences.h>
#include <nvs.h>
#include <nvs_flash.h>
#include <set>
#include <string>
#include <esp_camera.h>

Settings g_cfg;
SemaphoreHandle_t g_cfg_mutex = nullptr;

static bool s_first_boot = false;
static String s_renamed;  // see config_renamed()

static const char* RES_NAMES[] = {"UXGA", "SXGA", "XGA", "SVGA", "VGA"};
static const int RES_FS[] = {FRAMESIZE_UXGA, FRAMESIZE_SXGA, FRAMESIZE_XGA, FRAMESIZE_SVGA, FRAMESIZE_VGA};
static const int RES_W[] = {1600, 1280, 1024, 800, 640};
static const int RES_H[] = {1200, 1024, 768, 600, 480};

int config_framesize(const char* res) {
  for (int i = 0; i < 5; i++)
    if (strcmp(res, RES_NAMES[i]) == 0) return RES_FS[i];
  return -1;
}

void config_resolution_wh(const char* res, int* w, int* h) {
  for (int i = 0; i < 5; i++)
    if (strcmp(res, RES_NAMES[i]) == 0) {
      *w = RES_W[i];
      *h = RES_H[i];
      return;
    }
  *w = 1600;
  *h = 1200;
}

const char* config_ap_ssid() { return g_cfg.ap_ssid[0] ? g_cfg.ap_ssid : g_cfg.camera_id; }

std::string config_hostname() { return tl::hostname_from_id(g_cfg.camera_id); }

tl::ActiveHours config_active_hours(const Settings& s) {
  tl::ActiveHours ah;
  ah.enabled = s.active_enabled;
  ah.start_min = s.active_start;
  ah.end_min = s.active_end;
  return ah;
}

static String hhmm(int m) {
  char b[8];
  snprintf(b, sizeof b, "%02d:%02d", m / 60, m % 60);
  return b;
}

void config_to_json(const Settings& s, JsonObject o) {
  o["camera_id"] = s.camera_id;
  JsonObject sc = o["schedule"].to<JsonObject>();
  sc["enabled"] = s.enabled;
  sc["interval_seconds"] = s.interval_s;
  if (s.active_enabled) {
    JsonArray a = sc["active_hours"].to<JsonArray>();
    a.add(hhmm(s.active_start));
    a.add(hhmm(s.active_end));
  } else {
    sc["active_hours"] = nullptr;
  }
  JsonObject sd = sc["skip_dark"].to<JsonObject>();
  sd["enabled"] = s.skip_dark;
  sd["min_brightness"] = s.min_brightness;
  JsonObject c = o["camera"].to<JsonObject>();
  c["resolution"] = s.resolution;
  c["jpeg_quality"] = s.jpeg_quality;
  c["vflip"] = s.vflip;
  c["hmirror"] = s.hmirror;
  c["brightness"] = s.brightness;
  c["contrast"] = s.contrast;
  c["saturation"] = s.saturation;
  c["awb"] = s.awb;
  c["wb_mode"] = s.wb_mode;
  c["awb_gain"] = s.awb_gain;
  c["aec"] = s.aec;
  c["aec_value"] = s.aec_value;
  c["ae_level"] = s.ae_level;
  c["aec2"] = s.aec2;
  c["agc"] = s.agc;
  c["agc_gain"] = s.agc_gain;
  c["gainceiling"] = s.gainceiling;
  c["lenc"] = s.lenc;
  c["settle_frames"] = s.settle_frames;
  c["flash_fill"] = s.flash_fill;
  c["flash_duty"] = s.flash_duty;
  JsonObject d = o["device"].to<JsonObject>();
  d["status_led"] = s.status_led;
  JsonObject n = o["network"].to<JsonObject>();
  n["ap_ssid"] = s.ap_ssid;
  n["ap_channel"] = s.ap_channel;
  n["ap_password_set"] = s.ap_password[0] != 0;
  n["sta_ssid"] = s.sta_ssid;
  n["sta_password_set"] = s.sta_password[0] != 0;
  JsonObject t = o["time"].to<JsonObject>();
  t["tz_posix"] = s.tz_posix;
  t["tz_name"] = s.tz_name;
  o["setup_done"] = s.setup_done;
}

// ---- validation helpers: each returns false with a message ------------------------------

static bool get_int(JsonObjectConst o, const char* key, int lo, int hi, int& out, String& err,
                    const char* path) {
  JsonVariantConst v = o[key];
  if (v.isNull()) return true;
  if (!(v.is<int>() || v.is<float>()) || v.is<bool>()) {
    err = String(path) + "." + key + " must be a number";
    return false;
  }
  float f = v.as<float>();
  if (f < lo || f > hi || f != (int)f) {
    err = String(path) + "." + key + " must be a whole number " + lo + ".." + hi;
    return false;
  }
  out = (int)f;
  return true;
}

static bool get_bool(JsonObjectConst o, const char* key, bool& out, String& err, const char* path) {
  JsonVariantConst v = o[key];
  if (v.isNull()) return true;
  if (!v.is<bool>()) {
    err = String(path) + "." + key + " must be true or false";
    return false;
  }
  out = v.as<bool>();
  return true;
}

static bool get_str(JsonObjectConst o, const char* key, char* out, size_t cap, String& err, const char* path) {
  JsonVariantConst v = o[key];
  if (v.isNull()) return true;
  if (!v.is<const char*>()) {
    err = String(path) + "." + key + " must be text";
    return false;
  }
  const char* s = v.as<const char*>();
  if (strlen(s) >= cap) {
    err = String(path) + "." + key + " is too long (max " + (cap - 1) + ")";
    return false;
  }
  strlcpy(out, s, cap);
  return true;
}

bool config_apply_json(Settings& cur, JsonObjectConst p, String& err, String& changed) {
  Settings s = cur;  // work on a copy: all-or-nothing
  changed = "";
  if (!p["camera_id"].isNull()) {
    char id[40] = "";
    if (!get_str(p, "camera_id", id, sizeof id, err, "config")) return false;
    if (!tl::valid_camera_id(id)) {
      err = "camera_id: 1-32 letters, digits, '.', '_' or '-' (starting with a letter or digit)";
      return false;
    }
    strlcpy(s.camera_id, id, sizeof s.camera_id);
  }
  JsonObjectConst sc = p["schedule"];
  if (!sc.isNull()) {
    int iv = s.interval_s;
    if (!get_bool(sc, "enabled", s.enabled, err, "schedule")) return false;
    if (!get_int(sc, "interval_seconds", MIN_INTERVAL_S, MAX_INTERVAL_S, iv, err, "schedule")) return false;
    s.interval_s = iv;
    if (sc["active_hours"].is<JsonArrayConst>()) {
      JsonArrayConst a = sc["active_hours"];
      int st, en;
      if (a.size() != 2 || !tl::parse_hhmm(a[0] | "", &st) || !tl::parse_hhmm(a[1] | "", &en)) {
        err = "schedule.active_hours must be null or [\"HH:MM\", \"HH:MM\"]";
        return false;
      }
      s.active_enabled = true;
      s.active_start = st;
      s.active_end = en;
    } else if (sc.containsKey("active_hours") && sc["active_hours"].isNull()) {
      s.active_enabled = false;
    }
    JsonObjectConst sd = sc["skip_dark"];
    if (!sd.isNull()) {
      if (!get_bool(sd, "enabled", s.skip_dark, err, "schedule.skip_dark")) return false;
      if (!sd["min_brightness"].isNull()) {
        float f = sd["min_brightness"].as<float>();
        if (!(sd["min_brightness"].is<float>() || sd["min_brightness"].is<int>()) || f < 0 || f > 255) {
          err = "schedule.skip_dark.min_brightness must be 0..255";
          return false;
        }
        s.min_brightness = f;
      }
    }
  }
  JsonObjectConst c = p["camera"];
  if (!c.isNull()) {
    if (!c["resolution"].isNull()) {
      char r[8] = "";
      if (!get_str(c, "resolution", r, sizeof r, err, "camera")) return false;
      if (config_framesize(r) < 0) {
        err = "camera.resolution must be UXGA, SXGA, XGA, SVGA or VGA";
        return false;
      }
      strlcpy(s.resolution, r, sizeof s.resolution);
    }
    if (!get_int(c, "jpeg_quality", 4, 63, s.jpeg_quality, err, "camera")) return false;
    if (!get_bool(c, "vflip", s.vflip, err, "camera")) return false;
    if (!get_bool(c, "hmirror", s.hmirror, err, "camera")) return false;
    if (!get_int(c, "brightness", -2, 2, s.brightness, err, "camera")) return false;
    if (!get_int(c, "contrast", -2, 2, s.contrast, err, "camera")) return false;
    if (!get_int(c, "saturation", -2, 2, s.saturation, err, "camera")) return false;
    if (!get_bool(c, "awb", s.awb, err, "camera")) return false;
    if (!get_int(c, "wb_mode", 0, 4, s.wb_mode, err, "camera")) return false;
    if (!get_bool(c, "awb_gain", s.awb_gain, err, "camera")) return false;
    if (!get_bool(c, "aec", s.aec, err, "camera")) return false;
    if (!get_int(c, "aec_value", 0, 1200, s.aec_value, err, "camera")) return false;
    if (!get_int(c, "ae_level", -2, 2, s.ae_level, err, "camera")) return false;
    if (!get_bool(c, "aec2", s.aec2, err, "camera")) return false;
    if (!get_bool(c, "agc", s.agc, err, "camera")) return false;
    if (!get_int(c, "agc_gain", 0, 30, s.agc_gain, err, "camera")) return false;
    if (!get_int(c, "gainceiling", 0, 6, s.gainceiling, err, "camera")) return false;
    if (!get_bool(c, "lenc", s.lenc, err, "camera")) return false;
    if (!get_int(c, "settle_frames", 0, 10, s.settle_frames, err, "camera")) return false;
    if (!get_bool(c, "flash_fill", s.flash_fill, err, "camera")) return false;
    if (!get_int(c, "flash_duty", 1, 100, s.flash_duty, err, "camera")) return false;
  }
  JsonObjectConst d = p["device"];
  if (!d.isNull()) {
    if (!get_bool(d, "status_led", s.status_led, err, "device")) return false;
  }
  JsonObjectConst n = p["network"];
  if (!n.isNull()) {
    if (!get_str(n, "ap_ssid", s.ap_ssid, sizeof s.ap_ssid, err, "network")) return false;
    if (!get_int(n, "ap_channel", 1, 13, s.ap_channel, err, "network")) return false;
    if (!n["ap_password"].isNull()) {
      char pw[80] = "";
      if (!get_str(n, "ap_password", pw, sizeof pw, err, "network")) return false;
      if (!tl::valid_wpa2_password(pw)) {
        err = "network.ap_password must be 8-63 characters";
        return false;
      }
      strlcpy(s.ap_password, pw, sizeof s.ap_password);
    }
    if (!get_str(n, "sta_ssid", s.sta_ssid, sizeof s.sta_ssid, err, "network")) return false;
    if (!n["sta_password"].isNull()) {
      char pw[80] = "";
      if (!get_str(n, "sta_password", pw, sizeof pw, err, "network")) return false;
      if (pw[0] && !tl::valid_wpa2_password(pw)) {
        err = "network.sta_password must be empty (open network) or 8-63 characters";
        return false;
      }
      strlcpy(s.sta_password, pw, sizeof s.sta_password);
    }
    if (!s.sta_ssid[0]) s.sta_password[0] = 0;  // forgetting the network forgets its password
  }
  JsonObjectConst t = p["time"];
  if (!t.isNull()) {
    char tz[64];
    strlcpy(tz, s.tz_posix, sizeof tz);
    if (!get_str(t, "tz_posix", tz, sizeof tz, err, "time")) return false;
    if (!tl::valid_posix_tz(tz)) {
      err = "time.tz_posix is not a valid POSIX TZ rule";
      return false;
    }
    strlcpy(s.tz_posix, tz, sizeof s.tz_posix);
    if (!get_str(t, "tz_name", s.tz_name, sizeof s.tz_name, err, "time")) return false;
  }
  if (!get_bool(p, "setup_done", s.setup_done, err, "config")) return false;

  // what changed (coarse: drives camera re-apply, network restart, events.csv)
  auto add = [&](const char* k) {
    if (changed.length()) changed += ",";
    changed += k;
  };
  if (strcmp(s.camera_id, cur.camera_id)) add("camera_id");
  if (s.enabled != cur.enabled) add("enabled");
  if (s.interval_s != cur.interval_s || s.active_enabled != cur.active_enabled ||
      s.active_start != cur.active_start || s.active_end != cur.active_end || s.skip_dark != cur.skip_dark ||
      s.min_brightness != cur.min_brightness)
    add("schedule");
  if (strcmp(s.resolution, cur.resolution) || s.jpeg_quality != cur.jpeg_quality || s.vflip != cur.vflip ||
      s.hmirror != cur.hmirror || s.brightness != cur.brightness || s.contrast != cur.contrast ||
      s.saturation != cur.saturation || s.awb != cur.awb || s.wb_mode != cur.wb_mode ||
      s.awb_gain != cur.awb_gain || s.aec != cur.aec || s.aec_value != cur.aec_value ||
      s.ae_level != cur.ae_level || s.aec2 != cur.aec2 || s.agc != cur.agc || s.agc_gain != cur.agc_gain ||
      s.gainceiling != cur.gainceiling || s.lenc != cur.lenc || s.settle_frames != cur.settle_frames ||
      s.flash_fill != cur.flash_fill || s.flash_duty != cur.flash_duty)
    add("camera");
  if (strcmp(s.ap_ssid, cur.ap_ssid) || s.ap_channel != cur.ap_channel || strcmp(s.ap_password, cur.ap_password) ||
      strcmp(s.sta_ssid, cur.sta_ssid) || strcmp(s.sta_password, cur.sta_password) ||
      strcmp(s.camera_id, cur.camera_id))
    add("network");
  if (strcmp(s.tz_posix, cur.tz_posix) || strcmp(s.tz_name, cur.tz_name)) add("time");
  if (s.status_led != cur.status_led) add("device");
  if (s.setup_done != cur.setup_done) add("setup_done");
  cur = s;
  return true;
}

// ---- NVS --------------------------------------------------------------------------------

bool config_save() {
  JsonDocument doc;
  config_to_json(g_cfg, doc.to<JsonObject>());
  doc["network"].remove("ap_password_set");
  doc["network"].remove("sta_password_set");
  String js;
  serializeJson(doc, js);
  Preferences p;
  if (!p.begin("trellis", false)) return false;
  bool ok = p.putString("cfg", js) > 0;
  p.putString("ap_pw", g_cfg.ap_password);
  p.putString("sta_pw", g_cfg.sta_password);
  p.end();
  return ok;
}

// A board that ran other firmware first (e.g. the ESPHome demo) keeps that firmware's NVS
// entries: flashing an app does not erase NVS. Trellis only reads its own namespaces
// ("trellis", "clock", "stats"), so foreign entries are never mistaken for settings, but
// they take space. Log what is there and drop the known-foreign "esphome" namespace.
static void nvs_housekeeping() {
  nvs_stats_t st;
  if (nvs_get_stats(NULL, &st) == ESP_OK) {
    Serial.printf("NVS: %u of %u entries used, %u namespaces\n", (unsigned)st.used_entries,
                  (unsigned)st.total_entries, (unsigned)st.namespace_count);
  }
  std::set<std::string> spaces;
  nvs_iterator_t it = NULL;
  esp_err_t e = nvs_entry_find(NVS_DEFAULT_PART_NAME, NULL, NVS_TYPE_ANY, &it);
  while (e == ESP_OK) {
    nvs_entry_info_t info;
    nvs_entry_info(it, &info);
    spaces.insert(info.namespace_name);
    e = nvs_entry_next(&it);
  }
  nvs_release_iterator(it);
  std::string list;
  for (const auto& n : spaces) list += (list.empty() ? "" : ", ") + n;
  if (!list.empty()) Serial.printf("NVS namespaces: %s\n", list.c_str());
  if (spaces.count("esphome")) {
    nvs_handle_t h;
    if (nvs_open("esphome", NVS_READWRITE, &h) == ESP_OK) {
      bool ok = nvs_erase_all(h) == ESP_OK && nvs_commit(h) == ESP_OK;
      nvs_close(h);
      Serial.printf("NVS: old ESPHome settings %s\n", ok ? "removed" : "could not be removed");
    }
  }
}

// One-time rename after the product name changed from Trellis-CAM Light to Trellis-CAM Lite:
// "Trellis-LIGHT<n>" -> "Trellis-LITE<n>" for the camera ID and an explicit hotspot name. The
// NVS namespace and keys are unchanged, so every other setting (and the passwords) is kept.
// New photos then go to trellis-data/Trellis-LITE<n>/ (older ones stay where they are).
static void migrate_legacy_names() {
  JsonDocument doc;
  std::string to;
  if (tl::rename_legacy_id(g_cfg.camera_id, to) && tl::valid_camera_id(to.c_str())) {
    doc["camera_id"]["from"] = g_cfg.camera_id;
    doc["camera_id"]["to"] = to;
    strlcpy(g_cfg.camera_id, to.c_str(), sizeof g_cfg.camera_id);
  }
  if (tl::rename_legacy_id(g_cfg.ap_ssid, to)) {
    doc["ap_ssid"]["from"] = g_cfg.ap_ssid;
    doc["ap_ssid"]["to"] = to;
    strlcpy(g_cfg.ap_ssid, to.c_str(), sizeof g_cfg.ap_ssid);
  }
  if (doc.size() == 0) return;
  doc["reason"] = "product renamed Trellis-CAM Light -> Trellis-CAM Lite";
  doc["saved"] = config_save();
  s_renamed = "";
  serializeJson(doc, s_renamed);
  Serial.printf("[config] renamed: %s\n", s_renamed.c_str());
}

void config_begin() {
  if (!g_cfg_mutex) g_cfg_mutex = xSemaphoreCreateMutex();
  nvs_housekeeping();
  Preferences p;
  p.begin("trellis", true);
  String js = p.getString("cfg", "");
  String ap = p.getString("ap_pw", "");
  String sta = p.getString("sta_pw", "");
  p.end();
  if (js.length()) {
    JsonDocument doc;
    if (deserializeJson(doc, js) == DeserializationError::Ok) {
      String err, ch;
      Settings s;
      if (config_apply_json(s, doc.as<JsonObjectConst>(), err, ch)) {
        g_cfg = s;
      } else {
        log_e("stored settings invalid (%s): defaults used", err.c_str());
      }
    }
  }
  strlcpy(g_cfg.ap_password, ap.c_str(), sizeof g_cfg.ap_password);
  strlcpy(g_cfg.sta_password, sta.c_str(), sizeof g_cfg.sta_password);
  s_first_boot = !tl::valid_wpa2_password(g_cfg.ap_password);
  migrate_legacy_names();
}

const String& config_renamed() { return s_renamed; }

bool config_first_boot() { return s_first_boot; }
