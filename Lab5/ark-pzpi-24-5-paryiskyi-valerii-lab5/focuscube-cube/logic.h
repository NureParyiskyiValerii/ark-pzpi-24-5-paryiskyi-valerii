// FocusCube firmware – business logic without any Arduino dependency.
//
// Everything here is plain C++ so it runs the same on the ESP32 and on a PC, where
// tests/test_logic.cpp checks it. Hardware, storage and network live in other files.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace fc {

// ---------------------------------------------------------------- common types
enum class ModeType : uint8_t { Work, ShortBreak, LongBreak, Meeting, Study, Idle };

struct Mode {
  ModeType type = ModeType::Idle;
  uint32_t durationS = 0;   // planned length of the interval
  uint32_t color = 0;       // 0xRRGGBB
  uint8_t sound = 0;        // 0 – silent, 1 – beep, 2 – chime
};

bool isBreak(ModeType t);
bool isFocus(ModeType t);
ModeType parseModeType(const char* s);         // "work", "short_break", ...
const char* modeTypeName(ModeType t);
uint32_t parseColor(const char* hex);          // "#RRGGBB" -> 0xRRGGBB (0 on error)

// Event kinds the server understands (EventType in the API).
enum class EventKind : uint8_t { FaceChanged = 1, Tap = 2, LongPress = 3, TimerFinished = 4 };
const char* eventKindName(EventKind k);

// One record of the device journal: 12 bytes, so hundreds fit into one NVS blob.
struct Event {
  uint32_t seq;      // monotonic over the whole life of the device, never reused
  uint32_t tMs;      // milliseconds since boot when the event happened
  uint16_t boot;     // boot counter, tMs is meaningful only together with it
  uint8_t kind;      // EventKind
  uint8_t arg;       // face index for FaceChanged
};

// ---------------------------------------------------------------- settings
// Same names and limits as DeviceSettings on the server.
struct Settings {
  int ledBrightness = 60;        // %
  int buzzerVolume = 50;         // %
  int tiltThresholdDeg = 20;     // max deviation of the up face from vertical
  int stableHoldMs = 800;        // how long a face must stay still
  int longPressMs = 1500;        // touch longer than this is a long press
  int syncIntervalS = 15;        // how often the journal is sent
  int clockSyncIntervalS = 600;  // how often the clock is synchronised
};

enum class SetResult { Ok, UnknownKey, BadValue, OutOfRange };
// Changes one field by its server name, e.g. ("led_brightness", "40"). Validates the range.
SetResult setSetting(Settings& s, const char* key, const char* value);
bool getSetting(const Settings& s, const char* key, int& out);
extern const char* const kSettingKeys[7];

// ---------------------------------------------------------------- face detection
// Low-pass filter over the accelerometer, the axis closest to gravity gives the face,
// and the face is accepted only when the tilt is small and the cube stays still long enough.
struct FaceReading {
  bool changed = false;   // a new stable face was accepted on this update
  bool initial = false;   // the first stable face after boot (orientation, not a user action)
  uint8_t face = 0;       // 1..6 (opposite faces sum to 7, like a die)
};

class FaceDetector {
 public:
  void configure(float alpha, int tiltDeg, int holdMs, float motionToleranceG = 0.25f);
  // a* in g; nowMs – monotonic time
  FaceReading update(float ax, float ay, float az, uint32_t nowMs);

  uint8_t stableFace() const { return stable_; }
  uint8_t candidateFace() const { return candidate_; }
  float tiltDeg() const { return tilt_; }        // of the candidate face, filtered
  bool moving() const { return moving_; }

  // Pure helpers, exposed for tests.
  static uint8_t faceOf(float gx, float gy, float gz, float* tiltDegOut);

 private:
  float alpha_ = 0.2f, tiltLimit_ = 20.f, motionTol_ = 0.25f;
  uint32_t holdMs_ = 800;
  float gx_ = 0, gy_ = 0, gz_ = 0;
  bool primed_ = false, moving_ = false, hadStable_ = false;
  uint8_t stable_ = 0, candidate_ = 0;
  uint32_t candidateSince_ = 0;
  float tilt_ = 0;
};

// ---------------------------------------------------------------- touch input
enum class Touch : uint8_t { None, Tap, LongPress };

// Debounce by requiring the raw signal to stay the same for debounceMs, then classify
// the press by its length. A long press fires while the finger is still down.
class TouchInput {
 public:
  void configure(int debounceMs, int longPressMs, int minTapMs = 40);
  Touch update(bool rawPressed, uint32_t nowMs);
  bool pressed() const { return stable_; }

 private:
  uint32_t debounceMs_ = 30, longMs_ = 1500, minTapMs_ = 40;
  bool raw_ = false, stable_ = false, longFired_ = false;
  uint32_t rawSince_ = 0, pressStart_ = 0;
};

// ---------------------------------------------------------------- local focus timer
enum class TimerState : uint8_t { Idle, Running, OnBreak, Paused, Finished };
const char* timerStateName(TimerState s);

enum class LedPattern : uint8_t { Dim, Solid, BlinkSlow, Pulse, BlinkFast };

// The cube keeps its own copy of the session so it works without network.
// The server repeats the same transitions from the events and stays the source of truth.
class FocusTimer {
 public:
  // Each returns true when the state changed.
  bool onFace(const Mode& mode, uint32_t nowMs);
  bool onTap(uint32_t nowMs);
  bool onLongPress(uint32_t nowMs);
  // Advances the clock; returns true exactly once when the interval ends.
  bool tick(uint32_t nowMs);

  TimerState state() const { return state_; }
  const Mode& mode() const { return mode_; }
  uint32_t elapsedMs() const { return elapsedMs_; }
  uint32_t remainingMs() const;
  float progress() const;  // 0..1
  LedPattern pattern() const;

 private:
  void accumulate(uint32_t nowMs);
  TimerState state_ = TimerState::Idle, resumeTo_ = TimerState::Running;
  Mode mode_;
  uint32_t elapsedMs_ = 0, lastMs_ = 0;
};

// LED level 0..1 for a pattern at a moment of time (before brightness).
float patternLevel(LedPattern p, uint32_t nowMs);
// Brightness % and perceived level -> PWM duty 0..255 with gamma 2.2.
uint8_t pwmDuty(float level, int brightnessPercent, uint8_t channel8bit);

// ---------------------------------------------------------------- event journal
// Ring buffer: the oldest record is overwritten when it is full; `dropped` counts losses.
class EventLog {
 public:
  static const size_t kCapacity = 320;

  void clear(uint32_t nextSeq = 0);
  uint32_t push(EventKind kind, uint8_t arg, uint32_t tMs, uint16_t boot);  // returns seq
  size_t size() const { return count_; }
  uint32_t nextSeq() const { return nextSeq_; }
  uint32_t dropped() const { return dropped_; }
  // Copies up to max oldest records.
  size_t peek(Event* out, size_t max) const;
  // Removes the records the server confirmed (accepted or duplicate). Returns how many.
  size_t acknowledge(const uint32_t* seqs, size_t n);
  const Event& at(size_t i) const;  // 0 – oldest

  // Compact image for NVS. serialize returns bytes written (0 if buf too small).
  size_t serializedSize() const;
  size_t serialize(uint8_t* buf, size_t len) const;
  bool deserialize(const uint8_t* buf, size_t len);

 private:
  Event items_[kCapacity];
  size_t head_ = 0, count_ = 0;  // head_ – index of the oldest
  uint32_t nextSeq_ = 0, dropped_ = 0;
};

// ---------------------------------------------------------------- clock model
// One NTP-style exchange: m0/m3 – device monotonic ms when the request left and the
// reply came back, t1/t2 – server UTC ms when it received the request and sent the reply.
struct ClockSample {
  int64_t m0, t1, t2, m3;
};

struct OffsetEstimate {
  bool ok = false;
  int64_t offsetMs = 0;   // UTC = mono + offset at monoMs
  int64_t monoMs = 0;     // when the estimate is valid (middle of the exchanges)
  int64_t delayMs = 0;    // best round-trip delay
  int64_t errorMs = 0;    // bound = best delay / 2
  int used = 0;
};

// Offset of each exchange θ = ((t1 − m0) + (t2 − m3)) / 2, delay δ = (m3 − m0) − (t2 − t1);
// the median offset over the half of exchanges with the smallest delay.
OffsetEstimate estimateOffset(const ClockSample* samples, int n);

// UTC(m) = m + a + b·(m − m̄): offset a and drift b fitted by least squares over the
// latest estimates. b is the relative speed difference of the two clocks (ppm × 1e-6).
class ClockModel {
 public:
  static const int kHistory = 8;
  void reset();
  void add(const OffsetEstimate& e);
  bool synced() const { return n_ > 0; }
  int64_t utcMs(int64_t monoMs) const;
  double driftPpm() const { return b_ * 1e6; }
  int64_t offsetAt(int64_t monoMs) const { return utcMs(monoMs) - monoMs; }
  int points() const { return n_; }

 private:
  void fit();
  int64_t mono_[kHistory] = {}, off_[kHistory] = {};
  int n_ = 0, next_ = 0;
  double a_ = 0, b_ = 0, mBar_ = 0;
};

// ---------------------------------------------------------------- retries
// Exponential backoff with "equal jitter": d = min(cap, base·2^attempt), wait in [d/2, d].
uint32_t backoffMs(uint32_t attempt, uint32_t baseMs, uint32_t capMs, uint32_t random32);

// ---------------------------------------------------------------- time text
// UTC milliseconds <-> "2026-12-17T10:20:30.123Z" (ISO 8601). parse accepts Z or ±hh:mm
// and any number of fraction digits, as FastAPI sends them.
void formatIsoUtc(int64_t utcMs, char out[25]);
bool parseIsoUtc(const char* s, int64_t& utcMs);

}  // namespace fc
