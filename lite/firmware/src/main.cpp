// Trellis-CAM Lite firmware: ESP32-CAM (AI-Thinker) + OV2640 + microSD timelapse camera with its
// own hotspot and web pages. See lite/README.md.
#include <Arduino.h>
#include <Preferences.h>
#include <base64.h>
#include <esp_ota_ops.h>
#include <esp_task_wdt.h>
#include <nvs_flash.h>

#include "cam.h"
#include "clock.h"
#include "config.h"
#include "net.h"
#include "status_led.h"
#include "storage.h"
#include "timelapse.h"
#include "web.h"

static esp_reset_reason_t s_reset;
static uint32_t s_boots = 0;
static bool s_app_confirmed = false;

// New firmware (after an OTA update) must prove itself for 60 s - camera, web server and the
// scheduler running - before it is marked good; a crash before that boots the previous one.
extern "C" bool verifyRollbackLater() { return true; }

static void confirm_app_if_healthy() {
  if (s_app_confirmed || millis() < 60000) return;
  s_app_confirmed = true;
  const esp_partition_t* run = esp_ota_get_running_partition();
  esp_ota_img_states_t st;
  if (esp_ota_get_state_partition(run, &st) == ESP_OK && st == ESP_OTA_IMG_PENDING_VERIFY) {
    esp_ota_mark_app_valid_cancel_rollback();
    event_log("ota_confirmed", "{\"version\": \"" TRELLIS_LITE_VERSION "\"}");
    Serial.println("[ota] new firmware confirmed");
  }
}

static void print_status() {
  SdInfo sd = storage_info();
  LastCapture lc = timelapse_last();
  const int64_t now = clock_now();
  Serial.println();
  Serial.printf("Trellis-CAM Lite %s (%s)  camera_id=%s\n", TRELLIS_LITE_VERSION, TRELLIS_BUILD_ID, g_cfg.camera_id);
  Serial.printf("  state      : %s%s%s\n", timelapse_state(), timelapse_blocker().length() ? " - " : "",
                timelapse_blocker().c_str());
  Serial.printf("  clock      : %s (%s) tz=%s %s\n", tl::fmt_local_iso(now, clock_offset_at(now)).c_str(),
                clock_source_name(clock_source()), g_cfg.tz_posix, g_cfg.tz_name);
  Serial.printf("  schedule   : every %d s%s, next %s\n", g_cfg.interval_s, g_cfg.active_enabled ? " (active hours)" : "",
                timelapse_next_epoch() > 0 ? tl::fmt_utc_iso(timelapse_next_epoch()).c_str() : "-");
  Serial.printf("  camera     : %s PID 0x%04x %s\n", cam_sensor_name(), cam_pid(), cam_ok() ? "ok" : cam_error());
  Serial.printf("  microSD    : %s %s total %.0f MB free %.0f MB %s\n", sd.mounted ? "mounted" : "NOT mounted", sd.name,
                sd.total_bytes / 1048576.0, sd.free_bytes / 1048576.0, sd.error);
  Serial.printf("  photos     : %u total, %u this boot, %u dark skipped; last %s\n", timelapse_photos_total(),
                timelapse_photos_boot(), timelapse_skipped_dark(), lc.valid ? lc.rel : "-");
  Serial.printf("  wifi       : %s \"%s\" ip %s, %d client(s), host %s.local, password source %s\n",
                net_ap_active() ? "hotspot" : "client", net_ap_active() ? config_ap_ssid() : g_cfg.sta_ssid,
                net_ip().c_str(), net_ap_clients(), config_hostname().c_str(), net_password_source());
  Serial.printf("  memory     : heap %u free (min %u), PSRAM %u/%u free\n", ESP.getFreeHeap(), ESP.getMinFreeHeap(),
                ESP.getFreePsram(), ESP.getPsramSize());
  Serial.printf("  boot       : #%u, reset reason %s, uptime %lu s\n", s_boots, reset_reason_name(s_reset),
                (unsigned long)(millis() / 1000));
}

static void print_help() {
  Serial.println("Commands: status | show setup | set id <name> | set appass <8-63 chars> | forget wifi | capture | snap |");
  Serial.println("          restart | factory-reset YES | help");
}

static void handle_command(String line) {
  line.trim();
  if (!line.length()) return;
  if (line == "help" || line == "?") {
    print_help();
  } else if (line == "status") {
    print_status();
  } else if (line == "show setup" || line == "setup") {
    net_print_setup(true);
  } else if (line.startsWith("set appass ")) {
    String pw = line.substring(11);
    if (!tl::valid_wpa2_password(pw.c_str())) {
      Serial.println("Password must be 8-63 printable characters.");
      return;
    }
    xSemaphoreTake(g_cfg_mutex, portMAX_DELAY);
    strlcpy(g_cfg.ap_password, pw.c_str(), sizeof g_cfg.ap_password);
    config_save();
    xSemaphoreGive(g_cfg_mutex);
    Preferences p;
    p.begin("trellis", false);
    p.putString("pw_src", "set");
    p.end();
    event_log("settings_changed", "{\"changed\": \"network\", \"via\": \"serial\"}");
    Serial.printf("Hotspot password changed (%u characters). The hotspot restarts in 2 s.\n", (unsigned)pw.length());
    net_restart_soon();
  } else if (line.startsWith("set id ")) {
    // rename the camera (hotspot name and <id>.local follow unless a separate hotspot name is set)
    String id = line.substring(7);
    id.trim();
    JsonDocument in;
    in["camera_id"] = id;
    String err, changed;
    xSemaphoreTake(g_cfg_mutex, portMAX_DELAY);
    bool ok = config_apply_json(g_cfg, in.as<JsonObjectConst>(), err, changed);
    if (ok && changed.length()) config_save();
    xSemaphoreGive(g_cfg_mutex);
    if (!ok) {
      Serial.printf("Not changed: %s\n", err.c_str());
      return;
    }
    if (!changed.length()) {
      Serial.printf("Camera is already called %s.\n", g_cfg.camera_id);
      return;
    }
    event_log("settings_changed", "{\"changed\": \"camera_id\", \"via\": \"serial\"}");
    Serial.printf("Camera renamed to %s (hotspot %s, http://%s.local/). Wi-Fi restarts in 2 s.\n",
                  g_cfg.camera_id, config_ap_ssid(), config_hostname().c_str());
    net_restart_soon();
  } else if (line == "forget wifi") {
    xSemaphoreTake(g_cfg_mutex, portMAX_DELAY);
    g_cfg.sta_ssid[0] = 0;
    g_cfg.sta_password[0] = 0;
    config_save();
    xSemaphoreGive(g_cfg_mutex);
    Serial.println("Client Wi-Fi forgotten: hotspot only.");
    net_restart_soon();
  } else if (line == "capture") {
    CaptureResult r = timelapse_capture("manual", false);
    Serial.printf("capture: %s %s\n", r.ok ? "ok" : "FAILED", r.ok ? r.rec.rel : r.error.c_str());
  } else if (line == "snap") {
    // a QVGA JPEG as base64 between markers (to check the camera without Wi-Fi)
    uint8_t* jpg = nullptr;
    size_t n = timelapse_snapshot(&jpg, FRAMESIZE_QVGA);
    if (n) {
      String b = base64::encode(jpg, n);
      Serial.printf("-----BEGIN SNAPSHOT %u-----\n", (unsigned)n);
      for (size_t i = 0; i < b.length(); i += 76) Serial.println(b.substring(i, i + 76));
      Serial.println("-----END SNAPSHOT-----");
    } else {
      Serial.println("snap: no picture");
    }
    if (jpg) free(jpg);
  } else if (line == "restart") {
    event_log("restart", "{\"reason\": \"serial\"}");
    events_flush();
    delay(200);
    ESP.restart();
  } else if (line == "factory-reset YES") {
    Serial.println("Erasing all settings (photos on the card are kept)...");
    nvs_flash_erase();
    delay(200);
    ESP.restart();
  } else {
    Serial.printf("Unknown command '%s'. ", line.c_str());
    print_help();
  }
}

void setup() {
  flash_begin();  // GPIO4 low first: the white LED must never flash by accident
  Serial.begin(115200);
  delay(50);
  s_reset = esp_reset_reason();
  Serial.printf("\n\nTrellis-CAM Lite %s (%s) starting, reset reason: %s\n", TRELLIS_LITE_VERSION, TRELLIS_BUILD_ID,
                reset_reason_name(s_reset));
  status_led_begin();
  {
    Preferences p;
    p.begin("trellis", false);
    s_boots = p.getUInt("boots", 0) + 1;
    p.putUInt("boots", s_boots);
    p.end();
  }
  web_set_boot_info(s_reset, s_boots);
  config_begin();
  clock_apply_tz(g_cfg.tz_posix);
  clock_begin(s_reset);
  Serial.printf("[clock] %s (%s)\n", tl::fmt_utc_iso(clock_now()).c_str(), clock_source_name(clock_source()));
  Serial.printf("[mem] PSRAM %u bytes (%u free), heap %u free\n", ESP.getPsramSize(), ESP.getFreePsram(),
                ESP.getFreeHeap());
  if (!psramFound()) Serial.println("[mem] WARNING: no PSRAM - UXGA photos will not work");

  // task watchdog: 60 s for our tasks (a photo + SD write takes a few seconds)
  esp_task_wdt_config_t wdt = {};
  wdt.timeout_ms = 60000;
  wdt.idle_core_mask = 0;
  wdt.trigger_panic = true;
  esp_task_wdt_reconfigure(&wdt);

  bool cam = cam_begin();
  if (cam)
    Serial.printf("[camera] %s detected (PID 0x%04x)\n", cam_sensor_name(), cam_pid());
  else
    Serial.printf("[camera] %s\n", cam_error());
  storage_begin();
  SdInfo sd = storage_info();
  if (sd.mounted)
    Serial.printf("[sd] card \"%s\" mounted (1-bit): %.0f MB total, %.0f MB free\n", sd.name, sd.total_bytes / 1048576.0,
                  sd.free_bytes / 1048576.0);
  else
    Serial.printf("[sd] %s - photos cannot start until a FAT32 microSD card is inserted\n", sd.error);

  String rr = String("{\"reset_reason\": \"") + reset_reason_name(s_reset) + "\", \"version\": \"" TRELLIS_LITE_VERSION
              "\", \"boot\": " + s_boots + ", \"time_source\": \"" + clock_source_name(clock_source()) +
              "\", \"camera\": \"" + cam_sensor_name() + "\"}";
  event_log("boot", rr);
  if (config_renamed().length()) event_log("camera_renamed", config_renamed());  // Light -> Lite, once

  net_begin();
  web_begin();
  timelapse_begin();
  if (config_first_boot()) {
    Serial.println("[setup] first boot: hotspot password created (shown once below; 'show setup' prints it again)");
    net_print_setup(true);
  } else {
    net_print_setup(false);
  }
  if (g_cfg.enabled && timelapse_blocker().length())
    Serial.printf("[schedule] photos are ON but waiting: %s\n", timelapse_blocker().c_str());
  else if (!g_cfg.enabled)
    Serial.printf("[schedule] photos are not started%s\n",
                  timelapse_blocker().length() ? (String(" (") + timelapse_blocker() + ")").c_str() : "");
  Serial.printf("[ready] heap %u free, PSRAM %u free. Type 'help' for serial commands.\n", ESP.getFreeHeap(),
                ESP.getFreePsram());
  esp_task_wdt_add(nullptr);  // the loop below (DNS, LED, serial) is watched too
}

void loop() {
  static String line;
  static uint32_t last_led = 0;
  esp_task_wdt_reset();
  net_tick();
  while (Serial.available()) {
    char ch = (char)Serial.read();
    if (ch == '\n' || ch == '\r') {
      if (line.length()) handle_command(line);
      line = "";
    } else if (line.length() < 100) {
      line += ch;
    }
  }
  if (millis() - last_led >= 50) {
    last_led = millis();
    const char* st = timelapse_state();
    bool problem = strcmp(st, "running") != 0 && strcmp(st, "paused") != 0;
    status_led_tick(problem);
  }
  confirm_app_if_healthy();
  if (web_restart_pending()) {
    delay(1500);
    ESP.restart();
  }
  delay(10);
}
