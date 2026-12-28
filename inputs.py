"""Buttons, joystick and keyboards, for both badges, and the hint that says which to press.
This file is the same in every app that uses it: change it in tildagon-app-kit/shared, then copy it.

    self.inputs = inputs.Inputs(self)          in the app's __init__
    for key in self.inputs.keys(delta):        in update(), each time
    self.inputs.hint(C="save", F="back")       "C: save  F: back", or "Enter: save  Esc: back"
    self.inputs.held("RIGHT")                  is it down now? For a long press
    self.inputs.flush()                        after a slow job, and when a new page opens

keys() gives, in the order they were pressed:
    UP DOWN LEFT RIGHT CONFIRM CANCEL          the badge, the joystick, arrows, Enter, Esc
    SQUARE TRIANGLE CROSS CIRCLE CLOUD DIAMOND the Keebdexpansion's shape keys, or F1 to F6
    TAB UNTAB BACKSPACE DELETE HOME END        a keyboard (Page Up is TRIANGLE, Page Down CROSS)
    "CTRL+S"                                   Ctrl with any key
    "a" "A" "7" "?" " "                        what was typed, always one letter long
Held, the arrows, Backspace, Delete, Triangle and Cross repeat. Nothing else does."""
import time

from events.input import BUTTON_TYPES, ButtonDownEvent, ButtonUpEvent
from system.eventbus import eventbus

KEYS = ("CONFIRM", "CANCEL", "UP", "DOWN", "LEFT", "RIGHT")
SHAPES = ("SQUARE", "TRIANGLE", "CROSS", "CIRCLE", "CLOUD", "DIAMOND")
SAME = {"PAGEUP": "TRIANGLE", "PAGEDOWN": "CROSS", "SPACE": " "}
for _i in range(6):
    SAME["F%d" % (_i + 1)] = SHAPES[_i]
NAMED = SHAPES + ("TAB", "BACKSPACE", "DELETE", "HOME", "END")
REPEATS = ("UP", "DOWN", "LEFT", "RIGHT", "BACKSPACE", "DELETE", "TRIANGLE", "CROSS")
ON_KEYBOARD = {"C": "Enter", "F": "Esc", "A": "Up", "D": "Down", "E": "Left", "B": "Right"}
HOLD_MS, REPEAT_MS = 500, 200    # five a second: 70 was too fast to stop where you want
SLOW_MS = 100      # a frame counts for at most this long towards a hold, so a slow one can't fake it
AWAY_MS = 600      # no keys() for this long: the app has just come to the front, or was busy
PAUSE_MS = 500     # then C and F only count once they have been up for this long
LOST_MS = 1000     # the badge repeats a button that is down, so without one for this long it is up
MOST = 16          # presses kept between two frames


class Inputs:
    def __init__(self, app):
        self.keyboard = False      # was the last press on a keyboard?
        self._queue = []
        self._down = {}            # name: [ms held, when the badge last said so, or None for a keyboard]
        self._ctrl = self._shift = False
        self._asked = self._paused = None
        eventbus.on(ButtonDownEvent, self._pressed, app)
        eventbus.on(ButtonUpEvent, self._released, app)

    def hint(self, **does):
        """hint(C="save", F="back"): C first, F last."""
        order = sorted(does, key=lambda k: (k == "F", k != "C", k))
        return "  ".join("%s: %s" % (ON_KEYBOARD[k] if self.keyboard else k, does[k]) for k in order)

    def flush(self):
        """Forget what was pressed. A C or F that is still down doesn't count until it was let go."""
        self._queue = []
        self._down = {}
        self._ctrl = self._shift = False
        self._paused = time.ticks_ms()

    def held(self, name):
        return name in self._down

    def _name(self, button):
        for name in KEYS:
            if BUTTON_TYPES[name] in button:
                return name
        key = button.find_parent_in_group("Keyboard")
        if key is None:
            return None
        name = SAME.get(key.name, key.name)
        return name if name in NAMED or len(name) == 1 else None

    def _modifier(self, button, down):
        key = button.find_parent_in_group("Keyboard")
        name = key.name if key else None
        if name in ("CTRL", "LCTRL"):
            self._ctrl = down
        elif name == "SHIFT":      # sent just before the key it goes with, and let go just after
            self._shift = down
        else:
            return False
        return True

    def _pressed(self, event):
        button, now = event.button, time.ticks_ms()
        keyboard = button.find_parent_in_group("Keyboard") is not None
        if keyboard or button.find_parent_in_group("Mouse") is None:
            self.keyboard = keyboard
        if self._asked is not None and time.ticks_diff(now, self._asked) > AWAY_MS:
            self.flush()
            self._asked = now
        if self._modifier(button, True):
            return
        name = self._name(button)
        if name is None:
            return
        held = self._down.get(name)
        if held and (held[1] is None or time.ticks_diff(now, held[1]) < LOST_MS):
            if held[1] is not None:
                held[1] = now      # the badge repeating a button that is still down
            return
        self._down[name] = [0, None if keyboard else now]
        if name in ("CONFIRM", "CANCEL") and not keyboard:
            if self._asked is None or self._paused is not None and time.ticks_diff(now, self._paused) < PAUSE_MS:
                self._paused = now
                return
        if len(name) == 1 and "A" <= name <= "Z" and not self._shift:
            name = name.lower()
        if self._ctrl:
            name = "CTRL+" + name.upper()
        elif self._shift and name == "TAB":
            name = "UNTAB"
        if len(self._queue) < MOST:
            self._queue.append(name)

    def _released(self, event):
        if not self._modifier(event.button, False):
            self._down.pop(self._name(event.button), None)

    def keys(self, delta=0):
        now = time.ticks_ms()
        if self._asked is None or time.ticks_diff(now, self._asked) > AWAY_MS:
            self.flush()
        self._asked = now
        out, self._queue = self._queue, []
        for name, held in list(self._down.items()):
            if held[1] is not None and time.ticks_diff(now, held[1]) > LOST_MS:
                del self._down[name]
            elif name in REPEATS and not self._ctrl:
                held[0] += min(delta, SLOW_MS)
                if held[0] >= HOLD_MS and name not in out:
                    held[0] -= REPEAT_MS
                    out.append(name)
        return out
