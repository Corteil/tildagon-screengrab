"""
Screengrab for the Tildagon badge.

Launch once and press F/CANCEL to send it to the background (or switch on
"Start at boot" in the settings), then hold LEFT and RIGHT together in any app to
save the current screen as a PNG named shot_<number>_<YYYYMMDD-HHMMSS>.png.
The stamp is UTC (the clock is set over NTP when Wi-Fi is up); with no clock a
random UUID stands in as the unique reference.

Shots go to a mounted storage card when there is one: any top-level mount of
at least 256 KiB (found from the mount table, so the port and mount name
don't matter), and the menu can pin one when several are mounted. Otherwise
they go to /screenshots on the badge (oldest are deleted to keep
MAX_INTERNAL).

The pages: Screengrabs (cards, their shots, one shot and its menu), Time-lapse, Web
page (its settings, then the address and QR codes) and Settings. LEFT and RIGHT
act when they are let go, because together they take a shot. Inside, and for
the web page, the badge's own storage is "flash" and a card is its mount name;
on the screen they are "Badge" and the card's own name.

The frame comes from display.get_framebuffer() (240x240 RGB565,
byte-swapped) and is written by pngenc.py as a compressed PNG, which the
viewer then draws straight from the file with ctx.image().

Button events normally only reach the focused app, so this registers its
handlers against an always-focused stand-in object instead of the app.

License: MIT
"""
import gc
import math
import os
import time

import app
import display
import settings
import vfs

from app_components.dialog import TextDialog

from events.input import BUTTON_TYPES, ButtonDownEvent, ButtonUpEvent
from events.keyboard import KEYBOARD_BUTTONS
from system.eventbus import eventbus
from system.scheduler.events import RequestForegroundPushEvent
from system.notification.events import ShowNotificationEvent

from . import inputs, look, sdcards
from .pngenc import write_png

W = H = 240
COMBO = ("LEFT", "RIGHT")
MIN_CARD_BYTES = 256 << 10  # smaller mounts (hexpansion EEPROMs, ~8 KB) aren't storage
NOT_CARDS = ("/gallery_ram",)  # Gallery's disk in memory: big enough, but gone when Gallery closes
INTERNAL_DIR = "/screenshots"
MAX_INTERNAL = 6
SLACK = 16384  # free space to leave on the filesystem
VIEW_UI_MS = 3000
CLOCK_OK_YEAR = 2024  # the RTC reads 2000 until something sets it
NTP_RETRY_MS = 300000

AUTOSTART_KEY = "screengrab_autostart"  # read by the /boot.py snippet, default off
QUIT_KEY = "screengrab_cancel_quits"  # F/CANCEL quits instead of backgrounding
AUTOMOVE_KEY = "screengrab_automove"  # move flash shots onto a card as soon as one is mounted
MASK_KEY = "screengrab_mask"  # black out the corners outside the round display
CARD_KEY = "screengrab_card"  # where new shots go: "flash", a mount name like "sdcard_1", or unset = auto
DELAY_KEY = "screengrab_delay"  # seconds to wait after LEFT+RIGHT before grabbing; 0 = at once
INTERVAL_KEY = "screengrab_interval"  # seconds between time-lapse shots
DELAYS = (0, 1, 2, 3, 5, 10, 15, 20, 30, 60)
INTERVALS = (1, 2, 3, 5, 10, 15, 20, 30, 45, 60, 120, 300, 600, 1800, 3600)
NOTIFY_DELAY_S = 5  # a "grab in N s" banner lasts ~3 s, so only show it if it will be gone

WEB_PIN_KEY = "screengrab_web_pin"  # ask for a PIN, default on
WEB_NET_KEY = "screengrab_web_net"  # "wifi" (join the usual network) or "hotspot" (the badge makes its own)
WEB_IDLE_KEY = "screengrab_web_idle"  # minutes without a request before it switches itself off; 0 = never
WEB_AP_KEY = "screengrab_web_appass"  # the hotspot password, made once so phones can remember it
NAME_KEY = "screengrab_web_name"  # the badge's network name: <name>.local on your Wi-Fi
DEFAULT_NAME = "tildagon"
NAME_ALLOWED = "abcdefghijklmnopqrstuvwxyz0123456789-"
NAME_MAX = 24
WEB_PORTAL_KEY = "screengrab_web_portal"  # hotspot: redirect phones' connectivity checks to the page (default on)
WEB_WORDS_KEY = "screengrab_web_words"  # make that password from four short words instead of 8 characters
WEB_IDLES = (0, 1, 5, 10, 30, 60)
SHOT_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-."
FREE_REFRESH_MS = {"flash": 120000}  # statvfs on the badge flash takes ~700 ms; cards are instant

MENU = ("Screengrabs", "Time-lapse", "Web page", "Settings")
SETTINGS = ("Save to", "Delay", "Round mask", "Move to card", "Start at boot", "F key", "Colours")
LAPSE = ("One every", "Round mask")
WEBROWS = ("Ask for a PIN", "Network", "Turn off after", "Name", "Password")
ROW_Y = (-61, -33, -5, 23, 51)
SAY_MS = 2500
LOW_CARD, LOW_BADGE = 5 << 20, 200 << 10  # less free than this is worth showing
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


try:
    from errno import ENOSPC
except ImportError:  # pragma: no cover
    ENOSPC = 28


def _errno(e):
    """The error number of an OSError, or None (MicroPython keeps it in args[0])."""
    n = getattr(e, "errno", None)
    if n is None and e.args and isinstance(e.args[0], int):
        n = e.args[0]
    return n


def _uuid4():
    b = bytearray(os.urandom(16))
    b[6] = b[6] & 0x0F | 0x40  # version 4
    b[8] = b[8] & 0x3F | 0x80  # RFC 4122 variant
    h = "".join("%02x" % x for x in b)
    return "%s-%s-%s-%s-%s" % (h[:8], h[8:12], h[12:16], h[16:20], h[20:])


def _stamp():
    t = time.localtime()
    if t[0] >= CLOCK_OK_YEAR:
        return "%04d%02d%02d-%02d%02d%02d" % t[:6]
    return _uuid4()  # no clock: a unique reference instead (the UUID of urn:uuid:...)


def valid_name(name):
    """A hostname: lowercase letters, digits and hyphens, not starting or ending with one."""
    return (isinstance(name, str) and 1 <= len(name) <= NAME_MAX and not name.startswith("-") and not name.endswith("-")
            and all(c in NAME_ALLOWED for c in name))


try:
    import network

    # The name the badge came up with. The firmware's mDNS responder takes it once, when Wi-Fi first
    # connects, so a name changed later only becomes <name>.local after the next restart.
    _BOOT_NAME = network.hostname()
except Exception:  # pragma: no cover
    _BOOT_NAME = None


def _wifi_qr(ssid, password):
    """The text a phone's camera understands as "join this Wi-Fi network"."""
    def esc(s):
        return "".join("\\" + c if c in '\\;,":' else c for c in s)

    return "WIFI:T:WPA;S:%s;P:%s;;" % (esc(ssid), esc(password))


def _fmt_bytes(n):
    if n >= 1 << 30:
        return "%.1f GB" % (n / (1 << 30))
    if n >= 1 << 20:
        return "%d MB" % (n >> 20)
    return "%d KB" % (n >> 10)


def _fmt_secs(n):
    if n == 0:
        return "off"
    if n >= 3600 and n % 3600 == 0:
        return "%d h" % (n // 3600)
    if n >= 60 and n % 60 == 0:
        return "%d min" % (n // 60)
    return "%d s" % n


def _short(name):
    """shot_0008_20261024-170312.png -> '0008  24 Oct 17:03'."""
    num, _, rest = name[5:-4].partition("_")
    if len(rest) == 15 and rest[8] == "-" and rest[4:6].isdigit() and 1 <= int(rest[4:6]) <= 12:
        return "%s  %d %s %s:%s" % (num, int(rest[6:8]), MONTHS[int(rest[4:6]) - 1], rest[9:11], rest[11:13])
    return num + "  " + rest[:8] if rest else num  # a UUID: its first 8 hex digits are plenty


def _count(n):
    return "No shots" if not n else "%d shot%s" % (n, "" if n == 1 else "s")


def _minutes(seconds):
    return None if seconds is None else max(1, (seconds + 59) // 60)


def _next(ladder, value, step):
    """The next choice up or down, round again at the ends. value may be one that isn't on the list."""
    i = min(range(len(ladder)), key=lambda k: abs(ladder[k] - value))
    return ladder[(i + step) % len(ladder)]


def _why(e):
    """An error, in words."""
    if _errno(e) == ENOSPC or "full" in str(e):
        return "No room left"
    if _errno(e) == 2:  # ENOENT
        return "The shot has gone"
    if _errno(e) in (5, 19):  # EIO, ENODEV
        return "The card has gone"
    return "It didn't work: %s" % e


def _exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def _draw_icon(ctx, cx, cy, r, state, color):
    """A viewfinder icon: corner brackets around a shutter dot. Filled dot while
    saving to a card, a ring while saving to flash, crossed out after a failed
    save."""
    w = r * 1.7
    h = r * 1.25
    arm = r * 0.4
    ctx.save()
    ctx.line_width = max(1.5, r * 0.09)
    ctx.rgb(*color)
    for sx in (-1, 1):
        for sy in (-1, 1):
            x = cx + sx * w / 2
            y = cy + sy * h / 2
            ctx.begin_path()
            ctx.move_to(x, y - sy * arm)
            ctx.line_to(x, y)
            ctx.line_to(x - sx * arm, y)
            ctx.stroke()
    ctx.begin_path()
    ctx.arc(cx, cy, r * 0.3, 0, 2 * math.pi, False)
    if state in ("sd", "rec"):
        ctx.fill()
    else:
        ctx.stroke()
    if state == "failed":
        ctx.begin_path()
        ctx.move_to(cx - w / 2 - r * 0.1, cy - h / 2 - r * 0.1)
        ctx.line_to(cx + w / 2 + r * 0.1, cy + h / 2 + r * 0.1)
        ctx.stroke()
    ctx.restore()


class _Focused:
    """Stand-in event bus subscriber that always counts as focused."""

    _focused = True


class ScreenGrab(app.App):
    _primary = None  # the instance that listens; launching again must not double up

    def __init__(self):
        super().__init__()
        # Custom firmware builds may lack the framebuffer grab; do nothing then.
        self._unsupported = not hasattr(display, "get_framebuffer")
        look.load()
        self.inputs = inputs.Inputs(self)
        if self._unsupported:
            self._warned = False
            return
        self._sink = _Focused()
        self._held = set()
        self._armed = True
        self._pending = None
        self.count = 0
        self.last = None
        self._page = "main"  # cards, files, view, menu, ask; lapse; web, connect, join, signin; settings
        self.status = ""  # the message showing, its colour and since when
        self._colour, self._said_at = "TEXT", 0
        self._titles = {}  # what cards are called
        self._mounted = ()
        self._sel = 0  # the picked line: here on the main page
        self._cnt_ms = 0  # until the main page looks again where shots go
        self._autostart = settings.get(AUTOSTART_KEY, False)
        self._cancel_quits = settings.get(QUIT_KEY, False)
        self._card_pref = settings.get(CARD_KEY)
        self._automove = settings.get(AUTOMOVE_KEY, False)
        self._mask = settings.get(MASK_KEY, False)
        self._am_next = 0  # ticks_ms before which auto move stays idle
        self._am_moved = 0
        self._failed = False  # the last save failed (drives the icon)
        self._pm_said = False
        self._pm = None  # the Wi-Fi power setting to go back to when the page goes off
        self._web = None  # the WebServer while it's on (never started at boot)
        self._web_pin_on = settings.get(WEB_PIN_KEY, True)
        self._web_net = settings.get(WEB_NET_KEY, "wifi")
        self._web_idle = settings.get(WEB_IDLE_KEY, 10)
        self._web_words = settings.get(WEB_WORDS_KEY, False)
        self._web_portal = settings.get(WEB_PORTAL_KEY, True)
        name = settings.get(NAME_KEY, DEFAULT_NAME)
        self._name = name if valid_name(name) else DEFAULT_NAME
        self._tdlg = None  # the firmware's TextDialog while the name is being typed
        self._qr = None  # (text, size, modules) of the last QR drawn, so a redraw is free
        self._qr_signins = 0  # the server's sign-in count when the showing code was made
        self._web_pin = None
        self._web_ap = None  # (ssid, password) while the hotspot is up
        self._free_cache = {}
        self._last_sig = None  # of the last frame drawn, so an unchanged screen isn't redrawn
        self._delay_s = settings.get(DELAY_KEY, 0)
        self._interval_s = settings.get(INTERVAL_KEY, 10)
        self._timer_at = None  # ticks_ms when a delayed grab fires
        self._pending_silent = False  # the pending shot is a time-lapse frame: no banner
        self._tl_on = False  # time-lapse running (never persisted or started at boot)
        self._tl_next = 0
        self._tl_count = 0
        self._sizes = {}  # (mount path, fs id) -> total bytes, which never change
        self._queue = []  # flash shots still to move
        self._moved = self._moving = 0
        self._row = 0  # the picked line on a page of settings
        self._lrow = 0  # and in the list of shots
        self._msel = 0  # and in a shot's menu
        self._asking, self._sure = "one", False
        self._tap, self._tap_off = None, False  # LEFT or RIGHT is down; both were, so it isn't for the page
        self._stor = []  # (name, dir, shot count, free bytes)
        self._tname = "flash"
        self._ssel = 0
        self._files = []
        self._fsel = 0
        self._vcheck = False  # sample the screen once the shown shot is drawn
        self._vdrawn = False
        self._ui_ms = 0  # how much longer the viewer overlay stays up
        self._ntp_next = time.ticks_add(time.ticks_ms(), 30000)
        eventbus.on_async(RequestForegroundPushEvent, self._on_foreground, self)
        if ScreenGrab._primary is None:
            ScreenGrab._primary = self
            eventbus.on(ButtonDownEvent, self._down, self._sink)
            eventbus.on(ButtonUpEvent, self._up, self._sink)

    # --- trigger ----------------------------------------------------------

    def _down(self, event):
        try:
            for name in COMBO:
                if BUTTON_TYPES[name] in event.button:
                    self._held.add(name)
            if self._armed and len(self._held) == len(COMBO):
                self._armed = False
                self.trigger_capture()
        except Exception as e:
            print("Screengrab:", e)

    def trigger_capture(self, delay=None):
        """Take a screenshot, after the Delay setting unless a delay in seconds
        is given. This is the LEFT+RIGHT grab, and what the web page calls."""
        wait = self._delay_s if delay is None else delay
        if wait:
            self._timer_at = time.ticks_add(time.ticks_ms(), wait * 1000)
            if wait >= NOTIFY_DELAY_S:
                eventbus.emit(ShowNotificationEvent(message="Shot in %d s" % wait))
        else:
            # Grab now, before any notification is drawn; write later.
            self._pending = display.get_framebuffer()
            self._pending_silent = False

    def _up(self, event):
        for name in COMBO:
            if BUTTON_TYPES[name] in event.button:
                self._held.discard(name)
        if not self._held:
            self._armed = True

    # --- storage ----------------------------------------------------------

    def _cards(self):
        """Names of top-level mounts that look like storage cards: at least
        MIN_CARD_BYTES, which skips the tiny hexpansion EEPROM mounts. The
        mount table is used rather than statvfs on every root entry, because
        statvfs on the badge's own flash takes ~700 ms each."""
        names = []
        self._mounted = []
        for fs, path in vfs.mount():
            if path == "/" or path.count("/") != 1 or path in NOT_CARDS:
                continue
            key = (path, id(fs))
            self._mounted.append(key)
            if key not in self._sizes:
                try:
                    v = os.statvfs(path)
                    self._sizes[key] = v[1] * v[2]
                except OSError:
                    continue
            if self._sizes[key] >= MIN_CARD_BYTES:
                names.append(path[1:])
        return sorted(names)

    def _sd_dir(self, create=False):
        cards = self._cards()
        if not cards:
            return None
        name = self._card_pref if self._card_pref in cards else cards[0]
        d = "/" + name + "/screenshots"
        if create and not _exists(d):
            os.mkdir(d)
        return d

    def _flash_dir(self, create=False):
        if create and not _exists(INTERNAL_DIR):
            os.mkdir(INTERNAL_DIR)
        return INTERNAL_DIR

    def _target_name(self, cards):
        pref = self._card_pref
        if pref == "flash" or not cards:
            return "flash"
        return pref if pref in cards else cards[0]

    def _target(self):
        name = self._target_name(self._cards())
        if name == "flash":
            return self._flash_dir(create=True), False
        d = "/%s/screenshots" % name
        if not _exists(d):
            os.mkdir(d)
        return d, True

    def _storages(self):
        return [("flash", INTERNAL_DIR)] + [(n, "/%s/screenshots" % n) for n in self._cards()]

    def _shots(self, d):
        try:
            names = os.listdir(d)
        except OSError:
            return []
        return sorted(f for f in names if f.startswith("shot_") and f.endswith(".png"))

    def _next_number(self, shots):
        return int(shots[-1][5:9]) + 1 if shots else 1

    def _free(self, d):
        s = os.statvfs(d)
        return s[0] * s[4]

    def _save(self, fb):
        d, external = self._target()
        shots = self._shots(d)
        # Flash keeps the newest MAX_INTERNAL; a card keeps everything.
        while shots and not external and len(shots) >= MAX_INTERNAL:
            os.remove(d + "/" + shots.pop(0))
        path = "%s/shot_%04d_%s.png" % (d, self._next_number(shots), _stamp())
        # statvfs on the badge flash takes ~700 ms, so don't ask how much room
        # there is: write, and if flash runs out, drop its oldest shot and
        # retry. Only for flash and only when it is full: on a card, or for any
        # other error (a card pulled out mid-write gives EIO), the save just
        # fails and every shot stays where it is.
        while True:
            try:
                write_png(path, fb, self._mask)
                return path, external
            except OSError as e:
                try:
                    os.remove(path)
                except OSError:
                    pass
                if external or not shots or _errno(e) != ENOSPC:
                    raise
                os.remove(d + "/" + shots.pop(0))

    def _move_file(self, src_dir, name, dst_dir):
        """Copy a shot into dst_dir, renumbered into its sequence (keeping any
        timestamp suffix), verify the copy, then delete the original."""
        if not _exists(dst_dir):
            os.mkdir(dst_dir)
        src = src_dir + "/" + name
        size = os.stat(src)[6]
        if self._free(dst_dir) < size + SLACK:
            raise OSError("destination full")
        dst = "%s/shot_%04d%s" % (dst_dir, self._next_number(self._shots(dst_dir)), name[9:])
        buf = bytearray(4096)
        with open(src, "rb") as fi, open(dst, "wb") as fo:
            while True:
                n = fi.readinto(buf)
                if not n:
                    break
                fo.write(memoryview(buf)[:n])
        if os.stat(dst)[6] != size:
            os.remove(dst)
            raise OSError("copy failed")
        os.remove(src)
        return dst

    def _move_one(self):
        """Move the next queued flash shot to the SD card."""
        sd = self._sd_dir()
        if sd is None:
            raise OSError(19)
        self._move_file(INTERNAL_DIR, self._queue[0], sd)
        self._queue.pop(0)
        self._moved += 1

    # --- web server ---------------------------------------------------------

    def web_start(self):
        """Switch the web server on. Returns "" or why it couldn't start."""
        if self._web:
            return ""
        try:
            import wifi
            from .webserver import WebServer

            if self._web_net == "hotspot":
                pw = settings.get(WEB_AP_KEY) or self._new_ap_password()
                import binascii
                import network

                ssid = "Tildagon-" + binascii.hexlify(network.WLAN(network.STA_IF).config("mac")[-2:]).decode()
                wifi.accesspoint_start(ssid, pw)
                self._web_ap = (ssid, pw)
                ip = wifi.accesspoint_get_ip()  # the hotspot's DHCP offers this as the DNS server too, so phones ask the badge
                network.WLAN(network.AP_IF).ifconfig((ip, "255.255.255.0", ip, ip))
            elif not wifi.status():
                return "No Wi-Fi. Join it in the badge's settings"
            self._web_pin = "%06d" % (int.from_bytes(os.urandom(4), "big") % 1000000) if self._web_pin_on else None
            gc.collect()
            self.apply_name()
            self._web = WebServer(self, self._web_pin, self._web_idle * 60, host=self.web_host(), captive=self._web_ap is not None, portal=self._web_portal)
            self._web.start()
            self.web_awake()
        except Exception as e:
            print("Screengrab: web:", e)
            self.web_stop()
            return "The web page didn't start: %s" % e
        return ""

    def _new_ap_password(self):
        """Make and keep a hotspot password in the chosen style (kept, so a phone can remember it)."""
        from .webserver import passphrase, password

        pw = passphrase(4) if self._web_words else password(8)
        settings.set(WEB_AP_KEY, pw)
        settings.save()
        return pw

    def apply_name(self):
        """Use the saved name as the hostname. The router sees it at the next connection."""
        try:
            import network

            network.hostname(self._name)
        except Exception as e:
            print("Screengrab: hostname:", e)

    def name_live(self):
        """Is <name>.local answering already, or only after a restart?"""
        return _BOOT_NAME == self._name

    def web_host(self):
        """The badge's address, or None while the Wi-Fi is away."""
        import wifi

        return wifi.accesspoint_get_ip() if self._web_ap else wifi.get_ip()

    def web_awake(self):
        """Keep the Wi-Fi radio awake. The firmware lets it sleep between messages, which makes the page slow
        and drops some, and sets that again every 10 s: so the web server calls this every 2 s."""
        if self._web_ap:
            return
        try:
            import network

            sta = network.WLAN(network.STA_IF)
            pm = sta.config("pm")
            if pm != sta.PM_NONE:
                self._pm = pm
                sta.config(pm=sta.PM_NONE)
        except Exception as e:  # the Wi-Fi is away, or a firmware without the setting
            if not self._pm_said:
                self._pm_said = True
                print("Screengrab: Wi-Fi power:", e)

    def _radio_rest(self):
        """The page is off: the radio goes back to what it was."""
        pm, self._pm = self._pm, None
        if pm is not None:
            try:
                import network

                network.WLAN(network.STA_IF).config(pm=pm)
            except Exception as e:
                print("Screengrab: Wi-Fi power:", e)

    def _closes(self):
        """Does F on the first page close the app? Not while the web page is on: it would go too."""
        return self._cancel_quits and not self._web

    def web_stop(self):
        if self._web:
            self._web.stop()
            self._web = None
            self._radio_rest()
        if self._web_ap:
            try:
                import wifi

                wifi.accesspoint_stop()
            except Exception:
                pass
            self._web_ap = None
        gc.collect()

    def web_idle_off(self):
        self.web_stop()
        eventbus.emit(ShowNotificationEvent(message="Web page off: nobody used it"))

    def web_url(self):
        if not self._web:
            return ""
        return "http://%s%s" % (self.web_host() or self._web.host, "" if self._web.port == 80 else ":%d" % self._web.port)

    def _free_cached(self, name):
        now = time.ticks_ms()
        ent = self._free_cache.get(name)
        if ent is None or time.ticks_diff(now, ent[0]) > FREE_REFRESH_MS.get(name, 5000):
            try:
                ent = (now, self._free("/" if name == "flash" else "/" + name))
            except OSError:
                ent = (now, None)
            self._free_cache[name] = ent
        return ent[1]

    def web_status(self, collect=False):
        if collect:
            gc.collect()  # so the heap figure is what's really free, not what's awaiting a sweep
        cards = self._cards()
        return {
            "target": self._target_name(cards),
            "storages": [
                {"name": n, "title": self._title(n), "count": len(self._shots(d)), "free": self._free_cached(n)}
                for n, d in self._storages()
            ],
            "timelapse": {"on": self._tl_on, "count": self._tl_count},
            "delay": self._delay_s,
            "interval": self._interval_s,
            "mask": self._mask,
            "save_to": self._card_pref,
            "delays": DELAYS,
            "failed": self._failed,
            "taken": self.count,
            "requests": self._web.requests if self._web else 0,
            "name": self._name,
            "name_live": self.name_live(),
            "clock": time.localtime()[0] >= CLOCK_OK_YEAR,
            "heap": gc.mem_free(),
            "uptime": time.ticks_ms() // 1000,
        }

    def _storage_dir(self, storage):
        for n, d in self._storages():
            if n == storage:
                return d
        return None

    def web_shot_path(self, storage, name):
        """The real path of a shot, or None. The only way the web server turns
        a name from a request into a file, so it checks both parts."""
        d = self._storage_dir(storage)
        if not d or not (name and name.startswith("shot_") and name.endswith(".png") and len(name) <= 80):
            return None
        if any(ch not in SHOT_CHARS for ch in name) or ".." in name:
            return None
        path = d + "/" + name
        return path if _exists(path) else None

    def web_shots(self, storage, offset=0, limit=60):
        storage = storage or self._target_name(self._cards())
        d = self._storage_dir(storage)
        if d is None:
            return {"storage": storage, "total": 0, "offset": 0, "shots": []}
        names = self._shots(d)[::-1]  # newest first
        offset, limit = max(0, offset), max(1, min(100, limit))
        return {
            "storage": storage,
            "total": len(names),
            "offset": offset,
            "shots": [{"n": n, "s": os.stat(d + "/" + n)[6]} for n in names[offset:offset + limit]],
        }

    def web_delete(self, storage, name):
        path = self.web_shot_path(storage, name)
        if not path:
            return "no such shot"
        os.remove(path)
        self._forget_file(self._storage_dir(storage), name)
        return ""

    def web_move(self, storage, name, to):
        if not self.web_shot_path(storage, name):
            return "no such shot"
        dst = self._storage_dir(to)
        if not dst or to == storage:
            return "pick a different, existing storage"
        try:
            self._move_file(self._storage_dir(storage), name, dst)
        except OSError as e:
            return str(e)
        self._forget_file(self._storage_dir(storage), name)
        return ""

    # --- background -------------------------------------------------------

    def _sync_clock(self):
        if time.localtime()[0] >= CLOCK_OK_YEAR:
            return
        if time.ticks_diff(time.ticks_ms(), self._ntp_next) < 0:
            return
        self._ntp_next = time.ticks_add(time.ticks_ms(), NTP_RETRY_MS)
        try:
            import network
            import ntptime

            if network.WLAN(network.STA_IF).isconnected():
                ntptime.settime()
        except Exception as e:
            print("Screengrab: clock sync failed:", e)

    def _auto_move(self):
        """Move flash shots onto a card, oldest first, one per tick, whenever a
        card is mounted. It stays out of the way while the storage tile is
        open, and does nothing if you chose to save to flash."""
        if not self._automove or self._page in ("cards", "files", "view", "menu", "ask") or self._queue or self._card_pref == "flash":
            return
        now = time.ticks_ms()
        if time.ticks_diff(now, self._am_next) < 0:
            return
        shots = self._shots(INTERNAL_DIR)
        sd = self._sd_dir() if shots else None
        if sd is None:  # nothing to move, or no card yet: look again shortly
            if self._am_moved:
                eventbus.emit(ShowNotificationEvent(message="Moved %d to a card" % self._am_moved))
                self._am_moved = 0
            self._am_next = time.ticks_add(now, 3000)
            return
        try:
            self._move_file(INTERNAL_DIR, shots[0], sd)
            self._am_moved += 1
        except Exception as e:
            print("Screengrab: move:", e)
            self._am_moved = 0
            self._am_next = time.ticks_add(now, 60000)  # e.g. card full: don't hammer it

    def _timers(self):
        """Fire the self-timer and the time-lapse when they are due."""
        now = time.ticks_ms()
        if self._timer_at is not None and time.ticks_diff(now, self._timer_at) >= 0:
            self._timer_at = None
            self._pending = display.get_framebuffer()
            self._pending_silent = False
        elif self._tl_on and time.ticks_diff(now, self._tl_next) >= 0:
            self._tl_next = time.ticks_add(now, self._interval_s * 1000)
            if self._target_name(self._cards()) == "flash":
                self._stop_timelapse("no card")
            else:
                self._pending = display.get_framebuffer()
                self._pending_silent = True

    def _stop_timelapse(self, why=""):
        self._tl_on = False
        msg = "Time-lapse stopped: %s" % _count(self._tl_count).lower()
        eventbus.emit(ShowNotificationEvent(message=msg + (" (%s)" % why if why else "")))

    def background_update(self, delta):
        if self._unsupported:
            return
        self._timers()
        fb, self._pending = self._pending, None
        if fb is None:
            self._sync_clock()
            self._auto_move()
            return
        silent = self._pending_silent
        try:
            self.last, external = self._save(fb)
            self.count += 1
            if silent:
                self._tl_count += 1
            self._failed = False
            where = self._title(self.last.split("/")[1]) if external else "the badge"
            msg = "Saved %s to %s" % (self.last.rsplit("/", 1)[1][5:9], where)
        except Exception as e:
            self._failed = True
            msg = "Shot not saved. %s" % _why(e)
            print("Screengrab:", e)
            if silent:
                self._stop_timelapse("save failed")
                return
        if not silent or self._failed:
            eventbus.emit(ShowNotificationEvent(message=msg))

    # --- ui ---------------------------------------------------------------

    def _title(self, name):
        """What to call a storage: "Badge", or the card's name and place."""
        if name == "flash":
            return "Badge"
        key = next((k for k in self._sizes if k[0] == "/" + name and k in self._mounted), name)
        if key not in self._titles:
            if name.startswith("sdcard"):
                try:
                    self._titles[key] = sdcards.Card("/" + name).title
                except Exception as e:
                    print("Screengrab: card name:", e)
                    return name
            else:
                self._titles[key] = name
        return self._titles[key]

    def _say(self, text, colour="TEXT"):
        """A message over the page for 2.5 s. The buttons go on working."""
        self.status, self._colour = text, colour
        self._said_at = time.ticks_ms()

    def _go(self, page):
        self._page, self.status = page, ""

    def _taps(self, keys):
        """keys, with LEFT and RIGHT counted when they are let go, and not at all if both were down: together
        they take a shot."""
        out = [k for k in keys if k not in COMBO]
        fresh = [k for k in COMBO if k in keys]
        down = [k for k in COMBO if self.inputs.held(k)]
        if self._tap is None and (fresh or down):
            self._tap = (fresh or down)[0]
        if len(set(fresh + down)) == 2:
            self._tap_off = True
        if not down:
            if self._tap and not self._tap_off:
                out.append(self._tap)
            self._tap, self._tap_off = None, False
        return out

    async def _on_foreground(self, _):
        """Back in front: the screen holds another app's last frame, so draw again."""
        look.load()
        self._last_sig = None

    def _set(self, key, value):
        settings.set(key, value)
        settings.save()

    # Settings: the lines, their values and changing them. The web page's are done the same way.

    def _rows(self):
        return {"settings": SETTINGS, "lapse": LAPSE, "web": WEBROWS}[self._page]

    def _value(self, row):
        if row == "Save to":
            return self._title(self._card_pref) if self._card_pref else "Auto"
        if row == "Delay":
            return _fmt_secs(self._delay_s)
        if row == "One every":
            return _fmt_secs(self._interval_s)
        if row == "F key":
            return "Close" if self._cancel_quits else "Hide"
        if row == "Colours":
            return look.NAMES[look.which()]
        if row == "Network":
            return "Wi-Fi" if self._web_net != "hotspot" else "Hotspot" if self._web_portal else "Quiet hotspot"
        if row == "Ask for a PIN":
            return "Yes" if self._web_pin_on else "No"
        if row == "Turn off after":
            return "%d min" % self._web_idle if self._web_idle else "Never"
        if row == "Name":
            return self._name
        if row == "Password":
            return "4 words" if self._web_words else "8 letters"
        return "On" if {"Round mask": self._mask, "Move to card": self._automove, "Start at boot": self._autostart}[row] else "Off"

    def _change(self, row, step):
        if row == "Save to":
            options = [None, "flash"] + self._cards()
            i = options.index(self._card_pref) if self._card_pref in options else 0
            self.set_option("save_to", options[(i + step) % len(options)])
        elif row == "Delay":
            self.set_option("delay", _next(DELAYS, self._delay_s, step))
        elif row == "One every":
            self.set_option("interval", _next(INTERVALS, self._interval_s, step))
        elif row == "Round mask":
            self.set_option("mask", not self._mask)
        elif row == "Move to card":
            self._automove = not self._automove
            self._set(AUTOMOVE_KEY, self._automove)
            self._am_next = 0
        elif row == "Start at boot":
            self._autostart = not self._autostart
            self._set(AUTOSTART_KEY, self._autostart)
        elif row == "F key":
            self._cancel_quits = not self._cancel_quits
            self._set(QUIT_KEY, self._cancel_quits)
        elif row == "Colours":
            look.change(step)
        elif row == "Turn off after":
            self._web_idle = _next(WEB_IDLES, self._web_idle, step)
            self._set(WEB_IDLE_KEY, self._web_idle)
            if self._web:
                self._web.idle_s = self._web_idle * 60
                self._web.last_active = time.ticks_ms()
        elif row == "Name":
            self._name_dialog()
        else:
            if row == "Network":     # a hotspot shows phones a sign-in page; a quiet one says it is online
                kinds = (("wifi", True), ("hotspot", True), ("hotspot", False))
                at = 0 if self._web_net != "hotspot" else 1 if self._web_portal else 2
                self._web_net, self._web_portal = kinds[(at + step) % 3]
                settings.set(WEB_NET_KEY, self._web_net)
                self._set(WEB_PORTAL_KEY, self._web_portal)
            elif row == "Ask for a PIN":
                self._web_pin_on = not self._web_pin_on
                self._set(WEB_PIN_KEY, self._web_pin_on)
            elif row == "Password":
                self._web_words = not self._web_words
                settings.set(WEB_WORDS_KEY, self._web_words)
                self._new_ap_password()  # a new style means a new password; phones must rejoin
            if self._web:  # put it to use
                self.web_stop()
                self._web_begin()

    def _web_begin(self):
        """Start the web page. True if it is on."""
        why = self.web_start()
        self.inputs.flush()  # it can take a while
        if why:
            self._say(why, "BAD")
        return not why

    # The badge's name, typed.

    def _name_dialog(self):
        """Ask for the name with the firmware's own text entry: the badge's buttons pick
        letters, and a USB keyboard types straight into it."""
        dlg = TextDialog("Badge name", self, on_complete=self._name_done, on_cancel=self._name_close)
        dlg.text = self._name
        self._tdlg = dlg
        self.overlays.append(dlg)
        eventbus.on(ButtonDownEvent, self._name_extra_keys, self)

    def _name_close(self):
        if self._tdlg is not None:
            if self._tdlg in self.overlays:
                self.overlays.remove(self._tdlg)
            eventbus.remove(ButtonDownEvent, self._name_extra_keys, self)
            self._tdlg = None
        self.inputs.flush()

    def _name_extra_keys(self, event):
        """Enter and Escape on a USB keyboard: the firmware dialog doesn't act on those."""
        dlg = self._tdlg
        if dlg is None or dlg._result is not None:
            return
        if KEYBOARD_BUTTONS["ENTER"] in event.button and event.button.find_parent_in_group("Keyboard"):
            dlg._cleanup()
            dlg._result = dlg.text
            self._name_done()
        elif KEYBOARD_BUTTONS["ESCAPE"] in event.button and event.button.find_parent_in_group("Keyboard"):
            dlg._cleanup()
            dlg._result = False
            self._name_close()

    def _name_done(self):
        text = (self._tdlg.text if self._tdlg else "").strip().lower()
        self._name_close()
        if self.set_option("name", text):
            self._say("Not saved. Use a to z, 0 to 9 and -", "BAD")
        else:
            self._say("Saved" if self.name_live() else "Saved. Restart the badge to use it", "OK")

    # What the web page asks for, and the settings use too.

    def set_timelapse(self, on):
        """Start or stop the time-lapse. Returns "" or why it didn't start."""
        if not on:
            if self._tl_on:
                self._stop_timelapse()
        elif not self._tl_on:
            if self._target_name(self._cards()) == "flash":
                return "Needs an SD card" if not self._cards() else "Set Save to to a card"
            self._tl_on, self._tl_count = True, 0
            self._tl_next = time.ticks_add(time.ticks_ms(), self._interval_s * 1000)
        return ""

    def set_option(self, name, value):
        """Change a capture option from outside the tiles (the web page).
        Returns "" or what was wrong with the value."""
        if name == "delay":
            if not isinstance(value, int) or value not in DELAYS:
                return "delay must be one of %s" % (DELAYS,)
            self._delay_s = value
            settings.set(DELAY_KEY, value)
        elif name == "interval":
            if not isinstance(value, int) or not 1 <= value <= 3600:
                return "interval must be 1-3600 s"
            self._interval_s = value
            settings.set(INTERVAL_KEY, value)
        elif name == "mask":
            if not isinstance(value, bool):
                return "mask must be true or false"
            self._mask = value
            settings.set(MASK_KEY, value)
        elif name == "name":
            if not valid_name(value):
                return "name: 1-24 lowercase letters, digits or hyphens, not starting or ending with a hyphen"
            self._name = value
            settings.set(NAME_KEY, value)
            self.apply_name()
        elif name == "save_to":
            cards = self._cards()
            if value not in [None, "flash"] + cards:
                return "save_to must be null, flash or a card"
            self._card_pref = value
            settings.set(CARD_KEY, value)
            self._tname = self._target_name(cards)
        else:
            return "unknown option"
        settings.save()
        return ""

    def _quit(self):
        """Stop listening for the combo and close the app."""
        self._name_close()
        self.web_stop()
        main = ScreenGrab._primary
        ScreenGrab._primary = None
        if main is not None:
            eventbus.deregister(main._sink)
            if main is not self:
                main.terminate()
        self.terminate()

    # --- shots --------------------------------------------------------------

    def _scan_storages(self):
        cards = self._cards()
        self._tname = self._target_name(cards)
        self._stor = [(name, d, len(self._shots(d)), self._free_cached(name)) for name, d in self._storages()]
        self._ssel = min(self._ssel, len(self._stor) - 1)

    def _open_cards(self):
        self._go("cards")
        self._scan_storages()
        self._ssel = next((i for i, st in enumerate(self._stor) if st[0] == self._tname), 0)
        self.inputs.flush()

    def _extras(self):
        """What can be done with all the shots on the badge: lines above them in the list."""
        if not self._files or not self._stor or self._stor[self._ssel][0] != "flash":
            return ()
        return (("Move all to a card",) if len(self._stor) > 1 else ()) + ("Delete all",)

    def _open_files(self):
        self._files = self._shots(self._stor[self._ssel][1])[::-1]  # newest first
        self._fsel = 0
        self._go("files")
        self._lrow = len(self._extras())

    def _show(self):
        """A new shot is about to be drawn in the viewer."""
        gc.collect()  # ctx.image() needs ~500 KB to decode, so start with a clean heap
        self._page = "view"
        self._vcheck, self._vdrawn = True, False
        self._ui_ms = VIEW_UI_MS

    def _check_view(self):
        """ctx.image() draws nothing, silently, if it can't decode (too little
        heap). Look at the screen once the shot has been drawn."""
        self._vcheck = False
        fb = display.get_framebuffer()
        # Rows 20-150 only: the strip along the bottom is lit anyway.
        if not any(fb[i] or fb[i + 1] for i in range(20 * W * 2, 150 * W * 2, 97)):
            self._say("Can't show it: blank, or not enough memory", "WARN")

    def _close_view(self):
        """Back to the list, on the shot last viewed."""
        self._go("files")
        self._lrow = self._fsel + len(self._extras())

    def _dest(self):
        """Where Move sends the shot: the save target if that's another
        storage, else the first other one. None if there's nowhere else."""
        name = self._stor[self._ssel][0]
        others = [st for st in self._stor if st[0] != name]
        if not others:
            return None
        return next((st for st in others if st[0] == self._tname), others[0])

    def _menu_items(self):
        """(action, label). Back first, so C, C is harmless."""
        items = [("back", "Back")]
        dest = self._dest()
        if dest:
            items.append(("move", "Move to " + self._title(dest[0])))
        items.append(("delete", "Delete"))
        return items

    def _removed(self):
        """The shown shot was deleted or moved: show the next one."""
        self._files.pop(self._fsel)
        self._fsel = min(self._fsel, max(0, len(self._files) - 1))
        if self._files:
            self._show()
        else:
            self._close_view()

    def _forget_file(self, d, name):
        """Keep the pages straight when the web page deletes or moves a shot."""
        self._cnt_ms = 0
        if self._page not in ("files", "view", "menu", "ask") or self._stor[self._ssel][1] != d or name not in self._files:
            return
        i = self._files.index(name)
        if self._page == "ask" and self._asking == "all":
            self._files.remove(name)
            if not self._files:
                self._close_view()
        elif self._page == "files":
            extras = len(self._extras())
            self._files.remove(name)
            if i + extras < self._lrow:
                self._lrow -= 1
            self._lrow = max(0, min(self._lrow, len(self._files) + len(self._extras()) - 1))
        elif i == self._fsel:
            self._removed()
        else:
            self._files.remove(name)
            self._fsel -= i < self._fsel

    def _ask(self, what):
        """Before deleting: "one" shot, or "all" on the badge."""
        self._go("ask")
        self._asking, self._sure = what, False

    def _delete(self):
        d = self._stor[self._ssel][1]
        if self._asking == "one":
            os.remove(d + "/" + self._files[self._fsel])
            self._removed()
            self._say("Deleted", "OK")
        else:
            shots = self._shots(d)
            for f in shots:
                os.remove(d + "/" + f)
            self._files = []
            self._close_view()
            self._say("Deleted %d" % len(shots), "OK")
        self.inputs.flush()

    # --- buttons --------------------------------------------------------------

    def _back(self):
        page = self._page
        if page == "main":
            if self._closes():
                self._quit()
            else:
                if self._web:
                    eventbus.emit(ShowNotificationEvent(message="Screengrab webserver running"))
                self.minimise()
        elif page == "files":
            self._go("cards")
            self._scan_storages()
        elif page == "view":
            self._close_view()
        elif page == "menu" or page == "ask" and self._asking == "one":
            self._go("view")
            self._show()
        elif page == "ask":
            self._close_view()
        elif page == "connect":
            self._go("web")
        elif page == "signin" and self._web_ap:
            self._go("join")
        elif page in ("join", "signin"):
            self._go("connect")
        else:
            self._go("main")
            self._cnt_ms = 0

    def _key(self, key):
        page = self._page
        step = (key == "DOWN") - (key == "UP")
        turn = (key == "RIGHT") - (key == "LEFT")
        choose = key == "CONFIRM"
        if key == "CANCEL":
            self._back()
        elif page == "main":
            self._sel = (self._sel + step) % len(MENU)
            if choose:
                (self._open_cards, self._open_lapse, self._open_web, self._open_settings)[self._sel]()
        elif page in ("settings", "lapse", "web"):
            rows = self._rows()
            row = rows[self._row]
            if step:
                self._row = (self._row + step) % len(rows)
            elif row == "Name":
                if choose:
                    self._change(row, 1)
            elif turn:
                self._change(row, turn)
            elif choose:
                self._main_thing(row)
        elif page == "cards":
            self._ssel = (self._ssel + step) % len(self._stor)
            name = self._stor[self._ssel][0]
            if choose:
                self._open_files()
            elif key == "RIGHT":
                if self.set_option("save_to", name):
                    self._say("That card has gone", "BAD")
                    self._scan_storages()
        elif page == "files":
            extras = self._extras()
            if not self._files:
                return
            self._lrow = (self._lrow + step) % (len(extras) + len(self._files))
            if choose and self._lrow >= len(extras):
                self._go("view")
                self._fsel = self._lrow - len(extras)
                self._show()
            elif choose and extras[self._lrow] == "Delete all":
                self._ask("all")
            elif choose:
                self._queue = self._files[::-1]  # oldest first, so they keep their order
                self._moved, self._moving = 0, len(self._queue)
        elif page == "view":
            if turn:  # the newest is first: right is older, as down is in the list
                self._fsel = (self._fsel + turn) % len(self._files)
                self.status = ""
                self._show()
            elif choose:
                self._go("menu")
                self._msel = 0
            else:
                self._ui_ms = VIEW_UI_MS
        elif page == "menu":
            items = self._menu_items()
            self._msel = (min(self._msel, len(items) - 1) + step) % len(items)
            if choose:
                action = items[self._msel][0]
                if action == "delete":
                    self._ask("one")
                elif action == "back":
                    self._back()
                else:
                    dest = self._dest()
                    self._move_file(self._stor[self._ssel][1], self._files[self._fsel], dest[1])
                    self._removed()
                    self._say("Moved to " + self._title(dest[0]), "OK")
                    self.inputs.flush()
        elif page == "ask":
            if step:
                self._sure = not self._sure
            elif choose and self._sure:
                self._delete()
            elif choose:
                self._back()
        elif choose:  # the address, then its QR codes
            self._go("join" if page == "connect" and self._web_ap else "signin")
            if self._page == "signin" and self._web.pin:  # a fresh one-time code each time
                self._web.new_qr_token()
                self._qr_signins = self._web.signins

    def _main_thing(self, row):
        """C on a page of settings: start or stop what the page is for, or change the line."""
        if self._page == "settings":
            self._change(row, 1)
        elif self._page == "lapse":
            why = self.set_timelapse(not self._tl_on)
            if why:
                self._say(why, "WARN")
        elif self._web:
            self.web_stop()
            self._say("Web page is off")
        elif self._web_begin():
            self._go("connect")

    def _open_lapse(self):
        self._go("lapse")
        self._row = 0

    def _open_web(self):
        self._go("connect" if self._web else "web")
        self._row = 0

    def _open_settings(self):
        self._go("settings")
        self._row = 0

    def _move_next(self):
        """One file each time, which keeps the screen alive."""
        try:
            self._move_one()
            if self._queue:
                return
            self._say("Moved %d to %s" % (self._moved, self._title(self._sd_dir().split("/")[1])), "OK")
        except Exception as e:
            print("Screengrab:", e)
            self._queue = []
            self._say("Stopped. %s" % _why(e), "BAD")
        said, colour = self.status, self._colour
        self._scan_storages()
        self._open_files()
        self._say(said, colour)
        self.inputs.flush()

    def _sig(self):
        """What the current screen depends on: if this hasn't changed, there is
        nothing to redraw, and a redraw costs the whole badge ~90 ms."""
        web, page = self._web, self._page
        sig = (page, self.status, look.which(), self.inputs.keyboard, len(self._queue), web is not None)
        if page == "main":
            return sig + (self._sel, self._tname, self._tl_on, self._tl_count, self._failed, self._cancel_quits)
        if page in ("settings", "lapse", "web"):
            return sig + (self._row, self._tl_on, self._tl_count) + tuple(self._value(r) for r in self._rows())
        if page in ("cards", "files"):
            return sig + (self._ssel, self._lrow, len(self._files), self._tname, tuple(st[2:] for st in self._stor))
        if page in ("view", "menu", "ask"):
            return sig + (self._fsel, len(self._files), self._ui_ms > 0, self._msel, self._sure)
        return sig + (web and (_minutes(web.idle_left()), web.qr_valid(), web.signins),)

    def update(self, delta):
        keys = self.inputs.keys(delta)
        if self._unsupported:
            if not self._warned:
                self._warned = True
                eventbus.emit(ShowNotificationEvent(message="Screengrab needs other firmware"))
            if "CANCEL" in keys:
                self.minimise()
            return
        if self._tdlg is not None:  # the text dialog is handling every key: only keep redrawing it
            self.inputs.flush()
            return
        try:
            self._update(delta, keys)
        except Exception as e:
            print("Screengrab:", e)
            self._say(_why(e), "BAD")
        sig = self._sig()
        if sig == self._last_sig:
            return False
        self._last_sig = sig

    def _update(self, delta, keys):
        keys = self._taps(keys)
        if self.status and time.ticks_diff(time.ticks_ms(), self._said_at) > SAY_MS:
            self.status = ""
        if self._page in ("connect", "join", "signin") and not self._web:  # it switched itself off
            self._go("web")
            self._row = 0
        if self._queue:
            if "CANCEL" in keys:
                self._queue = []
                self._scan_storages()
                self._open_files()
                self._say("Stopped. Moved %d" % self._moved)
            else:
                self._move_next()
            return
        if self._page == "main":
            self._cnt_ms -= delta
            if self._cnt_ms <= 0:
                self._tname = self._target_name(self._cards())
                self._cnt_ms = 1000
        elif self._page == "view":
            self._ui_ms = max(0, self._ui_ms - delta)
            if self._vcheck and self._vdrawn:
                self._check_view()
        for key in keys:
            page = self._page
            self._key(key)
            if self._page != page or self._tdlg or self._queue:
                break  # what else was pressed was meant for the page before

    # --- drawing --------------------------------------------------------------

    def draw(self, ctx):
        ctx.save()
        look.clear(ctx)
        if self._unsupported:
            look.title(ctx, "Screengrab")
            look.text(ctx, "Needs other firmware", -32, "WARN")
            for i, row in enumerate(("This badge's firmware", "can't take screenshots.", "The README says what", "to install.")):
                look.text(ctx, row, -2 + 20 * i, size=look.tiny())
            look.hint(ctx, self.inputs.hint(F="close"))
        elif self._queue:
            look.title(ctx, "Moving")
            look.text(ctx, "Shot %d of %d" % (self._moved + 1, self._moving), 0)
            look.hint(ctx, self.inputs.hint(F="stop"))
        else:
            page = self._page
            if page in ("connect", "join", "signin") and not self._web:  # it went off since the update
                page = "web"
            getattr(self, "_draw_" + page)(ctx)
            if self.status:
                look.message(ctx, self.status, self._colour)
        ctx.restore()
        self.draw_overlays(ctx)

    def _draw_main(self, ctx):
        look.title(ctx, "Screengrab")
        if self._tl_on:
            state, colour, what = "rec", "BAD", "Time-lapse: " + _count(self._tl_count)
        elif self._failed:
            state, colour, what = "failed", "BAD", "Last shot not saved"
        elif self._tname == "flash":
            state, colour, what = "flash", "WARN", "Saving to the badge"
        else:
            state, colour, what = "sd", "OK", "Saving to " + self._title(self._tname)
        _draw_icon(ctx, 0, -68, 13, state, look.colour(colour))
        look.text(ctx, what, -45, colour, look.tiny())
        for i, name in enumerate(MENU):
            on = i == 1 and self._tl_on or i == 2 and self._web
            look.line(ctx, name + (": on" if on else ""), -15 + 25 * i, i == self._sel)
        look.hint(ctx, "%s  %s" % ("Left + Right: shot" if self.inputs.keyboard else "E + B: take a shot",
                                               self.inputs.hint(F="close" if self._closes() else "hide")))

    def _arrows(self, ctx, up, down):
        """There is more above, or below."""
        ctx.rgb(*look.colour("MUTED"))
        for show, y, d in ((up, -79, -1), (down, 68, 1)):
            if show:
                ctx.begin_path()
                ctx.move_to(-6, y - 3 * d).line_to(6, y - 3 * d).line_to(0, y + 3 * d).close_path().fill()

    def _draw_pairs(self, ctx, rows, ys=ROW_Y):
        """Lines with a name on the left and its value on the right."""
        top = max(0, min(self._row - 2, len(rows) - len(ys) + 1)) if len(rows) > len(ys) else 0
        for i, y in enumerate(ys):
            if top + i >= len(rows):
                break
            name = rows[top + i]
            picked = top + i == self._row
            half = min(109, look.width(y, 26) / 2)
            if picked:
                ctx.rgb(*look.colour("DIM")).rectangle(-half, y - 13, 2 * half, 26).fill()
            edge = half - 6
            ctx.font_size = look.SMALL
            ctx.text_baseline = ctx.MIDDLE
            ctx.text_align = ctx.LEFT
            ctx.rgb(*look.colour("ACCENT" if picked else "TEXT")).move_to(-edge, y).text(name)
            room = 2 * edge - ctx.text_width(name) - 6
            value = self._value(name)
            if picked and name != "Name":
                wide = "< %s >" % value
                value = wide if ctx.text_width(wide) <= room else "<%s>" % look.fit(ctx, value, room - ctx.text_width("<>"))
            else:
                value = look.fit(ctx, value, room)
            if not picked:
                ctx.rgb(*look.colour("MUTED"))
            ctx.move_to(edge - ctx.text_width(value), y).text(value)
        self._arrows(ctx, top > 0, top + len(ys) < len(rows))

    def _draw_settings(self, ctx):
        look.title(ctx, "Settings")
        self._draw_pairs(ctx, SETTINGS)
        change = "Arrows: change  " if self.inputs.keyboard else "E, B: change  "
        look.hint(ctx, change + self.inputs.hint(F="back"))

    def _draw_lapse(self, ctx):
        look.title(ctx, "Time-lapse")
        if self._tl_on:
            _draw_icon(ctx, 0, -42, 24, "rec", look.colour("BAD"))
            look.text(ctx, "Running", 2, "BAD", look.BIG)
            look.text(ctx, "%s, one every %s" % (_count(self._tl_count), _fmt_secs(self._interval_s)), 32)
        else:
            self._draw_pairs(ctx, LAPSE, (-30, 0))
            look.text(ctx, "Carries on in other apps", 38, "MUTED", look.tiny())
        look.hint(ctx, self.inputs.hint(C="stop" if self._tl_on else "start", F="back"))

    def _draw_cards(self, ctx):
        look.title(ctx, "Select card")
        top = max(0, min(self._ssel - 1, len(self._stor) - 3))
        for k, (name, _, n, free) in enumerate(self._stor[top:top + 3]):
            y, picked = -58 + 46 * k, top + k == self._ssel
            about = ["In use"] if name == self._tname else []
            if free is not None and free < (LOW_BADGE if name == "flash" else LOW_CARD):
                about.append(_fmt_bytes(free) + " left")
            if len(about) < 2:
                about.insert(0, _count(n))
            if len(about) == 2 and about[1] == "In use":
                about[1] = "in use"
            if picked:
                half = min(98, look.width(y + 9 if y > -30 else y - 4, 34) / 2)
                ctx.rgb(*look.colour("DIM")).rectangle(-half, y - 13, 2 * half, 45).fill()
            look.text(ctx, self._title(name), y, "ACCENT" if picked else "TEXT")
            look.text(ctx, ", ".join(about), y + 20, ("ACCENT" if look.which() == 1 else "TEXT") if picked else "MUTED", look.tiny())
        self._arrows(ctx, top > 0, top + 3 < len(self._stor))
        opens, selects = self.inputs.hint(C="open"), self.inputs.hint(B="select")
        # "Right: select" only fits on the upper row, which is wider.
        look.hint(ctx, selects + "  " + opens if self.inputs.keyboard else opens + "  " + selects)

    def _draw_files(self, ctx):
        look.title(ctx, self._title(self._stor[self._ssel][0]))
        if not self._files:
            look.text(ctx, "No shots here", -12)
            look.text(ctx, "Left + Right takes one" if self.inputs.keyboard else "E + B takes one", 14, "MUTED", look.tiny())
            look.hint(ctx, self.inputs.hint(F="back"))
            return
        extras = self._extras()
        rows = len(extras) + len(self._files)
        top = max(0, min(self._lrow - 2, rows - len(ROW_Y)))
        for k, y in enumerate(ROW_Y):
            i = top + k
            if i < rows:
                look.line(ctx, extras[i] if i < len(extras) else _short(self._files[i - len(extras)]), y, i == self._lrow)
        self._arrows(ctx, top > 0, top + len(ROW_Y) < rows)
        look.hint(ctx, self.inputs.hint(C="select" if self._lrow < len(extras) else "view", F="back"))

    def _shot(self, ctx):
        ctx.image(self._stor[self._ssel][1] + "/" + self._files[self._fsel], -120, -120, 240, 240)
        self._vdrawn = True

    def _draw_view(self, ctx):
        self._shot(ctx)
        if self._ui_ms > 0:
            ctx.rgba(0, 0, 0, 0.72).rectangle(-120, 42, 240, 78).fill()
            look.text(ctx, _short(self._files[self._fsel]), 57)
            does = "move, delete" if self._dest() else "delete"
            if self.inputs.keyboard and look.which() == 1:  # "Enter: move, delete" is too wide in large text
                does = "more"
            look.hint(ctx, self.inputs.hint(C=does, F="back"))

    def _draw_menu(self, ctx):
        self._shot(ctx)
        ctx.rgba(0, 0, 0, 0.8).rectangle(-120, -120, 240, 240).fill()
        look.title(ctx, _short(self._files[self._fsel]).split(" ")[0])
        for i, (_, label) in enumerate(self._menu_items()):
            look.line(ctx, label, -28 + 30 * i, i == self._msel)
        look.hint(ctx, self.inputs.hint(C="select", F="back"))

    def _draw_ask(self, ctx):
        one = self._asking == "one"
        look.title(ctx, "Delete shot" if one else "Delete all")
        look.text(ctx, _short(self._files[self._fsel]) if one else _count(len(self._files)) + " on the badge", -45)
        look.text(ctx, "This can't be undone", -20, "WARN", look.tiny())
        look.line(ctx, "Keep", 18, not self._sure)
        look.line(ctx, "Delete", 48, self._sure)
        look.hint(ctx, self.inputs.hint(C="select", F="back"))

    def _draw_web(self, ctx):
        look.title(ctx, "Web page: on" if self._web else "Web page")
        self._draw_pairs(ctx, WEBROWS)
        look.hint(ctx, self.inputs.hint(C="change" if WEBROWS[self._row] == "Name" else "stop" if self._web else "start", F="back"))

    def _draw_connect(self, ctx):
        """Everything needed to connect, big enough to read across a table."""
        tiny = look.tiny()
        look.title(ctx, "Web page: on")
        url = self.web_url().replace("http://", "")
        pin = ("PIN " + self._web_pin, "TEXT") if self._web_pin else ("No PIN: open to all", "WARN")
        if self._web_ap:
            ssid, pw = self._web_ap
            look.text(ctx, "Join this Wi-Fi", -71, "MUTED", tiny)
            look.text(ctx, ssid, -52)
            words = pw.split("-")
            if len(words) == 4:  # two to a line, the hyphen at the break is part of it
                look.text(ctx, "-".join(words[:2]) + "-", -28, "ACCENT" if look.which() != 1 else "OK", 21)
                look.text(ctx, "-".join(words[2:]), -6, "ACCENT" if look.which() != 1 else "OK", 21)
            else:
                look.text(ctx, pw, -18, "ACCENT" if look.which() != 1 else "OK", look.BIG)
            look.text(ctx, "Tap Sign in, or open" if self._web_portal else "Mobile data off, open", 15, "MUTED", tiny)
            look.text(ctx, url, 34, "OK")
            look.text(ctx, pin[0], 57, pin[1])
        else:
            look.text(ctx, "Open in a browser", -62, "MUTED", tiny)
            look.text(ctx, url, -38, "OK", look.BIG)
            name = self._name + ".local"
            look.text(ctx, "or " + name if self.name_live() else "The name needs a restart", -12, "MUTED", tiny)
            look.text(ctx, pin[0], 20, pin[1], look.BIG if self._web_pin else look.SMALL)
            left = _minutes(self._web.idle_left())
            if left is not None:
                look.text(ctx, "Turns off in %d min" % left, 50, "MUTED", tiny)
        look.hint(ctx, self.inputs.hint(C="QR code", F="back"))

    def _draw_join(self, ctx):
        self._draw_qr(ctx, "Join the Wi-Fi", _wifi_qr(*self._web_ap))

    def _draw_signin(self, ctx):
        web = self._web
        if web.pin and not web.qr_valid():
            look.title(ctx, "Sign in")
            done = web.signins > self._qr_signins
            look.text(ctx, "Signed in" if done else "Code is too old", 0, "OK" if done else "WARN", look.BIG)
            look.hint(ctx, self.inputs.hint(C="new code", F="back"))
            return
        # With no PIN there is nothing to sign in with: just the address.
        self._draw_qr(ctx, "Sign in" if web.pin else "Open the page",
                      "%s/q?t=%s" % (self.web_url(), web.qr_token) if web.pin else self.web_url())

    def _draw_qr(self, ctx, title, text):
        look.title(ctx, title)
        if not self._qr or self._qr[0] != text:
            from . import qr

            self._qr = (text,) + tuple(qr.best(text))
        size, modules = self._qr[1:]
        m = max(3, min(7, 150 // size))  # as big as fits, with the code's corners inside the round glass
        side = size * m
        x0, y0 = -(side // 2), -(side // 2) + 3
        q = 2 * m  # the white margin a scanner needs
        ctx.rgb(1, 1, 1).rectangle(x0 - q, y0 - q, side + 2 * q, side + 2 * q).fill()
        ctx.rgb(0, 0, 0)
        for y in range(size):  # a row at a time: one path of every run overflows the graphics buffer and drops the rest
            row, x = modules[y], 0
            ctx.begin_path()
            while x < size:
                if row[x]:
                    end = x
                    while end < size and row[end]:
                        end += 1
                    ctx.rectangle(x0 + x * m, y0 + y * m, (end - x) * m, m)
                    x = end
                else:
                    x += 1
            ctx.fill()

__app_export__ = ScreenGrab  # pylint: disable=invalid-name
