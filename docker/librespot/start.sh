#!/bin/sh
set -u

TOPIC="spotify/pc/status"
MQTT_HOST="${MQTT_HOST:-127.0.0.1}"
MQTT_USER="${MQTT_USER:?MQTT_USER nije postavljen}"
MQTT_PASS="${MQTT_PASS:?MQTT_PASS nije postavljen}"

log() { echo "[wrapper $(date -Iseconds)] $*"; }

pub() {
    mosquitto_pub -h "$MQTT_HOST" -p 1883 -u "$MQTT_USER" -P "$MQTT_PASS" \
                  -t "$TOPIC" -m "$1" -r
}

until pub waiting; do
    log "MQTT broker jos nije dostupan, cekam..."
    sleep 2
done
log "MQTT status -> waiting"

log "Cekam ALSA zvucnu kartu..."
until aplay -l 2>/dev/null | grep -q '^card'; do
    sleep 2
done
log "Zvucna karta spremna: $(aplay -l | grep '^card' | head -1)"

librespot --name Janko-PCPlayer --bitrate 320 \
          --backend alsa --device default \
          --zeroconf-port 62082 --cache /cache &
PID=$!
log "librespot pokrenut (PID $PID)."

trap 'kill "$PID" 2>/dev/null; pub waiting; exit 0' TERM INT

sleep 3
if ! kill -0 "$PID" 2>/dev/null; then
    log "librespot je odmah izasao!"
    pub waiting
    exit 1
fi
pub ready
log "MQTT status -> ready"

wait "$PID"
CODE=$?
log "librespot izasao (exit $CODE)."
pub waiting
exit $CODE
