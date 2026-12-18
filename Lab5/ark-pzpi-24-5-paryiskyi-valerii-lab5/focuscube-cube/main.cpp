// FocusCube – IoT focus timer on ESP32: main loop (setup/loop live here, sketch.ino only names the project).
//
// Core 1 (this loop): accelerometer → stable face, touch → tap / long press, local timer,
// LED and buzzer, event journal. Core 0 (network.cpp): Wi-Fi, clock sync, sending the
// journal, downloading the configuration. Settings come from the server or the serial console.
#include <Arduino.h>
#include <esp_task_wdt.h>

#include "config.h"
#include "console.h"
#include "hardware.h"
#include "logic.h"
#include "network.h"
#include "storage.h"

static Shared shared;
static fc::FaceDetector faces;
static fc::TouchInput touch;
static fc::FocusTimer timer;
static fc::Settings active;     // the settings the sensors are configured with now
static fc::Mode faceModes[7];
static bool imuOk = false;
static uint32_t lastImu = 0, lastTouch = 0, lastLed = 0, lastSave = 0;

static void applySettings() {
  shared.lock();
  active = shared.cfg.settings;
  for (int i = 0; i < 7; ++i) faceModes[i] = shared.cfg.faces[i];
  shared.unlock();
  faces.configure(FILTER_ALPHA, active.tiltThresholdDeg, active.stableHoldMs);
  touch.configure(TOUCH_DEBOUNCE_MS, active.longPressMs);
}

// Writes an event into the journal and asks the network task to send it soon.
static void record(fc::EventKind kind, uint8_t arg) {
  uint32_t t = static_cast<uint32_t>(monoMs());
  shared.lock();
  uint32_t seq = shared.journal.push(kind, arg, t, store::bootCount());
  shared.journalDirty = true;
  shared.sendSoon = true;
  size_t queued = shared.journal.size();
  shared.unlock();
  Serial.printf("[event] seq %lu %s%s, у черзі %u\n", static_cast<unsigned long>(seq), fc::eventKindName(kind),
                kind == fc::EventKind::FaceChanged ? (String(" грань ") + arg).c_str() : "",
                static_cast<unsigned>(queued));
}

static void printTimer() {
  Serial.printf("  таймер: %s, режим %s, минуло %lu с, лишилось %lu с; грань %u (нахил %.1f°)%s\n",
                fc::timerStateName(timer.state()), fc::modeTypeName(timer.mode().type),
                static_cast<unsigned long>(timer.elapsedMs() / 1000),
                static_cast<unsigned long>(timer.remainingMs() / 1000), faces.stableFace(), faces.tiltDeg(),
                imuOk ? "" : " – датчик руху не відповідає");
}

static void onFace(uint8_t face, bool initial) {
  const fc::Mode& m = faceModes[face];
  if (initial) {  // orientation at power-on is not a user action
    Serial.printf("[face] початкова грань %u, сесію не розпочато\n", face);
    return;
  }
  timer.onFace(m, millis());
  record(fc::EventKind::FaceChanged, face);
  Serial.printf("[timer] грань %u -> %s, %s, інтервал %lu с\n", face, fc::timerStateName(timer.state()),
                fc::modeTypeName(m.type), static_cast<unsigned long>(m.durationS));
  if (m.sound) hw::buzzerPlay(timer.state() == fc::TimerState::Idle ? hw::Tune::Done : hw::Tune::Start,
                              active.buzzerVolume);
}

static void onTouch(fc::Touch t) {
  uint32_t now = millis();
  if (t == fc::Touch::Tap) {
    fc::TimerState before = timer.state();
    timer.onTap(now);
    record(fc::EventKind::Tap, 0);
    Serial.printf("[touch] дотик: %s -> %s\n", fc::timerStateName(before), fc::timerStateName(timer.state()));
    if (timer.state() == fc::TimerState::Paused) hw::buzzerPlay(hw::Tune::Pause, active.buzzerVolume);
    else if (before == fc::TimerState::Paused) hw::buzzerPlay(hw::Tune::Resume, active.buzzerVolume);
  } else if (t == fc::Touch::LongPress) {
    bool ended = timer.onLongPress(now);
    record(fc::EventKind::LongPress, 0);
    Serial.printf("[touch] довге утримання: %s\n", ended ? "сесію завершено" : "немає активної сесії");
    if (ended) hw::buzzerPlay(hw::Tune::Done, active.buzzerVolume);
  }
}

static void updateLed(uint32_t now) {
  float level = fc::patternLevel(timer.pattern(), now);
  uint32_t c = timer.state() == fc::TimerState::Idle ? 0xFFFFFF : timer.mode().color;
  hw::ledWrite(fc::pwmDuty(level, active.ledBrightness, (c >> 16) & 0xFF),
               fc::pwmDuty(level, active.ledBrightness, (c >> 8) & 0xFF),
               fc::pwmDuty(level, active.ledBrightness, c & 0xFF));
}

// Raises the task watchdog timeout from the default 5 s, keeping the same idle-task subscriptions.
static constexpr uint32_t WDT_TIMEOUT_S = 60;

static void extendWatchdog() {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  esp_task_wdt_config_t cfg = {};
  cfg.timeout_ms = WDT_TIMEOUT_S * 1000;
  cfg.idle_core_mask = 1 << 0;
  cfg.trigger_panic = true;
  esp_task_wdt_reconfigure(&cfg);
#else
  esp_task_wdt_init(WDT_TIMEOUT_S, true);
#endif
}

void setup() {
  Serial.begin(115200);
  delay(100);
  Serial.printf("\nFocusCube %s\n", FC_FIRMWARE_VERSION);
  store::begin();
  shared.mutex = xSemaphoreCreateMutex();
  store::load(shared.cfg);
  bool restored = store::loadJournal(shared.journal);
  Serial.printf("[boot] завантаження №%u, журнал: %s, подій у черзі %u\n", store::bootCount(),
                restored ? "відновлено з пам'яті" : "порожній", static_cast<unsigned>(shared.journal.size()));

  hw::ledBegin();
  hw::buzzerBegin();
  hw::touchBegin();
  imuOk = hw::imuBegin();
  if (!imuOk) Serial.println("[boot] MPU6050 не знайдено");
  applySettings();

  console::begin(&shared, printTimer);
  // The TLS handshake is long CPU-bound work on core 0 (seconds in the simulator), during which
  // core 0's idle task cannot run. The watchdog stays on, only its timeout is extended so that a
  // slow handshake does not reset the chip while a real hang is still caught.
  extendWatchdog();
  net::begin(&shared);
  Serial.println("Введіть help, щоб побачити команди.");
}

void loop() {
  uint32_t now = millis();

  if (now - lastImu >= IMU_PERIOD_MS) {
    lastImu = now;
    float ax, ay, az;
    if (imuOk && hw::imuRead(ax, ay, az)) {
      fc::FaceReading r = faces.update(ax, ay, az, now);
      if (r.changed) onFace(r.face, r.initial);
    }
  }
  if (now - lastTouch >= TOUCH_PERIOD_MS) {
    lastTouch = now;
    fc::Touch t = touch.update(hw::touchRaw(), now);
    if (t != fc::Touch::None) onTouch(t);
  }
  if (timer.tick(now)) {
    record(fc::EventKind::TimerFinished, 0);
    Serial.println("[timer] інтервал завершено");
    if (timer.mode().sound) hw::buzzerPlay(hw::Tune::Finished, active.buzzerVolume);
  }
  if (now - lastLed >= LED_PERIOD_MS) {
    lastLed = now;
    updateLed(now);
  }
  hw::buzzerLoop();

  if (console::poll()) applySettings();  // changed from the console

  shared.lock();
  bool changed = shared.configChanged, dirty = shared.journalDirty;
  shared.configChanged = false;
  shared.unlock();
  if (changed) {
    applySettings();
    Serial.printf("[config] застосовано: яскравість %d %%, гучність %d %%, утримання грані %d мс, довгий дотик %d мс\n",
                  active.ledBrightness, active.buzzerVolume, active.stableHoldMs, active.longPressMs);
    hw::buzzerPlay(hw::Tune::Config, active.buzzerVolume);
  }
  // The journal is written to flash at most twice a second to spare the memory.
  if (dirty && now - lastSave >= 500) {
    lastSave = now;
    shared.lock();
    shared.journalDirty = false;
    fc::EventLog* log = &shared.journal;
    store::saveJournal(*log);
    shared.unlock();
  }
  delay(1);
}
