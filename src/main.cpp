#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <PubSubClient.h>
#include <OneButton.h>
#include <ESP32Encoder.h>
#include <Adafruit_NeoPixel.h>
#include <TFT_eSPI.h>
#include <SPI.h>
#include <ArduinoJson.h>
#include <MFRC522v2.h>
#include <MFRC522DriverSPI.h>
#include <MFRC522DriverPinSimple.h>
#include <MFRC522Debug.h>
#include <vector>
#include "config.h"

#define BTN_PREV_PIN   4
#define BTN_PLAY_PIN   5
#define BTN_NEXT_PIN   6
#define BTN_MENU_PIN   7
#define ENC_A_PIN      1
#define ENC_B_PIN      2
#define ENC_KEY_PIN    3
#define LED_PIN        21
#define LED_COUNT      1
#define SPI_SCLK_PIN   12
#define SPI_MISO_PIN   13
#define SPI_MOSI_PIN   11
#define RC522_SS_PIN   44
#define RC522_RST_PIN  43

#define ENC_COUNTS_PER_DETENT  4

#define VOLUME_STEP_PERCENT    2

#define VOLUME_DEBOUNCE_MS     200
#define VOLUME_MAX_WAIT_MS     600

#define MENU_TIMEOUT_MS        8000
#define MENU_VISIBLE           8
#define TRACK_PAGE             8

#define RFID_POLL_MS           200
#define RFID_SAME_UID_MS       3000

Adafruit_NeoPixel led(LED_COUNT, LED_PIN, NEO_GRB + NEO_KHZ800);
OneButton btnPrev(BTN_PREV_PIN, true, true);
OneButton btnPlay(BTN_PLAY_PIN, true, true);
OneButton btnNext(BTN_NEXT_PIN, true, true);
OneButton btnMenu(BTN_MENU_PIN, true, true);
OneButton btnEnc (ENC_KEY_PIN,  true, true);
ESP32Encoder encoder;
WiFiClient wifiClient;
PubSubClient mqtt(wifiClient);
TFT_eSPI tft;

MFRC522DriverPinSimple rc522Ss(RC522_SS_PIN);
MFRC522DriverSPI rc522Driver{rc522Ss, SPI, SPISettings(4000000, MSBFIRST, SPI_MODE0)};
MFRC522 rfid{rc522Driver};
bool rfidOk = false;

bool pcReady = true;

String npTitle   = "-";
String npArtist  = "-";
int    npVolume  = 50;
bool   npPlaying = false;

struct PlaylistItem { String name; String uri; };
std::vector<PlaylistItem> playlists;
bool     menuActive = false;
int      menuSel = 0;
int      menuTop = 0;
uint32_t menuLastActivity = 0;

bool     trackMenuActive = false;
String   trackCtxUri;
String   trackCtxName;
std::vector<String> trackNames;
int      trackWinOffset = 0;
int      trackTotal = -1;
int      trackSel = 0;
bool     trackLoading = false;

bool learnMode = false;

String   toastText = "";
uint32_t toastUntil = 0;

#define COVER_W      240
#define COVER_H      240
#define COVER_BYTES  (COVER_W * COVER_H * 2)
uint8_t* coverBuf = nullptr;
String coverWanted = "";
String coverLoaded = "\x01";

#define SCR_W          240
#define SCR_H          320
#define ZONE_BANNER_H  24
#define ZONE_TITLE_Y   242
#define ZONE_TITLE_H   28
#define ZONE_ARTIST_Y  270
#define ZONE_ARTIST_H  20
#define ZONE_BOTTOM_Y  292
#define ZONE_BOTTOM_H  28

#define COL_BG_DIM     0x18E3

enum ConnState { CS_WIFI, CS_MQTT, CS_WAITING, CS_OK };

ConnState dispCs      = (ConnState)-1;
String    dispTitle   = "\x01";
String    dispArtist  = "\x01";
int       dispVol     = -1;
int       dispPlaying = -1;

void tickInputs();

ConnState connState() {
  if (WiFi.status() != WL_CONNECTED) return CS_WIFI;
  if (!mqtt.connected())             return CS_MQTT;
  if (!pcReady)                      return CS_WAITING;
  return CS_OK;
}

String fitText(String s, int maxW, int font) {
  if (tft.textWidth(s, font) <= maxW) return s;
  while (s.length() > 1 && tft.textWidth(s + "...", font) > maxW) {
    s.remove(s.length() - 1);
  }
  return s + "...";
}

void drawStatusBanner(ConnState cs) {
  uint16_t bg;
  const char* txt;
  switch (cs) {
    case CS_WIFI:    bg = TFT_RED;    txt = "WiFi: povezivanje..."; break;
    case CS_MQTT:    bg = TFT_PURPLE; txt = "MQTT: povezivanje..."; break;
    case CS_WAITING: bg = TFT_ORANGE; txt = "PC: ceka zvucnik";     break;
    default:         return;
  }
  tft.fillRect(0, 0, SCR_W, ZONE_BANNER_H, bg);
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(TFT_WHITE, bg);
  tft.drawString(txt, SCR_W / 2, ZONE_BANNER_H / 2, 2);
}

void drawToastBanner() {
  tft.fillRect(0, 0, SCR_W, ZONE_BANNER_H, TFT_NAVY);
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(TFT_WHITE, TFT_NAVY);
  tft.drawString(fitText(toastText, SCR_W - 8, 2), SCR_W / 2, ZONE_BANNER_H / 2, 2);
}

void drawCoverZone() {
  if (menuActive) return;
  bool haveImage = coverBuf && coverLoaded.length() > 1 && coverLoaded != "none";
  if (haveImage) {
    tft.pushImage(0, 0, COVER_W, COVER_H, (uint16_t*)coverBuf);
  } else {
    tft.fillRect(0, 0, COVER_W, COVER_H, COL_BG_DIM);
    tft.setTextDatum(MC_DATUM);
    tft.setTextColor(TFT_DARKGREY, COL_BG_DIM);
    tft.drawString("nema cover-a", COVER_W / 2, COVER_H / 2, 2);
  }
  if (toastUntil && millis() < toastUntil) { drawToastBanner(); return; }
  ConnState cs = connState();
  if (cs != CS_OK) drawStatusBanner(cs);
}

void drawTitleZone(const String& title) {
  tft.fillRect(0, ZONE_TITLE_Y, SCR_W, ZONE_TITLE_H, TFT_BLACK);
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(TFT_WHITE, TFT_BLACK);
  tft.drawString(fitText(title, SCR_W - 8, 4),
                 SCR_W / 2, ZONE_TITLE_Y + ZONE_TITLE_H / 2, 4);
}

void drawArtistZone(const String& artist) {
  tft.fillRect(0, ZONE_ARTIST_Y, SCR_W, ZONE_ARTIST_H, TFT_BLACK);
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(TFT_SILVER, TFT_BLACK);
  tft.drawString(fitText(artist, SCR_W - 8, 2),
                 SCR_W / 2, ZONE_ARTIST_Y + ZONE_ARTIST_H / 2, 2);
}

void drawBottomZone(int vol, bool playing) {
  tft.fillRect(0, ZONE_BOTTOM_Y, SCR_W, ZONE_BOTTOM_H, TFT_BLACK);
  int bx = 8, bw = 152, bh = 14, by = ZONE_BOTTOM_Y + 7;
  tft.drawRoundRect(bx, by, bw, bh, 4, TFT_DARKGREY);
  int fill = (bw - 4) * vol / 100;
  if (fill > 0) tft.fillRoundRect(bx + 2, by + 2, fill, bh - 4, 3, TFT_GREEN);

  if (vol == 0) {
    int sx = 178, sy = by + bh / 2;
    tft.fillRect(sx, sy - 3, 4, 7, TFT_LIGHTGREY);
    tft.fillTriangle(sx + 3, sy, sx + 10, sy - 7, sx + 10, sy + 7, TFT_LIGHTGREY);
    tft.drawLine(sx + 13, sy - 5, sx + 21, sy + 5, TFT_RED);
    tft.drawLine(sx + 14, sy - 5, sx + 22, sy + 5, TFT_RED);
    tft.drawLine(sx + 13, sy + 5, sx + 21, sy - 5, TFT_RED);
    tft.drawLine(sx + 14, sy + 5, sx + 22, sy - 5, TFT_RED);
  } else {
    tft.setTextDatum(MC_DATUM);
    tft.setTextColor(TFT_LIGHTGREY, TFT_BLACK);
    char buf[8];
    snprintf(buf, sizeof(buf), "%d%%", vol);
    tft.drawString(buf, 190, by + bh / 2, 2);
  }

  int cx = 226, cy = by + bh / 2;
  if (playing) {
    tft.fillRect(cx - 7, cy - 8, 5, 16, TFT_LIGHTGREY);
    tft.fillRect(cx + 1, cy - 8, 5, 16, TFT_LIGHTGREY);
  } else {
    tft.fillTriangle(cx - 6, cy - 8, cx - 6, cy + 8, cx + 8, cy, TFT_GREEN);
  }
}

void invalidateDisplay() {
  dispCs = (ConnState)-1;
  dispTitle = "\x01";
  dispArtist = "\x01";
  dispVol = -1;
  dispPlaying = -1;
  drawCoverZone();
}

void updateDisplay() {
  if (menuActive) return;

  if (toastUntil && millis() >= toastUntil) {
    toastUntil = 0;
    drawCoverZone();
  }

  ConnState cs = connState();
  if (cs != dispCs) {
    dispCs = cs;
    if (cs == CS_OK) drawCoverZone();
    else if (!toastUntil) drawStatusBanner(cs);
  }
  if (npTitle != dispTitle)   { dispTitle = npTitle;   drawTitleZone(npTitle); }
  if (npArtist != dispArtist) { dispArtist = npArtist; drawArtistZone(npArtist); }
  if (npVolume != dispVol || (int)npPlaying != dispPlaying) {
    dispVol = npVolume;
    dispPlaying = npPlaying;
    drawBottomZone(npVolume, npPlaying);
  }
}

void showToast(const String& text) {
  toastText = text;
  toastUntil = millis() + 2500;
  if (!menuActive) drawToastBanner();
}

void drawMenu() {
  tft.fillScreen(TFT_BLACK);
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(TFT_GREEN, TFT_BLACK);
  tft.drawString("Plejliste", SCR_W / 2, 16, 4);

  if (playlists.empty()) {
    tft.setTextColor(TFT_SILVER, TFT_BLACK);
    tft.drawString("Nema plejlisti -", SCR_W / 2, SCR_H / 2 - 12, 2);
    tft.drawString("dodaj na dashboardu", SCR_W / 2, SCR_H / 2 + 12, 2);
    return;
  }

  const int y0 = 36, ih = 34;
  for (int i = 0; i < MENU_VISIBLE && menuTop + i < (int)playlists.size(); i++) {
    int idx = menuTop + i;
    int y = y0 + i * ih;
    bool sel = (idx == menuSel);
    uint16_t bg = sel ? TFT_DARKGREEN : TFT_BLACK;
    tft.fillRoundRect(4, y, SCR_W - 8, ih - 4, 6, bg);
    tft.setTextDatum(ML_DATUM);
    tft.setTextColor(sel ? TFT_WHITE : TFT_SILVER, bg);
    tft.drawString(fitText(playlists[idx].name, SCR_W - 28, 2), 14, y + (ih - 4) / 2, 2);
  }

  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(TFT_DARKGREY, TFT_BLACK);
  char buf[16];
  snprintf(buf, sizeof(buf), "%d / %d", menuSel + 1, (int)playlists.size());
  tft.drawString(buf, SCR_W / 2, SCR_H - 8, 2);
}

void openMenu() {
  menuActive = true;
  menuLastActivity = millis();
  if (menuSel >= (int)playlists.size()) menuSel = 0;
  if (menuTop > menuSel) menuTop = menuSel;
  drawMenu();
}

void closeMenu() {
  menuActive = false;
  trackMenuActive = false;
  tft.fillScreen(TFT_BLACK);
  invalidateDisplay();
}

void menuMove(int steps) {
  if (playlists.empty()) return;
  menuLastActivity = millis();
  menuSel = constrain(menuSel + steps, 0, (int)playlists.size() - 1);
  if (menuSel < menuTop)                    menuTop = menuSel;
  if (menuSel >= menuTop + MENU_VISIBLE)    menuTop = menuSel - MENU_VISIBLE + 1;
  drawMenu();
}

void menuConfirm() {
  if (playlists.empty()) { closeMenu(); return; }
  const PlaylistItem& p = playlists[menuSel];
  Serial.printf("Meni -> pustam '%s' (%s)\n", p.name.c_str(), p.uri.c_str());
  mqtt.publish(TOPIC_CMD_PLAYLIST, p.uri.c_str());
  closeMenu();
  showToast("Pustam: " + p.name);
}

void drawTrackMenu() {
  tft.fillScreen(TFT_BLACK);
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(TFT_GREEN, TFT_BLACK);
  tft.drawString(fitText(trackCtxName, SCR_W - 8, 2), SCR_W / 2, 12, 2);

  if (trackTotal == 0) {
    tft.setTextColor(TFT_SILVER, TFT_BLACK);
    tft.drawString("Lista nedostupna", SCR_W / 2, SCR_H / 2 - 12, 2);
    tft.drawString("(Spotify-jeva plejlista)", SCR_W / 2, SCR_H / 2 + 12, 2);
    return;
  }
  if (trackLoading) {
    tft.setTextColor(TFT_SILVER, TFT_BLACK);
    tft.drawString("Ucitavam...", SCR_W / 2, SCR_H / 2, 2);
    return;
  }

  const int y0 = 30, ih = 34;
  for (int i = 0; i < (int)trackNames.size(); i++) {
    int idx = trackWinOffset + i;
    if (idx >= trackTotal) break;
    int y = y0 + i * ih;
    bool sel = (idx == trackSel);
    uint16_t bg = sel ? TFT_DARKGREEN : TFT_BLACK;
    tft.fillRoundRect(4, y, SCR_W - 8, ih - 4, 6, bg);
    tft.setTextDatum(ML_DATUM);
    tft.setTextColor(sel ? TFT_WHITE : TFT_SILVER, bg);
    tft.drawString(fitText(trackNames[i], SCR_W - 28, 2), 14, y + (ih - 4) / 2, 2);
  }

  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(TFT_DARKGREY, TFT_BLACK);
  char buf[16];
  snprintf(buf, sizeof(buf), "%d / %d", trackSel + 1, trackTotal);
  tft.drawString(buf, SCR_W / 2, SCR_H - 8, 2);
}

void requestTrackPage(int offset) {
  trackLoading = true;
  char payload[96];
  snprintf(payload, sizeof(payload), "%s|%d", trackCtxUri.c_str(), offset);
  mqtt.publish(TOPIC_CMD_TRACKS, payload);
  Serial.printf("Trazim pesme: %s\n", payload);
  drawTrackMenu();
}

void openTrackMenu() {
  if (playlists.empty()) return;
  trackMenuActive = true;
  trackCtxUri  = playlists[menuSel].uri;
  trackCtxName = playlists[menuSel].name;
  trackNames.clear();
  trackWinOffset = 0;
  trackTotal = -1;
  trackSel = 0;
  menuLastActivity = millis();
  requestTrackPage(0);
}

void closeTrackMenu() {
  trackMenuActive = false;
  drawMenu();
}

void trackMove(int steps) {
  if (trackTotal <= 0) return;
  menuLastActivity = millis();
  trackSel = constrain(trackSel + steps, 0, trackTotal - 1);
  int page = (trackSel / TRACK_PAGE) * TRACK_PAGE;
  if (page != trackWinOffset) requestTrackPage(page);
  else if (!trackLoading)     drawTrackMenu();
}

void trackConfirm() {
  if (trackTotal <= 0 || trackLoading) { return; }
  int rel = trackSel - trackWinOffset;
  String name = (rel >= 0 && rel < (int)trackNames.size())
                ? trackNames[rel] : String("pesmu");
  char payload[96];
  snprintf(payload, sizeof(payload), "%s|%d", trackCtxUri.c_str(), trackSel);
  Serial.printf("Pesma -> %s\n", payload);
  mqtt.publish(TOPIC_CMD_TRACK, payload);
  trackMenuActive = false;
  closeMenu();
  showToast("Pustam: " + name);
}

void parseTracksPage(const String& msg) {
  if (!trackMenuActive) return;
  JsonDocument doc;
  if (deserializeJson(doc, msg)) {
    Serial.println("Tracks: JSON greska");
    return;
  }
  if (String((const char*)(doc["u"] | "")) != trackCtxUri) return;
  int offset = doc["o"] | 0;
  trackTotal = doc["t"] | 0;
  if (trackTotal > 0 && trackSel >= trackTotal) trackSel = trackTotal - 1;
  if (trackTotal > 0 && offset != (trackSel / TRACK_PAGE) * TRACK_PAGE) return;
  trackNames.clear();
  for (JsonVariant v : doc["i"].as<JsonArray>()) {
    trackNames.push_back(String((const char*)v));
  }
  trackWinOffset = offset;
  trackLoading = false;
  drawTrackMenu();
}

bool fetchCoverInto(uint8_t* dst) {
  if (!dst) return false;
  HTTPClient http;
  char url[64];
  snprintf(url, sizeof(url), "http://%s:%d/cover", MQTT_HOST, COVER_PORT);
  http.begin(url);
  http.setConnectTimeout(1000);
  http.setTimeout(3000);
  int code = http.GET();
  bool ok = false;
  if (code == HTTP_CODE_OK) {
    WiFiClient* stream = http.getStreamPtr();
    size_t got = 0;
    uint32_t t0 = millis();
    while (got < COVER_BYTES && millis() - t0 < 6000) {
      int n = stream->read(dst + got, COVER_BYTES - got);
      if (n > 0) got += n;
      else if (!stream->connected() && !stream->available()) break;
      else delay(1);
      tickInputs();
    }
    ok = (got == COVER_BYTES);
    Serial.printf("Cover: %u / %u B (%s)\n",
                  (unsigned)got, (unsigned)COVER_BYTES, ok ? "OK" : "NEPOTPUNO");
  } else {
    Serial.printf("Cover GET neuspesan, HTTP %d\n", code);
  }
  http.end();
  return ok;
}

bool fetchCover() {
  return fetchCoverInto(coverBuf);
}

void handleCover() {
  static uint32_t nextTry = 0;
  static String   lastWant = "";
  static int      attempts = 0;

  if (coverWanted == coverLoaded || coverWanted.length() == 0) return;
  if (WiFi.status() != WL_CONNECTED) return;

  if (coverWanted == "none") {
    coverLoaded = coverWanted;
    drawCoverZone();
    return;
  }
  if (coverWanted != lastWant) {
    lastWant = coverWanted;
    attempts = 0;
    nextTry = 0;
  }
  if ((int32_t)(millis() - nextTry) < 0) return;

  String want = coverWanted;
  if (fetchCover()) {
    coverLoaded = want;
    attempts = 0;
    drawCoverZone();
  } else {
    attempts++;
    nextTry = millis() + (attempts >= 3 ? 60000 : 3000);
    if (attempts == 3) Serial.println("Cover: 3 neuspeha, pauza 60s");
  }
}

void setLed(uint8_t r, uint8_t g, uint8_t b) {
  led.setPixelColor(0, led.Color(r, g, b));
  led.show();
}

void idleLed() {
  if (learnMode)    setLed(0, 0, 40);
  else if (pcReady) setLed(0, 8, 0);
  else              setLed(30, 22, 0);
}

void flashLed(uint8_t r, uint8_t g, uint8_t b) {
  setLed(r, g, b);
  delay(120);
  idleLed();
}

void blinkLed(uint8_t r, uint8_t g, uint8_t b, int times) {
  for (int i = 0; i < times; i++) {
    setLed(r, g, b);
    delay(120);
    setLed(0, 0, 0);
    delay(80);
  }
  idleLed();
}

void sendCommand(const char* cmd) {
  if (mqtt.connected()) {
    mqtt.publish(TOPIC_COMMAND, cmd);
    Serial.printf("MQTT -> %s : %s\n", TOPIC_COMMAND, cmd);
  } else {
    Serial.printf("MQTT nije povezan, komanda '%s' preskocena\n", cmd);
    flashLed(40, 0, 0);
  }
}

void onPrev() {
  Serial.println("Taster -> PREV");
  sendCommand("prev");
  flashLed(40, 20, 0);
}

void onPlayPause() {
  Serial.println("Taster -> PLAY/PAUSE");
  sendCommand("playpause");
  flashLed(0, 0, 40);
}

void onNext() {
  Serial.println("Taster -> NEXT");
  sendCommand("next");
  flashLed(0, 40, 0);
}

void onMenuBtn() {
  Serial.println("Taster -> MENU");
  if (trackMenuActive)  closeTrackMenu();
  else if (menuActive)  closeMenu();
  else                  openMenu();
}

void onMenuDouble() {
  Serial.println("Taster -> MENU x2");
  if (menuActive && !trackMenuActive) {
    openTrackMenu();
  } else if (!menuActive) {
    openMenu();
  }
}

void onEncoderClick() {
  if (trackMenuActive) {
    trackConfirm();
    return;
  }
  if (menuActive) {
    menuConfirm();
    return;
  }
  Serial.println("Enkoder klik -> MUTE");
  sendCommand("mute");
  if (npVolume > 0) npVolume = 0;
  flashLed(40, 0, 40);
}

void handleEncoder() {
  static int64_t lastCount = 0;
  static int     pendingPercent = 0;
  static uint32_t lastStepAt = 0;
  static uint32_t firstStepAt = 0;

  int64_t now = encoder.getCount();
  int64_t diff = now - lastCount;

  int steps = 0;
  if (abs(diff) >= ENC_COUNTS_PER_DETENT) {
    steps = -(int)(diff / ENC_COUNTS_PER_DETENT);
    lastCount += (int64_t)(-steps) * ENC_COUNTS_PER_DETENT;
  }

  if (menuActive) {
    if (steps != 0) {
      if (trackMenuActive) trackMove(steps);
      else                 menuMove(steps);
    }
    pendingPercent = 0;
    return;
  }

  if (steps != 0) {
    if (pendingPercent == 0) firstStepAt = millis();
    pendingPercent += steps * VOLUME_STEP_PERCENT;
    lastStepAt = millis();
    npVolume = constrain(npVolume + steps * VOLUME_STEP_PERCENT, 0, 100);
  }

  if (pendingPercent != 0) {
    bool mirno   = millis() - lastStepAt  > VOLUME_DEBOUNCE_MS;
    bool predugo = millis() - firstStepAt > VOLUME_MAX_WAIT_MS;
    if (mirno || predugo) {
      char cmd[24];
      snprintf(cmd, sizeof(cmd), "volume:%+d", pendingPercent);
      sendCommand(cmd);
      pendingPercent = 0;
    }
  }
}

void handleRFID() {
  static uint32_t lastPoll = 0;
  static String   lastUid = "";
  static uint32_t lastUidAt = 0;

  if (!rfidOk || millis() - lastPoll < RFID_POLL_MS) return;
  lastPoll = millis();

  if (!rfid.PICC_IsNewCardPresent() || !rfid.PICC_ReadCardSerial()) return;

  String uid = "";
  for (byte i = 0; i < rfid.uid.size; i++) {
    char b[3];
    snprintf(b, sizeof(b), "%02X", rfid.uid.uidByte[i]);
    uid += b;
  }
  rfid.PICC_HaltA();

  if (uid == lastUid && millis() - lastUidAt < RFID_SAME_UID_MS) {
    lastUidAt = millis();
    return;
  }
  lastUid = uid;
  lastUidAt = millis();

  Serial.printf("RFID kartica: %s\n", uid.c_str());
  if (mqtt.connected()) {
    mqtt.publish(TOPIC_CARD_SCANNED, uid.c_str());
    flashLed(0, 20, 40);
  } else {
    flashLed(40, 0, 0);
  }
}

void parseNowPlaying(const String& msg) {
  int p1 = msg.indexOf('\n');
  int p2 = (p1 < 0) ? -1 : msg.indexOf('\n', p1 + 1);
  int p3 = (p2 < 0) ? -1 : msg.indexOf('\n', p2 + 1);
  if (p3 < 0) {
    Serial.println("Nowplaying: los format, preskacem");
    return;
  }
  npTitle   = msg.substring(0, p1);
  npArtist  = msg.substring(p1 + 1, p2);
  npVolume  = constrain(msg.substring(p2 + 1, p3).toInt(), 0, 100);
  npPlaying = msg.substring(p3 + 1).startsWith("playing");
}

void parsePlaylists(const String& msg) {
  JsonDocument doc;
  DeserializationError err = deserializeJson(doc, msg);
  if (err) {
    Serial.printf("Plejliste: JSON greska: %s\n", err.c_str());
    return;
  }
  playlists.clear();
  for (JsonObject o : doc.as<JsonArray>()) {
    PlaylistItem p;
    p.name = (const char*)(o["n"] | "?");
    p.uri  = (const char*)(o["u"] | "");
    if (p.uri.length()) playlists.push_back(p);
  }
  Serial.printf("Plejliste: %d stavki\n", (int)playlists.size());
  if (menuSel >= (int)playlists.size()) { menuSel = 0; menuTop = 0; }
  if (menuActive) drawMenu();
}

void onMqttMessage(char* topic, byte* payload, unsigned int length) {
  String msg;
  msg.reserve(length);
  for (unsigned int i = 0; i < length; i++) msg += (char)payload[i];

  if (strcmp(topic, TOPIC_PC_STATUS) == 0) {
    Serial.printf("MQTT <- %s : %s\n", topic, msg.c_str());
    bool wasReady = pcReady;
    pcReady = (msg == "ready");
    if (pcReady != wasReady) idleLed();
  } else if (strcmp(topic, TOPIC_NOWPLAYING) == 0) {
    Serial.printf("MQTT <- %s (%u B)\n", topic, length);
    parseNowPlaying(msg);
  } else if (strcmp(topic, TOPIC_COVER) == 0) {
    Serial.printf("MQTT <- %s : %s\n", topic, msg.c_str());
    coverWanted = msg;
  } else if (strcmp(topic, TOPIC_PLAYLISTS) == 0) {
    Serial.printf("MQTT <- %s (%u B)\n", topic, length);
    parsePlaylists(msg);
  } else if (strcmp(topic, TOPIC_CARD_LEARN) == 0) {
    learnMode = (msg == "1");
    Serial.printf("Learn mode: %s\n", learnMode ? "ON" : "OFF");
    idleLed();
  } else if (strcmp(topic, TOPIC_TRACKS) == 0) {
    Serial.printf("MQTT <- %s (%u B)\n", topic, length);
    parseTracksPage(msg);
  } else if (strcmp(topic, TOPIC_CARD_RESULT) == 0) {
    Serial.printf("Kartica rezultat: %s\n", msg.c_str());
    if (msg == "ok") {
      blinkLed(0, 40, 0, 2);
    } else {
      blinkLed(40, 0, 0, 2);
      showToast("Nepoznata kartica");
    }
  }
}

void scanWiFi() {
  Serial.println("WiFi scan (mreze koje ESP32 vidi - samo 2.4GHz):");
  int n = WiFi.scanNetworks();
  if (n <= 0) {
    Serial.println("  (nijedna mreza nije nadjena!)");
    return;
  }
  for (int i = 0; i < n; i++) {
    Serial.printf("  %2d) RSSI %4d dBm  %s  '%s'\n",
                  i + 1, WiFi.RSSI(i),
                  (WiFi.encryptionType(i) == WIFI_AUTH_OPEN) ? "OPEN " : "ZAST.",
                  WiFi.SSID(i).c_str());
  }
  WiFi.scanDelete();
}

void connectWiFi() {
  setLed(40, 0, 0);
  updateDisplay();
  WiFi.mode(WIFI_STA);
  WiFi.disconnect(true);
  delay(100);
  scanWiFi();

  Serial.printf("WiFi: povezivanje na '%s' ...\n", WIFI_SSID);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 15000) {
    delay(300);
    Serial.printf(" [status=%d]", WiFi.status());
  }
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("\nWiFi OK, IP: %s, RSSI: %d dBm\n",
                  WiFi.localIP().toString().c_str(), WiFi.RSSI());
  } else {
    Serial.printf("\nWiFi NEUSPEH, status=%d. Ponavljam...\n", WiFi.status());
  }
}

bool connectMQTT() {
  if (WiFi.status() != WL_CONNECTED) return false;
  Serial.printf("MQTT: povezivanje na %s:%d ...\n", MQTT_HOST, MQTT_PORT);
  setLed(30, 0, 30);
  bool ok = mqtt.connect(DEVICE_NAME, MQTT_USER, MQTT_PASSWORD,
                         TOPIC_STATUS, 0, true, "offline");
  if (ok) {
    Serial.println("MQTT OK");
    mqtt.publish(TOPIC_STATUS, "online", true);
    mqtt.subscribe(TOPIC_PC_STATUS);
    mqtt.subscribe(TOPIC_NOWPLAYING);
    mqtt.subscribe(TOPIC_COVER);
    mqtt.subscribe(TOPIC_PLAYLISTS);
    mqtt.subscribe(TOPIC_CARD_LEARN);
    mqtt.subscribe(TOPIC_CARD_RESULT);
    mqtt.subscribe(TOPIC_TRACKS);
    idleLed();
  } else {
    Serial.printf("MQTT greska, rc=%d\n", mqtt.state());
    setLed(40, 0, 0);
  }
  return ok;
}

void tickInputs() {
  btnPrev.tick();
  btnPlay.tick();
  btnNext.tick();
  btnMenu.tick();
  btnEnc.tick();
  mqtt.loop();
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("\n[S3-Zero] Spotify remote v1.1 - meni + RFID + cover");

  led.begin();
  led.setBrightness(60);
  setLed(40, 0, 0);

  coverBuf = (uint8_t*)ps_malloc(COVER_BYTES);
  if (!coverBuf) Serial.println("UPOZORENJE: ps_malloc nije uspeo, cover iskljucen");

  tft.init();
  tft.setRotation(0);
  tft.setSwapBytes(false);
  tft.fillScreen(TFT_BLACK);
  drawCoverZone();

  pinMode(RC522_RST_PIN, OUTPUT);
  digitalWrite(RC522_RST_PIN, HIGH);
  SPI.begin(SPI_SCLK_PIN, SPI_MISO_PIN, SPI_MOSI_PIN);
  rfidOk = rfid.PCD_Init();
  if (rfidOk) {
    Serial.print("RC522 OK. ");
    MFRC522Debug::PCD_DumpVersionToSerial(rfid, Serial);
  } else {
    Serial.println("RC522 NIJE NADJEN (proveri ozicenje) - kartice iskljucene");
  }

  updateDisplay();

  btnPrev.attachClick(onPrev);
  btnPlay.attachClick(onPlayPause);
  btnNext.attachClick(onNext);
  btnMenu.attachClick(onMenuBtn);
  btnMenu.attachDoubleClick(onMenuDouble);
  btnEnc.attachClick(onEncoderClick);
  btnPrev.setClickMs(120);
  btnPlay.setClickMs(120);
  btnNext.setClickMs(120);
  btnMenu.setClickMs(250);
  btnEnc.setClickMs(120);

  ESP32Encoder::useInternalWeakPullResistors = puType::up;
  encoder.attachFullQuad(ENC_A_PIN, ENC_B_PIN);
  encoder.clearCount();

  mqtt.setBufferSize(4096);
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onMqttMessage);
  connectWiFi();
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    connectWiFi();
  } else if (!mqtt.connected()) {
    static uint32_t lastTry = 0;
    if (millis() - lastTry > 2000) { lastTry = millis(); connectMQTT(); }
  }

  tickInputs();

  handleEncoder();

  if (menuActive && millis() - menuLastActivity > MENU_TIMEOUT_MS) {
    Serial.println("Meni: timeout, zatvaram");
    closeMenu();
  }

  updateDisplay();

  handleCover();

  handleRFID();

  if (!pcReady && !learnMode && mqtt.connected()) {
    static uint32_t lastBlink = 0;
    static bool blinkOn = true;
    if (millis() - lastBlink > 400) {
      lastBlink = millis();
      blinkOn = !blinkOn;
      if (blinkOn) setLed(30, 22, 0);
      else         setLed(0, 0, 0);
    }
  }
}
