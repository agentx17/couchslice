# Installing the app on Android

[Set up the PC](install-helper.md) first.

**The app has not been run on a real Android phone yet** (only on an iPhone).
Expect problems, and report them.

You need Android 8.0 or newer and the file `PhonePrint.apk`.

## Install

1. Get `PhonePrint.apk` onto the phone: download it on the phone from the
   [latest release](https://github.com/agentx17/phone-print/releases/latest),
   or copy it over with a USB cable.
2. Tap the file in your Files or Downloads app.
3. The app is not from the Play Store, so Android asks you to allow installing
   from that app (often called **Install unknown apps** or **Allow from this
   source**). Allow it, go back, and press **Install**. The wording differs
   between phones.
4. Play Protect may warn that it does not know the developer. Only continue if
   the file came from the release page above. Afterwards you can switch
   "allow from this source" off again.

## Pair it with the PC (once, at home)

1. Phone on the same Wi-Fi as the PC (or Tailscale on, on both).
2. On the PC, in the Phone Print window, press **Pair a phone**.
3. Open **Phone Print** on the phone. The first screen says **Pair this phone
   with your PC**. Press **Scan the code**, allow the camera, and point it at
   the code on the PC's screen. Scanning is the only way to pair.
4. On **Sign in to your PC**, type the username and password chosen on the PC,
   then press **Pair**. The password is not saved on the phone.

To check, open **Library**, then **Your PC**. It should say **Connected.
Printer:** and your printer's name, and whether sending is switched on or off.

- Pressed **Not now** on the first screen? Go to **Library**, **Your PC**,
  **Pair again**.
- The code on the PC closes after 5 minutes: press **Pair a phone** again.
- "Pair while on your home Wi-Fi, Tailscale or the VPN chosen on the PC."
  means the phone is on mobile data or another network.

To use it away from home, see [Tailscale](connect-tailscale.md) (the tested
way), [direct access](connect-direct.md), [ZeroTier](connect-zerotier.md),
[NetBird](connect-netbird.md) or [WireGuard on your
router](connect-wireguard-router.md). For a light or dark look: **Library**,
**Appearance**.

## Updating

Install the new `PhonePrint.apk` over the old one, and update the PC helper
from the same release. If Android refuses ("App not
installed"), uninstall the old app and install again. That removes the models
saved in the app and the pairing, so pair again.

If you are coming from a version that paired with a token, pair again: the old
pairing no longer counts.

Next: [Using Phone Print](using.md).
