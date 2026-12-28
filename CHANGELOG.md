# Changelog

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
