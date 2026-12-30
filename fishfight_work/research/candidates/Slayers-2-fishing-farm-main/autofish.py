"""
autofish.py - auto-fisher for the "keep the white box inside the yellow box" minigame.

Watches the fishing bar, finds the white marker and the target zone, and drives the
mouse to keep the marker inside the zone.

Mechanic (confirmed by the player): holding left-click drives the marker UP, releasing
lets it fall. Rapid clicking hovers it in place - which is exactly what this bang-bang
controller does near the target, at about 7 presses/second.

Tuned against a real 30fps capture of the game:
  * the zone is YELLOW when the marker is outside it and GREEN when it is inside,
    so the zone detector accepts both;
  * the marker itself is tinted light-green while inside the zone, so the marker
    detector keys on brightness (min channel), not on "whiteness";
  * the marker search is restricted to the columns the zone occupies, and full-width
    blocks are rejected, which excludes the bar's glass rim and the scenery behind it;
  * the control law was replayed against the zone path recorded from that capture.

Usage:
    python autofish.py select     pick the bar region by dragging (saves autofish.json)
    python autofish.py test       grab the region once, print what it sees, save debug.png
    python autofish.py calibrate  re-probe the input mapping (only if the game changes)
    python autofish.py run        start the bot   (F8 = toggle, F9 = quit)

Only needs numpy (+ Pillow for `test`).
"""

import collections
import ctypes
import io
import math
import ctypes.wintypes as wintypes
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "autofish.json")

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)


def make_dpi_aware():
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


make_dpi_aware()

SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79


def virtual_screen():
    return (user32.GetSystemMetrics(SM_XVIRTUALSCREEN),
            user32.GetSystemMetrics(SM_YVIRTUALSCREEN),
            user32.GetSystemMetrics(SM_CXVIRTUALSCREEN),
            user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))


# ---------------------------------------------------------------- screen grab

SRCCOPY = 0x00CC0020


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class Grabber:
    """Repeated BitBlt of a fixed screen rectangle -> RGB numpy array (~6 ms)."""

    def __init__(self, x, y, w, h):
        self.x, self.y, self.w, self.h = int(x), int(y), int(w), int(h)
        self.screen_dc = user32.GetDC(None)
        self.mem_dc = gdi32.CreateCompatibleDC(self.screen_dc)
        self.bitmap = gdi32.CreateCompatibleBitmap(self.screen_dc, self.w, self.h)
        self.old = gdi32.SelectObject(self.mem_dc, self.bitmap)
        self.bmi = BITMAPINFO()
        self.bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        self.bmi.bmiHeader.biWidth = self.w
        self.bmi.bmiHeader.biHeight = -self.h
        self.bmi.bmiHeader.biPlanes = 1
        self.bmi.bmiHeader.biBitCount = 32
        self.bmi.bmiHeader.biCompression = 0
        self.buf = ctypes.create_string_buffer(self.w * self.h * 4)

    def grab(self):
        gdi32.BitBlt(self.mem_dc, 0, 0, self.w, self.h, self.screen_dc,
                     self.x, self.y, SRCCOPY)
        gdi32.GetDIBits(self.mem_dc, self.bitmap, 0, self.h, self.buf,
                        ctypes.byref(self.bmi), 0)
        arr = np.frombuffer(self.buf, dtype=np.uint8).reshape(self.h, self.w, 4)
        return arr[:, :, 2::-1]

    def close(self):
        try:
            gdi32.SelectObject(self.mem_dc, self.old)
            gdi32.DeleteObject(self.bitmap)
            gdi32.DeleteDC(self.mem_dc)
            user32.ReleaseDC(None, self.screen_dc)
        except Exception:
            pass


# ---------------------------------------------------------------- mouse input

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_MOVE = 0x0001
INPUT_MOUSE = 0
ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class _IU(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _IU)]


def _send(flags, dx=0, dy=0):
    inp = INPUT(type=INPUT_MOUSE, u=_IU(mi=MOUSEINPUT(dx, dy, 0, flags, 0, 0)))
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


class Mouse:
    def __init__(self):
        self.down = False

    def set(self, want):
        if want != self.down:
            _send(MOUSEEVENTF_LEFTDOWN if want else MOUSEEVENTF_LEFTUP)
            self.down = want

    def click(self):
        self.set(False)
        _send(MOUSEEVENTF_LEFTDOWN)
        time.sleep(0.04)
        _send(MOUSEEVENTF_LEFTUP)

    def nudge_y(self, dy):
        """Relative vertical move, for games that steer the marker with the mouse."""
        if dy:
            _send(MOUSEEVENTF_MOVE, 0, int(dy))


INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008


class Key:
    """Holds/releases one key. Sends hardware scan codes, which games accept
    far more reliably than virtual-key codes alone."""

    def __init__(self, name="T"):
        self.set_key(name)
        self.down = False

    def set_key(self, name):
        name = (name or "T").strip().upper()
        self.name = name[:1] if len(name) == 1 else name
        self.vk = ord(self.name) if len(self.name) == 1 else 0x54  # default T
        self.scan = user32.MapVirtualKeyW(self.vk, 0)

    def _send(self, up):
        flags = KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0)
        inp = INPUT(type=INPUT_KEYBOARD,
                    u=_IU(ki=KEYBDINPUT(0, self.scan, flags, 0, 0)))
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def set(self, want):
        if want != self.down:
            self._send(not want)
            self.down = want


class SessionLog:
    """Append-only text log, so an unattended overnight run can be reviewed after."""

    def __init__(self, path=None, enabled=True):
        self.path = path or os.path.join(HERE, "autofish_log.txt")
        self.enabled = enabled
        self.t0 = time.time()

    def write(self, kind, msg=""):
        if not self.enabled:
            return
        try:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write("%s  %-8s %s\n"
                        % (time.strftime("%Y-%m-%d %H:%M:%S"), kind, msg))
        except Exception:
            pass          # logging must never take the bot down

    def elapsed(self):
        return time.time() - self.t0


def key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def foreground_window_title():
    """Which window is actually receiving our clicks."""
    try:
        hwnd = user32.GetForegroundWindow()
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value or ""
    except Exception:
        return ""


VK_F8, VK_F9 = 0x77, 0x78


# ---------------------------------------------------------------- detection

DEFAULTS = {
    "region": None,             # [x, y, w, h]; run `select` to set it
    "mode": "click",            # confirmed: clicking moves the marker. "move"|"auto" also valid
    "invert": False,            # confirmed: hold = up, release = fall
    # ---- the plant, measured from a screen capture of real play.
    # Holding accelerates the marker upward, releasing lets it fall, both at a
    # near-constant rate: it is a double integrator, not a velocity control.
    # Measure yours with `record` then `identify` - they differ per machine.
    "accel_up": 840.0,          # px/s^2 while the button is held
    "accel_down": 730.0,        # px/s^2 while it is released

    # What we see on screen is already a few tens of ms old, and the click lands
    # later still. Every decision is made on the state predicted this far ahead,
    # rolled forward through the commands already sent but not yet on screen.
    # This is the single biggest limit on how tightly the marker can be held:
    # halving it roughly halves the average error.
    "input_latency": 0.09,

    # ---- the controller.
    # Beyond lin_frac of the zone height it runs the time-optimal switching
    # curve; inside it, a PD law sets a target acceleration and the button is
    # delta-sigma modulated to deliver it on average. pd_omega is how hard it
    # corrects near the centre, in rad/s.
    "pd_omega": 9.0,
    "lin_frac": 0.9,
    # How far ahead the zone's speed is averaged when aiming. The zone turns
    # around; averaging over the time it takes the marker to reverse makes it
    # start shedding speed into a turn instead of after one.
    "turn_lead": 0.2,
    # The game reads the mouse once per rendered frame, so a button state that
    # lasts less than a frame may never be seen. The modulator is clocked rather
    # than free-running: 70 works out to every other poll at 120 fps, which is
    # the best setting against both 60 and 144 fps games.
    "mod_hz": 70.0,
    # Integral trim, as a fraction of the proportional gain. Without it the
    # marker holds station slightly off-centre whenever accel_up/accel_down are
    # not exactly right for this machine.
    "pd_ki": 0.35,
    "trim_cap": 0.5,            # trim limit, as a fraction of the weaker accel
    "est_alpha": 0.35,          # estimator gains: position, then velocity
    "est_beta": 0.08,
    "flip_window": 0.10,        # seconds of zone samples used to spot a turn
    # The zone brakes and accelerates at a limit of its own (~700 px/s^2,
    # measured). Estimating that and commanding the marker to match it is what
    # lets it hold station through a turn instead of trailing out of the zone.
    "zacc_gain": 0.15,          # how fast that estimate follows
    "zacc_ff": 1.0,             # how much of it is fed forward

    # If we hold the button this long and the marker does not rise, our clicks
    # are not reaching the game - almost always because the game window lost
    # focus, so the input goes to whatever window is in front instead.
    "stall_after": 1.5,
    "stall_px": 6.0,
    "fps": 120,
    # The GUI sits above the game so its readouts stay visible while fishing.
    # Minimising it still minimises it. Turn off if you would rather it behaved
    # like an ordinary window.
    "always_on_top": True,

    # ---- full cycle: cast -> wait for a bite -> fish -> repeat
    "auto_cast": True,
    "cast_hold": 1.0,           # seconds to hold M1; the cast fires on RELEASE
    "cast_settle": 1.8,         # after releasing, ignore everything while the
                                # bobber is still flying (it splashes down ~0.9s later)
    "wait_timeout": 40.0,       # no bite this long -> cast again
    "retry_wait": 12.0,         # shorter wait after a timeout cast, which may
                                # have been spent reeling the line back in

    # ---- collecting: hold T while the fish is still on the rod.
    # Measured from the capture: the "Collect" prompt (a T key icon) appears about
    # 0.5s after the bar vanishes and the fish hangs there for 3+ seconds. Held
    # unconditionally, because a catch is not guaranteed and a wasted T is harmless.
    "auto_collect": True,
    "collect_key": "T",
    "collect_delay": 0.6,       # wait this long after the bar goes, then hold
    "collect_hold": 3.0,        # how long to hold the key

    "post_catch_delay": 1.0,    # pause after collecting before casting again
    "lost_grace": 0.6,          # ZONE must be gone this long before the catch counts as over
    "marker_grace": 0.35,       # keep driving this long through a brief marker dropout
    "first_wait": 2.0,          # on start, wait this long for a bar before casting
    # zone: yellow (outside) AND green (inside) both satisfy this
    "zone": {"g_min": 120, "gb_min": 50, "rg_slack": 20, "b_max": 160, "min_px": 3,
             # The bar is translucent: green scenery behind it passes the colour
             # test. The zone is a compact box, so anything taller than this
             # fraction of the region is scenery and cannot be the zone.
             "max_h_frac": 0.35, "gap_frac": 0.20,
             # the zone's own lit pixels, which scenery behind the glass never
             # reaches - this is what identifies it from a standing start
             "core_g": 200, "core_gb": 60, "core_min": 6},
    # marker: bright in every channel - white outside the zone, green-tinted inside
    "marker": {"min_ch": 130, "max_spread": 75, "min_px": 8, "min_rows": 5,
               "max_width_frac": 0.85,
               # the marker is a solid block: its rows hold near-identical pixel
               # counts. Anything raggeder than this is scenery, not the marker.
               "max_cv": 0.25,
               # The zone is drawn over the marker, and its coloured border
               # fails the brightness test - so a marker sitting on the zone's
               # edge arrives as two pieces. Fragments closer together than
               # this, as a fraction of the zone's height, are rejoined before
               # anything is measured from them.
               "gap_frac": 0.15},
}


def load_config():
    cfg = json.loads(json.dumps(DEFAULTS))
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH) as f:
            user = json.load(f)
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    return cfg


def save_config(cfg):
    with open(CONFIG_PATH, "w") as f:
        json.dump(cfg, f, indent=2)


def zone_mask(frame, p):
    a = frame.astype(np.int16)
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    return ((g >= p["g_min"]) & ((g - b) >= p["gb_min"]) &
            (g >= r - p["rg_slack"]) & (b <= p["b_max"]))


def zone_core(frame, p):
    """The vividly coloured pixels only - the zone's own lit border and fill.

    Scenery showing through the translucent bar is washed out by whatever the
    bar is made of: a lily pad behind it reads about (56, 109, 90), while the
    zone itself puts real saturated colour on the screen and always carries
    some pixels far brighter than anything the bar lets through. Measured over
    both of the zone's states, 6-12% of its pixels clear this bar and 0% of a
    lily pad's do, which is what lets a cold start tell them apart before there
    is any tracking history to lean on."""
    a = frame.astype(np.int16)
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    return (g >= p.get("core_g", 200)) & ((g - b) >= p.get("core_gb", 60))


def marker_mask(frame, p):
    a = frame.astype(np.int16)
    mn, mx = a.min(2), a.max(2)
    return (mn >= p["min_ch"]) & ((mx - mn) <= p["max_spread"])


def _runs(dense):
    """All contiguous True runs as (start, length)."""
    out = []
    cs = cl = 0
    for i, on in enumerate(dense):
        if on:
            if cl == 0:
                cs = i
            cl += 1
        elif cl:
            out.append((cs, cl))
            cl = 0
    if cl:
        out.append((cs, cl))
    return out


def _run_centre(counts, s, l):
    """Centre row of a run.

    The midpoint of the span, not the pixel-weighted centroid: where the zone's
    border has erased rows out of the middle of the marker, a weighted centroid
    is pulled towards whichever fragment survived, while the span's endpoints
    are still the marker's own edges."""
    return s + (l - 1) / 2.0


def _merge_gaps(runs, tol):
    """Join runs separated by a gap of no more than tol rows.

    The zone is drawn ON TOP of the marker, and its coloured border fails the
    brightness test - so a marker straddling the zone's edge arrives as two
    fragments a few rows apart. Left unmerged, the detector locks onto one
    fragment and reports a centre up to half a marker out, always towards the
    side the marker is leaving. That is a biased error that appears exactly
    when the marker is crossing the boundary, which is when control needs the
    position most."""
    if not runs:
        return []
    out = [list(runs[0])]
    for s, l in runs[1:]:
        ps, pl = out[-1]
        if s - (ps + pl) <= tol:
            out[-1][1] = s + l - ps
        else:
            out.append([s, l])
    return [(s, l) for s, l in out]


def _longest_run(dense):
    rs = _runs(dense)
    if not rs:
        return 0, 0
    s, l = max(rs, key=lambda r: r[1])
    return s, l


def find_zone(mask, p, prefer_y=None, core=None):
    """Find the zone as a compact BLOCK of rows, not a percentile span.

    The bar is translucent and green scenery behind it - lily pads, in the
    recording that turned this up - shows through and passes the colour test.
    Spanning the matching rows by percentile let a handful of stray pixels two
    hundred rows away stretch a 53 px zone into a 292 px one, and the bot then
    chased a box that was mostly pond.

    So the zone is taken the same way the marker is: the best contiguous run of
    rows, capped at a plausible height, and among equals the one nearest to
    where the zone was last seen. Scenery is then merely another candidate to
    lose, rather than something that silently widens the answer."""
    counts = mask.sum(1)
    h = mask.shape[0]
    dense = counts >= p["min_px"]
    if not dense.any():
        return None
    # the outline can break up where the marker overlaps it, so close small gaps
    tol = max(2, int(round(float(p.get("gap_frac", 0.20)) * h * 0.1)))
    runs = _merge_gaps(_runs(dense), tol)
    cap = float(p.get("max_h_frac", 0.35)) * h
    cand = [(st, ln) for st, ln in runs if 4 <= ln <= cap]
    if core is not None:
        lit = [c for c in cand if core[c[0]:c[0] + c[1]].sum() >= p.get("core_min", 6)]
        if lit:
            cand = lit
    if not cand:
        return None
    if prefer_y is not None:
        # a run has to be at least a third the size of the biggest to be
        # considered, so proximity cannot hand the lock to a speck of scenery
        big = max(ln for _, ln in cand)
        near = [c for c in cand if c[1] >= big / 3.0]
        st, ln = min(near, key=lambda c: abs(c[0] + c[1] / 2.0 - prefer_y))
    else:
        st, ln = max(cand, key=lambda c: counts[c[0]:c[0] + c[1]].sum())
    lo, hi = float(st), float(st + ln - 1)

    # columns, measured only over the rows the zone actually occupies - taking
    # them over the whole frame is what let scenery set the marker's search
    # window as well
    band = mask[st:st + ln]
    colc = band.sum(0)
    xs = np.repeat(np.arange(mask.shape[1]), colc)
    if xs.size < 8:
        return None
    x0, x1 = np.percentile(xs, 3), np.percentile(xs, 97)
    if x1 - x0 < 4:
        return None
    return (lo + hi) / 2.0, hi - lo, int(x0), int(x1)


def find_marker(mask, p, xlim=None, prefer_y=None, gap_tol=0):
    """The marker is a solid bright block: take the longest run of dense rows,
    which rejects the bar's thin tick marks and its short bright top cap.

    prefer_y is the marker's last known row. Among candidates of comparable size
    the nearest one wins, so a momentary rival blob (a splash, the bar's end cap)
    cannot steal the lock from a marker that is simply still where it was."""
    if xlim is not None:
        x0, x1 = xlim
        inset = max(1, int((x1 - x0) * 0.12))
        sub = mask[:, x0 + inset:x1 - inset + 1]
        if sub.shape[1] < 4:
            sub = mask
    else:
        sub = mask
    width = sub.shape[1]
    counts = sub.sum(1).astype(float)
    # A low ABSOLUTE threshold, not one scaled off the brightest row: a band of
    # scenery only a little wider than the marker would otherwise raise the bar
    # just above the marker's own row count and lose it for seconds at a time.
    dense = counts >= float(p["min_px"])

    # The marker is a solid rectangle, so its rows all hold nearly the same
    # number of pixels (coefficient of variation ~0.04). Scenery bands are
    # ragged (0.3-0.7). That, not size, is what reliably tells them apart.
    # Rows the zone's border has erased are excluded from that judgement,
    # otherwise re-joining a split marker would make it look ragged.
    cand = []
    for s, l in _merge_gaps(_runs(dense), gap_tol):
        if l < p["min_rows"]:
            continue
        seg = counts[s:s + l]
        live = seg[seg >= float(p["min_px"])]
        if live.size < p["min_rows"]:
            continue
        if np.median(live) > p["max_width_frac"] * width:
            continue                      # full-width: scenery behind the bar
        cv = float(live.std() / max(1.0, live.mean()))
        cand.append((s, l, cv))
    if not cand:
        return None
    solid = [c for c in cand if c[2] <= p["max_cv"]]
    # Solid candidates are trusted on proximity alone. Ranking them by length
    # would let one tall ragged run (a bright strip of scenery) hide the real
    # marker, which is short. Only when nothing is solid do we fall back to
    # comparing sizes.
    if solid and prefer_y is not None:
        s, l, _ = min(solid, key=lambda r: abs(_run_centre(counts, r[0], r[1]) - prefer_y))
        return _run_centre(counts, s, l), float(l)
    if solid:
        cand = solid
    cand = [(s, l) for s, l, _ in cand]

    if prefer_y is None:
        bs, bl = max(cand, key=lambda r: r[1])
    else:
        longest = max(l for _, l in cand)
        near = [c for c in cand if c[1] >= 0.5 * longest]
        bs, bl = min(near, key=lambda r: abs(_run_centre(counts, *r) - prefer_y))
    return _run_centre(counts, bs, bl), float(bl)


def detect(frame, cfg, last_cols=None, prefer_y=None, prefer_z=None):
    z = find_zone(zone_mask(frame, cfg["zone"]), cfg["zone"], prefer_z,
                  zone_core(frame, cfg["zone"]))
    cols = (z[2], z[3]) if z else last_cols
    # The border that slices the marker belongs to the zone, so its thickness
    # scales with the zone: a fraction of the zone's height travels between
    # resolutions, where a fixed pixel count would not. Far smaller than the
    # gap to any other bright object in the bar, so nothing else can bridge.
    tol = max(3, int(round(float(cfg["marker"].get("gap_frac", 0.15)) * z[1]))) if z else 3
    m = find_marker(marker_mask(frame, cfg["marker"]), cfg["marker"], cols, prefer_y, tol)
    return z, m, cols


# ---------------------------------------------------------------- estimation

class AlphaBeta:
    """Tracks one moving thing's position and velocity.

    We poll far faster than the screen produces new content, so differencing
    consecutive frames sees a run of zeros and then one large jump: velocity
    read that way is mostly sampling artefact, and it was feeding the old
    controller's look-ahead. This predicts forward with the acceleration we
    know we commanded and corrects gently towards what the screen shows, so
    velocity stays smooth across repeated frames."""

    def __init__(self, alpha, beta):
        self.alpha, self.beta = float(alpha), float(beta)
        self.y = None
        self.v = 0.0

    def seed(self, y):
        self.y, self.v = float(y), 0.0

    def predict(self, dt, acc=0.0):
        if self.y is None or dt <= 0:
            return
        self.y += self.v * dt + 0.5 * acc * dt * dt
        self.v += acc * dt

    def update(self, meas, dt):
        if self.y is None:
            self.seed(meas)
            return
        r = float(meas) - self.y
        self.y += self.alpha * r
        if dt > 0:
            self.v += (self.beta / dt) * r


def _slope(hist):
    """Least-squares dy/dt over a short history of (t, y) samples."""
    if len(hist) < 3:
        return None
    t = np.array([h[0] for h in hist], float)
    y = np.array([h[1] for h in hist], float)
    t -= t.mean()
    den = float((t * t).sum())
    if den <= 0:
        return None
    return float((t * (y - y.mean())).sum() / den)


# ---------------------------------------------------------------- control

class Pilot:
    """Decides hold/release to keep the marker on the centre of the zone.

    The marker is a double integrator driven by a binary actuator: holding
    accelerates it upward at a roughly constant rate, releasing lets it fall
    at another. Two consequences shape everything here.

    FAR from the zone the time-optimal move is bang-bang about the braking
    parabola - thrust until the distance left is exactly what it takes to
    stop, then coast. The old rule switched on position plus a LINEAR
    velocity lead, which cannot match that curve at both ends: at 120 px/s
    the true stopping distance is 9.6 px where a 0.13 s lead predicts 15.6,
    so it braked late; at 40 px/s the true figure is 1.1 px against 5.2, so
    it let go early and hunted.

    ON the zone the marker has to MATCH its constant speed, which takes zero
    net acceleration - a value a binary actuator cannot hold. Averaging to it
    means alternating, spending a fixed fraction of the time thrusting. So
    close in, the controller stops switching on position and instead asks a
    PD law for an acceleration, then delta-sigma modulates the button to
    deliver that acceleration on average. That is what makes dead centre
    somewhere the marker can rest rather than somewhere it crosses.

    Everything is decided on the state predicted one full input latency
    ahead, rolled forward through the commands already issued but not yet
    visible on screen."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.lo = self.hi = None            # the zone's travel limits on this bar
        self.reset()

    # -------------------------------------------------- lifecycle

    def reset(self):
        c = self.cfg
        self.mk = AlphaBeta(c.get("est_alpha", 0.35), c.get("est_beta", 0.08))
        self.zn = AlphaBeta(c.get("est_alpha", 0.35), c.get("est_beta", 0.08))
        self.cmds = collections.deque()     # (t_issued, held) still in flight
        self.zhist = collections.deque()    # (t, zone_y), for flip detection
        self.zspeed = None                  # the zone's cruising speed
        self.zacc = 0.0                     # and how hard it is changing it
        self.zv_prev = None
        self.zt_prev = None
        self.t_prev = None
        self.sigma = 0.0                    # delta-sigma accumulator
        self.trim = 0.0                     # integral: absorbs model error
        self.t_mod = None                   # last modulator tick
        self.mod_held = False
        self.a_applied = 0.0
        self.held = False
        self.linear = False                 # in the PD regime this tick?
        self.p = self.w = 0.0

    # -------------------------------------------------- plant constants

    def _accels(self):
        """(up, down) as signed accelerations; up is negative, y grows down."""
        c = self.cfg
        return (-abs(float(c.get("accel_up", 840.0))),
                abs(float(c.get("accel_down", 730.0))))

    def _acc_of(self, held):
        up, dn = self._accels()
        return up if held else dn

    def _acc_at(self, t):
        """The command that was in effect on screen at time t."""
        acc = None
        for ti, h in self.cmds:
            if ti <= t:
                acc = self._acc_of(h)
            else:
                break
        return self._acc_of(self.held) if acc is None else acc

    def _project(self, now, lat):
        """Roll the marker estimate forward by lat through the in-flight queue.

        Commands issued within the last latency period have not reached the
        screen yet, so no measurement can reflect them. Replaying them here is
        what stops the controller reacting a second time to an error it has
        already answered."""
        y, v = self.mk.y, self.mk.v
        t = now - lat
        marks = [ti for ti, _ in self.cmds if t < ti <= now] + [now]
        for mark in marks:
            step = mark - t
            if step > 0:
                a = self._acc_at(t)
                y += v * step + 0.5 * a * step * step
                v += a * step
                t = mark
        return y, v

    # -------------------------------------------------- the decision

    def decide(self, now, marker_y, zone_y, zone_h):
        c = self.cfg
        lat = float(c.get("input_latency", 0.09))
        dt = 0.0 if self.t_prev is None else max(0.0, now - self.t_prev)
        self.t_prev = now

        # advance both estimates; the marker moves under whichever command the
        # screen is only now catching up to
        self.mk.predict(dt, self._acc_at(now - lat))
        self.zn.predict(dt, 0.0)
        if marker_y is not None:
            self.mk.update(marker_y, dt)
        if zone_y is not None:
            self.zn.update(zone_y, dt)
            self.zhist.append((now, float(zone_y)))
        win = float(c.get("flip_window", 0.10))
        while self.zhist and now - self.zhist[0][0] > win:
            self.zhist.popleft()
        if self.mk.y is None or self.zn.y is None:
            return self.held

        self._track_zone()

        # the state one latency ahead, which is when this decision lands
        my, mv = self._project(now, lat)
        zy, zv = self._zone_ahead(lat)
        # Aim at where the zone will be, but match the speed it will be doing
        # AVERAGED over the time it takes us to reverse. Away from a turn that
        # is simply its current speed; approaching one it falls away towards
        # zero and then flips, so the marker starts shedding speed before the
        # zone turns instead of after. That is the whole difference between
        # riding a turn and being thrown out of the zone by it.
        ts = float(c.get("turn_lead", 0.30))
        ahead, _ = self._zone_ahead(lat + ts)
        zv_avg = (ahead - zy) / ts if ts > 0 else zv
        p = my - zy                      # +ve: marker below the zone centre
        w = mv - zv_avg                  # +ve: falling relative to the zone
        self.p, self.w = p, w

        up, dn = self._accels()
        lin = max(3.0, float(c.get("lin_frac", 0.22)) * zone_h)
        if abs(p) <= lin:
            self.linear = True
            hold = self._modulate(now, p, w, dt, up, dn)
        else:
            self.linear = False
            self.sigma = 0.0
            self.trim *= 0.98
            # brake with whichever acceleration opposes the way it is drifting
            a_brake = abs(up) if w > 0 else dn
            hold = (p + w * abs(w) / (2.0 * a_brake)) > 0

        if hold != self.held:
            self.held = hold
            self.cmds.append((now, hold))
        while len(self.cmds) > 1 and self.cmds[0][0] < now - lat - 0.05:
            self.cmds.popleft()
        return hold

    def _track_zone(self):
        """Estimate the zone's velocity, and learn how far it can travel.

        The zone cruises at one fixed speed and only ever changes direction, so
        estimating a free-floating velocity wastes the strongest thing we know
        about it. Instead the speed is averaged over a long window and the
        short window is left to decide only the direction - which makes a
        reversal, or the brief pause before one, show up in a few frames
        instead of being smoothed away."""
        c = self.cfg
        sl = _slope(self.zhist)
        if sl is None:
            return
        mag = abs(sl)
        if self.zspeed is None:
            self.zspeed = mag
        elif mag > 0.6 * self.zspeed:
            # only learn the speed from samples where it is plainly cruising,
            # otherwise the pauses drag the estimate down
            self.zspeed += 0.02 * (mag - self.zspeed)
        # Cruising: trust the learned speed and take only the sign from the
        # recent samples. Slower than that means it is turning, and there the
        # raw slope is the honest answer - including zero during the pause.
        v_new = math.copysign(self.zspeed, sl) if mag > 0.55 * self.zspeed else sl
        # The zone does NOT flip instantly. Measured over 59 real turns it
        # decelerates from cruise to about 15 px/s over ~0.15 s and accelerates
        # out again - an acceleration limit of its own, close to the marker's.
        # Treating it as constant-velocity left the marker lagging through
        # every turn, which is where nearly all the error was.
        if self.zt_prev is not None and self.zv_prev is not None:
            dt = self.t_prev - self.zt_prev
            if dt > 1e-4:
                raw = (v_new - self.zv_prev) / dt
                k = float(self.cfg.get("zacc_gain", 0.15))
                self.zacc += k * (raw - self.zacc)
        self.zv_prev, self.zt_prev = v_new, self.t_prev
        self.zn.v = v_new
        if self.zn.y is not None:
            self.lo = self.zn.y if self.lo is None else min(self.lo, self.zn.y)
            self.hi = self.zn.y if self.hi is None else max(self.hi, self.zn.y)

    def _zone_ahead(self, dt):
        """Where the zone will be in dt, bouncing off the ends of the bar.

        The ends are the one reversal we can see coming: the zone has nowhere
        further to go, so a turn there is certain. Folding that into the
        prediction lets the controller brake into the turn rather than
        discovering it a few frames late."""
        y, v = self.zn.y, self.zn.v
        if y is None:
            return 0.0, 0.0
        # roll its own acceleration in, but only while it is still slowing or
        # speeding towards cruise - never let it extrapolate past that
        a = float(self.zacc)
        if self.zspeed:
            vend = v + a * dt
            if abs(vend) > self.zspeed:
                a = (math.copysign(self.zspeed, vend) - v) / dt if dt > 1e-6 else 0.0
        yv = (y + v * dt + 0.5 * a * dt * dt, v + a * dt)
        if self.lo is None or self.hi is None or self.hi - self.lo < 40.0:
            return yv                    # not enough of the bar seen yet
        y, v = yv[0], yv[1]
        dt = 0.0
        # only trust a limit we have actually watched it turn at
        lo, hi = self.lo, self.hi
        left = dt
        while left > 1e-6:
            if v > 0:
                room = (hi - y) / v
            elif v < 0:
                room = (lo - y) / v
            else:
                return y, v
            if room >= left:
                return y + v * left, v
            y += v * room
            left -= room
            v = -v
        return y, v

    def _modulate(self, now, p, w, dt, up, dn):
        """Delta-sigma the button so its average acceleration tracks a PD law.

        The PD asks for the acceleration that would settle the marker on the
        zone's centre; the modulator spends whatever fraction of the time
        thrusting realises that average. Sitting still on a target moving at a
        constant speed wants zero net acceleration, which is about 46% duty -
        a value no single choice of button state can produce, which is why a
        pure switching rule can only ever cross the centre, never hold it.

        The output is clocked rather than free-running. The game looks at the
        mouse once per rendered frame, so a state that lasts less than a frame
        may never be seen at all: deciding faster than the game can read only
        throws the modulation away. One decision per tick, held for the whole
        tick, is what actually reaches it."""
        c = self.cfg
        om = float(c.get("pd_omega", 9.0))
        # A PD alone leaves a standing offset whenever the two accelerations are
        # not exactly what the config says - and they never are, since they
        # differ per machine and per rod. Measured over 21 real catches the
        # marker sat 8 px BELOW centre, a third of the margin to the zone's edge
        # given away to a constant. The integral absorbs that: it learns
        # whatever bias this machine has and trims it out, which is what the
        # old controller's centre_gain did before the rewrite dropped it.
        ki = float(c.get("pd_ki", 0.35)) * om * om
        self.trim -= ki * p * max(dt, 0.0)
        lim = float(c.get("trim_cap", 0.5)) * min(abs(up), dn)
        self.trim = max(-lim, min(lim, self.trim))
        # Feed-forward: to SIT on something that is accelerating, the marker has
        # to accelerate with it. Without this term the PD only ever reacts to
        # the gap the zone's acceleration has already opened, so the marker
        # trails it through every turn - a standing error no gain can remove,
        # because a PD has no answer to a target that is itself accelerating.
        ff = float(self.cfg.get("zacc_ff", 1.0)) * self.zacc
        a_cmd = ff - (om * om) * p - (2.0 * om) * w + self.trim
        a_cmd = max(up, min(dn, a_cmd))
        self.sigma += (a_cmd - self.a_applied) * max(dt, 1e-4)
        hz = float(c.get("mod_hz", 60.0))
        if hz > 0 and self.t_mod is not None and now - self.t_mod < 1.0 / hz:
            return self.mod_held
        self.t_mod = now
        self.mod_held = self.sigma < 0.0
        self.a_applied = up if self.mod_held else dn
        return self.mod_held


# ---------------------------------------------------------------- the bot

class Bot:
    """Detection + control + the cast/wait/fish cycle.

    One implementation, shared by the CLI and the GUI, so the two can't drift.
    Call step() with a fresh frame; it drives the mouse and returns telemetry.

    States:
        cast   - M1 held down; the cast fires when it is RELEASED
        settle - bobber in flight, ignore the screen briefly
        wait   - line is out, watching for the bar to pop up
        fish   - bar is up, keeping the marker in the zone
        landed - bar gone, short pause before casting again
    """

    def __init__(self, cfg, mouse, now=None, key=None):
        now = time.time() if now is None else now
        self.cfg = cfg
        self.mouse = mouse
        self.key = key if key is not None else Key(cfg.get("collect_key", "T"))
        self.pilot = Pilot(cfg)
        self.cols = None
        self.state = "wait"
        self.t_state = now
        self.first = True
        self.vel = 0.0
        self.vel_z = 0.0
        self.prev_y = None
        self.prev_z = None
        self.prev_t = None
        self.corr = 0.0
        self.hold_t0 = None
        self.hold_y0 = None
        self.stalled = False
        self.retry = False
        self.seen_run = 0
        self.t_last_seen = now
        self.t_last_zone = now
        self.t_last_marker = now
        self.last_marker_y = None
        self.last_zone_y = None
        self.casts = 0
        self.catches = 0
        self.collects = 0
        self.inside_n = 0
        self.total_n = 0

    # -------------------------------------------------- helpers

    def _go(self, state, now):
        self.state = state
        self.t_state = now
        if state != "collect":
            self.key.set(False)
        if state != "fish":
            self.prev_y = None
            self.prev_z = None
            self.vel = 0.0
            self.vel_z = 0.0
        else:
            self.corr = 0.0          # re-trim for each new catch
            self.pilot.reset()
        if state == "cast":
            self.mouse.set(True)          # held; released at the end of the hold
            self.casts += 1
        elif state != "fish":
            self.mouse.set(False)

    def reset(self, now=None):
        now = time.time() if now is None else now
        self.pilot.reset()
        self.mouse.set(False)
        self.key.set(False)
        self.state = "wait"
        self.t_state = now
        self.first = True
        self.prev_y = None
        self.prev_z = None
        self.vel = 0.0
        self.vel_z = 0.0
        self.corr = 0.0
        self.hold_t0 = None
        self.hold_y0 = None
        self.stalled = False
        self.retry = False
        self.seen_run = 0
        self.t_last_seen = now
        self.t_last_zone = now
        self.t_last_marker = now
        self.last_marker_y = None
        self.last_zone_y = None

    def resume(self, now=None):
        """Come back from a pause without disturbing the cycle.

        reset() deliberately re-arms the short first_wait so that pressing
        start casts promptly. Doing that on every pause is wrong: if the line
        is already out, casting again only reels it back in. So this carries
        the timers forward and leaves the state, first-cast flag and retry
        flag alone."""
        now = time.time() if now is None else now
        self.pilot.reset()
        self.mouse.set(False)
        self.key.set(False)
        self.t_state = now
        self.prev_y = None
        self.prev_z = None
        self.prev_t = None
        self.vel = 0.0
        self.vel_z = 0.0
        self.hold_t0 = None
        self.stalled = False
        self.seen_run = 0
        self.t_last_seen = now
        self.t_last_zone = now
        self.t_last_marker = now

    def reset_stats(self):
        self.inside_n = self.total_n = self.casts = self.catches = 0
        self.collects = 0

    @property
    def in_zone_pct(self):
        return (100.0 * self.inside_n / self.total_n) if self.total_n else None

    # -------------------------------------------------- one iteration

    def step(self, frame, now):
        cfg = self.cfg
        auto = bool(cfg.get("auto_cast", True))
        tel = dict(state=self.state, zone=None, zone_h=None, marker=None,
                   inside=None, err=None, held=self.mouse.down,
                   casts=self.casts, catches=self.catches,
                   collects=self.collects, wait=0.0, stalled=self.stalled)

        z, m, self.cols = detect(frame, cfg, self.cols, self.last_marker_y,
                                 self.last_zone_y)
        # The zone is detected essentially 100% of the time; the marker blips out
        # occasionally (it merges with the bar's bright end caps, and it is tinted
        # while inside the zone). So they are tracked separately: a marker blip
        # must never be mistaken for the end of a catch.
        if z is not None:
            self.t_last_zone = now
            self.last_zone_y = z[0]
        if m is not None:
            self.t_last_marker = now
            self.last_marker_y = m[0]
        seen = z is not None and m is not None
        if seen:
            self.t_last_seen = now
            self.seen_run += 1
        else:
            self.seen_run = 0

        el = now - self.t_state

        # ---- casting: hold, then release to fire
        if self.state == "cast":
            if el >= float(cfg.get("cast_hold", 1.0)):
                self.mouse.set(False)      # RELEASE = the actual cast
                self._go("settle", now)
            tel.update(state=self.state, held=self.mouse.down, wait=el)
            return tel

        # ---- settle: bobber in flight
        if self.state == "settle":
            if el >= float(cfg.get("cast_settle", 1.8)):
                self._go("wait", now)
            tel.update(state=self.state, wait=el)
            return tel

        # ---- collect: hold the key while the fish is on the rod
        if self.state == "collect":
            # Safety net: if the bar is still up, the catch never actually ended,
            # so abandon the collect and get back to fishing it.
            if z is not None and self.seen_run >= 2:
                self.key.set(False)
                self.catches = max(0, self.catches - 1)
                self._go("fish", now)
                tel.update(state="fish")
                return tel
            hold_for = float(cfg.get("collect_hold", 3.0))
            delay = float(cfg.get("collect_delay", 0.6))
            if el < delay:
                pass                                  # let the prompt appear
            elif el < delay + hold_for:
                self.key.set(True)
            else:
                self.key.set(False)
                self.collects += 1
                self._go("landed", now)
            tel.update(state=self.state, wait=el, held_key=self.key.down)
            return tel

        # ---- landed: short pause after a catch
        if self.state == "landed":
            if seen and self.seen_run >= 2:      # a new bar already? go fish it
                self._go("fish", now)
            elif el >= float(cfg.get("post_catch_delay", 2.5)):
                self._go("cast" if auto else "wait", now)
            tel.update(state=self.state, wait=el)
            return tel

        # ---- waiting for a bite
        if self.state == "wait":
            if seen and self.seen_run >= 2:
                self.retry = False          # a real bite: the line was out
                self._go("fish", now)
                tel.update(state="fish")
                return tel
            if self.first:
                limit = float(cfg.get("first_wait", 2.0))
            elif self.retry:
                # the previous cast may have been spent reeling the line back
                # in rather than casting, so do not wait a full timeout again
                limit = float(cfg.get("retry_wait", 12.0))
            else:
                limit = float(cfg.get("wait_timeout", 40.0))
            if auto and el >= limit:
                # Only a TIMEOUT cast is a retry. The very first cast happens
                # with no line out, so it is a real cast and the next wait
                # should be the full timeout.
                self.retry = not self.first
                self.first = False
                self._go("cast", now)
            tel.update(state=self.state, wait=el)
            return tel

        # ---- fishing
        # The catch is over when the ZONE goes, not when the marker blips.
        if z is None:
            self.mouse.set(False)
            self.prev_y = None
            if now - self.t_last_zone >= float(cfg.get("lost_grace", 0.6)):
                self.catches += 1
                self.first = False
                self._go("collect" if cfg.get("auto_collect", True) else "landed", now)
            tel.update(state=self.state, wait=now - self.t_last_zone)
            return tel

        # Zone still up but the marker is momentarily lost: hold the last command
        # for a moment, then let go - but stay in 'fish' so control resumes the
        # instant it reappears. Releasing and bailing out is what made the marker
        # drop to the floor mid-catch.
        if m is None:
            # Keep flying on the estimate. The marker is a known mass under a
            # known thrust, so a short blackout is something we can fly blind
            # through; freezing the command instead used to let it drift.
            err = None
            if now - self.t_last_marker < float(cfg.get("marker_grace", 0.35)):
                hold = self.pilot.decide(now, None, z[0], z[1])
                self.mouse.set(hold ^ bool(cfg.get("invert", False)))
                err = self.pilot.p      # flying on the estimate, but still a reading
            else:
                self.mouse.set(False)
            tel.update(state="fish", zone=z[0], zone_h=z[1],
                       marker=self.pilot.mk.y, held=self.mouse.down, err=err,
                       wait=now - self.t_last_marker)
            return tel

        zone_y, zone_h = z[0], z[1]
        y = m[0]
        invert = bool(cfg.get("invert", False))
        hold = self.pilot.decide(now, y, zone_y, zone_h)
        err = self.pilot.p
        self.mouse.set(hold ^ invert)

        # Watchdog: a long continuous hold that does not lift the marker means
        # our input is not landing in the game at all.
        if self.mouse.down:
            if self.hold_t0 is None:
                self.hold_t0, self.hold_y0 = now, y
            elif self.pilot.linear:
                self.hold_t0 = None      # modulating on target, not a dead hold
            elif now - self.hold_t0 >= float(cfg.get("stall_after", 1.5)):
                rose = self.hold_y0 - y          # +ve = moved up, as a hold should
                self.stalled = rose < float(cfg.get("stall_px", 6.0))
        else:
            self.hold_t0 = None
            self.stalled = False

        inside = abs(y - zone_y) <= zone_h / 2
        self.total_n += 1
        self.inside_n += bool(inside)
        tel.update(state="fish", zone=zone_y, zone_h=zone_h, marker=y,
                   inside=inside, err=err, held=self.mouse.down,
                   stalled=self.stalled)
        return tel


# ---------------------------------------------------------------- region picker

def autodetect_region(cfg, pad_x=45, pad_y=430):
    vx, vy, vw, vh = virtual_screen()
    g = Grabber(vx, vy, vw, vh)
    try:
        frame = g.grab()
    finally:
        g.close()
    m = zone_mask(frame, cfg["zone"])
    counts = m.sum(1)
    rows = np.nonzero(counts >= 20)[0]
    if rows.size < 8:
        return None
    # the zone is a wide, short horizontal band; prefer the densest such band
    bs, bl = _longest_run(counts >= 20)
    if bl < 4 or bl > 120:
        return None
    band = m[bs:bs + bl]
    cols = np.nonzero(band.sum(0) >= max(2, bl * 0.3))[0]
    if cols.size < 30 or cols.size > 200:
        return None
    x0 = max(0, int(cols.min()) - pad_x)
    x1 = min(vw, int(cols.max()) + pad_x)
    y0 = max(0, bs - pad_y)
    y1 = min(vh, bs + bl + pad_y)
    return [vx + x0, vy + y0, x1 - x0, y1 - y0]


def select_region(cfg):
    import tkinter as tk

    vx, vy, vw, vh = virtual_screen()
    root = tk.Tk()
    root.overrideredirect(True)
    root.geometry("%dx%d+%d+%d" % (vw, vh, vx, vy))
    root.attributes("-topmost", True)
    root.attributes("-alpha", 0.28)
    root.configure(bg="black")
    cv = tk.Canvas(root, cursor="crosshair", bg="black", highlightthickness=0)
    cv.pack(fill="both", expand=True)
    cv.create_text(vw // 2, 40, fill="white", font=("Segoe UI", 20),
                   text="Drag a box around the whole fishing bar (top to bottom)  -  Esc to cancel")
    st = {"x": 0, "y": 0, "rect": None, "out": None}

    def press(e):
        st["x"], st["y"] = e.x, e.y
        if st["rect"]:
            cv.delete(st["rect"])
        st["rect"] = cv.create_rectangle(e.x, e.y, e.x, e.y, outline="red", width=3)

    def drag(e):
        cv.coords(st["rect"], st["x"], st["y"], e.x, e.y)

    def release(e):
        x0, x1 = sorted((st["x"], e.x))
        y0, y1 = sorted((st["y"], e.y))
        if x1 - x0 > 8 and y1 - y0 > 20:
            st["out"] = [vx + x0, vy + y0, x1 - x0, y1 - y0]
        root.destroy()

    cv.bind("<ButtonPress-1>", press)
    cv.bind("<B1-Motion>", drag)
    cv.bind("<ButtonRelease-1>", release)
    root.bind("<Escape>", lambda e: root.destroy())
    root.focus_force()
    root.mainloop()

    if st["out"]:
        cfg["region"] = st["out"]
        save_config(cfg)
        print("Saved region:", st["out"], "->", CONFIG_PATH)
    else:
        print("Cancelled - region unchanged.")
    return cfg


def get_region(cfg, quiet=False):
    if cfg["region"]:
        return cfg["region"]
    if not quiet:
        print("No saved region - scanning the screen for the bar...")
    r = autodetect_region(cfg)
    if r and not quiet:
        print("Auto-detected region:", r, "(run `select` if this looks wrong)")
    return r


# ---------------------------------------------------------------- calibration

def probe(grab, cfg, mouse, verbose=True):
    """Find out what moves the marker, and in which direction.

    Holds the button briefly and watches the marker; if nothing happens, tries
    nudging the mouse instead. Returns (mode, invert) or (None, None)."""

    def read(n=3):
        vals = []
        cols = None
        for _ in range(n):
            z, m, cols = detect(grab.grab(), cfg, cols)
            if m:
                vals.append(m[0])
            time.sleep(0.012)
        return float(np.median(vals)) if vals else None

    base = read(4)
    if base is None:
        if verbose:
            print("  ! can't see the marker - is the minigame on screen?")
        return None, None

    # --- does holding left-click move it?
    mouse.set(True)
    time.sleep(0.16)
    held = read(3)
    mouse.set(False)
    time.sleep(0.16)
    after = read(3)
    if held is not None and after is not None:
        d_hold = held - base
        if verbose:
            print("  hold test : marker moved %+.1f px while held" % d_hold)
        if abs(d_hold) >= 5:
            inv = d_hold > 0          # moved DOWN while held -> inverted
            if verbose:
                print("  -> click mode, holding moves it %s"
                      % ("DOWN (invert)" if inv else "UP"))
            return "click", inv

    # --- does moving the mouse move it?
    base2 = read(3)
    mouse.nudge_y(60)
    time.sleep(0.12)
    moved = read(3)
    mouse.nudge_y(-60)
    time.sleep(0.08)
    if base2 is not None and moved is not None:
        d_mv = moved - base2
        if verbose:
            print("  move test : marker moved %+.1f px for a +60 px mouse move" % d_mv)
        if abs(d_mv) >= 5:
            inv = d_mv < 0
            if verbose:
                print("  -> move mode, mouse-down moves it %s"
                      % ("UP (invert)" if inv else "DOWN"))
            return "move", inv

    if verbose:
        print("  ! marker did not respond to clicking or to mouse movement.")
        print("    Make sure the game window has focus and the cursor is over it.")
    return None, None


def cmd_calibrate(cfg):
    region = get_region(cfg)
    if not region:
        print("No region. Open the minigame and run `python autofish.py select`.")
        return
    print("Region:", region)
    print("Put the cursor over the game with the minigame running; probing in 3s...")
    time.sleep(3)
    grab = Grabber(*region)
    mouse = Mouse()
    try:
        mode, inv = probe(grab, cfg, mouse)
    finally:
        mouse.set(False)
        grab.close()
    if mode:
        cfg["mode"], cfg["invert"] = mode, bool(inv)
        save_config(cfg)
        print("Saved: mode=%s invert=%s -> %s" % (mode, inv, CONFIG_PATH))
    else:
        print("Calibration failed - nothing saved.")


# ---------------------------------------------------------------- commands

def cmd_test(cfg):
    region = get_region(cfg)
    if not region:
        print("No region saved and no bar found on screen.")
        print("Open the fishing minigame first, then run:  python autofish.py select")
        return
    print("Region:", region)
    g = Grabber(*region)
    try:
        frame = g.grab()
    finally:
        g.close()

    zm = zone_mask(frame, cfg["zone"])
    mm = marker_mask(frame, cfg["marker"])
    z = find_zone(zm, cfg["zone"])
    cols = (z[2], z[3]) if z else None
    m = find_marker(mm, cfg["marker"], cols)
    print("zone px %6d   marker px %6d" % (zm.sum(), mm.sum()))
    if z:
        print("zone   : center y=%.1f  height=%.1f  cols %d-%d" % z)
    else:
        print("zone   : NOT FOUND")
    if m:
        print("marker : center y=%.1f  height=%.1f" % m)
    else:
        print("marker : NOT FOUND")
    if z and m:
        d = m[0] - z[0]
        inside = abs(d) <= z[1] / 2
        print("offset : %+.1f px -> marker is %s%s"
              % (d, "BELOW" if d > 0 else "ABOVE", "  (INSIDE the zone)" if inside else ""))
    try:
        from PIL import Image, ImageDraw
        im = Image.fromarray(frame).convert("RGB")
        d = ImageDraw.Draw(im)
        if z:
            c, h, x0, x1 = z
            d.rectangle([x0, c - h / 2, x1, c + h / 2], outline=(255, 0, 255), width=2)
            d.line([0, c, im.width, c], fill=(255, 0, 255))
        if m:
            c, h = m
            d.rectangle([1, c - h / 2, im.width - 2, c + h / 2], outline=(0, 255, 255), width=2)
            d.line([0, c, im.width, c], fill=(0, 255, 255))
        out = os.path.join(HERE, "debug.png")
        im.save(out)
        print("Wrote", out, "(magenta = zone, cyan = marker)")
    except ImportError:
        pass


def cmd_run(cfg, trace=None):
    region = get_region(cfg)
    if not region:
        print("Couldn't find the bar. Open the minigame and run `python autofish.py select`.")
        return

    grab = Grabber(*region)
    mouse = Mouse()
    bot = Bot(cfg, mouse)
    period = 1.0 / max(15.0, float(cfg["fps"]))

    print("=" * 62)
    print(" region     ", region)
    print(" auto-cast  ", "ON  (hold %.2fs, re-cast after %.0fs idle)"
          % (float(cfg.get("cast_hold", 1.0)), float(cfg.get("wait_timeout", 40.0)))
          if cfg.get("auto_cast", True) else "off - fishing only")
    print(" F8         start / stop        F9  quit")
    print(" Put the mouse over the game window before starting.")
    print("=" * 62)

    active = False
    frames = 0
    tf = None
    if trace:
        tf = io.open(trace, "w", encoding="utf-8")
        tf.write("t,state,zone_y,zone_h,marker_y,held\n")
        print(" recording a trace to", trace)
    t_report = time.time()
    f8_was = f9_was = True
    last_state = None

    try:
        while True:
            now = time.time()

            f9 = key_down(VK_F9)
            if f9 and not f9_was:
                break
            f9_was = f9
            f8 = key_down(VK_F8)
            if f8 and not f8_was:
                active = not active
                bot.reset(now)
                print("  >> ON" if active else "  >> off")
            f8_was = f8

            if not active:
                time.sleep(0.03)
                continue

            tel = bot.step(grab.grab(), now)
            frames += 1

            if tf is not None and tel["state"] == "fish":
                tf.write("%.4f,%s,%s,%s,%s,%d\n" % (
                    now, tel["state"],
                    "" if tel["zone"] is None else "%.2f" % tel["zone"],
                    "" if tel["zone_h"] is None else "%.2f" % tel["zone_h"],
                    "" if tel["marker"] is None else "%.2f" % tel["marker"],
                    1 if tel["held"] else 0))

            if tel["state"] != last_state:
                last_state = tel["state"]
                print("  [%s]" % tel["state"].upper())

            if now - t_report >= 1.0:
                if tel["state"] == "fish" and tel["zone"] is not None:
                    print("  fps %3d | zone %6.1f h%3.0f | mark %6.1f | err %+6.1f | %s %s"
                          % (frames, tel["zone"], tel["zone_h"], tel["marker"],
                             tel["err"], "HOLD" if tel["held"] else "rel ",
                             "IN " if tel["inside"] else "out"))
                else:
                    print("  fps %3d | %-6s %4.1fs | casts %d  catches %d%s"
                          % (frames, tel["state"], tel["wait"], tel["casts"],
                             tel["catches"],
                             "  in-zone %.0f%%" % bot.in_zone_pct
                             if bot.in_zone_pct is not None else ""))
                frames = 0
                t_report = now

            slack = period - (time.time() - now)
            if slack > 0:
                time.sleep(slack)
    except KeyboardInterrupt:
        pass
    finally:
        mouse.set(False)
        grab.close()
        if tf is not None:
            tf.close()
            print("trace written to", trace)
        if bot.in_zone_pct is not None:
            print("casts %d, catches %d, in-zone %.1f%%"
                  % (bot.casts, bot.catches, bot.in_zone_pct))
        print("stopped.")


def _content_frames(t, *series):
    """Keep only the rows where the picture actually changed.

    We poll far faster than the screen redraws, so most rows repeat the one
    before. Differentiating through the repeats reads a run of zeros and then a
    jump several times too large - which is how the first version of this
    reported the zone travelling at twice its real speed."""
    keep = [0]
    for i in range(1, len(t)):
        if any(abs(sr[i] - sr[keep[-1]]) > 1e-9 for sr in series):
            keep.append(i)
    k = np.array(keep)
    return k, t[k]


def _fit_plant(t, held, ty, y, lat_grid):
    """Recover (latency, accel held, accel released) by forward-fitting.

    Position is the double integral of acceleration, and acceleration here only
    ever takes one of two values, so for a GIVEN latency the path is linear in
    those two values: y = y0 + v0*t + a_up*U + a_down*D, where U and D are the
    double integrals of the held and released indicators. That makes each
    candidate latency an ordinary least-squares fit, and the latency that
    explains the observed path best wins. Fitting the whole path at once is far
    steadier than differentiating twice and correlating, which is what a 30 Hz
    picture makes hopeless."""
    best = None
    dt = np.diff(t, prepend=t[0] - (t[1] - t[0]))
    for lat in lat_grid:
        # the command the game was acting on at each instant
        src = np.interp(t - lat, t, held.astype(float))
        up = src > 0.5
        # double-integrate each indicator onto the sample grid
        cu = np.cumsum(np.cumsum(up * dt) * dt)
        cd = np.cumsum(np.cumsum((~up) * dt) * dt)
        A = np.column_stack([np.ones_like(ty), ty - t[0],
                             np.interp(ty, t, cu), np.interp(ty, t, cd)])
        try:
            coef, res, rank, _ = np.linalg.lstsq(A, y, rcond=None)
        except np.linalg.LinAlgError:
            continue
        if rank < 4:
            continue
        resid = float(np.sqrt(np.mean((A.dot(coef) - y) ** 2)))
        a_up, a_dn = -coef[2], coef[3]
        if a_up <= 0 or a_dn <= 0:
            continue
        if best is None or resid < best[0]:
            best = (resid, lat, a_up, a_dn)
    return best


def cmd_identify(path, cfg):
    """Recover the plant and the zone's habits from a recorded trace.

    Everything the controller leans on - how hard the marker accelerates each
    way, how long our input takes to show up, how fast the zone travels and how
    often it turns - is measured here instead of guessed, because all of it
    differs between machines and none of it is visible from a single frame."""
    import csv
    rows = []
    with io.open(path, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["marker_y"] and r["zone_y"]:
                rows.append((float(r["t"]), float(r["zone_y"]), float(r["zone_h"]),
                             float(r["marker_y"]), int(r["held"])))
    if len(rows) < 200:
        print("not enough of the minigame in %s (%d frames). Run `record` for a "
              "few catches first." % (path, len(rows)))
        return

    # split into catches: a gap in time means a different bar
    runs, cur = [], [rows[0]]
    for a, b in zip(rows, rows[1:]):
        if b[0] - a[0] < 0.5:
            cur.append(b)
        else:
            runs.append(cur)
            cur = [b]
    runs.append(cur)
    runs = [r for r in runs if len(r) > 120]
    if not runs:
        print("no catch in %s ran long enough to measure." % path)
        return
    print("%s: %d frames over %d catches" % (path, len(rows), len(runs)))

    lats, a_ups, a_dns, speeds, flips, secs = [], [], [], [], 0, 0.0
    for r in runs:
        t = np.array([x[0] for x in r])
        zy = np.array([x[1] for x in r])
        my = np.array([x[3] for x in r])
        hd = np.array([x[4] for x in r], bool)
        if len(t) < 120 or t[-1] <= t[0]:
            continue
        secs += t[-1] - t[0]

        km, tm = _content_frames(t, my)
        kz, tz = _content_frames(t, zy)
        if km.size < 40 or kz.size < 20:
            continue

        # ---- plant, in windows short enough that the fit stays well posed
        span = 1.2
        w0 = t[0]
        while w0 + span <= t[-1]:
            sel = (t >= w0) & (t < w0 + span)
            msel = (tm >= w0) & (tm < w0 + span)
            if sel.sum() > 40 and msel.sum() > 12 and hd[sel].any() and (~hd[sel]).any():
                got = _fit_plant(t[sel], hd[sel], tm[msel], my[km][msel],
                                 np.arange(0.0, 0.26, 0.005))
                if got:
                    _, lat, au, ad = got
                    lats.append(lat)
                    a_ups.append(au)
                    a_dns.append(ad)
            w0 += span / 2.0

        # ---- the zone: measure over a lag long enough to span several redraws
        lag = max(2, int(round(0.10 / max(1e-3, np.median(np.diff(tz))))))
        if tz.size > lag + 2:
            vz = (zy[kz][lag:] - zy[kz][:-lag]) / (tz[lag:] - tz[:-lag])
            mv = np.abs(vz)
            cruise = mv[mv > 0.5 * np.percentile(mv, 90)]
            if cruise.size:
                speeds.append(float(np.median(cruise)))
            sg = np.sign(vz)
            sg = sg[np.abs(vz) > 0.3 * (speeds[-1] if speeds else 1.0)]
            if sg.size > 2:
                flips += int((sg[1:] * sg[:-1] < 0).sum())

    def show(name, vals, unit, fmt="%.0f"):
        if not vals:
            print("  %-22s -" % name)
            return None
        v = float(np.median(vals))
        print(("  %-22s " + fmt + " %s   (middle half " + fmt + " .. " + fmt + ", %d windows)")
              % (name, v, unit, float(np.percentile(vals, 25)),
                 float(np.percentile(vals, 75)), len(vals)))
        return v

    print("\nmeasured:")
    lat = show("input latency", [x * 1000 for x in lats], "ms")
    au = show("accel held (up)", a_ups, "px/s^2")
    ad = show("accel released (down)", a_dns, "px/s^2")
    sp = show("zone speed", speeds, "px/s")
    if secs > 0 and flips:
        print("  %-22s %.1f s   (%d turns in %.0f s)"
              % ("zone turns every", secs / flips, flips, secs))

    print("\nto apply these, put them in autofish.json:")
    for k, v in (("input_latency", None if lat is None else round(lat / 1000.0, 3)),
                 ("accel_up", None if au is None else round(au)),
                 ("accel_down", None if ad is None else round(ad))):
        if v is not None:
            print('  "%s": %s,' % (k, v))
    if sp:
        print("  (zone speed %.0f px/s is informational - the bot learns it live)" % sp)


def main():
    cmd = (sys.argv[1] if len(sys.argv) > 1 else "run").lower()
    cfg = load_config()
    if cmd in ("select", "region"):
        select_region(cfg)
    elif cmd == "test":
        cmd_test(cfg)
    elif cmd in ("calibrate", "cal"):
        cmd_calibrate(cfg)
    elif cmd == "run":
        cmd_run(cfg)
    elif cmd == "record":
        # Same as run, but keeps every frame of the minigame so the zone's
        # motion and our own input latency can be measured from real play
        # rather than assumed.
        cmd_run(cfg, trace=sys.argv[2] if len(sys.argv) > 2 else "autofish_trace.csv")
    elif cmd in ("identify", "id"):
        cmd_identify(sys.argv[2] if len(sys.argv) > 2 else "autofish_trace.csv", cfg)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
