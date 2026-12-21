# Away from home, way C: ZeroTier

ZeroTier is a separate free app that puts your phone and your PC in a small
private network of your own. Nothing on your router is opened, and strangers on
the internet cannot reach Phone Print through it. It is an alternative to
[Tailscale](connect-tailscale.md) for people who would rather not use Tailscale
([which should I pick?](install-helper.md#away-from-home-which-should-i-pick)).

**Not yet tried on a real PC:** Phone Print has never been used with ZeroTier,
on a real PC or phone. It finds ZeroTier on the PC by the name ZeroTier gives
its network adapter, taken from ZeroTier's own description, not from a real
install. If the Phone Print window says ZeroTier is not connected although it
is, use [Tailscale](connect-tailscale.md) instead: **Tailscale is the tested
way.** The names of buttons inside ZeroTier and on its website are from that
product and may differ from what you see.

Do this **at home**. First [set up the PC](install-helper.md) and install the
app ([Android](install-android.md) or [iPhone](install-iphone.md)).

## 1. Make a network

1. On any computer, open ZeroTier's website (from <https://www.zerotier.com>)
   and make a free account.
2. Create a network. The site shows its **Network ID**: 16 letters and numbers.
   Copy it or write it down.
3. Leave the network **private** (the usual setting). With a private network
   only devices you tick in step 2.4 and 3.3 can join.

## 2. ZeroTier on the PC

1. On the PC, open <https://www.zerotier.com/download/> and get the Windows
   version (ZeroTier One).
2. Install it. Windows may ask for an administrator password.
3. Open ZeroTier from its icon near the clock, choose **Join New Network** and
   paste the Network ID.
4. On the website, open the network. Under **Members**, tick **Authorized** next
   to the PC.

## 3. ZeroTier on the phone

1. Get **ZeroTier One** from the App Store or Play Store and open it.
2. Add the same Network ID, then switch it on. Allow the VPN when the phone
   asks.
3. On the website, tick **Authorized** next to the phone too.

## 4. Tell Phone Print

**If Phone Print is not set up yet:** in the setup window, choose **On my home
Wi-Fi** under **How will your phone reach this PC?**, and **ZeroTier** under
**How will you reach this PC when away?** Then press **Finish setup**.

**If it is already set up:** in the Phone Print window, on the line **Reach
from away**, press **Choose…**, pick **ZeroTier** and press **Save**. If
Phone Print was set up for Tailscale only, it asks to answer on all of the PC's
connections; answer **Yes**.

The window shows **This PC's ZeroTier address**. If it says ZeroTier is not
connected, check steps 2.3 and 2.4, then press **Check again**.

Phone Print lets a phone pair over ZeroTier only when the request reaches the
PC's own ZeroTier address and comes from inside that ZeroTier network. It does
not trust any other address on the PC's ZeroTier adapter.

## 5. Pair the phone (at home)

1. Phone on the home Wi-Fi, ZeroTier switched on.
2. On the PC press **Pair a phone**. The code includes the ZeroTier address.
3. In the app press **Scan the code**, then type your username and password
   and press **Pair**.

A phone paired before you chose ZeroTier learns the new address when it next
connects at home: open the app, **Library**, then **Your PC**.

## 6. Check from mobile data

1. On the phone, **switch Wi-Fi off**. Leave mobile data and ZeroTier on.
2. Open the app, **Library**, then **Your PC**.
3. It should say **Connected. Printer:** and your printer's name.
4. Switch Wi-Fi back on.

## If it does not work

1. Is the PC on, awake and signed in, with the Phone Print window open and
   saying **Running**?
2. Are the PC and the phone both **Authorized** on the website, and is ZeroTier
   switched on on both? A phone can run only one VPN at a time, so switch any
   other VPN off.
3. On the PC, if Windows asked about the network and you did not press
   **Allow**: Windows Security > Firewall & network protection > Allow an app
   through firewall (needs an administrator). Windows may treat the ZeroTier
   network as **Public**; Phone Print must be allowed there too, or the network
   set to Private.
4. Never join the PC to a public ZeroTier network that strangers can join.
