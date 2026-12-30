"""
autofish_gui.py - simple window for autofish.py.

    python autofish_gui.py

Pick the bar once, hit Start, then leave the window alone and play. F8 works
globally, so you can start and stop while the game has focus.

The preview on the right is live: the band is the target zone (yellow when the
marker is outside it, green when inside) and the white block is the marker, so
you can confirm it is tracking without alt-tabbing.
"""

import threading
import time
import tkinter as tk
from tkinter import ttk

import numpy as np

import autofish as af

BG = "#1b1e26"
FG = "#e6e8ef"
DIM = "#8b90a0"
OK = "#57d08a"
WARN = "#e0b341"
BAD = "#e8636c"
ACC = "#5aa9e6"
APP_TITLE = "AutoFish"

STATE_TEXT = {
    "off": "idle",
    "unfocused": "paused - AutoFish has focus, click into the game",
    "cast": "casting - holding M1",
    "settle": "bobber in flight",
    "wait": "waiting for a bite",
    "fish": "fishing",
    "collect": "collecting - holding T",
    "landed": "pausing",
}


class Engine(threading.Thread):
    """Runs the grab/detect/click loop off the UI thread."""

    def __init__(self, cfg):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.active = False
        self.alive = True
        self.region = None
        self._new_region = None
        self.mouse = af.Mouse()
        self.lock = threading.Lock()
        self.state = dict(zone=None, zone_h=None, marker=None, inside=None,
                          fps=0, err=None, held=False, msg="idle", seen=False,
                          state="off", wait=0.0, casts=0, catches=0, collects=0,
                          stalled=False, fg="")
        self.bot = None
        self.errors = 0
        self.last_error = None
        self.prev_state = None
        self.was_stalled = False
        self.was_unfocused = False
        self.log = af.SessionLog(enabled=bool(cfg.get("log", True)))
        self.crashed = False

    def set_region(self, r):
        with self.lock:
            self._new_region = list(r) if r else None

    def stop_now(self):
        self.active = False
        self.mouse.set(False)

    def reset_stats(self):
        if self.bot:
            self.bot.reset_stats()

    def run(self):
        grab = None
        bot = af.Bot(self.cfg, self.mouse)
        self.bot = bot
        frames = 0
        t_rep = time.time()
        f8_was = f9_was = True

        while self.alive:
            now = time.time()

            # global hotkeys, so they work while the game has focus
            f8 = af.key_down(af.VK_F8)
            if f8 and not f8_was:
                self.active = not self.active
                bot.reset(now)
            f8_was = f8
            f9 = af.key_down(af.VK_F9)
            if f9 and not f9_was and self.active:
                self.active = False
                bot.reset(now)
            f9_was = f9

            with self.lock:
                if self._new_region is not None or (self.region and grab is None):
                    if self._new_region is not None:
                        self.region = self._new_region
                        self._new_region = None
                    if grab:
                        grab.close()
                    grab = af.Grabber(*self.region) if self.region else None
                    bot.reset(now)

            if not self.active or grab is None:
                if bot.mouse.down:
                    bot.reset(now)
                self._put(msg="idle" if grab else "no region", fps=0, state="off")
                time.sleep(0.04)
                continue

            # Our clicks go to whatever window is in front. If that is this
            # app (after pressing a button or re-selecting the bar), they would
            # land in our own UI, so pause instead of flailing.
            if af.foreground_window_title() == APP_TITLE:
                bot.mouse.set(False)
                bot.key.set(False)
                if not self.was_unfocused:
                    self.log.write("paused", "AutoFish has focus - clicks would "
                                             "not reach the game")
                self.was_unfocused = True
                self._put(msg=STATE_TEXT["unfocused"], state="unfocused", fps=0)
                time.sleep(0.05)
                continue
            if self.was_unfocused:
                self.was_unfocused = False
                # resume(), not reset(): reset re-arms the short first-cast
                # timer, which would cast again and reel a line that is
                # already out back in.
                bot.resume(now)
                self.log.write("resumed", "game has focus again")

            try:
                tel = bot.step(grab.grab(), now)
                self.errors = 0
            except Exception as exc:
                # Never leave a button or key held because of a transient failure.
                bot.reset(now)
                self.errors += 1
                self.last_error = "%s: %s" % (type(exc).__name__, exc)
                self.log.write("ERROR", "%s (consecutive=%d)" % (self.last_error, self.errors))
                if self.errors >= 50:
                    self.log.write("STOP", "too many consecutive errors - stopping")
                    self.active = False
                    self.errors = 0
                self._put(msg="error: %s" % self.last_error, state="error")
                time.sleep(0.25)
                continue

            if tel.get("stalled") and not self.was_stalled:
                self.log.write("STALL", "holding but the marker is not moving - "
                               "clicks are going to: %r" % af.foreground_window_title())
            self.was_stalled = bool(tel.get("stalled"))

            if tel["state"] != self.prev_state:
                st, prev = tel["state"], self.prev_state
                if st == "cast":
                    self.log.write("cast", "#%d" % tel["casts"])
                elif st == "fish":
                    self.log.write("bite", "#%d" % (tel["catches"] + 1))
                elif st == "collect":
                    pct = bot.in_zone_pct
                    self.log.write("caught", "#%d  in-zone %s"
                                   % (tel["catches"],
                                      "%.0f%%" % pct if pct is not None else "n/a"))
                elif st == "landed" and prev == "collect":
                    self.log.write("collect", "#%d  (held %s for %.1fs)"
                                   % (tel.get("collects", 0),
                                      self.cfg.get("collect_key", "T"),
                                      float(self.cfg.get("collect_hold", 3.0))))
                self.prev_state = st

            frames += 1
            if now - t_rep >= 0.5:
                self._put(fps=int(frames / (now - t_rep)))
                frames = 0
                t_rep = now

            self._put(zone=tel["zone"], zone_h=tel["zone_h"], marker=tel["marker"],
                      inside=tel["inside"], err=tel["err"], held=tel["held"],
                      seen=tel["state"] == "fish" and tel["zone"] is not None,
                      state=tel["state"], wait=tel["wait"],
                      casts=tel["casts"], catches=tel["catches"],
                      collects=tel.get("collects", 0),
                      stalled=tel.get("stalled", False),
                      fg=af.foreground_window_title() if tel.get("stalled") else "",
                      msg=STATE_TEXT.get(tel["state"], tel["state"]))

            slack = 1.0 / max(15.0, float(self.cfg.get("fps", 120))) - (time.time() - now)
            if slack > 0:
                time.sleep(slack)

        self.mouse.set(False)
        try:
            bot.key.set(False)
        except Exception:
            pass
        if grab:
            grab.close()

    def _put(self, **kw):
        with self.lock:
            self.state.update(kw)

    def snapshot(self):
        with self.lock:
            s = dict(self.state)
        s["pct"] = self.bot.in_zone_pct if self.bot else None
        return s


class App:
    def __init__(self, root):
        self.root = root
        self.cfg = af.load_config()
        root.title(APP_TITLE)
        root.configure(bg=BG)
        root.resizable(False, False)

        # Sit above the game, so the live strip and the counters stay readable
        # while fishing. Windows drops the flag in a few situations - another
        # window going fullscreen, or our own withdraw/deiconify around picking
        # the region - so it is re-applied whenever the window is mapped again.
        # Deliberately NOT on a timer: re-asserting it while minimised is what
        # drags a window back out of the taskbar, and minimised should mean
        # minimised.
        self.on_top = bool(self.cfg.get("always_on_top", True))
        self._apply_on_top()
        root.bind("<Map>", self._on_map)

        try:
            dpi = af.user32.GetDpiForSystem()
            root.tk.call("tk", "scaling", max(1.0, dpi / 72.0))
        except Exception:
            pass

        outer = tk.Frame(root, bg=BG, padx=14, pady=12)
        outer.pack()
        left = tk.Frame(outer, bg=BG)
        left.grid(row=0, column=0, sticky="n")
        tk.Frame(outer, bg=BG, width=14).grid(row=0, column=1)
        right = tk.Frame(outer, bg=BG)
        right.grid(row=0, column=2, sticky="n")

        # ---- region
        self.region_lbl = tk.Label(left, text="", bg=BG, fg=DIM,
                                   font=("Consolas", 9), anchor="w")
        self.region_lbl.pack(fill="x")
        row = tk.Frame(left, bg=BG)
        row.pack(fill="x", pady=(4, 10))
        self._btn(row, "Select bar", self.on_select).pack(side="left")
        self._btn(row, "Test", self.on_test).pack(side="left", padx=(6, 0))

        # ---- status
        card = tk.Frame(left, bg="#232733", padx=12, pady=10)
        card.pack(fill="x")
        self.dot = tk.Label(card, text="● STOPPED", bg="#232733", fg=BAD,
                            font=("Segoe UI", 11, "bold"), anchor="w")
        self.dot.pack(fill="x")
        self.msg = tk.Label(card, text="pick the bar to begin", bg="#232733",
                            fg=DIM, font=("Segoe UI", 9), anchor="w")
        self.msg.pack(fill="x", pady=(1, 6))
        self.stats = tk.Label(card, text="", bg="#232733", fg=FG,
                              font=("Consolas", 9), justify="left", anchor="w")
        self.stats.pack(fill="x")

        # ---- start/stop
        self.go = tk.Button(left, text="START   (F8)", command=self.on_toggle,
                            bg=OK, fg="#10131a", font=("Segoe UI", 11, "bold"),
                            relief="flat", padx=10, pady=7, cursor="hand2",
                            activebackground="#7fe0a8")
        self.go.pack(fill="x", pady=(10, 10))

        # ---- settings
        st = tk.Frame(left, bg=BG)
        st.pack(fill="x")
        self.lat = self._field(st, 0, "Latency", self.cfg.get("input_latency", 0.09),
                               "seconds; measure it with `identify`")
        self.omega = self._field(st, 1, "Tightness", self.cfg.get("pd_omega", 9.0),
                                 "how hard it corrects; 6-12")
        self.cast = tk.BooleanVar(value=bool(self.cfg.get("auto_cast", True)))
        cb2 = tk.Checkbutton(left, text="Auto-cast (full cycle)", variable=self.cast,
                             command=self.on_settings, bg=BG, fg=FG, selectcolor="#232733",
                             activebackground=BG, activeforeground=FG,
                             font=("Segoe UI", 9, "bold"), anchor="w", relief="flat",
                             highlightthickness=0)
        cb2.pack(fill="x", pady=(8, 0))

        st2 = tk.Frame(left, bg=BG)
        st2.pack(fill="x")
        self.hold = self._field(st2, 0, "  Cast hold", self.cfg.get("cast_hold", 1.0),
                                "seconds to hold M1")
        self.wtimeout = self._field(st2, 1, "  Re-cast after", self.cfg.get("wait_timeout", 40.0),
                                    "seconds with no bite")

        self.collect = tk.BooleanVar(value=bool(self.cfg.get("auto_collect", True)))
        cb3 = tk.Checkbutton(left, text="Auto-collect (hold key after a catch)",
                             variable=self.collect, command=self.on_settings, bg=BG, fg=FG,
                             selectcolor="#232733", activebackground=BG, activeforeground=FG,
                             font=("Segoe UI", 9, "bold"), anchor="w", relief="flat",
                             highlightthickness=0)
        cb3.pack(fill="x", pady=(8, 0))
        st3 = tk.Frame(left, bg=BG)
        st3.pack(fill="x")
        self.ckey = self._field(st3, 0, "  Collect key", self.cfg.get("collect_key", "T"),
                                "key to hold")
        self.chold = self._field(st3, 1, "  Hold for", self.cfg.get("collect_hold", 3.0),
                                 "seconds")

        self.inv = tk.BooleanVar(value=bool(self.cfg.get("invert", False)))
        cb = tk.Checkbutton(left, text="Invert (hold moves it DOWN)", variable=self.inv,
                            command=self.on_settings, bg=BG, fg=DIM, selectcolor="#232733",
                            activebackground=BG, activeforeground=FG, font=("Segoe UI", 9),
                            anchor="w", relief="flat", highlightthickness=0)
        cb.pack(fill="x", pady=(6, 0))

        # ---- live preview
        tk.Label(right, text="live", bg=BG, fg=DIM, font=("Segoe UI", 9)).pack()
        self.cv = tk.Canvas(right, width=86, height=300, bg="#11141b",
                            highlightthickness=1, highlightbackground="#2c3140")
        self.cv.pack()
        self.pct_lbl = tk.Label(right, text="--", bg=BG, fg=DIM,
                                font=("Segoe UI", 9))
        self.pct_lbl.pack(pady=(4, 0))

        self.flash = None
        self._last_ui_error = None

        self.engine = Engine(self.cfg)
        self.engine.set_region(self.cfg.get("region"))
        self.engine.start()

        self.refresh_region()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.tick()

    # ---------------------------------------------------------------- helpers

    def _btn(self, parent, text, cmd):
        return tk.Button(parent, text=text, command=cmd, bg="#2c3140", fg=FG,
                         font=("Segoe UI", 9), relief="flat", padx=10, pady=4,
                         cursor="hand2", activebackground="#3a4053",
                         activeforeground=FG)

    def _field(self, parent, r, label, val, hint):
        tk.Label(parent, text=label, bg=BG, fg=DIM, font=("Segoe UI", 9),
                 anchor="w").grid(row=r, column=0, sticky="w", pady=2)
        e = tk.Entry(parent, width=8, bg="#232733", fg=FG, insertbackground=FG,
                     relief="flat", font=("Consolas", 9), justify="right")
        e.insert(0, str(val))
        e.grid(row=r, column=1, sticky="e", padx=(8, 0))
        e.bind("<FocusOut>", lambda ev: self.on_settings())
        e.bind("<Return>", lambda ev: self.on_settings())
        tk.Label(parent, text=hint, bg=BG, fg="#5d6272", font=("Segoe UI", 8),
                 anchor="w").grid(row=r, column=2, sticky="w", padx=(8, 0))
        return e

    def refresh_region(self):
        r = self.cfg.get("region")
        if r:
            self.region_lbl.config(text="region  %d,%d  %d x %d" % tuple(r), fg=DIM)
        else:
            self.region_lbl.config(text="region  not set", fg=WARN)

    # ---------------------------------------------------------------- actions

    def on_settings(self):
        def num(entry, default, cast=float):
            try:
                return cast(entry.get().strip())
            except Exception:
                return default
        self.cfg["input_latency"] = max(0.0, min(0.4, num(self.lat, 0.09)))
        self.cfg["pd_omega"] = max(2.0, min(30.0, num(self.omega, 9.0)))
        self.cfg["auto_cast"] = bool(self.cast.get())
        self.cfg["cast_hold"] = max(0.05, num(self.hold, 1.0))
        self.cfg["wait_timeout"] = max(3.0, num(self.wtimeout, 40.0))
        self.cfg["auto_collect"] = bool(self.collect.get())
        k = self.ckey.get().strip().upper()[:1] or "T"
        self.cfg["collect_key"] = k
        self.cfg["collect_hold"] = max(0.1, num(self.chold, 3.0))
        if self.engine.bot:
            self.engine.bot.key.set_key(k)
        self.cfg["invert"] = bool(self.inv.get())
        af.save_config(self.cfg)

    def on_select(self):
        """Selecting steals focus from the game, so the bot is left stopped:
        resuming here would send every click into this window instead."""
        was_running = self.engine.active
        self.engine.stop_now()
        self.root.withdraw()
        self.root.update()
        time.sleep(0.15)
        r = select_overlay(self.root)
        self.root.deiconify()
        self._apply_on_top()
        if r:
            self.cfg["region"] = r
            af.save_config(self.cfg)
            self.engine.set_region(r)
            self.engine.reset_stats()
            self.refresh_region()
            if was_running:
                self.set_flash("region saved - STOPPED. Click into the game, "
                               "then press F8", WARN, 12.0)
            else:
                self.set_flash("region saved - press Test, then Start", OK)

    def on_test(self):
        r = self.cfg.get("region")
        if not r:
            self.set_flash("pick the bar first", WARN)
            return
        g = af.Grabber(*r)
        try:
            frame = g.grab()
        finally:
            g.close()
        z, m, _ = af.detect(frame, self.cfg, None)
        if z and m:
            d = m[0] - z[0]
            self.set_flash("found both - marker %s zone by %.0f px"
                           % ("below" if d > 0 else "above", abs(d)), OK)
        elif z:
            self.set_flash("zone found, marker NOT found", WARN)
        elif m:
            self.set_flash("marker found, zone NOT found (catch running?)", WARN)
        else:
            self.set_flash("nothing found - is the minigame on screen?", BAD)

    def set_flash(self, text, color, secs=5.0):
        self.flash = (text, color, time.time() + secs)

    def on_toggle(self):
        if not self.cfg.get("region"):
            self.set_flash("pick the bar first", WARN)
            return
        self.engine.active = not self.engine.active
        if not self.engine.active:
            self.engine.stop_now()
            self.engine.log.write("session", "stopped - cast %d  bite %d  got %d  in-zone %s"
                                  % (self.engine.bot.casts, self.engine.bot.catches,
                                     self.engine.bot.collects,
                                     "%.0f%%" % self.engine.bot.in_zone_pct
                                     if self.engine.bot.in_zone_pct is not None else "n/a"))
        else:
            self.engine.reset_stats()
            self.engine.log.t0 = time.time()
            self.engine.log.write("session", "started  region=%s" % (self.cfg.get("region"),))

    def _apply_on_top(self):
        try:
            self.root.attributes("-topmost", self.on_top)
        except Exception:
            pass          # not every window manager honours it; harmless if not

    def _on_map(self, event):
        """Re-apply on restore. <Map> also fires for child widgets, and once
        while the window is still iconic, so both are filtered out."""
        if event.widget is not self.root:
            return
        try:
            if self.root.state() == "iconic":
                return
        except Exception:
            pass
        self._apply_on_top()

    def on_close(self):
        self.engine.alive = False
        self.engine.stop_now()
        time.sleep(0.08)
        self.root.destroy()

    # ---------------------------------------------------------------- ui loop

    def tick(self):
        """Repaint, and above all keep the repaint loop alive.

        Tk does not reschedule an after() callback that raised, so a single bad
        frame used to stop the UI permanently: the strip froze, the counters
        stopped, and the button stayed on STOP while the engine carried on
        fishing behind it. The engine runs on its own thread and was never
        actually affected - only the window looked dead. Nothing painted here
        is worth losing that loop over."""
        delay = 60
        try:
            delay = self._tick()
        except Exception as exc:
            err = "%s: %s" % (type(exc).__name__, exc)
            if err != self._last_ui_error:
                self._last_ui_error = err
                try:
                    self.engine.log.write("UI", "repaint failed: %s" % err)
                except Exception:
                    pass
            try:
                self.msg.config(text="display error (the bot is still running)",
                                fg=WARN)
            except Exception:
                pass
            delay = 250
        self.root.after(delay, self.tick)

    def _tick(self):
        s = self.engine.snapshot()
        on = self.engine.active
        self.go.config(text="STOP   (F8)" if on else "START   (F8)",
                       bg=BAD if on else OK,
                       activebackground="#f08790" if on else "#7fe0a8")
        if not self.engine.is_alive():
            self.dot.config(text="● ENGINE STOPPED", fg=BAD)
            self.msg.config(text="the worker thread exited - restart the app", fg=BAD)
            return 500
        if on:
            hrs = self.engine.log.elapsed() / 3600.0
            self.dot.config(text="● RUNNING   %s" % (
                "%.0fm" % (hrs * 60) if hrs < 1 else "%.1fh" % hrs), fg=OK)
        else:
            self.dot.config(text="● STOPPED", fg=BAD)
        if s.get("stalled"):
            fg = s.get("fg") or "another window"
            self.msg.config(text="input not reaching the game - focus is on %s"
                                 % (fg[:34] or "another window"), fg=BAD)
            self.dot.config(text="● NOT RESPONDING", fg=BAD)
            self.stats.config(text="Click back into the game window.\n"
                                   "The bot is holding the mouse but\n"
                                   "the marker is not moving, so the\n"
                                   "clicks are going elsewhere.")
            self.draw(s)
            return 120

        if self.flash and time.time() < self.flash[2]:
            self.msg.config(text=self.flash[0], fg=self.flash[1])
        else:
            self.flash = None
            if not on:
                self.msg.config(
                    text="idle" if self.cfg.get("region") else "pick the bar to begin",
                    fg=DIM)
            elif s.get("state") == "unfocused":
                self.msg.config(text=s["msg"], fg=WARN)
            elif s["msg"] == "fishing":
                self.msg.config(text="fishing", fg=OK)
            else:
                self.msg.config(text=s["msg"],
                                fg=WARN if s["msg"] == "waiting for a catch" else DIM)

        counters = "cast %-3d  bite %-3d  got %-3d" % (
            s.get("casts", 0), s.get("catches", 0), s.get("collects", 0))

        def num(v, fmt="%6.1f"):
            # The marker blinks out from time to time while the zone stays up -
            # it merges with the bar's bright cap, and the zone's border cuts
            # across it. Those frames are still a live reading, just an
            # incomplete one, so they print a dash rather than stopping the UI.
            return (fmt % v) if isinstance(v, (int, float)) else "%6s" % "--"

        if s["seen"] and s["zone"] is not None:
            self.stats.config(text="zone   %s\nmarker %s\nerror  %s\nfps %3d  %s\n%s"
                                   % (num(s["zone"]), num(s["marker"]),
                                      num(s["err"], "%+6.1f"), s.get("fps", 0),
                                      "HOLD" if s["held"] else "rel", counters))
        else:
            self.stats.config(text="zone     --\nmarker   --\nerror    --\nfps %3d  %4.1fs\n%s"
                                   % (s["fps"], s.get("wait", 0.0), counters))

        pct = s["pct"]
        self.pct_lbl.config(text="--" if pct is None else "in zone %.0f%%" % pct,
                            fg=DIM if pct is None else (OK if pct >= 80 else WARN))
        self.draw(s)
        return 60

    def draw(self, s):
        cv = self.cv
        cv.delete("all")
        W, H = 86, 300
        r = self.cfg.get("region")
        cv.create_rectangle(26, 8, 60, H - 8, outline="#39405a", width=1, fill="#171b24")
        if not r or any(s.get(k) is None for k in ("zone", "marker", "zone_h")):
            cv.create_text(W / 2, H / 2, text="no\nsignal", fill="#4a5064",
                           font=("Segoe UI", 9), justify="center")
            return
        rh = max(1, r[3])

        def ypix(v):
            return 8 + max(0.0, min(1.0, v / rh)) * (H - 16)

        zt, zb = ypix(s["zone"] - s["zone_h"] / 2), ypix(s["zone"] + s["zone_h"] / 2)
        col = "#46c46e" if s["inside"] else "#d8d641"
        cv.create_rectangle(20, zt, 66, zb, outline=col, width=2,
                            fill="#2c4a33" if s["inside"] else "#4a4a22")
        my = ypix(s["marker"])
        cv.create_rectangle(32, my - 5, 54, my + 5, fill="#eef0f6", outline="#aab0c4")


def select_overlay(parent):
    """Drag-select a screen rectangle using a Toplevel (parent Tk already exists)."""
    vx, vy, vw, vh = af.virtual_screen()
    top = tk.Toplevel(parent)
    top.overrideredirect(True)
    top.geometry("%dx%d+%d+%d" % (vw, vh, vx, vy))
    top.attributes("-topmost", True)
    top.attributes("-alpha", 0.28)
    top.configure(bg="black")
    cv = tk.Canvas(top, cursor="crosshair", bg="black", highlightthickness=0)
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
        if st["rect"]:
            cv.coords(st["rect"], st["x"], st["y"], e.x, e.y)

    def release(e):
        x0, x1 = sorted((st["x"], e.x))
        y0, y1 = sorted((st["y"], e.y))
        if x1 - x0 > 8 and y1 - y0 > 20:
            st["out"] = [vx + x0, vy + y0, x1 - x0, y1 - y0]
        top.destroy()

    cv.bind("<ButtonPress-1>", press)
    cv.bind("<B1-Motion>", drag)
    cv.bind("<ButtonRelease-1>", release)
    top.bind("<Escape>", lambda e: top.destroy())
    top.focus_force()
    top.grab_set()
    parent.wait_window(top)
    return st["out"]


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
