# Spotify Daljinski — ESP32-S3 remote za librespot na PC-u

## Šta je ovo
DIY fizički Spotify kontroler. ESP32-S3-Zero je ČIST DALJINSKI — šalje MQTT
komande i prikazuje stanje na displeju. Zvuk NIKAD ne ide kroz ESP32; pušta ga
librespot na Windows PC-u. Sve teško (Spotify auth, JPEG dekodiranje, audio)
radi PC, ESP32 radi minimalno.

## Arhitektura
ESP32 (dugmad/enkoder/displej) <-MQTT-> Mosquitto broker (PC)
<-> Python bridge (spotipy) <-> Spotify API -> librespot (playback na PC-u)

## Hardver (v1)
- ESP32-S3-Zero (S3FH4R2, 4MB flash, 2MB PSRAM), PlatformIO u VS Code
- Displej: GMT020-02-7P, ST7789 2.0" IPS 240x320 SPI, 7 pinova, NEMA BLK pin
  (backlight interno na VCC — ne može PWM dimovanje bez modifikacije)
- KY-040 stil enkoder modul (ima pull-up otpornike), VCC na 3.3V iako piše 5V
- 3 tactile tastera na GND, interni pull-up, bez otpornika
- 470µF kondenzator preko 3.3V šine (WiFi peakovi -> brownout)

## Pin mapa (NE MENJAJ bez pitanja)
| Funkcija | GPIO |
|---|---|
| Enkoder S1 / S2 / KEY | 1 / 2 / 3 |
| Taster PREV / PLAY / NEXT | 4 / 5 / 6 |
| Taster MENU (v1.1) | 7 |
| Displej RST / DC / CS / MOSI(SDA) / SCLK(SCL) | 8 / 9 / 10 / 11 / 12 |
| RC522 MISO (v1.1, deli SPI sa displejem) | 13 |
| WS2812 LED (ugrađena) | 21 |
| RC522 RST / SS (v1.1) | 43 / 44 |
| Rezervisano v2: ADC ladder | 14 |
| Rezervisano v2: I2C (MAX17048) | 17 / 18 |
- GPIO33–37 zauzima PSRAM; GPIO0 BOOT; GPIO19/20 USB. Ne koristiti.
- GPIO43/44 su UART0 TX/RX prenamenjeni u GPIO — programiranje i log idu
  preko nativnog USB CDC (ARDUINO_USB_CDC_ON_BOOT=1), boot-log glitchevi
  na tim pinovima su bezopasni za RC522.
- RC522 deli SPI (SCK=12, MOSI=11) sa displejem; svako ima svoj CS i svoju
  SPISettings transakciju (displej 40MHz, RC522 4MHz). RC522 striktno 3.3V.
- ADC2 (GPIO11–20) se sudara sa WiFi — merenje baterije ne ide tamo.
- Tasteri GPIO4–6 su RTC-capable — planirani kao deep sleep wake source u v2.

## Firmware konvencije
- TFT_eSPI konfiguracija ide kroz build_flags u platformio.ini,
  NE kroz User_Setup.h (prenosivost).
- SPI 40MHz dok je breadboard; 80MHz tek na lemljenoj verziji.
- GMT020 ima TFT_INVERSION_ON; ako su boje negativ, ukloniti flag.
- GMT020 panel je BGR: TFT_RGB_ORDER=TFT_BGR obavezno, inace su R i B zamenjeni.
- lib_deps: OneButton, PubSubClient, Adafruit NeoPixel, ESP32Encoder, TFT_eSPI
- Enkoder: ESP32Encoder attachFullQuad, ENC_COUNTS_PER_DETENT=4
  (promeniti na 2 ako EC11 varijanta duplo broji).
- Displej UI: iscrtavanje po zonama, redraw samo kad se sadržaj zone promeni.
- LED boje: zelena=OK, žuto treperenje=PC waiting, crvena=nema veze,
  ljubičasta=kačenje na broker; bljesak po komandi.
- Komentari u kodu na srpskom, bez dijakritika (ASCII).
- config.h drži WIFI_SSID/PASSWORD, MQTT kredencijale, teme — NIJE u git-u.

## MQTT protokol
- TOPIC_COMMAND: ESP32 -> PC. Payloadi: "playpause", "next", "prev",
  "mute", "volume:+2" / "volume:-10" (delta u procentima; debounce: salje se
  200ms posle zadnjeg koraka enkodera, najkasnije 600ms od prvog; step 2%)
- TOPIC_STATUS: ESP32 "online"/"offline" (retained, LWT)
- TOPIC_PC_STATUS: PC "waiting"/"ready" (retained) — waiting = librespot
  još nema zvučnik posle boot-a
- TOPIC_NOWPLAYING (retained), 4 linije razdvojene \n:
  naslov \n izvodjac \n volume(0-100) \n playing|paused
- v1.1 teme:
  - spotify/playlists (PC->ESP, retained): JSON [{"n":ime,"u":uri}]
  - spotify/cmd/playlist (ESP->PC): Spotify URI za pustanje
  - spotify/card/learn (PC->ESP): "1"/"0" learn mode za kartice
  - spotify/card/scanned (ESP->PC): UID kartice, uppercase hex bez separatora
  - spotify/card/result (PC->ESP): "ok"/"unknown" -> LED/toast feedback

## PC backend (Windows, sve kao NSSM servisi)
- librespot: dev build sa GitHub-a (v0.7.1/v0.8.0 imali bagove),
  ime uređaja "Janko-PCPlayer", bitrate 320, zeroconf-port 62082
- Mosquitto v2.1.2, config u C:\mosquitto-config\ (NE Program Files —
  razmak u putanji tiho obara servis), allow_anonymous false, port 1883
- MQTT nalozi: "janko" (PC), "esp32" (uređaj)
- spotipy bridge: OBAVEZNO transfer_playback(device_id, force_play=True)
  + kratak sleep pre start_playback ako aktivni uređaj nije Janko-PCPlayer
  (librespot se posle boot-a diže neaktivan)
- v1.1: app.py (FastAPI+uvicorn+MQTT u jednom procesu) ZAMENJUJE bridge.py
  kao servis — bridge.py ostaje kao modul (SpotifyController, cover pipeline).
  Ne pokretati oba! React dashboard (pc-bridge/dashboard, Vite build u dist/)
  servira FastAPI na dashboard_port (8080). playlists.json + cards.json drže
  konfiguraciju plejlisti/kartica (tekstualno, prenosivo).
- mDNS ne prelazi žično-bežičnu granicu rutera — sesija se prvi put
  uspostavlja preko desktop Spotify aplikacije

## Cover art (implementirano)
PC (bridge.py) skida JPEG sa Spotify-a, skalira na 240x240, konvertuje u
RGB565 big-endian i servira na http://PC:8765/cover (cover_port u config.ini).
Verziju slike (track id, ili "none") objavljuje retained na spotify/cover.
ESP32 na promenu verzije povlači gotov binarni fajl (115200 B) u PSRAM i
gura ga pushImage-om — NE dekodira JPEG sam. Windows Firewall mora da
propusti inbound TCP 8765 za python.

## v2 plan (ne raditi dok v1 ne proradi)
- Solarno: LiPo/18650 + CN3065 (ne TP4056) + MCP1700/HT7333 LDO
- MAX17048 fuel gauge na I2C 17/18
- Deep sleep (~20µA) sa wake na GPIO4–6; gašenje displeja MOSFET-om
- ~~NFC PN532~~ ZAMENJENO: RFID RC522 na deljenom SPI implementiran u v1.1
- resistor ladder 5 tastera za plejliste (GPIO14 — proveriti ADC2/WiFi
  konflikt!), LDR/BH1750 za auto-brightness, buzzer/vibracija

## Stil rada
- Fazni pristup: prvo proveri da postojeće radi, pa dodaj sledeće.
- Sve konfiguracije OS-neutralne i tekstualne (planirana migracija na Linux).
- Redosled testiranja novog hardvera: displej demo -> tasteri (serial) ->
  enkoder -> tek onda MQTT integracija.
