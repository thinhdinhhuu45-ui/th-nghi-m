"""Miss analysis over a set of cells: python3 tools/dev/simmiss.py [matches] [seed] [R,R,..] [tau,tau,..]"""
import sys, os, random, math, collections; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import numpy as np
from bench import physics_sim as ps
from bot.agent import Agent, SPAN, LO_B
nm = int(sys.argv[1]) if len(sys.argv) > 1 else 3; seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
rates = [int(x) for x in sys.argv[3].split(',')] if len(sys.argv) > 3 else [30, 60, 120, 240, 500]
taus = [float(x) for x in sys.argv[4].split(',')] if len(sys.argv) > 4 else [5, 27.5, 50, 80]
modes = ('60', '120', 'drops', 'uncapped')
tot = 0; miss = 0; kinds = collections.Counter()
for R in rates:
    for tau_ms in taus:
        tau = tau_ms/1000; rng = random.Random(seed + int(R*7 + tau_ms*3)); ag = Agent()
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
                tot += 1
                rs = ag.rs
                if pressed is None:
                    miss += 1; kinds['no_press'] += 1
                    print('R=%d tau=%.1f m%d r%d %-8s v=%.2f w=%.3f NO PRESS n=%d' % (R, tau_ms, m, r, mode, v, zone[1]-zone[0], len(rs.t))); continue
                hit, preg, treg = sim.press(pressed)
                tau_before = ag.tau_hat_ms
                fc = rs.clock; lk = fc['lock'] if fc else None
                if not hit:
                    miss += 1
                    arrival = pressed + d_in + sim.jit
                    kf = sim.displayed(treg)
                    T = (np.array(rs.q) - rs.a)/rs.b
                    dl = [T[i] - sim.ft[sim.displayed(rs.t[i] - d_cap)] - d_cap for i in range(max(0, len(rs.t)-40), len(rs.t)) if 0.05 < rs.p[i] < 0.95]
                    off_true = float(np.median(dl)) if dl else float('nan')
                    kind = ag.plan[2] + ('/lock' if lk else '/nolock')
                    gap_reg = sim.ft[kf] - sim.ft[kf-1] if kf > 0 else 0.0
                    nom = float(np.median(np.diff(sim.ft[max(0, kf-40):kf+1])))
                    if gap_reg > nom + 0.02: kind += '/STUTTER'
                    extra = ''
                    if ag.plan[2] == 'frame':
                        Tj = lk['T0'] + ag.plan[3]*lk['P']; ft_pred = Tj - fc['off']
                        # nearest true frame to the predicted one
                        i_near = int(np.argmin(np.abs(sim.ft - (Tj - off_true))))
                        extra = 'pred pos %.3f  pred frame(true axis) %.4f nearest true frame %.4f (d=%.1f ms)  registered %.4f (%+d frames)  arrival-pred_frame %.1f ms  horizon %.2f s  P30seg=%s' % (
                            ag.plan[4], Tj - off_true, sim.ft[i_near], 1000*(sim.ft[i_near] - (Tj - off_true)), treg, kf - i_near, 1000*(arrival - (Tj - off_true)), Tj - rs.t[-1], lk['P'] > 0.025)
                    else:
                        extra = 'horizon %.2f s  P=%.1f P90=%.1f' % (ag.plan[1] - rs.t[-1], 1000*fc['P'] if fc else -1, 1000*fc['P90'] if fc else -1)
                    kinds[kind] += 1
                    print('R=%d tau=%.1f m%d r%d %-8s v=%.2f w=%.3f MISS %s t=%.2f pos_err=%+.4f (hw %.4f) score %.3f | tau_hat %.1f (true %.1f) off %.1f (true %.1f sig %.1f) b_err %+.1f%% cal %.3f | %s' % (
                        R, tau_ms, m, r, mode, v, zone[1]-zone[0], kind, pressed, preg - 0.5*(zone[0]+zone[1]), 0.5*(zone[1]-zone[0]), ag.plan[0], tau_before, tau_ms, 1000*fc['off'] if fc else -1, 1000*off_true, 1000*fc['off_sig'] if fc else -1, 100*(abs(rs.b)*SPAN/v - 1), rs.cal, extra))
                ag.feedback(pressed, preg + rng.gauss(0, 0.001))
print('misses %d/%d = %.2f%%  kinds %s' % (miss, tot, 100*miss/tot, dict(kinds)))
