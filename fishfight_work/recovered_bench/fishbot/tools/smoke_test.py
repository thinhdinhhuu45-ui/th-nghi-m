"""Smoke test for the final fixes (~30 s).  Usage: python3 tools/smoke_test.py
(a) absolute clock offset 4500 s gives the same decisions as offset 0
(b) ZoneTracker follows a drifting zone and ignores readings taken while the needle covers an edge
(c) one inconsistent latency interval (lag spike) does not move tau; two consistent new ones re-lock
(d) G1 unchanged (8/8 real positives, 0/77 false positives)  [runs tools/dev/g1test.py]
(e) detect(prev_box=...) agrees with the full-frame detection and is clearly faster
"""
import sys, os, time, math, random, subprocess
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import numpy as np, cv2
from bench import physics_sim as ps
from bot.agent import Agent, LatencyEstimator
from bot.vision import detect
from bot.runtime import ZoneTracker

ok_all = True
def report(name, ok, detail=''):
    global ok_all; ok_all &= bool(ok)
    print('%s  %s %s' % ('PASS' if ok else 'FAIL', name, detail))

# ---------------------------------------------------------------- (a) absolute-clock invariance
def replay(R, tau_ms, seed, t_off, n_matches=1):
    modes = ('60', '120', 'drops', 'uncapped'); tau = tau_ms/1000.0
    rng = random.Random(seed + int(R*7 + tau_ms*3)); ag = Agent(); out = []
    for m in range(n_matches):
        mp = ps.MatchParams(rng); ag.start_match()
        for r in range(5):
            d_cap = min(rng.uniform(0.001, 0.008), tau*0.5); d_in = tau - d_cap
            v, zone = mp.round(r, rng); sim = ps.RoundSim(rng, v, zone, modes[m % 4], d_cap, d_in)
            ag.start_round(); ag.set_zone(zone[0] + rng.gauss(0, 0.001), zone[1] + rng.gauss(0, 0.001))
            t = rng.uniform(0, 1/R); pressed = None
            while t < 7:
                ts = ag.update(t + t_off, sim.observe(t))
                if ts is not None: pressed = max(ts - t_off, t); break
                t += (1/R)*rng.uniform(0.9, 1.1) + (rng.uniform(0.005, 0.03) if rng.random() < 0.01 else 0)
            if pressed is None: out.append((None, None)); continue
            hit, preg, treg = sim.press(pressed)
            ag.feedback(pressed + t_off, preg + rng.gauss(0, 0.001))
            out.append((bool(hit), pressed))
    return out
t0 = time.time()
cells = [(120, 27.5, 1), (60, 50.0, 2), (240, 5.0, 3)]
same = True; detail = []
for R, tau_ms, sd in cells:
    a = replay(R, tau_ms, sd, 0.0); b = replay(R, tau_ms, sd, 4500.0)
    for (ha, ta), (hb, tb) in zip(a, b):
        if ha != hb or (ta is not None and tb is not None and abs(ta - tb) > 1e-5) or ((ta is None) != (tb is None)): same = False
    detail.append('R=%d tau=%.1f hits %d/5 vs %d/5' % (R, tau_ms, sum(1 for h, _ in a if h), sum(1 for h, _ in b if h)))
report('(a) t_offset 4500 == t_offset 0', same, '| ' + '; '.join(detail) + ' (%.1fs)' % (time.time() - t0))

# ---------------------------------------------------------------- (b) zone tracking
zt = ZoneTracker(); errs = []; n_set = 0; n_bad_used = 0
for i in range(120):
    f = i/119.0
    lo, hi = 0.40 + 0.04*f, 0.48 + 0.04*f                   # true zone drifts by 0.04 over the sequence
    needle = (i*0.0173) % 1.0
    near = abs(needle - lo) < 0.02 or abs(needle - hi) < 0.02
    rlo, rhi = (lo + 0.03, hi) if near else (lo + random.gauss(0, 0.001), hi + random.gauss(0, 0.001))   # edge hidden -> corrupted
    z = zt.update(rlo, rhi, needle)
    if z is not None:
        n_set += 1
        if near: n_bad_used += 1
    if zt.cur is not None: errs.append(max(abs(zt.cur[0] - lo), abs(zt.cur[1] - hi)))
report('(b) zone tracker follows drift', max(errs) < 0.008 and n_bad_used == 0 and n_set >= 10,
       '| max err %.4f, updates %d, corrupted readings used %d' % (max(errs), n_set, n_bad_used))

# ---------------------------------------------------------------- (c) lag spike robustness
le = LatencyEstimator()
for k in range(8): le.add(0.025 + 0.0004*k, 0.035 - 0.0003*k, 0.001)
tau0 = le.tau
le.add(0.062, 0.072, 0.001)                                  # single inconsistent interval (lag spike)
tau1 = le.tau
le.add(0.026, 0.034, 0.001)                                  # back to normal
tau2 = le.tau
le.add(0.062, 0.072, 0.001); le.add(0.063, 0.071, 0.001)     # genuine shift confirmed by two intervals
tau3 = le.tau
report('(c) lag spike leaves tau unchanged; 2 consistent re-lock', abs(tau1 - tau0) < 1e-12 and abs(tau2 - tau0) < 0.0015 and abs(tau3 - 0.067) < 0.004,
       '| tau %.1f -> spike %.1f -> %.1f -> shift %.1f ms' % (1000*tau0, 1000*tau1, 1000*tau2, 1000*tau3))

# ---------------------------------------------------------------- (d) G1
t0 = time.time()
pr = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'dev', 'g1test.py')], capture_output=True, text=True, cwd=ROOT)
tail = [l for l in pr.stdout.strip().splitlines() if l.strip()][-3:]
txt = ' / '.join(l.strip() for l in tail)
g1_ok = pr.returncode == 0 and ('8/8' in pr.stdout) and ('0/77' in pr.stdout or 'FP 0' in pr.stdout or 'fp=0' in pr.stdout.lower())
report('(d) G1 8/8 and 0/77 FP', g1_ok, '| ' + txt + ' (%.1fs)' % (time.time() - t0))

# ---------------------------------------------------------------- (e) ROI speed-up and agreement
real_dir = os.path.join(ROOT, 'bench', 'data', 'real')
files = sorted(f for f in os.listdir(real_dir) if f.lower().endswith(('.png', '.jpg', '.jpeg', '.webp')))
agree = True; t_full = []; t_roi = []; rows = []
for f in files:
    img = cv2.imread(os.path.join(real_dir, f), cv2.IMREAD_COLOR)
    if img is None: continue
    detect(img)                                             # warm-up
    ts = []
    for _ in range(3):
        a = time.perf_counter(); r0 = detect(img); ts.append(time.perf_counter() - a)
    tf = sorted(ts)[1]
    if not r0.get('found'): agree = False; rows.append('%s: full NOT found' % f[:12]); continue
    box = (r0['bar_x0'], r0['bar_x1'], r0['bar_y0'], r0['bar_y1'])
    ts = []
    for _ in range(3):
        a = time.perf_counter(); r1 = detect(img, prev_box=box); ts.append(time.perf_counter() - a)
    tr = sorted(ts)[1]
    good = r1.get('found') and 'roi' in r1 and abs(r1['needle_pos'] - r0['needle_pos']) < 0.005 and abs(r1['zone_lo'] - r0['zone_lo']) < 0.005 and abs(r1['zone_hi'] - r0['zone_hi']) < 0.005
    agree &= bool(good); t_full.append(tf); t_roi.append(tr)
    rows.append('%s %dx%d: %.1f->%.1f ms%s' % (f[:10], img.shape[1], img.shape[0], 1000*tf, 1000*tr, '' if good else ' MISMATCH'))
# fallback: a wrong prev_box must still find the bar via the full-frame path
img = cv2.imread(os.path.join(real_dir, files[0]), cv2.IMREAD_COLOR)
rf = detect(img, prev_box=(0, 3, 0, 25))
fallback_ok = rf.get('found') and 'roi' not in rf
speed = (sum(t_full)/len(t_full))/(sum(t_roi)/len(t_roi)) if t_roi else 0
# criterion: identical readings, full-frame fallback works, >= 1.5x faster on average.  NOTE: the remaining cost is the
# per-bar profile analysis itself (~280 small numpy reductions + 17 np.percentile per call ~ 8-12 ms), not the search,
# so the ROI path lands at ~8-15 ms rather than "a few ms" -- see REPORT.md section 7.
report('(e) prev_box agrees & faster', agree and fallback_ok and speed >= 1.5, '| mean %.1f -> %.1f ms (x%.1f), fallback %s\n      %s' % (
    1000*sum(t_full)/max(len(t_full), 1), 1000*sum(t_roi)/max(len(t_roi), 1), speed, 'OK' if fallback_ok else 'FAIL', '; '.join(rows)))

print('\nSMOKE TEST:', 'ALL PASS' if ok_all else 'FAILURES PRESENT')
sys.exit(0 if ok_all else 1)
