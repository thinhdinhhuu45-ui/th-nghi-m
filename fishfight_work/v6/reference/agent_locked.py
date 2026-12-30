"""Timing agent: observes the needle, identifies the motion, the game's frame clock and the machine's loop
latency, and schedules ONE key press per round so that the position registered by the game lands in the
green zone.

Building blocks (pure Python / numpy; nothing hidden is read from the simulator):

  * Billiard unfolding      -- the needle bounces between the bar ends (triangle wave).  Each observation is
                               mapped onto the unfolded straight line q(t) = a + b t (robust weighted fit), so
                               speed and phase come from one linear fit that predicts through future bounces.
  * Frame events            -- the displayed position only changes when the game renders a frame.  Observations
                               are inverted through the motion model into "model times" T_i = (q_i - a)/b; runs of
                               captures showing the same frame collapse into one frame event (T_k, bracket of
                               capture instants (t_prev, t_first] around its first appearance, position q_k).
  * Frame-clock PLL         -- frame indices k are assigned from the model-time spacing, the phase/period are fit
                               on the most recent consistent frames (re-locks after stutters / 30<->60 Hz
                               switches), the period is snapped to 1/30, 1/60, 1/120 when within 1.5 %.  The
                               position of a future frame is predicted in the FRAME domain (q_k = a' + b' k),
                               which is free of the staircase noise of the time-domain fit.
  * Marzullo / soft-box ML  -- the constant offset between the model axis and the capture axis (= mean frame
                               age at capture) is the maximum-likelihood point of the per-frame brackets
                               [T_k - t_first, T_k - t_prev) (Gaussian-softened boxes, outlier tolerant).
  * Smith predictor         -- the press is scheduled from the state predicted tau_hat ahead: for a target
                               frame j the arrival must fall inside (ft'_{j-1}, ft'_j], so ts = ft'_j - P/2 - tau_hat.
  * Self-tuning regulator   -- after each press the frozen needle gives the registered frame, whose arrival
                               window brackets the machine latency: tau in (ft'_{j-1} - ts, ft'_j - ts] widened by
                               the +-2 ms game-side jitter.  Marzullo intersection over rounds gives tau_hat and
                               its uncertainty; an inconsistent interval re-locks immediately (sudden +-20..40 ms
                               latency changes are absorbed within one or two rounds).

Interface (bench/physics_sim.py protocol):
    Agent().start_match(); .start_round(); .set_zone(lo, hi); ts = .update(t, pos); .feedback(ts, p_reg)
    .tau_hat_ms  -- current latency estimate (diagnostics)
"""
import math
import numpy as np

LO_B, HI_B = 0.012, 0.988        # physical bounce points of the needle centre (half needle thickness)
SPAN = HI_B - LO_B
JIT_HALF = 0.0024                # game-side arrival jitter +-2 ms (+ OS exec jitter 0..0.4 ms)
EXEC_MEAN = 0.0002
TAU_PRIOR = (0.004, 0.085)       # plausible loop-latency range (s) before any feedback
T_MAX = 7.0                      # game auto-timer
NOMINAL_P = (1/120.0, 1/60.0, 1/30.0)
P_HYP = (1/120.0, 1/60.0, 1/30.0)   # frame-period hypotheses for feedback without a frame lock (finest first)
SQ2 = math.sqrt(2.0)

def tri(u):
    u = u % 2.0
    return 1.0 - abs(u - 1.0)

def Phi(x):
    return 0.5*(1.0 + math.erf(x/SQ2))

def marzullo(intervals):
    """Marzullo's algorithm: (lo, hi, count) of the segment contained in the maximum number of intervals."""
    if not intervals: return None
    ev = []
    for lo, hi in intervals:
        ev.append((lo, -1)); ev.append((hi, +1))
    ev.sort()
    best = -1; cnt = 0; blo = bhi = None
    for i, (x, typ) in enumerate(ev):
        if typ == -1:
            cnt += 1
            if cnt > best:
                best = cnt; blo = x; bhi = ev[i+1][0] if i+1 < len(ev) else x
        else:
            cnt -= 1
    return blo, bhi, best

def softbox_ml(boxes, grid):
    """boxes: list of (lo, hi, sigma).  Returns (x_best, half_width) on the grid: the argmax of the summed
    Gaussian-softened indicator functions and the half width of the region within 0.5 of the maximum."""
    g = np.asarray(grid)
    score = np.zeros_like(g)
    for lo, hi, s in boxes:
        z1 = (g - lo)/(s*SQ2); z2 = (g - hi)/(s*SQ2)
        score += 0.5*(np.vectorize(math.erf)(z1) - np.vectorize(math.erf)(z2)) if len(g) < 8 else 0.5*(_erf(z1) - _erf(z2))
    i = int(np.argmax(score)); m = score[i]
    ok = np.where(score >= m - 0.5)[0]
    # the plateau around the maximum (contiguous part containing the argmax)
    lo_i = i
    while lo_i - 1 >= 0 and score[lo_i-1] >= m - 0.5: lo_i -= 1
    hi_i = i
    while hi_i + 1 < len(g) and score[hi_i+1] >= m - 0.5: hi_i += 1
    return 0.5*float(g[lo_i] + g[hi_i]), 0.5*float(g[hi_i] - g[lo_i]), float(m)

try:
    from scipy.special import erf as _erf
except Exception:                                   # pragma: no cover
    _erf = np.vectorize(math.erf)

# ----------------------------------------------------------------------------------------------------------
class LatencyEstimator:
    """Self-tuning latency regulator on the capture axis (tau = d_cap + d_in).
    Each press yields an interval (lo, hi) with a soft edge sigma; the estimate is the centre of the maximum-
    likelihood plateau of the summed soft boxes (recent intervals weigh more).  An interval inconsistent with
    the current estimate opens a candidate set; two consistent candidates in a row replace the history
    (sudden latency change)."""
    def __init__(self):
        self.ivals = []; self.cand = []; self.P_h = None
        self.lo, self.hi = TAU_PRIOR; self.n = 0; self._tau = 0.5*sum(TAU_PRIOR); self._sig = 0.02

    @property
    def tau(self):  return self._tau
    @property
    def sigma(self):  return self._sig
    @property
    def locked(self):  return len(self.ivals) >= 2 and self._sig < 0.004

    @staticmethod
    def _dens(g, lo, hi, sg):
        """soft box as a probability density on the grid (unit mass over its width)"""
        return 0.5*(_erf((g - lo)/(sg*SQ2)) - _erf((g - hi)/(sg*SQ2)))/max(hi - lo, 1e-4)

    def _solve(self, ivals):
        """Posterior of tau on a grid: product over presses of per-press densities (robust: a 3 % outlier floor
        per press, recent presses weigh more).  A press with a known frame period gives one box (plus the alias
        sub-box when the lock may be a capture alias); a press with an unknown period ('open') is a mixture over
        the frame-period hypotheses, each box normalised by its width so that finer, consistent explanations
        dominate without assuming one period for the whole match (the game may switch rates)."""
        g = np.arange(TAU_PRIOR[0] - 0.012, TAU_PRIOR[1] + 0.012, 0.0002)
        n = len(ivals)
        LP = np.zeros_like(g)
        has_open = False
        open_ll = {}                                     # per-hypothesis log-likelihood of the open presses
        for i, (lo, hi, sg, fast, pm) in enumerate(ivals):
            wgt = 0.95**(n - 1 - i)
            if pm is not None:
                has_open = True
                hyps = [P for P in P_HYP if P < pm['Pmax']] + [None]
                wq = 1.0/(len(hyps) - 1 + 0.35) if len(hyps) > 1 else 1.0
                d = np.zeros_like(g); wmax = 0.0
                for P in hyps:
                    if P is None:
                        e = pm['base'] + pm['Pmax']*pm['df']; Pw = pm['Pmax']; w = 0.35*wq if len(hyps) > 1 else 1.0
                    else:
                        e = pm['base'] + P*pm['df']; Pw = P; w = wq
                    dP = self._dens(g, pm['lo0'] - Pw - e, pm['hi0'] + e, max(0.0008, 0.5*e))
                    d += w*dP; wmax = max(wmax, Pw + 2*e)
                    if P is not None: open_ll[P] = open_ll.get(P, 0.0) + wgt*np.log(dP + 0.03/(Pw + 2*e))
                floor = 0.03/wmax
            elif fast is None:
                d = self._dens(g, lo, hi, sg); floor = 0.03/(hi - lo)
            else:
                flo, fhi = max(lo, fast[0]), min(hi, fast[1])
                d = 0.5*self._dens(g, lo, hi, sg) + 0.5*self._dens(g, flo, fhi, sg); floor = 0.03/(hi - lo)
            LP += wgt*np.log(d + floor)
        LP -= LP.max()
        post = np.exp(LP); post /= post.sum()
        i = int(np.argmax(post))
        mean = float((g*post).sum()); sd = float(math.sqrt(max(((g - mean)**2*post).sum(), 1e-10)))
        cdf = np.cumsum(post)
        lo99 = float(g[min(int(np.searchsorted(cdf, 0.005)), len(g) - 1)]); hi99 = float(g[min(int(np.searchsorted(cdf, 0.995)), len(g) - 1)])
        # point estimate: centre of the 68 % interval (flat-topped posteriors), hedged towards the mean
        lo68 = float(g[min(int(np.searchsorted(cdf, 0.16)), len(g) - 1)]); hi68 = float(g[min(int(np.searchsorted(cdf, 0.84)), len(g) - 1)])
        tau = 0.5*(0.5*(lo68 + hi68) + mean)
        if has_open and open_ll:
            self.P_h = max(open_ll.items(), key=lambda kv: float(kv[1][i]))[0]
        else:
            self.P_h = None
        return tau, lo99, hi99, sd

    def add(self, lo, hi, sigma=0.0015, fast=None, pm=None):
        """fast=(lo_f, hi_f): a sub-interval that is more likely (capture-rate alias: the true frame period
        may be shorter, which concentrates the likelihood near the registered frame).  pm: the interval is
        'open' (frame period unknown, at most pm): its lower edge depends on the period hypothesis."""
        lo = max(lo, TAU_PRIOR[0] - 0.012); hi = min(hi, TAU_PRIOR[1] + 0.012)
        if hi <= lo: return
        sigma = max(sigma, 0.0005)
        self.n += 1
        iv = (lo, hi, sigma, fast, pm)
        if not self.ivals:
            self.ivals = [iv]; self._update(); return
        consistent = (hi + 2*sigma >= self.lo - 0.001) and (lo - 2*sigma <= self.hi + 0.001)
        if consistent:
            self.ivals.append(iv); self.cand = []
        else:
            self.cand.append(iv)
            if len(self.cand) >= 2:
                c0, c1 = self.cand[-2], self.cand[-1]
                if c0[1] >= c1[0] and c1[1] >= c0[0]:                   # two consistent new intervals: re-lock
                    self.ivals = list(self.cand[-2:]); self.cand = []; self._update(); return
                self.cand = self.cand[-1:]
            # a single inconsistent interval (lag spike, mis-identified frame) leaves tau/lo/hi untouched: the
            # estimate only moves when a second new interval confirms the shift (handled above)
            return
        if len(self.ivals) > 24: self.ivals = self.ivals[-24:]
        self._update()

    def _update(self):
        tau, lo, hi, sd = self._solve(self.ivals)
        self._tau = tau; self.lo, self.hi = lo, hi
        self._sig = max(0.0007, sd)

# ----------------------------------------------------------------------------------------------------------
class RoundState:
    """Observations of one needle run + derived models."""
    def __init__(self):
        self.t = []; self.q = []; self.p = []; self.w = []
        self.dir = 0; self.pending = []
        self.q_last = None; self.t_last = None
        self.a = None; self.b = None; self.rms = None; self.n_good = 0
        self.n_fit = 0; self.t_fit = -1.0; self.rel_b = 1.0; self.span = 0.0; self.n_rej = 0; self.t_rej = None
        self.cal = 1.0               # speed calibration from the frame clock (staircase fits bias the LS slope)
        self.dt_cap = None
        self.clock = None; self.t_clock = -1.0

    # --- unfolding ------------------------------------------------------------------------------------------
    @staticmethod
    def _branches(p, q_ref):
        s = min(max((p - LO_B)/SPAN, 0.0), 1.0)
        m = math.floor(q_ref/2.0)
        return [2*m - 2 + s, 2*m - s, 2*m + s, 2*m + 2 - s, 2*m + 2 + s, 2*m + 4 - s]

    def add(self, t, p):
        if self.t_last is not None and self.t:
            d = t - self.t[-1]
            self.dt_cap = d if self.dt_cap is None else 0.9*self.dt_cap + 0.1*d
        if p is None or not (-0.05 <= p <= 1.05): return False
        wgt = 1.0 if 0.03 < p < 0.97 else 0.12
        if self.dir == 0:
            # direction of motion from a monotonic run of interior observations (robust to the frame staircase:
            # consecutive captures often repeat the same frame, so consecutive differences are pure noise)
            if 0.03 < p < 0.97: self.pending.append((t, p, wgt))
            else: self.pending = []
            if len(self.pending) > 12: self.pending = self.pending[-12:]
            if len(self.pending) >= 4:
                ps = [x[1] for x in self.pending]
                d = ps[-1] - ps[0]
                if abs(d) >= 0.015:
                    sgn = 1.0 if d > 0 else -1.0
                    run = sgn*np.array(ps); ok = True; hi_ = run[0]
                    for x in run[1:]:
                        if x < hi_ - 0.006: ok = False; break
                        hi_ = max(hi_, x)
                    if ok:
                        self.dir = 1 if d > 0 else -1
                        t0, p0, w0 = self.pending[0]
                        s0 = min(max((p0 - LO_B)/SPAN, 0.0), 1.0)
                        self._push(t0, p0, s0 if self.dir > 0 else 2.0 - s0, w0, refit=False)
                        for (tt, pp, ww) in self.pending[1:]: self._push_nearest(tt, pp, ww, refit=False)
                        self.pending = []; self._refit(); return True
                    self.pending = self.pending[-6:]
            return False
        return self._push_nearest(t, p, wgt)

    def _push_nearest(self, t, p, wgt, refit=True):
        if self.t_last is None or self.dir == 0: return False
        dt = t - self.t_last
        # the gate must pass a whole frame step of the displayed staircase (speed <= ~2.6 bar/s at 30 Hz: 0.09)
        if self.b is not None and self.n_good >= 4:
            q_pred = self.a + self.b*t
            gate = max(0.03 + 4.0*(self.rms or 0.01), 0.09) + 0.4*dt
        else:
            q_pred = self.q_last + (1.0 if self.dir > 0 else -1.0)*0.9*dt
            gate = 0.1 + 2.8*dt
        q = min(self._branches(p, q_pred), key=lambda c: abs(c - q_pred))
        if abs(q - q_pred) > gate:                     # outlier (uniform 0.5 % detections)
            self.n_rej += 1
            if self.t_rej is None: self.t_rej = t
            if self.n_rej >= 4 and len(self.t) < 12: self._reset()        # start lost: begin again
            elif self.n_rej >= 6 and t - self.t_rej > 0.15: self._reset()  # model lost (a stutter is shorter)
            return False
        self.n_rej = 0; self.t_rej = None
        self._push(t, p, q, wgt, refit)
        return True

    def _reset(self):
        dtc = self.dt_cap
        self.__init__(); self.dt_cap = dtc

    def _push(self, t, p, q, wgt, refit=True):
        self.t.append(t); self.p.append(p); self.q.append(q); self.w.append(wgt)
        self.q_last = q; self.t_last = t
        if refit:
            n = len(self.t)
            if n < 12 or (n - self.n_fit >= 2 and t - self.t_fit >= 0.003) or n - self.n_fit >= 6:
                self._refit()

    # --- robust time-domain fit q = a + b t ------------------------------------------------------------------
    def _refit(self):
        n = len(self.t)
        if n < 3: return
        self.n_fit = n; self.t_fit = self.t[-1]
        k0 = max(0, n - 500)
        t = np.asarray(self.t[k0:]); q = np.asarray(self.q[k0:]); w0 = np.asarray(self.w[k0:], dtype=float)
        tm = t - t[-1]; w = w0
        a = b = None; good = None
        for it in range(3):
            sw = w.sum(); st = (w*tm).sum(); sq = (w*q).sum(); stt = (w*tm*tm).sum(); stq = (w*tm*q).sum()
            det = sw*stt - st*st
            if det <= 1e-12: return
            b = (sw*stq - st*sq)/det; a = (sq - b*st)/sw
            r = q - (a + b*tm)
            s = 1.4826*float(np.median(np.abs(r - np.median(r)))) + 2e-4
            good = np.abs(r) < 3.5*s
            w = w0*good
        self.n_good = int(good.sum()); self.rms = float(np.sqrt(np.mean(r[good]**2))) if good.any() else None
        if n >= 20 and (self.rms is None or self.rms > 0.06 or abs(b) > 3.2/SPAN):
            self._reset(); return                       # unfolding went astray: start the round model again
        self.b_ls = b; b = b*self.cal; self.b = b
        # phase from the recent window only (the mean frame age changes with the game's frame rate)
        rec = (tm > -0.4) & good
        if rec.sum() >= 8: a = float(np.average(q[rec] - b*tm[rec], weights=w[rec]))
        else: a = float(np.average(q - b*tm, weights=np.maximum(w, 1e-6)))
        self.a = a - b*t[-1]
        self.rel_b = (self.rms or 0.01)*math.sqrt(sw/det)/max(abs(b), 1e-6)     # relative slope error (white-noise LS)
        self.span = float(t[-1] - t[0])

    # --- frame events + clock ---------------------------------------------------------------------------------
    def frame_clock(self, now):
        if self.clock is not None and now - self.t_clock < 0.004: return self.clock
        self.t_clock = now
        self.clock = self._frame_clock()
        return self.clock

    def _frame_clock(self, _depth=0):
        if self.b is None or self.n_good < 8: return None
        n = len(self.t); k0 = max(0, n - 400)
        t = np.asarray(self.t[k0:]); q = np.asarray(self.q[k0:]); p = np.asarray(self.p[k0:])
        a, b = self.a, self.b
        v = abs(b)*SPAN
        sig_T = 0.0015/max(v, 0.2)                       # position noise -> model-time noise per capture
        T = (q - a)/b
        dtc = self.dt_cap if self.dt_cap else float(np.median(np.diff(t))) if len(t) > 2 else 0.01
        thr = 3.0*sig_T*SQ2
        good = (p > 0.04) & (p < 0.96)
        # cluster consecutive captures showing the same frame
        frames = []       # [T_mean, t_prev, t_first, n, q_mean, t_last]
        prev_T = None; prev_t = None
        for i in range(len(t)):
            if not good[i]:
                prev_T = None; prev_t = t[i]; continue
            if prev_T is not None and abs(T[i] - prev_T) < thr and frames and frames[-1][5] == prev_t:
                fr = frames[-1]; fr[0] = (fr[0]*fr[3] + T[i])/(fr[3] + 1); fr[4] = (fr[4]*fr[3] + q[i])/(fr[3] + 1); fr[3] += 1; fr[5] = t[i]
                prev_T = fr[0]
            else:
                frames.append([T[i], prev_t, t[i], 1, q[i], t[i]]); prev_T = T[i]
            prev_t = t[i]
        if len(frames) < 5: return None
        Tk = np.array([f[0] for f in frames]); dT = np.diff(Tk)
        pos_d = dT[dT > 0.5*thr]
        if len(pos_d) < 4: return None
        P0 = float(np.percentile(pos_d, 20))
        n_caps = sum(f[3] for f in frames)
        resolved = (thr < 0.5*P0) and n_caps >= 1.5*len(frames)      # captures repeat frames: frame events are real
        # ---- does the frame clock track the capture clock?  When the captures are slower than the frames, each
        # capture shows the latest frame and the model-time spacing follows the capture spacing (slope ~1); on a
        # frame grid no finer than the captures the spacing is quantised independently of it (slope ~0)
        track = None
        if not resolved:
            tf = np.array([f[2] for f in frames]); dt_c = np.diff(tf)
            sel = (dt_c < 1.5*dtc) & (dT > 0.5*thr)
            if sel.sum() >= 8:
                x = dt_c[sel][-24:]; y = dT[sel][-24:]; vx = float(np.var(x))
                if vx > 1e-9: track = float(np.mean((x - x.mean())*(y - y.mean()))/vx)
        alias_cap = 0.75*dtc if (track is not None and track > 0.5) else None   # a period >= this is the capture clock
        # ---- frame period from the spacing structure (unresolved regime: every capture shows a new frame, the
        # spacings are integer multiples of the period; the largest nominal period explaining >= 92 % wins)
        Pg = None
        if not resolved and len(dT) >= 8:
            tol_g = max(2.5*sig_T*SQ2, 0.0006)
            for Pn in sorted(NOMINAL_P, reverse=True):
                if tol_g > 0.3*Pn: continue
                if alias_cap is not None and Pn > alias_cap: continue
                rr = dT[-24:]/Pn
                ok = np.abs(rr - np.rint(rr)) < tol_g/Pn
                if np.mean(ok) >= 0.92: Pg = Pn; break
        # ---- lock test over candidate periods (largest consistent period wins)
        cands = []
        if resolved: cands.append(P0)
        cands += [pp for pp in NOMINAL_P]
        lock = None; sub = None
        fits = []
        for P in sorted(set(cands), reverse=True):
            res = self._pll(frames, Tk, P, sig_T, thr, strict=not resolved)
            if res is None: continue
            fits.append(res)
            if resolved: break                         # frame events are real: the largest period is the period
        if fits and alias_cap is not None: fits = [f for f in fits if f['P'] <= alias_cap]
        if fits:
            if resolved or len(fits) == 1:
                lock = fits[0]
            else:
                # unresolved (captures slower than the frames): a coarse grid is only an alias of the finest fitting
                # grid when every fine spacing is a whole number of coarse periods; otherwise the finer grid is real
                fine = fits[-1]; kf = fine['k'][-fine['n']:]; dkf = np.diff(kf)
                for res in fits:
                    m = int(round(res['P']/fine['P']))
                    if m <= 1 or np.all(dkf % m == 0):
                        lock = res; break
                if lock is not fine: sub = fine['P']
        if lock is not None:
            lock['sub'] = sub if (sub is not None and sub < 0.8*lock['P']) else None
            # speed calibration: the frame period is known to be nominal, so the ratio of the fitted model-axis
            # period to the nominal one is the relative slope error of the LS fit against the capture clock
            # (staircase bias when the captures are faster, capture-clock drift when they are commensurate)
            # unresolved: only when the spacing structure confirms the grid (an irregular frame pacing can mimic the
            # capture period) and the correction stays within the plausible capture-clock drift (5 %)
            if resolved: cal_ok = lock.get('snap') and lock['n'] >= 9
            else:
                cal_ok = (lock.get('snap') and lock['n'] >= 12 and Pg is not None
                          and abs(lock['P']/Pg - round(lock['P']/Pg)) < 0.05)
            if cal_ok and _depth == 0:
                ratio = lock['P_fit']/lock['P']
                lim = 0.07 if resolved else 0.05
                if abs(ratio - 1.0) > max(0.002, 3.0*lock['sig_P']/lock['P']) and 1 - lim < ratio < 1 + lim:
                    self.cal = min(1.1, max(0.9, self.cal*ratio))
                    self.b = self.b_ls*self.cal
                    t_all = np.asarray(self.t[-500:]); q_all = np.asarray(self.q[-500:]); w_all = np.asarray(self.w[-500:], dtype=float)
                    rec = (t_all - t_all[-1]) > -0.4
                    if rec.sum() >= 8: self.a = float(np.average(q_all[rec] - self.b*t_all[rec], weights=w_all[rec]))
                    return self._frame_clock(_depth=1)
        # ---- capture-axis frame grid phase (locked): frame k first appeared at t_first_k, not yet at t_prev_k
        if lock is not None:
            kk = lock['k']; k_last = kk[-1]
            n_use = min(lock['n_cons'], len(frames), 60)
            # unresolved: the frame shown by a capture was rendered within one frame period before it, which bounds
            # its visible time far tighter than the previous capture does -- valid when the game is known to run at
            # least as fast as the lock grid: no coarser spacing structure (Pg None: faster than any nominal grid
            # tested) or the recent spacings include odd multiples of the lock period (a coarser grid cannot)
            P_box = None
            if not resolved:
                if Pg is None: P_box = lock['P']
                elif Pg <= 1.05*lock['P'] and len(frames) >= 9:
                    rr = np.diff(np.array([f[0] for f in frames[-9:]]))/lock['P']
                    odd = np.abs(rr - np.rint(rr)) < 0.2
                    odd &= (np.rint(rr).astype(int) % 2 == 1)
                    if odd.any(): P_box = lock['P']
            boxes = []
            for i in range(len(frames) - n_use, len(frames)):
                f = frames[i]
                if f[1] is None or f[2] <= f[1]: continue
                d = (kk[i] - k_last)*lock['P']
                sg = 0.0003*math.sqrt(abs(kk[i] - k_last)) + 0.0002
                f_lo = f[1] if P_box is None else max(f[1], f[2] - P_box - 0.001)
                boxes.append((f_lo - d, f[2] - d, sg))
            if len(boxes) >= 3:
                lo_g = max(bx[0] for bx in boxes) - 0.5*dtc - 0.003; hi_g = min(bx[1] for bx in boxes) + 0.5*dtc + 0.003
                lo_g = min(lo_g, hi_g - 0.002)
                grid = np.arange(lo_g, hi_g, 0.0002)
                phi, phi_hw, m = softbox_ml(boxes, grid)
                if m < 0.5*len(boxes): phi, phi_hw = 0.5*(boxes[-1][0] + boxes[-1][1]), 0.5*(boxes[-1][1] - boxes[-1][0])
                # the phase is uniform over the intersection of the brackets (they only bound it); add the edge noise
                sg_med = float(np.median([bx[2] for bx in boxes]))
                lo_h = max(bx[0] for bx in boxes); hi_h = min(bx[1] for bx in boxes)
                hw_u = max(phi_hw, 0.5*(hi_h - lo_h))
                lock['phi'] = phi; lock['phi_sig'] = max(0.0004, math.sqrt((hw_u/1.73)**2 + sg_med**2))
                lock['phi_hw'] = hw_u + 1.5*sg_med                      # hard half-width of the phase plateau
            else:
                lock['phi'] = frames[-1][2] - 0.5*dtc; lock['phi_sig'] = 0.3*dtc; lock['phi_hw'] = 0.5*dtc
        # ---- model->capture axis offset (mean frame age at capture) from the brackets of the recent frames
        boxes = []
        n_use = lock['n'] if lock is not None else 24
        for f in frames[-n_use:]:
            if f[1] is None or f[2] <= f[1]: continue
            sg = sig_T/math.sqrt(f[3]) + 0.0003
            boxes.append((f[0] - f[2], f[0] - f[1], sg))
        Pm = lock['P'] if lock else (P0 if resolved else (Pg if Pg else min(dtc, 0.0085)))
        if resolved and len(boxes) >= 4:
            lo_g = min(bx[0] for bx in boxes) - 0.002; hi_g = max(bx[1] for bx in boxes) + 0.002
            lo_g = max(lo_g, -0.004); hi_g = min(hi_g, lo_g + 0.08)
            grid = np.arange(lo_g, hi_g, 0.0002)
            off, off_hw, m = softbox_ml(boxes, grid)
            if m < 0.5*len(boxes):                       # inconsistent brackets: fall back to the P/2 prior
                off, off_hw = 0.5*Pm, 0.29*Pm
            off_sig = max(0.0004, off_hw/1.6)
        elif len(boxes) >= 4:
            # every capture shows a new frame: the frame rendered just before a capture pins the lower edge
            # (offset = mean wait, wait >= 0); when the capture phase has not swept the whole period the waits
            # cover only a part of it and the offset lies (P - spread)/2 above the edge on average
            lows = np.array([bx[0] for bx in boxes])
            mx = float(np.percentile(lows, 90)); spread = 1.25*(mx - float(np.percentile(lows, 10)))
            Pk = lock['P'] if lock is not None else Pg
            if Pk is not None and Pk > spread:
                off = mx + 0.5*(Pk - spread); off_sig = max(sig_T, (Pk - spread)/3.5)
            else:
                off = mx + 0.5*sig_T; off_sig = max(0.001, sig_T)
        else:
            off, off_sig = 0.5*Pm, 0.29*Pm
        irregular_span = float(np.percentile(pos_d[-30:], 90)) if not lock else Pm
        # the staircase residual is not white: the effective sample count is the number of distinct frames
        rel_b = self.rel_b*math.sqrt(max(1.0, n_caps/float(len(frames))))
        off_sig = math.hypot(off_sig, rel_b*0.25)
        return dict(frames=frames, lock=lock, off=off, off_sig=off_sig, P=Pm, resolved=resolved, sig_T=sig_T,
                    P90=irregular_span, n_frames=len(frames), v=v, rel_b=rel_b, Pg=Pg, dtc=dtc, track=track)

    def _pll(self, frames, Tk, P, sig_T, thr, strict=False):
        """Try to phase-lock the frame events on period P.  Uses the longest recent suffix consistent with a
        single period; returns dict(P, T0, k0, qa, qb, n, rms) or None.  T0 = model time of the last frame
        (index k0); q(k) = qa + qb*(k - k0)."""
        nF = len(frames)
        # frame indices from the spacing
        ratio = np.diff(Tk)/P
        incr = np.rint(ratio).astype(int)                 # 0 = the same frame split by noise, 2 = a skipped frame
        bad = np.abs(ratio - incr) > 0.2
        k = np.concatenate([[0], np.cumsum(incr)])
        qk = np.array([f[4] for f in frames]); nk = np.array([f[3] for f in frames], dtype=float)
        n_per = float(np.mean(nk[-20:]))
        tol = max(1.5*sig_T/math.sqrt(n_per), 0.0004) + 0.0003
        if tol > 0.15*P: return None                      # the lock would not be informative at this noise level
        if strict: tol *= 0.75                            # unresolved regime: a capture-rate alias must not pass
        best = None
        for N in ((12, 20, 30, 45) if strict else (6, 9, 14, 20, 30, 45)):
            if N > nF: break
            kk = k[-N:] - k[-1]; TT = Tk[-N:]; ww = nk[-N:]
            if np.any(bad[-(N-1):]): break
            # weighted LS of T on k
            sw = ww.sum(); sk = (ww*kk).sum(); sT = (ww*TT).sum(); skk = (ww*kk*kk).sum(); skT = (ww*kk*TT).sum()
            det = sw*skk - sk*sk
            if det <= 0: continue
            Pf = (sw*skT - sk*sT)/det; T0 = (sT - Pf*sk)/sw
            r = TT - (T0 + Pf*kk)
            rms = float(np.sqrt(np.mean(r*r)))
            if abs(Pf - P) > 0.07*P or rms > tol or np.mean(np.abs(r) < 2.5*tol) < 0.85 or len(np.unique(kk)) < 4: break
            # frame-domain position fit
            sq = (ww*qk[-N:]).sum(); skq = (ww*kk*qk[-N:]).sum()
            qb = (sw*skq - sk*sq)/det; qa = (sq - qb*sk)/sw
            sig_P = max(rms, 0.0003)*math.sqrt(sw/det)
            best = dict(P=Pf, T0=T0, k0=int(k[-1]), qa=qa, qb=qb, n=N, rms=rms, sig_P=sig_P)
        if best is None: return None
        # longest recent run of frames with integer spacing (used for the capture-axis phase brackets)
        n_cons = 1
        while n_cons < nF and not bad[nF - 1 - n_cons] and n_cons < 80: n_cons += 1
        best['k'] = k; best['n_cons'] = n_cons
        # snap the period to a nominal rate when close; refit the phase with the snapped period
        Pf = best['P']; best['P_fit'] = Pf
        for Pn in NOMINAL_P:
            if abs(Pf - Pn) < max(0.07*Pn, 2.5*best['sig_P']):
                N = best['n']; kk = k[-N:] - k[-1]; TT = Tk[-N:]; ww = nk[-N:]
                best['P'] = Pn; best['T0'] = float((ww*(TT - Pn*kk)).sum()/ww.sum()); best['snap'] = True
                break
        best['rms'] = max(best['rms'], 0.0003)
        return best

    # --- model queries ----------------------------------------------------------------------------------------
    def pos_at(self, T):
        return LO_B + SPAN*tri(self.a + self.b*T)

    @staticmethod
    def pos_q(q):
        return LO_B + SPAN*tri(q)

    def invert_near(self, p, T_ref):
        q_ref = self.a + self.b*T_ref
        q = min(self._branches(p, q_ref), key=lambda c: abs(c - q_ref))
        return (q - self.a)/self.b

# ----------------------------------------------------------------------------------------------------------
class Agent:
    def __init__(self):
        self.lat = LatencyEstimator()
        self.zone = (0.4, 0.6); self.rs = None; self.plan = None
        self.match = -1; self.round = -1; self.log = []; self.t_plan = -1.0; self.seen_P = set()

    @property
    def tau_hat_ms(self):  return 1000.0*self.lat.tau

    def start_match(self):  self.match += 1; self.round = -1; self.seen_P = set()
    def start_round(self):  self.round += 1; self.rs = RoundState(); self.plan = None; self.t0 = None; self.t_plan = -1.0
    def set_zone(self, lo, hi):  self.zone = (min(lo, hi), max(lo, hi))

    # ---------------------------------------------------------------------------------------------------------
    def update(self, t, pos):
        rs = self.rs
        if self.t0 is None: self.t0 = t
        rs.add(t, pos)
        if rs.b is None or rs.n_good < 8 or rs.rms is None: return None
        if t - self.t_plan < 0.004: return None
        self.t_plan = t
        t_rel = t - self.t0                                  # round age (t may be an absolute clock)
        if rs.span < 0.6 and t_rel < 5.0: return None
        if rs.rms > 0.03: return None
        return self._plan(t)

    # ---------------------------------------------------------------------------------------------------------
    def _need(self, t):
        """required score (hit probability margin) as a function of the ROUND AGE t (seconds since the first
        observation of the round): patient early, decisive late."""
        if t < 2.0: return 0.985
        if t < 4.0: return 0.97
        if t < 5.5: return 0.93
        if t < 6.3: return 0.80
        return 0.0

    def _plan(self, t):
        rs = self.rs; lo, hi = self.zone
        c = 0.5*(lo + hi); hw = 0.5*(hi - lo)
        tau = self.lat.tau; s_tau = self.lat.sigma
        fc = rs.frame_clock(t)
        v = abs(rs.b)*SPAN
        t_rel = t - (self.t0 if self.t0 is not None else t)  # round age: all patience gates use it, never raw t
        H = 0.45 if t_rel < 5.5 else 1.4
        need = self._need(t_rel)
        if fc is None and t_rel < 5.0: return None
        if fc is not None and fc['n_frames'] < 12 and t_rel < 5.0: return None
        rel_b = fc['rel_b'] if fc is not None else rs.rel_b*2.0
        if fc is not None and not fc['resolved'] and fc['lock'] is None:
            rel_b = math.sqrt(rel_b**2 + (0.08/math.sqrt(max(rs.n_good, 4)))**2)    # capture-clock drift bias
        sig_fit = max(rs.rms*SPAN*math.sqrt(3.0/max(rs.n_good, 3)), 0.0008)
        best = None
        if fc is not None and fc['lock'] is not None:
            lk = fc['lock']; P = lk['P']; off = fc['off']; off_sig = fc['off_sig']
            T0 = lk['T0']; k0 = lk['k0']; phi = lk['phi']; phi_sig = lk['phi_sig']
            self.seen_P.add(round(P, 4))
            s_time = math.sqrt(s_tau**2 + phi_sig**2 + (JIT_HALF/1.7)**2 + lk['rms']**2/max(lk['n'], 1))
            # future frames j: model time T0 + dj P (positions), capture-axis time phi + dj P (timing)
            jmin = int(math.ceil((t + tau - phi)/P + 0.5)); jmin = max(jmin, 1)
            jmax = int(math.floor((t + H + tau - phi)/P))
            sub = lk.get('sub')
            probe = self.lat.sigma > 0.0015 and sub is None     # latency still uncertain: probe when it is safe
            best_probe = None
            if sub is not None:
                # capture-rate alias: the true frame period may be a sub-multiple -> lead the target frame by a
                # small delta and score against the conservative (fast-frame) hypothesis
                delta = min(max(3.0*s_time, 0.0025), 0.5*sub)
                for dj in range(jmin, jmax + 1):
                    Tj = T0 + dj*P
                    ts = phi + dj*P - delta - tau - EXEC_MEAN
                    if ts < t + 0.0005: continue
                    ph = 0.0; pos0 = rs.pos_q(lk['qa'] + lk['qb']*dj)
                    for i in range(-1, 4):               # registered sub-frame Tj - i*sub (i = -1: late)
                        if i < 0: pr_t = 1.0 - Phi(delta/s_time)
                        else: pr_t = Phi((delta - i*sub)/s_time) - Phi((delta - (i+1)*sub)/s_time)
                        if pr_t < 1e-4: continue
                        pos = pos0 if i == 0 else rs.pos_at(Tj - i*sub)
                        s_pos = math.sqrt(sig_fit**2 + (0.004 + 0.12*hw)**2 + (v*(Tj - rs.t[-1])*rel_b)**2)
                        ph += pr_t*Phi((hw - abs(pos - c))/s_pos)
                    ph -= 0.01*(Tj - t)
                    if best is None or ph > best[0]: best = (ph, ts, 'frame', dj, pos0)
                jmax = jmin - 1                           # skip the regular loop below
            volatile = len(self.seen_P) >= 2              # the game switched frame rates in this match
            # lead of the arrival before the target frame: half a window normally; in a slow (30 Hz) segment a short
            # lead keeps the target if the rate doubles meanwhile (the finer grid contains the target frame)
            lead = 0.5*P if P < 0.025 else min(0.5*P, max(4.0*s_time, 0.005))
            for dj in range(jmin, jmax + 1):
                Tj = T0 + dj*P
                hz = Tj - t
                def pin(pos, m):
                    s_pos = math.sqrt(sig_fit**2 + (0.0004*abs(dj + m))**2 + (0.004 + 0.12*hw)**2 + (v*(Tj - rs.t[-1])*rel_b)**2)
                    return Phi((hw - abs(pos - c))/s_pos)
                def ph_grid(step, dl, use_frame_fit):
                    # registered frame = first grid point (spacing step, the target at offset 0) at/after the arrival
                    # arrival = target - dl + e, e ~ N(0, s_time)  ->  offset m*step with (m-1)step < e - dl <= m*step
                    tot = 0.0
                    for m in range(-3, 3):
                        pm = Phi((m*step + dl)/s_time) - Phi(((m - 1)*step + dl)/s_time)
                        if pm < 1e-5: continue
                        pos = rs.pos_q(lk['qa'] + lk['qb']*(dj + m)) if use_frame_fit else rs.pos_at(Tj + m*step)
                        tot += pm*pin(pos, m)
                    return tot
                pos0 = rs.pos_q(lk['qa'] + lk['qb']*dj)
                # two arrival strategies: mid-window (registers the target frame) or at the frame boundary
                # (registers the target or the next frame, 50/50: robust when the timing error approaches half a
                # period and the two positions straddle the zone centre)
                for ld in ((lead, 0.0) if (P >= 0.012 and s_time > 0.2*P) else (lead,)):
                    ts = phi + dj*P - ld - tau - EXEC_MEAN
                    if ts < t + 0.0005: continue
                    ph1 = ph_grid(P, ld, True)
                    if volatile:
                        p_sw = min(0.4, hz/0.7)
                        if P >= 0.025: ph_alt = ph_grid(0.5*P, ld, False)                     # rate doubles
                        else:                                                                  # rate halves: parity unknown
                            ph_alt = 0.5*ph_grid(2*P, ld, False) + 0.5*ph_grid(2*P, ld + P, False)
                        ph = (1 - p_sw)*ph1 + p_sw*ph_alt
                    else:
                        ph = ph1
                    ph -= 0.01*hz                         # prefer earlier opportunities among equals
                    if best is None or ph > best[0]: best = (ph, ts, 'frame', dj, pos0)
                    if ld == lead and probe and not volatile:        # aim at the window boundary: arrival offset -P
                        php = ph_grid(P, P, True) - 0.01*hz
                        if best_probe is None or php > best_probe[0]: best_probe = (php, ts - (P - lead), 'probe', dj, pos0)
            if best_probe is not None and best_probe[0] >= max(need, 0.995):
                self.plan = best_probe; return best_probe[1]
            if best is not None and best[0] >= need:
                self.plan = best; return best[1]
            if best is not None and t_rel >= 6.3:
                self.plan = best; return best[1]
            return None
        # ---- irregular / unlocked frame clock: continuous aim at the zone centre
        if fc is not None:
            P = fc['P']; off = fc['off']; off_sig = fc['off_sig']; Pmax = max(fc['P90'], P)
            if not fc['resolved']:
                # frames faster than the captures: period from the spacing structure or from the feedback-validated
                # hypothesis (the capture spacing P90 says nothing about the frame grid); in a match that switches
                # frame rates the hypothesis is per press, so plan for the slowest rate seen
                if len(self.seen_P) >= 2: P_eff = max(self.seen_P)
                else: P_eff = fc.get('Pg') or self.lat.P_h
                if P_eff is not None: P = P_eff; Pmax = min(Pmax, 1.25*P_eff) if len(self.seen_P) < 2 else max(Pmax, P_eff)
        else:
            P = 0.0085; off = 0.5*P; off_sig = 0.3*P; Pmax = 0.012
        mean_wait = 0.5*P
        Tn = t + tau + off + mean_wait + 0.002
        for T_hit in self._centre_crossings(Tn, Tn + H):
            ts = T_hit - mean_wait - off - tau - EXEC_MEAN
            if ts < t + 0.0005: continue
            horizon = T_hit - rs.t[-1]
            s_t = math.sqrt(s_tau**2 + off_sig**2 + (Pmax/math.sqrt(12))**2 + (JIT_HALF/1.7)**2)
            s_pos = math.sqrt(sig_fit**2 + (v*s_t)**2 + (v*horizon*rel_b)**2 + 0.003**2)
            ph = Phi(hw/s_pos)*2 - 1 - 0.01*horizon
            if best is None or ph > best[0]: best = (ph, ts, 'cont', None, c)
        if best is None: return None
        if best[0] >= need or t_rel >= 6.3:
            self.plan = best; return best[1]
        return None

    def _centre_crossings(self, T0, T1):
        rs = self.rs; c = 0.5*(self.zone[0] + self.zone[1])
        s = (c - LO_B)/SPAN
        out = []
        q0 = rs.a + rs.b*T0; q1 = rs.a + rs.b*T1
        qa, qb = (q0, q1) if q0 < q1 else (q1, q0)
        m = math.floor(qa/2.0) - 1
        while 2*m <= qb + 2:
            for qc in (2*m + s, 2*m + 2 - s):
                if qa <= qc <= qb: out.append((qc - rs.a)/rs.b)
            m += 1
        out.sort()
        return out

    # ---------------------------------------------------------------------------------------------------------
    def feedback(self, ts, p_reg):
        rs = self.rs
        if rs is None or rs.b is None or p_reg is None: return
        fc = rs.frame_clock(ts + 1.0)
        tau = self.lat.tau
        v = abs(rs.b)*SPAN
        if fc is not None:
            off = fc['off']; off_sig = fc['off_sig']; P = fc['P']; Pmax = max(fc['P90'], P)
            if not fc['resolved'] and fc['lock'] is None: Pmax = min(Pmax, 0.034)    # frames at least as fast as 30 Hz
        else:
            off = 0.004; off_sig = 0.004; P = 0.0085; Pmax = 0.034
        fast = None; pm = None
        if fc is not None and fc['lock'] is not None:
            # frame-domain: the registered position gives the frame index on the locked grid (independent of the
            # capture-clock slope); the branch must be consistent with the latency uncertainty on the capture axis
            lk = fc['lock']; Pf = lk['P']; phi = lk['phi']
            f_lo = ts + self.lat.lo - 0.004; f_hi = ts + self.lat.hi + 0.004 + Pf
            dj_exp = (0.5*(f_lo + f_hi) - phi)/Pf
            q_ref = lk['qa'] + lk['qb']*dj_exp
            cands = [(qq - lk['qa'])/lk['qb'] for qq in rs._branches(p_reg, q_ref)]
            inside = [d for d in cands if f_lo - 0.002 <= phi + d*Pf <= f_hi + 0.002]
            if len(inside) == 1: dj = inside[0]
            elif len(inside) == 0:
                dj = min(cands, key=lambda d: abs(d - dj_exp))
                if abs(dj - dj_exp)*Pf > 0.5*(f_hi - f_lo) + 0.02: return
            else:
                return                                   # ambiguous (press near a bounce): no information
            sig_dj = 0.0015/max(abs(lk['qb'])*SPAN, 1e-6)               # position noise in frames
            if sig_dj < 0.15 and abs(dj - round(dj)) < 0.35 and lk.get('sub') is None:
                ftp = phi + round(dj)*Pf                                   # capture-axis time of the registered frame
                extra = 0.0005 + lk['phi_hw'] + lk['rms']
            else:
                ftp = phi + dj*Pf
                extra = 0.0012/max(v, 0.3) + lk['phi_hw'] + lk['rms']
            lo = ftp - Pf - ts - JIT_HALF - extra; hi = ftp - ts + JIT_HALF + extra
            if lk.get('sub') is not None: fast = (ftp - lk['sub'] - ts - JIT_HALF - extra, hi)
        else:
            # model time of the registered frame: the unfolded branch must be consistent with the latency uncertainty
            T_lo = ts + self.lat.lo - 0.004 + off; T_hi = ts + self.lat.hi + 0.004 + off + Pmax
            T_exp = 0.5*(T_lo + T_hi)
            q_ref = rs.a + rs.b*T_exp
            cands = [(qq - rs.a)/rs.b for qq in rs._branches(p_reg, q_ref)]
            inside = [Tc for Tc in cands if T_lo - 0.002 <= Tc <= T_hi + 0.002]
            if len(inside) == 1: T_reg = inside[0]
            elif len(inside) == 0:
                T_reg = min(cands, key=lambda Tc: abs(Tc - T_exp))
                if abs(T_reg - T_exp) > 0.5*(T_hi - T_lo) + 0.02: return
            else:
                return                                   # ambiguous (press near a bounce): no information
            # slope error over the extrapolation from the phase anchor (last 0.4 s of data): statistical + the
            # capture-clock drift bias when the frames are not resolved (the displayed frame age drifts by at most
            # one frame period over the fit window) and no grid calibrates the speed
            rel = fc['rel_b'] if fc is not None else 0.01
            horizon = max(T_reg - (rs.t[-1] - 0.2), 0.05)
            base = 0.0012/max(v, 0.3) + off_sig + rel*horizon
            df = horizon/max(rs.span, 0.3) if (fc is not None and not fc['resolved']) else 0.0
            extra = base + Pmax*df
            lo = T_reg - Pmax - off - ts - JIT_HALF - extra; hi = T_reg - off - ts + JIT_HALF + extra
            # frames faster than the captures: the frame period at the registration is unknown (at most Pmax) ->
            # an open interval; the estimator picks the finest period hypothesis consistent with all feedback
            if fc is not None and not fc['resolved']:
                pm = dict(Pmax=Pmax, lo0=T_reg - off - ts - JIT_HALF, hi0=T_reg - off - ts + JIT_HALF, base=base, df=df)
        self.lat.add(lo, hi, sigma=max(0.0008, 0.5*extra), fast=fast, pm=pm)
        if len(self.log) < 4000:
            self.log.append(dict(m=self.match, r=self.round, ts=ts, p_reg=p_reg, lo=lo, hi=hi, tau=self.lat.tau,
                                 plan=self.plan[2] if self.plan else None, off=off, off_sig=off_sig, lock=bool(fc and fc['lock'])))
