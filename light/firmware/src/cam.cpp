#include "cam.h"

#include "storage.h"

// AI-Thinker ESP32-CAM
#define PWDN_GPIO_NUM 32
#define RESET_GPIO_NUM -1
#define XCLK_GPIO_NUM 0
#define SIOD_GPIO_NUM 26
#define SIOC_GPIO_NUM 27
#define Y9_GPIO_NUM 35
#define Y8_GPIO_NUM 34
#define Y7_GPIO_NUM 39
#define Y6_GPIO_NUM 36
#define Y5_GPIO_NUM 21
#define Y4_GPIO_NUM 19
#define Y3_GPIO_NUM 18
#define Y2_GPIO_NUM 5
#define VSYNC_GPIO_NUM 25
#define HREF_GPIO_NUM 23
#define PCLK_GPIO_NUM 22

#define FLASH_GPIO 4
#define FLASH_LEDC_CHANNEL 7  // timer 3; the camera's XCLK uses LEDC timer 0 / channel 0

static SemaphoreHandle_t s_mutex = nullptr;
static bool s_ok = false;
static int s_pid = 0;
static char s_name[16] = "none";
static char s_err[96] = "";
static int s_cur_fs = -1;
static int s_cur_q = -1;
static uint32_t s_consec_fail = 0, s_total_fail = 0, s_reinits = 0;

bool cam_ok() { return s_ok; }
const char* cam_sensor_name() { return s_name; }
int cam_pid() { return s_pid; }
const char* cam_error() { return s_err; }
uint32_t cam_consecutive_failures() { return s_consec_fail; }
uint32_t cam_total_failures() { return s_total_fail; }
uint32_t cam_reinits() { return s_reinits; }

void cam_lock() { xSemaphoreTake(s_mutex, portMAX_DELAY); }
bool cam_lock_timeout(uint32_t ms) { return xSemaphoreTake(s_mutex, pdMS_TO_TICKS(ms)) == pdTRUE; }
void cam_unlock() { xSemaphoreGive(s_mutex); }

static bool init_locked() {
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer = LEDC_TIMER_0;
  c.pin_d0 = Y2_GPIO_NUM;
  c.pin_d1 = Y3_GPIO_NUM;
  c.pin_d2 = Y4_GPIO_NUM;
  c.pin_d3 = Y5_GPIO_NUM;
  c.pin_d4 = Y6_GPIO_NUM;
  c.pin_d5 = Y7_GPIO_NUM;
  c.pin_d6 = Y8_GPIO_NUM;
  c.pin_d7 = Y9_GPIO_NUM;
  c.pin_xclk = XCLK_GPIO_NUM;
  c.pin_pclk = PCLK_GPIO_NUM;
  c.pin_vsync = VSYNC_GPIO_NUM;
  c.pin_href = HREF_GPIO_NUM;
  c.pin_sccb_sda = SIOD_GPIO_NUM;
  c.pin_sccb_scl = SIOC_GPIO_NUM;
  c.pin_pwdn = PWDN_GPIO_NUM;
  c.pin_reset = RESET_GPIO_NUM;
  c.xclk_freq_hz = 20000000;
  c.pixel_format = PIXFORMAT_JPEG;
  c.frame_size = FRAMESIZE_UXGA;  // buffers sized for the largest photo
  c.jpeg_quality = 10;
  c.fb_count = 2;
  c.fb_location = CAMERA_FB_IN_PSRAM;
  c.grab_mode = CAMERA_GRAB_WHEN_EMPTY;  // the sensor idles once both buffers are full
  c.jpeg_buffer_size = CAM_JPEG_CAP;
  esp_err_t err = esp_camera_init(&c);
  if (err != ESP_OK) {
    snprintf(s_err, sizeof s_err, "Camera not found (%s) - check the ribbon cable", esp_err_to_name(err));
    s_ok = false;
    strlcpy(s_name, "none", sizeof s_name);
    return false;
  }
  sensor_t* sn = esp_camera_sensor_get();
  s_pid = sn ? sn->id.PID : 0;
  camera_sensor_info_t* info = sn ? esp_camera_sensor_get_info(&sn->id) : nullptr;
  strlcpy(s_name, info ? info->name : "unknown", sizeof s_name);
  s_cur_fs = FRAMESIZE_UXGA;
  s_cur_q = 10;
  s_err[0] = 0;
  s_ok = true;
  return true;
}

static void apply_locked(const Settings& s) {
  sensor_t* sn = esp_camera_sensor_get();
  if (!sn) return;
  sn->set_brightness(sn, s.brightness);
  sn->set_contrast(sn, s.contrast);
  sn->set_saturation(sn, s.saturation);
  sn->set_whitebal(sn, s.awb ? 1 : 0);
  sn->set_awb_gain(sn, s.awb_gain ? 1 : 0);
  sn->set_wb_mode(sn, s.wb_mode);
  sn->set_exposure_ctrl(sn, s.aec ? 1 : 0);
  sn->set_aec2(sn, s.aec2 ? 1 : 0);
  sn->set_ae_level(sn, s.ae_level);
  if (!s.aec) sn->set_aec_value(sn, s.aec_value);
  sn->set_gain_ctrl(sn, s.agc ? 1 : 0);
  if (!s.agc) sn->set_agc_gain(sn, s.agc_gain);
  sn->set_gainceiling(sn, (gainceiling_t)s.gainceiling);
  sn->set_bpc(sn, 1);
  sn->set_wpc(sn, 1);
  sn->set_raw_gma(sn, 1);
  sn->set_lenc(sn, s.lenc ? 1 : 0);
  sn->set_dcw(sn, 1);
  sn->set_hmirror(sn, s.hmirror ? 1 : 0);
  sn->set_vflip(sn, s.vflip ? 1 : 0);
  sn->set_colorbar(sn, 0);
}

bool cam_begin() {
  if (!s_mutex) s_mutex = xSemaphoreCreateMutex();
  cam_lock();
  bool ok = init_locked();
  if (ok) apply_locked(g_cfg);
  cam_unlock();
  return ok;
}

void cam_apply(const Settings& s) {
  cam_lock();
  if (s_ok) apply_locked(s);
  cam_unlock();
}

bool cam_reinit(const char* why) {
  s_reinits++;
  esp_camera_deinit();
  delay(200);
  bool ok = init_locked();
  if (ok) apply_locked(g_cfg);
  event_log("camera_reinit", String("{\"reason\": \"") + why + "\", \"ok\": " + (ok ? "true" : "false") + "}");
  return ok;
}

void cam_note_result(bool ok) {
  if (ok) {
    s_consec_fail = 0;
  } else {
    s_consec_fail++;
    s_total_fail++;
  }
}

static bool switch_mode(int framesize, int quality) {
  sensor_t* sn = esp_camera_sensor_get();
  if (!sn) return false;
  bool changed = false;
  if (framesize != s_cur_fs) {
    if (sn->set_framesize(sn, (framesize_t)framesize) != 0) return false;
    s_cur_fs = framesize;
    changed = true;
  }
  if (quality != s_cur_q) {
    sn->set_quality(sn, quality);
    s_cur_q = quality;
    changed = true;
  }
  return changed;
}

camera_fb_t* cam_grab_fb(int framesize, int quality, int settle) {
  if (!s_ok) return nullptr;
  bool changed = switch_mode(framesize, quality);
  // WHEN_EMPTY + 2 buffers: up to two stale frames are queued; drop them (always on a mode
  // change, and when asked to settle), then `settle` more for exposure after a size change.
  int drop = (changed || settle > 0) ? 2 + settle : 0;
  camera_fb_t* fb = nullptr;
  int w = 0, h = 0;
  for (int tries = 0; tries < drop + 6; tries++) {
    fb = esp_camera_fb_get();
    if (!fb) continue;
    if (fb->format == PIXFORMAT_JPEG && drop <= 0) {
      // frame of the wanted size? (the first after a size change may still be the old size)
      int want_w = resolution[framesize].width;
      if ((int)fb->width == want_w && fb->len > 100) break;
    }
    w = fb->width;
    h = fb->height;
    (void)w;
    (void)h;
    esp_camera_fb_return(fb);
    fb = nullptr;
    drop--;
  }
  return fb;
}

void cam_return(camera_fb_t* fb) {
  if (fb) esp_camera_fb_return(fb);
}

size_t cam_grab_copy(int framesize, int quality, int settle, uint8_t* dst, size_t cap, int* w, int* h) {
  camera_fb_t* fb = cam_grab_fb(framesize, quality, settle);
  if (!fb) return 0;
  size_t n = 0;
  // a JPEG must end with FF D9 (a truncated frame = buffer too small / glitch)
  bool eoi = fb->len > 2 && fb->buf[fb->len - 2] == 0xFF && fb->buf[fb->len - 1] == 0xD9;
  if (fb->len <= cap && eoi) {
    memcpy(dst, fb->buf, fb->len);
    n = fb->len;
    if (w) *w = fb->width;
    if (h) *h = fb->height;
  }
  esp_camera_fb_return(fb);
  return n;
}

void flash_begin() {
  pinMode(FLASH_GPIO, OUTPUT);
  digitalWrite(FLASH_GPIO, LOW);
}

void flash_set(bool on, int duty_pct) {
  static bool attached = false;
  if (on) {
    if (!attached) attached = ledcAttachChannel(FLASH_GPIO, 5000, 8, FLASH_LEDC_CHANNEL);
    if (attached) ledcWrite(FLASH_GPIO, (uint32_t)constrain(duty_pct, 1, 100) * 255 / 100);
  } else {
    if (attached) {
      ledcWrite(FLASH_GPIO, 0);
      ledcDetach(FLASH_GPIO);
      attached = false;
    }
    pinMode(FLASH_GPIO, OUTPUT);
    digitalWrite(FLASH_GPIO, LOW);
  }
}

bool cam_read_exposure(int* aec_value, int* agc_index) {
  sensor_t* sn = esp_camera_sensor_get();
  if (!s_ok || !sn || !sn->get_reg) return false;
  // OV2640 sensor bank (0x100 | reg): AEC[15:10]=0x45[5:0], AEC[9:2]=0x10, AEC[1:0]=0x04[1:0]; gain = 0x00
  int a45 = sn->get_reg(sn, 0x145, 0x3F), a10 = sn->get_reg(sn, 0x110, 0xFF), a04 = sn->get_reg(sn, 0x104, 0x03);
  int g = sn->get_reg(sn, 0x100, 0xFF);
  if (a45 < 0 || a10 < 0 || a04 < 0 || g < 0) return false;
  int aec = (a45 << 10) | (a10 << 2) | a04;
  *aec_value = aec > 1200 ? 1200 : aec;
  // gain = (G7+1)(G6+1)(G5+1)(G4+1)(1+G[3:0]/16); the driver's agc_gain index i is about (i+1)x
  double gain = ((g >> 7 & 1) + 1) * ((g >> 6 & 1) + 1) * ((g >> 5 & 1) + 1) * ((g >> 4 & 1) + 1) * (1.0 + (g & 0xF) / 16.0);
  int idx = (int)(gain + 0.5) - 1;
  *agc_index = idx < 0 ? 0 : idx > 30 ? 30 : idx;
  return true;
}
