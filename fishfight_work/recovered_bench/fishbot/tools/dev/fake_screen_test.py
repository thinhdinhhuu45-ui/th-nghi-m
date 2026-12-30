"""End-to-end test of fishbot_lite/fishbot.py's Bot loop on a FAKE SCREEN (no display needed).
The fake screen renders the real spot_ui.jpg bar with the needle painted at a simulated position (triangle wave,
60 Hz frames), registers presses with a 35 ms machine latency, freezes the needle at the registered position for
0.8 s, hides the bar for 1 s between rounds.  Runs in real time: ~5 rounds in < 60 s.
Usage: python3 tools/dev/fake_screen_test.py [rounds]
"""
import sys, os, time, math, random, threading
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LITE = os.path.join(os.path.dirname(ROOT), 'fishbot_lite')
sys.path.insert(0, LITE)
import numpy as np, cv2
from bot.vision import detect
import importlib.util
spec = importlib.util.spec_from_file_location('fishbot_main', os.path.join(LITE, 'fishbot.py')); fb = importlib.util.module_from_spec(spec); spec.loader.exec_module(fb)


class FakeScreen:
    def __init__(self, path, latency=0.035, rng=random.Random(7)):
        self.img0 = cv2.imread(path, cv2.IMREAD_COLOR); self.rng = rng; self.latency = latency
        d = detect(self.img0); assert d['found']
        self.x0, self.x1, self.y0, self.y1 = int(d['bar_x0']), int(d['bar_x1']), int(d['bar_y0']), int(d['bar_y1'])
        self.L = self.y1 - self.y0; self.zone_img = (d['zone_lo'], d['zone_hi'])
        # paint the original needle out: find the dark band around needle_y and interpolate across it
        ny = int(d['needle_y']); V = cv2.cvtColor(self.img0, cv2.COLOR_BGR2HSV)[:, :, 2]
        col = V[:, self.x0 + 2:self.x1 - 1].mean(axis=1)
        ya = ny
        while ya > self.y0 and col[ya - 1] < 90: ya -= 1
        yb = ny
        while yb < self.y1 and col[yb + 1] < 90: yb += 1
        self.band = max(4, yb - ya + 1)
        base = self.img0.copy().astype(np.float32)
        xa, xb = max(0, self.x0 - 8), min(base.shape[1], self.x1 + 9)
        top = base[ya - 2, xa:xb]; bot = base[yb + 2, xa:xb]
        for y in range(ya - 1, yb + 2):
            f = (y - (ya - 2))/float(yb + 2 - (ya - 2)); base[y, xa:xb] = (1 - f)*top + f*bot
        self.base = base.astype(np.uint8)
        self.hidden = self.img0.copy(); self.hidden[self.y0 - 10:self.y1 + 11, self.x0 - 10:self.x1 + 11] = (90, 90, 90)
        self.lock = threading.Lock(); self.log = []
        self.start_round()

    def start_round(self):
        self.t_start = time.perf_counter(); self.v = 1.0 + 0.15*len(self.log); self.phase = self.rng.uniform(0, 2)
        c = self.rng.uniform(0.3, 0.7); self.zone = (c - 0.04, c + 0.04); self.state = 'run'; self.p_frozen = None

    def pos(self, t):
        u = (self.v*(t - self.t_start) + self.phase) % 2.0
        tri = u if u < 1 else 2 - u
        return 0.012 + 0.976*tri

    def displayed(self, t):
        k = math.floor((t - 0.010)*60.0)/60.0                 # 60 Hz frames, 10 ms capture delay
        return self.pos(k)

    def press(self):
        with self.lock:
            if self.state != 'run': return
            t_arr = time.perf_counter() + self.latency
            k = math.ceil(t_arr*60.0)/60.0                     # registered at the first frame after arrival
            p = self.pos(k); hit = self.zone[0] <= p <= self.zone[1]
            self.log.append(dict(hit=hit, p=p, zone=self.zone, t=t_arr - self.t_start))
            self.state = 'frozen'; self.p_frozen = p; self.t_state = time.perf_counter()

    def frame(self):
        with self.lock:
            now = time.perf_counter()
            if self.state == 'run' and now - self.t_start > 7.0:
                self.log.append(dict(hit=False, p=None, zone=self.zone, t=None)); self.state = 'hidden'; self.t_state = now
            if self.state == 'frozen' and now - self.t_state > 0.8: self.state = 'hidden'; self.t_state = now
            if self.state == 'hidden':
                if now - self.t_state > 1.0: self.start_round()
                else: return self.hidden
            p = self.p_frozen if self.state == 'frozen' else self.displayed(now)
        img = self.base.copy()
        yc = int(round(self.y0 + p*self.L)); h = self.band//2
        # green zone edges are part of the gradient in the real UI; here the bar's own zone is fixed by the image,
        # so we tell the bot the image's zone via the picture and simulate the needle only -> use the image zone
        img[max(0, yc - h):yc + h + 1, self.x0 - 4:self.x1 + 5] = (0, 0, 0)
        return img

    def grab(self, region=None):
        f = self.frame()
        if region is None: return f
        L, T, W, H = region
        return np.ascontiguousarray(f[T:T + H, L:L + W])


def main():
    n_rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    scr = FakeScreen(os.path.join(ROOT, 'bench', 'data', 'real', 'spot_ui.jpg'))
    zone_img = scr.zone_img                                             # the image's real green zone
    orig_start = scr.start_round
    def start_round():
        orig_start(); scr.zone = zone_img
    scr.start_round = start_round; scr.zone = zone_img
    bot = fb.Bot(scr.grab, scr.press, 0, 0, log=lambda m: print('  bot:', m))
    t0 = time.perf_counter()
    bot.run(is_on=lambda: True, should_quit=lambda: len(scr.log) >= n_rounds or time.perf_counter() - t0 > 90)
    pressed = [l for l in scr.log if l['p'] is not None]; hits = sum(l['hit'] for l in pressed)
    print('fake screen: %d rounds, %d presses, %d hits; bot tau_hat %.1f ms (true 35 + ~10 capture) ; %.0f s' % (
        len(scr.log), len(pressed), hits, bot.agent.tau_hat_ms, time.perf_counter() - t0))
    for l in scr.log: print('   ', 'HIT ' if l['hit'] else ('miss' if l['p'] is not None else 'nopress'), '' if l['p'] is None else 'p=%.3f zone=%.3f-%.3f t=%.2f' % (l['p'], l['zone'][0], l['zone'][1], l['t']))
    ok = len(pressed) >= n_rounds - 1 and hits >= max(1, len(pressed) - 2)
    print('FAKE SCREEN TEST:', 'PASS' if ok else 'FAIL')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
