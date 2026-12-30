"""Replay one round with full diagnostics: python3 tools/dev/simone.py R TAU SEED M ROUND"""
import sys, os, random, math; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import numpy as np
from bench import physics_sim as ps
from bot.agent import Agent, SPAN, LO_B
R = int(sys.argv[1]); tau_ms = float(sys.argv[2]); tau = tau_ms/1000; seed = int(sys.argv[3]); M = int(sys.argv[4]); RR = int(sys.argv[5])
modes = ('60', '120', 'drops', 'uncapped')
rng = random.Random(seed + int(R*7 + tau_ms*3)); ag = Agent()
for m in range(M + 1):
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
        hit, preg, treg = sim.press(pressed) if pressed is not None else (False, None, None)
        if (m, r) == (M, RR):
            rs = ag.rs; fc = rs.clock; lk = fc['lock'] if fc else None
            print('mode %s v=%.3f zone (%.3f,%.3f) w=%.3f  d_cap %.1f  hit=%s pressed=%s t_last_obs=%.4f' % (mode, v, zone[0], zone[1], zone[1]-zone[0], 1000*d_cap, hit, pressed, rs.t[-1]))
            print('plan', ag.plan, ' tau_hat %.1f sig %.1f  ivals %d' % (ag.tau_hat_ms, 1000*ag.lat.sigma, len(ag.lat.ivals)))
            print('fit b %.4f (true %.4f) rms %.4f n %d rel_b %.4f span %.2f cal %.4f' % (rs.b, (1 if rs.b > 0 else -1)*v/SPAN, rs.rms, len(rs.t), rs.rel_b, rs.span, rs.cal))
            if fc:
                print('fc off %.2f sig %.2f P %.2f P90 %.2f resolved %s n_frames %d sig_T %.2f' % (1000*fc['off'], 1000*fc['off_sig'], 1000*fc['P'], 1000*fc['P90'], fc['resolved'], fc['n_frames'], 1000*fc['sig_T']))
                T = (np.array(rs.q) - rs.a)/rs.b
                dl = [T[i] - sim.ft[sim.displayed(rs.t[i] - d_cap)] - d_cap for i in range(max(0, len(rs.t)-40), len(rs.t)) if 0.05 < rs.p[i] < 0.95]
                off_true = float(np.median(dl)); print('true off (last 40 obs) %.2f  spread %.2f' % (1000*off_true, 1000*np.std(dl)))
                if lk:
                    print('lock', {k: (round(float(v_), 5) if isinstance(v_, (float, np.floating)) else v_) for k, v_ in lk.items() if k != 'k'})
                    # truth for the capture-axis phase: the last frame first seen at t_first; its render time
                    fl = fc['frames'][-1]; kk_true = sim.displayed(fl[2] - d_cap)
                    print('phi %.4f sig %.1f ms | true visible time of last frame %.4f (render %.4f + d_cap) -> phi err %+.1f ms | bracket (%.4f, %.4f]' % (
                        lk['phi'], 1000*lk['phi_sig'], sim.ft[kk_true] + d_cap, sim.ft[kk_true], 1000*(lk['phi'] - sim.ft[kk_true] - d_cap), fl[1] if fl[1] else -1, fl[2]))
                print('frames tail (T-off | bracket lo,hi | n | true ft | true lower-edge | box lo,hi rel. true vis. of last frame [kk dk]):')
                kk_l = lk['k'] if lk else None
                fl = fc['frames'][-1]; kt_last = sim.displayed(fl[2] - d_cap); vis_last = sim.ft[kt_last] + d_cap
                for i in range(max(0, len(fc['frames']) - 16), len(fc['frames'])):
                    f = fc['frames'][i]
                    k = sim.displayed(f[2] - d_cap)
                    extra = ''
                    if kk_l is not None and f[1] is not None:
                        d = (kk_l[i] - kk_l[-1])*lk['P']
                        extra = ' | box %+6.1f %+6.1f [k %d dk %d true dk %.2f]' % (1000*(f[1] - d - vis_last), 1000*(f[2] - d - vis_last), kk_l[i], kk_l[i] - kk_l[-1], (sim.ft[k] - sim.ft[kt_last])/lk['P'])
                    print('   %.4f | %6.1f %6.1f | %d | %.4f | %.1f%s' % (f[0] - fc['off'], 1000*(f[0]-f[2]), 1000*(f[0]-f[1]) if f[1] else -1, f[3], sim.ft[k], 1000*(f[0] - sim.ft[k] - d_cap), extra))
                tn = rs.t[-1]
                print('true frames after t_last:', np.round(sim.ft[(sim.ft > tn - 0.05) & (sim.ft < tn + 0.5)], 4))
                if lk:
                    print('pred frames (capture axis):', [round(lk['T0'] + dj*lk['P'] - fc['off'], 4) for dj in range(0, 14)])
                    print('pred pos (frame domain) :', [round(rs.pos_q(lk['qa'] + lk['qb']*dj), 3) for dj in range(0, 14)])
                    print('pred pos (time domain)  :', [round(rs.pos_at(lk['T0'] + dj*lk['P']), 3) for dj in range(0, 14)])
                    print('true pos at pred frames :', [round(sim.p_true(lk['T0'] + dj*lk['P'] - off_true - d_cap), 3) for dj in range(0, 14)])
            if pressed is not None:
                print('arrival %.4f registered frame %.4f pos %.4f (centre %.4f, err %+.4f)' % (pressed + d_in + sim.jit, treg, preg, 0.5*(zone[0]+zone[1]), preg - 0.5*(zone[0]+zone[1])))
            sys.exit(0)
        if pressed is not None: ag.feedback(pressed, preg + rng.gauss(0, 0.001))
