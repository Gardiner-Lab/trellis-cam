// HTTP: the web pages + JSON API on port 80 (esp_http_server), the MJPEG live view on port 81.
#pragma once

#include <Arduino.h>

void web_begin();
bool web_restart_pending();  // an OTA update / restart was requested: main loop restarts
const char* reset_reason_name(int reason);
uint32_t boot_count();
void web_set_boot_info(int reset_reason, uint32_t boots);
