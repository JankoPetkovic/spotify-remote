# PC-side most (MQTT -> Spotify)

Sluša MQTT temu `spotify/command` i preko Spotify Web API-ja izvršava komande
(`playpause` / `next` / `prev`) na librespot uređaju `Janko-PCPlayer`.

## Zavisnosti

```
py -m pip install -r requirements.txt
```

(`paho-mqtt`, `spotipy`)

## Podešavanje

1. **Napravi Spotify aplikaciju:** https://developer.spotify.com/dashboard
   - *Create app*
   - **Redirect URI:** `http://127.0.0.1:8888/callback` (mora biti identično)
   - API: čekiraj **Web API**
   - Sačuvaj, pa iskopiraj **Client ID** i **Client Secret**.
2. **Popuni `config.ini`** (kopija od `config.example.ini`):
   - `[spotify] client_id`, `client_secret`
   - MQTT sekcija je već popunjena.
3. **Pokreni:**
   ```
   py bridge.py
   ```
   - Prvi put otvara pregledač za autorizaciju Spotify naloga (treba **Premium**).
   - Token se kešira u `.cache` — sledeći put ide bez pregledača.

## Napomene

- Da bi komande radile, `Janko-PCPlayer` (librespot) mora biti aktivan/vidljiv
  kao Spotify Connect uređaj. `playpause` čita trenutno stanje reprodukcije.
- Kasnije se pokreće kao servis (NSSM na Windows-u / systemd na Linux-u).
- `config.ini` i `.cache` su u `.gitignore` (tajne / token).
