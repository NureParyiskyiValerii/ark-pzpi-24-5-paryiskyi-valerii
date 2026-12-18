// FocusCube firmware – pins, timings and defaults.
#pragma once

#include "logic.h"

#define FC_FIRMWARE_VERSION "0.4.0"

// ---- wiring (see diagram.json)
#define PIN_I2C_SDA 21
#define PIN_I2C_SCL 22
#define PIN_TOUCH 4        // TTP223 output; in Wokwi a push button to GND
#define PIN_LED_R 25       // RGB LED, common cathode
#define PIN_LED_G 26
#define PIN_LED_B 27
#define PIN_BUZZER 18      // passive piezo buzzer
#define MPU6050_ADDR 0x68

// ---- sampling
#define IMU_PERIOD_MS 20       // 50 Hz accelerometer
#define TOUCH_PERIOD_MS 5      // 200 Hz touch sensor
#define LED_PERIOD_MS 20
#define FILTER_ALPHA 0.25f     // low-pass filter coefficient for gravity
#define TOUCH_DEBOUNCE_MS 30

// ---- network
#define DEFAULT_WIFI_SSID "Wokwi-GUEST"
#define DEFAULT_WIFI_PASS ""
#define HTTP_TIMEOUT_MS 10000
#define BATCH_MAX 20           // events per request
#define SEND_SOON_MS 300       // a new event is sent after this pause (SC-3: under 2 s)
#define CLOCK_EXCHANGES 4      // NTP-style exchanges per clock sync
#define BACKOFF_BASE_MS 2000
#define BACKOFF_CAP_MS 120000

// Modes used before the first configuration arrives from the server
// (the same six modes the server creates for a new account).
inline void defaultFaces(fc::Mode faces[7]) {
  const struct { fc::ModeType t; uint32_t s; uint32_t c; } d[7] = {
      {fc::ModeType::Idle, 0, 0},
      {fc::ModeType::Work, 25 * 60, 0xE53935},       // 1
      {fc::ModeType::ShortBreak, 5 * 60, 0x43A047},  // 2
      {fc::ModeType::LongBreak, 15 * 60, 0x1E88E5},  // 3
      {fc::ModeType::Meeting, 60 * 60, 0x8E24AA},    // 4
      {fc::ModeType::Study, 45 * 60, 0xFB8C00},      // 5
      {fc::ModeType::Idle, 0, 0},                    // 6
  };
  for (int i = 0; i < 7; ++i) {
    faces[i].type = d[i].t;
    faces[i].durationS = d[i].s;
    faces[i].color = d[i].c;
    faces[i].sound = d[i].t == fc::ModeType::Idle ? 0 : 1;
  }
}
