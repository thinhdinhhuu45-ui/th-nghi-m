"""Small physics grid: python3 tools/dev/simgrid.py [matches] [seed]  -> per (R,tau,mode) hit rates"""
import sys, os, time, random; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import numpy as np
from bench import physics_sim as ps
from bot.agent import Agent
nm = int(sys.argv[1]) if len(sys.argv) > 1 else 4; seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
rates = [30, 60, 120, 240, 500]; taus = [5, 27.5, 50, 80]
modes = ('60', '120', 'drops', 'uncapped')
t0 = time.time(); tot = dict(r=0, h=0, o=0, np_=0); per_mode = {m: [0, 0] for m in modes}; worst = []
for R in rates:
    row = []
    for tau in taus:
        s = ps.run_cell(Agent, R, tau, n_matches=nm, seed=seed + int(R*7 + tau*3), modes=modes)
        log = []; 
        rate = s['hits']/s['rounds']; row.append(rate); tot['r'] += s['rounds']; tot['h'] += s['hits']; tot['o'] += s['oracle']; tot['np_'] += s['no_press']
        worst.append((rate, R, tau))
    print('R=%4d  ' % R + '  '.join('%.3f' % x for x in row), flush=True)
# per-mode breakdown with a separate run (log) on the central cell
for R, tau in ((60, 27.5), (240, 50), (30, 80), (500, 5)):
    log = []; ps.run_cell(Agent, R, tau, n_matches=nm, seed=seed + 99, modes=modes, log=log)
    print('  R=%d tau=%.1f per-mode: ' % (R, tau) + '  '.join('%s %.3f' % (m, np.mean([l['hit'] for l in log if l['mode'] == m])) for m in modes) +
          '   per-round: ' + ' '.join('%.3f' % np.mean([l['hit'] for l in log if l['r'] == r]) for r in range(5)))
print('mean hit %.4f  oracle %.4f  no_press %.4f  rounds %d  (%.0fs)' % (tot['h']/tot['r'], tot['o']/tot['r'], tot['np_']/tot['r'], tot['r'], time.time()-t0))
print('worst cells', sorted(worst)[:3])
