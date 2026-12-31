#!/usr/bin/env python3
"""Needle-speed check driven by the real TikTok footage (30/12/2026): the clips show round speeds of ~1.2-1.9 bar/s,
above the locked bench's round-1 range v0 = 0.55..1.0 bar/s.  This runs the UNCHANGED bench simulator with only the
round-1 speed range overridden (MatchParams.v0), native agent through the stdin protocol.  The locked bench files are
not modified (monkeypatch in this process only).
usage: video_speed_bench.py bin=/path/fftest v0=1.0,1.5 [seeds=1,2] [label=...]"""
import sys, os, time, random
sys.path.insert(0, '/home/user/fishbot'); sys.path.insert(0, '/home/user/fishbot/tools/dev')
from bench import physics_sim as ps
args = dict(a.split('=', 1) for a in sys.argv[1:] if '=' in a)
lo, hi = (float(x) for x in args.get('v0', '0.55,1.0').split(','))
seeds = [int(x) for x in args.get('seeds', '1,2').split(',')]
os.environ['CS_CMD'] = args.get('bin', '/home/user/.cache/fftest3') + ' agent'
import cs_agent_proxy as P
_orig = ps.MatchParams.__init__
def _patched(self, rng):
    _orig(self, rng); self.v0 = lo + (self.v0 - 0.55) / 0.45 * (hi - lo)     # same random draw, mapped onto the new range
ps.MatchParams.__init__ = _patched
rates, taus, nm = (60, 120, 144, 240), (15, 27.5, 40, 50, 65, 80), 10
tot = dict(rounds=0, hits=0, no_press=0, oracle=0); perR = {}; per_round = {}
t0 = time.time()
for seed in seeds:
    for R in rates:
        for tau in taus:
            agents = []
            def fac():
                a = P.CsAgent(); agents.append(a); return a
            log = []
            st = ps.run_cell(fac, R, tau, n_matches=nm, seed=seed, log=log)
            for k in tot: tot[k] += st[k]
            p = perR.setdefault(R, [0, 0]); p[0] += st['hits']; p[1] += st['rounds']
            for e in log:
                q = per_round.setdefault(e['r'], [0, 0]); q[0] += int(e['hit']); q[1] += 1
            for a in agents: a.close()
print('%s v0=%.2f..%.2f bar/s  seeds=%s' % (args.get('label', 'C'), lo, hi, ','.join(map(str, seeds))))
print('  TOTAL %d/%d = %.2f %%  no-press %d  oracle %.2f %%  per R: %s  per round: %s  wall %.0f s' % (
      tot['hits'], tot['rounds'], 100.0 * tot['hits'] / tot['rounds'], tot['no_press'], 100.0 * tot['oracle'] / tot['rounds'],
      ' '.join('%d:%.2f' % (R, 100.0 * v[0] / v[1]) for R, v in sorted(perR.items())),
      ' '.join('r%d:%.1f' % (r + 1, 100.0 * v[0] / v[1]) for r, v in sorted(per_round.items())), time.time() - t0))
