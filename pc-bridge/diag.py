import configparser, os, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import spotipy
from spotipy.oauth2 import SpotifyOAuth

BASE = os.path.dirname(os.path.abspath(__file__))
cfg = configparser.ConfigParser(); cfg.read(os.path.join(BASE, "config.ini"), encoding="utf-8")
auth = SpotifyOAuth(
    client_id=cfg["spotify"]["client_id"],
    client_secret=cfg["spotify"]["client_secret"],
    redirect_uri=cfg["spotify"]["redirect_uri"],
    scope="user-modify-playback-state user-read-playback-state",
    cache_path=os.path.join(BASE, ".cache"),
    open_browser=False,
)
sp = spotipy.Spotify(auth_manager=auth)

print("=== UREDJAJI (Spotify Connect) ===")
devs = sp.devices().get("devices", [])
if not devs:
    print("  (nijedan uredjaj nije vidljiv - librespot mozda ne radi ili nije prijavljen)")
for d in devs:
    print(f"  name='{d['name']}'  type={d['type']}  active={d['is_active']}  vol={d.get('volume_percent')}  id={d['id']}")

print("\n=== TRENUTNA REPRODUKCIJA ===")
pb = sp.current_playback()
if not pb:
    print("  (nista se ne reprodukuje / nema aktivnog uredjaja)")
else:
    dev = pb.get("device", {})
    item = pb.get("item") or {}
    print(f"  aktivni uredjaj: '{dev.get('name')}' (vol={dev.get('volume_percent')})")
    print(f"  svira: {pb.get('is_playing')}")
    print(f"  pesma: {item.get('name')}")
