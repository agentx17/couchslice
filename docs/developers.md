# Phone Print for developers

[Back to the front page](../README.md)

## The helper

A small web service on a Windows PC. The phone app uploads a model, picks an
AMS slot and settings, slices with Bambu Studio's command line, checks the
result, and sends it to the printer by driving the Bambu Studio window.

Guides: [set up the PC](install-helper.md),
[Android](install-android.md), [iPhone](install-iphone.md),
[Tailscale](connect-tailscale.md), [direct access](connect-direct.md),
[using it](using.md). Tried: the app on one real iPhone (pairing, filament,
slicing, settings, layers, profiles), and one real print sent from the helper
on the PC (2026-12-20). Never tried: a real router, an Android phone, the
installer, a print sent from a phone.

## Set up

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -e .[dev]
copy config.example.toml config.toml   # then edit it
```

In `config.toml` set `printer_name` (as shown in Bambu Studio's send window),
then set the sign-in with `.venv\Scripts\python -m phone_print --set-password`
(a username, and a password of at least 10 characters; this removes all paired
phones). The helper refuses to start without one.
`max_files_mb`, `min_free_mb` and `ams_max_age_min` bound stored uploads, the
free disk kept, and how old an AMS read may be when slicing and sending.
`keep_days` (default 7) removes uploads and slices older than that; a slice
whose send outcome is unknown, and every send record, is kept. Leave `allow_send` off
until you are at the printer: with it off, a send does every check and stops
just before pressing Send.

What is printed is exactly the slice the phone checked: the helper slices to a
file without the model ("sliced only"), which Bambu Studio opens ready to print
and does not slice again. A send stops if Studio would slice it again or shows
another print time or weight.

**Reading the AMS (`GET /ams`) rewrites Bambu Studio's filament list.** It
opens a small test project and runs Studio's AMS sync with "Direct Override",
which replaces the project filaments Studio remembers (in
`%APPDATA%\BambuStudio\BambuStudio.conf`) with what is in the AMS. Your next
own project in Studio starts with those filaments. Slots must be set to one of
Bambu's system filament presets; a slot set to your own preset is refused.

`data_dir` must hold `catalog.json` (made by `tools/gen_catalog.py`).

## Run

Start it from a normal window, **not as administrator** (Bambu Studio must not
run elevated, and the helper refuses to):

```powershell
.venv\Scripts\python -m phone_print            # uses config.toml
.venv\Scripts\python -m phone_print --config other.toml
```

It serves HTTPS only, with its own certificate (made in `data_dir\tls`), on
`127.0.0.1:8790` unless `host`/`port` say otherwise (`remote = true` listens on
all adapters, but only the window forwards the router's port). This command
line cannot open pairing; to pair a phone use the Phone Print window (`python
-m phone_print.launcher`, or the packaged exe). Stop it
with Ctrl+C. Stopping it while it drives Bambu Studio can end Studio as well.

## Sign-in, pairing and access

- One username; a salted scrypt hash of the password and a SHA-256 of each
  phone's token are kept in `data_dir\accounts.json`.
- "Pair a phone" opens pairing for 5 minutes. The QR code is
  `{"v":2,"urls":[...],"fp":"<SHA-256 of the certificate>","code":"..."}`;
  `urls` are home, Tailscale and (with `remote`) public. A client must accept
  only that certificate.
- `POST /pair` `{"code","username","password","device"}` returns
  `{"token","urls"}`, only from a home subnet or Tailscale. Five wrong tries
  lock an address out for 15 minutes.
- Without a paired token every other request is refused before its body is
  read.
- `remote = true` asks the router by UPnP to forward `remote_port` with a
  one-hour lease; `remote_host` replaces the looked-up public address.

## API

Every route except `POST /pair` needs `Authorization: Bearer <token>` (401
otherwise; 429 after many refusals). Errors are `{"detail": "..."}` (for
refused overrides, a list of messages). 409 means the PC is busy, Studio is not
in a usable state, or the AMS read is older than `ams_max_age_min` (read it
again and slice again); 422 means the request cannot be done as asked; 413
means a body too large (64 KB for JSON; uploads up to 300 MB, STL up to
200 MB); 507 means the file store or disk is full. One job (AMS read, slice,
send) runs at a time.

G-code, printer-scope, limit-defining, file-name, program and text settings
cannot be overridden and are not in `/catalog`; in a 3MF they are removed.
Values beyond the printer's limits are refused (`block` notices), and the
sliced G-code is read back and checked. Other findings are `warn` notices: a
send then needs `accept_warnings`. A notice is
`{"level","key","label","value","allowed","message"}`.

| Route | Body / query | Returns |
|---|---|---|
| `POST /pair` | `{code, username, password, device}` | `{token, urls}` |
| `GET /health` | | `{studio_version, tested_version, version_ok, allow_send, printer_name, machine, busy, urls, direct}` |
| `GET /catalog` | | `[{key, label, scope, page, group, type, unit, minimum, maximum, choices}]` |
| `GET /presets` | | `{machine, process: [names], filament: [names]}` |
| `GET /presets/{kind}/{name}` | kind = process, filament, machine | `{kind, name, values: {key: value}}` (catalog keys only) |
| `GET /ams` | | `[{id, color, filament}]`, ids `A1`-`A4`, `Ext`; `color` `#RRGGBB` or null; `filament` preset or null (unknown) |
| `POST /files` | multipart, field `file`, `.stl`/`.3mf`, up to 300 MB | `{file_id, name, kind, size, plates: [{index, colors}]}` |
| `GET /files/{id}` | | same as above |
| `GET /files/{id}/preview.stl` | `?plate=1` | binary STL, centred, resting on z = 0, at most 60000 triangles (header starts `phoneprint simplified` when cut down) |
| `POST /slices` | `{file_id, plate=1, slot, process, overrides={key: "value"}, transform={scale=1 (0 < s <= 10), rotate_deg=[0,0,0] (each -360..360), copies=1, auto_orient=false}}`; process must be in GET /presets | `{slice_id, seconds, grams, warnings, slot, color, filament, plate, process, notices, checked}`; refused: 422 `{detail, notices}` |
| `GET /slices/{id}` | | the slice record, including `send: {request_id, status}` or null |
| `GET /slices/{id}/thumbnail.png` | | PNG |
| `GET /slices/{id}/layers` | | gzip JSON `{features: [names], layers: [{z, paths: [[feature, x0, y0, x1, y1, ...]]}]}` |
| `GET /slices/{id}/settings` | | `{machine, process, filament}`: the values the slicer was given |
| `POST /slices/{id}/send` | `{request_id, bed_clear, bed_leveling=true, flow_calibration=true, timelapse=false, accept_warnings=false}` | `{status, reason, warnings}` |

Send `status`: `sent`; `not_sent` (nothing was pressed; `reason` says why);
`unknown` (Send may have been pressed: check Bambu Handy; never retry it).
`request_id` (4-64 of `A-Za-z0-9_-`) makes a send happen at most once: a
repeat returns the stored outcome, also after a restart. A slice whose send
was `sent` or `unknown` cannot be sent again (409); slice again for another
copy.

## Packaged helper (PhonePrintHelper.exe)

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1   # -> dist\PhonePrintHelper\
```

The build uses only the project `.venv` (it installs `.[build]`, i.e.
PyInstaller). It ships no Bambu Studio source and no settings list: the first
start opens a setup window that finds Bambu Studio, says what to do when it is
missing or has never been opened (sign in, add the printer), asks for the
printer model and name and how the phone reaches the PC, then downloads
`PrintConfig.cpp` and `Tab.cpp` of the installed Studio version from
github.com/bambulab/BambuStudio and builds `catalog.json`. It writes
`%LOCALAPPDATA%\PhonePrint\config.toml` once (never overwritten; delete it to
set up again) with `allow_send = false`, and sets the username and password.

The window shows the status, the sending and away-from-home switches, paired
phones (Pair a phone, Remove), the address, Change password, Change printer
name, Stop/Start and the theme. Closing it while slicing or sending is refused;
Bambu Studio is never closed by it. It refuses to run as administrator.
`--data-root FOLDER` uses another folder than `%LOCALAPPDATA%\PhonePrint`; the
log is `helper.log` there. `--remove-forwarding` (used by the uninstaller)
takes the forwarded port off the router. "On my home Wi-Fi" listens on all of
the PC's network connections (`0.0.0.0`); with Tailscale it listens on the
PC's Tailscale address. "Rebuild settings listâ€¦" builds `catalog.json` again
without touching `config.toml`. One Phone Print runs per data folder.

To build everything: `packaging\build.ps1` (exe), then
`tools\nsis\nsis-3.13\makensis.exe packaging\installer.nsi` (installer), then
`tools\build_release.ps1` (APK). The unsigned IPA is built on a Mac with
`tools/build_ios.sh`.

## Tests

```powershell
.venv\Scripts\python -m pytest              # no Bambu Studio needed
.venv\Scripts\python -m pytest -m studio    # drives the real Studio; see tests/test_studio_real.py
```

The phone app (Flutter, in `app\`), after `. tools\env.ps1`:

```powershell
flutter test                                       # the app's tests
flutter analyze
flutter test --tags screenshots --run-skipped      # redraws docs\images\*.png
```

The pictures on the front page come from `app/test/screenshots`: the real
screens with made-up data (an A1 with four PLA/PETG slots, a small clip),
light and dark, at 390 × 844 points, saved at twice that size. A normal
`flutter test` skips them (`app/dart_test.yaml`).
