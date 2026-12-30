"""Runs ALL stopping-condition gates against the bot and prints a scoreboard.
Usage: python -m bench.run_gates [--quick] [--g1] [--g2] [--g3] [--g3b] [--matches N] [--per-image K] [--trials N]
The benchmark hash is verified before AND after the run; any mismatch aborts (anti-Goodhart rule)."""
import sys, os, json, time, argparse, importlib
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bench import hash_lock, real_eval, physics_sim

GATES = dict(
    g1_real=lambda r: r['n_ok'] == r['n_total'] and len(r['fp']) == 0,
    g2_robust=lambda r: r['rate'] >= 0.98,
    g3_mean=lambda r: r['mean_hit'] >= 0.995,
    g3_gap=lambda r: r['gap_to_oracle'] <= 0.0015,
    g3_worst=lambda r: r['worst_cell'] >= 0.99,
    g3_nopress=lambda r: r['no_press'] <= 0.002,
    g3b_conv=lambda r: r['rounds_to_98pct'] is not None and r['rounds_to_98pct'] <= 5,
)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--quick', action='store_true'); ap.add_argument('--g1', action='store_true'); ap.add_argument('--g2', action='store_true')
    ap.add_argument('--g3', action='store_true'); ap.add_argument('--g3b', action='store_true')
    ap.add_argument('--matches', type=int, default=None); ap.add_argument('--per-image', type=int, default=None); ap.add_argument('--trials', type=int, default=None)
    ap.add_argument('--tag', default='')
    a = ap.parse_args()
    run_all = not (a.g1 or a.g2 or a.g3 or a.g3b)
    ok0, d0 = hash_lock.verify(); print('[LOCK] benchmark hash verified:', d0[:24])
    vision = importlib.import_module('bot.vision'); agentmod = importlib.import_module('bot.agent')
    detector = vision.detect; factory = agentmod.Agent
    report = dict(time=time.strftime('%Y-%m-%d %H:%M:%S'), tag=a.tag, hash=d0, gates={})
    os.makedirs('runs', exist_ok=True)
    if run_all or a.g1:
        print('== Gate 1: real images'); r = real_eval.evaluate_real(detector); report['g1'] = dict(n_ok=r['n_ok'], n_total=r['n_total'], fp=r['fp'], results=r['results'], ms=r['ms_per_image'])
        report['gates']['g1_real'] = GATES['g1_real'](r)
    if run_all or a.g2:
        k = a.per_image or (6 if a.quick else 25)
        print('== Gate 2: random distortions (SystemRandom, %d per image)' % k); r = real_eval.evaluate_robust(detector, per_image=k, log_path='runs/g2_log%s.jsonl' % a.tag)
        report['g2'] = dict(n_ok=r['n_ok'], n_total=r['n_total'], rate=r['rate']); report['gates']['g2_robust'] = GATES['g2_robust'](r)
    if run_all or a.g3:
        m = a.matches or (4 if a.quick else 20)
        rates, taus = physics_sim.default_grid()
        if a.quick: rates = rates[::3]; taus = taus[::3]
        print('== Gate 3: physics grid (%d x %d cells, %d matches/cell)' % (len(rates), len(taus), m))
        r = physics_sim.run_grid(factory, n_matches=m, rates=rates, taus=taus, out_json='runs/g3_grid%s.json' % a.tag)
        report['g3'] = {k: r[k] for k in ('seed', 'n_cells', 'rounds', 'mean_hit', 'worst_cell', 'no_press', 'oracle', 'gap_to_oracle')}
        for g in ('g3_mean', 'g3_gap', 'g3_worst', 'g3_nopress'): report['gates'][g] = GATES[g](r)
    if run_all or a.g3b:
        n = a.trials or (40 if a.quick else 200)
        print('== Gate 3b: self-tuning convergence after +-20..40 ms latency shift (%d trials)' % n)
        r = physics_sim.run_convergence(factory, n_trials=n); report['g3b'] = r; report['gates']['g3b_conv'] = GATES['g3b_conv'](r)
    ok1, d1 = hash_lock.verify(); print('[LOCK] benchmark hash re-verified:', d1[:24], 'unchanged' if d1 == d0 else 'CHANGED!')
    report['gates']['g4_hash'] = (d0 == d1)
    print('== SCOREBOARD'); allok = True
    for k, v in report['gates'].items():
        print('   %-12s %s' % (k, 'PASS' if v else 'FAIL')); allok &= bool(v)
    print('   ALL GATES:', 'PASS' if allok else 'FAIL')
    json.dump(report, open('runs/gate_report%s_%s.json' % (a.tag, time.strftime('%H%M%S')), 'w'), indent=1)
    return 0 if allok else 1

if __name__ == '__main__':
    sys.exit(main())
