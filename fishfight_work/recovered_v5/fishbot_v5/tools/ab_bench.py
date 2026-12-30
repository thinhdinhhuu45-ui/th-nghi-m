#!/usr/bin/env python3
"""A/B harness on the LOCKED bench (bench/physics_sim.run_cell is called unchanged).

usage: ab_bench.py AGENT [grid=g4|sub] [seeds=1,2,3,4] [matches=N] [outlier=P] [fpsdrop=1] [dedup=1]
                         [taushift=M,R,DMS] [bin=/path/to/fftest] [label=...]
AGENT: py  -> /home/user/fishbot/bot/agent.py  (baseline a82, Python)
       c   -> native agent through the stdin protocol (bin=... default /home/user/.cache/fftest)
Wrappers emulate extra live-loop conditions on top of the bench's own 1 % dropped reads / 0.5 % wild reads:
  outlier=P   extra wild reads with probability P per read (single-sample noise test)
  fpsdrop=1   after 1.0 s in a round every 2nd read is dropped (reader rate halves mid-round)
  dedup=1     emulate the exe's compositor-frame dedup (same position -> skip; min spacing 4 ms)
  taushift=M,R,DMS  latency jumps by DMS ms from match M round R (per-round hit trace is printed)
"""
import sys, os, time, random
sys.path.insert(0, '/home/user/fishbot'); sys.path.insert(0, '/home/user/fishbot/tools/dev')
from bench import physics_sim as ps

args = dict(a.split('=', 1) for a in sys.argv[2:] if '=' in a)
kind = sys.argv[1]
grid = args.get('grid', 'g4')
seeds = [int(x) for x in args.get('seeds', '1,2,3,4').split(',')]
outlier = float(args.get('outlier', '0')); fpsdrop = args.get('fpsdrop') == '1'; dedup = args.get('dedup') == '1'
taushift = tuple(float(x) for x in args['taushift'].split(',')) if 'taushift' in args else None
if taushift: taushift = (int(taushift[0]), int(taushift[1]), taushift[2])
if grid == 'g4': rates, taus, nm = (60, 120, 144, 240), (15, 27.5, 40, 50, 65, 80), 10
elif grid == 'sub': rates, taus, nm = (30, 60, 120, 240, 500), (5, 27.5, 50, 80), 4
elif grid == 'fps': rates, taus, nm = (30, 45, 60, 90, 120, 240, 500), (27.5, 50), 6
else: raise SystemExit('grid?')
nm = int(args.get('matches', nm))

if kind == 'py':
    from bot import agent as agentmod
    def base_factory(): return agentmod.Agent()
elif kind == 'c':
    os.environ['CS_CMD'] = args.get('bin', '/home/user/.cache/fftest') + ' agent'
    import cs_agent_proxy as P
    def base_factory(): return P.CsAgent()
else: raise SystemExit('agent?')

class Wrap:
    """applies the optional live-loop emulations around any agent"""
    def __init__(self, a, rng):
        self.a = a; self.rng = rng; self.n_upd = 0; self.t_cpu = 0.0
    def start_match(self): self.a.start_match()
    def start_round(self):
        self.a.start_round(); self.prev = object(); self.tlast = -1; self.k = 0
    def set_zone(self, lo, hi): self.a.set_zone(lo, hi)
    def update(self, t, pos):
        self.k += 1
        if fpsdrop and t > 1.0 and (self.k & 1): return None
        if outlier > 0 and pos is not None and self.rng.random() < outlier: pos = self.rng.uniform(0, 1)
        if dedup:
            if pos is not None and pos == self.prev: return None
            if self.tlast >= 0 and t - self.tlast < 0.004: return None
            self.prev = pos; self.tlast = t
        t0 = time.perf_counter(); r = self.a.update(t, pos); self.t_cpu += time.perf_counter() - t0; self.n_upd += 1
        return r
    def feedback(self, ts, p): self.a.feedback(ts, p)
    def close(self):
        if hasattr(self.a, 'close'): self.a.close()

label = args.get('label', kind)
t_start = time.time(); tot = dict(rounds=0, hits=0, no_press=0, oracle=0); perR = {}; cpu = [0.0, 0]
trace = []
for seed in seeds:
    for R in rates:
        for tau in taus:
            wraps = []
            def fac():
                w = Wrap(base_factory(), random.Random(seed * 7919 + R * 31 + int(tau * 10))); wraps.append(w); return w
            log = [] if taushift else None
            st = ps.run_cell(fac, R, tau, n_matches=nm, seed=seed, tau_shift=taushift, log=log)
            for k in tot: tot[k] += st[k]
            p = perR.setdefault(R, [0, 0]); p[0] += st['hits']; p[1] += st['rounds']
            for w in wraps: cpu[0] += w.t_cpu; cpu[1] += w.n_upd; w.close()
            if log is not None: trace.extend((seed, R, tau, e['m'], e['r'], e['hit']) for e in log)
print('%-26s grid=%s seeds=%s matches=%d%s%s%s' % (label, grid, ','.join(map(str, seeds)), nm,
      ' outlier=%.3f' % outlier if outlier else '', ' fpsdrop' if fpsdrop else '', ' dedup' if dedup else ''))
print('  TOTAL %d/%d = %.2f %%   no-press %d   oracle %.2f %%   per R: %s   agent cpu %.0f us/update   wall %.0f s' % (
      tot['hits'], tot['rounds'], 100.0 * tot['hits'] / tot['rounds'], tot['no_press'], 100.0 * tot['oracle'] / tot['rounds'],
      '  '.join('%d:%.2f' % (R, 100.0 * v[0] / v[1]) for R, v in sorted(perR.items())),
      1e6 * cpu[0] / max(1, cpu[1]), time.time() - t_start))
if taushift:
    m0, r0, _ = taushift
    before = [h for (_, _, _, m, r, h) in trace if (m, r) < (m0, r0)]
    after = {}
    for (_, _, _, m, r, h) in trace:
        if (m, r) >= (m0, r0):
            idx = (m - m0) * 5 + (r - r0); after.setdefault(idx, []).append(h)
    print('  tau shift %+.0f ms at match %d round %d: before %.2f %% | rounds after shift: %s' % (
          taushift[2], m0, r0, 100.0 * sum(before) / max(1, len(before)),
          ' '.join('#%d %.0f%%' % (i, 100.0 * sum(v) / len(v)) for i, v in sorted(after.items())[:8])))
