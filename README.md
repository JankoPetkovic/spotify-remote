# Spotify Daljinski

DIY fizicki Spotify kontroler na ESP32-S3-Zero. Uredjaj je samo daljinski: preko MQTT-a
salje komande i prikazuje stanje, a zvuk pusta [librespot](https://github.com/librespot-org/librespot)
na racunaru.

```
ESP32  <-- MQTT -->  Mosquitto  <-->  Python server (app.py)  -->  Spotify API  -->  librespot
```

## Mogucnosti

- play/pause, sledeca/prethodna, jacina (rotacioni enkoder), mute
- displej sa naslovom, izvodjacem i omotom albuma
- meni sa plejlistama i pesmama
- RFID kartice koje pustaju plejlistu (normal / shuffle / reverse)
- web dashboard (React) za plejliste, kartice i statistiku slusanja

## Hardver

ESP32-S3-Zero, ST7789 240x320 SPI displej (GMT020-02-7P), KY-040 enkoder, 4 tastera,
RC522 RFID. Raspored pinova je u [CLAUDE.md](CLAUDE.md).

![Sema povezivanja](sema_povezivanje/sema-spotify-daljinski-v1.1.svg)

## Pokretanje

Potrebni su Spotify Premium, PlatformIO, Python 3, Node.js, Mosquitto i librespot.

1. **Spotify aplikacija:** napraviti je na https://developer.spotify.com/dashboard,
   Redirect URI `http://127.0.0.1:8888/callback`.
2. **Mosquitto:** iskljuciti anonimni pristup i napraviti naloge za PC i ESP32 (`mosquitto_passwd`).
3. **Server:**
   ```
   cd pc-bridge
   copy config.example.ini config.ini      # popuniti
   pip install -r requirements.txt
   python auth_setup.py
   cd dashboard && npm install && npm run build && cd ..
   python app.py
   ```
   Dashboard je na `http://localhost:8080`.
4. **Firmware:** kopirati `include/config.example.h` u `include/config.h`, popuniti,
   prilagoditi `upload_port` u `platformio.ini`, pa `pio run -t upload`.

`pc-bridge/librespot-wrapper.ps1` sadrzi putanju do `librespot.exe` i ime zvucnika
konkretnog racunara; promeniti ih po potrebi.

## Linux / Docker

Videti [docker/MIGRACIJA.md](docker/MIGRACIJA.md) (pripremljeno, jos nije isprobano).
Pre pokretanja: `docker/.env` (po uzoru na `.env.example`) i `docker/mosquitto/passwd`.

## Dalje

Detaljna dokumentacija je u [DOKUMENTACIJA.txt](DOKUMENTACIJA.txt), a plan za v2 u
[TO_BE_CONTINUED.md](TO_BE_CONTINUED.md).
