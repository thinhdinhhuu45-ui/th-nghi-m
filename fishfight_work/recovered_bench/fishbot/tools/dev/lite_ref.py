"""Python reference of the LITE algorithm that is ported 1:1 to C# (FishFight_Final.bat).
Integer / 1-D-profile logic only (no OpenCV in the maths), so every step maps to plain loops over byte arrays.

Usage:
  python3 tools/dev/lite_ref.py g1        # 8 real images vs GT + 77 negatives
  python3 tools/dev/lite_ref.py sim       # agent-lite on the locked physics bench (a few cells)
"""
import sys, os, math, json, time, random
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, ROOT)
import numpy as np

# =============================================================== pixel classes (identical thresholds in C#)
V_MIN, SAT_MIN, BLUE_MAX_FRAC = 90, 70, 0.60

def colourful_mask(bgr):
    b = bgr[:, :, 0].astype(np.int32); g = bgr[:, :, 1].astype(np.int32); r = bgr[:, :, 2].astype(np.int32)
    mx = np.maximum(np.maximum(r, g), b); mn = np.minimum(np.minimum(r, g), b)
    return (mx >= V_MIN) & ((mx - mn) >= SAT_MIN) & (b*100 <= 60*mx)

def longest_run_with_gaps(flags, max_gap):
    """longest run of True allowing up to max_gap consecutive False inside; returns (len, start, end) end inclusive"""
    best = (0, -1, -1); start = -1; gap = 0; last_true = -1
    for i, f in enumerate(flags):
        if f:
            if start < 0: start = i
            last_true = i; gap = 0
        elif start >= 0:
            gap += 1
            if gap > max_gap:
                if last_true - start + 1 > best[0]: best = (last_true - start + 1, start, last_true)
                start = -1; gap = 0
    if start >= 0 and last_true - start + 1 > best[0]: best = (last_true - start + 1, start, last_true)
    return best

def extend_run(flags, start, end, frac):
    """absorb further True runs separated by gaps <= max(3, frac * current length) (needle / outline rows)"""
    n = len(flags); changed = True
    while changed:
        changed = False; max_gap = max(3, int(frac*(end - start + 1)))
        j = end + 1; g = 0
        while j < n and not flags[j] and g < max_gap: j += 1; g += 1
        if j < n and flags[j] and 0 < g <= max_gap:
            while j + 1 < n and flags[j + 1]: j += 1
            end = j; changed = True
        j = start - 1; g = 0
        while j >= 0 and not flags[j] and g < max_gap: j -= 1; g += 1
        if j >= 0 and flags[j] and 0 < g <= max_gap:
            while j - 1 >= 0 and flags[j - 1]: j -= 1
            start = j; changed = True
    return end - start + 1, start, end

# =============================================================== bar search (step-2 downsample of the window)
def bar_extent(cm_rows):
    """rows: coverage flags (>= 70 % of the bar columns colourful).  Longest covered run, bridging gaps
    (needle rows, semi-transparent or dark) <= 6 % of the run.  Returns (len, top, bot)."""
    Lr, a, b = longest_run_with_gaps(cm_rows, 3)
    if Lr <= 0: return (0, -1, -1)
    return extend_run(cm_rows, a, b, 0.10)

def find_bar(bgr):
    """returns (x0, x1, top, bot) in full-res pixel coords or None"""
    H, W = bgr.shape[:2]
    small = bgr[::2, ::2]; h, w = small.shape[:2]
    cm = colourful_mask(small)
    V = small.max(axis=2).astype(np.int32)
    dark = V <= 80
    min_len = max(30, int(0.10*h))
    runs = []
    for x in range(w):
        col = cm[:, x]
        if col.sum() < min_len: runs.append((0, -1, -1)); continue
        Lr, a, b = longest_run_with_gaps(col, 3)
        runs.append(extend_run(col, a, b, 0.10) if Lr > 0 else (0, -1, -1))
    best = None; x = 0
    while x < w:
        if runs[x][0] < min_len: x += 1; continue
        x0 = x; x += 1
        while x < w and runs[x][0] >= min_len: x += 1            # adjacency only: extents may differ per column
        x1 = x - 1; wd = x1 - x0 + 1
        if wd < 3: continue
        # vertical extent from row coverage over the group's columns (robust to leaks under part of the bar)
        cov = cm[:, x0:x1 + 1].mean(axis=1) >= 0.7
        ht, top, bot = bar_extent(cov)
        if ht < min_len or ht < 5*wd or ht > 40*wd: continue
        # dark outline on both sides (either of the 2 columns outside; an image border counts): >= 50 % of rows
        ok = True
        for side in (-1, 1):
            cols = [xx for xx in ((x0 - 1, x0 - 2) if side < 0 else (x1 + 1, x1 + 2)) if 0 <= xx < w]
            if not cols: continue
            f = np.zeros(ht, bool)
            for xx in cols: f |= dark[top:bot + 1, xx]
            if f.mean() < 0.5: ok = False; break
        if not ok: continue
        # colour order along the central column: red at >= 1 end, green somewhere inside
        xc = (x0 + x1)//2
        R = small[top:bot + 1, xc, 2].astype(np.int32); G = small[top:bot + 1, xc, 1].astype(np.int32); B = small[top:bot + 1, xc, 0].astype(np.int32)
        n = len(R); e = max(2, int(0.08*n))
        red_top = np.mean(R[:e] >= 1.4*G[:e]); red_bot = np.mean(R[-e:] >= 1.4*G[-e:])
        green = (G > R) & (G > B); n_green = int(green[e:n - e].sum())
        if (red_top < 0.4 and red_bot < 0.4) or n_green < max(2, int(0.02*n)): continue
        if best is None or ht > best[0]: best = (ht, x0, x1, top, bot)
    if best is None: return None
    _, x0, x1, top, bot = best
    return (2*x0, 2*x1 + 1, 2*top, 2*bot + 1)

# =============================================================== per-frame measurement on the ROI (full-res)
HIST = 20   # frames of row memory for the bar extent
FLANK = 3   # px outside the bar columns searched for the dark outline
class BarState:
    def __init__(self): self.x0 = self.x1 = None; self.top = self.bot = None; self.hist = None; self.frame = 1

def measure(roi, st, prev_x=None):
    """roi: BGR full-res crop that contains the bar. st: BarState (persistent). Returns dict or None.
    dict: needle (0..1 or None), zlo, zhi (or None when hidden by the needle), top, bot, x0, x1"""
    H, W = roi.shape[:2]
    cm = colourful_mask(roi)
    # --- bar columns: contiguous x-range around the previous centre where >= 50 % of rows are colourful
    if st.top is not None: rows = slice(max(0, st.top), min(H, st.bot + 1))
    else: rows = slice(0, H)
    frac = cm[rows].mean(axis=0)
    xc = (st.x0 + st.x1)//2 if st.x0 is not None else int(np.argmax(frac))
    if frac[xc] < 0.5:
        j = int(np.argmax(frac));
        if frac[j] < 0.5: return None
        xc = j
    x0 = xc
    while x0 > 0 and frac[x0 - 1] >= 0.5: x0 -= 1
    x1 = xc
    while x1 < W - 1 and frac[x1 + 1] >= 0.5: x1 += 1
    if x1 - x0 + 1 < 4: return None
    st.x0, st.x1 = x0, x1
    w = x1 - x0 + 1; c0 = x0 + w//4; c1 = x1 - w//4
    if c1 < c0: c0 = c1 = (x0 + x1)//2
    sub = roi[:, c0:c1 + 1].astype(np.int32)
    Bm = sub[:, :, 0].mean(axis=1); Gm = sub[:, :, 1].mean(axis=1); Rm = sub[:, :, 2].mean(axis=1)
    Vm = np.maximum(np.maximum(Rm, Gm), Bm); mn = np.minimum(np.minimum(Rm, Gm), Bm)
    # --- bar extent.  A bar row is FRAMED: the dark outline is present within 3 px on both sides (holds for the
    # needle rows too, the outline runs alongside) -- or COVERED: >= 70 % of the bar columns colourful.  Rows seen
    # as bar rows in any of the last HIST frames count (the needle moves, so its rows get covered elsewhere).
    L_est = (st.bot - st.top) if st.top is not None else H
    Vimg = roi.max(axis=2)
    lf = Vimg[:, max(0, x0 - FLANK):x0].min(axis=1) <= 90 if x0 > 0 else np.ones(H, bool)
    rf = Vimg[:, x1 + 1:min(W, x1 + 1 + FLANK)].min(axis=1) <= 90 if x1 < W - 1 else np.ones(H, bool)
    covf = cm[:, x0:x1 + 1].mean(axis=1); cov = covf >= 0.7
    good = (lf & rf) | cov | ((lf | rf) & (covf >= 0.5))     # one outline may be covered by another UI element
    if st.hist is None or len(st.hist) != H: st.hist = np.full(H, -1000000, np.int32)
    st.hist[good] = st.frame; st.frame += 1
    seen = st.hist > st.frame - 1 - HIST
    Lr, top, bot = longest_run_with_gaps(seen, 3)
    if Lr < 20: return None
    while top < bot and covf[top] < 0.3: top += 1          # drop the outline rows at the ends
    while bot > top and covf[bot] < 0.3: bot -= 1
    Lr = bot - top + 1
    if Lr < 20: return None
    if st.top is not None and abs(top - st.top) <= 0.06*L_est and abs(bot - st.bot) <= 0.06*L_est:
        top = min(top, st.top); bot = max(bot, st.bot)          # the needle at an end hides a few rows
    st.top, st.bot = top, bot
    L = bot - top
    # --- needle: relative brightness dip inside the bar (robust to semi-transparent needles)
    k = max(3, int(0.04*L))
    V = Vm[top:bot + 1]; n = len(V)
    Vloc = np.array([V[max(0, i - k):i + k + 1].max() for i in range(n)])
    d = 1.0 - V/np.maximum(Vloc, 1.0)
    dip = d >= 0.35
    dip[:2] = False; dip[-2:] = False
    # all dip runs (gap <= 1); the needle is the DEEPEST one (a dimmed zone or a shadow is shallower)
    needle = None; nd_a = nd_b = -1; best = None; i = 0
    while i < n:
        if not dip[i]: i += 1; continue
        a = i; b = i
        while b + 1 < n and (dip[b + 1] or (b + 2 < n and dip[b + 2])): b += 1
        Ld = b - a + 1; pk = float(d[a:b + 1].max())
        if max(2, int(0.006*L)) <= Ld <= int(0.08*L) and (best is None or pk > best[0]): best = (pk, a, b)
        i = b + 1
    if best is not None:
        pk, a, b = best
        a2 = max(0, a - 1); b2 = min(n - 1, b + 1)
        ww = np.maximum(0.0, d[a2:b2 + 1] - 0.5*pk)
        if ww.sum() > 0:
            yc = float((np.arange(a2, b2 + 1)*ww).sum()/ww.sum())
            needle = yc/L; nd_a, nd_b = a, b
            while nd_a - 1 > 0 and d[nd_a - 1] >= 0.2: nd_a -= 1        # anti-aliased flanks belong to the band
            while nd_b + 1 < n - 1 and d[nd_b + 1] >= 0.2: nd_b += 1
    # --- green zone: rows with (R-B) <= 0.5 (G-B); sub-pixel edges by interpolating the ratio crossing 0.5
    R = Rm[top:bot + 1]; G = Gm[top:bot + 1]; B = Bm[top:bot + 1]
    den = np.maximum(G - B, 1.0); ratio = (R - B)/den
    green = (G > B + 10) & (ratio <= 0.5)
    if nd_a >= 0: green[nd_a:nd_b + 1] = True                  # needle rows are unknown: bridge them
    Lg, ga, gb = longest_run_with_gaps(green, max(2, int(0.02*L)))
    zlo = zhi = None
    if Lg >= max(3, int(0.015*L)) and ga > 0 and gb < n - 1:
        hidden_lo = nd_a >= 0 and nd_a - 1 <= ga <= nd_b + 1        # the run starts/ends at the needle band
        hidden_hi = nd_a >= 0 and nd_a - 1 <= gb <= nd_b + 1
        if not hidden_lo:
            r0, r1 = ratio[ga - 1], ratio[ga]
            f = (r0 - 0.5)/(r0 - r1) if r0 > r1 else 0.5
            zlo = (ga - 1 + min(1.0, max(0.0, f)) + 0.5)/L
        if not hidden_hi:
            r0, r1 = ratio[gb], ratio[gb + 1]
            f = (0.5 - r0)/(r1 - r0) if r1 > r0 else 0.5
            zhi = (gb + min(1.0, max(0.0, f)) + 0.5)/L
    return dict(needle=needle, zlo=zlo, zhi=zhi, top=top, bot=bot, x0=x0, x1=x1, L=L)

# =============================================================== agent lite (legs + bounce estimate + LS + latency regulator)
class AgentLite:
    """Plain-loop version (translates 1:1 to C#).
    * samples (t, p) of the current LEG (monotonic run between two bounces); a leg ends when p comes back >= 2 %
    * LS line on the leg (last 0.5 s, <= 80 samples, one 3-sigma re-fit)
    * bounce points lo/hi (needle-centre limits) estimated from the intersection of two consecutive leg lines
    * plan: unfold the current leg with span S = hi - lo; first zone-centre crossing at tc >= t + tau + 4 ms;
      the press time ts = tc - tau is RETURNED ONLY when it is within ~2 read periods (freshest fit wins)
    * feedback: e = (q_reg - q_c)/b with guards (deadband 1 ms, step +-12 ms, tau in [5,120] ms, skip near bounce)"""
    TAU_MIN, TAU_MAX = 0.005, 0.120
    def __init__(self, tau0=0.040):
        self.tau = tau0; self.n_upd = 0
        self.lo = 0.0; self.hi = 1.0; self.n_lo = 0; self.n_hi = 0
        self.period = 0.016
        self.start_match(); self.start_round()
    def start_match(self): pass
    def start_round(self):
        self.t = []; self.p = []            # current leg
        self.dir = 0; self.ext = None; self.ext_i = -1
        self.fit_ok = False; self.a = 0.0; self.b = 0.0; self.rms = 1.0; self.n_fit = 0; self.span = 0.0
        self.prev = None                    # previous leg fit (a, b, t_last, n)
        self.zone = None; self.plan = None; self.t_prev_sample = None; self.n_out = 0
    def set_zone(self, lo, hi): self.zone = (min(lo, hi), max(lo, hi))
    # ---- samples
    def add(self, t, p):
        if self.t_prev_sample is not None:
            dt = t - self.t_prev_sample
            if 0.002 < dt < 0.1: self.period = 0.9*self.period + 0.1*dt
        self.t_prev_sample = t
        if p is None: return
        # outlier gate against the current leg line
        if self.fit_ok:
            pp = self.a + self.b*t
            if abs(p - pp) > 0.12 and self.n_out < 3: self.n_out += 1; return
        self.n_out = 0
        # bounce detection: the needle came back >= 2 % from the leg extreme
        if self.dir != 0 and self.ext is not None:
            back = (self.ext - p) if self.dir > 0 else (p - self.ext)
            if back >= 0.02:
                self._new_leg(t, p); return
        self.t.append(t); self.p.append(p)
        if self.dir == 0:
            if len(self.p) >= 5 and self.t[-1] - self.t[0] >= 0.03:
                dp = self.p[-1] - self.p[0]
                if abs(dp) >= 0.02: self.dir = 1 if dp > 0 else -1; self.ext = p; self.ext_i = len(self.p) - 1
        else:
            if (self.dir > 0 and p >= self.ext) or (self.dir < 0 and p <= self.ext): self.ext = p; self.ext_i = len(self.p) - 1
        if len(self.t) > 120: cut = len(self.t) - 120; self.t = self.t[cut:]; self.p = self.p[cut:]; self.ext_i -= cut
        self._fit()
    def _new_leg(self, t, p):
        # previous leg: keep its fit for the bounce estimate; the new leg starts at the extreme sample
        if self.fit_ok and self.n_fit >= 8: self.prev = (self.a, self.b, self.t[-1], self.n_fit)
        else: self.prev = None
        i = max(0, self.ext_i)
        self.t = self.t[i:] + [t]; self.p = self.p[i:] + [p]
        self.dir = -self.dir; self.ext = p; self.ext_i = len(self.p) - 1
        self.fit_ok = False; self.n_fit = 0
        self._fit()
    def _fit(self):
        n_all = len(self.t)
        if n_all < 4: return
        i0 = max(0, n_all - 80)
        while i0 < n_all - 1 and self.t[i0] < self.t[-1] - 0.5: i0 += 1
        tt = self.t[i0:]; qq = self.p[i0:]
        keep = [True]*len(tt); a0 = b = rms = 0.0; t_ref = tt[-1]
        for it in range(2):
            n = 0; sx = sy = sxx = sxy = 0.0
            for i in range(len(tt)):
                if not keep[i]: continue
                x = tt[i] - t_ref; y = qq[i]
                n += 1; sx += x; sy += y; sxx += x*x; sxy += x*y
            if n < 4: return
            den = n*sxx - sx*sx
            if den <= 1e-12: return
            b = (n*sxy - sx*sy)/den; a0 = (sy - b*sx)/n
            ss = 0.0
            for i in range(len(tt)):
                if keep[i]: r = qq[i] - (a0 + b*(tt[i] - t_ref)); ss += r*r
            rms = (ss/n)**0.5
            if it == 0:
                thr = max(3*rms, 0.006); changed = False
                for i in range(len(tt)):
                    if keep[i] and abs(qq[i] - (a0 + b*(tt[i] - t_ref))) > thr: keep[i] = False; changed = True
                if not changed: break
        first = None; last = None; cnt = 0
        for i in range(len(tt)):
            if keep[i]:
                cnt += 1
                if first is None: first = tt[i]
                last = tt[i]
        self.a = a0 - b*t_ref; self.b = b; self.rms = rms; self.n_fit = cnt; self.span = last - first
        self.fit_ok = cnt >= 8 and self.span >= 0.12 and abs(b) >= 0.05 and rms <= 0.02
        # bounce estimate: intersection of the previous leg line and this one (once this leg is well fitted)
        if self.fit_ok and self.prev is not None and cnt >= 10:
            a1, b1, t1, n1 = self.prev
            if (b1 > 0) != (b > 0) and abs(b1 - b) > 0.1:
                ts = (self.a - a1)/(b1 - b); ps = a1 + b1*ts
                if b1 > 0 and 0.85 <= ps <= 1.06:
                    self.n_hi += 1; g = 0.5 if self.n_hi <= 3 else 0.2; self.hi += g*(ps - self.hi)
                elif b1 < 0 and -0.06 <= ps <= 0.15:
                    self.n_lo += 1; g = 0.5 if self.n_lo <= 3 else 0.2; self.lo += g*(ps - self.lo)
            self.prev = None
    # ---- plan
    def update(self, t, p):
        self.add(t, p)
        if self.zone is None or not self.fit_ok: return None
        lo, hi = self.lo, self.hi; S = hi - lo
        if S < 0.5: return None
        c = 0.5*(self.zone[0] + self.zone[1]); uc = (c - lo)/S
        # unfolded coordinate of the current leg: q = u (dir>0) or 2 - u (dir<0), u = (p - lo)/S
        if self.b > 0: aq = (self.a - lo)/S; bq = self.b/S
        else: aq = 2.0 - (self.a - lo)/S; bq = -self.b/S
        t_min = t + self.tau + 0.004
        best_tc = None; best_qc = 0.0
        for m in range(-1, 4):
            for qc in (2*m + uc, 2*m + 2 - uc):
                tc = (qc - aq)/bq
                if tc >= t_min and (best_tc is None or tc < best_tc): best_tc = tc; best_qc = qc
        if best_tc is None or best_tc - t > 2.5: return None
        ts = best_tc - self.tau
        if ts - t > max(2.0*self.period, 0.010): return None         # not yet: keep refining the fit
        self.plan = (best_tc, best_qc, bq, lo, S)
        return ts
    # ---- latency regulator
    def feedback(self, ts, p_reg):
        if self.plan is None or p_reg is None: return
        tc, qc, bq, lo, S = self.plan; self.plan = None
        u = qc % 2.0; cpos = u if u <= 1 else 2 - u
        if cpos < 0.08 or cpos > 0.92: return                          # near a bounce: unreliable
        ur = (p_reg - lo)/S
        q_reg = None
        for m in range(-1, 4):
            for q in (2*m + ur, 2*m + 2 - ur):
                if q_reg is None or abs(q - qc) < abs(q_reg - qc): q_reg = q
        e = (q_reg - qc)/bq
        if abs(e) > 0.06: return
        if abs(e) < 0.001: return                                       # deadband
        gain = 0.7 if self.n_upd < 3 else 0.35                        # warm-up: big steps, wide zones
        lim = 0.030 if self.n_upd < 3 else 0.012
        step = max(-lim, min(lim, gain*e))
        self.tau = min(self.TAU_MAX, max(self.TAU_MIN, self.tau + step)); self.n_upd += 1
    @property
    def tau_hat_ms(self): return 1000*self.tau

# =============================================================== tests
def test_g1():
    import cv2
    gt = json.load(open(os.path.join(ROOT, 'bench', 'data', 'real_gt.json')))
    rd = os.path.join(ROOT, 'bench', 'data', 'real'); ok = 0; tot = 0
    for f, g in gt.items():
        img = cv2.imread(os.path.join(rd, f), cv2.IMREAD_COLOR); tot += 1
        t0 = time.perf_counter(); box = find_bar(img); t1 = time.perf_counter()
        if box is None: print('%-26s NOT FOUND' % f); continue
        x0, x1, top, bot = box; H, W = img.shape[:2]
        bw = x1 - x0 + 1; bh = bot - top + 1
        X0 = max(0, int(x0 - 1.5*bw)); X1 = min(W, int(x1 + 1.5*bw) + 1); Y0 = max(0, int(top - 0.6*bh)); Y1 = min(H, int(bot + 0.6*bh) + 1)
        st = BarState(); t2 = time.perf_counter(); m = measure(img[Y0:Y1, X0:X1], st); t3 = time.perf_counter()
        if m is None: print('%-26s measure FAILED' % f); continue
        L = g['bar_len_px']; tolN = max(1.5, 0.006*L); tolZ = max(2.5, 0.012*L)
        eN = abs((m['needle'] or -9)*m['L'] + m['top'] + Y0 - g['needle_y'])
        ez0 = abs((m['zlo'] or -9)*m['L'] + m['top'] + Y0 - g['zone'][0]) if m['zlo'] is not None else None
        ez1 = abs((m['zhi'] or -9)*m['L'] + m['top'] + Y0 - (g['zone'][1] + 1)) if m['zhi'] is not None else None
        nb = g['needle_band']; pad = 0.03*L
        hid_ok0 = m['zlo'] is None and m['needle'] is not None and nb[0] - pad <= g['zone'][0] <= nb[1] + pad
        hid_ok1 = m['zhi'] is None and m['needle'] is not None and nb[0] - pad <= g['zone'][1] + 1 <= nb[1] + pad
        eT = abs(m['top'] + Y0 - g['bar_y'][0]); eB = abs(m['bot'] + Y0 - g['bar_y'][1]); ext_ok = eT <= max(2, 0.015*L) and eB <= max(2, 0.015*L)
        good = ext_ok and eN <= tolN and (hid_ok0 or (ez0 is not None and ez0 <= tolZ)) and (hid_ok1 or (ez1 is not None and ez1 <= tolZ))
        ok += good
        print('%-26s %s needle %.3f (gt %.3f) err %.1fpx/%.1f | zone %s..%s (gt %.3f..%.3f) err %s/%s px/%.1f | bar %d..%d | %.0f+%.1f ms' % (
            f, 'OK ' if good else ('BAD' if ext_ok else 'EXT'), m['needle'] or -1, g['needle_pos'], eN, tolN,
            '%.3f' % m['zlo'] if m['zlo'] is not None else 'hid', '%.3f' % m['zhi'] if m['zhi'] is not None else 'hid', g['zone_pos'][0], g['zone_pos'][1],
            '%.1f' % ez0 if ez0 is not None else '-', '%.1f' % ez1 if ez1 is not None else '-', tolZ, m['top'] + Y0, m['bot'] + Y0, 1000*(t1 - t0), 1000*(t3 - t2)))
    nd = os.path.join(ROOT, 'bench', 'data', 'negatives'); fp = 0; nn = 0
    for f in sorted(os.listdir(nd)):
        img = cv2.imread(os.path.join(nd, f), cv2.IMREAD_COLOR)
        if img is None: continue
        nn += 1
        if find_bar(img) is not None: fp += 1; print('  FP:', f)
    print('G1-lite: %d/%d real OK, false positives %d/%d' % (ok, tot, fp, nn))

def test_sim():
    from bench import physics_sim as ps
    tot = dict(r=0, h=0)
    for R, tau in ((120, 27.5), (240, 50.0), (60, 40.0), (144, 15.0)):
        st = ps.run_cell(lambda: AgentLite(), R, tau, n_matches=4, seed=1)
        print('R=%3d tau=%4.1f : hit %3d/%3d (%.1f%%)  no_press %d' % (R, tau, st['hits'], st['rounds'], 100*st['hits']/st['rounds'], st['no_press']))
        tot['r'] += st['rounds']; tot['h'] += st['hits']
    print('agent-lite total %d/%d = %.1f%%' % (tot['h'], tot['r'], 100*tot['h']/tot['r']))

if __name__ == '__main__':
    what = sys.argv[1] if len(sys.argv) > 1 else 'g1'
    if what == 'g1': test_g1()
    elif what == 'sim': test_sim()
