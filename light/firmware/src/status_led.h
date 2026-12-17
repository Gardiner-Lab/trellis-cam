// Red LED on the back of the ESP32-CAM (GPIO33, active low): one short blink per photo,
// a double blink every 5 s while something needs attention (no card, camera error, clock unset).
#pragma once

#include <Arduino.h>

void status_led_begin();
void status_led_blink(int n);       // queue n short blinks
void status_led_tick(bool problem); // call every ~50 ms from the main loop
