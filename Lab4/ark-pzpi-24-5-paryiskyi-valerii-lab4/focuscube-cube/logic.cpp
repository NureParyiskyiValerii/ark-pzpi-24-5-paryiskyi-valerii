// FocusCube firmware – business logic (see logic.h).
#include "logic.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

namespace fc {

// ================================================================ common
bool isBreak(ModeType t) { return t == ModeType::ShortBreak || t == ModeType::LongBreak; }
bool isFocus(ModeType t) { return t == ModeType::Work || t == ModeType::Meeting || t == ModeType::Study; }

ModeType parseModeType(const char* s) {
  if (!s) return ModeType::Idle;
  if (!strcmp(s, "work")) return ModeType::Work;
  if (!strcmp(s, "short_break")) return ModeType::ShortBreak;
  if (!strcmp(s, "long_break")) return ModeType::LongBreak;
  if (!strcmp(s, "meeting")) return ModeType::Meeting;
  if (!strcmp(s, "study")) return ModeType::Study;
  return ModeType::Idle;
}

const char* modeTypeName(ModeType t) {
  switch (t) {
    case ModeType::Work: return "work";
    case ModeType::ShortBreak: return "short_break";
    case ModeType::LongBreak: return "long_break";
    case ModeType::Meeting: return "meeting";
    case ModeType::Study: return "study";
    case ModeType::Idle: return "idle";
  }
  return "idle";
}

uint32_t parseColor(const char* hex) {
  if (!hex || hex[0] != '#' || strlen(hex) != 7) return 0;
  char* end = nullptr;
  unsigned long v = strtoul(hex + 1, &end, 16);
  return (end && *end == '\0') ? static_cast<uint32_t>(v) : 0;
}

const char* eventKindName(EventKind k) {
  switch (k) {
    case EventKind::FaceChanged: return "face_changed";
    case EventKind::Tap: return "tap";
    case EventKind::LongPress: return "long_press";
    case EventKind::TimerFinished: return "timer_finished";
  }
  return "tap";
}

// ================================================================ settings
const char* const kSettingKeys[7] = {"led_brightness",  "buzzer_volume",   "tilt_threshold_deg",
                                     "stable_hold_ms",  "long_press_ms",   "sync_interval_s",
                                     "clock_sync_interval_s"};

namespace {
struct Field {
  const char* key;
  int Settings::*member;
  int lo, hi;
};
const Field kFields[] = {
    {"led_brightness", &Settings::ledBrightness, 0, 100},
    {"buzzer_volume", &Settings::buzzerVolume, 0, 100},
    {"tilt_threshold_deg", &Settings::tiltThresholdDeg, 5, 45},
    {"stable_hold_ms", &Settings::stableHoldMs, 200, 5000},
    {"long_press_ms", &Settings::longPressMs, 500, 5000},
    {"sync_interval_s", &Settings::syncIntervalS, 5, 3600},
    {"clock_sync_interval_s", &Settings::clockSyncIntervalS, 60, 86400},
};
const Field* findField(const char* key) {
  for (const Field& f : kFields)
    if (key && !strcmp(f.key, key)) return &f;
  return nullptr;
}
}  // namespace

SetResult setSetting(Settings& s, const char* key, const char* value) {
  const Field* f = findField(key);
  if (!f) return SetResult::UnknownKey;
  if (!value || !*value) return SetResult::BadValue;
  char* end = nullptr;
  long v = strtol(value, &end, 10);
  if (!end || *end != '\0') return SetResult::BadValue;
  if (v < f->lo || v > f->hi) return SetResult::OutOfRange;
  s.*(f->member) = static_cast<int>(v);
  return SetResult::Ok;
}

bool getSetting(const Settings& s, const char* key, int& out) {
  const Field* f = findField(key);
  if (!f) return false;
  out = s.*(f->member);
  return true;
}

// ================================================================ face detection
void FaceDetector::configure(float alpha, int tiltDeg, int holdMs, float motionToleranceG) {
  alpha_ = alpha;
  tiltLimit_ = static_cast<float>(tiltDeg);
  holdMs_ = static_cast<uint32_t>(holdMs);
  motionTol_ = motionToleranceG;
}

uint8_t FaceDetector::faceOf(float gx, float gy, float gz, float* tiltDegOut) {
  // The axis with the largest projection of gravity points up; its sign tells which end.
  float axv[3] = {gx, gy, gz};
  int k = 0;
  for (int i = 1; i < 3; ++i)
    if (fabsf(axv[i]) > fabsf(axv[k])) k = i;
  float mag = sqrtf(gx * gx + gy * gy + gz * gz);
  if (tiltDegOut) {
    float c = mag > 1e-6f ? fabsf(axv[k]) / mag : 0.f;
    if (c > 1.f) c = 1.f;
    *tiltDegOut = acosf(c) * 57.29578f;  // angle between that axis and gravity
  }
  if (mag < 1e-6f) return 0;
  // +Z 1, +X 2, +Y 3, −Y 4, −X 5, −Z 6: opposite faces sum to 7.
  static const uint8_t kPos[3] = {2, 3, 1};
  return axv[k] >= 0 ? kPos[k] : static_cast<uint8_t>(7 - kPos[k]);
}

FaceReading FaceDetector::update(float ax, float ay, float az, uint32_t nowMs) {
  FaceReading r;
  if (!primed_) {
    gx_ = ax, gy_ = ay, gz_ = az;
    primed_ = true;
  } else {
    // exponential moving average: g ← g + α(a − g)
    gx_ += alpha_ * (ax - gx_);
    gy_ += alpha_ * (ay - gy_);
    gz_ += alpha_ * (az - gz_);
  }
  // A cube at rest feels exactly 1 g; anything else means it is being moved.
  float rawMag = sqrtf(ax * ax + ay * ay + az * az);
  moving_ = fabsf(rawMag - 1.f) > motionTol_;

  uint8_t face = faceOf(gx_, gy_, gz_, &tilt_);
  if (moving_ || tilt_ > tiltLimit_) face = 0;  // on an edge or in the hand

  if (face != candidate_) {
    candidate_ = face;
    candidateSince_ = nowMs;
    return r;
  }
  if (face != 0 && face != stable_ && nowMs - candidateSince_ >= holdMs_) {
    stable_ = face;
    r.changed = true;
    r.initial = !hadStable_;
    r.face = face;
    hadStable_ = true;
  }
  return r;
}

// ================================================================ touch input
void TouchInput::configure(int debounceMs, int longPressMs, int minTapMs) {
  debounceMs_ = static_cast<uint32_t>(debounceMs);
  longMs_ = static_cast<uint32_t>(longPressMs);
  minTapMs_ = static_cast<uint32_t>(minTapMs);
}

Touch TouchInput::update(bool rawPressed, uint32_t nowMs) {
  if (rawPressed != raw_) {  // contact bounce restarts the waiting
    raw_ = rawPressed;
    rawSince_ = nowMs;
  }
  bool settled = nowMs - rawSince_ >= debounceMs_;
  if (settled && raw_ != stable_) {
    stable_ = raw_;
    if (stable_) {
      pressStart_ = rawSince_;
      longFired_ = false;
    } else {
      uint32_t held = rawSince_ - pressStart_;
      if (!longFired_ && held >= minTapMs_) return Touch::Tap;
      return Touch::None;
    }
  }
  if (stable_ && !longFired_ && nowMs - pressStart_ >= longMs_) {
    longFired_ = true;
    return Touch::LongPress;
  }
  return Touch::None;
}

// ================================================================ local focus timer
const char* timerStateName(TimerState s) {
  switch (s) {
    case TimerState::Idle: return "idle";
    case TimerState::Running: return "running";
    case TimerState::OnBreak: return "on_break";
    case TimerState::Paused: return "paused";
    case TimerState::Finished: return "finished";
  }
  return "?";
}

void FocusTimer::accumulate(uint32_t nowMs) {
  if (state_ == TimerState::Running || state_ == TimerState::OnBreak) elapsedMs_ += nowMs - lastMs_;
  lastMs_ = nowMs;
}

bool FocusTimer::onFace(const Mode& mode, uint32_t nowMs) {
  accumulate(nowMs);
  mode_ = mode;
  elapsedMs_ = 0;
  lastMs_ = nowMs;
  if (mode.type == ModeType::Idle || mode.durationS == 0)
    state_ = TimerState::Idle;
  else
    state_ = isBreak(mode.type) ? TimerState::OnBreak : TimerState::Running;
  return true;  // a new face always starts a new interval
}

bool FocusTimer::onTap(uint32_t nowMs) {
  accumulate(nowMs);
  switch (state_) {
    case TimerState::Running:
    case TimerState::OnBreak:
      resumeTo_ = state_;
      state_ = TimerState::Paused;
      return true;
    case TimerState::Paused:
      state_ = resumeTo_;
      return true;
    case TimerState::Finished:  // the alarm is acknowledged
      state_ = TimerState::Idle;
      return true;
    case TimerState::Idle:
      return false;
  }
  return false;
}

bool FocusTimer::onLongPress(uint32_t nowMs) {
  accumulate(nowMs);
  if (state_ == TimerState::Idle) return false;
  state_ = TimerState::Idle;  // the session is completed on purpose
  return true;
}

bool FocusTimer::tick(uint32_t nowMs) {
  accumulate(nowMs);
  if ((state_ == TimerState::Running || state_ == TimerState::OnBreak) &&
      elapsedMs_ >= mode_.durationS * 1000UL) {
    elapsedMs_ = mode_.durationS * 1000UL;
    state_ = TimerState::Finished;
    return true;
  }
  return false;
}

uint32_t FocusTimer::remainingMs() const {
  uint32_t total = mode_.durationS * 1000UL;
  return elapsedMs_ >= total ? 0 : total - elapsedMs_;
}

float FocusTimer::progress() const {
  if (mode_.durationS == 0) return 0.f;
  float p = static_cast<float>(elapsedMs_) / (mode_.durationS * 1000.f);
  return p > 1.f ? 1.f : p;
}

LedPattern FocusTimer::pattern() const {
  switch (state_) {
    case TimerState::Idle: return LedPattern::Dim;
    case TimerState::Paused: return LedPattern::BlinkSlow;
    case TimerState::Finished: return LedPattern::BlinkFast;
    default: return progress() >= 0.9f ? LedPattern::Pulse : LedPattern::Solid;  // last 10 % pulses
  }
}

float patternLevel(LedPattern p, uint32_t nowMs) {
  switch (p) {
    case LedPattern::Dim: return 0.08f;
    case LedPattern::Solid: return 1.f;
    case LedPattern::BlinkSlow: return (nowMs / 500) % 2 ? 0.f : 1.f;
    case LedPattern::BlinkFast: return (nowMs / 150) % 2 ? 0.f : 1.f;
    case LedPattern::Pulse: return 0.55f + 0.45f * sinf(6.2831853f * (nowMs % 1000) / 1000.f);
  }
  return 0.f;
}

uint8_t pwmDuty(float level, int brightnessPercent, uint8_t channel8bit) {
  // The eye is not linear: equal steps of duty look like big steps at the low end,
  // so the requested intensity is raised to the power 2.2 (gamma correction).
  float x = (channel8bit / 255.f) * level * (brightnessPercent / 100.f);
  if (x <= 0.f) return 0;
  if (x > 1.f) x = 1.f;
  return static_cast<uint8_t>(lroundf(255.f * powf(x, 2.2f)));
}

// ================================================================ event journal
void EventLog::clear(uint32_t nextSeq) {
  head_ = count_ = 0;
  nextSeq_ = nextSeq;
  dropped_ = 0;
}

uint32_t EventLog::push(EventKind kind, uint8_t arg, uint32_t tMs, uint16_t boot) {
  if (count_ == kCapacity) {  // overwrite the oldest record
    head_ = (head_ + 1) % kCapacity;
    --count_;
    ++dropped_;
  }
  Event& e = items_[(head_ + count_) % kCapacity];
  e.seq = nextSeq_++;
  e.tMs = tMs;
  e.boot = boot;
  e.kind = static_cast<uint8_t>(kind);
  e.arg = arg;
  ++count_;
  return e.seq;
}

const Event& EventLog::at(size_t i) const { return items_[(head_ + i) % kCapacity]; }

size_t EventLog::peek(Event* out, size_t max) const {
  size_t n = count_ < max ? count_ : max;
  for (size_t i = 0; i < n; ++i) out[i] = at(i);
  return n;
}

size_t EventLog::acknowledge(const uint32_t* seqs, size_t n) {
  // Keep every record whose seq is not in the confirmed list, preserving order.
  size_t kept = 0, removed = 0;
  for (size_t i = 0; i < count_; ++i) {
    const Event e = at(i);
    bool confirmed = false;
    for (size_t j = 0; j < n && !confirmed; ++j) confirmed = seqs[j] == e.seq;
    if (confirmed) {
      ++removed;
    } else {
      items_[(head_ + kept) % kCapacity] = e;
      ++kept;
    }
  }
  count_ = kept;
  return removed;
}

namespace {
const uint32_t kLogMagic = 0x46434C31;  // "FCL1"
struct LogHeader {
  uint32_t magic, nextSeq, dropped, count;
};
}  // namespace

size_t EventLog::serializedSize() const { return sizeof(LogHeader) + count_ * sizeof(Event); }

size_t EventLog::serialize(uint8_t* buf, size_t len) const {
  size_t need = serializedSize();
  if (len < need) return 0;
  LogHeader h{kLogMagic, nextSeq_, dropped_, static_cast<uint32_t>(count_)};
  memcpy(buf, &h, sizeof h);
  for (size_t i = 0; i < count_; ++i) memcpy(buf + sizeof h + i * sizeof(Event), &at(i), sizeof(Event));
  return need;
}

bool EventLog::deserialize(const uint8_t* buf, size_t len) {
  if (len < sizeof(LogHeader)) return false;
  LogHeader h;
  memcpy(&h, buf, sizeof h);
  if (h.magic != kLogMagic || h.count > kCapacity || len < sizeof h + h.count * sizeof(Event)) return false;
  head_ = 0;
  count_ = h.count;
  nextSeq_ = h.nextSeq;
  dropped_ = h.dropped;
  memcpy(items_, buf + sizeof h, h.count * sizeof(Event));
  return true;
}

// ================================================================ clock
OffsetEstimate estimateOffset(const ClockSample* samples, int n) {
  OffsetEstimate est;
  struct Item {
    int64_t offset, delay, mid;
  };
  Item items[16];
  int k = 0;
  for (int i = 0; i < n && k < 16; ++i) {
    const ClockSample& s = samples[i];
    int64_t delay = (s.m3 - s.m0) - (s.t2 - s.t1);
    if (delay < 0) continue;  // impossible exchange, the clocks were read wrongly
    items[k++] = {((s.t1 - s.m0) + (s.t2 - s.m3)) / 2, delay, (s.m0 + s.m3) / 2};
  }
  if (k == 0) return est;
  // sort by delay (insertion sort, n is tiny)
  for (int i = 1; i < k; ++i)
    for (int j = i; j > 0 && items[j].delay < items[j - 1].delay; --j) {
      Item t = items[j];
      items[j] = items[j - 1];
      items[j - 1] = t;
    }
  int best = (k + 1) / 2;  // the better half, at least one
  int64_t offs[16];
  int64_t midSum = 0;
  for (int i = 0; i < best; ++i) {
    offs[i] = items[i].offset;
    midSum += items[i].mid;
  }
  for (int i = 1; i < best; ++i)
    for (int j = i; j > 0 && offs[j] < offs[j - 1]; --j) {
      int64_t t = offs[j];
      offs[j] = offs[j - 1];
      offs[j - 1] = t;
    }
  est.ok = true;
  est.offsetMs = best % 2 ? offs[best / 2] : (offs[best / 2 - 1] + offs[best / 2]) / 2;
  est.monoMs = midSum / best;
  est.delayMs = items[0].delay;
  est.errorMs = items[0].delay / 2;
  est.used = best;
  return est;
}

void ClockModel::reset() {
  n_ = next_ = 0;
  a_ = b_ = mBar_ = 0;
}

void ClockModel::add(const OffsetEstimate& e) {
  if (!e.ok) return;
  mono_[next_] = e.monoMs;
  off_[next_] = e.offsetMs;
  next_ = (next_ + 1) % kHistory;
  if (n_ < kHistory) ++n_;
  fit();
}

void ClockModel::fit() {
  // Least squares line through (m_i, θ_i): b = Σ(m−m̄)(θ−θ̄) / Σ(m−m̄)², a = θ̄ at m̄.
  // Values are centred first so doubles keep their precision with large timestamps.
  double mSum = 0, oSum = 0;
  int64_t base = mono_[0], oBase = off_[0];
  for (int i = 0; i < n_; ++i) {
    mSum += static_cast<double>(mono_[i] - base);
    oSum += static_cast<double>(off_[i] - oBase);
  }
  double mBar = mSum / n_, oBar = oSum / n_;
  double sxy = 0, sxx = 0, minM = 1e300, maxM = -1e300;
  for (int i = 0; i < n_; ++i) {
    double dm = static_cast<double>(mono_[i] - base) - mBar;
    double dof = static_cast<double>(off_[i] - oBase) - oBar;
    sxy += dm * dof;
    sxx += dm * dm;
    double m = static_cast<double>(mono_[i] - base);
    if (m < minM) minM = m;
    if (m > maxM) maxM = m;
  }
  mBar_ = static_cast<double>(base) + mBar;
  a_ = static_cast<double>(oBase) + oBar;
  // Drift needs at least a minute between the points, otherwise noise dominates.
  b_ = (n_ >= 2 && maxM - minM >= 60000.0 && sxx > 0) ? sxy / sxx : 0.0;
  if (b_ > 1.0) b_ = 1.0;
  if (b_ < -0.5) b_ = -0.5;
}

int64_t ClockModel::utcMs(int64_t monoMs) const {
  double offset = a_ + b_ * (static_cast<double>(monoMs) - mBar_);
  return monoMs + static_cast<int64_t>(llround(offset));
}

// ================================================================ retries
uint32_t backoffMs(uint32_t attempt, uint32_t baseMs, uint32_t capMs, uint32_t random32) {
  uint64_t d = baseMs;
  for (uint32_t i = 0; i < attempt && d < capMs; ++i) d *= 2;
  if (d > capMs) d = capMs;
  uint64_t half = d / 2;
  return static_cast<uint32_t>(half + (half ? random32 % (d - half + 1) : 0));
}

// ================================================================ time text
namespace {
// Days since 1970-01-01 for a civil date and back (H. Hinnant's algorithms).
int64_t daysFromCivil(int64_t y, unsigned m, unsigned d) {
  y -= m <= 2;
  const int64_t era = (y >= 0 ? y : y - 399) / 400;
  const unsigned yoe = static_cast<unsigned>(y - era * 400);
  const unsigned doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
  const unsigned doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
  return era * 146097 + static_cast<int64_t>(doe) - 719468;
}
void civilFromDays(int64_t z, int& y, unsigned& m, unsigned& d) {
  z += 719468;
  const int64_t era = (z >= 0 ? z : z - 146096) / 146097;
  const unsigned doe = static_cast<unsigned>(z - era * 146097);
  const unsigned yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
  const unsigned doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
  const unsigned mp = (5 * doy + 2) / 153;
  d = doy - (153 * mp + 2) / 5 + 1;
  m = mp < 10 ? mp + 3 : mp - 9;
  y = static_cast<int>(yoe + era * 400 + (m <= 2));
}
int digits(const char*& p, int n) {
  int v = 0;
  for (int i = 0; i < n; ++i, ++p) {
    if (*p < '0' || *p > '9') return -1;
    v = v * 10 + (*p - '0');
  }
  return v;
}
}  // namespace

void formatIsoUtc(int64_t utcMs, char out[25]) {
  int64_t days = utcMs >= 0 ? utcMs / 86400000 : (utcMs - 86399999) / 86400000;
  int64_t msOfDay = utcMs - days * 86400000;
  int y;
  unsigned m, d;
  civilFromDays(days, y, m, d);
  int ms = static_cast<int>(msOfDay % 1000), sec = static_cast<int>(msOfDay / 1000);
  // %04d etc. into a fixed 24-character string
  const int parts[7] = {y, static_cast<int>(m), static_cast<int>(d), sec / 3600, sec / 60 % 60, sec % 60, ms};
  const int widths[7] = {4, 2, 2, 2, 2, 2, 3};
  const char seps[7] = {'-', '-', 'T', ':', ':', '.', 'Z'};
  int pos = 0;
  for (int i = 0; i < 7; ++i) {
    int v = parts[i];
    for (int w = widths[i] - 1; w >= 0; --w) {
      out[pos + w] = static_cast<char>('0' + v % 10);
      v /= 10;
    }
    pos += widths[i];
    out[pos++] = seps[i];
  }
  out[pos] = '\0';
}

bool parseIsoUtc(const char* s, int64_t& utcMs) {
  if (!s) return false;
  const char* p = s;
  int y = digits(p, 4);
  if (y < 0 || *p++ != '-') return false;
  int mo = digits(p, 2);
  if (mo < 1 || mo > 12 || *p++ != '-') return false;
  int d = digits(p, 2);
  if (d < 1 || d > 31 || (*p != 'T' && *p != ' ')) return false;
  ++p;
  int h = digits(p, 2);
  if (h < 0 || *p++ != ':') return false;
  int mi = digits(p, 2);
  if (mi < 0 || *p++ != ':') return false;
  int sec = digits(p, 2);
  if (sec < 0) return false;
  int ms = 0;
  if (*p == '.') {
    ++p;
    int scale = 100;
    while (*p >= '0' && *p <= '9') {
      ms += (*p - '0') * scale;
      scale /= 10;
      ++p;
    }
  }
  int64_t zone = 0;
  if (*p == 'Z') {
    ++p;
  } else if (*p == '+' || *p == '-') {
    int sign = *p++ == '-' ? -1 : 1;
    int zh = digits(p, 2);
    if (zh < 0 || *p++ != ':') return false;
    int zm = digits(p, 2);
    if (zm < 0) return false;
    zone = sign * (zh * 3600000LL + zm * 60000LL);
  }
  if (*p != '\0') return false;
  utcMs = daysFromCivil(y, static_cast<unsigned>(mo), static_cast<unsigned>(d)) * 86400000LL +
          (h * 3600LL + mi * 60LL + sec) * 1000LL + ms - zone;
  return true;
}

}  // namespace fc
