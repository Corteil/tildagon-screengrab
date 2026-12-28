"""The SD cards that are in, what to call them, and which one an app should use. Needs label.py.
This file is the same in every app that uses it: change it in tildagon-app-kit/shared, then
copy it.

    choice = sdcards.Choice("camera_card")     # the name of the setting to keep it in
    cards, card = choice.look()
    not cards                                  no card is in
    card                                       use card.path, and call it card.title
    cards but no card                          ask which, then choice.use(one of cards)
"""
import vfs

from . import label

try:
    import settings
except ImportError:
    settings = None


def _apps():
    try:
        from system.scheduler import scheduler
        return scheduler.apps
    except ImportError:
        return ()


def paths():
    """Where the cards are mounted, by any driver: /sdcard, /sdcard_1, /sdcard_6_2 ..."""
    return sorted(m[1] for m in vfs.mount() if m[1].startswith(label.SD_PREFIX))


class Card:
    def __init__(self, path):
        self.path = path
        dev = label.device(path, _apps())
        self.name = label.read(dev) if dev else ""
        place = path[len(label.SD_PREFIX):].strip("_")
        if self.name:
            self.title = self.name + (" (%s)" % place if place else "")
        else:
            self.title = "Card " + place if place else "SD card"


class Choice:
    def __init__(self, key):
        self.key = key
        self.cards = []

    def look(self, again=False):
        """(cards, the one to use or None). Cheap enough for every frame: names are only read when
        cards came or went, or `again`: do that just before writing."""
        now = paths()
        if again or now != [c.path for c in self.cards]:
            self.cards = [Card(p) for p in now]
        return self.cards, self._pick()

    def _pick(self):
        if len(self.cards) < 2:
            return self.cards[0] if self.cards else None
        name, _, path = (settings.get(self.key) or "" if settings else "").partition("@")
        # A card with a name is known by it, in any port; one without only by its place.
        same = [c for c in self.cards if c.name == name and (name or c.path == path)]
        if len(same) > 1:
            same = [c for c in same if c.path == path]
        return same[0] if same else None

    def use(self, card):
        if settings:
            settings.set(self.key, card.name + "@" + card.path)
            settings.save()
