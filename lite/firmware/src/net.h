// Wi-Fi: the camera's own hotspot (WPA2, captive DNS, mDNS <host>.local) by default; an optional
// client Wi-Fi for setup that falls back to the hotspot when it cannot join or drops for 60 s.
#pragma once

#include <Arduino.h>
#include <ArduinoJson.h>

void net_begin();
void net_tick();                  // call often (DNS replies)
void net_restart_soon();          // apply changed network settings in ~2 s
void net_status_json(JsonObject o);
bool net_ap_active();
String net_ip();                  // the address people should open
void net_print_setup(bool with_password);  // serial: SSID, password, URL
int net_ap_clients();
void net_scan_json(JsonArray out);
const char* net_password_source();  // "random" | "build" | "set"
