"""How the store apps look: colours, and text that fits the round screen. See STYLE.md.
This file is the same in every app that uses it: change it in tildagon-app-kit/shared, then copy it.

    look.load()                                when the app opens or comes to the front
    look.clear(ctx)
    look.title(ctx, "Camera")
    look.line(ctx, "Photo: 3MP", y, picked)    a line of a list
    look.text(ctx, "Saved", y, "OK")           any text, shortened to fit where it is
    look.hint(ctx, inputs.hint(C="save"))
    look.message(ctx, "Card is full", "BAD")
    look.NAMES[look.which()]                   for the Colours line in the settings
    look.change(1)                             the next set, for every app"""
import math

try:
    import settings
except ImportError:
    settings = None

KEY = "app_colours"
SETS = ("normal", "contrast", "colourblind")
NAMES = ("Normal", "High contrast", "Colour blind")
COLOURS = {        # one for each set
    "TEXT": ((1, 1, 1), (1, 1, 1), (1, 1, 1)),
    "MUTED": ((0.62, 0.62, 0.68), (1, 1, 1), (0.62, 0.62, 0.68)),
    "DIM": ((0.2, 0.2, 0.26), (1, 1, 0), (0.2, 0.2, 0.26)),
    "ACCENT": ((0.3, 0.8, 1), (0, 0, 0), (1, 1, 1)),
    "OK": ((0.2, 0.9, 0.4), (0.45, 0.75, 1), (0.25, 0.6, 1)),
    "WARN": ((1, 0.7, 0.1), (1, 1, 0.3), (1, 0.95, 0.5)),
    "BAD": ((1, 0.35, 0.35), (1, 0.55, 0.2), (0.9, 0.4, 0)),
}
RADIUS = 116       # a little inside the glass
SMALL, TINY, BIG = 18.2, 14.6, 26
TITLE_Y, HINT_Y = -92, 92
SCROLL, PAUSE_MS = 40, 1000     # pixels a second; how long it stays at each end
_set = 0


def load():
    global _set
    value = settings.get(KEY) if settings else None
    _set = SETS.index(value) if value in SETS else 0


def which():
    return _set


def change(step=1):
    global _set
    _set = (_set + step) % len(SETS)
    if settings:
        settings.set(KEY, SETS[_set])
        settings.save()


def colour(name):
    return COLOURS[name][_set]


def tiny():
    """The size of titles and hints: high contrast has no small text."""
    return SMALL if _set == 1 else TINY


def width(y, size=SMALL):
    """How wide a line of text can be, with its middle at y."""
    edge = abs(y) + size / 2
    return 2 * math.sqrt(max(0, RADIUS * RADIUS - edge * edge))


def fit(ctx, s, wide, tail=0):
    """s, shortened with ".." to be no wider than that. The last `tail` letters stay: ".JPG"."""
    if ctx.text_width(s) <= wide:
        return s
    end = s[-tail:] if tail else ""
    s = s[:-tail] if tail else s
    while len(s) > 1 and ctx.text_width(s + ".." + end) > wide:
        s = s[:-1]
    return s + ".." + end


def wrap(ctx, s, wide):
    """s as lines no wider than that. A word that is too long keeps its own line."""
    out = []
    for part in s.split("\n"):
        row = ""
        for word in part.split():
            if row and ctx.text_width(row + " " + word) > wide:
                out.append(row)
                row = word
            else:
                row = row + " " + word if row else word
        out.append(row)
    return out


def _font(ctx, size, align=None):
    ctx.font_size = size
    ctx.text_align = ctx.CENTER if align is None else align
    ctx.text_baseline = ctx.MIDDLE


def clear(ctx):
    ctx.rgb(0, 0, 0).rectangle(-120, -120, 240, 240).fill()


def text(ctx, s, y, name="TEXT", size=SMALL, tail=0):
    _font(ctx, size)
    s = fit(ctx, s, width(y, size), tail)
    ctx.rgb(*colour(name)).move_to(0, y).text(s)


def title(ctx, s):
    text(ctx, s, TITLE_Y, "MUTED", tiny())


def hint(ctx, s):
    """In one row, or one for each button if that is too wide, as "Enter: save  Esc: back" is."""
    _font(ctx, tiny())
    rows = [s] if ctx.text_width(s) <= width(HINT_Y, tiny()) else s.split("  ")[-2:]
    for i, row in enumerate(rows):
        text(ctx, row, HINT_Y + 17 * i - (13 if len(rows) > 1 else 0), "MUTED", tiny())


def line(ctx, s, y, picked=False, ms=0, tail=0):
    """A line of a list. The picked one has a bar, and scrolls if it is too long: ms is how long it
    has been picked."""
    if not picked:
        text(ctx, s, y, tail=tail)
        return
    wide = min(200, width(y, 26))
    ctx.rgb(*colour("DIM")).rectangle(-wide / 2, y - 13, wide, 26).fill()
    _font(ctx, SMALL)
    ctx.rgb(*colour("ACCENT"))
    wide -= 8
    over = ctx.text_width(s) - wide
    if over <= 0:
        ctx.move_to(0, y).text(s)
        return
    slide = over * 1000 / SCROLL
    t = ms % (2 * (slide + PAUSE_MS))
    if t > slide + PAUSE_MS:       # and back again
        t = 2 * (slide + PAUSE_MS) - t
    shift = max(0, min(over, over * (t - PAUSE_MS / 2) / slide))
    ctx.save()
    ctx.rectangle(-wide / 2, y - 13, wide, 26).clip()
    _font(ctx, SMALL, ctx.LEFT)
    ctx.move_to(-wide / 2 - shift, y).text(s)
    ctx.restore()


def message(ctx, s, name="TEXT", y=0):
    """On a black band over whatever is there, on up to four lines."""
    _font(ctx, SMALL)
    rows = wrap(ctx, s, 190)[:4]
    high = 22 * len(rows)
    ctx.rgb(0, 0, 0).rectangle(-120, y - high / 2 - 6, 240, high + 12).fill()
    for i, row in enumerate(rows):
        text(ctx, row, y - high / 2 + 11 + 22 * i, name)
