# Away from home, way E: WireGuard on your router

Some routers have a VPN server built in that uses WireGuard: for example many
ASUS, GL.iNet and UniFi routers. The phone connects to your router with the
WireGuard app and is then as if it were at home. **Nothing is installed on the
PC**, and Phone Print opens no port of its own
([which should I pick?](install-helper.md#away-from-home-which-should-i-pick)).

**Not tried yet:** Phone Print has never been used this way. Every router
names its settings differently; the names below are only examples. If your
router has no WireGuard (or "VPN server") page, use
[Tailscale](connect-tailscale.md) instead.

Your router's VPN server opens a port on the router for WireGuard itself. That
is the router's own program, not Phone Print.

## 1. Switch on the router's WireGuard server

1. Open your router's settings page in a web browser (the address and password
   are often on a sticker on the router).
2. Find **WireGuard**, often under **VPN** or **VPN Server**, and switch the
   server on.
3. Add a client (also called a peer) for the phone. The router then shows a QR
   code, or offers a file to download.

If your internet provider shares one address between homes (see "CGNAT" in
[way B](connect-direct.md#if-it-does-not-work)), a VPN server on the router
cannot be reached from outside either.

## 2. WireGuard on the phone

1. Get **WireGuard** from the App Store or Play Store.
2. Press **+** and scan the router's QR code (or import its file).
3. Leave the tunnel off at home; switch it on when you are away.

## 3. Tell Phone Print

**If Phone Print is not set up yet:** in the setup window, choose **On my home
Wi-Fi** under **How will your phone reach this PC?**, and **WireGuard on my
router** under **How will you reach this PC when away?** Then press **Finish
setup**.

**If it is already set up:** in the Phone Print window, on the line **Reach
from away**, press **Choose…**, pick **WireGuard on my router** and press
**Save**.

Over the VPN the phone uses the PC's **home address**, which the window shows.

## 4. Pair the phone (at home)

1. Phone on the home Wi-Fi, the WireGuard tunnel off.
2. On the PC press **Pair a phone**, scan the code in the app, type your
   username and password and press **Pair**.

## 5. Check from mobile data

1. On the phone, **switch Wi-Fi off** and switch the WireGuard tunnel on.
2. Open the app, **Library**, then **Your PC**.
3. It should say **Connected. Printer:** and your printer's name.
4. Switch the tunnel off and Wi-Fi back on.

## Pairing over the VPN (only if you need it)

Pairing is meant to be done at home. If you have to pair a phone while it is
connected through the router's VPN and Phone Print refuses ("Pair while on
your home Wi-Fi, Tailscale or the VPN chosen on the PC"), your router probably
gives VPN phones their own subnet (for example `10.6.0.x`) instead of home
addresses. You can let that subnet pair:

1. In the router's WireGuard settings, find the VPN subnet (for example
   `10.6.0.0/24`).
2. In the Phone Print window press **Allow a VPN subnet…** (under **This PC on
   your network**; it shows once **WireGuard on my router** is chosen), type
   the subnet and press **Allow**.
3. The window then shows **VPN subnet allowed to pair:** with a **Remove**
   button. Remove it when you no longer need it.

Phone Print only accepts a private subnet no wider than `/16`, never a whole
private range such as `10.0.0.0/8` or `192.168.0.0/16`, and never your
router's own address: neither its home address nor the first address of the
VPN subnet (for example `10.6.0.1`), which routers keep for themselves. Phones
in the subnet may pair only when their request reaches the PC's home address.

Some routers can hide VPN phones behind the router's own home address (on
GL.iNet, for example, an option for the VPN clients' traffic). Phone Print
then sees every VPN phone as the router and always refuses pairing, and adding
a subnet does not help. If it is still refused, pair at home.

## If it does not work

1. Is the PC on, awake and signed in, with the Phone Print window open and
   saying **Running**?
2. Does the WireGuard app show data being received? If not, the router's VPN is
   not reachable: check the router's VPN page.
3. A phone can run only one VPN at a time, so switch any other VPN off.
4. Windows Firewall on the PC has to let Phone Print in from the phone's VPN
   address too: Windows Security > Firewall & network protection > Allow an app
   through firewall (needs an administrator).
