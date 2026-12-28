"""Storage tile, viewer and save tests, run on a computer (no badge needed).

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


class FakeButtons:
    """Buttons held down this frame; pressed() reports each press once."""

    def __init__(self, _app=None):
        self.down = set()
        self.fresh = set()

    def get(self, b):
        return b in self.down

    def pressed(self, b):
        if b in self.fresh:
            self.fresh.discard(b)
            return True
        return False

    def clear(self):
        self.down.clear()
        self.fresh.clear()


class App:
    def __init__(self):
        pass

    def minimise(self):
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
    time.ticks_ms = lambda: int(time.monotonic() * 1000)
    time.ticks_add = lambda t, d: t + d
    time.ticks_diff = lambda a, b: a - b
    module("app", App=App)
    module("display", get_framebuffer=lambda: bytearray(240 * 240 * 2))
    module("settings", get=lambda k, default=None: SETTINGS.get(k, default),
           set=lambda k, v: SETTINGS.__setitem__(k, v), save=lambda: None)
    module("vfs", mount=lambda: [])
    module("app_components"); module("app_components.dialog", TextDialog=object)
    module("events"); module("events.input", Buttons=FakeButtons, BUTTON_TYPES={b: b for b in BUTTONS},
                             ButtonDownEvent=object, ButtonUpEvent=object)
    module("events.keyboard", KEYBOARD_BUTTONS={})
    bus = types.SimpleNamespace(on=lambda *a, **k: None, on_async=lambda *a, **k: None, emit=lambda *a, **k: None)
    module("system"); module("system.eventbus", eventbus=bus)
    module("system.scheduler"); module("system.scheduler.events", RequestForegroundPushEvent=object)
    module("system.notification"); module("system.notification.events", ShowNotificationEvent=lambda **k: None)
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
    """A ScreenGrab on the storage tile, with shots on "flash" and "sdcard_1"."""

    def __init__(self, flash=3, sd=2, only_one=False):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.dirs = {"flash": self.tmp / "flash", "sdcard_1": self.tmp / "sd"}
        stor = []
        for name, count in (("flash", flash), ("sdcard_1", sd)):
            if only_one and name == "sdcard_1":
                continue
            d = self.dirs[name]
            d.mkdir()
            for i in range(1, count + 1):
                (d / ("shot_%04d_20261201-0000%02d.png" % (i, i))).write_bytes(b"png%d" % i)
            stor.append((name, str(d), count, 1 << 30))
        a = sg.ScreenGrab()
        a._unsupported = False
        a._free = lambda root: 1 << 30
        a._stor = stor
        a._scan_storages = lambda: None
        a._check_view = lambda: None
        a._tname = "sdcard_1"
        a._face, a._lvl, a._ssel = 1, 0, 0  # storage list, flash selected
        self.a = a

    def files(self, name):
        return sorted(p.name for p in self.dirs[name].iterdir()) if self.dirs[name].exists() else []

    def press(self, *names):
        """Press and release a button (or a few together), one frame each."""
        b = self.a.button_states
        for n in names:
            b.down.add(n)
            b.fresh.add(n)
        self.a._update(16)
        b.down.clear()
        b.fresh.clear()
        self.a._update(16)  # the release frame, where LEFT/RIGHT taps count

    def done(self):
        shutil.rmtree(self.tmp)


def test_navigation_never_moves():
    r = Rig()
    a = r.a
    before = (r.files("flash"), r.files("sdcard_1"))
    r.press("RIGHT")
    check(a._face == 1 and a._lvl == 1, "storage list: RIGHT opens the file list")
    r.press("RIGHT")
    check(a._face == 5, "file list: RIGHT opens the viewer (it used to move the shot)")
    check((r.files("flash"), r.files("sdcard_1")) == before, "no file moved or deleted by RIGHT")
    r.press("CANCEL")
    check(a._face == 1 and a._lvl == 1, "viewer: F goes back to the file list")
    r.press("CONFIRM")
    check(a._face == 5 and not a._menu, "file list: OK opens the viewer, menu closed")
    r.done()


def test_flip_and_menu_keys():
    r = Rig(flash=3)
    a = r.a
    r.press("RIGHT"); r.press("CONFIRM")  # into the viewer on the newest shot
    first = a._files[a._fsel]
    r.press("RIGHT")
    check(a._fsel == 1, "viewer: RIGHT shows the next shot")
    r.press("LEFT")
    check(a._fsel == 0 and a._files[a._fsel] == first, "viewer: LEFT shows the previous shot")
    r.press("LEFT")
    check(a._fsel == 2, "viewer: LEFT from the first wraps to the last")
    r.press("UP"); r.press("DOWN")
    check(a._fsel == 2 and a._face == 5, "viewer: UP/DOWN don't flip or leave")
    r.press("CONFIRM")
    check(a._menu and a._msel == 0, "viewer: OK opens the options menu on 'Back to viewer'")
    check([x[0] for x in a._menu_items()] == ["back", "move", "delete"], "menu: Back, Move, Delete")
    r.press("RIGHT"); r.press("LEFT")
    check(a._fsel == 2 and a._menu, "menu open: LEFT/RIGHT don't change the shot")
    r.press("CONFIRM")
    check(not a._menu and a._face == 5, "menu: OK on 'Back to viewer' closes it")
    r.press("CONFIRM"); r.press("CANCEL")
    check(not a._menu and a._face == 5, "menu: F closes the menu, still in the viewer")
    r.press("CANCEL")
    check(a._face == 1 and a._lvl == 1, "viewer: F (menu closed) leaves the viewer")
    r.press("CANCEL")
    check(a._face == 1 and a._lvl == 0, "file list: F goes back to the storage list")
    r.done()


def test_delete_needs_two_oks():
    r = Rig(flash=3)
    a = r.a
    r.press("RIGHT"); r.press("CONFIRM")
    shown = a._files[a._fsel]
    r.press("CONFIRM"); r.press("DOWN"); r.press("DOWN")  # menu -> Delete
    check(a._menu_items()[a._msel][0] == "delete", "menu: DOWN DOWN reaches Delete")
    r.press("CONFIRM")
    check(shown in r.files("flash") and a._mconfirm, "Delete: first OK only asks")
    r.press("UP")
    check(not a._mconfirm, "moving the highlight cancels the pending OK")
    r.press("DOWN"); r.press("CONFIRM"); r.press("CANCEL")
    check(shown in r.files("flash") and not a._menu, "Delete then F: nothing deleted, menu closed")
    r.press("CONFIRM"); r.press("DOWN"); r.press("DOWN"); r.press("CONFIRM"); r.press("CONFIRM")
    check(shown not in r.files("flash") and len(r.files("flash")) == 2, "Delete: second OK deletes that shot only")
    check(a._face == 5 and not a._menu and len(a._files) == 2, "after Delete: back in the viewer on the next shot")
    r.done()


def test_move_needs_two_oks():
    r = Rig(flash=2, sd=1)
    a = r.a
    r.press("RIGHT"); r.press("CONFIRM")
    shown = a._files[a._fsel]
    r.press("CONFIRM"); r.press("DOWN")
    check(a._menu_items()[a._msel] == ("move", "Move to sdcard_1"), "menu: Move names the destination")
    r.press("CONFIRM")
    check(shown in r.files("flash"), "Move: first OK only asks")
    r.press("CONFIRM")
    check(shown not in r.files("flash") and len(r.files("sdcard_1")) == 2, "Move: second OK moves it to the card")
    check(a.status == "Moved to sdcard_1", "Move: says where it went")
    r.done()


def test_no_move_without_other_storage():
    r = Rig(flash=2, only_one=True)
    a = r.a
    r.press("RIGHT"); r.press("CONFIRM"); r.press("CONFIRM")
    check([x[0] for x in a._menu_items()] == ["back", "delete"], "one storage: no Move in the menu")
    r.done()


def test_last_shot_deleted():
    r = Rig(flash=1)
    a = r.a
    r.press("RIGHT"); r.press("CONFIRM"); r.press("CONFIRM"); r.press("DOWN"); r.press("DOWN")
    r.press("CONFIRM"); r.press("CONFIRM")
    check(r.files("flash") == [] and a._face == 1 and a._lvl == 1, "deleting the last shot returns to the list")
    r.done()


def test_combo_does_not_flip():
    r = Rig(flash=3)
    a = r.a
    r.press("RIGHT"); r.press("CONFIRM")
    r.press("LEFT", "RIGHT")
    check(a._fsel == 0 and a._face == 5, "LEFT+RIGHT together (the grab combo) doesn't flip")
    r.done()


class FakeCtx:
    """Records the text drawn; any other drawing call just chains."""
    CENTER = MIDDLE = 0

    def __init__(self):
        self.texts, self.images = [], []

    def text(self, t):
        self.texts.append(t)
        return self

    def image(self, path, *a):
        self.images.append(path)
        return self

    def __getattr__(self, name):
        return lambda *a, **k: self


def test_draw():
    r = Rig(flash=3)
    a = r.a
    a.draw_overlays = lambda ctx: None
    r.press("RIGHT")
    ctx = FakeCtx(); a.draw(ctx)
    check("OK: view   F: back" in ctx.texts, "file list hint: OK: view   F: back")
    r.press("CONFIRM")
    ctx = FakeCtx(); a.draw(ctx)
    check(len(ctx.images) == 1 and ctx.images[0].endswith(a._files[a._fsel]), "viewer draws the selected shot")
    check("L/R: prev/next   OK: options" in ctx.texts and "F: back to list" in ctx.texts, "viewer hints shown on opening")
    check(any("(1/3)" in t for t in ctx.texts), "viewer shows the position (1/3)")
    a._ui_ms = 0
    ctx = FakeCtx(); a.draw(ctx)
    check(ctx.texts == [], "viewer hints fade: just the shot")
    r.press("CONFIRM")
    ctx = FakeCtx(); a.draw(ctx)
    check(ctx.texts[:1] == ["Options"] and "Back to viewer" in ctx.texts and "Move to sdcard_1" in ctx.texts
          and "Delete" in ctx.texts and "OK: choose   F: close" in ctx.texts, "menu draws its rows and hint")
    r.press("DOWN"); r.press("DOWN"); r.press("CONFIRM")
    ctx = FakeCtx(); a.draw(ctx)
    check("OK again to delete" in ctx.texts, "menu shows 'OK again to delete'")
    r.done()


def test_web_delete_while_viewing():
    r = Rig(flash=2)
    a = r.a
    r.press("RIGHT"); r.press("CONFIRM"); r.press("CONFIRM")  # viewer, menu open
    d, shown = a._stor[a._ssel][1], a._files[a._fsel]
    a._forget_file(d, shown)
    check(a._face == 5 and not a._menu and len(a._files) == 1 and a._files[a._fsel] != shown,
          "web deletes the shown shot: viewer moves on, menu closed")
    a._forget_file(d, a._files[0])
    check(a._face == 1 and a._lvl == 1, "web deletes the last one: back to the list")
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


ONLY = sys.argv[1:]  # e.g. test_save
for t in [v for k, v in sorted(globals().items()) if k.startswith("test_") and (not ONLY or k in ONLY)]:
    print("--", t.__name__)
    t()
print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
