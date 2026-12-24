# flightportal-opensky

Displays live details of planes flying overhead on an Adafruit MatrixPortal M4 and 64x32 RGB LED matrix. When a plane enters your configured bounding box, a small plane animation flies across the display, followed by the callsign, altitude, speed and heading for each aircraft. Multiple planes are cycled through one by one, with a count shown first.

> Based on the original [flightportal](https://github.com/smartbutnot/flightportal) project by smartbutnot. This version updates it to use the OpenSky Network API (FlightRadar24 no longer works on embedded clients) and targets CircuitPython 10.

https://user-images.githubusercontent.com/103124527/206902629-1f31bd41-d8a8-415e-a35a-625efb20b3d6.MOV

*Video shows the original version, sped up — speeds and delays are all configurable in code.py*

The display images below are drawn from pixels read back from the board, using sample flights.

---

## What's different from the original

- **OpenSky Network API** instead of FlightRadar24 (FR24's HTTPS endpoint is no longer compatible with the ESP32 co-processor on the MatrixPortal)
- **CircuitPython 10** compatibility — uses `display.root_group` instead of the removed `display.show()`
- **Multiple planes** — cycles through all airborne aircraft in your bounding box, showing a count first
- **Configuration via `settings.toml`** instead of the old `secrets.py` format
- **Watchdog improvements** — feeds the watchdog during all long operations to prevent unexpected resets
- **Web page** — change settings and see live flights from a browser on your network
- **Aircraft animations** — jets, propeller aircraft, helicopters and rescue helicopters each look different, and fly the way they are really heading
- **Mini radar** — all aircraft plotted around your home
- **Runs unattended** — stays within the OpenSky daily quota, and recovers from network and data errors
- **ESP32 auto-recovery** — automatically resets and reconnects the ESP32 co-processor if it becomes unresponsive

---

## Hardware

1. [Adafruit MatrixPortal M4](https://www.adafruit.com/product/4745)
2. P4 64x32 RGB matrix panel — available from Aliexpress
3. [3D printed case](https://www.thingiverse.com/thing:5701517)
4. [Adafruit acrylic diffuser](https://www.adafruit.com/product/4749)
5. 6x M3 screws, approximately 8mm long
6. Optional: [Uglu dashes](https://www.protapes.com/products/uglu-600-dashes-sheets) to secure the diffuser

---

## Setup

### 1. Prep the MatrixPortal

Follow the [official Adafruit guide](https://learn.adafruit.com/adafruit-matrixportal-m4/prep-the-matrixportal) to get CircuitPython installed.

### 2. Update ESP32 firmware and bootloader

This is important — old firmware causes connection instability:

- Update the ESP32 co-processor firmware to **1.7.7 or later**
- Update the MatrixPortal bootloader to **4.0 or later** if you experience ESP32 crashes

### 3. Install libraries

Copy the following into the `/lib` folder on your CIRCUITPY drive. Get them from the [CircuitPython library bundle](https://circuitpython.org/libraries) — make sure the bundle version matches your CircuitPython version.

```
adafruit_connection_manager.mpy
adafruit_display_text/
adafruit_esp32spi/
adafruit_matrixportal/
adafruit_requests.mpy
```

### 4. Configure settings.toml

Create a `settings.toml` file in the root of your CIRCUITPY drive:

```toml
CIRCUITPY_WIFI_SSID = "your_wifi_network"
CIRCUITPY_WIFI_PASSWORD = "your_wifi_password"

# Bounding box for OpenSky: lamin,lomin,lamax,lomax
# (south lat, west lon, north lat, east lon)
# Example below is roughly Christchurch, NZ
bounds_box = "-44.0,172.0,-43.0,173.0"

# Enable or disable the status NeoPixel LED
status_leds = "True"
```

> **Bounds box format:** OpenSky expects `lamin,lomin,lamax,lomax` — that's south latitude first, then west longitude, then north latitude, then east longitude. Getting this wrong will return no results.

### 5. Copy the code

Copy these to the root of your CIRCUITPY drive, `code.py` last:

```
aircraft.py
index.html
screen.py
sprites.py
store.py
types.txt
webgui.py
logos/
code.py
```

It will start running automatically.

---

## Web page

![Web page listing aircraft in the area, with buttons to try the animations and logos](images/web-page.png)

The board prints its address on the serial console when it starts, for example `Web page: http://192.168.1.50`. Open it from any device on the same network. Reserve the address in your router so it does not change.

Settings saved there are kept in the board's internal memory and override `settings.toml` (WiFi details always come from `settings.toml`). The page has no password, so anyone on your network can use it. It is off for about 15 seconds at each update, because the WiFi chip cannot take visitors while it opens a secure connection.

---

## Display layout

![Flight pages for Air New Zealand, Jetstar, Emirates and QantasLink](images/flight-pages.png)

| Row | Shows | Example |
|-----|-------|---------|
| 1 | Callsign, taking turns with airline and aircraft type | `ANZ681`, `Air NZ`, `A320` |
| 2 | Altitude, climb or descend arrow, heading arrow | `35975ft` |
| 3 | Speed and heading | `480kt 217°` |

Air New Zealand, Jetstar, Emirates and Qantas flights show a small airline logo in the top right corner. A full-screen logo before each flight can be switched on too. To add an airline, add its callsign prefix to `LOGOS` in `screen.py`, a 12x10 logo to `CORNER_LOGOS` in `sprites.py`, and a 64x32 indexed-colour BMP to `logos/`.

![Full-screen logos for Air New Zealand, Jetstar, Emirates and Qantas](images/logos.png)

Altitude is coloured from red (low) through yellow and green to blue (high).

Jets, propeller aircraft, helicopters and rescue helicopters each have their own animation:

![Jet, propeller aircraft, helicopter and rescue helicopter animations](images/animations.png)

After the last aircraft a radar page shows them all, north up, with home as the white cross. It is scaled to fit your search area. Between updates, aircraft are moved along their last known heading, so radar positions are estimates. Set your home position on the web page; otherwise the middle of the search area is used.

<img src="images/radar.png" width="400" alt="Radar page with home in the middle and four aircraft">

Each of these can be switched off on the web page.

When multiple planes are found, a count is shown first (e.g. `3 planes nearby`) then each plane cycles through with its own animation.

---

## Configuration

Use the web page. Defaults are in `DEFAULTS` at the top of `store.py`.

---

## OpenSky API rate limits

Anonymous use of OpenSky allows 400 credits a day. An area up to 25 square degrees costs 1 credit per request, so the default of 220 seconds between updates uses about 393 a day. If the quota runs out, the display shows how long until it retries.

## Aircraft detection

Types and owners come from [hexdb.io](https://hexdb.io). `types.txt` lists the ICAO type codes of helicopters and jets; other known types count as propeller aircraft. If the type is unknown, New Zealand `ZK-H..` and `ZK-I..` registrations count as helicopters.

A helicopter counts as a rescue helicopter when its owner or callsign matches the lists at the top of `aircraft.py`. Airline names are there too.

---

## Troubleshooting

**ESP32 not responding**
Update the ESP32 firmware to 1.7.7+ and the bootloader to 4.0+. The script will automatically reset and reconnect the ESP32 if it becomes unresponsive.

**No planes showing**
Check your `bounds_box` coordinates are in the correct order (`lamin,lomin,lamax,lomax`). Verify your box at: `https://opensky-network.org/api/states/all?lamin=<lamin>&lomin=<lomin>&lamax=<lamax>&lomax=<lomax>`

**`AttributeError: .show(x) removed`**
You are on CircuitPython 9 or later. This version of the code already uses `root_group` so make sure you have the latest `code.py`.

**`TypeError: unsupported types for __add__: 'str', 'NoneType'`**
Your `settings.toml` is missing or has a formatting issue. Make sure the file is in the root of CIRCUITPY and all four entries are present.


Disclosure. ClaudeCode was used for this project & reademe.
