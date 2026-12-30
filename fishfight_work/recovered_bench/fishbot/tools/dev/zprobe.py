"""Zone-edge probe: isolates the photometric problem (GT bar geometry + GT needle are given).

  python3 tools/dev/zprobe.py gen SEED PER            -> data/dev/zprobe_SEED.pkl  (seeded bench.augment distortions)
  python3 tools/dev/zprobe.py eval PKL [PKL ...]      -> pass rates of: baseline hue-45 crossing, ORACLE inversion
                                                        (true photometric params), learned calibrator (bot/photocal)
"""
import sys, os, json, pickle, random, zlib
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, ROOT)
import cv2, numpy as np
from collections import Counter
from bench import augment
from bot import photocal

# ------------------------------------------------------------------------------------------------ generation
def gen(seed, per):
    gt = json.load(open(os.path.join(ROOT, 'bench/data/real_gt.json')))
    rows = []
    for name, g in gt.items():
        img = cv2.imread(os.path.join(ROOT, 'bench/data/real', name))
        rng = random.Random(seed*1000 + zlib.crc32(name.encode()) % 997)
        for i in range(per):
            d, g2, desc = augment.distort(img, g, rng)
            x0, x1 = g2['bar_x']; y0, y1 = g2['bar_y']
            xi0 = int(round(x0)); xi1 = int(round(x1)); w = xi1 - xi0 + 1
            cx0 = xi0 + w//4; cx1 = max(cx0+1, xi1 - w//4)
            yi0 = max(0, int(np.floor(y0)) - 3); yi1 = min(d.shape[0]-1, int(np.ceil(y1)) + 3)
            sub = d[yi0:yi1+1, cx0:cx1+1].astype(np.float32)
            med = np.median(sub, axis=1); p80 = np.percentile(sub, 80, axis=1); p20 = np.percentile(sub, 20, axis=1)
            ol = []
            for xa, xb in ((xi0-4, xi0-1), (xi1+2, xi1+5)):
                if xa >= 0 and xb < d.shape[1]: ol.append(np.median(d[int(y0)+5:int(y1)-5, xa:xb+1].reshape(-1, 3).astype(np.float32), axis=0))
            rows.append(dict(name=name, i=i, desc=desc, gt=g2, yoff=yi0, med=med, p80=p80, p20=p20, outline=ol))
    out = os.path.join(ROOT, 'data/dev/zprobe_%d.pkl' % seed)
    pickle.dump(rows, open(out, 'wb')); print('saved', out, len(rows))

# ------------------------------------------------------------------------------------------------ zone logic
def runs(mask):
    out = []; a = None
    for i, v in enumerate(mask):
        if v and a is None: a = i
        if not v and a is not None: out.append((a, i-1)); a = None
    if a is not None: out.append((a, len(mask)-1))
    return out

def needle_band(V, top, needle_y, L):
    c = int(round(needle_y - top)); a = max(0, c - int(0.03*L) - 1); b = min(len(V)-1, c + int(0.03*L) + 1)
    if b <= a: return (c, c)
    ref = np.percentile(V[max(0, a-10):b+10], 80); dark = np.where(V[a:b+1] < 0.5*ref)[0]
    return (a + int(dark.min()), a + int(dark.max())) if len(dark) else (c, c)

def green_run(h, s, nb, L):
    green = (h >= 45) & (h <= 95) & (s >= 0.25)
    green[max(0, nb[0]):nb[1]+1] = False
    gr = [r for r in runs(green) if r[1]-r[0]+1 >= max(2, 0.012*L)]
    if not gr: return None
    mg = []
    for r in gr:
        if mg and r[0]-mg[-1][1]-1 <= (nb[1]-nb[0]+1)+3 and mg[-1][1] < nb[0] and nb[1] < r[0]+2: mg[-1] = (mg[-1][0], r[1])
        else: mg.append(r)
    return max(mg, key=lambda r: r[1]-r[0])

def zone_from_canon(can, top, bot, needle_y, L, nb=None):
    """hue-45 crossing on (source-unit) rows; returns (ztop_row, zbot_row) in image row coordinates."""
    h, s = photocal.hue_sat(can)
    if nb is None: nb = needle_band(can.max(axis=1), top, needle_y, L)
    gr = green_run(h, s, nb, L)
    if gr is None: return None
    ga, gb = gr
    def cross(i_in, i_out):
        a, b = h[i_out], h[i_in]
        if b == a: return 0.5*(i_in+i_out)
        f = (45.0 - a)/(b - a); f = min(max(f, 0.0), 1.0); return i_out + f*(i_in - i_out)
    inn = lambda y: nb[0]-1 <= y <= nb[1]+1
    n = len(h)
    zt = cross(ga, ga-1)+0.5 if (ga-1 >= 0 and not inn(ga-1)) else (0.5*(nb[0]+nb[1])+0.5 if ga-1 >= 0 else float(ga))
    zb = cross(gb, gb+1)+0.5 if (gb+1 < n and not inn(gb+1)) else (0.5*(nb[0]+nb[1])+0.5 if gb+1 < n else float(gb+1))
    return top + zt - 0.5, top + zb - 0.5

def rough_zone(med, dh, nb, L):
    un = photocal.unrotate(med, dh); h, s = photocal.hue_sat(un)
    green = (h >= 40) & (h <= 95) & (s >= 0.2); green[max(0, nb[0]):nb[1]+1] = False
    gr = [r for r in runs(green) if r[1]-r[0]+1 >= max(2, 0.012*L)]
    if not gr: return None
    mg = []
    for r in gr:
        if mg and r[0]-mg[-1][1]-1 <= (nb[1]-nb[0]+1)+3 and mg[-1][1] < nb[0] and nb[1] < r[0]+2: mg[-1] = (mg[-1][0], r[1])
        else: mg.append(r)
    return max(mg, key=lambda r: r[1]-r[0])

def oracle_params(desc):
    cg = desc.get('chan_gain', [1, 1, 1])
    return dict(dh=desc.get('hue_shift', 0), gamma=desc['gamma'], beta=(128.0*(1-desc['contrast'])*desc['gain'] + desc['offset'])*cg[1],
                kR=cg[2]/cg[1], kB=cg[0]/cg[1], alpha=255.0*desc['gain']*desc['contrast']*cg[1])

def learned_params(med, p80, p20, nb, outline):
    feat = photocal.features(med, p80, p20, nb, outline)
    return photocal.predict(feat)

# ------------------------------------------------------------------------------------------------ methods
def m_baseline(med, p80, p20, r, top, bot, ny, L, nb):
    return zone_from_canon(med, top, bot, ny, L, nb)

def m_oracle(med, p80, p20, r, top, bot, ny, L, nb):
    p = oracle_params(r['desc']); zr = rough_zone(med, p['dh'], nb, L)
    can, hi, lo = photocal.invert(med, p80, p20, p, zr)
    return zone_from_canon(can, top, bot, ny, L, nb)

def m_learned(med, p80, p20, r, top, bot, ny, L, nb):
    ol = np.mean(r['outline'], axis=0) if r['outline'] else None
    p = learned_params(med, p80, p20, nb, ol)
    if p is None: return None
    zr = rough_zone(med, p['dh'], nb, L)
    can, hi, lo = photocal.invert(med, p80, p20, p, zr)
    return zone_from_canon(can, top, bot, ny, L, nb)

def m_learned_truedh(med, p80, p20, r, top, bot, ny, L, nb):
    ol = np.mean(r['outline'], axis=0) if r['outline'] else None
    p = learned_params(med, p80, p20, nb, ol)
    if p is None: return None
    p['dh'] = r['desc'].get('hue_shift', 0)
    zr = rough_zone(med, p['dh'], nb, L)
    can, hi, lo = photocal.invert(med, p80, p20, p, zr)
    return zone_from_canon(can, top, bot, ny, L, nb)

def clip_free(r):
    """case without information-destroying clipping: all three channels of the zone edge colour stay in (3, 252)"""
    d = r['desc']; cg = d.get('chan_gain', [1, 1, 1])
    f = lambda x: (((x/255.0)**d['gamma']*255 - 128)*d['contrast'] + 128)*d['gain'] + d['offset']
    vals = [cg[2]*f(130), cg[1]*f(249), cg[0]*f(10)]
    return all(3 < v < 252 for v in vals)

def evaluate(rows, method, mult=1.0, subset=None):
    ok = 0; n = 0; fails = []
    for r in rows:
        if subset is not None and not subset(r): continue
        n += 1
        g = r['gt']; L = g['bar_len_px']; y0, y1 = g['bar_y']; top = int(round(y0)); bot = int(round(y1)); o = r['yoff']
        med = r['med'][top-o:bot-o+1]; p80 = r['p80'][top-o:bot-o+1]; p20 = r['p20'][top-o:bot-o+1]
        nb = needle_band(med.max(axis=1), top, g['needle_y'], L)
        res = method(med, p80, p20, r, top, bot, g['needle_y'], L, nb)
        tol = max(2.5, 0.012*L)*mult; tolocc = max(5, 0.025*L)*mult; flags = g.get('zone_flags', ['ok', 'ok'])
        if res is None: fails.append((r['name'], r['i'], 'none')); continue
        zt, zb = res
        e0 = abs(zt - g['zone'][0]); e1 = abs((zb+1) - (g['zone'][1]+1))
        t0 = tol if flags[0] == 'ok' else tolocc; t1 = tol if flags[1] == 'ok' else tolocc
        if e0 <= t0 and e1 <= t1: ok += 1
        else: fails.append((r['name'], r['i'], round(float(e0), 1), round(float(e1), 1), round(tol, 1)))
    return ok, n, fails

def param_errors(rows):
    errs = []
    for r in rows:
        g = r['gt']; y0, y1 = g['bar_y']; top = int(round(y0)); bot = int(round(y1)); o = r['yoff']; L = g['bar_len_px']
        med = r['med'][top-o:bot-o+1]; p80 = r['p80'][top-o:bot-o+1]; p20 = r['p20'][top-o:bot-o+1]
        nb = needle_band(med.max(axis=1), top, g['needle_y'], L)
        p = learned_params(med, p80, p20, nb, np.mean(r['outline'], axis=0) if r['outline'] else None)
        t = photocal.targets_from_desc(r['desc'])
        errs.append([p['dh']-t[0], np.log(p['gamma'])-t[1], p['beta']/255-t[2], np.log(p['kR'])-t[3], np.log(p['kB'])-t[4], np.log(p['alpha']/255)-t[5]])
    e = np.array(errs)
    print('calibrator errors: dh exact %.3f within1 %.3f | log_gamma mae %.3f | beta mae %.1f | log_kR mae %.3f | log_kB mae %.3f | log_alpha mae %.3f' % (
        np.mean(e[:, 0] == 0), np.mean(np.abs(e[:, 0]) <= 1), np.abs(e[:, 1]).mean(), np.abs(e[:, 2]).mean()*255, np.abs(e[:, 3]).mean(), np.abs(e[:, 4]).mean(), np.abs(e[:, 5]).mean()))

if __name__ == '__main__':
    if sys.argv[1] == 'gen':
        gen(int(sys.argv[2]), int(sys.argv[3]))
    else:
        rows = []
        for p in sys.argv[2:]: rows += pickle.load(open(p, 'rb'))
        methods = [('baseline', m_baseline), ('oracle', m_oracle)]
        if photocal.available():
            param_errors(rows); methods += [('learned', m_learned), ('learned+truedh', m_learned_truedh)]
        for name, m in methods:
            for mult in (1.0, 1.5, 2.0):
                ok, n, f = evaluate(rows, m, mult)
                extra = dict(Counter(x[0][:10] for x in f)) if mult == 1.0 else ''
                print('%-15s tol x%.1f  %d/%d = %.1f%%' % (name, mult, ok, n, 100*ok/n), extra)
            ok, n, f = evaluate(rows, m, 1.0, clip_free)
            print('%-15s clip-free subset: %d/%d = %.1f%%' % (name, ok, n, 100*ok/max(1, n)))
