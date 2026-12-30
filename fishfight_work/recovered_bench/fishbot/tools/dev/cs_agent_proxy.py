"""Drive the C# Agent (compiled test harness) from the Python physics sim through a pipe."""
import subprocess, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
from bench import physics_sim as ps
ENV = dict(os.environ, DOTNET_ROOT='/home/user/.cache/dotnet')
class CsAgent:
    def __init__(self):
        self.p = subprocess.Popen(os.environ['CS_CMD'].split() if os.environ.get('CS_CMD') else ['/home/user/.cache/dotnet/dotnet', os.environ.get('CS_DLL', '/home/user/.cache/cstest/out/cstest.dll'), 'agent'],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1, env=dict(os.environ, DOTNET_ROOT='/home/user/.cache/dotnet'))
    def start_match(self): pass
    def start_round(self): self.p.stdin.write('R\n')
    def set_zone(self, lo, hi): self.p.stdin.write('Z %.9f %.9f\n' % (lo, hi))
    def update(self, t, pos):
        self.p.stdin.write('U %.9f %s\n' % (t, 'none' if pos is None else '%.9f' % pos)); self.p.stdin.flush()
        ts = float(self.p.stdout.readline())
        return None if ts < 0 else ts
    def feedback(self, ts, p_reg): self.p.stdin.write('F %.9f %.9f\n' % (ts, p_reg))
    @property
    def tau_hat_ms(self):
        self.p.stdin.write('T\n'); self.p.stdin.flush(); return float(self.p.stdout.readline())
    def close(self):
        try: self.p.stdin.write('Q\n'); self.p.stdin.flush(); self.p.wait(timeout=5)
        except Exception: self.p.kill()
def run(nm=10, seed=1):
    tot=0; hits=0; orc=0; agents=[]
    def factory():
        a = CsAgent(); agents.append(a); return a
    for R in (60, 120, 144, 240):
        for tau in (15, 27.5, 40, 50, 65, 80):
            st = ps.run_cell(factory, R, tau, n_matches=nm, seed=seed)
            tot += st['rounds']; hits += st['hits']; orc += st['oracle']
            agents[-1].close()
    print('C# agent: %d/%d = %.2f%%  (oracle %.2f%%)  seed %d' % (hits, tot, 100*hits/tot, 100*orc/tot, seed)); return hits, tot
if __name__ == '__main__':
    H=T=0
    for seed in [int(s) for s in sys.argv[1:]] or [1]:
        h, t = run(10, seed); H += h; T += t
    print('TOTAL C# agent %d/%d = %.2f%%' % (H, T, 100*H/T))
