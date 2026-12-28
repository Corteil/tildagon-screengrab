"""Every page, drawn with Pillow in the three colour sets and with the hints for a badge and a keyboard:
fails if text leaves the round screen, runs into other text or had to be shortened.
Pictures of them: python3 tests/render.py FOLDER [SHOT.png]"""
import math
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image, ImageDraw, ImageFont
import ui_test as t

sg, look = t.sg, t.sg.look
OUT = sys.argv[1] if len(sys.argv) > 1 else None
PHOTO = Image.open(sys.argv[2]).convert("RGB") if len(sys.argv) > 2 else Image.new("RGB", (240, 240), (120, 110, 90))
K, FONT = 2, "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"     # as wide as the badge's
MOST = 119                  # the glass


class Ctx:
    CENTER, MIDDLE, LEFT = "m", "mid", "l"

    def __init__(self):
        self.im = Image.new("RGB", (240 * K, 240 * K)); self.d = ImageDraw.Draw(self.im, "RGBA")
        self.font_size, self.text_align, self.line_width = 10, "m", 1
        self.path, self.at, self.c, self.boxes, self.more = [], (0, 0), (255,) * 4, [], []

    def _p(self, x, y): return ((x + 120) * K, (y + 120) * K)
    def _f(self): return ImageFont.truetype(FONT, round(self.font_size * K))
    def text_width(self, s): return self._f().getlength(s) / K
    def rgb(self, *c): return self.rgba(*c, 1)
    def rgba(self, *c): self.c = tuple(round(255 * v) for v in c); return self
    def begin_path(self): self.path, self.more = [], []; return self
    def close_path(self): return self
    def move_to(self, x, y): self.at = (x, y); self.path = [(x, y)]; return self
    def line_to(self, x, y): self.path.append((x, y)); return self
    def rectangle(self, x, y, w, h):
        if len(self.path) == 4: self.more.append(self.path)     # several in one path, as a QR code's rows are
        self.path = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]; return self
    def arc(self, x, y, r, a, b, _):
        self.path += [(x + r * math.cos(a + (b - a) * i / 90), y + r * math.sin(a + (b - a) * i / 90)) for i in range(91)]
        return self
    def fill(self):
        for path in self.more + [self.path] * (len(self.path) > 1):
            (x0, y0), (x1, y1) = self._p(*path[0]), self._p(*path[2])
            if len(path) == 4: self.d.rectangle((x0, y0, x1 - 1, y1 - 1), fill=self.c)
            else: self.d.polygon([self._p(*p) for p in path], fill=self.c)
        self.more = []
        if len(self.path) == 3:
            xs, ys = zip(*self.path); self.boxes.append([min(xs), min(ys), max(xs), max(ys), "an arrow"])
        self.path = []; return self
    def stroke(self): self.d.line([self._p(*p) for p in self.path], fill=self.c, width=round(self.line_width * K)); return self
    def clip(self): return self
    def save(self): return self
    def restore(self): return self
    def image(self, path, *a):
        w, h = PHOTO.size; m = min(w, h)
        self.im.paste(PHOTO.crop(((w - m) // 2, (h - m) // 2, (w + m) // 2, (h + m) // 2)).resize(self.im.size)); return self
    def text(self, s):
        w, h = self.text_width(s), self.font_size * .72
        x = self.at[0] - (w / 2 if self.text_align == "m" else 0)
        self.boxes.append([x, self.at[1] - h / 2, x + w, self.at[1] + h / 2, s])
        self.d.text(self._p(x, self.at[1]), s, font=self._f(), fill=self.c, anchor="lm"); return self


def check(name, c):
    out = []
    for i, (x0, y0, x1, y1, s) in enumerate(c.boxes):
        if max(math.hypot(x, y) for x in (x0, x1) for y in (y0, y1)) > MOST:
            out.append("%s: %r leaves the screen" % (name, s))
        if ".." in s[:-2] + "x" or s.endswith(".."):
            out.append("%s: %r was shortened" % (name, s))
        for b in c.boxes[:i]:
            if x0 < b[2] and b[0] < x1 and y0 < b[3] and b[1] < y1:
                out.append("%s: %r runs into %r" % (name, s, b[4]))
    return out


def screens(keyboard, colours):
    r = t.Rig()
    a = r.a
    t.SETTINGS["app_colours"] = colours
    look.load()
    a.inputs.keyboard = keyboard
    titles = {"flash": "Badge", "sdcard_5": "MUSIC (5)", "sdcard_6_1": "BLUE (6_1)", "sdcard_6_2": "Card 6_2"}
    a._title = lambda name: titles[name]
    a._tname, a._card_pref = "sdcard_6_1", "sdcard_6_1"

    def shot(name):
        c = Ctx(); a.draw(c); return name, c
    yield shot("main")
    a._tname = "flash"; yield shot("main-badge")
    a._failed = True; yield shot("main-failed"); a._failed = False; a._tname = "sdcard_6_1"
    a._web = t.FakeWeb(); a._tl_on, a._tl_count = True, 1037; yield shot("main-busy")
    a._go("lapse"); yield shot("lapse-on")
    a._web, a._tl_on = None, False
    a._interval_s = 1800
    for a._row in (0, 1): yield shot("lapse-%d" % a._row)
    a._go("settings"); a._delay_s = 60
    for a._row in range(len(sg.SETTINGS)): yield shot("settings-%d" % a._row)
    a._go("web"); a._web_net, a._web_portal = "hotspot", False
    for a._row in range(len(sg.WEBROWS)): yield shot("web-%d" % a._row)
    a._web, a._web_pin = t.FakeWeb(), "482163"
    a.web_url, a.name_live = lambda: "http://192.168.8.157", lambda: True
    yield shot("web-on")
    a._go("connect"); yield shot("connect")
    a.name_live = lambda: False; yield shot("connect-restart")
    a._web_pin = None; yield shot("connect-no-pin")
    a._web_ap = ("Tildagon-ab12", "K7MWQ4HX"); a._web_pin = "482163"; a.web_url = lambda: "http://192.168.4.1"; yield shot("hotspot")
    a._web_portal = True; a._web_ap = ("Tildagon-ab12", "swamp-worms-mommy-wormy"); yield shot("hotspot-words")
    a._go("join"); yield shot("join")
    a._go("signin"); a._web.qr_token = "k3Jd9sQxk3Jd9sQx"; yield shot("signin")
    a._web.qr_valid = lambda: False; yield shot("code-old")
    a._web.signins = 1; yield shot("signed-in")
    a._web = a._web_ap = None
    a._stor = [("flash", "/x", 3, 100 << 10), ("sdcard_5", "/y", 0, 7 << 30), ("sdcard_6_1", "/z", 1024, 28 << 30), ("sdcard_6_2", "/w", 24, 3 << 20)]
    a._go("cards")
    for a._ssel in range(4): yield shot("cards-%d" % a._ssel)
    a._tname, a._ssel = "sdcard_6_2", 3; yield shot("cards-low")
    a._tname, a._ssel = "sdcard_6_1", 0
    names = ["shot_%04d_20261228-%02d15%02d.png" % (i, i % 24, i % 60) for i in range(1024, 1000, -1)]
    a._files = names[:3]; a._go("files")
    for a._lrow in range(5): yield shot("badge-%d" % a._lrow)
    a._ssel, a._files = 2, names
    for a._lrow in (0, 9, 23): yield shot("files-%d" % a._lrow)
    a._files = []; yield shot("files-none")
    a._files = names; a._go("view"); a._ui_ms = 9; a._fsel = 3; yield shot("view")
    a._ui_ms = 0; yield shot("view-clear")
    a._go("menu")
    for a._msel in range(3): yield shot("menu-%d" % a._msel)
    a._ask("one"); yield shot("ask-one")
    a._sure = True; yield shot("ask-one-yes")
    a._files = names[:6]; a._ask("all"); yield shot("ask-all")
    a._queue, a._moved, a._moving = [1], 2, 6; yield shot("moving"); a._queue = []
    a._unsupported = True; yield shot("firmware"); a._unsupported = False
    a._stor[2:3] = [a._stor[2]]
    r.done()


def messages():
    """The longest messages, by themselves: they are meant to be over a page."""
    for i, text in enumerate(("Set Save to to a card", "Can't show it: blank, or not enough memory", "Not saved. Use a to z, 0 to 9 and -",
                              "No Wi-Fi. Join it in the badge's settings", "Moved 1024 to BLUE (6_1)")):
        c = Ctx(); look.message(c, text, "WARN"); yield "message-%d" % i, c


if __name__ == "__main__":
    bad, count = [], 0
    for n, colours in enumerate(look.SETS):
        for keyboard in (False, True):
            for name, c in list(screens(keyboard, colours)) + list(messages()):
                bad += check("%s %s%s" % (colours, name, " keyboard" if keyboard else ""), c)
                count += 1
                if OUT:
                    os.makedirs(OUT, exist_ok=True)
                    m = Image.new("L", c.im.size); ImageDraw.Draw(m).ellipse((0, 0, 479, 479), fill=255)
                    im = Image.new("RGB", c.im.size, (245, 245, 247)); im.paste(c.im, (0, 0), m)
                    im.save("%s/%d%d-%s.png" % (OUT, n, keyboard, name))
    print("\n".join(bad) or "ALL %d SCREENS FIT" % count)
    sys.exit(1 if bad else 0)
