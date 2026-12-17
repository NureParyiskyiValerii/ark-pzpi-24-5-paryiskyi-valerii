// FocusCube firmware – settings and journal in non-volatile storage (NVS).
#include "storage.h"

#include <Preferences.h>

#include "config.h"

namespace store {

static Preferences prefs;
static uint16_t boot = 0;
static SemaphoreHandle_t lock = nullptr;  // NVS is used from the main loop and the network task

struct Guard {
  Guard() { xSemaphoreTake(lock, portMAX_DELAY); }
  ~Guard() { xSemaphoreGive(lock); }
};

void begin() {
  lock = xSemaphoreCreateMutex();
  prefs.begin("focuscube", false);
  boot = prefs.getUShort("boot", 0) + 1;
  prefs.putUShort("boot", boot);
}

uint16_t bootCount() { return boot; }

void load(DeviceConfigData& cfg) {
  Guard g;
  cfg.wifiSsid = prefs.getString("ssid", DEFAULT_WIFI_SSID);
  cfg.wifiPass = prefs.getString("pass", DEFAULT_WIFI_PASS);
  cfg.serverUrl = prefs.getString("url", "");
  cfg.tlsVerify = prefs.getBool("tls", true);
  cfg.deviceToken = prefs.getString("token", "");
  cfg.deviceId = prefs.getString("dev_id", "");
  cfg.configVersion = prefs.getString("cfg_ver", "");
  fc::Settings s;
  if (prefs.getBytesLength("settings") == sizeof s) prefs.getBytes("settings", &s, sizeof s);
  cfg.settings = s;
  defaultFaces(cfg.faces);
  if (prefs.getBytesLength("faces") == sizeof(cfg.faces)) prefs.getBytes("faces", cfg.faces, sizeof(cfg.faces));
}

void saveNetwork(const DeviceConfigData& cfg) {
  Guard g;
  prefs.putString("ssid", cfg.wifiSsid);
  prefs.putString("pass", cfg.wifiPass);
  prefs.putString("url", cfg.serverUrl);
  prefs.putBool("tls", cfg.tlsVerify);
}

void saveSettings(const fc::Settings& s) {
  Guard g;
  prefs.putBytes("settings", &s, sizeof s);
}

void saveFaces(const fc::Mode faces[7], const String& version) {
  Guard g;
  prefs.putBytes("faces", faces, sizeof(fc::Mode) * 7);
  prefs.putString("cfg_ver", version);
}

void saveToken(const String& token, const String& deviceId) {
  Guard g;
  prefs.putString("token", token);
  prefs.putString("dev_id", deviceId);
  if (token.isEmpty()) prefs.putString("cfg_ver", "");
}

static uint8_t journalBuf[16 + sizeof(fc::Event) * fc::EventLog::kCapacity];

bool loadJournal(fc::EventLog& log) {
  Guard g;
  size_t n = prefs.getBytesLength("journal");
  if (n == 0 || n > sizeof journalBuf) {
    log.clear(prefs.getUInt("next_seq", 0));
    return false;
  }
  prefs.getBytes("journal", journalBuf, n);
  if (!log.deserialize(journalBuf, n)) {
    log.clear(prefs.getUInt("next_seq", 0));
    return false;
  }
  return true;
}

void saveJournal(const fc::EventLog& log) {
  Guard g;
  size_t n = log.serialize(journalBuf, sizeof journalBuf);
  if (n) prefs.putBytes("journal", journalBuf, n);
  prefs.putUInt("next_seq", log.nextSeq());  // kept separately so a reset never reuses seq
}

void factoryReset(uint32_t nextSeq) {
  Guard g;
  prefs.clear();
  prefs.putUInt("next_seq", nextSeq);
  prefs.putUShort("boot", boot);
}

}  // namespace store
