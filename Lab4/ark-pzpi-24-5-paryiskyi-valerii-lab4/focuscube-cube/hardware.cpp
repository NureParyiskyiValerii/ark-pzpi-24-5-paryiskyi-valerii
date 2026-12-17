// FocusCube firmware – sensors and indicators.
#include "hardware.h"

#include <Wire.h>

#include "config.h"

namespace hw {

// ---------------------------------------------------------------- MPU6050
static bool writeReg(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

bool imuBegin() {
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
  Wire.setClock(400000);
  // PWR_MGMT_1 = 0 wakes the sensor up, ACCEL_CONFIG = 0 selects ±2 g (16384 LSB/g)
  return writeReg(0x6B, 0x00) && writeReg(0x1C, 0x00);
}

bool imuRead(float& ax, float& ay, float& az) {
  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(0x3B);  // ACCEL_XOUT_H
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(static_cast<uint8_t>(MPU6050_ADDR), static_cast<uint8_t>(6)) != 6) return false;
  int16_t raw[3];
  for (int i = 0; i < 3; ++i) {
    uint8_t hi = Wire.read(), lo = Wire.read();
    raw[i] = static_cast<int16_t>((hi << 8) | lo);
  }
  ax = raw[0] / 16384.0f;
  ay = raw[1] / 16384.0f;
  az = raw[2] / 16384.0f;
  return true;
}

// ---------------------------------------------------------------- touch
void touchBegin() { pinMode(PIN_TOUCH, INPUT_PULLUP); }
// The Wokwi button pulls the pin to GND; a real TTP223 gives HIGH when touched.
bool touchRaw() { return digitalRead(PIN_TOUCH) == LOW; }

// ---------------------------------------------------------------- RGB LED
void ledBegin() {
  pinMode(PIN_LED_R, OUTPUT);
  pinMode(PIN_LED_G, OUTPUT);
  pinMode(PIN_LED_B, OUTPUT);
  ledWrite(0, 0, 0);
}

void ledWrite(uint8_t r, uint8_t g, uint8_t b) {
  analogWrite(PIN_LED_R, r);
  analogWrite(PIN_LED_G, g);
  analogWrite(PIN_LED_B, b);
}

// ---------------------------------------------------------------- buzzer
// A melody is a list of (frequency Hz, length ms); frequency 0 is a rest.
struct Note {
  uint16_t hz, ms;
};
static const Note kStart[] = {{660, 90}, {0, 40}, {880, 120}};
static const Note kPause[] = {{440, 120}};
static const Note kResume[] = {{440, 80}, {0, 40}, {660, 80}};
static const Note kDone[] = {{880, 90}, {0, 50}, {660, 90}, {0, 50}, {440, 160}};
static const Note kFinished[] = {{988, 150}, {0, 120}, {988, 150}, {0, 120}, {988, 150}, {0, 120}, {1319, 300}};
static const Note kConfig[] = {{1200, 60}, {0, 30}, {1600, 60}};
static const Note kError[] = {{220, 300}};

static const Note* melody = nullptr;
static size_t melodyLen = 0, noteIdx = 0;
static uint32_t noteStart = 0;
static int volume = 50;

#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
static void buzzerTone(uint16_t hz) {
  if (hz == 0) {
    ledcWrite(PIN_BUZZER, 0);
    return;
  }
  ledcWriteTone(PIN_BUZZER, hz);
  ledcWrite(PIN_BUZZER, static_cast<uint32_t>(volume) * 128 / 100);  // duty 0..50 % sets loudness
}
void buzzerBegin() { ledcAttach(PIN_BUZZER, 2000, 8); }
#else
static const uint8_t kBuzzerChannel = 6;
static void buzzerTone(uint16_t hz) {
  if (hz == 0) {
    ledcWrite(kBuzzerChannel, 0);
    return;
  }
  ledcWriteTone(kBuzzerChannel, hz);
  ledcWrite(kBuzzerChannel, static_cast<uint32_t>(volume) * 128 / 100);
}
void buzzerBegin() {
  ledcSetup(kBuzzerChannel, 2000, 8);
  ledcAttachPin(PIN_BUZZER, kBuzzerChannel);
}
#endif

void buzzerPlay(Tune t, int volumePercent) {
  volume = volumePercent;
  switch (t) {
    case Tune::Start: melody = kStart, melodyLen = 3; break;
    case Tune::Pause: melody = kPause, melodyLen = 1; break;
    case Tune::Resume: melody = kResume, melodyLen = 3; break;
    case Tune::Done: melody = kDone, melodyLen = 5; break;
    case Tune::Finished: melody = kFinished, melodyLen = 7; break;
    case Tune::Config: melody = kConfig, melodyLen = 3; break;
    case Tune::Error: melody = kError, melodyLen = 1; break;
    default: melody = nullptr, melodyLen = 0; break;
  }
  if (volume <= 0 || melody == nullptr) {  // volume 0 – silent mode
    melody = nullptr;
    buzzerTone(0);
    return;
  }
  noteIdx = 0;
  noteStart = millis();
  buzzerTone(melody[0].hz);
}

void buzzerLoop() {
  if (!melody) return;
  if (millis() - noteStart < melody[noteIdx].ms) return;
  if (++noteIdx >= melodyLen) {
    melody = nullptr;
    buzzerTone(0);
    return;
  }
  noteStart = millis();
  buzzerTone(melody[noteIdx].hz);
}

}  // namespace hw
