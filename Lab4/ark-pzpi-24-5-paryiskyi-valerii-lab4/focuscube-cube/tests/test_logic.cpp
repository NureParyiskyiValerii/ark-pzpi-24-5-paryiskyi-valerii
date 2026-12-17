// Host tests for the cube logic: g++ -std=c++17 -I.. test_logic.cpp ../logic.cpp && ./a.out
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "../logic.h"

using namespace fc;

static int failures = 0, checks = 0;
#define CHECK(cond)                                                    \
  do {                                                                 \
    ++checks;                                                          \
    if (!(cond)) {                                                     \
      ++failures;                                                      \
      printf("  FAIL %s:%d  %s\n", __FILE__, __LINE__, #cond);         \
    }                                                                  \
  } while (0)
#define TEST(name) static void name()
#define RUN(name)                \
  do {                           \
    int before = failures;       \
    name();                      \
    printf("%s %s\n", failures == before ? "ok  " : "FAIL", #name); \
  } while (0)

// ---------------------------------------------------------------- faces
TEST(face_of_each_axis) {
  float tilt;
  CHECK(FaceDetector::faceOf(0, 0, 1, &tilt) == 1 && tilt < 0.01f);
  CHECK(FaceDetector::faceOf(1, 0, 0, nullptr) == 2);
  CHECK(FaceDetector::faceOf(0, 1, 0, nullptr) == 3);
  CHECK(FaceDetector::faceOf(0, -1, 0, nullptr) == 4);
  CHECK(FaceDetector::faceOf(-1, 0, 0, nullptr) == 5);
  CHECK(FaceDetector::faceOf(0, 0, -1, nullptr) == 6);
  // 30° from vertical: cos 30° = 0.866
  CHECK(FaceDetector::faceOf(0.5f, 0, 0.866f, &tilt) == 1 && fabsf(tilt - 30.f) < 0.2f);
}

TEST(face_needs_hold_time_and_first_one_is_baseline) {
  FaceDetector d;
  d.configure(0.3f, 20, 800);
  FaceReading r;
  uint32_t t = 0;
  for (; t <= 700; t += 20) r = d.update(0, 0, 1, t);
  CHECK(!r.changed && d.stableFace() == 0);
  for (; t <= 900; t += 20) {
    r = d.update(0, 0, 1, t);
    if (r.changed) break;
  }
  CHECK(r.changed && r.initial && r.face == 1);
  // turn to face 2: the filter needs a few samples, then 800 ms of stillness
  bool changed = false;
  uint32_t turnedAt = t;
  for (t += 20; t < turnedAt + 3000 && !changed; t += 20) {
    r = d.update(1, 0, 0, t);
    changed = r.changed;
  }
  CHECK(changed && !r.initial && r.face == 2);
  CHECK(t - turnedAt >= 800 && t - turnedAt < 1400);
}

TEST(face_ignores_edges_and_movement) {
  FaceDetector d;
  d.configure(1.0f, 20, 300);  // α = 1: no filtering, to test the rules alone
  uint32_t t = 0;
  for (; t < 1000; t += 20) d.update(0, 0, 1, t);
  CHECK(d.stableFace() == 1);
  // resting on an edge, 45° between Z and X: never accepted
  bool changed = false;
  for (; t < 3000; t += 20) changed |= d.update(0.707f, 0, 0.707f, t).changed;
  CHECK(!changed && d.stableFace() == 1);
  // shaking with 1.6 g: in the hand, never accepted
  for (; t < 5000; t += 20) changed |= d.update(1.6f, 0, 0, t).changed;
  CHECK(!changed && d.moving());
  // a short glimpse of face 6 shorter than the hold time is ignored
  for (uint32_t end = t + 200; t < end; t += 20) changed |= d.update(0, 0, -1, t).changed;
  for (uint32_t end = t + 600; t < end; t += 20) changed |= d.update(0, 0, 1, t).changed;
  CHECK(!changed && d.stableFace() == 1);
}

// ---------------------------------------------------------------- touch
TEST(touch_debounce_tap_and_long_press) {
  TouchInput in;
  in.configure(30, 1500);
  Touch got = Touch::None;
  uint32_t t = 0;
  // bouncing contact: 0-1-0-1 every 5 ms, then held 200 ms
  for (int i = 0; i < 6; ++i, t += 5) got = in.update(i % 2, t);
  CHECK(got == Touch::None);
  for (; t < 260; t += 5) {
    Touch x = in.update(true, t);
    if (x != Touch::None) got = x;
  }
  for (; t < 320; t += 5) {
    Touch x = in.update(false, t);
    if (x != Touch::None) got = x;
  }
  CHECK(got == Touch::Tap);

  // a 20 ms glitch is not a tap
  got = Touch::None;
  for (uint32_t end = t + 20; t < end; t += 5) got = in.update(true, t) != Touch::None ? Touch::Tap : got;
  for (uint32_t end = t + 100; t < end; t += 5) got = in.update(false, t) != Touch::None ? Touch::Tap : got;
  CHECK(got == Touch::None);

  // holding fires LongPress once, while still pressed, and the release adds nothing
  int longs = 0, taps = 0;
  uint32_t start = t;
  uint32_t firedAt = 0;
  for (; t < start + 2500; t += 10) {
    Touch x = in.update(true, t);
    if (x == Touch::LongPress) ++longs, firedAt = t;
    if (x == Touch::Tap) ++taps;
  }
  for (uint32_t end = t + 100; t < end; t += 10)
    if (in.update(false, t) == Touch::Tap) ++taps;
  CHECK(longs == 1 && taps == 0);
  CHECK(firedAt - start >= 1500 && firedAt - start < 1560);
}

// ---------------------------------------------------------------- timer
static Mode mode(ModeType type, uint32_t s) {
  Mode m;
  m.type = type;
  m.durationS = s;
  m.color = 0xFF0000;
  return m;
}

TEST(timer_counts_only_unpaused_time) {
  FocusTimer ft;
  ft.onFace(mode(ModeType::Work, 60), 1000);
  CHECK(ft.state() == TimerState::Running);
  ft.tick(21000);  // 20 s of work
  CHECK(ft.onTap(21000) && ft.state() == TimerState::Paused);
  ft.tick(51000);  // 30 s of pause do not count
  CHECK(ft.elapsedMs() == 20000);
  CHECK(ft.onTap(51000) && ft.state() == TimerState::Running);
  CHECK(!ft.tick(90000));  // 20 + 39 = 59 s
  CHECK(ft.pattern() == LedPattern::Pulse);  // last 10 %
  CHECK(ft.tick(91500));
  CHECK(ft.state() == TimerState::Finished && ft.remainingMs() == 0);
  CHECK(!ft.tick(95000));  // the end is reported once
  CHECK(ft.onTap(95000) && ft.state() == TimerState::Idle);
}

TEST(timer_breaks_idle_and_long_press) {
  FocusTimer ft;
  ft.onFace(mode(ModeType::ShortBreak, 300), 0);
  CHECK(ft.state() == TimerState::OnBreak);
  ft.onTap(1000);
  ft.onTap(2000);
  CHECK(ft.state() == TimerState::OnBreak);  // resumes into the break, not into work
  ft.onFace(mode(ModeType::Idle, 0), 3000);
  CHECK(ft.state() == TimerState::Idle && ft.pattern() == LedPattern::Dim);
  CHECK(!ft.onTap(4000) && !ft.onLongPress(4000));
  ft.onFace(mode(ModeType::Study, 1800), 5000);
  CHECK(ft.onLongPress(6000) && ft.state() == TimerState::Idle);
}

TEST(led_gamma_and_patterns) {
  CHECK(pwmDuty(1.f, 100, 255) == 255);
  CHECK(pwmDuty(0.f, 100, 255) == 0);
  CHECK(pwmDuty(1.f, 50, 255) == 55);  // 255 · 0.5^2.2 ≈ 55, not 128
  CHECK(pwmDuty(1.f, 100, 0) == 0);
  CHECK(patternLevel(LedPattern::BlinkSlow, 100) == 1.f && patternLevel(LedPattern::BlinkSlow, 600) == 0.f);
  float lo = 2, hi = -1;
  for (uint32_t t = 0; t < 1000; t += 10) {
    float v = patternLevel(LedPattern::Pulse, t);
    lo = v < lo ? v : lo;
    hi = v > hi ? v : hi;
  }
  CHECK(lo > 0.09f && lo < 0.11f && hi > 0.99f);
}

// ---------------------------------------------------------------- journal
TEST(journal_ring_buffer_ack_and_persistence) {
  EventLog log;
  log.clear(100);
  for (int i = 0; i < 5; ++i) log.push(EventKind::Tap, 0, i * 10, 1);
  CHECK(log.size() == 5 && log.nextSeq() == 105);
  uint32_t ok[] = {101, 103};
  CHECK(log.acknowledge(ok, 2) == 2);
  CHECK(log.size() == 3 && log.at(0).seq == 100 && log.at(1).seq == 102 && log.at(2).seq == 104);

  static uint8_t buf[sizeof(Event) * EventLog::kCapacity + 64];
  size_t n = log.serialize(buf, sizeof buf);
  CHECK(n == 16 + 3 * sizeof(Event));
  static EventLog copy;
  CHECK(copy.deserialize(buf, n));
  CHECK(copy.size() == 3 && copy.at(2).seq == 104 && copy.nextSeq() == 105);
  buf[0] ^= 0xFF;
  CHECK(!copy.deserialize(buf, n));  // a damaged image is rejected
  CHECK(sizeof(Event) == 12);
}

TEST(journal_overwrites_oldest_when_full) {
  static EventLog log;
  log.clear(0);
  for (uint32_t i = 0; i < EventLog::kCapacity + 7; ++i) log.push(EventKind::FaceChanged, 1, i, 3);
  CHECK(log.size() == EventLog::kCapacity && log.dropped() == 7);
  CHECK(log.at(0).seq == 7 && log.at(EventLog::kCapacity - 1).seq == EventLog::kCapacity + 6);
  Event out[20];
  CHECK(log.peek(out, 20) == 20 && out[0].seq == 7 && out[19].seq == 26);
}

// ---------------------------------------------------------------- clock
TEST(offset_from_ntp_exchanges) {
  // Device boot is at UTC 1 800 000 000 000 ms, so UTC = mono + 1.8e12.
  const int64_t E = 1800000000000LL;
  ClockSample s[4] = {
      {1000, 1000 + E + 20, 1000 + E + 22, 1043},     // δ = 41
      {5000, 5000 + E + 25, 5000 + E + 27, 5052},     // δ = 50
      {9000, 9000 + E + 250, 9000 + E + 252, 9302},   // δ = 300, asymmetric – ignored
      {13000, 13000 + E + 18, 13000 + E + 20, 13037}, // δ = 35
  };
  OffsetEstimate e = estimateOffset(s, 4);
  CHECK(e.ok && e.used == 2 && e.delayMs == 35);
  CHECK(llabs(e.offsetMs - E) <= 3);
  CHECK(e.errorMs == 17);
  ClockSample bad[1] = {{100, E, E + 500, 200}};  // negative delay
  CHECK(!estimateOffset(bad, 1).ok);
}

TEST(clock_model_learns_drift) {
  // The simulated device runs 2 % slow: its millisecond is 1.02 real ms.
  const int64_t E = 1800000000000LL;
  ClockModel m;
  for (int i = 0; i < 6; ++i) {
    int64_t mono = 30000 + i * 120000;            // every 2 minutes of device time
    int64_t utc = E + static_cast<int64_t>(mono * 1.02);
    OffsetEstimate e;
    e.ok = true;
    e.monoMs = mono;
    e.offsetMs = utc - mono;
    m.add(e);
  }
  CHECK(fabs(m.driftPpm() - 20000.0) < 1.0);
  int64_t future = 30000 + 10 * 120000;
  int64_t truth = E + static_cast<int64_t>(future * 1.02);
  CHECK(llabs(m.utcMs(future) - truth) <= 2);  // extrapolated, not just the last offset

  ClockModel one;
  OffsetEstimate e;
  e.ok = true, e.monoMs = 1000, e.offsetMs = E;
  one.add(e);
  CHECK(one.synced() && one.driftPpm() == 0.0 && one.utcMs(5000) == E + 5000);
}

// ---------------------------------------------------------------- misc
TEST(backoff_grows_with_jitter_and_cap) {
  CHECK(backoffMs(0, 1000, 60000, 0) == 500);
  CHECK(backoffMs(0, 1000, 60000, 0xFFFFFFFF) <= 1000);
  CHECK(backoffMs(3, 1000, 60000, 0) == 4000);   // 8 s, at least half
  CHECK(backoffMs(20, 1000, 60000, 0) == 30000); // capped at 60 s
  for (uint32_t r = 0; r < 5000; r += 37) {
    uint32_t v = backoffMs(2, 1000, 60000, r * 2654435761u);
    CHECK(v >= 2000 && v <= 4000);
  }
}

TEST(iso_time_round_trip) {
  char out[25];
  formatIsoUtc(0, out);
  CHECK(!strcmp(out, "1970-01-01T00:00:00.000Z"));
  int64_t ms = 0;
  CHECK(parseIsoUtc("2026-12-17T10:20:30.123456+00:00", ms));
  formatIsoUtc(ms, out);
  CHECK(!strcmp(out, "2026-12-17T10:20:30.123Z"));
  CHECK(parseIsoUtc("2026-12-17T12:20:30Z", ms));
  int64_t z = ms;
  CHECK(parseIsoUtc("2026-12-17T14:20:30+02:00", ms) && ms == z);
  CHECK(parseIsoUtc("2024-02-29T23:59:59.999Z", ms));
  formatIsoUtc(ms + 1, out);
  CHECK(!strcmp(out, "2024-03-01T00:00:00.000Z"));  // leap day rolls over correctly
  CHECK(!parseIsoUtc("2026-13-01T00:00:00Z", ms) && !parseIsoUtc("yesterday", ms));
}

TEST(settings_by_server_names) {
  Settings s;
  CHECK(setSetting(s, "led_brightness", "35") == SetResult::Ok && s.ledBrightness == 35);
  CHECK(setSetting(s, "long_press_ms", "100") == SetResult::OutOfRange && s.longPressMs == 1500);
  CHECK(setSetting(s, "buzzer_volume", "loud") == SetResult::BadValue);
  CHECK(setSetting(s, "colour", "1") == SetResult::UnknownKey);
  int v = 0;
  CHECK(getSetting(s, "sync_interval_s", v) && v == 15);
  CHECK(parseColor("#FF8800") == 0xFF8800 && parseColor("red") == 0);
  CHECK(parseModeType("short_break") == ModeType::ShortBreak && isBreak(ModeType::LongBreak));
}

int main() {
  RUN(face_of_each_axis);
  RUN(face_needs_hold_time_and_first_one_is_baseline);
  RUN(face_ignores_edges_and_movement);
  RUN(touch_debounce_tap_and_long_press);
  RUN(timer_counts_only_unpaused_time);
  RUN(timer_breaks_idle_and_long_press);
  RUN(led_gamma_and_patterns);
  RUN(journal_ring_buffer_ack_and_persistence);
  RUN(journal_overwrites_oldest_when_full);
  RUN(offset_from_ntp_exchanges);
  RUN(clock_model_learns_drift);
  RUN(backoff_grows_with_jitter_and_cap);
  RUN(iso_time_round_trip);
  RUN(settings_by_server_names);
  printf("\n%d checks, %d failed\n", checks, failures);
  return failures ? 1 : 0;
}
