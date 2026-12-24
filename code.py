import gc
import os
import random
import time

import adafruit_connection_manager
import adafruit_requests
import board
import busio
import microcontroller
import neopixel
from adafruit_esp32spi import adafruit_esp32spi
from digitalio import DigitalInOut
from microcontroller import watchdog as w
from watchdog import WatchDogMode

import aircraft
import store
from screen import Screen, display
from webgui import WebGui

w.timeout = 16
w.mode = WatchDogMode.RESET

OPENSKY_URL = "https://opensky-network.org/api/states/all"
MAX_AIRCRAFT = 25
LOGO_SECONDS = 2.5
MAX_FAILURES = 5  # restart the board after this many failures in a row

# OpenSky state vector indices
OPENSKY_HEX = 0
OPENSKY_CALLSIGN = 1
OPENSKY_LON = 5
OPENSKY_LAT = 6
OPENSKY_ALT = 7
OPENSKY_ON_GROUND = 8
OPENSKY_VELOCITY = 9
OPENSKY_HEADING = 10
OPENSKY_CLIMB = 11


def now():
    # Whole milliseconds: time.monotonic() loses precision after days of uptime
    return time.monotonic_ns() // 1_000_000


class ESP_SPIcontrol(adafruit_esp32spi.ESP_SPIcontrol):
    """ESP32 that keeps the watchdog fed and the radar moving while it is busy.

    Opening a secure connection blocks for about 5 seconds. Feeding stops at the
    deadline, so a real hang still resets the board.
    The name must stay: adafruit_connection_manager identifies radios by it.
    """
    deadline = 0
    while_busy = None  # called about 20 times a second during long waits

    def allow(self, seconds):
        w.feed()
        self.deadline = now() + seconds * 1000

    def _wait_for_ready(self):
        start = last = now()
        while self._ready.value:
            t = now()
            if t - start > 15_000:
                raise TimeoutError("WiFi chip not responding")
            if t - last > 50:
                last = t
                if t < self.deadline:
                    w.feed()
                if self.while_busy:
                    self.while_busy()


config = store.load()
log = store.load_log()
log["boots"] += 1
store.save_log(log)

radio = ESP_SPIcontrol(busio.SPI(board.SCK, board.MOSI, board.MISO), DigitalInOut(board.ESP_CS),
              DigitalInOut(board.ESP_BUSY), DigitalInOut(board.ESP_RESET))
status_light = neopixel.NeoPixel(board.NEOPIXEL, 1, brightness=0.2)

session = None
web = None
screen = Screen(config, w.feed)
flights = []          # dicts made by update_flights()
fetched_at = 0
credits_left = None
limited_until = 0     # OpenSky quota used up until this time
next_poll = 0
failures = 0
test_animation = None
state = "Starting"

LED = {"red": (255, 0, 0), "green": (0, 255, 0), "yellow": (255, 255, 0)}


def set_led(name):
    status_light[0] = LED[name] if config["leds"] else (0, 0, 0)


# --- Web page ---

def get_status():
    gc.collect()  # so the memory figure is what is really free
    return {
        "state": state,
        "flights": flights,
        "credits": credits_left,
        "limited": max(0, (limited_until - now()) // 1000),
        "next": max(0, (next_poll - now()) // 1000),
        "uptime": now() // 1000,
        "memory": gc.mem_free(),
        "log": log,
        "config": config,
    }


def handle_post(path, values):
    global next_poll, test_animation
    if path == "/api/settings":
        changes = store.clean(values)
        new_area = changes.get("bounds", config["bounds"]) != config["bounds"]
        config.update(changes)
        store.save(config)
        set_led("green")
        if new_area:
            flights.clear()
            next_poll = limited_until
        else:
            next_poll = max(limited_until, min(next_poll, now() + config["poll"] * 1000))
        return {"ok": True}
    if path == "/api/test":
        if values.get("kind") not in ("jet", "prop", "helicopter", "rescue", "radar",
                                      "ANZ", "JST", "UAE", "QFA"):
            raise ValueError("unknown animation")
        test_animation = values["kind"]
        return {"ok": True}
    return None


def wait(seconds, tick=None):
    """Pause while serving the web page. Runs animations asked for on the page.

    tick(milliseconds so far) is called about 20 times a second.
    """
    global test_animation
    radio.allow(15)
    if not radio.is_connected:
        raise ConnectionError("WiFi lost")
    start = now()
    while now() - start < seconds * 1000:
        radio.allow(15)
        web.poll()
        if test_animation:
            kind, test_animation = test_animation, None
            previous = display.root_group
            if kind == "radar":
                for _ in range(100):
                    radar_frame()
                    w.feed()
            elif screen.show_logo(kind + "1"):
                for _ in range(int(LOGO_SECONDS * 10)):
                    w.feed()
                    time.sleep(0.1)
            else:
                screen.fly_past(kind, random.randrange(0, 360, 45))
            display.root_group = previous
        if tick:
            tick(now() - start)
        time.sleep(0.05)
    w.feed()


def radar_frame(_=0):
    screen.draw_radar(flights, (now() - fetched_at) // 1000)


# --- Network ---

def connect():
    """Restart the ESP32 and join WiFi. The web page is off until start_web()."""
    global session, web
    set_led("yellow")
    adafruit_connection_manager.connection_manager_close_all(release_references=True)
    session = web = None
    gc.collect()
    radio.allow(60)
    radio.reset()
    print("Connecting to WiFi...")
    radio.connect_AP(os.getenv("CIRCUITPY_WIFI_SSID"), os.getenv("CIRCUITPY_WIFI_PASSWORD"))
    session = adafruit_requests.Session(
        adafruit_connection_manager.get_radio_socketpool(radio),
        adafruit_connection_manager.get_radio_ssl_context(radio))
    set_led("green")


def start_web():
    global web
    radio.allow(15)
    web = WebGui(adafruit_connection_manager.get_radio_socketpool(radio), radio,
                 get_status, handle_post)
    print("Web page: http://" + radio.ipv4_address)


def fetch_states():
    """Ask OpenSky for aircraft. Returns None when the daily quota is used up."""
    global credits_left, limited_until
    south, west, north, east = config["bounds"].split(",")
    url = "%s?lamin=%s&lomin=%s&lamax=%s&lomax=%s" % (OPENSKY_URL, south, west, north, east)
    with session.get(url, headers={"Accept": "application/json"}, timeout=10) as response:
        status = response.status_code
        headers = response.headers
        if status == 429:
            try:
                seconds = int(headers.get("x-rate-limit-retry-after-seconds", 900))
            except ValueError:
                seconds = 900
            seconds = min(max(seconds, 60), 86400)
            limited_until = now() + seconds * 1000
            credits_left = 0
            print("OpenSky quota used up, retrying in", seconds, "s")
            return None
        if status != 200:
            raise RuntimeError("OpenSky status %d" % status)
        try:
            credits_left = int(headers.get("x-rate-limit-remaining"))
        except (TypeError, ValueError):
            credits_left = None
        return response.json().get("states") or []


def update_flights():
    global state, next_poll, fetched_at
    radio.allow(60)
    states = fetch_states()
    if states is None:
        flights.clear()
        state = "OpenSky daily limit reached"
        next_poll = limited_until
        return
    found = []
    lookups_ok = True
    for s in states:
        if s[OPENSKY_ON_GROUND]:
            continue
        if len(found) >= MAX_AIRCRAFT:
            break
        callsign = (s[OPENSKY_CALLSIGN] or "").strip() or "Unknown"
        type_code = ""
        rescue = False
        if lookups_ok:
            try:
                radio.allow(30)
                type_code, rescue = aircraft.lookup(session, s[OPENSKY_HEX])
            except (OSError, RuntimeError, ValueError) as e:
                # The lookup is optional: carry on without it this time
                print("Type lookup failed:", e)
                lookups_ok = False
        climb = s[OPENSKY_CLIMB] or 0  # metres per second
        heading = s[OPENSKY_HEADING]
        found.append({
            "callsign": callsign,
            "alt": int((s[OPENSKY_ALT] or 0) * 3.28084),
            "speed": int((s[OPENSKY_VELOCITY] or 0) * 1.94384),
            "heading": None if heading is None else int(heading) % 360,
            "climb": 1 if climb > 1.5 else -1 if climb < -1.5 else 0,
            "type": type_code,
            "kind": aircraft.classify(type_code, rescue, callsign),
            "airline": aircraft.airline(callsign),
            "lat": s[OPENSKY_LAT],
            "lon": s[OPENSKY_LON],
        })
    del states
    # Free the sockets for the web server; the ESP32 only has a few
    adafruit_connection_manager.connection_manager_close_all()
    gc.collect()
    flights[:] = found
    fetched_at = now()
    state = "Running"
    next_poll = now() + config["poll"] * 1000
    print(len(found), "aircraft,", credits_left, "credits left, memory", gc.mem_free())


def show_flights():
    if not flights:
        if limited_until > now():
            minutes = (limited_until - now()) // 60000 + 1
            screen.show_text("API limit", "retry in", "%dh %02dm" % (minutes // 60, minutes % 60))
        else:
            screen.show_text()
        wait(2)
        return
    for flight in list(flights):
        screen.fly_past(flight["kind"], flight["heading"])
        if config["logos"] and screen.show_logo(flight["callsign"]):
            wait(LOGO_SECONDS)
        screen.show_flight(flight)
        titles = [flight["callsign"]]
        if config["details"]:
            titles += [t for t in (flight["airline"], flight["type"]) if t]
        turn = config["show"] * 1000 // len(titles) + 1
        wait(config["show"], lambda ms: screen.set_title(titles[min(ms // turn, len(titles) - 1)]))
        if now() >= next_poll or flight not in flights:
            return  # time for fresh data, or the area was changed
    if config["radar"]:
        wait(config["show"], radar_frame)


def record_error(e):
    global state
    state = "Recovering: %s %s" % (type(e).__name__, e)
    print(state)
    log["errors"] += 1
    log["last"] = state[12:160]
    # Limit writes: internal memory wears out after many thousands
    if log["errors"] < 20 or log["errors"] % 20 == 0:
        store.save_log(log)


# --- Main ---
while True:
    try:
        if now() >= next_poll:
            # The ESP32 hangs if a browser connects while it opens a secure
            # connection, so fetch with the web server off. Only a restart of
            # the ESP32 stops the server.
            if config["radar"] and flights:
                radio.while_busy = radar_frame
            try:
                connect()
                update_flights()
            finally:
                radio.while_busy = None
            start_web()
            failures = 0
            if flights:
                screen.show_text(str(len(flights)) + " Aircraft", "in Area")
                wait(3)
        elif web is None:
            connect()
            start_web()
        show_flights()
    except Exception as e:  # keep running whatever goes wrong
        w.feed()
        failures += 1
        record_error(e)
        if failures >= MAX_FAILURES:
            print("Too many failures, restarting")
            store.save_log(log)
            microcontroller.reset()
        set_led("red")
        web = None  # reconnect from scratch
        next_poll = max(next_poll, now() + 30_000)
        for _ in range(failures * 5):
            w.feed()
            time.sleep(1)
