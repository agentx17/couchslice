# Phone Print

Print to your Bambu Lab printer from your phone. Find a model on your phone,
choose the filament and settings, look at the layers, and press Print.

Your phone does not slice anything itself. A small program on your Windows PC
(the **helper**) does the work with **Bambu Studio**: it reads the filament in
your AMS, slices the model, checks the result, and sends it to the printer the
same way you would in Studio. **Bambu Handy keeps working** as before; use it
to watch the print.

<p>
  <img src="docs/images/library.png" width="200" alt="Library: models on the phone">
  <img src="docs/images/print.png" width="200" alt="How to print it: filament slots, profile and temperatures">
  <img src="docs/images/layers.png" width="200" alt="Layers: the sliced print, layer by layer, with the nozzle path">
</p>

> **New software.** Read [what has and has not been tried](docs/using.md#what-has-and-has-not-been-tried)
> before you trust it with a print.

Phone Print is not affiliated with or endorsed by Bambu Lab. Bambu Lab, Bambu
Studio and Bambu Handy are trademarks of their owners.

## What you need

- **A Windows PC** (64-bit) with **Bambu Studio** installed, signed in to your
  Bambu account and showing your printer. The PC stays on while you print.
- **A Bambu Lab A1-class printer.** Tested with an A1 with the 0.4 mm nozzle;
  other printers are untested.
- **A phone:**
  - **Android 8.0 or newer**, with the APK file; or
  - **an iPhone with iOS 15 or newer**, installed by sideloading with
    **Feather** (or a similar signing app). The app is not in the App Store.
- To use it away from home: one of the ways under
  [Using it away from home](#using-it-away-from-home).

## Download

Get the newest files from the
[**latest release**](https://github.com/agentx17/phone-print/releases/latest):

| File | For |
|---|---|
| `PhonePrintSetup.exe` | The helper, for your Windows PC |
| `PhonePrint.apk` | The app for Android |
| `PhonePrint.ipa` | The app for iPhone. It is unsigned: sign and install it with Feather or similar |

Or download and start the PC installer from PowerShell in one line:

```powershell
Invoke-WebRequest https://github.com/agentx17/phone-print/releases/latest/download/PhonePrintSetup.exe -OutFile "$env:TEMP\PhonePrintSetup.exe"; Start-Process "$env:TEMP\PhonePrintSetup.exe"
```

**Update the PC helper and the app together**, from the same release. A
newer app with an older helper (or the other way round) may refuse some
things.

## Start here

1. [Set up the Windows PC](docs/install-helper.md): install the helper, go
   through its setup window and choose a username and password.
2. Install the app: [Android](docs/install-android.md) or
   [iPhone](docs/install-iphone.md), and pair it with the PC by scanning the
   code the PC shows. Do this once, at home.
3. [Print something](docs/using.md): get a model, choose how to print it,
   check it, send it. Do your first real print standing at the printer.

### Using it away from home

At home the phone talks to the PC over your Wi-Fi. To print from elsewhere,
pick one way ([which should I pick?](docs/install-helper.md#away-from-home-which-should-i-pick)):

- [Tailscale](docs/connect-tailscale.md): the tested way, and the one to
  choose if unsure. An app on the PC and the phone; nothing changes on your
  router.
- [ZeroTier](docs/connect-zerotier.md) or [NetBird](docs/connect-netbird.md):
  apps much like Tailscale. Not yet tried on a real PC.
- [WireGuard on your router](docs/connect-wireguard-router.md): if your
  router has a WireGuard VPN server. Nothing to install on the PC.
- [Direct access](docs/connect-direct.md): opens one port on your router.
  No extra app, but strangers on the internet can try to get in; read the page
  first.

## What it does

**Find a model.** Browse Yeggi, Printables, MakerWorld, Thingiverse and Cults
inside the app and download straight into your Library, or import an STL, 3MF
or ZIP file from your phone.

**Choose how to print it.** The app reads the filament slots of your AMS
through the PC. Tap a slot; the filament profile, nozzle and bed temperatures
follow it. Change the quality preset, layer height, infill, walls, supports,
brim, plate type, size, copies and turning.

<p>
  <img src="docs/images/print.png" width="240" alt="How to print it">
  <img src="docs/images/filament-profile.png" width="240" alt="Picking a filament profile for a slot">
</p>

**Every setting, laid out like Bambu Studio.** All settings has Studio's
Process and Filament tabs and sections, with search.

**Check it before it prints.** After slicing you see the time, the filament
used and your changes as read back from the sliced file. **Layers** shows the
print as a stack you can turn and zoom, and plays the nozzle's path on any
layer, line by line.

<p>
  <img src="docs/images/all-settings.png" width="240" alt="All settings, in Bambu Studio's sections">
  <img src="docs/images/layers.png" width="240" alt="Layers with the nozzle path player">
</p>

**Send it.** One more screen shows what will be printed, with switches for
bed levelling, flow calibration and timelapse. You tick that the bed is clear,
then press **Print now**. **Your PC** shows whether the phone reaches the PC,
how, the printer, and whether sending is switched on.

<p>
  <img src="docs/images/send.png" width="240" alt="Start this print?">
  <img src="docs/images/your-pc.png" width="240" alt="Your PC: connection, printer and sending">
</p>

**Light and dark.** The app follows your phone, or pick Light or Dark under
**Library**, **Appearance**.

<p>
  <img src="docs/images/library-dark.png" width="160" alt="Library, dark">
  <img src="docs/images/print-dark.png" width="160" alt="How to print it, dark">
  <img src="docs/images/filament-profile-dark.png" width="160" alt="Filament profile, dark">
  <img src="docs/images/layers-dark.png" width="160" alt="Layers, dark">
  <img src="docs/images/send-dark.png" width="160" alt="Start this print?, dark">
</p>

## Safety

- **Settings are checked against the printer's limits**, before and after
  slicing. Values the printer cannot do (temperatures, speeds, size, a plate
  the filament cannot use) block the slice until you change them. G-code and
  the printer's own settings cannot be changed from the phone at all.
- **Bambu-style warnings.** Other doubtful values get warnings modelled on
  Bambu Studio's own (taken from Studio's source code). Each can lead you to
  the setting, and you tick that you have read them before printing.
- **Sending can be switched off on the PC.** It starts off: the PC then goes
  through every check and stops just before Send, a safe rehearsal. Only the
  person at the PC can switch it on.
- **Nothing prints twice by accident.** If the app cannot tell whether a print
  started, it says "check Bambu Handy" and will not send that slice again.

More in [Warnings and blocked settings](docs/using.md#warnings-and-blocked-settings).

## For developers

How the helper works, its API, building the installer and apps, and running
the tests: [docs/developers.md](docs/developers.md).

## Support the project

CouchSlice is free, with no ads and no tracking. If it saves you trips to the
PC, you can buy the maker a roll of filament on
[Ko-fi](https://ko-fi.com/couchslice). Thank you!

## License

MIT — see [LICENSE](LICENSE). Bambu Studio and the excerpts of its source used
in tests are AGPL-3.0 — see [NOTICE.md](NOTICE.md).
