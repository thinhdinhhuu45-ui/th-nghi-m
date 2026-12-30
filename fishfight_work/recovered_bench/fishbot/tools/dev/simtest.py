"""Quick physics checks: python3 tools/dev/simtest.py R TAU [matches] [seed]"""
import sys, os, time; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from bench import physics_sim
from bot.agent import Agent
R = int(sys.argv[1]); tau = float(sys.argv[2]); n = int(sys.argv[3]) if len(sys.argv) > 3 else 8; seed = int(sys.argv[4]) if len(sys.argv) > 4 else 1
log = []
t0 = time.time()
s = physics_sim.run_cell(Agent, R, tau, n_matches=n, seed=seed, log=log)
print('R=%d tau=%.1f  hits %d/%d = %.1f%%  oracle %d  no_press %d  (%.1fs)' % (R, tau, s['hits'], s['rounds'], 100*s['hits']/s['rounds'], s['oracle'], s['no_press'], time.time()-t0))
for l in log:
    if not l['hit'] or '-v' in sys.argv:
        print('  m%d r%d %-8s v=%.2f w=%.3f hit=%d press=%s t=%s p_reg=%s oracle=%d tau_hat=%.1f' % (l['m'], l['r'], l['mode'], l['v'], l['w'], l['hit'], l['pressed'], l['t_press'], l['p_reg'], l['oracle'], l['tau_hat_ms'] or -1))
