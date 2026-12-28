# Changelog

## 1.2.0

- **New pages, in the style of our other apps.** One menu (Screengrabs, Time-lapse, Web page, Settings) instead of tiles
  to the left and right. Larger text, and three colour sets: normal, high contrast, colour blind.
- Cards are called by their names, and dates are written "28 Dec 20:15".
- E and B change a value. They act when let go, because together they take a shot.
- Deleting asks first, with "Keep" picked. Moving one shot no longer asks. Move all shows how far it is, and F stops it.
- "Move all" and "Delete all" are in the badge's list of shots.
- Hints name the keys of a keyboard after a press on one. F gets out on firmware that can't take shots.
- The web page stays up better: on your Wi-Fi the radio is kept awake while it is on, it follows a new address, and one
  error no longer ends it. In the browser, what failed is tried again.
- With the web page on, F hides the app and never closes it, and says "Screengrab webserver running".
- The web page calls storages what the badge does: "Badge" and "BLUE (6)", not "flash" and "sdcard_6".
- `tests/render.py` draws every page and checks that the text fits.

## 1.1.0

- **Saving never deletes shots on a card.** A failed save used to delete the
  oldest shot and retry on any error, card or flash, so a card pulled out or
  swapped mid-save (EIO) could lose every shot on it. Now only badge flash
  drops its oldest shot, and only when it is full (ENOSPC); any other failure
  just reports "Failed" and leaves the shots alone.
- **New viewer screen with an options menu.** In the shot list RIGHT no longer
  moves the shot (it was easy to press while trying to open one): OK or RIGHT
  opens the viewer. There LEFT/RIGHT flip through the shots, OK opens a menu
  (Back to viewer, Move to ..., Delete; Move and Delete need a second OK) and
  F goes back.
- **Gallery's disk in memory is not a card.** With Gallery open, shots could be
  saved to it and lost when Gallery closed.
- Releases are compiled. `__init__.py` removes 1.0.1's source files, which an app
  store update leaves behind and which would otherwise run instead.
- `tests/ui_test.py`: storage tile, viewer and save tests that run on a
  computer.

## 1.0.1

- Check for `display.get_framebuffer()` at start-up. On firmware without it
  the app shows a warning on the display and as a notification, and stays
  inactive instead of failing.

## 1.0.0

- Hold LEFT+RIGHT in any app to save the screen as a compressed PNG (own
  on-badge encoder), to an SD card if present, otherwise badge flash.
- Timestamped names (UUID until the clock is set), optional round mask.
- Tiles: Main, Capture (self-timer, time-lapse), Settings, Storage (move,
  delete, auto-move to SD), Web.
- On-badge viewer for saved shots.
- Web server: gallery, live mirror, remote control, optional PIN, one-time QR
  sign-in, Wi-Fi or own hotspot (8-char or four-word password), captive-portal
  sign-in for phones, changeable `tildagon.local` name.
- Optional start at boot (off by default).
