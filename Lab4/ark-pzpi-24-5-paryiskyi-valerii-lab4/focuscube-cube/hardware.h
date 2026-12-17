// FocusCube firmware – sensors and indicators.
#pragma once

#include <Arduino.h>

namespace hw {

// MPU6050 accelerometer over I2C, ±2 g range. Returns false if the sensor does not answer.
bool imuBegin();
bool imuRead(float& ax, float& ay, float& az);  // in g

void touchBegin();
bool touchRaw();  // true while the sensor is touched

void ledBegin();
void ledWrite(uint8_t r, uint8_t g, uint8_t b);  // PWM duty 0..255

// Non-blocking melodies: start one, then call buzzerLoop() often.
enum class Tune : uint8_t { None, Start, Pause, Resume, Done, Finished, Config, Error };
void buzzerBegin();
void buzzerPlay(Tune t, int volumePercent);
void buzzerLoop();

}  // namespace hw
