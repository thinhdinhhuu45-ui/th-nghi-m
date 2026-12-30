"""Generate training data for the photometric calibrator (bot/photocal.py).

Simulated distortions of the benchmark source images (bench.augment.distort = the published G2 distortion
model), features extracted with the ground-truth bar geometry (+- jitter, as the detector's geometry is only
accurate to a few px), targets = the true photometric parameters.

usage: python3 tools/photocal_data.py OUT.npz PER_IMAGE SEED
"""
import sys, os, json, random, zlib
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np, cv2
from multiprocessing import Pool
from bench import augment
from bot import photocal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def extract(d, g2, rng):
    """features from a distorted image d with (jittered) GT geometry; returns (feat, aux) or None"""
    x0, x1 = g2['bar_x']; y0, y1 = g2['bar_y']
    xi0 = int(round(x0)); xi1 = int(round(x1)); w = xi1 - xi0 + 1
    top = int(round(y0)) + rng.randint(-3, 3); bot = int(round(y1)) + rng.randint(-3, 3)
    top = max(0, top); bot = min(d.shape[0]-1, bot)
    if bot - top < 20 or w < 4: return None
    cx0 = xi0 + w//4; cx1 = max(cx0+1, xi1 - w//4)
    sub = d[top:bot+1, cx0:cx1+1].astype(np.float32)
    med = np.median(sub, axis=1); p80 = np.percentile(sub, 80, axis=1); p20 = np.percentile(sub, 20, axis=1)
    # needle band: dark rows near the GT needle
    L = bot - top
    V = med.max(axis=1); c = int(round(g2['needle_y'] - top)); a = max(0, c - int(0.03*L) - 1); b = min(len(V)-1, c + int(0.03*L) + 1)
    nb = None
    if b > a:
        ref = np.percentile(V[max(0, a-10):b+10], 80)
        dark = np.where(V[a:b+1] < 0.5*ref)[0]
        if len(dark): nb = (a + int(dark.min()), a + int(dark.max()))
    # outline colour (black reference): columns just outside the bar
    ol = []
    for xa, xb in ((xi0-4, xi0-1), (xi1+2, xi1+5)):
        if xa >= 0 and xb < d.shape[1]:
            ol.append(np.median(d[top+5:bot-5, xa:xb+1].reshape(-1, 3).astype(np.float32), axis=0))
    outline = np.mean(ol, axis=0) if ol else None
    feat = photocal.features(med, p80, p20, nb, outline)
    return feat

def work(args):
    name, per, seed = args
    gt = json.load(open(os.path.join(ROOT, 'bench/data/real_gt.json')))
    g = gt[name]
    img = cv2.imread(os.path.join(ROOT, 'bench/data/real', name), cv2.IMREAD_COLOR)
    rng = random.Random(seed*7919 + zlib.crc32(name.encode()) % 10007)
    X = []; Y = []
    for i in range(per):
        d, g2, desc = augment.distort(img, g, rng)
        f = extract(d, g2, rng)
        if f is None: continue
        X.append(f); Y.append(photocal.targets_from_desc(desc))
    return np.array(X, np.float32), np.array(Y, np.float32)

if __name__ == '__main__':
    out = sys.argv[1]; per = int(sys.argv[2]); seed = int(sys.argv[3])
    names = list(json.load(open(os.path.join(ROOT, 'bench/data/real_gt.json'))).keys())
    with Pool(2) as pool:
        res = pool.map(work, [(n, per, seed) for n in names])
    X = np.concatenate([r[0] for r in res]); Y = np.concatenate([r[1] for r in res])
    np.savez_compressed(out, X=X, Y=Y)
    print('saved', out, X.shape, Y.shape)
