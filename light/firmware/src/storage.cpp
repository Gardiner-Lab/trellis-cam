#include "storage.h"

#include <dirent.h>
#include <driver/sdmmc_host.h>
#include <errno.h>
#include <esp_vfs_fat.h>
#include <sdmmc_cmd.h>
#include <sys/stat.h>
#include <unistd.h>

#include "clock.h"
#include "config.h"
#include "logic/logic.h"

static SemaphoreHandle_t s_mutex = nullptr;
static SdInfo s_info;
static sdmmc_card_t* s_card = nullptr;
static uint32_t s_next_probe_ms = 0;
static uint32_t s_next_free_ms = 0;
static bool s_force = false;

struct QueuedEvent {
  uint32_t ms;
  String event;
  String details;
};
static constexpr int EVQ_MAX = 24;
static QueuedEvent s_evq[EVQ_MAX];
static int s_evq_n = 0;
static uint32_t s_evq_dropped = 0;

void storage_lock() { xSemaphoreTakeRecursive(s_mutex, portMAX_DELAY); }
void storage_unlock() { xSemaphoreGiveRecursive(s_mutex); }

SdInfo storage_info() {
  storage_lock();
  SdInfo i = s_info;
  storage_unlock();
  return i;
}

bool storage_ok() { return s_info.mounted && !s_info.full; }

String storage_cam_dir() { return String(SD_BASE "/trellis-data/") + g_cfg.camera_id; }

static void set_error(const char* e) { strlcpy(s_info.error, e ? e : "", sizeof s_info.error); }

static void write_marker() {
  const char* path = SD_BASE "/TRELLIS_CAMERA.txt";
  struct stat st;
  if (stat(path, &st) == 0) return;
  FILE* f = fopen(path, "w");
  if (!f) return;
  fprintf(f,
          "Trellis Cam photo card (Trellis-CAM Light). Photos: trellis-data/<camera_id>/YYYY-MM-DD/\n"
          "Pause photos in the web page before taking the card out.\n"
          "camera_id=%s\n",
          g_cfg.camera_id);
  fclose(f);
}

static void update_free_locked() {
  uint64_t total = 0, freeb = 0;
  if (esp_vfs_fat_info(SD_BASE, &total, &freeb) == ESP_OK) {
    s_info.total_bytes = total;
    s_info.free_bytes = freeb;
    s_info.free_checked_ms = millis();
    bool was_full = s_info.full;
    s_info.full = freeb < SD_FLOOR_BYTES;
    if (s_info.full && !was_full) {
      set_error("microSD card is full");
      event_log("sd_full", String("{\"free_mb\": ") + String(freeb / 1048576.0, 1) + "}");
    } else if (!s_info.full && was_full) {
      set_error("");
    }
  }
}

static bool mount_locked() {
  sdmmc_host_t host = SDMMC_HOST_DEFAULT();
  host.max_freq_khz = SDMMC_FREQ_DEFAULT;  // 20 MHz: reliable with the board's long traces
  sdmmc_slot_config_t slot = SDMMC_SLOT_CONFIG_DEFAULT();
  slot.width = 1;  // 1-bit: D1 (GPIO4 = flash LED), D2 (12), D3 (13) unused
  slot.flags |= SDMMC_SLOT_FLAG_INTERNAL_PULLUP;
  esp_vfs_fat_sdmmc_mount_config_t mc = {};
  mc.format_if_mount_failed = false;
  mc.max_files = 6;
  mc.allocation_unit_size = 16 * 1024;
  esp_err_t err = esp_vfs_fat_sdmmc_mount(SD_BASE, &host, &slot, &mc, &s_card);
  // the LED pin may have been touched by the host driver: force it off again
  pinMode(4, OUTPUT);
  digitalWrite(4, LOW);
  if (err != ESP_OK) {
    s_card = nullptr;
    s_info.mounted = false;
    if (err == ESP_FAIL) {
      set_error("microSD card is not FAT32 - format it as FAT32 on a computer");
    } else if (err == ESP_ERR_TIMEOUT || err == ESP_ERR_INVALID_RESPONSE || err == ESP_ERR_NOT_FOUND ||
               err == ESP_ERR_INVALID_STATE) {
      set_error("No microSD card");
    } else {
      char b[96];
      snprintf(b, sizeof b, "microSD card not readable (%s)", esp_err_to_name(err));
      set_error(b);
    }
    return false;
  }
  s_info.mounted = true;
  s_info.card_seen = true;
  s_info.write_error = false;
  s_info.mounts++;
  strlcpy(s_info.name, s_card->cid.name, sizeof s_info.name);
  set_error("");
  write_marker();
  update_free_locked();
  return true;
}

static void unmount_locked(const char* why) {
  if (s_card) esp_vfs_fat_sdcard_unmount(SD_BASE, s_card);
  s_card = nullptr;
  bool was = s_info.mounted;
  s_info.mounted = false;
  s_info.free_bytes = 0;
  s_info.total_bytes = 0;
  set_error(why);
  if (was) event_log("sd_removed", String("{\"reason\": \"") + tl::json_escape(why).c_str() + "\"}");
}

void storage_begin() {
  s_mutex = xSemaphoreCreateRecursiveMutex();
  esp_log_level_set("sdmmc_common", ESP_LOG_NONE);  // a missing card is a normal state here
  esp_log_level_set("sdmmc_sd", ESP_LOG_NONE);
  esp_log_level_set("vfs_fat_sdmmc", ESP_LOG_NONE);
  esp_log_level_set("sdmmc_req", ESP_LOG_NONE);
  esp_log_level_set("sdmmc_cmd", ESP_LOG_NONE);
  esp_log_level_set("sdmmc_init", ESP_LOG_NONE);
  storage_lock();
  if (mount_locked()) event_log("sd_mounted", String("{\"card\": \"") + s_info.name + "\", \"total_mb\": " +
                                                  String((double)s_info.total_bytes / 1048576.0, 0) + "}");
  storage_unlock();
  s_next_probe_ms = millis() + 5000;
  s_next_free_ms = millis() + 600000;
}

void storage_force_check() { s_force = true; }

void storage_tick() {
  uint32_t now = millis();
  if (!s_force && (int32_t)(now - s_next_probe_ms) < 0) return;
  s_force = false;
  storage_lock();
  if (s_info.mounted) {
    // CMD13: is the card still there? (hot removal)
    if (sdmmc_get_status(s_card) != ESP_OK) {
      unmount_locked("microSD card was removed");
    } else if (s_info.write_error) {
      // a write failed but the card answers: remount once to clear a confused FAT state
      unmount_locked("microSD write error - remounting");
      if (mount_locked()) event_log("sd_remounted", "{\"after\": \"write_error\"}");
    } else if ((int32_t)(now - s_next_free_ms) >= 0) {
      update_free_locked();
      s_next_free_ms = now + 600000;
    }
    s_next_probe_ms = now + 5000;
  } else {
    if (mount_locked()) {
      event_log("sd_mounted", String("{\"card\": \"") + s_info.name + "\", \"total_mb\": " +
                                  String((double)s_info.total_bytes / 1048576.0, 0) + "}");
      s_next_free_ms = now + 600000;
    }
    s_next_probe_ms = now + 15000;  // a missing card is probed every 15 s
  }
  storage_unlock();
  if (s_info.mounted) events_flush();
}

bool storage_mkdirs(const String& dir) {
  storage_lock();
  String acc;
  bool ok = true;
  int start = 0;
  while (start < (int)dir.length()) {
    int slash = dir.indexOf('/', start + 1);
    if (slash < 0) slash = dir.length();
    acc = dir.substring(0, slash);
    if (acc.length() > strlen(SD_BASE)) {
      struct stat st;
      if (stat(acc.c_str(), &st) != 0 && mkdir(acc.c_str(), 0775) != 0 && errno != EEXIST) {
        ok = false;
        break;
      }
    }
    start = slash;
  }
  storage_unlock();
  return ok;
}

static void note_failure(const char* what) {
  s_info.write_error = true;
  char b[96];
  snprintf(b, sizeof b, "microSD write failed (%s)", what);
  set_error(b);
  s_force = true;
}

bool storage_write_file(const String& path, const uint8_t* data, size_t len) {
  if (!s_info.mounted) return false;
  storage_lock();
  String tmp = path + ".part";
  bool ok = false;
  FILE* f = fopen(tmp.c_str(), "wb");
  if (f) {
    size_t w = fwrite(data, 1, len, f);
    ok = (w == len) && fflush(f) == 0 && fsync(fileno(f)) == 0;
    fclose(f);
    if (ok) {
      unlink(path.c_str());  // FAT rename does not replace
      ok = rename(tmp.c_str(), path.c_str()) == 0;
    }
    if (!ok) unlink(tmp.c_str());
  }
  if (ok) {
    storage_note_written(len);
    s_info.write_error = false;
    if (s_info.error[0] && strncmp(s_info.error, "microSD write failed", 20) == 0) set_error("");
  } else {
    note_failure(errno == ENOSPC ? "card full" : "file");
    if (errno == ENOSPC) s_info.full = true;
  }
  storage_unlock();
  return ok;
}

bool storage_append_csv(const String& path, const std::string& header, const std::string& row) {
  if (!s_info.mounted) return false;
  storage_lock();
  struct stat st;
  bool fresh = stat(path.c_str(), &st) != 0 || st.st_size == 0;
  bool ok = false;
  FILE* f = fopen(path.c_str(), "ab");
  if (f) {
    ok = true;
    if (fresh) ok = fwrite(header.data(), 1, header.size(), f) == header.size();
    ok = ok && fwrite(row.data(), 1, row.size(), f) == row.size();
    ok = ok && fflush(f) == 0 && fsync(fileno(f)) == 0;
    fclose(f);
  }
  if (ok)
    storage_note_written(row.size());
  else
    note_failure("csv");
  storage_unlock();
  return ok;
}

void storage_note_written(size_t bytes) {
  // FAT allocates whole clusters: round up to 32 kB
  uint64_t used = ((uint64_t)bytes + 32767) & ~32767ull;
  s_info.free_bytes = s_info.free_bytes > used ? s_info.free_bytes - used : 0;
  if (s_info.free_bytes < SD_FLOOR_BYTES && s_info.mounted && !s_info.full) {
    s_info.full = true;
    set_error("microSD card is full");
  }
}

bool storage_test_write(String& msg) {
  if (!s_info.mounted) {
    msg = s_info.error[0] ? s_info.error : "No microSD card";
    return false;
  }
  String dir = storage_cam_dir();
  if (!storage_mkdirs(dir)) {
    msg = "Could not create the photo folder on the card";
    return false;
  }
  static const char pattern[] = "Trellis-CAM Light write test 0123456789";
  String path = dir + "/.write-test";
  bool ok = storage_write_file(path, (const uint8_t*)pattern, sizeof pattern);
  if (ok) {
    storage_lock();
    char buf[sizeof pattern] = {0};
    FILE* f = fopen(path.c_str(), "rb");
    ok = f && fread(buf, 1, sizeof pattern, f) == sizeof pattern && memcmp(buf, pattern, sizeof pattern) == 0;
    if (f) fclose(f);
    unlink(path.c_str());
    storage_unlock();
  }
  msg = ok ? "Write test passed" : "Write test FAILED - try another card (FAT32, class 10)";
  return ok;
}

// ---------------------------------------------------------------------------- events.csv

void event_log(const char* event, const String& details_json) {
  Serial.printf("[event] %s %s\n", event, details_json.c_str());
  storage_lock();
  if (s_evq_n >= EVQ_MAX) {
    // drop the oldest
    for (int i = 1; i < EVQ_MAX; i++) s_evq[i - 1] = s_evq[i];
    s_evq_n--;
    s_evq_dropped++;
  }
  s_evq[s_evq_n].ms = millis();
  s_evq[s_evq_n].event = event;
  s_evq[s_evq_n].details = details_json;
  s_evq_n++;
  storage_unlock();
}

void events_flush() {
  if (!s_info.mounted || !clock_usable()) return;
  storage_lock();
  if (s_evq_n == 0) {
    storage_unlock();
    return;
  }
  String dir = storage_cam_dir();
  storage_mkdirs(dir);
  String path = dir + "/events.csv";
  std::string header = tl::csv_header(tl::EVENT_CSV_FIELDS, tl::EVENT_CSV_FIELD_COUNT);
  const int64_t now = clock_now();
  const uint32_t ms = millis();
  int done = 0;
  for (; done < s_evq_n; done++) {
    const QueuedEvent& e = s_evq[done];
    int64_t t = now - (int64_t)((ms - e.ms) / 1000);
    std::string row = tl::event_csv_row(t, clock_offset_at(t), e.event.c_str(), e.details.c_str());
    if (!storage_append_csv(path, header, row)) break;
  }
  for (int i = done; i < s_evq_n; i++) s_evq[i - done] = s_evq[i];
  s_evq_n -= done;
  storage_unlock();
}
