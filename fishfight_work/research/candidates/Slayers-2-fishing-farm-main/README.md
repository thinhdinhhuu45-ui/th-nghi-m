# AutoFish

An auto-fisher for the Roblox fishing minigame where you keep a white marker inside a
moving target zone. It runs the whole loop unattended: **cast → wait for a bite → play
the minigame → collect the fish → cast again.**

It works by reading the screen. No game files are touched, nothing is injected, and no
memory is read. It watches a small region around the fishing bar, finds the marker and
the zone by colour, and drives the mouse and keyboard the same way a player would.

Measured over 21 real catches, it holds the marker inside the zone **88% of the time**,
with a median error of 10 px on a zone 53 px tall. A person playing by hand scores about
54%.

---

## Requirements

- **Windows.** Screen capture and input go through the Win32 API. It will not run on
  macOS or Linux.
- **Python 3.8 or newer.**
- **numpy**, installed for you on first run. `pillow` is optional and only used to draw
  the `test` command's debug picture.

## Install

**You only need Python.** Everything else installs itself on first run.

1. Install **Python 3.8 or newer** from [python.org](https://www.python.org/downloads/).
   In the installer, **tick "Add python.exe to PATH"** — it is at the bottom of the first
   screen and easy to miss. If you already have Python, skip this.
2. Download this repo (green **Code** button → **Download ZIP**) and unzip it anywhere.
3. Double-click **`Run AutoFish.bat`**.

On the first run it installs numpy for you and prints what it is doing, which takes a
minute. After that it starts straight away. If Python is missing it tells you, with the
link. A console window stays open behind the app — leave it, it is where errors show up.

Prefer to do it by hand? `pip install -r requirements.txt`, then `python autofish_gui.py`.

## Getting started

1. Run **`Run AutoFish.bat`**.
2. In the game, start a fishing minigame so the bar is on screen.
3. Click **Select bar** and drag a box around the whole bar, top to bottom. Slightly
   taller than the bar is fine; keep it tight to the bar horizontally.
4. **While a catch is actually running**, click **Test**. You want
   *"found both — marker above/below zone by N px"*. Anything else means the box is off,
   so select it again.
5. Click **START**, then click back into the game so it has focus.

`F8` starts and stops from inside the game, `F9` stops.

The window stays on top of the game so the live strip and the counters stay readable
while it fishes. Minimising still minimises it — it is never pulled back out of the
taskbar. Just don't park it over the fishing bar itself: the bot reads that patch of
screen, and a window sitting on top of it is what the bot would read instead. Another
monitor, or any empty corner, is fine. To turn it off, set `"always_on_top": false` in
`autofish.json`.

> Your screen region and tuning are saved to `autofish.json`, which is intentionally not
> in this repo — everyone's screen layout differs, so each person selects the bar once.

---

## The window

| Part | What it means |
|---|---|
| **Live strip** | The bar as the program sees it. The band is the zone (yellow when the marker is outside, green when inside), the white block is the marker. If this tracks, detection is working. |
| **in zone %** | Share of minigame time the marker was inside the zone. Expect around 85–90% once the region is right. |
| **cast / bite / got** | Casts made, bites hooked, fish collected. These should advance together. |
| **State line** | Which part of the cycle it is in. |

## Settings

| Setting | Default | Notes |
|---|---|---|
| **Latency** | 0.09 s | How long your input takes to show up on screen. The single biggest limit on accuracy — measure yours with `identify` rather than guessing. |
| **Tightness** | 9.0 | How hard it corrects near the centre, in rad/s. 6–12 is sensible; higher starts to chatter. |
| **Auto-cast** | on | Runs the full cycle. Turn off to only play the minigame. |
| **Cast hold** | 1.0 s | How long M1 is held; the cast fires on release. |
| **Re-cast after** | 40 s | No bite for this long → cast again. |
| **Auto-collect** | on | Holds the collect key after each catch. |
| **Collect key** | T | Whatever the game's Collect prompt shows. |
| **Hold for** | 3.0 s | Raise if fish are not being collected. |
| **Invert** | off | Only if holding the mouse moves the marker *down*. |

Settings save as you change them. Everything else lives in `autofish.json`, and each key
is commented in the `DEFAULTS` block at the top of `autofish.py`.

## Tuning it to your machine

The shipped defaults were measured on one setup. How hard the marker accelerates, and how
long your input takes to reach the screen, differ between machines — and latency in
particular dominates accuracy. Halving it roughly halves the average error, so it is worth
ten minutes.

```
python autofish.py record
```

Fish normally for a few catches, press `F9`, then:

```
python autofish.py identify
```

It fits the marker's whole recorded path rather than differentiating it, recovering the
input latency, both accelerations, the zone's speed and how often it turns. Against
synthetic data with known values it lands within 4% on the accelerations and one frame on
the latency. It prints the lines to paste into `autofish.json`.

The other half of latency is not in this program at all: unlock the game's frame rate cap,
run it fullscreen rather than windowed, and turn the graphics down. That chain is where
most of the delay lives.

---

## How it works

### Finding the two boxes

**The zone.** It is yellow when the marker is outside it and green when inside, so the
detector accepts both (high green, low blue). Keying on yellow alone makes the bot go
blind exactly when it is succeeding.

The bar is also *translucent*, so green scenery behind it — lily pads, at the spot where
this turned up — shows through and passes that colour test. So the zone is found as a
compact **block** of rows rather than by spanning every matching row, which let a few
stray pixels two hundred rows away stretch a 53 px zone into a 292 px one. Two things
separate it from scenery: it is compact and tracked frame to frame, and from a standing
start its own lit pixels give it away — 6–12% of the zone's pixels are vividly green in
both of its states, against none of a lily pad seen through the glass.

**The marker.** White normally, but tinted light green while inside the zone, so detection
keys on brightness rather than "whiteness". The search is limited to the columns the zone
occupies, and full-width blocks are rejected — that excludes the bar's glass rim and any
bright scenery behind it.

The zone is drawn *on top of* the marker, and its coloured border fails the brightness
test, so a marker straddling the zone's edge arrives as two fragments a few rows apart.
Picking one fragment puts the reported centre up to half a marker out — and always towards
the side the marker is leaving, exactly while it crosses the boundary. Fragments close
together are rejoined first, and the centre is the midpoint of the rejoined span rather
than its weighted centroid, since the erased rows drag a centroid towards whichever piece
survived. Measured against video, that takes the worst-case position error from 14 px to
2 px, and stops the in-zone/out-of-zone verdict ever being wrong — it was wrong on 8% of
frames.

### Driving the marker

**The marker is a double integrator.** Holding accelerates it upward at a roughly constant
rate, releasing lets it fall at another (measured on one machine: −840 and +730 px/s²). It
is not a velocity control, and that shapes everything.

**Far from the zone**, the fastest way across is bang-bang about the braking parabola —
thrust until the distance left is exactly what it takes to stop, then coast. The switching
test is `p + w·|w|/(2a)`, quadratic in relative velocity. A *linear* look-ahead cannot fit
that curve at both ends: at 120 px/s the true stopping distance is 9.6 px where a 0.13 s
lead predicts 15.6, so it brakes late; at 40 px/s the true figure is 1.1 px against 5.2,
so it lets go early and hunts.

**On the zone**, the marker has to *match* the zone's speed, and holding station takes zero
net acceleration — which a button cannot produce, since it only offers −840 or +730. The
only way to average to zero is to alternate, spending about 46% of the time thrusting. So
close in, the controller stops switching on position: a PD law names a target acceleration
and the button is delta-sigma modulated to deliver it on average. That is what makes dead
centre somewhere the marker can rest rather than somewhere it crosses.

The modulator is clocked, not free-running. The game reads the mouse once per rendered
frame, so a button state shorter than a frame may never be seen at all — deciding faster
than the game can read only throws the modulation away.

Everything is decided on the state predicted one full input latency ahead, rolled forward
through the commands already sent but not yet visible. Velocity comes from a filter that
predicts using the acceleration we know we commanded, rather than differencing consecutive
frames: we poll at 120 Hz while the screen makes new content at 30–60, so differenced
naively most frames show no movement and the occasional one shows four times too much.

### Turning

Nearly all the remaining error is spent on the zone changing direction. Measured over 59
real turns, it does **not** flip instantly: it decelerates from cruise to about 15 px/s
over ~0.15 s and accelerates out again, at roughly 700 px/s² — an acceleration limit of
its own, close to the marker's. It turns about once a second, and its cruising speed
differs per catch (82–210 px/s observed), so the bot learns the speed live rather than
assuming one.

That acceleration is why the controller feeds the zone's own acceleration forward into the
command. To *sit* on something that is accelerating, the marker has to accelerate with it;
a PD has no answer to that and simply trails behind, which showed up as the marker holding
station 8 px below centre — a third of the margin to the zone's edge given away to a
constant. A slow integral trim absorbs whatever is left when a machine's accelerations
differ from the configured ones.

### The cycle

A five-state machine: `cast → settle → wait → fish → collect → cast`. `settle` ignores the
screen while the bobber is in flight so the splash cannot be mistaken for a bar. A catch is
not guaranteed, so the collect key is held after every attempt — a wasted keypress is
harmless and the bot re-casts normally either way.

---

## Unattended runs

Errors are caught, the mouse button and key are always released, and the bot keeps going;
50 consecutive failures stops it cleanly. Activity is appended to `autofish_log.txt`:

```
22:52:10  session  started  region=[1884, 400, 72, 510]
22:52:24  cast     #1
22:52:33  bite     #1
22:52:42  caught   #1  in-zone 96%
22:52:45  collect  #1  (held T for 3.0s)
```

Reading it afterwards:

- `cast` climbing with no `bite` → the game disconnected, or the line stopped going out.
- `caught` without `collect` → the collect key is not landing; raise **Hold for**.
- `STALL` → it is holding the mouse but the marker is not moving, so the clicks are going
  to another window. The line names which one.

Make sure Windows is not set to sleep the display on a schedule. The bot sends real input,
so screen-saver and idle timers stay reset (including Roblox's own AFK kick), but an
explicit sleep will still fire and the bot would then be reading a blank screen.

---

## Troubleshooting

**"No module named numpy"** — numpy lives in Python's per-user site-packages, and a
`PYTHONNOUSERSITE` environment variable makes Python ignore it. The launcher clears that
for its own window and will offer to install numpy if it genuinely cannot find it.

**Test says nothing found** — the region is wrong, or no minigame is on screen. Re-select
the bar with a catch running.

**The window freezes, or the button is stuck on STOP** — the bot itself is almost
certainly still running; only the display stopped. The console window behind the app is
where the traceback will be. Please open an issue with it.

**Marker tracked but always missing the zone** — try **Invert**. If holding the mouse
moves the marker *down* in your game, everything is inverted and nothing else will help.

**It hunts around the zone instead of settling** — **Latency** is probably set too high.
Measure it with `identify`; over-predicting makes it overshoot.

**It casts far more often than it gets bites** — **Re-cast after** may be firing while the
line is already out. Raise it.

**It works badly at one fishing spot but fine elsewhere** — green scenery behind the
translucent bar. This is handled, but if some spot defeats it, move, or re-select a
tighter region.

## Command line

The GUI is a front-end for `autofish.py`, which also runs standalone:

```
python autofish.py select     pick the bar region
python autofish.py test       one frame, prints what it sees, writes debug.png
python autofish.py calibrate  re-probe which input moves the marker
python autofish.py run        run the bot
python autofish.py record     run, and log every frame of the minigame to a CSV
python autofish.py identify   measure your machine's latency and accelerations
```

---

## A note before you use it

Automating gameplay is against the Roblox Terms of Service, whatever method it uses. This
one only reads the screen and sends ordinary mouse and keyboard input, so there is nothing
in the game's process for an anti-cheat to find — but an account that fishes flawlessly
for eleven hours straight is not hard to spot from the server side either. Use it on an
account you would not mind losing, and don't leave it running for days on end.

Offered as-is, with no warranty. Most of what is interesting here is the control problem,
not the fishing.
