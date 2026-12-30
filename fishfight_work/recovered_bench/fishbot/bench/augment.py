"""Random distortion generator for the robustness gate (G2).
Every call uses random.SystemRandom() -> a fresh, non-reproducible distortion set per run
(so the bot can never be tuned to a fixed set).  Ground truth is transformed exactly with the
same affine map (scale + crop offset).  Distortions: scale, brightness gain/offset, gamma, contrast,
hue/colour-temperature shift, gaussian blur, gaussian + impulse noise, JPEG re-compression, border crop
(UI removal, keeps the whole meter inside), optional letterbox padding and small occluding rectangles
placed away from the meter.
"""
import cv2, numpy as np, random, json, os

SR = random.SystemRandom()

def _affine_gt(gt, scale, ox, oy):
    """Map pixel-space ground truth through y' = y*scale - oy, x' = x*scale - ox."""
    g = dict(gt)
    g['bar_x'] = [gt['bar_x'][0]*scale - ox, (gt['bar_x'][1]+1)*scale - ox - 1]
    g['bar_y'] = [gt['bar_y'][0]*scale - oy, (gt['bar_y'][1]+1)*scale - oy - 1]
    g['needle_y'] = (gt['needle_y']+0.5)*scale - oy - 0.5
    g['zone'] = [gt['zone'][0]*scale - oy, (gt['zone'][1]+1)*scale - oy - 1]
    g['bar_len_px'] = gt['bar_len_px']*scale
    return g

def distort(img, gt, rng=SR, strength=1.0):
    """Return (distorted_image, transformed_gt, description_dict)."""
    h, w = img.shape[:2]
    bx0, bx1 = gt['bar_x']; by0, by1 = gt['bar_y']
    L = by1 - by0
    desc = {}
    # ---- 1. scale (keep bar length between ~60 px and ~1400 px, image <= 2200 px)
    lo = max(0.35, 60.0/L); hi = min(2.2, 1400.0/L, 2200.0/max(h, w))
    scale = rng.uniform(lo, max(lo, hi)) if rng.random() < 0.85 else 1.0
    interp = rng.choice([cv2.INTER_AREA, cv2.INTER_LINEAR, cv2.INTER_CUBIC]) if scale < 1 else rng.choice([cv2.INTER_LINEAR, cv2.INTER_CUBIC, cv2.INTER_NEAREST])
    out = cv2.resize(img, (max(8, int(round(w*scale))), max(8, int(round(h*scale)))), interpolation=interp)
    sx = out.shape[1]/w; sy = out.shape[0]/h; scale = (sx+sy)/2
    desc['scale'] = round(scale, 3)
    H, W = out.shape[:2]
    # bar box in new coordinates
    nbx0, nbx1 = bx0*sx, (bx1+1)*sx; nby0, nby1 = by0*sy, (by1+1)*sy
    bw = nbx1 - nbx0
    # ---- 2. crop (border cut) - keeps meter fully inside with a small margin
    mode = rng.random()
    if mode < 0.35:      # tight-ish crop around the meter (UI removed)
        mx = rng.uniform(0.3, 3.0)*bw; my = rng.uniform(0.02, 0.25)*(nby1-nby0)
    elif mode < 0.75:    # generous crop
        mx = rng.uniform(1.0, 20.0)*bw; my = rng.uniform(0.1, 2.0)*(nby1-nby0)
    else:                # no crop
        mx = my = 1e9
    cx0 = int(max(0, np.floor(nbx0 - mx*rng.uniform(0.2, 1.0)))); cx1 = int(min(W, np.ceil(nbx1 + mx*rng.uniform(0.2, 1.0))))
    cy0 = int(max(0, np.floor(nby0 - my*rng.uniform(0.2, 1.0)))); cy1 = int(min(H, np.ceil(nby1 + my*rng.uniform(0.2, 1.0))))
    # ensure a minimum margin of 2 px around the meter (outline must stay)
    cx0 = min(cx0, max(0, int(nbx0) - 3)); cx1 = max(cx1, min(W, int(np.ceil(nbx1)) + 3))
    cy0 = min(cy0, max(0, int(nby0) - 3)); cy1 = max(cy1, min(H, int(np.ceil(nby1)) + 3))
    out = out[cy0:cy1, cx0:cx1]
    desc['crop'] = [cx0, cy0, cx1, cy1]
    g = _affine_gt(gt, 1.0, 0, 0)
    g['bar_x'] = [bx0*sx - cx0, (bx1+1)*sx - 1 - cx0]; g['bar_y'] = [by0*sy - cy0, (by1+1)*sy - 1 - cy0]
    g['needle_y'] = (gt['needle_y']+0.5)*sy - 0.5 - cy0
    g['zone'] = [gt['zone'][0]*sy - cy0, (gt['zone'][1]+1)*sy - 1 - cy0]
    g['bar_len_px'] = L*sy
    # ---- 3. photometric
    f = out.astype(np.float32)
    gain = rng.uniform(0.45, 1.6) if rng.random() < 0.8 else 1.0
    offset = rng.uniform(-45, 45) if rng.random() < 0.6 else 0.0
    gamma = rng.uniform(0.55, 1.9) if rng.random() < 0.6 else 1.0
    contrast = rng.uniform(0.5, 1.5) if rng.random() < 0.6 else 1.0
    f = (f/255.0)**gamma*255.0
    f = (f-128.0)*contrast + 128.0
    f = f*gain + offset
    # colour temperature / tint (per-channel gains) + hue rotation
    if rng.random() < 0.6:
        cg = [rng.uniform(0.8, 1.2) for _ in range(3)]
        f = f*np.array(cg, np.float32)[None, None, :]
        desc['chan_gain'] = [round(c, 2) for c in cg]
    f = np.clip(f, 0, 255)
    if rng.random() < 0.5:
        hsv = cv2.cvtColor(f.astype(np.uint8), cv2.COLOR_BGR2HSV).astype(np.int16)
        dh = int(rng.uniform(-7, 7)); hsv[..., 0] = (hsv[..., 0] + dh) % 180
        f = cv2.cvtColor(np.clip(hsv, 0, 255).astype(np.uint8), cv2.COLOR_HSV2BGR).astype(np.float32)
        desc['hue_shift'] = dh
    desc.update(gain=round(gain, 2), offset=round(offset, 1), gamma=round(gamma, 2), contrast=round(contrast, 2))
    # ---- 4. blur
    if rng.random() < 0.55:
        sig = rng.uniform(0.3, 1.6)*max(0.5, g['bar_len_px']/400.0)*strength
        f = cv2.GaussianBlur(f, (0, 0), sig); desc['blur_sigma'] = round(sig, 2)
    if rng.random() < 0.15:  # motion blur (vertical, small)
        k = int(rng.uniform(2, max(3, 0.006*g['bar_len_px']))); ker = np.zeros((k, 1), np.float32); ker[:, 0] = 1.0/k
        f = cv2.filter2D(f, -1, ker); desc['motion_blur'] = k
    # ---- 5. noise
    if rng.random() < 0.7:
        ns = rng.uniform(1, 14)*strength; f = f + np.random.default_rng(rng.getrandbits(32)).normal(0, ns, f.shape).astype(np.float32)
        desc['noise_sigma'] = round(ns, 1)
    if rng.random() < 0.2:
        rr = np.random.default_rng(rng.getrandbits(32)); m = rr.random(f.shape[:2]) < rng.uniform(0.001, 0.01)
        f[m] = rr.choice([0, 255], size=(m.sum(), 1)); desc['impulse'] = int(m.sum())
    out = np.clip(f, 0, 255).astype(np.uint8)
    # ---- 6. occluders away from the meter (simulate other UI / cursor)
    if rng.random() < 0.3:
        Hh, Ww = out.shape[:2]
        for _ in range(rng.randint(1, 3)):
            rw = int(rng.uniform(0.05, 0.3)*Ww); rh = int(rng.uniform(0.05, 0.3)*Hh)
            rx = rng.randint(0, max(0, Ww-rw)); ry = rng.randint(0, max(0, Hh-rh))
            # reject if overlapping the meter box (+margin)
            if rx < g['bar_x'][1]+8 and rx+rw > g['bar_x'][0]-8 and ry < g['bar_y'][1]+8 and ry+rh > g['bar_y'][0]-8:
                continue
            col = tuple(int(rng.uniform(0, 255)) for _ in range(3))
            cv2.rectangle(out, (rx, ry), (rx+rw, ry+rh), col, -1)
            desc.setdefault('occluders', []).append([rx, ry, rw, rh])
    # ---- 7. JPEG recompression
    if rng.random() < 0.6:
        q = int(rng.uniform(35, 95)); ok, enc = cv2.imencode('.jpg', out, [cv2.IMWRITE_JPEG_QUALITY, q]); out = cv2.imdecode(enc, cv2.IMREAD_COLOR)
        desc['jpeg_q'] = q
    # normalised ground truth
    Lp = g['bar_y'][1] - g['bar_y'][0]
    g['needle_pos'] = (g['needle_y'] - g['bar_y'][0])/Lp
    g['zone_pos'] = [(g['zone'][0]-g['bar_y'][0])/Lp, (g['zone'][1]+1-g['bar_y'][0])/Lp]
    g['bar_len_px'] = Lp
    g['img_wh'] = [out.shape[1], out.shape[0]]
    return out, g, desc

def make_set(real_dir, gt_path, out_dir, per_image=12, rng=SR):
    """Write a fresh distortion set with random file names. Returns hidden map name->gt."""
    gts = json.load(open(gt_path))
    os.makedirs(out_dir, exist_ok=True)
    hidden = {}
    for name, gt in gts.items():
        img = cv2.imread(os.path.join(real_dir, name), cv2.IMREAD_COLOR)
        for i in range(per_image):
            d, g, desc = distort(img, gt, rng)
            fname = '%032x.png' % rng.getrandbits(128)
            cv2.imwrite(os.path.join(out_dir, fname), d)
            hidden[fname] = dict(src=name, gt=g, desc=desc)
    return hidden
