#!/usr/bin/env python3
"""Rhythm-cue mode on the locked simulator: the C agent plans the zone-centre crossing ~1.3 s ahead (exactly as the exe
does: tau = R + 3*0.4 + 0.06), the beats end at planTc - R, a simulated HUMAN presses at the TOCK with a personal bias
and jitter, the press registers through RoundSim.press (input latency + frame registration), and R is adapted from the
stop position exactly like round_result() in fishfight.c.  Reports hit % per round and R convergence.
usage: human_cue_sim.py [bin=/home/user/.cache/fftest3] [seeds=1,2] [matches=12] [dt=0.40] [vround=1] [gate=1] [refine=1] [human=mean|last]
  dt      beat interval (s);  vround  round-level speed for the long-horizon plan;  gate  confidence gate (P0 0.90, T 5 s)
  refine  ticks follow the latest prediction (tick k at Tlatest - R - (3-k) dt);  human  how the player extrapolates the TOCK"""
import sys, os, random, math, subprocess, collections
sys.path.insert(0, '/home/user/fishbot')
from bench import physics_sim as ps
args = dict(a.split('=', 1) for a in sys.argv[1:] if '=' in a)
BIN = args.get('bin', '/home/user/.cache/fftest3'); seeds = [int(x) for x in args.get('seeds', '1,2').split(',')]; NM = int(args.get('matches', '12'))
BEATS, BEAT_DT, MARGIN = 4, float(args.get('dt', '0.40')), 0.06
VROUND, GATE, REFINE, HUMAN = int(args.get('vround', '1')), int(args.get('gate', '1')), int(args.get('refine', '1')), args.get('human', 'mean')
if GATE: os.environ.update(GATE='1', GATEP0='0.90', GATET='5')
else: os.environ['GATE'] = '0'

class CAgent:
    def __init__(self):
        self.p = subprocess.Popen([BIN, 'agent'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    def cmd(self, s, reply=False):
        self.p.stdin.write(s + '\n'); self.p.stdin.flush()
        return self.p.stdout.readline().strip() if reply else None
    def start_round(self): self.cmd('R')
    def set_zone(self, lo, hi): self.cmd('Z %.9f %.9f' % (lo, hi))
    def set_tau(self, x): self.cmd('S %.6f' % x)
    def set_vround(self, v): self.cmd('V %d' % v)
    def update(self, t, pos):   # %.9f: positions may be numpy floats (repr would give 'np.float64(..)')
        r = float(self.cmd('U %.9f %s' % (t, 'none' if pos is None else '%.9f' % pos), True)); return None if r < 0 else r
    def plan(self):
        f = self.cmd('P', True).split(); return int(f[0]), float(f[1]), float(f[2]), float(f[3]), int(f[4]), float(f[5])
    def close(self): self.cmd('Q'); self.p.wait()

def run(human_bias, human_sd, read_rate, tau_ms, seed, label):
    rng = random.Random(seed); hrng = random.Random(seed * 31 + 7)
    agent = CAgent(); agent.set_vround(VROUND); R = 0.03; tau = tau_ms / 1000.0
    per_round = collections.defaultdict(lambda: [0, 0]); Rtrace = []; errs = []; nSync = 0
    for mi in range(NM):
        mp = ps.MatchParams(rng); mode = ('60', '120', 'drops', 'uncapped')[mi % 4]
        for r in range(mp.rounds):
            d_cap = min(rng.uniform(0.001, 0.008), tau * 0.5); d_in = tau - d_cap
            v, zone = mp.round(r, rng); sim = ps.RoundSim(rng, v, zone, mode, d_cap, d_in)
            agent.start_round(); agent.set_zone(zone[0] + rng.gauss(0, 0.001), zone[1] + rng.gauss(0, 0.001))
            period = 1.0 / read_rate; t = rng.uniform(0, period); prev = None; lastDir = 0
            pend = None; T = None; ticks = []; pressed = None; t_press = None
            while t < ps.T_MAX_PRESS:
                obs = sim.observe(t)
                if obs is not None and prev is not None and abs(obs - prev) >= 0.004: lastDir = 1 if obs > prev else -1
                if obs is not None: prev = obs
                # the exe: full horizon until the cue is latched, then (refine) a shrinking horizon that keeps the same crossing in view
                agent.set_tau(R + (BEATS - 1) * BEAT_DT + MARGIN if pend is None else max(0.0, T - t - 0.15))
                ts = agent.update(t, obs)
                have, planTc, planQc, b, nchg, nextTc = agent.plan()
                if pend is None and ts is not None:
                    pend = (planTc, 0.5 * (zone[0] + zone[1]), b); T = planTc
                elif pend is not None and REFINE and nextTc > 0 and abs(nextTc - T) < 0.10: T = nextTc
                if pend is not None:
                    # cue thread: emits tick k when its (latest) time arrives; resolution = this read period
                    while len(ticks) < BEATS - 1:
                        k = len(ticks); tk = T - R - (BEATS - 1 - k) * BEAT_DT
                        if tk <= t + period: ticks.append(max(tk, t))
                        else: break
                    if len(ticks) == BEATS - 1 and t_press is None:
                        t0, t1, t2 = ticks
                        base = t2 + (t2 - t0) / 2 if HUMAN == 'mean' else t2 + (t2 - t1)
                        t_press = base + human_bias + hrng.gauss(0, human_sd)
                if t_press is not None and t >= t_press:
                    pressed = t_press; break
                t += period * rng.uniform(0.9, 1.1)
            per_round[r][1] += 1
            if pressed is None: continue
            hit, p_reg, t_reg = sim.press(pressed)
            per_round[r][0] += hit
            c = pend[1]; speed = abs(pend[2])
            if speed >= 0.05 and lastDir != 0:
                e = lastDir * (p_reg - c) / speed
                if abs(e) < 0.4:
                    errs.append(1000 * e); de = max(-0.08, min(0.08, e))
                    g = 0.6 if nSync < 2 else (0.4 if nSync < 6 else 0.25); nSync += 1
                    R = max(-0.10, min(0.30, R + g * de))
            Rtrace.append(R)
    agent.close()
    tot = sum(v[0] for v in per_round.values()); n = sum(v[1] for v in per_round.values())
    med = sorted(errs)[len(errs) // 2] if errs else 0
    print('%-34s %4d/%-4d = %5.1f %%  per round: %s | R: start +30 -> end %+.0f ms (after 10 rounds %+.0f) | median press error %+.0f ms' % (
          label, tot, n, 100.0 * tot / n, ' '.join('r%d:%3.0f%%' % (r, 100.0 * v[0] / v[1]) for r, v in sorted(per_round.items())),
          1000 * R, 1000 * (Rtrace[9] if len(Rtrace) > 9 else R), med))
    return tot, n

print('human rhythm-cue simulation (locked RoundSim, C agent %s)  dt=%.2f vround=%d gate=%d refine=%d human=%s' % (BIN, BEAT_DT, VROUND, GATE, REFINE, HUMAN))
grand = [0, 0]
for seed in seeds:
    for bias, sd, lab in ((0.0, 0.0, 'ideal human (sd 0, bias 0)'), (-0.040, 0.020, 'good player  (sd 20 ms, bias -40)'), (+0.030, 0.035, 'casual player (sd 35 ms, bias +30)'), (-0.080, 0.050, 'slow/early    (sd 50 ms, bias -80)')):
        for R_, tau_ in ((60, 40), (144, 27.5)):
            h, n = run(bias, sd, R_, tau_, seed, '%s @%dHz t%.0f s%d' % (lab, R_, tau_, seed)); grand[0] += h; grand[1] += n
print('ALL %d/%d = %.1f %%' % (grand[0], grand[1], 100.0 * grand[0] / grand[1]))
