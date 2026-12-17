// microSD storage (SDMMC 1-bit: CLK 14, CMD 15, D0 2 - GPIO4/the flash LED stays free),
// the Pi's folder layout under /trellis-data/<camera_id>/, CSV logs and events.csv.
#pragma once

#include <Arduino.h>

#include <string>

#define SD_BASE "/sdcard"

struct SdInfo {
  bool mounted = false;
  bool card_seen = false;     // a card answered at least once since boot
  bool write_error = false;   // the last write failed
  bool full = false;          // free space below the floor
  uint64_t total_bytes = 0;
  uint64_t free_bytes = 0;
  uint32_t free_checked_ms = 0;
  char name[12] = "";         // card product name
  char error[96] = "";        // why it is not usable (shown on the page)
  uint32_t mounts = 0;
};

constexpr uint64_t SD_FLOOR_BYTES = 20ull * 1024 * 1024;  // keep this much free; photos stop below

void storage_begin();
void storage_tick();  // every few seconds: presence check, remount, free space (call from one task)
bool storage_ok();    // mounted, writable, not full
SdInfo storage_info();
void storage_lock();
void storage_unlock();

// /sdcard/trellis-data/<camera_id>
String storage_cam_dir();
bool storage_mkdirs(const String& dir);
// Write a whole file atomically (<path>.part, fsync, rename). Returns false on any error.
bool storage_write_file(const String& path, const uint8_t* data, size_t len);
// Append to a CSV, writing `header` first if the file is new/empty. fsync'ed.
bool storage_append_csv(const String& path, const std::string& header, const std::string& row);
void storage_note_written(size_t bytes);  // keeps the free-space figure current between checks
bool storage_test_write(String& msg);     // wizard: write + read back + delete a test file
void storage_force_check();               // next tick re-probes immediately

// events.csv (queued in RAM while the card or the clock is not ready; up to 24 events)
void event_log(const char* event, const String& details_json);
void events_flush();
