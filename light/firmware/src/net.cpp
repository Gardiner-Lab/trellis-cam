#include "net.h"

#include <DNSServer.h>
#include <ESPmDNS.h>
#include <Preferences.h>
#include <WiFi.h>
#include <esp_random.h>

#include "clock.h"
#include "config.h"
#include "storage.h"

enum NetMode { NM_OFF, NM_STA_CONNECTING, NM_STA, NM_AP };
static NetMode s_mode = NM_OFF;
static DNSServer s_dns;
static bool s_dns_on = false;
static bool s_mdns_on = false;
static uint32_t s_deadline = 0;
static uint32_t s_sta_lost_ms = 0;
static uint32_t s_restart_at = 0;
static char s_pw_src[8] = "random";
static String s_fallback_reason;

static constexpr uint32_t STA_JOIN_TIMEOUT_MS = 20000;
static constexpr uint32_t STA_LOST_FALLBACK_MS = 60000;

static uint32_t rnd32(void*) { return esp_random(); }

const char* net_password_source() { return s_pw_src; }
bool net_ap_active() { return s_mode == NM_AP; }
int net_ap_clients() { return s_mode == NM_AP ? WiFi.softAPgetStationNum() : 0; }

String net_ip() {
  if (s_mode == NM_STA) return WiFi.localIP().toString();
  return WiFi.softAPIP().toString();
}

static void ensure_password() {
  Preferences p;
  p.begin("trellis", true);
  String src = p.getString("pw_src", "random");
  p.end();
  strlcpy(s_pw_src, src.c_str(), sizeof s_pw_src);
  if (tl::valid_wpa2_password(g_cfg.ap_password)) return;
  // first boot of a build made with light/firmware/secrets.ini (git-ignored): the lab's password
  if (tl::valid_wpa2_password(TRELLIS_AP_PASS_BUILD)) {
    strlcpy(g_cfg.ap_password, TRELLIS_AP_PASS_BUILD, sizeof g_cfg.ap_password);
    strlcpy(s_pw_src, "build", sizeof s_pw_src);
  }
  if (!tl::valid_wpa2_password(g_cfg.ap_password)) {
    // the radio is on (WiFi.mode called first): esp_random() is a true RNG now
    std::string pw = tl::make_password(10, rnd32, nullptr);
    strlcpy(g_cfg.ap_password, pw.c_str(), sizeof g_cfg.ap_password);
    strlcpy(s_pw_src, "random", sizeof s_pw_src);
  }
  config_save();
  Preferences w;
  w.begin("trellis", false);
  w.putString("pw_src", s_pw_src);
  w.end();
}

static void start_mdns() {
  if (s_mdns_on) MDNS.end();
  std::string host = config_hostname();
  s_mdns_on = MDNS.begin(host.c_str());
  if (s_mdns_on) {
    MDNS.addService("http", "tcp", 80);
    MDNS.addServiceTxt("http", "tcp", "device", "trellis-cam-light");
  }
}

static void start_ap(const char* why) {
  if (s_dns_on) s_dns.stop();
  WiFi.disconnect(true, false);
  WiFi.mode(WIFI_AP);
  WiFi.setSleep(false);  // power save off: snappy page + live view
  WiFi.softAPConfig(IPAddress(192, 168, 4, 1), IPAddress(192, 168, 4, 1), IPAddress(255, 255, 255, 0));
  bool ok = WiFi.softAP(config_ap_ssid(), g_cfg.ap_password, g_cfg.ap_channel, 0, 4);
  s_dns.setErrorReplyCode(DNSReplyCode::NoError);
  // captive portal: every name -> 192.168.4.1, including <hostname>.local for phones that send
  // .local to the DNS server instead of mDNS (the name follows a camera rename: start_ap runs
  // again on every network change). mDNS (start_mdns) answers the multicast queries.
  s_dns_on = s_dns.start(53, "*", WiFi.softAPIP());
  s_mode = NM_AP;
  start_mdns();
  s_fallback_reason = why ? why : "";
  Serial.printf("[wifi] hotspot %s \"%s\" on channel %d, http://%s/ and http://%s.local/ (%s)\n",
                ok ? "up" : "FAILED", config_ap_ssid(), g_cfg.ap_channel, WiFi.softAPIP().toString().c_str(),
                config_hostname().c_str(), why ? why : "default");
}

static void start_sta() {
  if (s_dns_on) {
    s_dns.stop();
    s_dns_on = false;
  }
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(g_cfg.sta_ssid, g_cfg.sta_password[0] ? g_cfg.sta_password : nullptr);
  s_mode = NM_STA_CONNECTING;
  s_deadline = millis() + STA_JOIN_TIMEOUT_MS;
  Serial.printf("[wifi] joining client Wi-Fi \"%s\" (hotspot again if this fails within %u s)\n", g_cfg.sta_ssid,
                (unsigned)(STA_JOIN_TIMEOUT_MS / 1000));
}

void net_begin() {
  WiFi.persistent(false);  // our settings live in NVS "trellis", not in the Wi-Fi driver's store
  WiFi.setHostname(config_hostname().c_str());
  WiFi.mode(WIFI_AP);  // radio on before generating the password (true RNG)
  ensure_password();
  if (g_cfg.sta_ssid[0])
    start_sta();
  else
    start_ap(nullptr);
}

void net_restart_soon() { s_restart_at = millis() + 2000; }

void net_tick() {
  if (s_dns_on) s_dns.processNextRequest();
  const uint32_t now = millis();
  if (s_restart_at && (int32_t)(now - s_restart_at) >= 0) {
    s_restart_at = 0;
    WiFi.setHostname(config_hostname().c_str());
    if (g_cfg.sta_ssid[0])
      start_sta();
    else
      start_ap("settings changed");
    return;
  }
  switch (s_mode) {
    case NM_STA_CONNECTING:
      if (WiFi.status() == WL_CONNECTED) {
        s_mode = NM_STA;
        s_sta_lost_ms = 0;
        start_mdns();
        clock_start_ntp();
        Serial.printf("[wifi] joined \"%s\": http://%s/ and http://%s.local/ (RSSI %d dBm)\n", g_cfg.sta_ssid,
                      WiFi.localIP().toString().c_str(), config_hostname().c_str(), WiFi.RSSI());
        event_log("wifi_client", String("{\"ssid\": \"") + tl::json_escape(g_cfg.sta_ssid).c_str() + "\", \"ip\": \"" +
                                     WiFi.localIP().toString() + "\"}");
      } else if ((int32_t)(now - s_deadline) >= 0) {
        event_log("wifi_fallback_ap", String("{\"ssid\": \"") + tl::json_escape(g_cfg.sta_ssid).c_str() +
                                          "\", \"reason\": \"join_failed\"}");
        start_ap("could not join the client Wi-Fi");
      }
      break;
    case NM_STA:
      if (WiFi.status() != WL_CONNECTED) {
        if (!s_sta_lost_ms) s_sta_lost_ms = now;
        if (now - s_sta_lost_ms > STA_LOST_FALLBACK_MS) {
          event_log("wifi_fallback_ap", String("{\"ssid\": \"") + tl::json_escape(g_cfg.sta_ssid).c_str() +
                                            "\", \"reason\": \"connection_lost\"}");
          start_ap("client Wi-Fi lost for 60 s");
        }
      } else {
        s_sta_lost_ms = 0;
      }
      break;
    default: break;
  }
}

void net_status_json(JsonObject o) {
  o["mode"] = s_mode == NM_AP ? "hotspot" : s_mode == NM_STA ? "client" : s_mode == NM_STA_CONNECTING ? "joining" : "off";
  o["ap_ssid"] = config_ap_ssid();
  o["ap_ip"] = WiFi.softAPIP().toString();
  o["ap_clients"] = net_ap_clients();
  o["ap_channel"] = g_cfg.ap_channel;
  o["hostname"] = config_hostname() + ".local";
  o["sta_ssid"] = g_cfg.sta_ssid;
  o["sta_connected"] = s_mode == NM_STA && WiFi.status() == WL_CONNECTED;
  if (s_mode == NM_STA) {
    o["sta_ip"] = WiFi.localIP().toString();
    o["rssi"] = WiFi.RSSI();
  }
  o["fallback_reason"] = s_fallback_reason;
  o["password_source"] = s_pw_src;
}

void net_print_setup(bool with_password) {
  Serial.println();
  Serial.println("================ Trellis-CAM Light setup ================");
  Serial.printf("  Hotspot (Wi-Fi) name : %s\n", config_ap_ssid());
  if (with_password)
    Serial.printf("  Hotspot password     : %s\n", g_cfg.ap_password);
  else
    Serial.println("  Hotspot password     : (type 'show setup' to print it)");
  Serial.printf("  Then open            : http://%s.local/  or  http://192.168.4.1/\n", config_hostname().c_str());
  if (s_mode == NM_STA) Serial.printf("  On the client Wi-Fi  : http://%s/\n", WiFi.localIP().toString().c_str());
  Serial.println("  Keep the password in the lab password store; change it in Settings.");
  Serial.println("==========================================================");
}

void net_scan_json(JsonArray out) {
  // a blocking scan (~2-3 s); in hotspot mode phones stay connected (the AP keeps its channel)
  if (s_mode == NM_AP) WiFi.mode(WIFI_AP_STA);
  int n = WiFi.scanNetworks(false, false);
  for (int i = 0; i < n && i < 20; i++) {
    JsonObject o = out.add<JsonObject>();
    o["ssid"] = WiFi.SSID(i);
    o["rssi"] = WiFi.RSSI(i);
    o["secure"] = WiFi.encryptionType(i) != WIFI_AUTH_OPEN;
  }
  WiFi.scanDelete();
  if (s_mode == NM_AP) WiFi.mode(WIFI_AP);
}
