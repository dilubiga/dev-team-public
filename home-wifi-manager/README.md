# Home Wi-Fi Manager

Watches the Wi-Fi in every room of the house, works out what's wrong, and fixes
what software can fix. Built for **Vidéotron Helix + TP-Link Deco X20 (×4) in
access-point mode**.

Think of it as a building superintendent: sensors in each room report
how the Wi-Fi feels there; the super (the hub) walks the halls every minute,
restarts the Deco that's acting up (at night, unless it's an emergency), and
leaves you a note about what needs a human, like moving a Deco.

```
 room sensors (Pi Zero 2 W)          hub (Raspberry Pi, wired)          Deco X20 mesh
 ┌───────────────┐   reports    ┌──────────────────────────┐  local API  ┌──────────┐
 │ signal, lag,  │ ───────────▶ │ score → diagnose → fix   │ ──────────▶ │ restart  │
 │ loss, speed,  │   every 5m   │ SQLite · web dashboard   │ ◀────────── │ node/mesh│
 │ neighbours    │              └──────────────────────────┘  mesh state └──────────┘
 └───────────────┘
```

![Dashboard (demo data)](docs/dashboard-demo.png)

## Step 0: free fixes to do today (no hardware needed)

With Decos in access-point mode, these cause most of the instability:

1. **Turn off the Helix's own Wi-Fi** (both bands), in the Helix Fi app or its admin page (usually 10.0.0.1).
   Otherwise it shouts over your Decos on the same air and grabs devices. This alone often fixes "unstable".
2. **Deco app → More → Advanced:** turn on **Fast Roaming** and **Beamforming**.
3. **Placement:** each satellite Deco should be no more than 1–2 walls from another Deco, off the floor,
   not in a cabinet, away from the microwave and fish tank. If any two Decos can be joined by an
   Ethernet cable, do it (Ethernet backhaul is the single biggest upgrade).
4. **Reserve the main Deco's IP** in the Helix (DHCP reservation), so the hub can always find it.

## Shopping list

| What | Qty | ≈ CAD | Notes |
|---|---|---|---|
| Raspberry Pi 4 (2 GB) or Pi 5 + power supply + 32 GB microSD | 1 | $90–130 | The hub. **Plug it into the Helix or the main Deco with an Ethernet cable.** An old laptop running Linux works too. |
| Raspberry Pi Zero 2 W + power supply + 16 GB microSD | 3–4 | $35 each | Room sensors. One per area you care about (e.g. office, basement, bedroom, living room). |

## Set up the hub

On the Pi (Raspberry Pi OS Lite, 64-bit), with this folder copied onto it:

```bash
sudo ./deploy/install-hub.sh
sudo nano /etc/wifimgr/config.toml     # Deco IP, Deco app password, your Wi-Fi name
sudo systemctl restart wifimgr-hub
```

Open `http://<hub-ip>:8080` from any device at home. The install prints the **probe token**; you'll need it for the sensors.

## Set up a room sensor

Flash Raspberry Pi OS Lite onto the Pi Zero 2 W (in Raspberry Pi Imager, set your Wi-Fi network, enable SSH),
put it in the room, then copy `probe/wifimgr_probe.py` and the `deploy/` folder onto it and run:

```bash
sudo ./deploy/install-probe.sh http://<hub-ip>:8080 <probe-token> bureau "Office"
```

Repeat per room with a different id/name. A room shows up on the dashboard within 5 minutes.

## What it fixes, and how carefully

You picked **"safe"**: it restarts things by itself, but politely.

| It notices… | It does… |
|---|---|
| One Deco's rooms have packet loss/lag while the rest of the house is fine | Restarts **that Deco** at 02:30–05:00. Restarts it right away if it's been really bad (score < 30) for 10+ min |
| Several Decos struggling at once | Restarts **the whole mesh** (same timing rules) |
| A satellite has a weak link to the mesh | Restarts it once a week at night so it re-picks its uplink; tells you to move it |
| Score below 60 all day | One overnight mesh restart (to redo channel choices), at most once a week |
| Internet down but Wi-Fi fine | **Nothing**: that's Vidéotron. Logs the outage (handy when you call them) |
| A Deco dropped out of the mesh | Tells you. (Auto-restart of the mesh for this only in `autopilot`.) |
| Helix Wi-Fi still on, loud neighbour on your channel, device stuck on a far Deco, slow DNS, weak room | Tells you exactly what to change |

Guard rails: one restart per Deco per 12 h, one mesh restart per 24 h, max 3 fixes a day, and a queued fix
is cancelled if the problem goes away by itself. 30 minutes after each fix it records the score before and
after, so you can see whether it helped.

**It starts in dry-run mode** (`dry_run = true`): for the first few days it logs "would have restarted X"
without doing it. When those calls look sensible, set `dry_run = false` and restart the hub.

## Honest limits

- The Deco X20 picks its own channels and channel width; no tool (including the Deco app) lets you set them.
  So the fixes are restarts plus advice; the advice is where most of the improvement comes from.
- The Deco connection uses the same unofficial local API as Home Assistant's integrations
  ([`tplinkrouterc6u`](https://github.com/AlexandrErohin/TP-Link-Archer-C6U)). A Deco firmware update could
  break it. The dashboard will say "Can't talk to the main Deco"; monitoring keeps working.
- The dashboard has no login. Keep it on your home network: **never port-forward it** on the Helix.

## Try it without any hardware

```bash
pip install -e .
wifimgr-hub --demo        # a fake house with fake problems → http://localhost:8080
```

## Development

```bash
pip install -e ".[dev]" && pytest
```

| Path | What |
|---|---|
| `probe/wifimgr_probe.py` | Room sensor (Python stdlib only) |
| `wifimgr/scoring.py` | One measurement → 0–100 score |
| `wifimgr/rules.py` | Diagnosis: measurements → findings + proposed fixes |
| `wifimgr/actions.py` | Guard rails and running fixes |
| `wifimgr/deco.py` | Deco X20 local API |
| `wifimgr/hub.py` | API, background loop, dashboard server |
| `wifimgr/static/index.html` | Dashboard |
