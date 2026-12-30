import sys, os; sys.path.insert(0, os.path.dirname(__file__)); sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
import lite_ref as L
from bench import physics_sim as ps
def run(nm=6, seed=1, verbose=True):
    tot=0; hits=0; orc=0; miss=[]
    for R in (60, 120, 144, 240):
        for tau in (15, 27.5, 40, 50, 65, 80):
            lg=[]
            st = ps.run_cell(lambda: L.AgentLite(), R, tau, n_matches=nm, seed=seed, log=lg)
            tot += st['rounds']; hits += st['hits']; orc += st['oracle']
            miss += [(R, tau, e['m'], e['r'], e['mode'], e['v'], e['w'], e['pressed'], e['oracle'], round(float(e['tau_hat_ms'] or 0), 1)) for e in lg if not e['hit']]
    if verbose:
        for m in miss: print('  miss', m)
    print('lite agent: %d/%d = %.2f%%  (oracle %.2f%%)  misses %d' % (hits, tot, 100*hits/tot, 100*orc/tot, len(miss)))
if __name__ == '__main__':
    run(verbose='-v' in sys.argv)
