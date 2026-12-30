"""Per-round diagnostics against the hidden sim state: python3 tools/dev/simdbg.py R TAU MODE [matches] [seed]"""
import sys, os, random, math; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import numpy as np
from bench import physics_sim as ps
from bot.agent import Agent, SPAN, LO_B
R = int(sys.argv[1]); tau = float(sys.argv[2])/1000; mode = sys.argv[3]
nm = int(sys.argv[4]) if len(sys.argv) > 4 else 2; seed = int(sys.argv[5]) if len(sys.argv) > 5 else 1
rng = random.Random(seed); ag = Agent()
hits = 0; rounds = 0
for m in range(nm):
    mp = ps.MatchParams(rng); ag.start_match()
    for r in range(5):
        d_cap = min(rng.uniform(0.001, 0.008), tau*0.5); d_in = tau - d_cap
        v, zone = mp.round(r, rng)
        sim = ps.RoundSim(rng, v, zone, mode, d_cap, d_in)
        ag.start_round(); ag.set_zone(zone[0] + rng.gauss(0, 0.001), zone[1] + rng.gauss(0, 0.001))
        period = 1.0/R; t = rng.uniform(0, period); pressed = None
        while t < 7.0:
            ts = ag.update(t, sim.observe(t))
            if ts is not None: pressed = max(ts, t); break
            t += period*rng.uniform(0.9, 1.1) + (rng.uniform(0.005, 0.03) if rng.random() < 0.01 else 0.0)
        rounds += 1
        rs = ag.rs; fc = rs.frame_clock(99.0) if rs.b is not None else None
        if pressed is None:
            print('m%d r%d v=%.2f w=%.3f NO PRESS  n=%d lock=%s' % (m, r, v, zone[1]-zone[0], len(rs.t), bool(fc and fc['lock']))); continue
        hit, preg, treg = sim.press(pressed); hits += hit
        arrival = pressed + d_in + sim.jit
        # truth: model offset
        T = (np.array(rs.q) - rs.a)/rs.b
        dl = [T[i] - sim.ft[sim.displayed(rs.t[i] - d_cap)] - d_cap for i in range(max(0, len(rs.t)-40), len(rs.t)) if 0.05 < rs.p[i] < 0.95]
        off_true = float(np.median(dl)) if dl else float('nan')
        ag.feedback(pressed, preg + rng.gauss(0, 0.001))
        f = ag.log[-1]
        lk = fc['lock'] if fc else None
        kf = sim.displayed(treg)  # registered frame index in sim
        true_win = (sim.ft[kf-1] - pressed + d_cap - sim.jit, sim.ft[kf] - pressed + d_cap - sim.jit) if kf > 0 else (None, None)
        if ag.plan[2] == 'frame':
            # planned frame: model time Tj -> true time Tj - off_true ; compare with treg
            Tj = lk['T0'] + ag.plan[3]*lk['P']
            print('      planned frame: pred pos %.4f  planned true time %.4f  registered frame time %.4f  (%.1f frames off)  arrival %.4f  ts+tau_hat+off %.4f' % (
                ag.plan[4], Tj - off_true - d_cap, treg, (treg - (Tj - off_true - d_cap))/lk['P'], arrival, pressed + tau + f['off']))
        print('m%d r%d %-8s v=%.2f w=%.3f hit=%d plan=%s t=%.2f  pos_err=%+.4f  | off %.1f (true %.1f, sig %.1f)  P=%s lock=%s  | ivl [%.1f,%.1f] true tau-window [%.1f,%.1f] tau_hat=%.1f' % (
            m, r, mode, v, zone[1]-zone[0], hit, ag.plan[2], pressed, preg - 0.5*(zone[0]+zone[1]), 1000*f['off'], 1000*off_true, 1000*f['off_sig'],
            '%.2f' % (1000*fc['P']) if fc else None, '%.2f/%d%s' % (1000*lk['P'], lk['n'], 'S' if lk.get('snap') else '') if lk else None,
            1000*f['lo'], 1000*f['hi'], 1000*true_win[0] if true_win[0] else -1, 1000*true_win[1] if true_win[1] else -1, ag.tau_hat_ms))
print('hits %d/%d' % (hits, rounds))
