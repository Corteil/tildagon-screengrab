"""The web server must stay up: after an error while taking a connection, and when the Wi-Fi comes back with
another address. Runs on a computer: python3 tests/web_stay_test.py"""
import asyncio
import os
import sys
import time
import types
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
time.ticks_ms = lambda: int(time.monotonic() * 1000)
time.ticks_diff = lambda a, b: a - b
time.ticks_add = lambda a, b: a + b
asyncio.sleep_ms = lambda ms: asyncio.sleep(ms / 1000)
sys.print_exception = lambda e: None
sys.modules["display"] = types.ModuleType("display")
sys.modules["sg.pngenc"] = types.ModuleType("sg.pngenc")
sys.modules["sg.pngenc"].iter_png = None
pkg = types.ModuleType("sg")
pkg.__path__ = [ROOT]
sys.modules["sg"] = pkg
from sg import webserver as w  # noqa: E402

w.LOG = False
w.HOST_CHECK_MS = 100


class App:
    ip = "127.0.0.1"
    off = False

    def web_host(self):
        return self.ip

    def web_status(self, collect):
        return {"ok": 1}

    awake = 0

    def web_awake(self):
        self.awake += 1

    def web_idle_off(self):
        self.off = True


async def ask(ip, port):
    def go():
        try:
            return urllib.request.urlopen("http://%s:%d/api/status" % (ip, port), timeout=2).status
        except OSError as e:
            return repr(e)
    return await asyncio.get_running_loop().run_in_executor(None, go)


class Broken:
    """A listening socket that runs out of memory once."""
    def __init__(self, ls): self.ls = ls
    def close(self): self.ls.close()

    def accept(self):
        SERVER._ls = self.ls
        raise MemoryError


async def main():
    global SERVER
    app = App()
    s = SERVER = w.WebServer(app, None, 600, port=18080, host=app.ip)
    s.start()
    assert await ask(app.ip, 18080) == 200
    s._ls = Broken(s._ls)
    await asyncio.sleep(0.8)
    assert await ask(app.ip, 18080) == 200, "it died after an error"
    print("ok: stays up after an error")
    app.ip = None                      # the Wi-Fi is away
    await asyncio.sleep(0.3)
    app.ip = "127.0.0.2"               # and back, with another address
    await asyncio.sleep(0.4)
    assert await ask(app.ip, 18080) == 200, "it doesn't answer on the new address"
    print("ok: follows a new address")
    for _ in range(200):
        assert await ask(app.ip, 18080) == 200
    assert s.conns == 0
    print("ok: 200 requests")
    n = app.awake
    await asyncio.sleep(0.5)
    assert app.awake >= n + 3, "the radio may go back to sleep"
    print("ok: keeps the radio awake")
    s.idle_s, s.last_active = 1, time.ticks_ms() - 5000
    await asyncio.sleep(0.2)
    assert app.off, "it doesn't switch itself off"
    s.stop()
    print("ok: still switches itself off")


asyncio.run(main())
