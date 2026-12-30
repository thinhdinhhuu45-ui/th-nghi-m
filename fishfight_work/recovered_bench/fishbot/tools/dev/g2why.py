"""Classify not_found cases of the seeded dev set: python3 tools/dev/g2why.py SEED PER"""
import sys, os, json, random, collections
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, ROOT)
import cv2, numpy as np
from bench import augment, real_eval
from bot import vision
seed = int(sys.argv[1]); per = int(sys.argv[2])
gt = json.load(open(os.path.join(ROOT, 'bench/data/real_gt.json')))
rng = random.Random(seed); cnt = collections.Counter()
for name, g in gt.items():
    img = cv2.imread(os.path.join(ROOT, 'bench/data/real', name), cv2.IMREAD_COLOR)
    for i in range(per):
        im2, g2, desc = augment.distort(img, g, rng)
        vision._LAST_FAIL[0] = None
        res = vision.detect(im2)
        if res and res.get('found'): continue
        # does any candidate box overlap the GT bar?
        mask, hsv = vision._hsv_mask(im2)
        H, W = im2.shape[:2]
        small = mask if max(H, W) <= 1400 else (cv2.erode(mask.astype(np.uint8), np.ones((2, 2), np.uint8))[::2, ::2] > 0)
        sc = 1.0 if max(H, W) <= 1400 else 0.5
        boxes = vision._candidates(small, min_h=10)
        x0, x1 = g2['bar_x']; y0, y1 = g2['bar_y']
        hit = any(b[1]/sc > x0 and b[0]/sc < x1 and b[3]/sc > y0 and b[2]/sc < y1 for b in boxes)
        # analyse the GT box directly
        vision._LAST_FAIL[0] = None
        r = vision._analyse(im2, (max(0, int(x0)-2), min(W-1, int(x1)+2), int(y0), int(y1)), mask)
        why = vision._LAST_FAIL[0]
        tag = ('cand' if hit else 'nocand') + '/' + (str(why[0]) if isinstance(why, tuple) else str(why)) + ('' if r is None else '/conf')
        cnt[tag] += 1
        print(name[:10], i, tag, why if isinstance(why, tuple) else '', {k: v for k, v in desc.items() if k in ('scale', 'gain', 'offset', 'gamma', 'contrast', 'chan_gain', 'hue_shift', 'blur_sigma', 'noise_sigma', 'jpeg_q')})
print(cnt)
