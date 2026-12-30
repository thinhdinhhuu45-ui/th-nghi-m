"""Physics simulator for the timing problem (Gate 3) + oracle (theoretical ceiling).

Model (continuous time, seconds):
  * Needle position p(t) in bar-normalised units bounces between lo_b and hi_b (triangle wave) with
    speed v (bar/s).  Speed grows and the green zone shrinks every round (heart lost).
  * The GAME renders frames at times ft[k] (modes: '60', '120', 'drops' (60<->30 Hz segments + stutters),
    'uncapped' (irregular 5.5..9.5 ms)).  The displayed position is p(ft[k]) of the last rendered frame.
  * The BOT captures the screen at its own read rate R (period 1/R, +-10 % jitter, occasional hiccups).
    A capture at time tc shows the frame rendered before tc - d_cap (capture pipeline delay).
    Observation = displayed position + vision noise (sigma 0.0015, more near the ends), 0.5 % outliers,
    1 % dropped detections.
  * A press scheduled at ts executes at ts + OS jitter, reaches the game after d_in + U(-2,2) ms, and is
    registered at the FIRST frame rendered after arrival.  Registered position = p(ft[k]).
    Total loop latency tau = d_cap + d_in is the per-cell unknown the bot must identify.
  * Hit  <=> zone_lo <= registered position <= zone_hi.
  * After the press the bot observes the frozen needle (registered position + N(0, 0.001)).
  * No press before T_MAX_PRESS (7 s) => "no press" (counted as a miss).
  * ORACLE: knows the full future frame schedule and the exact latency realisation; it hits if any frame
    k with p(ft[k]) in the zone can be reached by a press issued at t >= 0.02 s.

Agent protocol (duck typed):
    agent.start_match()                      # new opponent / same machine
    agent.start_round()                      # new needle run (speed/zone changed)
    ts = agent.update(t_capture, pos)        # pos may be None (detection failed); return None or a press
                                             # time ts >= t_capture (the sim executes it at ts + jitter)
    agent.feedback(ts, registered_pos)       # observed frozen needle position after the press
Optional: agent.tau_hat_ms (float) for diagnostics.
Nothing about the hidden state (latency, frame times, zone) is ever passed to the agent except the zone
edges it would see on screen (zone_lo, zone_hi are given to update() through agent.set_zone each round,
because the real bot reads them from the image).
"""
import math, random, bisect, json, time
import numpy as np

T_END = 9.5          # simulated horizon per round
T_MAX_PRESS = 7.0    # game auto-timer
LO_B, HI_B = 0.012, 0.988   # physical bounce points of the needle centre (half needle thickness)

def tri(u):
    u = u % 2.0
    return 1.0 - abs(u - 1.0)

class RoundSim:
    __slots__ = ('v', 'u0', 'zone', 'ft', 'fp', 'mode', 'd_cap', 'd_in', 'jit', 'rng', 'span')
    def __init__(self, rng, v, zone, mode, d_cap, d_in):
        self.rng = rng; self.v = v; self.zone = zone; self.mode = mode; self.d_cap = d_cap; self.d_in = d_in
        self.span = HI_B - LO_B
        self.u0 = rng.uniform(0, 2.0)
        self.jit = rng.uniform(-0.002, 0.002)          # latency jitter realisation for this round's press
        self.ft = self._frames(mode)
        self.fp = LO_B + self.span*tri(self.u0 + (self.v/self.span)*self.ft)

    def _frames(self, mode):
        rng = self.rng; t = -rng.uniform(0, 0.02); out = []
        seg_left = 0.0; low = False
        while t < T_END + 0.2:
            out.append(t)
            if mode == '60':
                dt = 1/60 + rng.gauss(0, 0.0002); p_st = 0.0005
            elif mode == '120':
                dt = 1/120 + rng.gauss(0, 0.00015); p_st = 0.0005
            elif mode == 'uncapped':
                dt = rng.uniform(0.0055, 0.0095); p_st = 0.0005
            else:  # drops: alternate 60 Hz / 30 Hz segments + more stutters
                if seg_left <= 0:
                    low = not low; seg_left = rng.uniform(0.3, 1.0) if low else rng.uniform(0.6, 2.0)
                dt = (1/30 if low else 1/60) + rng.gauss(0, 0.0003); seg_left -= dt; p_st = 0.0015
            if rng.random() < p_st:
                dt += rng.uniform(0.03, 0.07)
            t += dt
        return np.array(out)

    def p_true(self, t):
        return LO_B + self.span*tri(self.u0 + (self.v/self.span)*t)

    def displayed(self, t):
        """index of frame displayed at wall time t (before capture delay)."""
        k = bisect.bisect_right(self.ft, t) - 1
        return max(k, 0)

    def observe(self, tc):
        rng = self.rng
        if rng.random() < 0.01:
            return None
        k = self.displayed(tc - self.d_cap); p = self.fp[k]
        if rng.random() < 0.005:
            return rng.uniform(0, 1)
        sig = 0.0015 if 0.03 < p < 0.97 else 0.004
        return p + rng.gauss(0, sig)

    def press(self, ts):
        """Resolve a press scheduled at ts. Returns (hit, registered_pos, t_reg)."""
        t_exec = ts + self.rng.uniform(0, 0.0004)
        arrival = t_exec + self.d_in + self.jit
        k = bisect.bisect_left(self.ft, arrival)
        if k >= len(self.ft): k = len(self.ft)-1
        p = self.fp[k]
        return (self.zone[0] <= p <= self.zone[1]), p, self.ft[k]

    def oracle_hit(self):
        lo, hi = self.zone
        ok = (self.fp >= lo) & (self.fp <= hi)
        reach = (self.ft - self.d_in - self.jit >= 0.02) & (self.ft <= T_MAX_PRESS + self.d_in + 0.05)
        return bool(np.any(ok & reach))

class MatchParams:
    def __init__(self, rng):
        self.v0 = rng.uniform(0.55, 1.0)          # bar/s round 1
        self.growth = rng.uniform(1.12, 1.22)      # speed multiplier per round
        self.w0 = rng.uniform(0.18, 0.34)          # green zone width round 1
        self.shrink = rng.uniform(0.68, 0.78)      # zone shrink per round
        self.rounds = 5
    def round(self, r, rng):
        v = self.v0*self.growth**r; w = self.w0*self.shrink**r
        c = rng.uniform(0.05 + w/2, 0.95 - w/2)
        return v, (c - w/2, c + w/2)

def run_cell(agent_factory, read_rate, tau_ms, n_matches=20, seed=None, modes=('60', '120', 'drops', 'uncapped'),
             tau_shift=None, log=None):
    """Simulate one machine (read rate, loop latency).  tau_shift=(match_idx, round_idx, delta_ms) applies a
    sudden latency change from that round on (for the self-tuning convergence test)."""
    rng = random.Random(seed)
    tau = tau_ms/1000.0
    agent = agent_factory()
    stats = dict(rounds=0, hits=0, presses=0, no_press=0, oracle=0, per_round=[])
    for m in range(n_matches):
        mp = MatchParams(rng); mode = modes[m % len(modes)]
        agent.start_match()
        for r in range(mp.rounds):
            if tau_shift and (m, r) == tuple(tau_shift[:2]):
                tau = (tau_ms + tau_shift[2])/1000.0
            d_cap = min(rng.uniform(0.001, 0.008), tau*0.5); d_in = tau - d_cap
            v, zone = mp.round(r, rng)
            sim = RoundSim(rng, v, zone, mode, d_cap, d_in)
            agent.start_round(); agent.set_zone(zone[0] + rng.gauss(0, 0.001), zone[1] + rng.gauss(0, 0.001))
            period = 1.0/read_rate
            t = rng.uniform(0, period); pressed = None
            while t < T_MAX_PRESS:
                ts = agent.update(t, sim.observe(t))
                if ts is not None:
                    pressed = max(ts, t); break
                t += period*rng.uniform(0.9, 1.1) + (rng.uniform(0.005, 0.03) if rng.random() < 0.01 else 0.0)
            stats['rounds'] += 1
            ohit = sim.oracle_hit(); stats['oracle'] += ohit
            if pressed is None:
                stats['no_press'] += 1; hit = False; preg = None
            else:
                hit, preg, treg = sim.press(pressed); stats['presses'] += 1; stats['hits'] += hit
                agent.feedback(pressed, preg + rng.gauss(0, 0.001))
            if log is not None:
                log.append(dict(m=m, r=r, mode=mode, v=round(v, 3), w=round(zone[1]-zone[0], 4), hit=bool(hit), pressed=pressed is not None,
                                t_press=None if pressed is None else round(pressed, 4), p_reg=None if preg is None else round(float(preg), 4),
                                oracle=bool(ohit), tau_hat_ms=getattr(agent, 'tau_hat_ms', None)))
            stats['per_round'].append(int(hit))
    return stats

def default_grid():
    rates = [30, 40, 50, 60, 75, 90, 100, 120, 144, 165, 180, 200, 240, 250, 300, 330, 360, 400, 450, 480, 500]
    taus = [round(5 + 3.75*i, 2) for i in range(21)]   # 5 .. 80 ms
    return rates, taus

def run_grid(agent_factory, n_matches=20, seed=None, rates=None, taus=None, verbose=True, out_json=None):
    if rates is None or taus is None:
        rates, taus = default_grid()
    if seed is None:
        seed = random.SystemRandom().getrandbits(32)
    cells = []; tot = dict(rounds=0, hits=0, no_press=0, oracle=0)
    t0 = time.time()
    for i, R in enumerate(rates):
        for j, tau in enumerate(taus):
            s = run_cell(agent_factory, R, tau, n_matches=n_matches, seed=seed + 1000*i + j)
            rate = s['hits']/s['rounds']
            cells.append(dict(R=R, tau=tau, hit=rate, no_press=s['no_press']/s['rounds'], oracle=s['oracle']/s['rounds'], rounds=s['rounds']))
            for k in tot: tot[k] += s[k]
        if verbose:
            sub = [c for c in cells if c['R'] == R]
            print('  [G3] R=%4d Hz  mean hit %.3f%%  worst %.3f%%  (%.0fs)' % (R, 100*np.mean([c['hit'] for c in sub]), 100*min(c['hit'] for c in sub), time.time()-t0), flush=True)
    res = dict(seed=seed, n_cells=len(cells), rounds=tot['rounds'], mean_hit=tot['hits']/tot['rounds'], worst_cell=min(c['hit'] for c in cells),
               no_press=tot['no_press']/tot['rounds'], oracle=tot['oracle']/tot['rounds'], cells=cells)
    res['gap_to_oracle'] = res['oracle'] - res['mean_hit']
    if verbose:
        print('  [G3] cells=%d rounds=%d mean hit=%.3f%% oracle=%.3f%% gap=%.3f%% worst cell=%.2f%% no-press=%.3f%%' % (
            res['n_cells'], res['rounds'], 100*res['mean_hit'], 100*res['oracle'], 100*res['gap_to_oracle'], 100*res['worst_cell'], 100*res['no_press']))
    if out_json:
        json.dump(res, open(out_json, 'w'))
    return res

def run_convergence(agent_factory, n_trials=200, seed=None, verbose=True):
    """Self-tuning regulator test: after warm-up, shift the machine latency by +-(20..40) ms mid-match.
    Reports hit rate per round index after the shift (index 0 = first round played with the new latency)."""
    if seed is None:
        seed = random.SystemRandom().getrandbits(32)
    rng = random.Random(seed)
    rates, taus = default_grid()
    K = 15
    after = np.zeros(K); cnt = np.zeros(K); tau_err = [[] for _ in range(K)]; recov = []
    for n in range(n_trials):
        R = rng.choice(rates); tau = rng.choice(taus)
        delta = rng.uniform(20, 40)*rng.choice([-1, 1])
        if tau + delta < 5: delta = abs(delta)
        if tau + delta > 80: delta = -abs(delta)
        sm, sr = 3, rng.randrange(0, 5)          # shift happens in match 3 at a random round
        log = []
        run_cell(agent_factory, R, tau, n_matches=7, seed=rng.getrandbits(32), tau_shift=(sm, sr, delta), log=log)
        idx = [i for i, l in enumerate(log) if (l['m'], l['r']) >= (sm, sr)]
        hits = [log[i]['hit'] for i in idx][:K]
        for k, h in enumerate(hits):
            after[k] += h; cnt[k] += 1
            th = log[idx[k]]['tau_hat_ms']
            if th is not None: tau_err[k].append(abs(th - (tau + delta)))
        # rounds needed until all remaining rounds hit
        rr = K
        for k in range(len(hits)):
            if all(hits[k:]): rr = k; break
        recov.append(rr)
    curve = after/np.maximum(cnt, 1)
    res = dict(seed=seed, n_trials=n_trials, hit_after_shift=[round(float(c), 4) for c in curve],
               tau_err_ms_median=[round(float(np.median(e)), 2) if e else None for e in tau_err],
               recovery_rounds_p98=float(np.percentile(recov, 98)), recovery_rounds_mean=float(np.mean(recov)))
    # first round index k<=5 from which the per-round hit rate stays >= 98 %
    conv = None
    for k in range(K):
        if all(c >= 0.98 for c in curve[k:]):
            conv = k; break
    res['rounds_to_98pct'] = conv
    if verbose:
        print('  [G3b] hit rate by round after latency shift:', ' '.join('%.1f' % (100*c) for c in curve))
        print('  [G3b] |tau_hat - tau| median ms by round   :', ' '.join('%s' % e for e in res['tau_err_ms_median']))
        print('  [G3b] rounds to >=98%%: %s   recovery rounds mean %.2f p98 %.1f' % (conv, res['recovery_rounds_mean'], res['recovery_rounds_p98']))
    return res
