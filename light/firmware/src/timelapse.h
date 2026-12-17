// Timelapse: wall-clock aligned schedule, capture pipeline (JPEG + thumbnail + sidecar + CSV rows),
// dark skip, focus/exposure measurements for the wizard, camera failure handling.
#pragma once

#include <Arduino.h>

struct LastCapture {
  bool valid = false;
  bool skipped = false;   // dark slot (nothing stored)
  int64_t epoch = 0;
  char rel[96] = "";      // "YYYY-MM-DD/<stem>.jpg"
  char trigger[10] = "";
  char time_source[12] = "";
  char reason[48] = "";
  float brightness = -1;
  float clipped_high = -1;
  uint32_t bytes = 0;
  int width = 0, height = 0;
  uint32_t ms_taken = 0;  // capture pipeline duration
};

struct CaptureResult {
  bool ok = false;
  bool skipped = false;
  int http = 200;
  String error;
  LastCapture rec;
};

struct FocusResult {
  bool ok = false;
  double score = 0;
  double brightness = 0;
  double clipped_high = 0;
  double clipped_low = 0;
  uint32_t ms = 0;
  String error;
};

void timelapse_begin();
CaptureResult timelapse_capture(const char* trigger, bool apply_dark_skip);
FocusResult timelapse_measure(int framesize);  // focus score + exposure stats on a live frame
size_t timelapse_snapshot(uint8_t** out, int framesize);  // JPEG in a PSRAM buffer (free()), 0 on failure

// Can the schedule run? Empty string = yes, else a message for people.
String timelapse_blocker();
const char* timelapse_state();  // running | paused | waiting_clock | no_card | card_full | camera_error
int64_t timelapse_next_epoch();
LastCapture timelapse_last();
int64_t timelapse_last_photo_epoch();  // 0: none
uint32_t timelapse_photos_boot();
uint32_t timelapse_photos_total();
uint32_t timelapse_skipped_dark();
double timelapse_avg_bytes();
void timelapse_kick();  // settings changed: recompute the next slot now
void timelapse_set_stream_active(bool on);
