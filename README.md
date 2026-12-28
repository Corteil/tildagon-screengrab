# Screengrab

Tildagon badge app that saves a screenshot when you press **E + B** (left and right) together in
any app.

> **Firmware requirement:** Screengrab needs `display.get_framebuffer()`.
> The official firmware doesn't have it yet: it comes from the display-mirror
> pull request
> [emfcamp/badge-2024-software#454](https://github.com/emfcamp/badge-2024-software/pull/454)
> (still open), so builds without that PR can't take screenshots. There the
> app shows a WARNING screen and a notification instead of its menu, and does
> nothing else.
>
> The easy way to get it is the ready-built
> [test firmware](https://github.com/Corteil/tildagon-firmware-builds/releases/tag/v2.2.1-rc1-usbhost),
> which isn't an official EMF release and has its installing steps with it.
>
> Or build and flash the firmware with the PR added. The branch
> `pr-454-hazan-mirror` of
> [Corteil/badge-2024-software](https://github.com/Corteil/badge-2024-software)
> has it, and the build and flash steps (Docker, `ghcr.io/emfcamp/esp_idf`)
> are in the
> [HDMI hexpansion's README](https://github.com/Corteil/tildagon-HDMI-hextension#badge-side-driver).
> In short:
>
> ```sh
> git clone --recursive --branch pr-454-hazan-mirror https://github.com/Corteil/badge-2024-software.git
> cd badge-2024-software && ./scripts/firstTime.sh
> docker run --rm --env "TARGET=esp32s3" -v "$(pwd)":/firmware -u "$(id -u):$(id -g)" \
>   -e HOME=/tmp ghcr.io/emfcamp/esp_idf:v5.5.1
> ```

## Using Screengrab

1. Open **Screengrab**, then press F to hide it. It goes on running.
2. In any app, press **E and B together** (left and right on the joystick or a keyboard).
   "Saved 0024 to BLUE (6_1)" says it worked.

| Button | Does |
|---|---|
| A / D | move through a list |
| E / B | change a value, or the shot shown. They act when you let go, because together they take a shot |
| C | select |
| F | back; from the first page, hide the app (or close it: see **F key**) |

The first page says where shots are being saved, in words and in the icon: a dot for a card, a ring for
the badge, crossed out if the last shot wasn't saved.

Shots are 240x240 PNGs named `shot_<number>_<YYYYMMDD-HHMMSS>.png`, in UTC. The badge's clock is wrong until it
is set from the internet, which the app tries every 5 minutes. Until then the name ends in a random
reference instead of a date. They go in a `screenshots` folder on an SD card, with no limit. With no card in they
go to `/screenshots` on the badge, which keeps the newest 6.

### Screengrabs

**Select card** lists the badge and each card. C opens one, and B selects it for new shots ("In use"). The space left
is shown when there isn't much: under 5 MB on a card, or 200 KB on the badge.

The newest shot is first. C shows it on the whole screen, where E and B go to the ones beside it, and C opens its
menu: **Back**, **Move to** (another card, or the badge) and **Delete**, which asks first.

On the badge's own list, **Move all to a card** and **Delete all** are above the shots. Delete all asks first, and F
stops a move part way.

If a shot stays black, the badge hasn't enough free memory to show it: it takes about 500 KB. The app says so.

### Time-lapse

Takes a shot every 1 s to 1 h, in whatever app you are using. C starts and stops it. The first shot comes
after one full wait, so you can go to another app first. It needs an SD card, and stops if the card
goes or a shot can't be saved. It never starts by itself, and closing the app stops it.

### Settings

| Setting | |
|---|---|
| Save to | Auto (the first card, or the badge if there is none), Badge, or one of the cards. If that card isn't in, the first one that is |
| Delay | time between pressing E + B and the shot: off, or 1 s to 1 min. From 5 s, "Shot in 5 s" shows first |
| Round mask | makes the corners outside the round screen black in new shots |
| Move to card | moves shots from the badge to a card as soon as one is in |
| Start at boot | see [Start at boot](#bootpy): it needs a few lines in `/boot.py` |
| F key | Hide: F leaves the app running. Close: F stops it, and E + B does nothing until you open it again. While the web page is on, F only hides the app |
| Colours | normal, high contrast or colour blind, for every app that has the setting |

## Web server

Open **Web page** and press C to use the badge from a browser: browse,
download, move and delete shots, see the screen live, and take shots
(after a delay, or a time-lapse) from there. It is off to begin with, never starts
by itself, and uses no memory while off.

The badge then shows the address and the PIN, and with a hotspot the network to join and its password, large
enough to read across a table. C goes on to **QR codes**, so a phone can do the typing:

1. **Join the Wi-Fi** (hotspot only): the phone's camera offers to join, with no password to type.
2. **Sign in**: opens the page already signed in, with no PIN to type. The code works **once**, and for 10
   minutes, so a copy of the link is no use to anybody. The screen says "Signed in" when a phone has used it,
   and C makes another. With no PIN it is only the address. On your Wi-Fi the phone has to be on
   the same network already, so there is only this one.

F goes back a page at a time, to the settings, where C stops the web page. While it is on, the first page says
"Web page: on". A change to the PIN, the network or the password restarts it.

| Setting | |
|---|---|
| Ask for a PIN | Yes (to begin with): six digits, shown only on the badge and new each time. No: anybody on the network can see your screen, and the badge says "No PIN: open to all" |
| Network | Wi-Fi: the network the badge is on. Hotspot: the badge makes its own, `Tildagon-xxxx`, at `http://192.168.4.1`, for places with no shared Wi-Fi, and phones are shown a sign-in page. Quiet hotspot: the same, but it tells phones it is online |
| Turn off after | this long with nobody using it: never, or 1 to 60 min |
| Name | the badge's name on your network: C to type it |
| Password | the hotspot's: 8 letters and digits, without those that look alike (0 O 1 I L), or 4 short words such as `acid-acre-army-bath`, easier to read out. Changing it makes a new one, and phones must join again |

With the name `tildagon`, the badge answers at `http://tildagon.local` too. A name is 1 to 24 letters a to z, digits and
hyphens, with no hyphen first or last. The badge's buttons pick letters, or type on a **USB keyboard**: Enter
saves and Esc cancels. The page's Control tab can change it too. A new name works after the badge
restarts, because the firmware takes it only when Wi-Fi first connects.

The page has three tabs: **Gallery** (the shots on the badge and every card), **Live** (the badge's screen, with
"Save this screen") and **Control** (take a shot, now or later, the time-lapse, where shots go, the round mask).
`/#live` and `/#control` open those tabs directly.

### Hotspot and phones

A phone joined to the badge's hotspot finds it has no internet, and Android in
particular then sends the browser's traffic over mobile data, which can't reach
`192.168.4.1`: the page times out, or Chrome says `ERR_EMPTY_RESPONSE`. Logging
a real Android phone's traffic showed why the obvious fix doesn't work. The
phone does use the hotspot's DNS and probes `connectivitycheck.gstatic.com`,
`www.google.com/gen_204` and `play.googleapis.com/generate_204` again and again,
and answering "204, online" is never enough, because Android also probes over
HTTPS, which the badge can't answer without a real certificate. So it never
accepts the network as having internet, and its browser stays on mobile data.

So the hotspot behaves like a hotel Wi-Fi (a captive portal):

- its DHCP hands out the badge as the DNS server, and a tiny DNS responder
  (in its own thread, so a busy screen can't make it drop queries) answers
  every name with the badge's address;
- the connectivity checks phones and laptops make on joining (Android's
  `/generate_204`, Apple's "Success" page, Windows, Firefox and Linux ones) are
  answered with a **redirect to the page**, so the phone shows its own "Sign in
  to Wi-Fi network" screen. That screen is bound to the hotspot, so it works
  with mobile data on. iPhones and laptops open it by themselves; on Android
  tap the notification. Enter the PIN from the badge there;
- these checks don't count as use, so they can't keep the server awake;
- any other name that arrives through that DNS is redirected to the badge's
  page (and non-GET requests to a wrong name are refused, which also blocks DNS
  rebinding).

What does not change: a link opened in the phone's ordinary browser (including
the **sign-in QR code**, which opens in Chrome) still uses mobile data on
Android, so for that, or for the sign-in screen's limits, turn mobile data off.
*Quiet hotspot* answers the checks "online" instead, which satisfies Apple and
laptops but not Android. `tests/captive_test.py` checks the responder, the
redirects and the quiet answers in both modes against a server in the same mode.

### How it behaves

- **Speed.** It is a small server on non-blocking sockets, because MicroPython's
  stream server answered every request in 0.6 to 1 s here (a raw socket takes
  40 to 170 ms). It shares the badge's event loop, which turns once per redraw
  of whatever app is in front, and every wait costs one turn. Measured:

  | | Screengrab in front, idle | a busy app redrawing every frame in front |
  |---|---|---|
  | status / shot list | 0.13 s | 0.45 s |
  | a shot (10-15 KB) | 0.3-0.45 s | 1.6 s |
  | live frame | 0.46 s (about 2 fps) | 2.5 s (0.4 fps) |

  The server yields rather than blocking, so the badge's own screen and buttons
  stay responsive either way. Screengrab's own screen skips redrawing when
  nothing has changed, which is what keeps the loop fast while you sit on the
  web page's settings. Opening Screengrabs can still pause the screen for ~0.7 s while it
  reads the flash's free space (the badge's flash is slow at that).
- **Security.** Every request needs the PIN (a cookie after logging in, or an
  `X-PIN` header), five wrong PINs lock it for a minute, and a page you visit
  can't drive it: the session cookie is `SameSite=Lax` and anything that changes
  state is a `POST` with an
  `X-Requested-With: screengrab` header, which a web page on another site can't
  send. Shots can only be named as `shot_NNNN_….png` on a known storage, so
  `../` tricks go nowhere. It is plain HTTP, so on a shared network a PIN can
  be sniffed: use **Hotspot** at events, or leave PIN on and the idle timeout
  short. At most three clients are served at once, the rest wait their turn.
- **API** (JSON unless noted): `GET /api/status`, `GET /api/shots?storage=&offset=&limit=`,
  `GET /shot/<storage>/<name>[?dl=1]` (PNG), `GET /api/frame[?mask=1]` (PNG of the
  screen now), `POST /api/capture {delay}`, `/api/delete {storage,name}`,
  `/api/move {storage,name,to}`, `/api/timelapse {on,interval}` and
  `/api/options {delay,interval,mask,save_to}`.
- **Why `Lax`, not `Strict`.** The sign-in QR opens its link from a scanner or
  another app, which a browser treats as a cross-site navigation. With
  `SameSite=Strict` the browser dropped the new cookie on the redirect straight
  after the link and showed the PIN page; `Lax` is sent on a link you open but
  still not on cross-site POSTs or sub-requests. `tests/web_signin_xsite.py`
  guards against this by following the link from a page on another site in
  headless Chromium.

### Tests

`tests/qr_test.py` checks the QR encoder (`qr.py`, written for the badge since
the firmware has none) against the `qrcode` library module for module, over 300
payloads at both error correction levels, and decodes renderings with
`zxing-cpp`. On the badge the codes come out byte-identical to the Pi's and take
0.4 to 0.75 s each. The codes drawn on the badge's real screen were also
grabbed and decoded with `zxing-cpp`, but not yet scanned by a phone camera.

`tests/captive_test.py` (32 checks, in portal and in quiet mode: the hotspot's DNS
answers, connectivity checks and redirects, run against a server started in the
same mode),
`tests/ui_test.py` (no badge needed: every page's buttons, moving, deleting,
and that a failed save never deletes shots) runs on any computer with `python3 tests/ui_test.py`,
`tests/render.py` draws every page and checks that the text fits (needs Pillow).
`tests/web_test.py` (about 90 checks: auth, lockout, the one-time sign-in code, path
traversal, malformed requests, every action, live frames, concurrency, a silent
client, leaks) and
`tests/web_soak.py` (a few minutes of live frames, polling and downloads while
counting errors) run from another computer against a badge with the server on:

    python3 tests/web_test.py http://192.168.68.92 <PIN> [<one-time code>]
    python3 tests/web_soak.py http://192.168.68.92 <PIN> 120

`web_test.py` saves, moves and deletes shots, so don't point it at a badge
holding shots you care about.

The frame comes from `display.get_framebuffer()` and is written by `pngenc.py`
as a compressed PNG. The firmware has no deflate compressor, so `pngenc.py`
carries a small one in `@viper`: a single fixed-Huffman block that matches the
pixel to the left and the pixel above. A typical UI screen is 2 to 30 KB and
takes about 0.3 s to save; a photo-like screen can reach ~100 KB and 2 s. It
is lossless (checked pixel for pixel).

 Button events normally only
reach the focused app, so the app registers its handlers on an always-focused
stand-in object. Change the combo with `COMBO` in `app.py`.

Pulling files over USB is slow (about 28 s per shot with `mpremote fs cp`);
an SD card avoids that.

License: MIT

### Known differences

- `qr.py` picks the mask with the penalty rules of the standard as the widely
  used Nayuki implementation reads them. Two other libraries score the
  finder-like-pattern rule differently at the symbol's edge and so sometimes
  choose another mask. Every mask gives a valid code (the codes match the
  `qrcode` library exactly when the same mask is forced, and decode), so this
  only changes how the code looks, not whether it scans.

## `/boot.py`

Two optional blocks for `/boot.py` on the badge. The `display_manager` app
rewrites `/boot.py` when it changes the mirror setting, which removes them.

**Network name.** Gives the badge its name (`tildagon.local`, or whatever you set on
the web page's settings) before Wi-Fi connects, which is the one moment the firmware's mDNS
responder reads it. Without this block the name still works as the DHCP
hostname, but `<name>.local` only follows the firmware's default (`mpy-esp32s3`).

```python
try:
    import network
    from settings import get as _get

    network.hostname(_get("screengrab_web_name", "tildagon"))
except Exception as e:
    print("[BOOT] hostname skipped:", e)
```

**Start at boot.** Starts Screengrab in the background on every boot (no need
to launch it from the menu). The "Start at boot" item in Settings turns this on
and off (the `screengrab_autostart` setting, off by default, so launch the app
once and switch it on):

```python
try:
    from settings import get

    if get("screengrab_autostart", default=False):
        from system.scheduler import scheduler  # import first: avoids a circular import
        from system.eventbus import eventbus
        from system.scheduler.events import RequestStartAppEvent
        from apps.tildagon_screengrab.app import ScreenGrab

        eventbus.emit(RequestStartAppEvent(ScreenGrab(), foreground=False))
except Exception as e:
    print("[BOOT] Screengrab autostart skipped:", e)
```

Only one instance listens for the combo, so launching the app from the menu
as well won't double up the screenshots. The SD card still has to be mounted
from the SDHexp app after each boot (a Dual uSD hexpansion mounts itself).

## Credits

The four-word hotspot passwords use the EFF's [Short Wordlist #1](https://www.eff.org/dice)
(`words.txt`: 1295 words of 3 to 5 letters, with "yo-yo" left out because of
its hyphen), by the Electronic Frontier Foundation, licensed
[CC BY 3.0 US](https://creativecommons.org/licenses/by/3.0/us/).
