"""Everything drawn on the 64x32 panel."""
import math
import random
import time

import adafruit_display_text.label
import bitmaptools
import displayio
import terminalio
from adafruit_matrixportal.matrix import Matrix

import sprites

WIDTH = 64
HEIGHT = 32
KM_PER_DEGREE = 111.32

display = Matrix(bit_depth=4).display  # 16 levels per colour, for logos and altitude colours

ARROWS = ((
    "....#....",
    "...###...",
    "..#####..",
    ".#######.",
    "...###...",
    "...###...",
    "...###...",
    "...###...",
    ".........",
), (
    ".........",
    "...#####.",
    ".....###.",
    "....####.",
    "...###.#.",
    "..###..#.",
    ".###.....",
    "..#......",
    ".........",
))
CLIMB = ("..#..", ".###.", "#####", "..#..", "..#..", "..#..", "..#..")
DEGREE = ("###", "#.#", "###")

# Altitude in feet -> colour, warm when low and cool when high
ALTITUDES = ((0, 0xFF2000), (3000, 0xFF8000), (10000, 0xFFE000),
             (20000, 0x00FF40), (30000, 0x00C0FF), (40000, 0x8060FF))
# Callsign prefix -> name of the logo in sprites.CORNER_LOGOS and /logos
LOGOS = {"ANZ": "ANZ", "JST": "JST", "UAE": "UAE", "QFA": "QFA", "QLK": "QFA"}
INK = {".": 0, "#": 1, "+": 2, "o": 3}


def altitude_colour(feet):
    low_at, low = ALTITUDES[0]
    for high_at, high in ALTITUDES[1:]:
        if feet < high_at:
            part = max(0, feet - low_at) / (high_at - low_at)
            colour = 0
            for shift in (16, 8, 0):
                a = low >> shift & 255
                b = high >> shift & 255
                colour |= int(a + (b - a) * part) << shift
            return colour
        low_at, low = high_at, high
    return low


def bright_colour():
    """Random colour with one channel full on and one off, so never murky."""
    channels = [255, random.randint(0, 255), 0]
    order = random.choice(((0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0)))
    return channels[order[0]] << 16 | channels[order[1]] << 8 | channels[order[2]]


def paint(bitmap, art, turns=0, flip=False):
    """Copy text artwork into a bitmap, turned clockwise by quarter turns."""
    bitmap.fill(0)
    last = len(art) - 1
    for y, row in enumerate(art):
        for x, char in enumerate(row):
            if char == ".":
                continue
            px, py = (len(row) - 1 - x if flip else x), y
            for _ in range(turns):
                px, py = last - py, px
            bitmap[px, py] = INK[char]


def paint_heading(bitmap, pair, heading):
    """Paint north / north-east artwork facing the nearest of 8 directions."""
    eighth = int(heading / 45 + 0.5) % 8
    paint(bitmap, pair[eighth % 2], eighth // 2)


def logo_name(callsign):
    """Name of the airline's logo, or None."""
    return LOGOS.get(callsign[:3]) if callsign[3:4].isdigit() else None


def tile(width, height, x=0, y=0, colours=2):
    bitmap = displayio.Bitmap(width, height, colours)
    palette = displayio.Palette(colours)
    palette.make_transparent(0)
    return bitmap, palette, displayio.TileGrid(bitmap, pixel_shader=palette, x=x, y=y)


class Screen:
    def __init__(self, config, feed):
        self.config = config
        self.feed = feed

        self.text = displayio.Group()
        self.labels = []
        for y in (4, 15, 25):
            label = adafruit_display_text.label.Label(terminalio.FONT, text="")
            label.x = 1
            label.y = y
            self.labels.append(label)
            self.text.append(label)
        # The font has no degree sign or arrows, so they are drawn
        self.degree, self.degree_ink, self.degree_tile = tile(3, 3, y=21)
        paint(self.degree, DEGREE)
        self.climb, self.climb_ink, self.climb_tile = tile(5, 7, y=12)
        self.arrow, self.arrow_ink, self.arrow_tile = tile(9, 9, x=55, y=11)
        self.corner, corner_ink, self.corner_tile = tile(12, 10, x=52, colours=4)
        corner_ink[1] = 0xFFFFFF
        corner_ink[2] = 0xE60000
        corner_ink[3] = 0xFF5A00
        self.extras = (self.degree_tile, self.climb_tile, self.arrow_tile, self.corner_tile)
        for extra in self.extras:
            extra.hidden = True
            self.text.append(extra)

        self.sprite, self.sprite_ink, self.sprite_tile = tile(16, 16, colours=4)
        self.sky = displayio.Group()
        self.sky.append(self.sprite_tile)

        self.map, self.map_ink, map_tile = tile(WIDTH, HEIGHT, colours=32)
        self.map_ink[1] = 0x003010  # ring
        self.map_ink[2] = 0x00A030  # sweep
        self.map_ink[3] = 0xFFFFFF  # home
        self.radar_group = displayio.Group()
        self.radar_group.append(map_tile)
        self.frame = displayio.Bitmap(WIDTH, HEIGHT, 32)  # drawn here first: no flicker
        self.sweep = 0

    def show_text(self, *lines):
        for i, label in enumerate(self.labels):
            label.color = self.config["c%d" % (i + 1)]
            label.text = lines[i] if i < len(lines) else ""
        for extra in self.extras:
            extra.hidden = True
        display.root_group = self.text

    def show_flight(self, flight):
        height = "%dft" % flight["alt"]
        speed = "%dkt" % flight["speed"]
        heading = flight["heading"]
        if heading is not None:
            speed += " %d" % heading
        self.show_text(flight["callsign"], height, speed)
        if self.config["altcolour"]:
            self.labels[1].color = altitude_colour(flight["alt"])
        if heading is not None:
            self.degree_tile.x = 1 + 6 * len(speed)
            self.degree_ink[1] = self.config["c3"]
            self.degree_tile.hidden = False
        logo = logo_name(flight["callsign"])
        if self.config["corner"] and logo:
            paint(self.corner, sprites.CORNER_LOGOS[logo])
            self.corner_tile.hidden = False
        if self.config["arrows"]:
            if heading is not None:
                paint_heading(self.arrow, ARROWS, heading)
                self.arrow_ink[1] = self.config["c3"]
                self.arrow_tile.hidden = False
            if flight["climb"]:
                paint(self.climb, CLIMB if flight["climb"] > 0 else tuple(reversed(CLIMB)))
                self.climb_ink[1] = 0x00FF00 if flight["climb"] > 0 else 0xFF4000
                self.climb_tile.x = 2 + 6 * len(height)
                self.climb_tile.hidden = False

    def set_title(self, title):
        if self.labels[0].text != title:
            self.labels[0].text = title

    def fly_past(self, kind, heading):
        """Animate an aircraft crossing the panel."""
        if not self.config["direction"] or heading is None:
            heading = 270  # right to left
        if not self.config["variety"]:
            kind = {"prop": "jet", "rescue": "helicopter"}.get(kind, kind)
        ink = self.sprite_ink
        body = bright_colour()
        flicker = 0xFF0000 if kind == "jet" else 0x909090
        if kind in ("helicopter", "rescue"):
            # Drawn from the side, so they only fly left or right
            heading = 90 if 0 < heading < 180 else 270
            paint(self.sprite, sprites.RESCUE if kind == "rescue" else sprites.HELICOPTER,
                  flip=heading == 90)
            half_height = 5
            if kind == "rescue":
                body = 0xFF0000
        else:
            paint_heading(self.sprite, sprites.PROP if kind == "prop" else sprites.JET, heading)
            half_height = 7
        ink[1] = body
        ink[3] = 0xFFFFFF
        across = math.sin(math.radians(heading))
        down = -math.cos(math.radians(heading))
        # Pixels from the middle of the panel until fully out of sight
        reach = int(min((WIDTH // 2 + 9) / max(abs(across), 0.01),
                        (HEIGHT // 2 + 9) / max(abs(down), 0.01))) + 1
        tile_grid = self.sprite_tile
        display.root_group = self.sky
        for step in range(-reach, reach + 1):
            tile_grid.x = int(WIDTH // 2 - 8 + across * step + 0.5)
            tile_grid.y = int(HEIGHT // 2 - half_height + down * step + 0.5)
            ink[2] = flicker if step // (6 if kind == "jet" else 2) % 2 else 0
            self.feed()
            time.sleep(self.config["speed"] / 1000)

    def show_logo(self, callsign):
        """Show the airline's full-screen logo. Returns False if there is none."""
        name = logo_name(callsign)
        if not name:
            return False
        # Read straight from the drive, so it takes almost no memory
        picture = displayio.OnDiskBitmap("/logos/" + name + ".bmp")
        group = displayio.Group()
        group.append(displayio.TileGrid(picture, pixel_shader=picture.pixel_shader))
        display.root_group = group
        return True

    def draw_radar(self, flights, seconds_old):
        """One frame of the radar: home in the middle, north up.

        Positions are moved along each aircraft's heading since the last update.
        """
        south, west, north, east = [float(v) for v in self.config["bounds"].split(",")]
        if self.config["home"]:
            home_lat, home_lon = [float(v) for v in self.config["home"].split(",")]
        else:
            home_lat, home_lon = (south + north) / 2, (west + east) / 2
        x_km = KM_PER_DEGREE * math.cos(math.radians(home_lat))
        # Scale so the whole search area fits
        scale = max(0.05,
                    max(abs(west - home_lon), abs(east - home_lon)) * x_km / 31,
                    max(abs(south - home_lat), abs(north - home_lat)) * KM_PER_DEGREE / 15)
        bitmap = self.frame
        bitmap.fill(0)
        bitmaptools.draw_circle(bitmap, 32, 16, 15, 1)
        self.sweep = (self.sweep + 5) % 360
        angle = math.radians(self.sweep)
        bitmaptools.draw_line(bitmap, 32, 16, int(32 + 14 * math.sin(angle)),
                              int(16 - 14 * math.cos(angle)), 2)
        for x, y in ((32, 16), (31, 16), (33, 16), (32, 15), (32, 17)):
            bitmap[x, y] = 3
        for i, flight in enumerate(flights):
            if flight["lat"] is None:
                continue
            moved = flight["speed"] * 1.852 * seconds_old / 3600
            way = math.radians(flight["heading"] or 0)
            x = int(32 + ((flight["lon"] - home_lon) * x_km + moved * math.sin(way)) / scale)
            y = int(16 - ((flight["lat"] - home_lat) * KM_PER_DEGREE + moved * math.cos(way)) / scale)
            if 0 <= x < WIDTH - 1 and 0 <= y < HEIGHT - 1:
                slot = 4 + i
                if self.config["altcolour"]:
                    self.map_ink[slot] = altitude_colour(flight["alt"])
                else:
                    self.map_ink[slot] = 0xFFFFFF
                bitmap[x, y] = bitmap[x + 1, y] = bitmap[x, y + 1] = bitmap[x + 1, y + 1] = slot
        bitmaptools.blit(self.map, bitmap, 0, 0)
        display.root_group = self.radar_group
