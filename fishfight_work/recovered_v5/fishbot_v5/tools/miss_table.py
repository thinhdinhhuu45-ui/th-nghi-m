#!/usr/bin/env python3
"""Miss table by (display mode, round) on the locked simulator, g4 grid. usage: miss_table.py py|c [bin=...] [seeds=1,2] [modes=drops]"""
import sys, os, collections
sys.path.insert(0, '/home/user/fishbot'); sys.path.insert(0, '/home/user/fishbot/tools/dev')
from bench import physics_sim as ps
args = dict(a.split('=', 1) for a in sys.argv[2:] if '=' in a); kind = sys.argv[1]
seeds = [int(x) for x in args.get('seeds', '1,2').split(',')]
modes = tuple(args['modes'].split(',')) if 'modes' in args else ('60', '120', 'drops', 'uncapped')
if kind == 'py':
    from bot import agent as agentmod; fac = agentmod.Agent
else:
    os.environ['CS_CMD'] = args.get('bin', '/home/user/.cache/fftest3') + ' agent'; import cs_agent_proxy as P; fac = P.CsAgent
tab = collections.defaultdict(lambda: [0, 0]); byR = collections.defaultdict(lambda: [0, 0])
for seed in seeds:
    for R in (60, 120, 144, 240):
        for tau in (15, 27.5, 40, 50, 65, 80):
            log = []; ps.run_cell(fac, R, tau, n_matches=10, seed=seed, modes=modes, log=log)
            for e in log:
                k = (e['mode'], e['r']); tab[k][1] += 1; tab[k][0] += (not e['hit']); byR[(e['mode'], R)][1] += 1; byR[(e['mode'], R)][0] += (not e['hit'])
tot = sum(v[1] for v in tab.values()); miss = sum(v[0] for v in tab.values())
print('%s seeds=%s modes=%s: %d/%d hit = %.2f %%' % (args.get('label', kind), seeds, ','.join(modes), tot - miss, tot, 100.0 * (tot - miss) / tot))
print('  misses by (mode, round): ' + '  '.join('%s r%d:%d/%d' % (m, r, v[0], v[1]) for (m, r), v in sorted(tab.items()) if v[0]))
print('  misses by (mode, read Hz): ' + '  '.join('%s@%d:%d' % (m, R, v[0]) for (m, R), v in sorted(byR.items()) if v[0]))
