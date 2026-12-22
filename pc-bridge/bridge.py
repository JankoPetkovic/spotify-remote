#!/usr/bin/env python3

import configparser
import io
import os
import sys
import threading
import time
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import paho.mqtt.client as mqtt
import requests
import spotipy
from PIL import Image
from spotipy.oauth2 import SpotifyOAuth

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.ini")
CACHE_PATH = os.path.join(BASE_DIR, ".cache")

SCOPE = "user-modify-playback-state user-read-playback-state"

POLL_SECONDS = 5
POST_COMMAND_DELAY = 0.7

COVER_SIZE = 240

_cover_lock = threading.Lock()
_cover = {"data": b"", "version": ""}


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def ascii_fold(s):
    s = s.replace("đ", "dj").replace("Đ", "Dj")
    s = unicodedata.normalize("NFKD", s)
    return s.encode("ascii", "ignore").decode()


def one_line(s):
    return " ".join(s.split()) or "-"


def jpeg_to_rgb565(jpeg_bytes):
    img = Image.open(io.BytesIO(jpeg_bytes)).convert("RGB")
    img = img.resize((COVER_SIZE, COVER_SIZE))
    out = bytearray(COVER_SIZE * COVER_SIZE * 2)
    i = 0
    for r, g, b in img.getdata():
        v = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
        out[i] = v >> 8
        out[i + 1] = v & 0xFF
        i += 2
    return bytes(out)


def start_cover_server(port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            with _cover_lock:
                data = _cover["data"]
                ver = _cover["version"]
            if self.path.split("?", 1)[0] == "/cover" and data:
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-Cover-Version", ver)
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *args):
            pass

    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log(f"Cover HTTP server na portu {port} (/cover)")


def update_cover(track_id, image_url):
    if not track_id or not image_url:
        with _cover_lock:
            _cover["data"] = b""
            _cover["version"] = "none"
        return "none"
    try:
        jpeg = requests.get(image_url, timeout=10).content
        data = jpeg_to_rgb565(jpeg)
    except Exception as e:
        log(f"Cover nije skinut/konvertovan: {e}")
        return None
    with _cover_lock:
        _cover["data"] = data
        _cover["version"] = track_id
    log(f"Cover spreman ({len(data)} B) za track {track_id}")
    return track_id


def load_config():
    if not os.path.exists(CONFIG_PATH):
        log(f"GRESKA: nema {CONFIG_PATH}. Kopiraj config.example.ini u config.ini.")
        sys.exit(1)
    cfg = configparser.ConfigParser()
    cfg.read(CONFIG_PATH, encoding="utf-8")
    return cfg


class SpotifyController:
    def __init__(self, cfg):
        self.device_name = cfg["spotify"]["device_name"]
        self._device_id = None
        self.last_volume = 50
        self._pre_mute_volume = None
        self._volume_hold_until = 0.0
        self.track_id = None
        self.image_url = None
        self.last_track_meta = None
        auth = SpotifyOAuth(
            client_id=cfg["spotify"]["client_id"],
            client_secret=cfg["spotify"]["client_secret"],
            redirect_uri=cfg["spotify"]["redirect_uri"],
            scope=SCOPE,
            cache_path=CACHE_PATH,
            open_browser=False,
        )
        self.sp = spotipy.Spotify(auth_manager=auth)
        me = self.sp.me()
        log(f"Spotify autorizovan kao: {me.get('display_name')} ({me.get('id')})")

    def _resolve_device(self, refresh=False):
        if self._device_id and not refresh:
            return self._device_id
        try:
            devices = self.sp.devices().get("devices", [])
        except Exception as e:
            log(f"Ne mogu da procitam uredjaje: {e}")
            return None
        for d in devices:
            if d.get("name") == self.device_name:
                self._device_id = d.get("id")
                return self._device_id
        names = ", ".join(d.get("name", "?") for d in devices) or "(nijedan)"
        log(f"UPOZORENJE: uredjaj '{self.device_name}' nije nadjen. Dostupni: {names}")
        self._device_id = None
        return None

    def _call(self, fn):
        try:
            fn(self._resolve_device())
        except spotipy.SpotifyException as e:
            log(f"Spotify greska ({e.http_status}); osvezavam uredjaj i pokusavam ponovo")
            dev = self._resolve_device(refresh=True)
            try:
                fn(dev)
            except Exception as e2:
                log(f"I dalje ne radi: {e2}")
        except Exception as e:
            log(f"Greska: {e}")

    def playpause(self):
        def do(dev):
            pb = self.sp.current_playback()
            if pb and pb.get("is_playing"):
                log("-> PAUSE")
                self.sp.pause_playback(device_id=dev)
            else:
                active_here = pb and pb.get("device", {}).get("id") == dev
                if not active_here and dev:
                    log(f"-> TRANSFER na {self.device_name}")
                    try:
                        self.sp.transfer_playback(device_id=dev, force_play=True)
                        time.sleep(0.5)
                    except Exception as e:
                        log(f"Transfer nije uspeo: {e}")
                log("-> PLAY")
                self.sp.start_playback(device_id=dev)
        self._call(do)

    def _context_entries(self, uri):
        parts = uri.split(":")
        if len(parts) < 3:
            return "", []
        kind, sid = parts[1], parts[2]
        entries = []
        try:
            if kind == "playlist":
                page = self.sp.playlist_items(sid, additional_types=("track",))
            elif kind == "album":
                page = self.sp.album_tracks(sid)
            else:
                return kind, [{"uri": uri, "name": "-", "added": ""}]
            idx = 0
            while page:
                for it in page.get("items", []):
                    if kind == "playlist":
                        tr = it.get("item") or it.get("track") or {}
                        if it.get("is_local") or tr.get("is_local"):
                            continue
                        added = it.get("added_at") or f"~{idx:06d}"
                    else:
                        tr = it
                        added = f"{idx:06d}"
                    u = tr.get("uri")
                    if u and u.startswith("spotify:track:"):
                        entries.append({"uri": u, "name": tr.get("name") or "-",
                                        "added": added})
                        idx += 1
                page = self.sp.next(page) if page.get("next") else None
        except Exception as e:
            log(f"Ne mogu da procitam pesme iz {uri}: {e}")
            return kind, []
        return kind, entries

    def context_track_uris(self, uri, by_added=False):
        kind, entries = self._context_entries(uri)
        if by_added and kind == "playlist":
            entries = sorted(entries, key=lambda e: e["added"])
        return [e["uri"] for e in entries]

    def context_track_names(self, uri):
        return [e["name"] for e in self._context_entries(uri)[1]]

    def play_context_at(self, uri, position):
        def do(dev):
            pb = self.sp.current_playback()
            active_here = pb and pb.get("device", {}).get("id") == dev
            if not active_here and dev:
                log(f"-> TRANSFER na {self.device_name}")
                try:
                    self.sp.transfer_playback(device_id=dev, force_play=True)
                    time.sleep(0.5)
                except Exception as e:
                    log(f"Transfer nije uspeo: {e}")
            try:
                self.sp.shuffle(False, device_id=dev)
            except Exception:
                pass
            log(f"-> PLAY {uri} @ pozicija {position}")
            self.sp.start_playback(device_id=dev, context_uri=uri,
                                   offset={"position": position})
        self._call(do)

    def play_uri(self, uri, mode=None):
        def do(dev):
            pb = self.sp.current_playback()
            active_here = pb and pb.get("device", {}).get("id") == dev
            if not active_here and dev:
                log(f"-> TRANSFER na {self.device_name}")
                try:
                    self.sp.transfer_playback(device_id=dev, force_play=True)
                    time.sleep(0.5)
                except Exception as e:
                    log(f"Transfer nije uspeo: {e}")

            is_track = uri.startswith("spotify:track:")

            if mode == "reverse" and not is_track:
                tracks = self.context_track_uris(uri, by_added=True)
                if tracks:
                    tracks = list(reversed(tracks))[:250]
                    try:
                        self.sp.shuffle(False, device_id=dev)
                    except Exception:
                        pass
                    log(f"-> PLAY REVERSE {uri} ({len(tracks)} pesama)")
                    self.sp.start_playback(device_id=dev, uris=tracks)
                    return
                log("Reverse nije moguc (lista nedostupna) - pustam po redu")

            if mode in ("normal", "shuffle", "reverse") and not is_track:
                shuffle = (mode == "shuffle")
                log(f"-> SHUFFLE {'ON' if shuffle else 'OFF'}")
                try:
                    self.sp.shuffle(shuffle, device_id=dev)
                except Exception as e:
                    log(f"Shuffle nije uspeo: {e}")

            log(f"-> PLAY URI {uri}")
            if is_track:
                self.sp.start_playback(device_id=dev, uris=[uri])
            else:
                self.sp.start_playback(device_id=dev, context_uri=uri)
        self._call(do)

    def next(self):
        log("-> NEXT")
        self._call(lambda dev: self.sp.next_track(device_id=dev))

    def prev(self):
        log("-> PREV")
        self._call(lambda dev: self.sp.previous_track(device_id=dev))

    def volume_delta(self, delta):
        def do(dev):
            new = max(0, min(100, self.last_volume + delta))
            log(f"-> VOLUME {self.last_volume}% -> {new}% ({delta:+d})")
            self.sp.volume(new, device_id=dev)
            self.last_volume = new
            self._volume_hold_until = time.time() + 3
        self._call(do)

    def mute(self):
        def do(dev):
            vol = self.last_volume
            try:
                pb = self.sp.current_playback()
                v = pb and pb.get("device", {}).get("volume_percent")
                if v is not None:
                    vol = v
            except Exception:
                pass
            if vol > 0:
                self._pre_mute_volume = vol
                log(f"-> MUTE (bio {vol}%)")
                self.sp.volume(0, device_id=dev)
                self.last_volume = 0
            else:
                restore = self._pre_mute_volume or 50
                log(f"-> UNMUTE na {restore}%")
                self.sp.volume(restore, device_id=dev)
                self.last_volume = restore
            self._volume_hold_until = time.time() + 3
        self._call(do)

    def nowplaying_payload(self):
        try:
            pb = self.sp.current_playback()
        except Exception as e:
            log(f"Ne mogu da procitam playback: {e}")
            return None
        if not pb:
            self.track_id = None
            self.image_url = None
            self.last_track_meta = None
            return f"-\n-\n{self.last_volume}\npaused"
        v = pb.get("device", {}).get("volume_percent")
        if v is not None and time.time() >= self._volume_hold_until:
            self.last_volume = v
        item = pb.get("item") or {}
        title = one_line(ascii_fold(item.get("name") or "-"))
        artist = one_line(ascii_fold(
            ", ".join(a.get("name", "") for a in item.get("artists", []))))
        state = "playing" if pb.get("is_playing") else "paused"
        self.track_id = item.get("id")
        self.last_track_meta = {
            "id": item.get("id"),
            "title": item.get("name") or "-",
            "artists": [{"id": a.get("id"), "name": a.get("name", "")}
                        for a in item.get("artists", [])],
        }
        images = sorted((item.get("album") or {}).get("images", []),
                        key=lambda im: im.get("width") or 0)
        self.image_url = next(
            (im["url"] for im in images if (im.get("width") or 0) >= COVER_SIZE),
            images[-1]["url"] if images else None)
        return f"{title}\n{artist}\n{self.last_volume}\n{state}"


def make_mqtt_client(cfg, controller, poll_now):
    topic = cfg["mqtt"]["topic"]

    def on_connect(client, userdata, flags, reason_code, properties=None):
        if reason_code == 0:
            log(f"MQTT povezan. Pretplata na '{topic}'")
            client.subscribe(topic)
        else:
            log(f"MQTT konekcija odbijena, rc={reason_code}")

    def on_disconnect(client, userdata, flags, reason_code, properties=None):
        log(f"MQTT diskonektovan (rc={reason_code}), pokusavam ponovo...")

    def on_message(client, userdata, msg):
        cmd = msg.payload.decode("utf-8", errors="ignore").strip().lower()
        log(f"MQTT <- {msg.topic}: '{cmd}'")
        if cmd == "playpause":
            controller.playpause()
        elif cmd == "next":
            controller.next()
        elif cmd == "prev":
            controller.prev()
        elif cmd == "mute":
            controller.mute()
        elif cmd.startswith("volume:"):
            try:
                controller.volume_delta(int(cmd.split(":", 1)[1]))
            except ValueError:
                log(f"Los volume payload: '{cmd}'")
        else:
            log(f"Nepoznata komanda: '{cmd}'")
        poll_now.set()

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="spotify-bridge")
    client.username_pw_set(cfg["mqtt"]["username"], cfg["mqtt"]["password"])
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    return client


def main():
    cfg = load_config()
    log("Autorizacija na Spotify...")
    controller = SpotifyController(cfg)

    poll_now = threading.Event()
    client = make_mqtt_client(cfg, controller, poll_now)
    host = cfg["mqtt"]["host"]
    port = int(cfg["mqtt"]["port"])
    topic_np = cfg["mqtt"].get("topic_nowplaying", "spotify/nowplaying")
    topic_cover = cfg["mqtt"].get("topic_cover", "spotify/cover")
    cover_port = int(cfg["mqtt"].get("cover_port", "8765"))
    start_cover_server(cover_port)
    log(f"Povezivanje na MQTT {host}:{port} ...")
    client.connect(host, port, keepalive=60)
    client.loop_start()

    last_payload = None
    last_cover_version = None
    while True:
        triggered = poll_now.wait(timeout=POLL_SECONDS)
        if triggered:
            poll_now.clear()
            time.sleep(POST_COMMAND_DELAY)
        payload = controller.nowplaying_payload()
        if payload is not None and payload != last_payload:
            client.publish(topic_np, payload, retain=True)
            last_payload = payload
            log(f"MQTT -> {topic_np}: {payload.replace(chr(10), ' | ')}")
        if payload is not None and controller.track_id != last_cover_version:
            version = update_cover(controller.track_id, controller.image_url)
            if version is not None:
                client.publish(topic_cover, version, retain=True)
                last_cover_version = controller.track_id
                log(f"MQTT -> {topic_cover}: {version}")


if __name__ == "__main__":
    main()
