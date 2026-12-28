"""Pages, buttons and saving: tests, run on a computer (no badge needed).

    python3 tests/ui_test.py [test_name ...]

The badge modules are replaced with small stand-ins, app.py is loaded as it
is, and key presses go through the same update() path as on the badge. Shots
are files in a temporary folder.
"""
import errno
import importlib.util
import os
import pathlib
import shutil
import sys
import tempfile
import types

REPO = pathlib.Path(__file__).resolve().parent.parent
BUTTONS = ("UP", "DOWN", "LEFT", "RIGHT", "CONFIRM", "CANCEL")


def module(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m


class Button:
    """One of the badge's buttons, or a key on a keyboard that counts as one."""

    def __init__(self, name, keyboard=False):
        self.name, self.keyboard = name, keyboard

    def __contains__(self, other):
        return other == self.name

    def find_parent_in_group(self, group):
        return self if self.keyboard and group == "Keyboard" else None


class Down:
    def __init__(self, button): self.button = button


class Up(Down):
    pass


class Bus:
    def __init__(self): self.on_list = []
    def on(self, kind, f, app): self.on_list.append((kind, f))
    def on_async(self, *a): pass
    def remove(self, kind, f, app): self.on_list.remove((kind, f))
    def emit(self, e): SAID.append(e)
    def send(self, e):
        for kind, f in list(self.on_list):
            if kind is type(e):
                f(e)


BUS, SAID, NOW = Bus(), [], [10000]


class App:
    def __init__(self):
        self.overlays, self.minimised = [], 0

    def minimise(self):
        self.minimised += 1

    def draw_overlays(self, ctx):
        pass


SETTINGS = {}
WRITE_PNG = {"error": None, "calls": 0}


def fake_write_png(path, fb, mask):
    WRITE_PNG["calls"] += 1
    if WRITE_PNG["error"]:
        raise WRITE_PNG["error"]
    with open(path, "wb") as f:
        f.write(b"\x89PNG fake")


def load_app():
    import time  # MicroPython's tick functions, on CPython
    time.ticks_ms = lambda: NOW[0]
    time.ticks_add = lambda t, d: t + d
    time.ticks_diff = lambda a, b: a - b
    module("app", App=App)
    module("display", get_framebuffer=lambda: bytearray(240 * 240 * 2))
    module("settings", get=lambda k, default=None: SETTINGS.get(k, default),
           set=lambda k, v: SETTINGS.__setitem__(k, v), save=lambda: None)
    module("vfs", mount=lambda: [])
    module("app_components"); module("app_components.dialog", TextDialog=object)
    module("events"); module("events.input", BUTTON_TYPES={b: b for b in BUTTONS}, ButtonDownEvent=Down, ButtonUpEvent=Up)
    module("events.keyboard", KEYBOARD_BUTTONS={})
    module("system"); module("system.eventbus", eventbus=BUS)
    module("system.scheduler", scheduler=types.SimpleNamespace(apps=())); module("system.scheduler.events", RequestForegroundPushEvent=object)
    module("system.notification"); module("system.notification.events", ShowNotificationEvent=lambda message: message)
    pkg = module("sg"); pkg.__path__ = [str(REPO)]
    module("sg.pngenc", write_png=fake_write_png)  # the real one is @viper code for the badge
    spec = importlib.util.spec_from_file_location("sg.app", REPO / "app.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["sg.app"] = mod
    spec.loader.exec_module(mod)
    return mod


sg = load_app()
FAILS = []


def check(cond, what):
    print(("ok    " if cond else "FAIL  ") + what)
    if not cond:
        FAILS.append(what)


class Rig:
    """A Screengrab on its first page, with shots on the badge and on a card called BLUE."""

    def __init__(self, flash=3, sd=2, only_one=False):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.dirs = {"flash": self.tmp / "flash", "sdcard_1": self.tmp / "sd"}
        for name, count in (("flash", flash), ("sdcard_1", sd)):
            d = self.dirs[name]
            d.mkdir()
            for i in range(1, count + 1):
                (d / ("shot_%04d_20261201-0000%02d.png" % (i, i))).write_bytes(b"png%d" % i)
        SETTINGS.clear()
        BUS.on_list.clear()
        SAID.clear()
        sg.ScreenGrab._primary = None
        sg.INTERNAL_DIR = str(self.dirs["flash"])
        a = self.a = sg.ScreenGrab()
        cards = self.cards = [] if only_one else ["sdcard_1"]
        a._cards = lambda: list(cards)
        a._storages = lambda: [(n, str(self.dirs[n])) for n in ["flash"] + cards]
        a._sd_dir = lambda create=False: str(self.dirs["sdcard_1"]) if cards else None
        a._title = lambda name: {"flash": "Badge", "sdcard_1": "BLUE (1)"}.get(name, name)
        a._free = lambda root: 1 << 30
        a._check_view = lambda: None
        self.idle(8)  # the C that opened the app doesn't count

    def files(self, name):
        return sorted(p.name for p in self.dirs[name].iterdir()) if self.dirs[name].exists() else []

    def idle(self, frames=1):
        for _ in range(frames):
            NOW[0] += 80
            self.a.update(80)

    def press(self, *names, keyboard=False):
        """Press and let go a button, or a few together."""
        for n in names:
            BUS.send(Down(Button(n, keyboard)))
        self.idle()
        for n in names:
            BUS.send(Up(Button(n, keyboard)))
        self.idle()

    def keys(self, names):
        for n in names.split():
            self.press({"A": "UP", "B": "RIGHT", "C": "CONFIRM", "D": "DOWN", "E": "LEFT", "F": "CANCEL"}[n])
            self.idle(8)  # after a slow job, C and F rest for a moment

    def done(self):
        shutil.rmtree(self.tmp)


def test_first_page():
    r = Rig()
    a = r.a
    pages = []
    for i in range(4):
        r.keys("D " * i + "C")
        pages.append(a._page)
        r.keys("F")
        check(a._page == "main", "F comes back from " + pages[-1])
        a._sel = 0
    check(pages == ["cards", "lapse", "web", "settings"], "the menu opens Screengrabs, Time-lapse, Web page, Settings")
    r.keys("F")
    check(a.minimised == 1, "F on the first page hides the app")
    r.done()


def test_other_firmware():
    grab = sg.display.__dict__.pop("get_framebuffer")
    try:
        r = Rig()
        check(r.a._unsupported and SAID == ["Screengrab needs other firmware"], "other firmware: says so, once")
        r.keys("F")
        check(r.a.minimised == 1, "other firmware: F still gets out")
        r.done()
    finally:
        sg.display.get_framebuffer = grab


def test_combo():
    """Left and Right together take a shot and never press anything on the page."""
    for page, keys in (("cards", "C"), ("view", "C C C"), ("settings", "A C")):
        r = Rig()
        a = r.a
        r.keys(keys)
        check(a._page == page, "at " + page)
        before = (a._page, a._fsel, a._card_pref, a._value("Save to"))
        shots = []
        a.trigger_capture = lambda delay=None: shots.append(1)
        r.press("LEFT", "RIGHT")
        BUS.send(Down(Button("LEFT"))); r.idle(); BUS.send(Down(Button("RIGHT"))); r.idle()  # one after the other
        BUS.send(Up(Button("LEFT"))); r.idle(); BUS.send(Up(Button("RIGHT"))); r.idle()
        check(len(shots) == 2 and (a._page, a._fsel, a._card_pref, a._value("Save to")) == before,
              page + ": Left + Right takes a shot and changes nothing")
        r.press("LEFT", "RIGHT", keyboard=True)
        check((a._page, a._fsel, a._card_pref, a._value("Save to")) == before, page + ": nor from a keyboard")
        r.done()


def test_shots():
    r = Rig()
    a = r.a
    before = (r.files("flash"), r.files("sdcard_1"))
    r.keys("C")
    check(a._page == "cards" and a._stor[a._ssel][0] == "sdcard_1", "Screengrabs: opens on the one in use")
    r.keys("A B")
    check(SETTINGS["screengrab_card"] == "flash" and a._tname == "flash", "B: select")
    r.keys("D B A C")
    check(SETTINGS["screengrab_card"] == "sdcard_1" and a._page == "files", "C: open")
    check(a._extras() == ("Move all to a card", "Delete all") and a._lrow == 2, "the badge's list starts on its newest shot")
    r.keys("C")
    check(a._page == "view" and a._files[a._fsel].startswith("shot_0003"), "C shows the newest")
    r.keys("B"); check(a._fsel == 1, "B: the next")
    r.keys("E E"); check(a._fsel == 2, "E: the one before, and round to the last")
    r.keys("A D"); check(a._fsel == 2 and a._page == "view", "A and D don't change it")
    r.keys("C"); check(a._page == "menu" and a._msel == 0, "C: its menu, on Back")
    r.keys("B E"); check(a._fsel == 2 and a._page == "menu", "menu: B and E do nothing")
    r.keys("C"); check(a._page == "view", "menu: Back")
    r.keys("C F"); check(a._page == "view", "menu: F goes back to the shot")
    r.keys("F"); check(a._page == "files" and a._lrow == 4, "F: the list, on the shot last seen")
    r.keys("F F"); check(a._page == "main", "F, F: the first page")
    check((r.files("flash"), r.files("sdcard_1")) == before, "looking changes no file")
    r.done()


def test_delete_asks():
    r = Rig()
    a = r.a
    r.keys("C A C C C D D")
    check(a._menu_items()[a._msel][0] == "delete", "menu: D, D: Delete")
    r.keys("C"); check(a._page == "ask" and not a._sure, "Delete asks, on Keep")
    r.keys("C"); check(len(r.files("flash")) == 3 and a._page == "view", "Keep keeps it")
    r.keys("C D D C D F"); check(len(r.files("flash")) == 3 and a._page == "view", "F keeps it")
    r.keys("C D D C D")
    r.press("CONFIRM")
    check(a.status == "Deleted", "Delete: says so")
    check(r.files("flash") == ["shot_0001_20261201-000001.png", "shot_0002_20261201-000002.png"] and a._page == "view",
          "Delete: that one only, and the next is shown")
    r.idle(40)
    check(a.status == "", "the message goes after 2.5 s")
    r.keys("C D D C D C C D D C D C")
    check(r.files("flash") == [] and a._page == "files" and a._extras() == (), "the last one deleted: an empty list")
    r.keys("C D A B E F"); check(a._page == "cards", "an empty list: nothing but F")
    r.done()


def test_move():
    r = Rig(flash=2, sd=1)
    a = r.a
    r.keys("C A C C C D")
    check(a._menu_items()[a._msel] == ("move", "Move to BLUE (1)"), "menu: Move names the card")
    r.press("CONFIRM")
    check(len(r.files("flash")) == 1 and len(r.files("sdcard_1")) == 2 and a.status == "Moved to BLUE (1)", "Move: moved")
    r.done()
    r = Rig(only_one=True)
    r.keys("C C C C")
    check([x[0] for x in r.a._menu_items()] == ["back", "delete"], "no card: no Move in the menu")
    r.keys("F F")
    check(r.a._extras() == ("Delete all",), "no card: no Move all")
    r.done()
    r = Rig()
    r.keys("C A C C C D")
    def full(*a): raise OSError(errno.ENOSPC, "No space")
    r.a._move_file = full
    r.press("CONFIRM")
    check(len(r.files("flash")) == 3 and r.a.status == "No room left", "Move, card full: says so, and the shot stays")
    r.done()


def test_all_on_badge():
    r = Rig(flash=3, sd=2)
    a = r.a
    r.keys("C A C A C")
    check(a._page == "ask", "Delete all asks")
    r.keys("C"); check(len(r.files("flash")) == 3, "Keep keeps them")
    r.keys("A A")
    r.press("CONFIRM"); r.idle(3)
    check(r.files("flash") == [] and len(r.files("sdcard_1")) == 5, "Move all: all moved")
    check(a.status.startswith("Moved 3 to"), "Move all: says how many (%s)" % a.status)
    r.done()
    r = Rig(flash=3, sd=0)
    r.keys("C A C A A")
    BUS.send(Down(Button("CONFIRM"))); r.idle(2); BUS.send(Down(Button("CANCEL"))); r.idle()
    check(len(r.files("flash")) == 2 and not r.a._queue and r.a.status == "Stopped. Moved 1", "Move all: F stops it")
    r.done()
    r = Rig(flash=3)
    r.keys("C A C A D C D C")
    check(r.a._page != "ask" or r.a._asking == "one" or r.files("flash") == [], "never deletes without asking")
    r.done()
    r = Rig(flash=3)
    r.keys("C A C A C D C")
    check(r.files("flash") == [] and len(r.files("sdcard_1")) == 2, "Delete all: the badge's only")
    r.done()


def test_settings():
    r = Rig()
    a = r.a
    r.keys("A C")
    r.keys("B"); check(SETTINGS["screengrab_card"] == "flash" and a._value("Save to") == "Badge", "Save to: Badge")
    r.keys("B"); check(a._value("Save to") == "BLUE (1)", "Save to: the card, by its name")
    r.keys("B"); check(SETTINGS["screengrab_card"] is None and a._value("Save to") == "Auto", "Save to: round to Auto")
    for row, key in (("Delay", "screengrab_delay"), ("Round mask", "screengrab_mask"), ("Move to card", "screengrab_automove"),
                     ("Start at boot", "screengrab_autostart"), ("F key", "screengrab_cancel_quits"), ("Colours", "app_colours")):
        r.keys("D")
        was = a._value(row)
        r.keys("B"); check(a._value(row) != was and key in SETTINGS, "%s: B changes and saves it" % row)
        r.keys("E"); check(a._value(row) == was, "%s: E changes it back" % row)
    r.keys("C C C F"); check(sg.look.which() == 0 and a._page == "main", "C changes a value too")
    a._delay_s = 7  # set by hand somewhere
    a._change("Delay", 1); check(a._delay_s in sg.DELAYS, "Delay: from an odd value to one on the list")
    r.done()


def test_leaving_with_the_web_page_on():
    r = Rig()
    a = r.a
    a.minimised, a._cancel_quits, quits = 0, True, []
    a._quit = lambda: quits.append(1)
    a._web = FakeWeb()
    r.keys("F"); check(not quits and a.minimised == 1, "F hides the app while the web page is on, even set to Close")
    check(SAID[-1] == "Screengrab webserver running", "and says so")
    a._web = None
    r.keys("F"); check(quits and a.minimised == 1, "with the page off, F closes it again")
    r.done()


def test_web_names():
    r = Rig()
    sg.gc = types.SimpleNamespace(collect=lambda: 0, mem_free=lambda: 1 << 20)
    names = [(s["name"], s["title"]) for s in r.a.web_status()["storages"]]
    check(names == [("flash", "Badge"), ("sdcard_1", "BLUE (1)")], "the web page is told what the badge calls each storage")
    r.done()


def test_radio():
    r = Rig()
    a = r.a
    now = {"pm": 1}

    class Wlan:
        PM_NONE = 0

        def config(self, what=None, pm=None):
            if pm is not None:
                now["pm"] = pm
            return now["pm"]
    module("network", WLAN=lambda which: Wlan(), STA_IF=0)
    a.web_awake(); check(now["pm"] == 0, "the radio stays awake while the page is on")
    now["pm"] = 1  # the firmware does this every 10 s
    a.web_awake(); check(now["pm"] == 0, "and is woken again")
    a._radio_rest(); check(now["pm"] == 1 and a._pm is None, "afterwards it is as it was")
    del sys.modules["network"]
    r.done()


def test_timelapse():
    r = Rig()
    a = r.a
    r.keys("D C C")
    check(a._tl_on, "Time-lapse: C starts it")
    a._tl_count = 1
    r.keys("C"); check(not a._tl_on and SAID[-1] == "Time-lapse stopped: 1 shot", "C stops it and says how many")
    r.cards.clear()
    r.press("CONFIRM"); check(not a._tl_on and a.status == "Needs an SD card", "no card: says so")
    r.done()


class FakeWeb:
    pin, port, requests, signins, qr_token, idle_s = "123456", 80, 0, 0, "tok", 600
    def new_qr_token(self): self.qr_token += "x"
    def idle_left(self): return 540
    def qr_valid(self): return True
    def stop(self): pass


def test_web_pages():
    r = Rig()
    a = r.a
    def start():
        a._web = FakeWeb(); return ""
    a.web_start = start
    r.keys("D D C C"); check(a._page == "connect", "Web page: C starts it and shows the address")
    r.keys("C"); check(a._page == "signin" and a._web.qr_token == "tokx", "C: the QR code, a new one")
    r.keys("F F"); check(a._page == "web" and a._web, "F, F: its settings, still on")
    first = a._web
    r.keys("D B"); check(a._web is not first and a._web and a._page == "web", "a change while it is on restarts it")
    r.keys("F C"); check(a._page == "connect", "opening it again shows the address")
    a.web_idle_off(); r.idle(); check(a._page == "web", "it switched itself off: its settings")
    a.web_start = lambda: "No Wi-Fi"
    r.press("CONFIRM"); check(a._page == "web" and a.status == "No Wi-Fi", "it can't start: says why")
    a._web, a._web_ap, a.web_start = FakeWeb(), ("Tildagon-1", "abc"), start
    a._go("connect")
    r.idle(8)
    r.keys("C"); check(a._page == "join", "hotspot: first the code to join")
    r.keys("C"); check(a._page == "signin", "then the one to sign in")
    r.keys("F F F"); check(a._page == "web", "F goes back through them")
    r.done()


def test_words():
    check(sg._short("shot_0024_20261228-201524.png") == "0024  28 Dec 20:15", "a shot's name: number, date, time")
    check(sg._short("shot_0003_3f2b8c1e-5a47-4d0e-9b61-7c2d4e8a1f90.png") == "0003  3f2b8c1e", "a name with no date")
    check(sg._short("shot_0007.png") == "0007", "an old name")
    check(sg._count(1) == "1 shot" and sg._count(0) == "No shots", "counts")
    r = Rig()
    r.a._target = lambda: ("/sdcard_1/screenshots", True)
    r.a._pending = b"x"
    sg.write_png, keep = lambda *a: None, sg.write_png
    r.a.background_update(16)
    check(SAID[-1] == "Saved 0001 to BLUE (1)", "a shot taken: says where it went")
    def bad(*a): raise OSError(errno.EIO, "io")
    sg.write_png = bad
    r.a._pending = b"x"
    r.a.background_update(16)
    check(SAID[-1] == "Shot not saved. The card has gone" and r.a._failed, "a shot not saved: says why")
    sg.write_png = keep
    r.done()


def test_web_deletes():
    r = Rig()
    a = r.a
    r.keys("C A C C C")  # the newest, with its menu open
    d = a._stor[a._ssel][1]
    a._forget_file(d, a._files[2]); check(a._page == "menu" and a._fsel == 0, "the web page deletes another: nothing changes here")
    a._forget_file(d, a._files[0]); check(a._page == "view" and len(a._files) == 1, "the one shown: the next is shown")
    a._forget_file(d, a._files[0]); check(a._page == "files" and a._lrow == 0, "the last one: an empty list")
    r.idle(); r.done()
    r = Rig()
    a = r.a
    r.keys("C A C D D")
    a._forget_file(a._stor[a._ssel][1], a._files[0]); check(a._lrow == 3, "in the list: the same shot stays picked")
    r.done()


def save_rig(external, n=3):
    r = Rig(flash=n, sd=n)
    d = r.dirs["sdcard_1" if external else "flash"]
    r.a._target = lambda: (str(d), external)
    return r, d


def test_save():
    for external, err, label in ((True, errno.EIO, "card, EIO (card pulled)"),
                                 (True, errno.ENOSPC, "card, full"),
                                 (False, errno.EIO, "flash, EIO")):
        r, d = save_rig(external)
        before = sorted(p.name for p in d.iterdir())
        WRITE_PNG["error"], WRITE_PNG["calls"] = OSError(err, os.strerror(err)), 0
        try:
            r.a._save(None)
            raised = False
        except OSError:
            raised = True
        after = sorted(p.name for p in d.iterdir())
        check(raised and after == before and WRITE_PNG["calls"] == 1, "save fails on %s: no shot deleted, no retry" % label)
        r.done()

    # flash full: drop the oldest and retry, as before
    r, d = save_rig(False)
    calls = {"n": 0}

    def full_once(path, fb, mask):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError(errno.ENOSPC, "No space")
        fake_write_png(path, fb, mask)

    sg.write_png = full_once
    WRITE_PNG["error"] = None
    path, ext = r.a._save(None)
    after = sorted(p.name for p in d.iterdir())
    check(calls["n"] == 2 and "shot_0001_20261201-000001.png" not in after and os.path.basename(path) in after,
          "flash full: oldest shot dropped, then saved")
    sg.write_png = fake_write_png
    r.done()

    # MicroPython style: OSError(28) with no .errno attribute set separately
    check(sg._errno(OSError(28)) == 28 and sg._errno(OSError("destination full")) is None, "_errno reads MicroPython errors")


def test_cards():
    """Which mounts count as cards: any big one at the top level, but not Gallery's disk in memory."""
    sizes = {"/": 8 << 20, "/gallery_ram": 512 << 10, "/sdcard_5": 1 << 30, "/sdcard_6_1": 1 << 30,
             "/hexpansion_2": 8 << 10, "/a/b": 1 << 30}
    mount, statvfs = sg.vfs.mount, os.statvfs
    sg.vfs.mount = lambda: [(object(), p) for p in sizes]
    os.statvfs = lambda p: (512, 512, sizes[p] // 512, 0, 0)
    try:
        check(sg.ScreenGrab()._cards() == ["sdcard_5", "sdcard_6_1"], "cards: not Gallery's memory disk, nor an EEPROM")
        del sizes["/sdcard_5"], sizes["/sdcard_6_1"]
        check(sg.ScreenGrab()._cards() == [], "no card in, Gallery open: no card, so shots go to flash")
    finally:
        sg.vfs.mount, os.statvfs = mount, statvfs


def test_update_from_source():
    """An app store update leaves 1.0.1's .py files: they go, and nothing else does."""
    src = (REPO / "__init__.py").read_text().split("\n_drop_old_source(__file__")[0]
    ns = {}
    exec(src, ns)
    d = pathlib.Path(tempfile.mkdtemp())
    for n in ("__init__.py", "app.py", "app.mpy", "qr.py", "qr.mpy", "web.html", "mine.py"):
        (d / n).write_text(n)
    ns["_drop_old_source"](str(d))
    check(sorted(p.name for p in d.iterdir()) == ["__init__.py", "app.mpy", "mine.py", "qr.mpy", "web.html"],
          "update from 1.0.1: old source removed, the rest kept")
    shutil.rmtree(d)


if __name__ == "__main__":
    ONLY = sys.argv[1:]  # e.g. test_save
    for t in [v for k, v in sorted(globals().items()) if k.startswith("test_") and (not ONLY or k in ONLY)]:
        print("--", t.__name__)
        t()
    print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
    sys.exit(1 if FAILS else 0)
