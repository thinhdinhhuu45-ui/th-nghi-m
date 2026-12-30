"""Trace the latency estimator in one cell: python3 tools/dev/simtau.py R TAU SEED [matches]"""
import sys, os, random, math; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import numpy as np
from bench import physics_sim as ps
from bot.agent import Agent
R = int(sys.argv[1]); tau_ms = float(sys.argv[2]); tau = tau_ms/1000; seed = int(sys.argv[3]); nm = int(sys.argv[4]) if len(sys.argv) > 4 else 4
modes = ('60', '120', 'drops', 'uncapped')
rng = random.Random(seed + int(R*7 + tau_ms*3)); ag = Agent()
for m in range(nm):
    mp = ps.MatchParams(rng); mode = modes[m % 4]; ag.start_match()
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
        if pressed is None: print('m%d r%d NO PRESS' % (m, r)); continue
        hit, preg, treg = sim.press(pressed)
        kf = sim.displayed(treg)
        tw = (1000*(sim.ft[kf-1] - pressed + d_cap - sim.jit), 1000*(sim.ft[kf] - pressed + d_cap - sim.jit))
        rs = ag.rs; fc = rs.clock; lk = fc['lock'] if fc else None
        T = (np.array(rs.q) - rs.a)/rs.b
        dl = [T[i] - sim.ft[sim.displayed(rs.t[i] - d_cap)] - d_cap for i in range(max(0, len(rs.t)-40), len(rs.t)) if 0.05 < rs.p[i] < 0.95]
        n_before = len(ag.lat.ivals)
        ag.feedback(pressed, preg + rng.gauss(0, 0.001))
        f = ag.log[-1]
        iv = ag.lat.ivals[-1] if len(ag.lat.ivals) > n_before else None
        fs = ('fast [%5.1f,%5.1f]%s' % (1000*iv[3][0], 1000*iv[3][1], '*' if iv[3][0] <= tau <= iv[3][1] else '!')) if (iv and iv[3]) else 'fast none        '
        print('m%d r%d %-8s v=%.2f w=%.3f hit=%d %-5s t=%.2f | off %5.1f (true %5.1f sig %.1f) lock %-10s Pg %4s | ivl [%6.1f,%6.1f]%s %s true [%5.1f,%5.1f] -> tau %.1f sig %.1f P_h %s trk %s (ivals %d->%d cand %d)' % (
            m, r, mode, v, zone[1]-zone[0], hit, ag.plan[2], pressed, 1000*f['off'], 1000*np.median(dl) if dl else -1, 1000*f['off_sig'],
            ('%.2f/%d%s' % (1000*lk['P'], lk['n'], '/sub' if lk.get('sub') else '')) if lk else 'none', ('%.1f' % (1000*fc['Pg'])) if (fc and fc.get('Pg')) else '-',
            1000*f['lo'], 1000*f['hi'], ('*' if (f['lo'] <= tau <= f['hi']) else '!'), fs, tw[0], tw[1], ag.tau_hat_ms, 1000*ag.lat.sigma, ('%.1f' % (1000*ag.lat.P_h)) if ag.lat.P_h else '-', ('%.2f' % fc['track']) if (fc and fc.get('track') is not None) else '-', n_before, len(ag.lat.ivals), len(ag.lat.cand)))
