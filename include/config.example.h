#pragma once

#define WIFI_SSID      "UPISI_WIFI_IME"
#define WIFI_PASSWORD  "UPISI_WIFI_LOZINKU"

#define MQTT_HOST      "192.168.1.100"
#define MQTT_PORT      1883
#define MQTT_USER      "esp32"
#define MQTT_PASSWORD  "UPISI_MQTT_LOZINKU"

#define DEVICE_NAME    "Janko-PCPlayer"
#define TOPIC_COMMAND  "spotify/command"
#define TOPIC_STATUS   "spotify/remote/status"
#define TOPIC_PC_STATUS "spotify/pc/status"
#define TOPIC_NOWPLAYING "spotify/nowplaying"
#define TOPIC_COVER    "spotify/cover"
#define COVER_PORT     8765

#define TOPIC_PLAYLISTS    "spotify/playlists"
#define TOPIC_CMD_PLAYLIST "spotify/cmd/playlist"
#define TOPIC_CARD_LEARN   "spotify/card/learn"
#define TOPIC_CARD_SCANNED "spotify/card/scanned"
#define TOPIC_CARD_RESULT  "spotify/card/result"
#define TOPIC_CMD_TRACKS   "spotify/cmd/tracks"
#define TOPIC_TRACKS       "spotify/tracks"
#define TOPIC_CMD_TRACK    "spotify/cmd/track"
