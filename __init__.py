"""
Screengrab app for the Tildagon.

License: MIT
"""


def _drop_old_source(here):
    """Remove each x.py that has an x.mpy beside it. Releases are compiled since
    1.1.0, and the app store's update writes over the old folder without deleting
    anything. MicroPython imports x.py before x.mpy, so 1.0.1 would go on running.
    This file is never compiled."""
    import os
    try:
        names = os.listdir(here)
    except OSError:
        return
    for n in names:
        if n.endswith(".mpy") and n[:-4] + ".py" in names:
            try:
                os.remove(here + "/" + n[:-4] + ".py")
            except OSError:
                pass


_drop_old_source(__file__.rsplit("/", 1)[0] if "/" in __file__ else ".")

from .app import ScreenGrab
