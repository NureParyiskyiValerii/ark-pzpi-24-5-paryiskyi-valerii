// FocusCube firmware – Wi-Fi, HTTPS exchange with the server, shared state.
//
// Runs as a separate FreeRTOS task on core 0, so a slow TLS handshake never blocks the
// sensors and the LED on core 1. All network I/O happens here.
#include "network.h"

#include <ArduinoJson.h>
#include <HTTPClient.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <esp_timer.h>

#include "certs.h"
#include "config.h"

int64_t monoMs() { return esp_timer_get_time() / 1000; }

namespace net {

static Shared* sh = nullptr;
static WiFiClientSecure secureClient;
static WiFiClient plainClient;
static bool secureReady = false, secureVerify = true;

static uint32_t attempt = 0, retryAt = 0;          // exponential backoff after failures
static uint32_t lastClockSync = 0, lastContact = 0, lastSend = 0;
static bool clockDone = false;
static String serverVersion;                       // config version the server reported last
static String lastError;                           // why the last request failed, for the log

String hardwareId() { return WiFi.macAddress(); }

static void status(const String& s) {
  sh->lock();
  sh->lastStatus = s;
  sh->unlock();
  Serial.printf("[net] %s\n", s.c_str());
}

static void failed(const char* what, int code) {
  retryAt = millis() + fc::backoffMs(attempt, BACKOFF_BASE_MS, BACKOFF_CAP_MS, esp_random());
  ++attempt;
  String why = code < 0 && lastError.length() ? " (" + lastError + ")" : "";
  status(String(what) + ": помилка " + code + why + ", повтор через " + (retryAt - millis()) / 1000 + " с");
}

// Explains a failed connection: DNS, TCP or TLS, with the TLS library's own message.
static void describeFailure(int code, const String& url) {
  lastError = HTTPClient::errorToString(code);
  int hostStart = url.indexOf("//") + 2;
  int hostEnd = url.indexOf('/', hostStart);
  String host = url.substring(hostStart, hostEnd < 0 ? url.length() : hostEnd);
  int colon = host.indexOf(':');
  if (colon >= 0) host = host.substring(0, colon);
  IPAddress ip;
  if (!WiFi.hostByName(host.c_str(), ip)) {
    lastError += "; DNS не знайшов " + host;
    return;
  }
  lastError += "; " + host + " = " + ip.toString();
  if (url.startsWith("https://")) {
    char buf[128];
    int tls = secureClient.lastError(buf, sizeof(buf));
    if (tls != 0) lastError += "; TLS " + String(tls) + ": " + buf;
  }
}

static void succeeded() {
  attempt = 0;
  lastContact = millis();
}

// ---------------------------------------------------------------- HTTP
// One client for the whole task: the TLS connection stays open between requests (keep-alive),
// so the expensive handshake happens once, not for every request. A temporary HTTPClient
// would close the connection in its destructor.
static HTTPClient http;
static String connectedBase;  // server the open connection belongs to

static int send(const char* method, const String& url, const String& body, String& reply, const String& token,
                bool auth) {
  bool ok = url.startsWith("https://") ? http.begin(secureClient, url) : http.begin(plainClient, url);
  if (!ok) return -100;
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.setConnectTimeout(HTTP_TIMEOUT_MS);
  http.setReuse(true);
  http.addHeader("Accept-Language", "uk");
  if (auth) http.addHeader("X-Device-Token", token);
  int code;
  if (!strcmp(method, "POST")) {
    http.addHeader("Content-Type", "application/json");
    code = http.POST(body);
  } else {
    code = http.GET();
  }
  if (code > 0) reply = http.getString();
  http.end();  // keeps the connection open for the next request
  return code;
}

// method "GET" or "POST"; returns the HTTP status (negative – no connection).
static int request(const char* method, const String& path, const String& body, String& reply, bool auth = true) {
  sh->lock();
  String base = sh->cfg.serverUrl, token = sh->cfg.deviceToken;
  bool verify = sh->cfg.tlsVerify;
  sh->unlock();
  if (base.endsWith("/")) base.remove(base.length() - 1);
  String url = base + "/api/v1" + path;

  if (base != connectedBase || !secureReady || verify != secureVerify) {
    secureClient.stop();  // another server or TLS mode: never reuse the old connection
    plainClient.stop();
    if (verify)
      secureClient.setCACert(kRootCerts);
    else
      secureClient.setInsecure();  // encrypted, but the server is not authenticated
    secureReady = true;
    secureVerify = verify;
    connectedBase = base;
  }

  int code = send(method, url, body, reply, token, auth);
  if (code < 0) {
    // The kept connection was closed by the server or lost with Wi-Fi, or a slow handshake was
    // cut off: one more attempt on a fresh connection before reporting the failure.
    secureClient.stop();
    plainClient.stop();
    code = send(method, url, body, reply, token, auth);
  }
  if (code < 0) describeFailure(code, url);
  return code;
}

static String errorCode(const String& reply) {
  JsonDocument doc;
  if (deserializeJson(doc, reply)) return "";
  return doc["error"]["code"] | "";
}

// Token rejected: the device was unpaired on the server or the token was revoked.
static void lostToken(const String& reply) {
  String code = errorCode(reply);
  if (code == "device_blocked") {
    status("пристрій заблоковано адміністратором");
    retryAt = millis() + 60000;
    return;
  }
  sh->lock();
  sh->cfg.deviceToken = "";
  sh->cfg.deviceId = "";
  sh->unlock();
  store::saveToken("", "");
  status("токен недійсний (" + code + ") – прив'яжіть кубик знову командою pair");
}

// ---------------------------------------------------------------- pairing
static void doPair(const String& code) {
  JsonDocument req;
  req["hardware_id"] = hardwareId();
  req["code"] = code;
  req["name"] = "FocusCube (Wokwi)";
  req["firmware_version"] = FC_FIRMWARE_VERSION;
  String body, reply;
  serializeJson(req, body);
  int http = request("POST", "/device/pair", body, reply, false);
  sh->lock();
  sh->pairCode = "";
  sh->unlock();
  if (http != 201) {
    status("прив'язка не вдалася: " + String(http) + " " + (http < 0 ? lastError : errorCode(reply)));
    return;
  }
  JsonDocument doc;
  deserializeJson(doc, reply);
  String token = doc["device_token"] | "", id = doc["device_id"] | "";
  sh->lock();
  sh->cfg.deviceToken = token;
  sh->cfg.deviceId = id;
  sh->cfg.configVersion = "";
  sh->unlock();
  store::saveToken(token, id);
  clockDone = false;
  serverVersion = "";
  status("кубик прив'язано, device_id " + id);
}

// ---------------------------------------------------------------- clock
static bool clockSync() {
  fc::ClockSample s[CLOCK_EXCHANGES];
  String t1Text[CLOCK_EXCHANGES], t2Text[CLOCK_EXCHANGES];
  int n = 0;
  for (int i = 0; i < CLOCK_EXCHANGES; ++i) {
    String reply;
    int64_t m0 = monoMs();
    int http = request("GET", "/device/time", "", reply);
    int64_t m3 = monoMs();
    if (http == 401 || http == 403) {
      lostToken(reply);
      return false;
    }
    if (http != 200) continue;
    JsonDocument doc;
    if (deserializeJson(doc, reply)) continue;
    const char* r = doc["received_at"] | "";
    const char* t = doc["sent_at"] | "";
    int64_t t1, t2;
    if (!fc::parseIsoUtc(r, t1) || !fc::parseIsoUtc(t, t2)) continue;
    serverVersion = doc["config_version"] | "";
    s[n] = {m0, t1, t2, m3};
    t1Text[n] = r;
    t2Text[n] = t;
    ++n;
  }
  fc::OffsetEstimate e = fc::estimateOffset(s, n);
  if (!e.ok) return false;
  sh->lock();
  sh->clock.add(e);
  fc::ClockModel model = sh->clock;
  sh->lastClockErrorMs = e.errorMs;
  sh->unlock();
  Serial.printf("[clock] обмінів %d, використано %d, затримка %lld мс, похибка ±%lld мс, дрейф %.0f ppm\n", n, e.used,
                static_cast<long long>(e.delayMs), static_cast<long long>(e.errorMs), model.driftPpm());

  // Report the exchanges in the corrected clock: the server then sees only the residual
  // error of the cube's model and corrects event times by exactly that.
  JsonDocument req;
  JsonArray arr = req["samples"].to<JsonArray>();
  char buf[25];
  for (int i = 0; i < n; ++i) {
    JsonObject o = arr.add<JsonObject>();
    fc::formatIsoUtc(model.utcMs(s[i].m0), buf);
    o["t0"] = buf;
    o["t1"] = t1Text[i];
    o["t2"] = t2Text[i];
    fc::formatIsoUtc(model.utcMs(s[i].m3), buf);
    o["t3"] = buf;
  }
  String body, reply;
  serializeJson(req, body);
  int http = request("POST", "/device/clock-sync", body, reply);
  if (http == 200) {
    JsonDocument doc;
    deserializeJson(doc, reply);
    Serial.printf("[clock] залишкова похибка за оцінкою сервера: %d мс\n", static_cast<int>(doc["offset_ms"] | 0));
  }
  return true;
}

// ---------------------------------------------------------------- configuration
static bool fetchConfig() {
  String reply;
  int http = request("GET", "/device/config", "", reply);
  if (http == 401 || http == 403) {
    lostToken(reply);
    return false;
  }
  if (http != 200) {
    failed("конфігурація", http);
    return false;
  }
  JsonDocument doc;
  if (deserializeJson(doc, reply)) {
    failed("конфігурація (JSON)", http);
    return false;
  }
  fc::Mode faces[7];
  for (int i = 0; i < 7; ++i) faces[i] = fc::Mode();  // faces without a mode are idle
  for (JsonObject f : doc["faces"].as<JsonArray>()) {
    int idx = f["face_index"] | 0;
    if (idx < 1 || idx > 6) continue;
    JsonObject m = f["mode"];
    faces[idx].type = fc::parseModeType(m["mode_type"] | "idle");
    faces[idx].durationS = m["duration_seconds"] | 0;
    faces[idx].color = fc::parseColor(m["led_color"] | "#000000");
    faces[idx].sound = strcmp(m["sound"] | "beep", "none") ? 1 : 0;
  }
  fc::Settings settings;
  JsonObject js = doc["settings"];
  for (const char* key : fc::kSettingKeys) {
    if (!js[key].is<int>()) continue;
    String v(js[key].as<int>());
    fc::setSetting(settings, key, v.c_str());  // the same range checks as on the server
  }
  String version = doc["config_version"] | "";
  sh->lock();
  for (int i = 0; i < 7; ++i) sh->cfg.faces[i] = faces[i];
  sh->cfg.settings = settings;
  sh->cfg.configVersion = version;
  sh->configChanged = true;
  sh->unlock();
  store::saveFaces(faces, version);
  store::saveSettings(settings);
  serverVersion = version;
  succeeded();
  status("отримано конфігурацію " + version);
  return true;
}

// ---------------------------------------------------------------- events
static bool sendBatch() {
  fc::Event batch[BATCH_MAX];
  sh->lock();
  size_t n = sh->journal.peek(batch, BATCH_MAX);
  fc::ClockModel model = sh->clock;
  sh->unlock();
  if (n == 0) return true;

  JsonDocument req;
  JsonArray arr = req["events"].to<JsonArray>();
  char buf[25];
  for (size_t i = 0; i < n; ++i) {
    JsonObject o = arr.add<JsonObject>();
    o["seq"] = batch[i].seq;
    o["event_type"] = fc::eventKindName(static_cast<fc::EventKind>(batch[i].kind));
    // Times of this boot are converted by the clock model; events from an earlier boot
    // have no reference point, the server then uses the time of arrival.
    if (batch[i].boot == store::bootCount() && model.synced()) {
      fc::formatIsoUtc(model.utcMs(batch[i].tMs), buf);
      o["device_time"] = buf;
    }
    if (batch[i].kind == static_cast<uint8_t>(fc::EventKind::FaceChanged)) o["payload"]["face"] = batch[i].arg;
  }
  String body, reply;
  serializeJson(req, body);
  int http = request("POST", "/device/events", body, reply);
  if (http == 401 || http == 403) {
    lostToken(reply);
    return false;
  }
  if (http != 200) {
    failed("надсилання подій", http);
    return false;
  }
  JsonDocument doc;
  deserializeJson(doc, reply);
  // Accepted and duplicate events are both safely stored on the server: drop all of them.
  uint32_t seqs[BATCH_MAX];
  for (size_t i = 0; i < n; ++i) seqs[i] = batch[i].seq;
  sh->lock();
  sh->journal.acknowledge(seqs, n);
  sh->journalDirty = true;
  sh->lastSyncMs = millis();
  sh->unlock();
  Serial.printf("[sync] надіслано %u, прийнято %d, дублікатів %d\n", static_cast<unsigned>(n),
                static_cast<int>(doc["accepted"] | 0), static_cast<int>(doc["duplicates"] | 0));
  for (JsonObject o : doc["outcomes"].as<JsonArray>()) {
    Serial.printf("[server] seq %u -> %s, стан сесії: %s\n", static_cast<unsigned>(o["seq"] | 0u),
                  static_cast<const char*>(o["outcome"] | "?"), static_cast<const char*>(o["state"] | "-"));
  }
  serverVersion = doc["config_version"] | serverVersion.c_str();
  lastSend = millis();
  succeeded();
  return true;
}

// Lightweight contact when there is nothing to send: learns about config changes.
static void heartbeat() {
  String reply;
  int http = request("GET", "/device/time", "", reply);
  if (http == 401 || http == 403) return lostToken(reply);
  if (http != 200) return failed("зв'язок із сервером", http);
  JsonDocument doc;
  if (!deserializeJson(doc, reply)) serverVersion = doc["config_version"] | serverVersion.c_str();
  succeeded();
}

// ---------------------------------------------------------------- task
static void ensureWifi() {
  static uint32_t startedAt = 0;
  static String ssidInUse;
  sh->lock();
  String ssid = sh->cfg.wifiSsid, pass = sh->cfg.wifiPass;
  sh->unlock();
  if (WiFi.status() == WL_CONNECTED && ssid == ssidInUse) {
    if (!sh->wifiUp) {
      sh->wifiUp = true;
      configTime(0, 0, "pool.ntp.org");  // system time for certificate dates
      status("Wi-Fi підключено, IP " + WiFi.localIP().toString());
    }
    return;
  }
  sh->wifiUp = false;
  if (ssid != ssidInUse || millis() - startedAt > 15000) {
    ssidInUse = ssid;
    startedAt = millis();
    WiFi.disconnect();
    WiFi.mode(WIFI_STA);
    if (ssid == "Wokwi-GUEST")
      WiFi.begin(ssid.c_str(), pass.c_str(), 6);  // the simulator's access point is on channel 6
    else
      WiFi.begin(ssid.c_str(), pass.c_str());
    status("підключення до Wi-Fi " + ssid + "…");
  }
}

static void task(void*) {
  for (;;) {
    vTaskDelay(pdMS_TO_TICKS(50));
    ensureWifi();
    if (!sh->wifiUp) continue;

    sh->lock();
    String pairCode = sh->pairCode, token = sh->cfg.deviceToken, url = sh->cfg.serverUrl;
    String applied = sh->cfg.configVersion;
    bool syncNow = sh->syncNow, soon = sh->sendSoon;
    size_t pending = sh->journal.size();
    uint32_t syncEvery = sh->cfg.settings.syncIntervalS * 1000UL;
    uint32_t clockEvery = sh->cfg.settings.clockSyncIntervalS * 1000UL;
    sh->syncNow = sh->sendSoon = false;
    sh->unlock();

    if (url.isEmpty()) continue;
    if (pairCode.length()) {
      doPair(pairCode);
      continue;
    }
    if (token.isEmpty()) continue;
    uint32_t now = millis();
    if (!syncNow && static_cast<int32_t>(now - retryAt) < 0) continue;  // waiting after a failure

    if (syncNow || !clockDone || now - lastClockSync >= clockEvery) {
      if (clockSync()) {
        clockDone = true;
        lastClockSync = millis();
        succeeded();
      } else if (token.length()) {
        failed("синхронізація часу", -1);
        continue;
      }
    }
    if (serverVersion.length() && serverVersion != applied && !fetchConfig()) continue;
    if (pending && (soon || syncNow || now - lastSend >= syncEvery)) {
      while (sendBatch()) {
        sh->lock();
        bool more = sh->journal.size() > 0;
        sh->unlock();
        if (!more) break;
      }
    } else if (now - lastContact >= syncEvery) {
      heartbeat();
    }
  }
}

void begin(Shared* shared) {
  sh = shared;
  WiFi.mode(WIFI_STA);
  xTaskCreatePinnedToCore(task, "fc-net", 12288, nullptr, 1, nullptr, 0);
}

}  // namespace net
