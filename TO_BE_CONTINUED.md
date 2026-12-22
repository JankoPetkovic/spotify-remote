# TO BE CONTINUED

## Gde je projekat stao

- **v1** radi: daljinski (tasteri, enkoder, displej sa omotom, LED statusi) + librespot i bridge kao Windows servisi.
- **v1.1** radi: plejliste i pesme kroz meni, RFID kartice (normal / shuffle / reverse), React dashboard, statistika slusanja.
- **Migracija na Linux/Docker** je pripremljena (`docker/MIGRACIJA.md`), ali nije izvedena.

## Sitni dugovi (pre v2)

- [ ] Ukljuciti log za `SpotifyBridge` NSSM servis (AppStdout / AppStderr).
- [ ] Proveriti `mosquitto` Windows servis: 22.12.2026. bio je prikazan kao zaustavljen, iako je broker slusao na 1883.
- [ ] Posle izmene `librespot-wrapper.ps1` (lozinka se sada cita iz `config.ini`): `Restart-Service Librespot` i proveriti log.
- [ ] Izvesti Docker migraciju i proveriti zvuk kroz VM.

## v2: bezicni daljinski na bateriju

Cilj: uredjaj radi bez kabla, nedeljama izmedju punjenja, i budi se na pritisak tastera.

### Faza 1 — merenje potrosnje

Pre bilo kakvog dizajna napajanja izmeriti struju (multimetar ili USB metar):
aktivno sa WiFi-jem, mirovanje, deep sleep. Od toga zavisi kapacitet baterije i panela.

### Faza 2 — deep sleep (moze i na USB napajanju)

- Posle npr. 60 s neaktivnosti: objaviti status, ugasiti displej i RC522, `esp_deep_sleep_start()`.
- Budjenje: `ext1` na tasterima (GPIO4–6). Na ESP32-S3 su RTC pinovi GPIO0–21,
  pa mogu da bude i MENU (7) i taster enkodera (3).
- Posle budjenja je to novi boot: stanje se vraca iz retained MQTT poruka.
  Poslednju plejlistu i poziciju u meniju cuvati u `RTC_DATA_ATTR`.
- Taster kojim je uredjaj probudjen treba odmah i da izvrsi komandu
  (`esp_sleep_get_ext1_wakeup_status()`), poslati je cim se MQTT poveze.
- Ubrzati WiFi povezivanje: zapamtiti BSSID i kanal, po potrebi staticki IP.
- RFID kartica **ne moze** da probudi uredjaj u ovoj postavci: prvo taster, pa kartica.

Potrosaci koji kvare deep sleep:

| Potrosac | Resenje |
|---|---|
| Displej (backlight je fiksno na VCC) | P-MOSFET na VCC displeja; posle paljenja ponovo `tft.init()` |
| RC522 | isti MOSFET ili soft power-down; paziti da SPI linije ne napajaju ugasen modul |
| WS2812 na plocici | trosi i kad je ugasena; izmeriti, pa odluciti da li je skidati |
| LDO i ostalo na plocici | izmeriti; cilj od ~20 uA mozda nije dostizan na gotovoj plocici |

Gotovo kad: uredjaj zaspi sam, taster ga budi i komanda prodje za par sekundi.

### Faza 3 — baterija

- LiPo ili 18650 (sa zastitom), punjac **CN3065** (radi sa solarnim panelom, ne TP4056).
- LDO sa malom sopstvenom potrosnjom: MCP1700 ili HT7333. Proveriti da li pokriva
  WiFi vrhove struje (ostaviti kondenzator 470 uF ili veci).
- **MAX17048** fuel gauge na I2C (GPIO17/18): procenat baterije na displeju i u dashboard-u.
- Nova MQTT tema, npr. `spotify/remote/battery` (retained).

### Faza 4 — solarno punjenje

- Panel 5–6 V na CN3065. Velicinu racunati iz izmerene dnevne potrosnje;
  unutrasnje svetlo daje vrlo malo, racunati na prozor.

### Faza 5 — dodaci

- **5 tastera za plejliste.** Plan je bio resistor ladder na GPIO14, ali GPIO14 je
  na **ADC2**, koji se sudara sa WiFi-jem, a ADC1 pinovi (GPIO1–10) su svi zauzeti.
  Predlog: I/O ekspander (PCF8574) na istoj I2C magistrali kao MAX17048.
  Ako tasteri treba da bude uredjaj, INT liniju ekspandera vezati na slobodan RTC pin.
- **Auto-brightness** (BH1750 na I2C): ima smisla tek kad backlight moze da se
  kontrolise, sto na GMT020 trazi modifikaciju ili drugi displej.
- **Buzzer / vibracija** kao potvrda komande i skenirane kartice.
- **Progress bar pesme:** peta linija u `nowplaying` poruci (progress i trajanje),
  ESP sam pomera traku izmedju poruka. Ne zavisi od hardvera, moze odmah.

### Faza 6 — lemljena verzija i kutija

- Perfboard ili PCB, SPI na 80 MHz, 3D stampana kutija sa mestom za karticu i panel.

## Predlog redosleda

1. Sitni dugovi i progress bar (samo softver).
2. Merenje, pa deep sleep.
3. Baterija i fuel gauge.
4. Solarno, dodaci, kutija.
