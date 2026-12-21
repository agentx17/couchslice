# Away from home, way A: Tailscale

Tailscale is a separate free app that makes a private link between your phone
and your PC. Nothing on your router is opened, and strangers on the internet
cannot reach Phone Print through it. This is the safer of the two ways
([which should I pick?](install-helper.md#away-from-home-which-should-i-pick)).

**Not tried yet:** Phone Print has never been used from a real phone, over
Tailscale or otherwise. The names of buttons inside Tailscale and in your
phone's settings are from those products and may differ from what you see.

Do this **at home**. First [set up the PC](install-helper.md) and install the
app ([Android](install-android.md) or [iPhone](install-iphone.md)). You can do
steps 1 and 2 below before the Phone Print setup.

## 1. Tailscale on the PC

1. On the PC, open <https://tailscale.com/download> and get the Windows version.
2. Install it. Windows may ask for an administrator password.
3. Sign in (with Google, Microsoft, Apple or another account it offers).
   **Remember which account you used.**
4. Check that Tailscale says it is connected (its icon is near the clock).

## 2. Tailscale on the phone

**iPhone:**

1. Get **Tailscale** from the App Store and open it.
2. When iOS asks to let it add a VPN, allow it.
3. Sign in with the **same account** as on the PC.
4. Switch it on.

**Android:**

1. Get **Tailscale** from the Play Store and open it.
2. Accept the request to set up a VPN.
3. Sign in with the **same account** as on the PC.
4. Switch it on.

**Using someone else's PC** (for example a relative's, with their Tailscale
account and not yours): the owner of the PC has to let your Tailscale account
reach it, by sharing the PC with you or inviting you on Tailscale's website.
Ask them to do that.

## 3. Tell Phone Print

**If Phone Print is not set up yet:**

1. In the setup window, under **How will your phone reach this PC?**, choose
   **Through Tailscale (safest away from home)**.
2. Leave **Also reach this PC away from home** unticked.
3. Press **Finish setup**.

With this choice the phone needs Tailscale switched on even at home.

**If it is already set up with "On my home Wi-Fi":** nothing has to be
changed. Phone Print also answers over Tailscale. A phone that was paired
before you installed Tailscale learns the new address when it next connects:
with the phone on home Wi-Fi, open the app, **Library**, then **Your PC**.

## 4. Pair the phone (at home)

Skip this if the phone is already paired.

1. Phone on the home Wi-Fi, Tailscale switched on.
2. On the PC, in the Phone Print window, press **Pair a phone**.
3. In the app press **Scan the code** and point the camera at the PC's screen.
4. Type the username and password you chose during setup, then press **Pair**.

## 5. Check from mobile data

1. On the phone, **switch Wi-Fi off**. Leave mobile data and Tailscale on.
2. Open the app, **Library**, then **Your PC**.
3. It should say **Connected. Printer:** and your printer's name.
4. Switch Wi-Fi back on.

## If it does not work

1. Is the PC on, awake and signed in, with the Phone Print window open and
   saying **Running**?
2. Is Tailscale switched on, on **both**, with the same account (or the PC
   shared with you)? A phone can run only one VPN at a time, so switch any
   other VPN off.
3. At home, open **Library**, **Your PC** once, then try away again.
4. On the PC, if Windows asked about the network and you did not press
   **Allow**: Windows Security > Firewall & network protection > Allow an app
   through firewall (needs an administrator).
5. If the Phone Print window says **This PC's Tailscale address changed**,
   press **Update address…**, answer **Yes**, then pair the phone again.
6. If the window says the PC does not have the address because Tailscale is not
   connected, connect Tailscale on the PC. Phone Print keeps trying.
