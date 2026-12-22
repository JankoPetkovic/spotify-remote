#!/usr/bin/env python3
import configparser, os
import spotipy
from spotipy.oauth2 import SpotifyOAuth

BASE = os.path.dirname(os.path.abspath(__file__))
cfg = configparser.ConfigParser()
cfg.read(os.path.join(BASE, "config.ini"), encoding="utf-8")

auth = SpotifyOAuth(
    client_id=cfg["spotify"]["client_id"],
    client_secret=cfg["spotify"]["client_secret"],
    redirect_uri=cfg["spotify"]["redirect_uri"],
    scope="user-modify-playback-state user-read-playback-state",
    cache_path=os.path.join(BASE, ".cache"),
    open_browser=True,
)
sp = spotipy.Spotify(auth_manager=auth)
me = sp.me()
print(f"OK, autorizovan kao: {me.get('display_name')} ({me.get('id')})")
print("Token upisan u .cache. Sada mozes pokrenuti bridge servis.")
