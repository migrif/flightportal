"""Settings and crash log kept in the board's internal memory (NVM).

NVM is used rather than a file because CIRCUITPY is read-only to code while
the board is plugged into a computer.
"""
import json
import os
from microcontroller import nvm

_MAGIC = b"FP1"
_SETTINGS_AT = 0
_LOG_AT = 4096
_MAX = 2048

DEFAULTS = {
    "bounds": "-44.0,172.0,-43.5,173.0",
    "poll": 220,        # seconds between OpenSky requests (400 credits/day free)
    "show": 10,         # seconds each aircraft stays on screen
    "speed": 20,        # animation milliseconds per pixel
    "c1": 0xEE82EE,
    "c2": 0x4B0082,
    "c3": 0xFFA500,
    "leds": True,
    "home": "",         # "lat,lon" for the radar, "" for the middle of the area
    "direction": True,  # aircraft cross the screen the way they are flying
    "arrows": True,     # heading and climb arrows
    "altcolour": True,  # altitude coloured warm (low) to cool (high)
    "details": True,    # airline and type take turns with the callsign
    "variety": True,    # separate propeller and rescue helicopter animations
    "corner": True,     # small airline logo on the flight page
    "logos": False,     # full-screen airline logo after the animation
    "radar": True,      # radar page after the last aircraft
}
_SWITCHES = ("leds", "direction", "arrows", "altcolour", "details", "variety", "corner", "logos", "radar")
_LIMITS = {"poll": (30, 3600), "show": (3, 60), "speed": (5, 100),
           "c1": (0, 0xFFFFFF), "c2": (0, 0xFFFFFF), "c3": (0, 0xFFFFFF)}


def _read(at):
    if bytes(nvm[at:at + 3]) != _MAGIC:
        return None
    size = nvm[at + 3] << 8 | nvm[at + 4]
    if size > _MAX:
        return None
    try:
        return json.loads(bytes(nvm[at + 5:at + 5 + size]).decode())
    except (ValueError, UnicodeError):
        return None


def _write(at, value):
    data = json.dumps(value).encode()
    if len(data) > _MAX:
        raise ValueError("too big to store")
    nvm[at:at + 5 + len(data)] = _MAGIC + bytes((len(data) >> 8, len(data) & 255)) + data


def parse_bounds(text):
    """'south,west,north,east' -> list of floats, or ValueError."""
    try:
        parts = [float(p) for p in str(text).split(",")]
    except ValueError:
        raise ValueError("bounds must be numbers")
    if len(parts) != 4:
        raise ValueError("bounds needs 4 numbers")
    south, west, north, east = parts
    if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
        raise ValueError("bounds must be south,west,north,east")
    return parts


def clean(changes):
    """Validate a dict of settings from the web page. Raises ValueError."""
    result = {}
    for key, value in changes.items():
        if key == "bounds":
            parse_bounds(value)
            result[key] = str(value).replace(" ", "")[:80]
        elif key == "home":
            value = str(value).replace(" ", "")
            if value.strip(","):
                try:
                    parts = [float(p) for p in value.split(",")]
                except ValueError:
                    parts = ()
                if len(parts) != 2 or not (-85 <= parts[0] <= 85 and -180 <= parts[1] <= 180):
                    raise ValueError("home must be latitude,longitude")
                result[key] = value[:40]
            else:
                result[key] = ""
        elif key in _SWITCHES:
            result[key] = bool(value)
        elif key in _LIMITS:
            low, high = _LIMITS[key]
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise ValueError(key + " must be a number")
            if not low <= value <= high:
                raise ValueError("%s must be %d to %d" % (key, low, high))
            result[key] = value
    return result


def load():
    config = dict(DEFAULTS)
    # settings.toml gives the starting values; the web page overrides them.
    if os.getenv("bounds_box"):
        config["bounds"] = os.getenv("bounds_box")
    config["leds"] = str(os.getenv("status_leds", "True")).lower() in ("true", "1", "yes", "on")
    saved = _read(_SETTINGS_AT)
    if isinstance(saved, dict):
        try:
            config.update(clean(saved))
        except ValueError as e:
            print("Ignoring saved settings:", e)
    return config


def save(config):
    _write(_SETTINGS_AT, config)


def load_log():
    log = _read(_LOG_AT)
    return log if isinstance(log, dict) else {"boots": 0, "errors": 0, "last": ""}


def save_log(log):
    _write(_LOG_AT, log)
