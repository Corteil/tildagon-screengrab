"""An SD card's name: the volume label computers show, kept in the card's top folder.
MicroPython can't get at it, so the FAT is read here, block by block. This file is the same in
every app that uses it: change it in tildagon-app-kit/shared, then copy it."""
import vfs

SD_PREFIX = "/sdcard"
LONGEST = 11
ALLOWED = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -_"
MOST = 4096        # sectors of the top folder to look through


def _word(b, i):
    return b[i] | b[i + 1] << 8


def _long(b, i):
    return _word(b, i) | _word(b, i + 2) << 16


class _Volume:
    def __init__(self, dev):
        self.dev = dev
        b = self.sector(0)
        start = 0
        if not self._is_fat(b):                       # partitioned: the first FAT one, as the badge does
            for i in range(446, 510, 16):
                start = _long(b, i + 8)
                if start:
                    v = self.sector(start)
                    if self._is_fat(v):
                        b = v
                        break
            else:
                raise OSError("Not a FAT card")
        if _word(b, 11) != 512:
            raise OSError("Not a FAT card")
        self.per = b[13]
        self.fat = start + _word(b, 14)
        size, entries = _word(b, 22), _word(b, 17)
        self.root = 0 if size else _long(b, 44)       # FAT32: the top folder is a chain of clusters
        self.top = self.fat + b[16] * (size or _long(b, 36))
        self.count = (entries * 32 + 511) // 512
        if not self.per:
            raise OSError("Not a FAT card")

    @staticmethod
    def _is_fat(b):
        return b[510] == 0x55 and b[511] == 0xAA and b[0] in (0xE8, 0xE9, 0xEB) and (
            bytes(b[54:57]) == b"FAT" or bytes(b[82:87]) == b"FAT32")

    def sector(self, n):
        b = bytearray(512)
        self.dev.readblocks(n, b)
        return b

    def sectors(self):
        """The top folder's sector numbers, in order."""
        if not self.root:
            for i in range(self.count):
                yield self.top + i
            return
        c, left = self.root, MOST
        while 2 <= c < 0x0FFFFFF8 and left > 0:
            for i in range(self.per):
                yield self.top + (c - 2) * self.per + i
            left -= self.per
            c = _long(self.sector(self.fat + c // 128), c % 128 * 4) & 0x0FFFFFFF

    def find(self):
        """(the label's place, the first free place), each (sector number, offset, is it past the
        last file) or None."""
        free = None
        for n in self.sectors():
            b = self.sector(n)
            for i in range(0, 512, 32):
                if b[i] == 0:
                    return None, free or (n, i, True)
                if b[i] == 0xE5:
                    free = free or (n, i, False)
                elif b[i + 11] & 0x0F != 0x0F and b[i + 11] & 0x18 == 0x08:
                    return (n, i, False), free
        return None, free

    def after(self, sector):
        """The top folder's next sector, or None."""
        it = self.sectors()
        for n in it:
            if n == sector:
                return next(it, None)


def read(dev):
    """The card's name, or "" if it has none or can't be read."""
    try:
        v = _Volume(dev)
        at = v.find()[0]
        if not at:
            return ""
        b = v.sector(at[0])[at[1]:at[1] + LONGEST]
        name = "".join(chr(c) if 32 <= c < 127 else "?" for c in b).rstrip()
        return "" if name == "NO NAME" else name
    except (OSError, IndexError):
        return ""


def check(name):
    """The name as it will be on the card. "" takes the name away."""
    name = name.strip().upper()
    if len(name) > LONGEST:
        raise ValueError("Up to %d letters" % LONGEST)
    if any(c not in ALLOWED for c in name):
        raise ValueError("Letters, digits, - and _")
    return name


def write(dev, name):
    """Name a card that is not mounted. Changes only the label's own entry in the top folder."""
    name = check(name)
    v = _Volume(dev)
    at, free = v.find()
    if not at and not name:
        return
    if not at and not free:
        raise OSError("Top folder is full")
    n, i, last = at or free
    b = v.sector(n)
    if not name:
        b[i] = 0xE5
    else:
        if not at:
            for k in range(32):
                b[i + k] = 0
            b[i + 11] = 0x08
            b[i + 24] = 0x21                          # 1 January 1980
            if last:                                  # keep the mark that says where the files end
                if i < 480:
                    b[i + 32] = 0
                else:
                    more = v.after(n)
                    if more is not None and v.sector(more)[0]:
                        raise OSError("Top folder is full")
        text = name + " " * (LONGEST - len(name))
        for k in range(LONGEST):
            b[i + k] = ord(text[k])
    dev.writeblocks(n, b)
    if read(dev) != name:
        raise OSError("The name didn't save")


def device(path, apps):
    """The block device mounted at path, from the SD hexpansions' apps; None if that can't be told."""
    others = [p for _fs, p in vfs.mount() if p.startswith(SD_PREFIX)]
    rest = []
    for a in apps:
        at, cards = getattr(a, "mounts", None), getattr(a, "cards", None)
        if isinstance(at, dict) and isinstance(cards, dict):
            for n, p in at.items():
                if p in others and n in cards:
                    if p == path:
                        return cards[n]
                    others.remove(p)
        else:
            rest.append(a)
    if others != [path]:                              # with two left, a guess could name the wrong card
        return None
    import machine
    found = [v for a in rest for v in getattr(a, "__dict__", {}).values() if isinstance(v, machine.SDCard)]
    return found[0] if len({id(v) for v in found}) == 1 else None


def rename(path, name, apps):
    """Name the card mounted at path. It is unmounted for a moment: the badge keeps a piece of
    the card in memory, and could write that back over the new name."""
    name = check(name)
    dev = device(path, apps)
    if dev is None:
        raise OSError("Can't name this card")
    vfs.umount(path)
    try:
        write(dev, name)
    finally:
        vfs.mount(dev, path)
    return name
