// FocusCube firmware – settings and journal in non-volatile storage (NVS).
#pragma once

#include <Arduino.h>

#include "logic.h"

// Everything the cube must remember across power cycles. Values that are changed on the
// cube itself (Wi-Fi, server) and values downloaded from the server live side by side.
struct DeviceConfigData {
  String wifiSsid, wifiPass;
  String serverUrl;           // https://….trycloudflare.com
  bool tlsVerify = true;      // check the server certificate against certs.h
  String deviceToken, deviceId;
  String configVersion;       // hash of the last applied server configuration
  fc::Settings settings;
  fc::Mode faces[7];          // index 1..6
};

namespace store {

void begin();                        // opens the "focuscube" namespace, increments the boot counter
uint16_t bootCount();
void load(DeviceConfigData& cfg);    // missing values get defaults
void saveNetwork(const DeviceConfigData& cfg);
void saveSettings(const fc::Settings& s);
void saveFaces(const fc::Mode faces[7], const String& version);
void saveToken(const String& token, const String& deviceId);
bool loadJournal(fc::EventLog& log);
void saveJournal(const fc::EventLog& log);
// Erases everything except the event sequence counter: seq must never repeat for this device.
void factoryReset(uint32_t nextSeq);

}  // namespace store
