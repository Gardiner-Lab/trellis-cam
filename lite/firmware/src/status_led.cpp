#include "status_led.h"

#include "config.h"

#define STATUS_LED_GPIO 33

static volatile int s_pending = 0;
static uint32_t s_phase_ms = 0;
static int s_step = 0;  // even: on, odd: off
static uint32_t s_last_problem_ms = 0;

static void led(bool on) { digitalWrite(STATUS_LED_GPIO, on ? LOW : HIGH); }

void status_led_begin() {
  pinMode(STATUS_LED_GPIO, OUTPUT);
  led(false);
}

void status_led_blink(int n) {
  if (s_pending < 6) s_pending += n;
}

void status_led_tick(bool problem) {
  const uint32_t now = millis();
  if (!g_cfg.status_led) {
    s_pending = 0;
    led(false);
    return;
  }
  if (problem && now - s_last_problem_ms > 5000 && s_pending == 0) {
    s_last_problem_ms = now;
    s_pending = 2;
  }
  if (s_pending <= 0) {
    led(false);
    s_step = 0;
    return;
  }
  if (now - s_phase_ms < 120) return;
  s_phase_ms = now;
  if (s_step % 2 == 0) {
    led(true);
  } else {
    led(false);
    s_pending--;
  }
  s_step++;
}
