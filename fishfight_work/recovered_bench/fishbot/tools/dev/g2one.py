"""Reproduce one seeded distortion: python3 tools/dev/g2one.py SEED PER src_prefix:index  -> data/dev/one.png + one_gt.json"""
import sys, os, json, random
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, ROOT)
import cv2, numpy as np
from bench import augment, real_eval
from bot import vision
seed = int(sys.argv[1]); per = int(sys.argv[2]); pref, idx = sys.argv[3].split(':'); idx = int(idx)
gt = json.load(open(os.path.join(ROOT, 'bench/data/real_gt.json')))
rng = random.Random(seed)
for name, g in gt.items():
    img = cv2.imread(os.path.join(ROOT, 'bench/data/real', name), cv2.IMREAD_COLOR)
    for i in range(per):
        im2, g2, desc = augment.distort(img, g, rng)
        if name.startswith(pref) and i == idx:
            cv2.imwrite(os.path.join(ROOT, 'data/dev/one.png'), im2); json.dump(g2, open(os.path.join(ROOT, 'data/dev/one_gt.json'), 'w'))
            vision._LAST_FAIL[0] = None
            res = vision.detect(im2)
            print('desc', desc); print('gt', {k: g2[k] for k in ('bar_x', 'bar_y', 'needle_y', 'zone', 'bar_len_px')})
            print('res', {k: (round(v, 2) if isinstance(v, float) else v) for k, v in res.items()} if res else res)
            print('check', real_eval._check(res, g2), 'last_fail', vision._LAST_FAIL[0])
            sys.exit(0)
