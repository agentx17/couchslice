# Using Phone Print

Before you start: PC on, signed in, unlocked and awake; Phone Print running on
it; your own work in Bambu Studio saved and Studio closed; printer on; the
phone paired (see the [Android](install-android.md) or
[iPhone](install-iphone.md) page). Away from home you also need
[Tailscale](connect-tailscale.md), [ZeroTier](connect-zerotier.md),
[NetBird](connect-netbird.md), [WireGuard on your
router](connect-wireguard-router.md) or [direct access](connect-direct.md).

## What has and has not been tried

Read this before trusting it.

| Thing | State |
|---|---|
| The app on a real iPhone: pairing, reading the filament, slicing, every print setting, the 3D layers, the profile picker | Done on one iPhone (app 1.0.1) with the helper on one PC |
| The app on a real Android phone | **Never run** |
| The installer on a real PC | **Never run** |
| Direct access on a real router, or from mobile data | **Never tried** |
| Tailscale with this app from a real phone | **Never tried** |
| ZeroTier, NetBird or WireGuard on a router, with this app | **Never tried** (Phone Print's side tested only with pretend network adapters) |
| Pressing **Send** (a real print) | Done once, through the helper on the PC (2026-12-20); the print started. **Never from a phone** |
| Slicing, reading the filament, and every check up to Send | Tried on one PC with a real A1, from the PC and from one iPhone |
| Warnings compared with Bambu Studio's own on screen | **Not done** (written from Studio's source code) |
| Printing with the PC locked | **Untested** |
| An empty filament slot in the AMS | **Untested** |
| Downloading from Yeggi, Printables, MakerWorld, Thingiverse, Cults on a phone | **Untested** on every one |
| Printers other than the A1 with a 0.4 nozzle | **Never printed with** |

One colour only: a print that uses more than one filament is refused.

## 1. Get a model

- **Browse** tab: pick a site along the top. Sign in there as you would in a
  browser, if the site asks, **with the site's own email and password**.
  "Sign in with Google", "Sign in with Apple" and "Sign in with Facebook" may
  be blocked inside the app, because those services refuse app web views. If
  you only have such an account, download the model with the phone's own
  browser and use **Import a file** in **Library**. When you start a download the app asks
  **Download … from …?** Press **Download**; the model goes to **Library**.
- **Library** tab: **Import a file** adds a file already on your phone.

STL, 3MF, and ZIP files holding those. Limits: STL 200 MB; 3MF and ZIP 300 MB.
If a site's download does not work in the app, download it with the phone's own
browser and use **Import a file**. Web pages
whose address starts with `http://` rather than `https://` may not load inside
the app.

## 2. Choose how to print it

Tap a model in **Library**. The PC receives it and opens Bambu Studio to read
the filament slots (up to a minute).

1. **Filament:** tap a slot (A1 to A4, or External spool). A slot that cannot
   be used says why. It must be set to one of Bambu's own or "Generic"
   filament presets, in Bambu Studio or Bambu Handy. If you change a spool,
   press **Read the slots again**.
2. **Settings:** check **Plate type** – it starts on **Textured PEI Plate**;
   change it if another plate is on the printer. Also here: quality preset,
   layer height, infill, walls, supports, brim, size, and **All settings**.
   STL files also have copies and turning.
3. Press **Slice**. A big model can take several minutes.

## 3. Check it

- **Summary:** picture, time, filament used, slot, plate, plate type, any
  warnings, and **Your changes, read from the sliced file**. Check that these
  are what you meant.
- **Turn:** drag to turn the model. It does not show copies or how the model is
  arranged on the plate.
- **Layers:** slide through the printed lines. This is the closest to what will
  print.

Then press **Print**.

## Warnings and blocked settings

Phone Print checks your settings for the chosen printer and filament, before
and after slicing.

- **A warning** (a triangle) is like Bambu Studio's own. It may show what a
  value is (**Set to:**) and what is **Allowed:**. Where there is an arrow, tap
  it to go to that setting. You may print anyway, but only after ticking **I
  have read the warnings** on the print screen.
- **Blocked** (a "no entry" sign): the app says **Not sliced. These have to be
  changed first:**. Change those settings and press **Slice** again. There is
  no way to accept these. It happens for values beyond the printer's hardware
  limits (temperatures, speeds, size), a plate the filament cannot use, and
  other things that cannot print. What is listed under **Also worth
  checking:** is a warning.
- **Not offered at all:** the printer's own settings, G-code and other command
  or text settings cannot be changed from the phone. If a 3MF file carries
  them, they are removed before slicing. Change them in Bambu Studio on the PC
  if you must.

Passing these checks does not promise a good print. Look at **Layers**.

## 4. Send it

The **Start this print?** screen shows the file, printer, slot, filament and
plate type, any warnings, and switches for **Bed levelling**, **Flow
calibration** and **Timelapse**. If there are warnings, tick **I have read the
warnings**. Tick **The print bed is clear (I looked)** only after looking (away
from home, through the camera in Bambu Handy), then press **Print now**. Keep the app open; it can take a few minutes. If more than an
hour has passed since the slots were read, read them again and slice again.

**While sending is off on the PC**, this is a safe rehearsal: Bambu Studio on
the PC goes through the checks and stops just before Send, and the app says
**Not sent**, "Stopped before Send: sending is switched off".

What the answer means:

| The app says | Meaning | Do |
|---|---|---|
| **Not sent** | Nothing was pressed. The reason is shown. | Fix it, then **Try again**. |
| **May have printed: check Bambu Handy** | Send may have been pressed. | Look at Bambu Handy or the printer. Do not print again until you know. |
| **Sent to the printer** | The PC reports it was sent. | Check the printer anyway. |
| **Already sent: check Bambu Handy** | This slice was sent before. | Check Bambu Handy. For another copy, slice again. |
| **May already have printed: check Bambu Handy** | An earlier send of this slice may have printed. | Check Bambu Handy before doing anything else. |
| **The PC never received this request** | The PC has no record of it. | Look at the printer first; **Print now** there starts a print. |

**For now, expect "May have printed" after every real send, even a successful
one.** The PC cannot yet read Bambu Studio's answer after pressing Send, because
that has never been seen. **Check again** only asks the PC; it never prints.
When you have looked, press **I have checked Bambu Handy**, then **Yes, I
checked**. Until you do, the app opens on this screen.

## Your first real print

Do this once, **standing at the printer**, with someone able to see the PC
screen. Nobody has ever done this step with Phone Print.

Before turning sending on:

- [ ] Do a rehearsal with sending off and get **Stopped before Send**.
- [ ] While it ran, the printer name, slot colour and plate on the PC screen
      were right.
- [ ] Choose a small, flat, quick model (under 30 minutes).
- [ ] PLA you do not mind wasting, loaded in the slot you chose.
- [ ] The correct plate is on the printer, empty and clean.
- [ ] Bambu Handy is on your phone and shows the printer.

Turn sending on. This is your decision and only you do it: in the Phone Print
window on the PC, press **Switch sending on…**, read the warning, and press
**Yes**. The window then says sending is ON.

- [ ] Slice again on the phone and look at **Layers**.
- [ ] Press **Print**, tick **The print bed is clear (I looked)**, press **Print now**.
- [ ] **Do not click or type on the PC** while Phone Print is working in Bambu
      Studio.
- [ ] Watch the PC. If Bambu Studio shows a question or error, read it there.
      **Do not press Print again on the phone.**
- [ ] Check the printer and Bambu Handy: did the right model start, with the
      right filament and plate?
- [ ] Watch the first layer. If anything is wrong, **stop the print on the
      printer's screen or in Bambu Handy**.
- [ ] Tell whoever set this up what happened on the phone and on the PC, even
      if it worked.

To stop further prints, press **Switch sending off** on the PC. With sending
on, anyone holding a paired phone that can reach the PC can start a print.

## If a phone is lost

1. On the PC, in the Phone Print window, find the phone under **Paired
   phones**, press **Remove** and answer **Yes**. It can no longer use Phone
   Print.
2. The list shows only "iPhone" or "Android phone" and when each was last used.
   **If you cannot tell which is which, press Change password…** instead: that
   removes every phone. Pair the ones you still have again.
3. If whoever has the phone might know your password, also use **Change
   password…**.
4. If the phone had Tailscale, remove it on Tailscale's website too.

## Light and dark

On the phone: **Library**, **Appearance**, then **Match my phone**, **Light**
or **Dark**. On the PC: **Theme** at the bottom of the Phone Print window, then
**Match Windows**, **Light** or **Dark**.

## Common messages

| Message | What to do |
|---|---|
| Cannot reach the PC | PC on and awake? Phone Print running? Same Wi-Fi, or Tailscale or "away from home" on? On iPhone, is Local Network allowed? |
| This phone is not paired with the PC any more | It was removed, or the password changed. Press **Pair again**, and on the PC **Pair a phone**. |
| What answers at the PC's address is not the PC this phone was paired with | Nothing was sent to it. If you set Phone Print up again on the PC, press **Pair again**. If not, do not pair; tell whoever set this up. |
| Wrong code, username or password | Check them. If they are right, press **Pair a phone** again and scan the new code. |
| Too many wrong tries / Too many refused requests | Wait the time it says. |
| Pairing is not open | On the PC press **Pair a phone**, then scan the new code. |
| Pair while on your home Wi-Fi, Tailscale or the VPN chosen on the PC | Pairing never works from mobile data or through direct access. Over ZeroTier or NetBird it works only once that way is chosen under **Reach from away** on the PC. |
| PC is busy | Wait; or at the PC, save and close your Studio work and close any pop-up in Studio. |
| Bambu Studio is running as administrator | Close it and start it normally. |
| Bambu Studio would send to another printer | Check the printer selected in Studio and the name you typed during setup. |
| Bambu Studio shows printer '…', not '…' | The name typed during setup is wrong: on the PC press **Change printer name…**. |
| "a send is still in progress" | Check at the PC that the upload finished, then close Studio's send window. |

**Pair again** is also always on **Library**, **Your PC**. Pairing again does
not repeat or forget a send that is still unsure.
