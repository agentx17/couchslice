# Away from home, way D: NetBird

NetBird is a separate free app that links your phone and your PC privately,
much like [Tailscale](connect-tailscale.md). Nothing on your router is opened,
and strangers on the internet cannot reach Phone Print through it
([which should I pick?](install-helper.md#away-from-home-which-should-i-pick)).

**Not yet tried on a real PC:** Phone Print has never been used with NetBird,
on a real PC or phone. It finds NetBird on the PC by the name NetBird gives its
network adapter (`wt0`), taken from NetBird's own description, not from a real
install. If the Phone Print window says NetBird is not connected although it
is, use [Tailscale](connect-tailscale.md) instead: **Tailscale is the tested
way.** The names of buttons inside NetBird are from that product and may differ
from what you see.

Do this **at home**. First [set up the PC](install-helper.md) and install the
app ([Android](install-android.md) or [iPhone](install-iphone.md)).

## 1. NetBird on the PC

1. On the PC, open NetBird's Windows install page,
   <https://docs.netbird.io/how-to/installation/windows>, and get the installer.
2. Install it. Windows may ask for an administrator password.
3. Open NetBird and press **Connect**. Sign in when the browser opens (a free
   account). **Remember which account you used.**
4. Check that NetBird says it is connected.

## 2. NetBird on the phone

1. Get **NetBird** from the App Store or Play Store and open it.
2. Sign in with the **same account** as on the PC and connect. Allow the VPN
   when the phone asks.

## 3. Tell Phone Print

**If Phone Print is not set up yet:** in the setup window, choose **On my home
Wi-Fi** under **How will your phone reach this PC?**, and **NetBird** under
**How will you reach this PC when away?** Then press **Finish setup**.

**If it is already set up:** in the Phone Print window, on the line **Reach
from away**, press **Choose…**, pick **NetBird** and press **Save**. If Phone
Print was set up for Tailscale only, it asks to answer on all of the PC's
connections; answer **Yes**.

The window shows **This PC's NetBird address** (it starts with `100.`). If it
says NetBird is not connected, connect it, then press **Check again**.

Phone Print finds NetBird by its connection on the PC, which NetBird names
`wt0`. If you renamed it, Phone Print does not find it.

Phone Print lets a phone pair over NetBird only when the request reaches the
PC's own NetBird address and comes from inside the NetBird network.

## 4. Pair the phone (at home)

1. Phone on the home Wi-Fi, NetBird connected.
2. On the PC press **Pair a phone**. The code includes the NetBird address.
3. In the app press **Scan the code**, then type your username and password
   and press **Pair**.

A phone paired before you chose NetBird learns the new address when it next
connects at home: open the app, **Library**, then **Your PC**.

## 5. Check from mobile data

1. On the phone, **switch Wi-Fi off**. Leave mobile data and NetBird on.
2. Open the app, **Library**, then **Your PC**.
3. It should say **Connected. Printer:** and your printer's name.
4. Switch Wi-Fi back on.

## If it does not work

1. Is the PC on, awake and signed in, with the Phone Print window open and
   saying **Running**?
2. Is NetBird connected on **both**, with the same account? A phone can run
   only one VPN at a time, so switch any other VPN off.
3. On the PC, if Windows asked about the network and you did not press
   **Allow**: Windows Security > Firewall & network protection > Allow an app
   through firewall (needs an administrator).
4. The app on the phone may call the NetBird address a Tailscale address: both
   start with `100.`. That is only a name; it still works.
