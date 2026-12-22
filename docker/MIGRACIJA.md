# Migracija PC backend-a na Ubuntu VM (Docker)

Cilj: sve sto sada radi na Windows PC-u kao NSSM servisi (Mosquitto,
app.py bridge, librespot) podici na laptopu, u Ubuntu VM-u, kroz Docker.

Sta se prenosi i cime:

| Windows sada                          | VM posle                                |
|---------------------------------------|-----------------------------------------|
| Mosquitto servis, C:\mosquitto-config | `mosquitto` kontejner (eclipse-mosquitto:2) |
| SpotifyBridge servis (app.py)         | `bridge` kontejner (python:3.12-slim)   |
| Librespot servis + librespot-wrapper.ps1 | `librespot` kontejner + start.sh (isti waiting/ready protokol) |
| C:\mosquitto-config\passwd            | vec kopiran u docker/mosquitto/passwd   |
| C:\librespot-cache\credentials.json   | vec kopiran u docker/data/librespot-cache/ |
| pc-bridge/.cache (spotipy token)      | putuje sa projektom (bind mount)        |

Auth NE treba raditi ponovo: spotipy token (.cache) i librespot
credentials.json se prenose kao fajlovi.

---

## Faza 1 — VM na laptopu

1. Instaliraj **VirtualBox** (https://www.virtualbox.org).
   NE Hyper-V: Hyper-V ne daje emulovanu zvucnu kartu Linux gostu,
   a zvuk nam je cela poenta.
2. Skini **Ubuntu Server 24.04 LTS** ISO (server, bez desktopa — laksi je,
   sve ide preko SSH).
3. Nova VM: 2 CPU, 2-4 GB RAM, 20 GB disk.
4. **Settings -> Network -> Adapter 1: NAT** + port forwarding pravila.
   ESP32/telefon gadjaju IP LAPTOPA, VirtualBox prosledjuje ka VM-u
   (default NAT IP gosta je 10.0.2.15). Pravila (VM ugasena):

   ```powershell
   & "C:\Program Files\Oracle\VirtualBox\VBoxManage.exe" modifyvm "ImeVM" `
       --natpf1 "ssh,tcp,,2222,10.0.2.15,22" `
       --natpf1 "mqtt,tcp,,1883,10.0.2.15,1883" `
       --natpf1 "dashboard,tcp,,8080,10.0.2.15,8080" `
       --natpf1 "cover,tcp,,8765,10.0.2.15,8765"
   ```

   Isto se moze kroz GUI: Settings -> Network -> Adapter 1 (NAT) ->
   Advanced -> Port Forwarding. Ako VM vec radi, umesto modifyvm koristi
   `controlvm "ImeVM" natpf1 "..."` (primenjuje se odmah).

   Zeroconf/mDNS discovery kroz NAT NE radi — svejedno, jer se
   credentials.json prenosi pa librespot ne zavisi od discovery-ja.

   **Windows Firewall na laptopu** mora da propusti te portove inbound
   (VirtualBox NAT slusa na host interfejsu; admin PowerShell na laptopu):

   ```powershell
   New-NetFirewallRule -DisplayName "Spotify VM (VirtualBox NAT)" `
       -Direction Inbound -Protocol TCP -LocalPort 1883,8080,8765,2222 `
       -Action Allow
   ```

   Proveri i da laptop vec ne koristi te portove:
   `netstat -ano | findstr ":1883 :8080 :8765"` (mora biti prazno).
5. **Settings -> Audio: enabled**, Host Audio Driver = Default,
   Controller = Intel HD Audio.
6. Instaliraj Ubuntu (OpenSSH server ukljuci tokom instalacije).

## Faza 2 — Ubuntu priprema + PRVO test zvuka

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y alsa-utils

# TEST ZVUKA PRE SVEGA OSTALOG (fazni pristup!):
aplay -l                 # mora da izlista bar jednu "card"
speaker-test -t wav -c 2 # mora da se cuje iz zvucnika LAPTOPA (Ctrl+C za kraj)
```

Ako se nista ne cuje — stani tu i resi audio (VirtualBox Audio settings,
`alsamixer` unmute) pre nego sto nastavis. Sve ostalo zavisi od ovoga.

Docker:

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER   # pa se izloguj/uloguj
```

Fiksiraj IP LAPTOPA (ne VM-a — VM je iza NAT-a i spolja je nevidljiva):
na ruteru napravi DHCP rezervaciju za MAC adresu laptopa. ESP32 i
pregledac gadjaju IP laptopa, VirtualBox forwarding vodi dalje ka VM-u.

## Faza 3 — prenos projekta

Na Windows PC-u zapakuj projekat BEZ smeca:

```powershell
# iz foldera projekta:
Compress-Archive -Path src,include,pc-bridge,docker,platformio.ini `
                 -DestinationPath spotify-vm.zip -Force
```

(node_modules i .pio ne treba — dashboard/dist je vec izbildovan i ulazi
u pc-bridge.)

Prebaci na VM i raspakuj:

```bash
# port 2222 na laptopu je NAT forward ka SSH-u (22) u VM-u
scp -P 2222 spotify-vm.zip korisnik@LAPTOP_IP:~
ssh -p 2222 korisnik@LAPTOP_IP
sudo apt install -y unzip && unzip spotify-vm.zip -d ~/SpotifyPlayer
```

**Jedina izmena konfiguracije** — na VM kopiji (ne na Windows originalu!)
u `pc-bridge/config.ini` promeni MQTT host, jer bridge sada gadja
mosquitto kontejner po imenu servisa:

```ini
[mqtt]
host = mosquitto
```

## Faza 4 — podizanje stack-a

```bash
cd ~/SpotifyPlayer/docker
docker compose up -d --build
# librespot se builduje iz Rust izvora — prvi put traje 10-15 min
docker compose logs -f
```

Provere, redom (svaka mora da prodje pre sledece):

```bash
# 1. broker radi i auth radi — testiraj SA DRUGE masine (npr. Windows PC)
#    preko IP-a laptopa, da proveris i NAT forwarding i firewall:
docker run --rm -it eclipse-mosquitto:2 mosquitto_sub \
  -h LAPTOP_IP -u janko -P 'MQTT_LOZINKA' -t 'spotify/#' -v
#    -> treba da vidis retained poruke (spotify/pc/status itd.)

# 2. bridge: otvori http://LAPTOP_IP:8080 u pregledacu -> dashboard
#    i http://LAPTOP_IP:8765/cover -> binarni fajl (posle prve pesme)

# 3. librespot: u logu "Using audio device" i "MQTT status -> ready";
#    na telefonu u Spotify Connect listi se vidi "Janko-PCPlayer"
docker compose logs librespot

# 4. pusti pesmu sa telefona -> zvuk iz laptopa
```

VAZNO: dok testiras, na Windows PC-u ugasi njegov librespot, da se dva
"Janko-PCPlayer" ne bi tukla oko istih kredencijala (admin PowerShell):

```powershell
Stop-Service Librespot
```

## Faza 5 — ESP32

U `include/config.h` promeni:

```c
#define MQTT_HOST "LAPTOP_IP"   // IP laptopa (DHCP rezervacija); NAT vodi ka VM-u
```

(WIFI_SSID ostaje isti ako je laptop na istoj mrezi; promeni ako nije.)
Reflash: `pio run -t upload`. LED ponasanje ostaje isto — zuto treperenje
dok librespot kontejner ceka zvuk/boot, zelena kad je spremno, jer VM
wrapper (start.sh) objavljuje isti `spotify/pc/status` protokol.

## Faza 6 — penzionisanje Windows servisa

Tek kad SVE na VM-u radi end-to-end (admin PowerShell):

```powershell
Stop-Service Librespot, SpotifyBridge, mosquitto
Set-Service Librespot     -StartupType Disabled
Set-Service SpotifyBridge -StartupType Disabled
Set-Service mosquitto     -StartupType Disabled
```

(Disabled, ne uninstall — lako se vrati ako zatreba.)

VM podesi da se auto-startuje sa laptopom: VirtualBox
`VBoxManage startvm "ImeVM" --type headless` u Windows Task Scheduler
(trigger: at logon), ili rucno kad zatreba.

---

## Poznati rizici / napomene

- **Zvuk kroz VirtualBox** je najslabija karika (emulovana kartica).
  Ako zvuk secka: u VM podesi veci ALSA buffer, ili u VirtualBox-u
  probaj drugi Host Audio Driver. Zato je test zvuka Faza 2, ne Faza 5.
- **mDNS preko zicano-bezicne granice rutera ne prolazi** (poznato od
  ranije) — ali posto se `credentials.json` prenosi, librespot se na
  Spotify kaci direktno i zeroconf discovery uopste nije neophodan za
  postojecu sesiju.
- **stats.db** putuje sa pc-bridge folderom (WAL fajlovi se mogu
  ignorisati; zatvori Windows servis pre zip-ovanja da se WAL isprazni).
- **Tajne u docker/ folderu** (passwd, credentials.json, compose env
  lozinka): ako projekat ikad ode na git, dodati `docker/data/` i
  `docker/mosquitto/passwd` u .gitignore.
- Firewall na Ubuntu (ufw) je po default-u iskljucen; ako ga ukljucis:
  `sudo ufw allow 1883,8080,8765/tcp` (+ 22 za SSH).
