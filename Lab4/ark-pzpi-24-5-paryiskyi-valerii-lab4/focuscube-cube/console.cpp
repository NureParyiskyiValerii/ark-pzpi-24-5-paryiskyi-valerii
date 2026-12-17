// FocusCube firmware – local configuration over the serial port.
#include "console.h"

#include "config.h"

namespace console {

static Shared* sh = nullptr;
static void (*localStatus)() = nullptr;
static String line;

void begin(Shared* shared, void (*status)()) {
  sh = shared;
  localStatus = status;
}

static void help() {
  Serial.println(F("Команди:\n"
                   "  status                 стан кубика, мережі та годинника\n"
                   "  settings               поточні налаштування\n"
                   "  set <ключ> <значення>  змінити налаштування (ключі як на сервері)\n"
                   "  faces                  відповідність граней режимам\n"
                   "  log                    журнал подій, ще не переданих на сервер\n"
                   "  wifi <ssid> [пароль]   мережа Wi-Fi\n"
                   "  server <url>           адреса сервера, напр. https://xxx.trycloudflare.com\n"
                   "  tls <verify|insecure>  перевіряти сертифікат сервера чи ні\n"
                   "  pair <код>             прив'язати кубик за 6-значним кодом\n"
                   "  unpair                 забути токен пристрою\n"
                   "  sync                   синхронізувати зараз\n"
                   "  reboot | factory       перезапуск | скидання налаштувань"));
}

static void printSettings() {
  sh->lock();
  fc::Settings s = sh->cfg.settings;
  String ver = sh->cfg.configVersion;
  sh->unlock();
  for (const char* key : fc::kSettingKeys) {
    int v = 0;
    fc::getSetting(s, key, v);
    Serial.printf("  %-22s %d\n", key, v);
  }
  Serial.printf("  версія конфігурації   %s\n", ver.length() ? ver.c_str() : "(локальна)");
}

static void printFaces() {
  sh->lock();
  fc::Mode faces[7];
  for (int i = 0; i < 7; ++i) faces[i] = sh->cfg.faces[i];
  sh->unlock();
  for (int i = 1; i <= 6; ++i)
    Serial.printf("  грань %d: %-11s %5lu с  #%06lX\n", i, fc::modeTypeName(faces[i].type),
                  static_cast<unsigned long>(faces[i].durationS), static_cast<unsigned long>(faces[i].color));
}

static void printStatus() {
  sh->lock();
  String url = sh->cfg.serverUrl, ssid = sh->cfg.wifiSsid, id = sh->cfg.deviceId, net = sh->lastStatus;
  bool paired = sh->cfg.deviceToken.length() > 0, verify = sh->cfg.tlsVerify, wifi = sh->wifiUp;
  size_t pending = sh->journal.size();
  uint32_t dropped = sh->journal.dropped(), nextSeq = sh->journal.nextSeq();
  bool synced = sh->clock.synced();
  fc::ClockModel clock = sh->clock;
  int64_t err = sh->lastClockErrorMs;
  sh->unlock();
  Serial.printf("  прошивка %s, апаратний id %s, завантаження №%u\n", FC_FIRMWARE_VERSION, net::hardwareId().c_str(),
                store::bootCount());
  Serial.printf("  Wi-Fi %s: %s; сервер %s (TLS %s)\n", ssid.c_str(), wifi ? "так" : "ні",
                url.length() ? url.c_str() : "(не задано)", verify ? "з перевіркою" : "без перевірки");
  Serial.printf("  прив'язка: %s %s; мережа: %s\n", paired ? "так" : "ні", id.c_str(), net.c_str());
  Serial.printf("  журнал: %u подій у черзі, наступний seq %lu, втрачено %lu\n", static_cast<unsigned>(pending),
                static_cast<unsigned long>(nextSeq), static_cast<unsigned long>(dropped));
  if (synced) {
    char buf[25];
    fc::formatIsoUtc(clock.utcMs(monoMs()), buf);
    Serial.printf("  годинник: %s, зсув %lld мс, дрейф %.0f ppm, похибка ±%lld мс, точок %d\n", buf,
                  static_cast<long long>(clock.offsetAt(monoMs())), clock.driftPpm(), static_cast<long long>(err),
                  clock.points());
  } else {
    Serial.println("  годинник: ще не синхронізовано");
  }
  if (localStatus) localStatus();
}

static void printLog() {
  fc::Event ev[10];
  sh->lock();
  size_t n = sh->journal.peek(ev, 10);
  size_t total = sh->journal.size();
  sh->unlock();
  Serial.printf("  у черзі %u подій%s\n", static_cast<unsigned>(total), total > 10 ? " (перші 10)" : "");
  for (size_t i = 0; i < n; ++i)
    Serial.printf("  seq %lu  %-14s грань %u  t=%lu мс  boot %u\n", static_cast<unsigned long>(ev[i].seq),
                  fc::eventKindName(static_cast<fc::EventKind>(ev[i].kind)), ev[i].arg,
                  static_cast<unsigned long>(ev[i].tMs), ev[i].boot);
}

// Returns true when settings changed.
static bool execute(String cmd) {
  cmd.trim();
  if (cmd.isEmpty()) return false;
  int sp = cmd.indexOf(' ');
  String name = sp < 0 ? cmd : cmd.substring(0, sp);
  String rest = sp < 0 ? "" : cmd.substring(sp + 1);
  rest.trim();
  name.toLowerCase();
  Serial.printf("> %s\n", cmd.c_str());

  if (name == "help" || name == "?") {
    help();
  } else if (name == "status") {
    printStatus();
  } else if (name == "settings") {
    printSettings();
  } else if (name == "faces") {
    printFaces();
  } else if (name == "log") {
    printLog();
  } else if (name == "set") {
    int sp2 = rest.indexOf(' ');
    String key = sp2 < 0 ? rest : rest.substring(0, sp2), value = sp2 < 0 ? "" : rest.substring(sp2 + 1);
    value.trim();
    sh->lock();
    fc::SetResult r = fc::setSetting(sh->cfg.settings, key.c_str(), value.c_str());
    fc::Settings s = sh->cfg.settings;
    sh->unlock();
    switch (r) {
      case fc::SetResult::Ok:
        store::saveSettings(s);
        Serial.printf("  %s = %s (збережено)\n", key.c_str(), value.c_str());
        return true;
      case fc::SetResult::UnknownKey: Serial.println("  невідомий ключ, див. settings"); break;
      case fc::SetResult::BadValue: Serial.println("  значення має бути цілим числом"); break;
      case fc::SetResult::OutOfRange: Serial.println("  значення поза допустимими межами"); break;
    }
  } else if (name == "wifi") {
    int sp2 = rest.indexOf(' ');
    sh->lock();
    sh->cfg.wifiSsid = sp2 < 0 ? rest : rest.substring(0, sp2);
    sh->cfg.wifiPass = sp2 < 0 ? "" : rest.substring(sp2 + 1);
    store::saveNetwork(sh->cfg);
    sh->unlock();
    Serial.println("  мережу збережено");
  } else if (name == "server") {
    if (!rest.startsWith("http://") && !rest.startsWith("https://")) {
      Serial.println("  адреса має починатися з https://");
      return false;
    }
    sh->lock();
    sh->cfg.serverUrl = rest;
    sh->syncNow = true;
    store::saveNetwork(sh->cfg);
    sh->unlock();
    Serial.printf("  сервер: %s\n", rest.c_str());
  } else if (name == "tls") {
    sh->lock();
    sh->cfg.tlsVerify = rest != "insecure";
    store::saveNetwork(sh->cfg);
    sh->unlock();
    Serial.printf("  перевірка сертифіката: %s\n", rest != "insecure" ? "увімкнено" : "вимкнено");
  } else if (name == "pair") {
    bool valid = rest.length() == 6;
    for (size_t i = 0; i < rest.length(); ++i) valid &= isDigit(rest[i]);
    if (!valid) {
      Serial.println("  код має складатися з 6 цифр");
      return false;
    }
    sh->lock();
    sh->pairCode = rest;
    sh->unlock();
    Serial.println("  надсилаю запит на прив'язку…");
  } else if (name == "unpair") {
    sh->lock();
    sh->cfg.deviceToken = "";
    sh->cfg.deviceId = "";
    sh->unlock();
    store::saveToken("", "");
    Serial.println("  токен видалено");
  } else if (name == "sync") {
    sh->lock();
    sh->syncNow = true;
    sh->unlock();
    Serial.println("  синхронізація…");
  } else if (name == "reboot") {
    ESP.restart();
  } else if (name == "factory") {
    sh->lock();
    uint32_t seq = sh->journal.nextSeq();
    sh->unlock();
    store::factoryReset(seq);
    Serial.println("  налаштування скинуто, перезапуск");
    delay(200);
    ESP.restart();
  } else {
    Serial.println("  невідома команда, введіть help");
  }
  return false;
}

bool poll() {
  bool changed = false;
  while (Serial.available()) {
    char c = static_cast<char>(Serial.read());
    if (c == '\r' || c == '\n') {  // LF, CR or CRLF all end a command
      if (line.length()) changed |= execute(line);
      line = "";
    } else if (line.length() < 160) {
      line += c;
    }
  }
  return changed;
}

}  // namespace console
