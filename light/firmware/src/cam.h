// OV2640 camera (AI-Thinker ESP32-CAM pinout): one init at boot with UXGA-sized PSRAM buffers;
// photo / live view / focus frames switch the frame size on the fly under one mutex.
#pragma once

#include <Arduino.h>
#include <esp_camera.h>

#include "config.h"

constexpr size_t CAM_JPEG_CAP = 512 * 1024;  // largest JPEG we accept (UXGA, quality 4-10)

bool cam_begin();
bool cam_ok();
const char* cam_sensor_name();
int cam_pid();
const char* cam_error();
uint32_t cam_consecutive_failures();
uint32_t cam_total_failures();
uint32_t cam_reinits();

void cam_lock();
bool cam_lock_timeout(uint32_t ms);
void cam_unlock();

// Apply the image settings (OV2640 controls). Takes the lock.
void cam_apply(const Settings& s);

// With the lock held: a fresh JPEG at `framesize` / `quality` copied into `dst` (PSRAM).
// Throws away stale buffered frames and `settle` more. Returns the length (0 on failure).
size_t cam_grab_copy(int framesize, int quality, int settle, uint8_t* dst, size_t cap, int* w, int* h);
// Same, but hands out the driver's frame buffer (return it with cam_return()). For live view.
camera_fb_t* cam_grab_fb(int framesize, int quality, int settle);
void cam_return(camera_fb_t* fb);

// Current auto exposure / gain read back from the sensor (for "lock now").
bool cam_read_exposure(int* aec_value, int* agc_index);

bool cam_reinit(const char* why);  // de-init + init + re-apply settings (lock held by caller)
void cam_note_result(bool ok);

// The white LED on GPIO4. Never on unless camera.flash_fill is enabled.
void flash_begin();
void flash_set(bool on, int duty_pct);
