#!/usr/bin/env python3

import json
import sqlite3
import threading
import time
from collections import Counter

SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks(
    track_id     TEXT PRIMARY KEY,
    title        TEXT NOT NULL,
    artists_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS artists(
    artist_id   TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    genres_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plays(
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id TEXT NOT NULL,
    ts       INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_plays_track ON plays(track_id);
"""


class StatsDB:
    def __init__(self, path):
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def has_artist(self, artist_id):
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM artists WHERE artist_id = ?", (artist_id,)).fetchone()
        return row is not None

    def upsert_artist(self, artist_id, name, genres):
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO artists(artist_id, name, genres_json) "
                "VALUES(?, ?, ?)",
                (artist_id, name, json.dumps(genres, ensure_ascii=False)))
            self._conn.commit()

    def record_play(self, track_id, title, artists):
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO tracks(track_id, title, artists_json) "
                "VALUES(?, ?, ?)",
                (track_id, title, json.dumps(artists, ensure_ascii=False)))
            self._conn.execute(
                "INSERT INTO plays(track_id, ts) VALUES(?, ?)",
                (track_id, int(time.time())))
            self._conn.commit()

    def totals(self):
        with self._lock:
            plays = self._conn.execute("SELECT COUNT(*) FROM plays").fetchone()[0]
            tracks = self._conn.execute(
                "SELECT COUNT(DISTINCT track_id) FROM plays").fetchone()[0]
        return {"plays": plays, "unique_tracks": tracks}

    def top_tracks(self, limit=10):
        with self._lock:
            rows = self._conn.execute(
                "SELECT t.title, t.artists_json, COUNT(*) AS c "
                "FROM plays p JOIN tracks t ON p.track_id = t.track_id "
                "GROUP BY p.track_id ORDER BY c DESC, t.title LIMIT ?",
                (limit,)).fetchall()
        return [{"title": title,
                 "artist": ", ".join(a["name"] for a in json.loads(aj)),
                 "count": c}
                for title, aj, c in rows]

    def _plays_per_track(self):
        with self._lock:
            return self._conn.execute(
                "SELECT t.artists_json, COUNT(*) FROM plays p "
                "JOIN tracks t ON p.track_id = t.track_id GROUP BY p.track_id"
            ).fetchall()

    def top_artists(self, limit=10):
        counter = Counter()
        for artists_json, plays in self._plays_per_track():
            for a in json.loads(artists_json):
                if a.get("name"):
                    counter[a["name"]] += plays
        return [{"name": n, "count": c} for n, c in counter.most_common(limit)]

    def top_genres(self, limit=10):
        with self._lock:
            genre_map = {aid: json.loads(gj) for aid, gj in self._conn.execute(
                "SELECT artist_id, genres_json FROM artists").fetchall()}
        counter = Counter()
        for artists_json, plays in self._plays_per_track():
            seen = set()
            for a in json.loads(artists_json):
                for g in genre_map.get(a.get("id"), []):
                    if g not in seen:
                        seen.add(g)
                        counter[g] += plays
        return [{"name": n, "count": c} for n, c in counter.most_common(limit)]
