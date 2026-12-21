# Away from home, way B: direct (a port on your router)

With direct access the app reaches your PC with no second app. Your router
opens one port (8790) that leads to Phone Print on the PC.

**Know the risk first.** The window says: "Opens a door on your router to this
PC. A flaw in Phone Print could let a stranger in. Tailscale avoids that."
Only paired phones are let in and the connection is encrypted, but a flaw in
Phone Print or the software it is built on could let a stranger reach the PC or
start the printer. [Tailscale](connect-tailscale.md) does not carry this risk.

**Not tried yet:** this has never been used with a real router, and never from
a real phone. Everything about the router has only been tested with a pretend
one. Treat the first time as a test.

## 1. Turn it on

First [set up the PC](install-helper.md). Then do one of these:

- In the setup window, tick **Also reach this PC away from home** before
  pressing **Finish setup**.
- Or later, in the Phone Print window, on the line **Away from home: off**,
  press **Turn on…**, read the warning and answer **Yes**.

Keep the Phone Print window open (minimising is fine). Closing it, or pressing
**Stop**, takes the port off the router again.

## 2. See what the router did

Wait a few seconds and read the **Away from home** lines in the window.

| The window says | What it means | What to do |
|---|---|---|
| **Away from home: on**, "Port 8790 is forwarded by your router." | Done. | Go to step 4. |
| "Port 8790 on your router already forwards to this PC." | Someone set it up by hand. Phone Print leaves it alone. | Go to step 4. |
| **on, needs a step**, "Your router did not answer" or "Your router would not forward the port by itself." | Do it by hand. | Step 3. |
| **on, needs a step**, "Port 8790 on your router is already used by another device or program" | Another entry has the port. | Remove that entry in your router if you know it is not needed, or use another port (see the last section). |
| **on, but it cannot work here** | Your internet provider shares one address between homes (or you have two routers, one behind the other). | Press **Turn off** and use [Tailscale](connect-tailscale.md). |
| **on, not working yet** | No network, or the router gave an unclear answer. It keeps trying. | Check the PC's network and wait a few minutes. |

A line saying "Phone Print asked api.ipify.org for your public address" means
the router did not tell it, so a public "what is my address" service was asked.

Many routers have a switch called **UPnP** that lets programs open ports by
themselves. If it is off you will see "needs a step". Either switch it on, or
leave it off and do step 3.

## 3. Forward the port by hand (only if needed)

The window shows what to enter, for example: "TCP port 8790 to 192.168.1.20,
port 8790". Use **your** numbers from the window.

1. Open your router's settings page in a web browser. The address and password
   are often on a sticker on the router. (The address is also the "default
   gateway" in Windows' network details.)
2. Find **Port forwarding** (it may be called "Virtual server", "NAT" or
   "Applications").
3. Add a new entry:

   | Field | Enter |
   |---|---|
   | Name | `PhonePrint by hand` (not exactly "Phone Print": the program treats an entry with that name as its own and may remove it) |
   | Protocol | **TCP** |
   | External (outside) port | **8790** |
   | Internal (PC) address | the address the window shows |
   | Internal port | **8790** |

4. Save.
5. If your router offers it ("DHCP reservation" or "static lease"), set the PC
   to keep the same address. Otherwise the entry may one day point at the wrong
   device.

If the router never answers Phone Print, the window goes on saying **needs a
step** even after you have done this correctly. Only the test in step 5 tells
you whether it works.

## 4. Pair the phone at home

Turn direct access on first (step 1).

1. Phone on the home Wi-Fi.
2. In the Phone Print window press **Pair a phone**.
3. In the app press **Scan the code** and scan it.
4. Type your username and password and press **Pair**.

A phone that is **already paired** does not need pairing again: with the phone
on home Wi-Fi, open the app, **Library**, then **Your PC**. That is how it
learns your outside address. Pairing itself never works from mobile data.

## 5. Check from mobile data

1. On the phone, **switch Wi-Fi off**, and switch Tailscale off if you have it
   (so that you test the direct way).
2. Open the app, **Library**, then **Your PC**.
3. It should say **Connected. Printer:** and your printer's name.
4. Switch Wi-Fi back on.

## If it does not work

1. Is the PC on and awake, the Phone Print window open and saying **Running**,
   and **Away from home: on**?
2. Did you open **Library**, **Your PC** at home after turning it on?
3. **Does your provider share addresses (often called CGNAT)?**
   1. On the router's status page, find the "WAN" or "Internet" IP address.
   2. On a computer at home, search the web for "what is my IP".
   3. If the two differ, or the router's address starts with `10.`,
      `192.168.`, `172.16.` to `172.31.`, or `100.64.` to `100.127.`, direct
      access cannot work as it is. Ask your provider for a public IP address,
      or use Tailscale.

   Phone Print can only warn you about this when the router tells it the
   address.
4. Windows Firewall on the PC has to let Phone Print in. Open Windows
   Security > Firewall & network protection > Allow an app through firewall,
   check that Phone Print is ticked for **Private** networks (changing it needs
   an administrator), and that your home Wi-Fi is set as a Private network.
5. Your home's public address can change. If it does while you are out, the
   phone works again after one visit home (open **Library**, **Your PC**).

## Turning it off

1. In the Phone Print window, on the **Away from home: on** line, press
   **Turn off**. Phone Print removes the port it opened.
2. **A port you forwarded by hand stays.** Delete that entry in your router
   yourself.
3. If the window says a port "may still be open on your router", delete the
   "Phone Print" entry in the router.

Closing Phone Print also removes the port it opened, and so does uninstalling.
After a crash or a power cut the entry runs out by itself within an hour,
unless the router ignores time limits (the window tells you when it does).

## Changing the port, or using your own host name

These two are only in the settings file.

1. Close Phone Print.
2. Open `%LOCALAPPDATA%\PhonePrint\config.toml` in Notepad.
3. Add or change these lines:

   ```toml
   remote_port = 8790                  # the port opened on the router
   remote_host = "myhome.duckdns.org"  # your own host name: no https://, no :port
   ```

4. Save, and start Phone Print.
5. On the phone, at home, open **Library**, then **Your PC**.

Lost a phone? See [If a phone is lost](using.md#if-a-phone-is-lost).
