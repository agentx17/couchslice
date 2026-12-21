# Setting up the Windows PC

Phone Print has two parts: a small program on your Windows PC (the "helper")
and an app on your phone. The helper does the work with Bambu Studio. Set up
the PC first, then the phone ([Android](install-android.md) or
[iPhone](install-iphone.md)), then read [Using Phone Print](using.md).

This is new software. The installer has been built but **has not been run on
any PC yet**, and the setup window has not been taken all the way through on a
fresh PC. The app has run on one real iPhone with the helper on one PC, but not
yet on an Android phone. If a step does not match what you see, stop and tell
whoever gave you the program.

Phone Print is not affiliated with or endorsed by Bambu Lab. Bambu Lab, Bambu
Studio and Bambu Handy are trademarks of their owners.

## What you need

- A 64-bit Windows PC that stays switched on while you print from the phone.
- Bambu Studio, installed from <https://bambulab.com/en/download/studio>.
  Phone Print was tested with version 02.09.02.65.
- In Bambu Studio: signed in with your Bambu account, and your printer added
  (it shows in the Device tab).
- Tested only with a Bambu Lab A1 with the 0.4 nozzle. Other printers are
  untested.
- An internet connection during setup.
- A username, and a password of at least 10 characters, that you choose during
  setup. You type them once on each phone.

## Away from home: which should I pick?

At home the phone talks to the PC over your Wi-Fi. To use it elsewhere:

| | [A: Tailscale](connect-tailscale.md) | [B: Direct](connect-direct.md) |
|---|---|---|
| Extra app on PC and phone | Yes, Tailscale | No |
| Change anything on the router | No | Yes, one port (often done automatically) |
| Can strangers on the internet try to get in | No | Yes. A flaw in Phone Print could let one in |
| Works if your internet provider shares addresses | Yes | No |
| Effort | Install and sign in on PC and phone | A tick box, sometimes a router page |

**If unsure, pick A, Tailscale.** You can add the other later. Neither has been
tried with a real phone, and B has never been tried with a real router.

If you would rather not use Tailscale, three other ways also keep the router
closed to strangers. None of them has been tried with a real phone yet, and C
and D have not been tried on a real PC either (Tailscale is the tested way):

- [C: ZeroTier](connect-zerotier.md) – an app on PC and phone, and a free
  account on ZeroTier's website where you make your own network.
- [D: NetBird](connect-netbird.md) – an app on PC and phone, much like
  Tailscale.
- [E: WireGuard on your router](connect-wireguard-router.md) – if your router
  has a WireGuard VPN server (many ASUS, GL.iNet and UniFi routers do). Only
  the WireGuard app on the phone; nothing on the PC.

Phone Print never installs any of these for you and never changes your router.

## 1. Get Bambu Studio ready

1. Open Bambu Studio and sign in (top right corner).
2. Switch the printer on and check that it shows in the Device tab.
3. Write down the printer's name **exactly** as Studio shows it.
4. Close Bambu Studio.

## 2. Install

1. Download `PhonePrintSetup.exe` from the
   [latest release](https://github.com/agentx17/phone-print/releases/latest)
   and double-click it. Do not use a copy from anywhere else.
2. The installer is not signed, so Windows may show a blue box titled
   **"Windows protected your PC"**, saying it prevented an unrecognized app
   from starting, with "Unknown publisher". This is expected for this program.
   Click **More info**, then **Run anyway**.

   **If instead the message says Smart App Control blocked it**, there is no
   way past it for this program: **stop here** and tell whoever gave you the
   file. Do **not** switch Smart App Control off to get round it.
3. Follow the pages. No administrator password is needed: it installs for your
   Windows account only and adds **Phone Print** to the Start menu.
4. Leave **Start Phone Print now** ticked on the last page.

Do **not** use "Run as administrator", for the installer or for Phone Print.
Phone Print refuses to run that way.

If the installer says it is running as administrator even though you
double-clicked it normally, this Windows account gives every program
administrator rights: it is the built-in Administrator account, or User
Account Control (UAC) is switched off. Phone Print needs a **normal Windows
account with UAC on**. Ask whoever looks after the PC; do not try to get round
the message.

## 3. The setup window

This appears the first time Phone Print starts.

1. Check that it found Bambu Studio and shows a version. If it did not, press
   **Choose folder…** and pick the folder that holds `bambu-studio.exe`.
2. Tick **I am signed in to Bambu Studio and it shows my printer**.
3. **Printer model:** pick yours (it starts on "Bambu Lab A1 0.4 nozzle").
4. **Printer name, as Bambu Studio shows it:** type it exactly as you wrote it
   down.
5. **Username**, **Password (10 or more)** and **Password again:** choose your
   own, and write them somewhere safe.
6. **How will your phone reach this PC?**
   - **On my home Wi-Fi** – the usual choice. The connection is encrypted and
     only paired phones are let in. Tailscale also works with this choice.
   - **Through Tailscale (safest away from home)** – see
     [way A](connect-tailscale.md). Tailscale must already be installed and
     signed in on the PC.
   - **This PC only** – for trying it out. The phone cannot connect.
7. **How will you reach this PC when away?** Pick one of the ways above.
   Under the choice the window shows where to get the app, the steps on the PC
   and on the phone, and the address the phone will use. **Direct** is
   [way B](connect-direct.md): pick it only once you have read that page.
   **Not now** keeps the phone to your home Wi-Fi; you can choose later. For
   ZeroTier, NetBird and WireGuard on the router, choose **On my home Wi-Fi**
   in the step before.
8. **Start Phone Print when I sign in to Windows:** tick it if you want that.
9. Press **Finish setup**. To build its list of print settings, the program
   downloads two files of Bambu Studio's source code (about 1 MB, AGPL-3.0
   licence) from github.com/bambulab/BambuStudio, for the Studio version you
   have. They are not part of the installer and stay on your PC.

If Windows asks whether Phone Print may use the network, choose **Private
networks** and allow it. Windows may want an administrator to approve that.
If the phone later cannot connect, check this permission (Windows Security >
Firewall & network protection > Allow an app through firewall) and that your
home Wi-Fi is set as a Private network.

## 4. The Phone Print window

| Part | What it is |
|---|---|
| **Running**, **Busy**, **Stopped** | What the helper is doing. |
| **Sending is off** / **Sending is on** | Whether a phone can start a real print. **It starts off.** Leave it off until the [supervised first print](using.md#your-first-real-print). |
| **Away from home: off** / **on** | Direct access, with **Turn on…** / **Turn off**. |
| **Reach from away** | The way you chose, with **Choose…** to change it or see its steps again. |
| **VPN subnet allowed to pair:** | Only if you added one, with **Remove** ([way E](connect-wireguard-router.md#pairing-over-the-vpn-only-if-you-need-it)). |
| **Paired phones** | Each phone and when it was last used, **Remove**, and **Pair a phone**. |
| **This PC on your network** | The address (it starts with `https://`). |
| **Address the phone should use:** | Shown if the PC has more than one address. Pick the one on the same network as the phone, before pressing **Pair a phone**. |
| **Update address…** | Shown if the PC's Tailscale address has changed. |
| **Rebuild settings list…** | For after updating Bambu Studio. |
| **Change password…**, **Change printer name…**, **Stop** / **Start** | As named. |
| **Theme** | **Match Windows**, **Light** or **Dark**. Windows' own question boxes stay light. |

**Pairing a phone:** press **Pair a phone**. A window shows a QR code that
closes after 5 minutes. Scan it with the app and sign in (see the
[Android](install-android.md) or [iPhone](install-iphone.md) page). The phone
must be on your home Wi-Fi, Tailscale, or the VPN you chose under **Reach from
away**. After five wrong tries a phone is locked out for 15 minutes.

**Keep the window open** (minimising is fine). Closing it stops Phone Print.
It will not close or stop while it is in the middle of a job, or close while it
is rebuilding the settings list.

## Keep the PC ready

- **Do not click or type on the PC while Phone Print is working in Bambu
  Studio** (reading the filament slots, or sending a print). A stray click can
  upset it, or change what gets sent.
- Do not let it go to sleep: Settings > System > Power (or "Power & battery"),
  and set sleep to **Never** when plugged in. The screen may turn off, but see
  the next point.
- Keep it **signed in and unlocked**. Phone Print works by operating Bambu
  Studio's window, and **it has never been tried with the PC locked**. Turn off
  automatic locking or a password screen saver if you need it to stay usable.
- Save your own work and close Bambu Studio before using the phone. Phone Print
  opens Studio itself, and closes and reopens it between jobs. If Studio has
  unsaved changes or a pop-up window open, the phone is told the PC is busy.
- Every time the phone reads the filament slots, Studio's remembered project
  filaments are replaced with what is in the printer. Your next project of your
  own in Studio starts with those.

## Later

- **Forgot the password:** on the PC press **Change password…**. It does not
  ask for the old one. All phones are removed and must be paired again.
- **Lost a phone:** see [If a phone is lost](using.md#if-a-phone-is-lost).
- **After updating Bambu Studio:** press **Rebuild settings list…** and answer
  **Yes** (for a new Studio version it downloads the two source files again).
  The update may also break how Phone Print operates Studio; the window warns
  when the version differs from the tested one.
- **After updating Phone Print:** a settings list made by an older Phone Print
  is rebuilt when the helper starts (no download: it reuses the source files
  already on the PC). If that cannot be done, for example because Bambu Studio
  was updated too, the old list keeps working, the window says to press
  **Rebuild settings list…**, and the rebuild is tried again each time Phone
  Print is opened until it works.
- **Printer name typed wrong** (reading the filament slots fails with "Bambu
  Studio shows printer '…', not '…'"): press **Change printer name…**, type it
  exactly as Bambu Studio shows it and press **Save**. Paired phones stay
  paired.
- **Changing printer model or how the phone connects:** close Phone Print, open
  `%LOCALAPPDATA%\PhonePrint` (paste that into File Explorer's address bar),
  delete `config.toml`, start Phone Print and go through setup again. Leave
  both password boxes empty to keep your password and paired phones.
- **If something goes wrong:** the log is `helper.log` in the same folder.
- **Installing a newer version:** close Phone Print and run the new installer
  from the [latest release](https://github.com/agentx17/phone-print/releases/latest).
  Your settings stay. Install the app from the same release on the phones too.
- **Coming from a version that paired with a token:** the first start asks you
  to **Set a username and password**. Every phone must be paired again, with
  the new app: the old app can no longer connect.
- **Removing it:** close Phone Print, then Settings > Apps > Installed apps >
  Phone Print > Uninstall. It also asks the router to remove the port Phone
  Print opened (not one you forwarded by hand). Settings and saved files are
  kept unless you tick **Delete my settings and saved files**. Bambu Studio is
  not touched. The permission you gave in Windows Firewall stays behind; to
  remove it, open Windows Security > Firewall & network protection > Allow an
  app through firewall (this needs an administrator).
