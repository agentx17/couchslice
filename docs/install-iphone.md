# Installing the app on an iPhone

[Set up the PC](install-helper.md) first.

**The app has run on one real iPhone so far** (version 1.0.1, with the helper
on one PC): pairing, reading the filament, slicing, the print settings, the 3D
layers and the profile picker were all used. A print has not been sent from it
yet. Expect problems, and report them.

The app is not in the App Store. You get an unsigned file, `PhonePrint.ipa`,
and install it with **Feather**. You need:

- iOS 15 or newer;
- Feather already on the iPhone, with a signing certificate set up in it that
  is valid for that iPhone. An Apple signing certificate only works on the
  devices it was made for, so someone else's phone usually needs its own, or
  the phone added to the owner's. Ask the owner before you start.

## Install

1. Download `PhonePrint.ipa` from the
   [latest release](https://github.com/agentx17/phone-print/releases/latest)
   and save it to the Files app on the iPhone.
2. In Feather, import the file, sign it with your certificate, and install it,
   as you would for any other app. (Feather's screens change between versions,
   so the exact button names are not listed here.)
3. If iOS asks for **Developer Mode** (Settings > Privacy & Security) or says
   the developer is not trusted (Settings > General > VPN & Device
   Management), turn it on or trust it, then open the app.

How long the app keeps working depends on your certificate. When it stops
opening, sign and install it again.

## Pair it with the PC (once, at home)

1. Phone on the same Wi-Fi as the PC (or Tailscale on, on both).
2. On the PC, in the Phone Print window, press **Pair a phone**.
3. Open **Phone Print** on the phone. The first screen says **Pair this phone
   with your PC**. Press **Scan the code**, allow the camera, and point it at
   the code on the PC's screen. Scanning is the only way to pair.
4. On **Sign in to your PC**, type the username and password chosen on the PC,
   then press **Pair**. The password is not saved on the phone.
5. When iOS asks to let Phone Print find devices on your local network, press
   **Allow**. If you missed it: Settings > Apps (on older iOS, scroll down in
   Settings) > Phone Print > Local Network. If pairing failed just before you
   allowed it, press **Pair** again.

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

If you are coming from a version that paired with a token, pair again.

Next: [Using Phone Print](using.md).
