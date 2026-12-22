#!/usr/bin/env python3

import json
import os
import re
import threading
import time

import paho.mqtt.client as mqtt
import spotipy
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from bridge import (SpotifyController, ascii_fold, load_config, log, one_line,
                    start_cover_server, update_cover, POLL_SECONDS,
                    POST_COMMAND_DELAY)
from stats import StatsDB

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PLAYLISTS_PATH = os.path.join(BASE_DIR, "playlists.json")
CARDS_PATH = os.path.join(BASE_DIR, "cards.json")
STATS_PATH = os.path.join(BASE_DIR, "stats.db")
DIST_DIR = os.path.join(BASE_DIR, "dashboard", "dist")

LEARN_TIMEOUT_S = 30
PLAY_COUNT_MIN_S = 30
MODES = ("normal", "shuffle", "reverse")

T_COMMAND = "spotify/command"
T_PLAYLISTS = "spotify/playlists"
T_CMD_PLAYLIST = "spotify/cmd/playlist"
T_CARD_LEARN = "spotify/card/learn"
T_CARD_SCANNED = "spotify/card/scanned"
T_CARD_RESULT = "spotify/card/result"
T_CMD_TRACKS = "spotify/cmd/tracks"
T_TRACKS = "spotify/tracks"
T_CMD_TRACK = "spotify/cmd/track"

TRACK_PAGE = 8
TRACKS_CACHE_TTL = 300

LINK_RE = re.compile(
    r"open\.spotify\.com/(?:intl-[a-z\-]+/)?(playlist|album|track)/([A-Za-z0-9]+)")

state_lock = threading.Lock()
state = {
    "now": {"title": "-", "artist": "-", "volume": 50, "playing": False},
    "learn_until": 0.0,
    "last_scanned": None,
    "stats": {"started_at": time.time(), "commands": 0,
              "cards_ok": 0, "cards_unknown": 0},
}

cfg = None
controller = None
mqtt_client = None
stats_db = None
poll_now = threading.Event()


def _load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        log(f"GRESKA pri citanju {path}: {e}")
        return default


def _save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_playlists():
    pls = _load_json(PLAYLISTS_PATH, [])
    pls.sort(key=lambda p: p.get("order", 0))
    return pls


def save_playlists(pls):
    for i, p in enumerate(pls):
        p["order"] = i
    _save_json(PLAYLISTS_PATH, pls)


def load_cards():
    return _load_json(CARDS_PATH, {})


def save_cards(cards):
    _save_json(CARDS_PATH, cards)


def publish_playlists():
    pls = load_playlists()
    payload = json.dumps([{"n": p["name"], "u": p["uri"]} for p in pls],
                         ensure_ascii=False)
    mqtt_client.publish(T_PLAYLISTS, payload, retain=True)
    log(f"MQTT -> {T_PLAYLISTS}: {len(pls)} stavki")


def parse_link(link):
    m = LINK_RE.search(link or "")
    if not m:
        raise HTTPException(400, "Nije prepoznat Spotify link (playlist/album/track)")
    return m.group(1), m.group(2)


def fetch_name(kind, sid):
    if kind == "playlist":
        return controller.sp.playlist(sid, fields="name").get("name") or sid
    if kind == "album":
        return controller.sp.album(sid).get("name") or sid
    return controller.sp.track(sid).get("name") or sid


def parse_and_validate_link(link):
    kind, sid = parse_link(link)
    try:
        name = fetch_name(kind, sid)
    except Exception as e:
        raise HTTPException(400, f"Spotify ne prepoznaje link: {e}")
    return kind, f"spotify:{kind}:{sid}", name


_tracks_cache = {}
_tracks_lock = threading.Lock()


def get_track_names(uri):
    with _tracks_lock:
        ent = _tracks_cache.get(uri)
        if ent and time.time() - ent[0] < TRACKS_CACHE_TTL:
            return ent[1]
    names = [one_line(ascii_fold(n))[:48]
             for n in controller.context_track_names(uri)]
    with _tracks_lock:
        _tracks_cache[uri] = (time.time(), names)
    return names


def set_learn(active):
    with state_lock:
        state["learn_until"] = time.time() + LEARN_TIMEOUT_S if active else 0.0
        if active:
            state["last_scanned"] = None
    mqtt_client.publish(T_CARD_LEARN, "1" if active else "0")
    log(f"Learn mode: {'ON' if active else 'OFF'}")


def learn_active():
    with state_lock:
        return time.time() < state["learn_until"]


def on_mqtt_message(client, userdata, msg):
    payload = msg.payload.decode("utf-8", errors="ignore").strip()
    log(f"MQTT <- {msg.topic}: '{payload}'")

    if msg.topic == T_COMMAND:
        with state_lock:
            state["stats"]["commands"] += 1
        cmd = payload.lower()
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

    elif msg.topic == T_CMD_PLAYLIST:
        controller.play_uri(payload)
        poll_now.set()

    elif msg.topic == T_CMD_TRACKS:
        try:
            uri, off_s = payload.rsplit("|", 1)
            off = max(0, int(off_s))
        except ValueError:
            log(f"Los tracks zahtev: '{payload}'")
            return
        names = get_track_names(uri)
        resp = json.dumps({"u": uri, "o": off, "t": len(names),
                           "i": names[off:off + TRACK_PAGE]}, ensure_ascii=False)
        client.publish(T_TRACKS, resp)
        log(f"MQTT -> {T_TRACKS}: {off}..{off + TRACK_PAGE} od {len(names)}")

    elif msg.topic == T_CMD_TRACK:
        try:
            uri, idx_s = payload.rsplit("|", 1)
            idx = max(0, int(idx_s))
        except ValueError:
            log(f"Los track zahtev: '{payload}'")
            return
        controller.play_context_at(uri, idx)
        poll_now.set()

    elif msg.topic == T_CARD_SCANNED:
        uid = payload.upper()
        if learn_active():
            with state_lock:
                state["last_scanned"] = {"uid": uid, "ts": time.time()}
            log(f"Learn: skenirana kartica {uid}")
            return
        cards = load_cards()
        entry = cards.get(uid)
        if entry:
            log(f"Kartica {uid} -> {entry.get('name')} ({entry.get('mode', 'normal')})")
            controller.play_uri(entry["uri"], mode=entry.get("mode", "normal"))
            client.publish(T_CARD_RESULT, "ok")
            with state_lock:
                state["stats"]["cards_ok"] += 1
            poll_now.set()
        else:
            log(f"Nepoznata kartica: {uid}")
            client.publish(T_CARD_RESULT, "unknown")
            with state_lock:
                state["stats"]["cards_unknown"] += 1


def make_mqtt(cfg):
    def on_connect(client, userdata, flags, reason_code, properties=None):
        if reason_code == 0:
            log("MQTT povezan")
            client.subscribe(T_COMMAND)
            client.subscribe(T_CMD_PLAYLIST)
            client.subscribe(T_CARD_SCANNED)
            client.subscribe(T_CMD_TRACKS)
            client.subscribe(T_CMD_TRACK)
            publish_playlists()
        else:
            log(f"MQTT konekcija odbijena, rc={reason_code}")

    def on_disconnect(client, userdata, flags, reason_code, properties=None):
        log(f"MQTT diskonektovan (rc={reason_code}), pokusavam ponovo...")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="spotify-server")
    client.username_pw_set(cfg["mqtt"]["username"], cfg["mqtt"]["password"])
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_mqtt_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    return client


def record_play_stats(meta):
    if not meta or not meta.get("id"):
        return
    try:
        for a in meta.get("artists", []):
            if a.get("id") and not stats_db.has_artist(a["id"]):
                genres = []
                try:
                    genres = controller.sp.artist(a["id"]).get("genres", [])
                except Exception as e:
                    log(f"Zanrovi za {a.get('name')} nedostupni: {e}")
                stats_db.upsert_artist(a["id"], a.get("name", ""), genres)
        stats_db.record_play(meta["id"], meta["title"], meta.get("artists", []))
        log(f"Stats: +1 '{meta['title']}'")
    except Exception as e:
        log(f"Stats greska: {e}")


def poll_loop():
    topic_np = cfg["mqtt"].get("topic_nowplaying", "spotify/nowplaying")
    topic_cover = cfg["mqtt"].get("topic_cover", "spotify/cover")
    last_payload = None
    last_cover_version = None
    learn_was_active = False
    cur_track = None
    cur_meta = None
    listened_s = 0.0
    last_tick = time.time()

    while True:
        triggered = poll_now.wait(timeout=POLL_SECONDS)
        if triggered:
            poll_now.clear()
            time.sleep(POST_COMMAND_DELAY)

        if learn_was_active and not learn_active():
            set_learn(False)
        learn_was_active = learn_active()

        payload = controller.nowplaying_payload()
        if payload is not None and payload != last_payload:
            mqtt_client.publish(topic_np, payload, retain=True)
            last_payload = payload
            log(f"MQTT -> {topic_np}: {payload.replace(chr(10), ' | ')}")
            parts = payload.split("\n")
            with state_lock:
                state["now"] = {"title": parts[0], "artist": parts[1],
                                "volume": int(parts[2]),
                                "playing": parts[3] == "playing"}
        if payload is not None and controller.track_id != last_cover_version:
            version = update_cover(controller.track_id, controller.image_url)
            if version is not None:
                mqtt_client.publish(topic_cover, version, retain=True)
                last_cover_version = controller.track_id
                log(f"MQTT -> {topic_cover}: {version}")

        now_t = time.time()
        delta = now_t - last_tick
        last_tick = now_t
        with state_lock:
            playing_now = state["now"]["playing"]
        if controller.track_id != cur_track:
            if cur_track and listened_s >= PLAY_COUNT_MIN_S:
                record_play_stats(cur_meta)
            cur_track = controller.track_id
            cur_meta = controller.last_track_meta
            listened_s = 0.0
        elif playing_now:
            listened_s += delta


app = FastAPI(title="Spotify Daljinski Dashboard")


class LinkBody(BaseModel):
    link: str
    name: str | None = None


class ReorderBody(BaseModel):
    order: list[int]


class CardBody(BaseModel):
    uid: str
    uri: str | None = None
    link: str | None = None
    mode: str = "normal"


class ModeBody(BaseModel):
    mode: str


@app.get("/api/state")
def api_state():
    with state_lock:
        snap = {
            "now": dict(state["now"]),
            "learn": time.time() < state["learn_until"],
            "learn_remaining": max(0, int(state["learn_until"] - time.time())),
            "last_scanned": dict(state["last_scanned"]) if state["last_scanned"] else None,
            "stats": dict(state["stats"]),
        }
    snap["playlists"] = load_playlists()
    snap["cards"] = load_cards()
    return snap


@app.get("/api/stats")
def api_stats():
    if stats_db is None:
        raise HTTPException(503, "Statistika jos nije spremna")
    return {
        "totals": stats_db.totals(),
        "top_tracks": stats_db.top_tracks(10),
        "top_artists": stats_db.top_artists(10),
        "top_genres": stats_db.top_genres(10),
    }


@app.post("/playlists")
def add_playlist(body: LinkBody):
    kind, sid = parse_link(body.link)
    uri = f"spotify:{kind}:{sid}"
    try:
        name = fetch_name(kind, sid)
    except spotipy.SpotifyException as e:
        if e.http_status == 404 and body.name and body.name.strip():
            name = body.name.strip()
            log(f"Plejlista {sid}: metapodaci nedostupni (404), rucni naziv '{name}'")
        elif e.http_status == 404:
            raise HTTPException(422,
                "Spotify ne dozvoljava API pristup svojim plejlistama "
                "(This is..., Daily Mix...). Unesi naziv rucno pa sacuvaj.")
        else:
            raise HTTPException(400, f"Spotify ne prepoznaje link: {e}")
    except Exception as e:
        raise HTTPException(400, f"Spotify ne prepoznaje link: {e}")
    pls = load_playlists()
    if any(p["uri"] == uri for p in pls):
        raise HTTPException(409, "Ta plejlista je vec dodata")
    pls.append({"name": name, "uri": uri, "order": len(pls)})
    save_playlists(pls)
    publish_playlists()
    return {"ok": True, "name": name, "uri": uri, "type": kind}


@app.delete("/playlists/{index}")
def delete_playlist(index: int):
    pls = load_playlists()
    if not 0 <= index < len(pls):
        raise HTTPException(404, "Nepostojeci indeks")
    removed = pls.pop(index)
    save_playlists(pls)
    publish_playlists()
    return {"ok": True, "removed": removed["name"]}


@app.post("/playlists/reorder")
def reorder_playlists(body: ReorderBody):
    pls = load_playlists()
    if sorted(body.order) != list(range(len(pls))):
        raise HTTPException(400, "order mora biti permutacija svih indeksa")
    save_playlists([pls[i] for i in body.order])
    publish_playlists()
    return {"ok": True}


@app.post("/cards/learn")
def start_learn():
    set_learn(True)
    return {"ok": True, "timeout": LEARN_TIMEOUT_S}


@app.post("/cards")
def add_card(body: CardBody):
    uid = body.uid.strip().upper()
    if not re.fullmatch(r"[0-9A-F]{8,20}", uid):
        raise HTTPException(400, "UID mora biti hex string (8-20 znakova)")
    if body.mode not in MODES:
        raise HTTPException(400, f"mode mora biti jedan od {MODES}")
    if body.uri:
        match = next((p for p in load_playlists() if p["uri"] == body.uri), None)
        if not match:
            raise HTTPException(400, "URI nije medju dodatim plejlistama")
        kind, uri, name = body.uri.split(":")[1], body.uri, match["name"]
    elif body.link:
        kind, uri, name = parse_and_validate_link(body.link)
    else:
        raise HTTPException(400, "Posalji 'uri' (postojeca plejlista) ili 'link'")
    cards = load_cards()
    cards[uid] = {"uri": uri, "name": name, "type": kind, "mode": body.mode}
    save_cards(cards)
    set_learn(False)
    return {"ok": True, "uid": uid, "name": name}


@app.patch("/cards/{uid}")
def update_card_mode(uid: str, body: ModeBody):
    if body.mode not in MODES:
        raise HTTPException(400, f"mode mora biti jedan od {MODES}")
    cards = load_cards()
    uid = uid.strip().upper()
    if uid not in cards:
        raise HTTPException(404, "Nepoznata kartica")
    cards[uid]["mode"] = body.mode
    save_cards(cards)
    return {"ok": True, "uid": uid, "mode": body.mode}


@app.delete("/cards/{uid}")
def delete_card(uid: str):
    cards = load_cards()
    uid = uid.strip().upper()
    if uid not in cards:
        raise HTTPException(404, "Nepoznata kartica")
    removed = cards.pop(uid)
    save_cards(cards)
    return {"ok": True, "removed": removed.get("name")}


if os.path.isdir(DIST_DIR):
    app.mount("/", StaticFiles(directory=DIST_DIR, html=True), name="dashboard")
else:
    @app.get("/")
    def no_dashboard():
        return {"info": "dashboard nije izbildovan - pokreni: cd dashboard && npm run build"}


def main():
    global cfg, controller, mqtt_client, stats_db

    cfg = load_config()
    log("Autorizacija na Spotify...")
    controller = SpotifyController(cfg)
    stats_db = StatsDB(STATS_PATH)
    log(f"Statistika: {STATS_PATH}")

    cover_port = int(cfg["mqtt"].get("cover_port", "8765"))
    try:
        start_cover_server(cover_port)
    except OSError as e:
        log(f"UPOZORENJE: cover server nije podignut (port {cover_port} zauzet?): {e}")

    mqtt_client = make_mqtt(cfg)
    host = cfg["mqtt"]["host"]
    port = int(cfg["mqtt"]["port"])
    log(f"Povezivanje na MQTT {host}:{port} ...")
    mqtt_client.connect(host, port, keepalive=60)
    mqtt_client.loop_start()

    threading.Thread(target=poll_loop, daemon=True).start()

    dash_port = int(cfg["server"]["dashboard_port"]) if cfg.has_section("server") else 8080
    log(f"Dashboard na http://0.0.0.0:{dash_port}")
    uvicorn.run(app, host="0.0.0.0", port=dash_port, log_level="warning")


if __name__ == "__main__":
    main()
