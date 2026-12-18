// FocusCube firmware – Wi-Fi, HTTPS exchange with the server, shared state.
#pragma once

#include <Arduino.h>

#include "logic.h"
#include "storage.h"

// State shared by the main loop (sensors, timer, LED) and the network task.
// Every access goes through lock().
struct Shared {
  SemaphoreHandle_t mutex = nullptr;
  DeviceConfigData cfg;
  fc::EventLog journal;
  bool journalDirty = false;     // main loop saves it to NVS
  fc::ClockModel clock;
  int64_t lastClockErrorMs = 0;
  // requests from the console / main loop to the network task
  bool sendSoon = false;
  bool syncNow = false;
  String pairCode;
  // results from the network task to the main loop
  bool configChanged = false;
  bool wifiUp = false;
  String lastStatus = "старт";
  uint32_t lastSyncMs = 0;

  void lock() { xSemaphoreTake(mutex, portMAX_DELAY); }
  void unlock() { xSemaphoreGive(mutex); }
};

int64_t monoMs();  // monotonic milliseconds since boot (64 bit, never wraps)

namespace net {
void begin(Shared* shared);  // starts the network task on core 0
String hardwareId();         // MAC address of the Wi-Fi interface
}  // namespace net
