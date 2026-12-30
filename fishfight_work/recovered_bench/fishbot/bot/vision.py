"""Vision: locate the Fish-Fights meter (vertical red->yellow->green->yellow->red bar with a black outline),
the black needle and the green zone, with sub-pixel precision and invariance to brightness / contrast /
scale / blur / noise / crop.  Pure image processing (OpenCV + numpy), no templates, no file names.

detect(img_bgr) -> dict(found, bar_x0, bar_x1, bar_y0, bar_y1, needle_y, zone_top, zone_bot,
                        needle_pos, zone_lo, zone_hi, conf, needle_at_end) or dict(found=False)
Coordinates are pixel row/column indices (floats); normalised positions are measured along the bar
interior: pos = (y - bar_y0) / (bar_y1 - bar_y0).

Pipeline
  1. colour-class mask of the gradient (saturated, hue in red..green) on a down-scaled copy
  2. connected components -> vertically elongated blobs, merge the two halves split by the needle
  3. per-candidate verification on 1-D row profiles taken at full resolution:
       dark outline on 4 sides, red ends, yellow + a green run, a dark needle band
  4. refinement: interior rows/cols, needle = darkness-weighted sub-pixel centroid of the dip,
     green zone = sub-pixel crossings of the R/G ratio (0.5 <=> hue 90 deg, invariant to gain)
"""
import collections
import cv2, numpy as np
from . import photocal

S_MIN = 0.26*255
V_MIN = 0.14*255

def _hsv_mask(bgr):
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    hue_ok = (H <= 90) | (H >= 160)            # red .. green (excludes cyan/blue/magenta)
    vhi = np.percentile(V[::4, ::4], 97)
    dark = (V < max(40.0, 0.35*vhi)).astype(np.uint8)
    # drop isolated dark pixels (impulse noise) -- an outline pixel always has a dark neighbour
    nbh = cv2.boxFilter(dark, -1, (3, 3), normalize=False)
    dark = dark & (nbh >= 2).astype(np.uint8)
    dark = cv2.dilate(dark, np.ones((3, 3), np.uint8))
    return (S >= S_MIN) & (V >= V_MIN) & hue_ok & (dark == 0), hsv

def _candidates(mask, min_h=14):
    """Connected components of the gradient mask -> list of boxes (x0,x1,y0,y1) inclusive, merged across needle gap."""
    m8 = mask.astype(np.uint8)
    n, lab, st, cen = cv2.connectedComponentsWithStats(m8, connectivity=8)
    comps = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if h < min_h or w < 2: continue
        if h < 2.2*w: continue                     # elongated vertically (allow half-bars)
        if a < 0.45*w*h: continue
        comps.append([x, x+w-1, y, y+h-1, a, i])
    comps.sort(key=lambda c: (c[0], c[2]))
    # merge pairs separated vertically by a small gap with matching x-range (needle split)
    merged = []
    used = [False]*len(comps)
    for i, c in enumerate(comps):
        if used[i]: continue
        box = list(c[:5]); used[i] = True
        changed = True
        while changed:
            changed = False
            for j, d in enumerate(comps):
                if used[j]: continue
                ox = min(box[1], d[1]) - max(box[0], d[0]) + 1
                wmin = min(box[1]-box[0], d[1]-d[0]) + 1
                if ox < 0.7*wmin: continue
                gap = max(box[2], d[2]) - min(box[3], d[3]) - 1
                tot_h = (box[3]-box[2]+1) + (d[3]-d[2]+1)
                if gap < 0 or gap > 0.12*tot_h + 4: continue
                box = [min(box[0], d[0]), max(box[1], d[1]), min(box[2], d[2]), max(box[3], d[3]), box[4]+d[4]]
                used[j] = True; changed = True
        merged.append(box)
    out = []
    for b in merged:
        w = b[1]-b[0]+1; h = b[3]-b[2]+1
        if h >= 4.0*w and h >= min_h:
            out.append(b)
    return out

def _strip_candidates(mask, min_h=10):
    """Candidate strips from per-column vertical runs of the gradient mask: adjacent columns whose runs
    start/end at (nearly) the same rows form a strip.  Independent of blob connectivity, so a bar that
    touches other coloured content (weak outline, blur) is still isolated.  Returns boxes like _candidates."""
    Hh, Ww = mask.shape
    m = np.zeros((Hh+2, Ww), np.int8); m[1:-1] = mask
    d = np.diff(m, axis=0)
    sr, sc = np.nonzero(d == 1)      # run starts (row index in mask coords)
    er, ec = np.nonzero(d == -1)     # run ends (exclusive)
    if len(sr) == 0: return []
    o1 = np.lexsort((sr, sc)); o2 = np.lexsort((er, ec))
    sc, sr, er = sc[o1], sr[o1], er[o2]
    ln = er - sr
    keep = ln >= min_h
    sc, sr, er, ln = sc[keep], sr[keep], er[keep], ln[keep]
    if len(sc) == 0: return []
    strips = []            # [x0, x1, s_ref, e_ref, n]
    active = []
    for c, s, e, l in zip(sc, sr, er, ln):
        tol = max(3.0, 0.08*l)
        hit = None
        for st in active:
            if c - st[1] > 2: continue
            if abs(s - st[5]) <= tol and abs(e - st[6]) <= tol:
                hit = st; break
        if hit is None:
            active.append([int(c), int(c), float(s), float(e), 1, float(s), float(e)])   # x0,x1,smin,emax,n,s_ref,e_ref
        else:
            hit[1] = int(c); hit[4] += 1
            hit[2] = min(hit[2], float(s)); hit[3] = max(hit[3], float(e))
        if len(active) > 64:                    # retire old strips
            still = [st for st in active if c - st[1] <= 2]
            strips += [st for st in active if c - st[1] > 2]; active = still
    strips += active
    out = []
    for x0, x1, s, e, n, _, _ in strips:
        w = x1 - x0 + 1; h = int(e - s)
        if n < max(3, 0.6*w) or h < min_h or h < 2.2*w: continue
        out.append([x0, x1, int(s), int(e)-1, n*h])
    # merge horizontally adjacent strips with strongly overlapping row ranges (bar split by a column artefact)
    out.sort(key=lambda b: b[0])
    merged = []
    for b in out:
        if merged:
            m = merged[-1]
            ov = min(m[3], b[3]) - max(m[2], b[2]) + 1
            if b[0] - m[1] <= 2 and ov >= 0.8*min(m[3]-m[2]+1, b[3]-b[2]+1):
                merged[-1] = [m[0], max(m[1], b[1]), min(m[2], b[2]), max(m[3], b[3]), m[4]+b[4]]; continue
        merged.append(list(b))
    return merged

def _dark_flanks(bgr, box):
    """Quick pre-filter: columns just outside the box must be darker than the interior (outline)."""
    Hh, Ww = bgr.shape[:2]
    x0, x1, y0, y1 = box[:4]
    if x0 < 2 or x1 > Ww-3: return True
    inner = np.median(bgr[y0:y1+1, x0:x1+1].max(axis=2))
    lft = np.median(bgr[y0:y1+1, max(0, x0-3):x0].max(axis=2)); rgt = np.median(bgr[y0:y1+1, x1+1:x1+4].max(axis=2))
    return lft < 0.6*inner or rgt < 0.6*inner

def _merge_boxes(comps):
    """Merge boxes split vertically by the needle (same x-range, small gap)."""
    comps = sorted(comps, key=lambda c: (c[0], c[2]))
    merged = []; used = [False]*len(comps)
    for i, c in enumerate(comps):
        if used[i]: continue
        box = list(c[:5]); used[i] = True
        changed = True
        while changed:
            changed = False
            for j, d in enumerate(comps):
                if used[j]: continue
                ox = min(box[1], d[1]) - max(box[0], d[0]) + 1
                wmin = min(box[1]-box[0], d[1]-d[0]) + 1
                if ox < 0.7*wmin: continue
                gap = max(box[2], d[2]) - min(box[3], d[3]) - 1
                tot_h = (box[3]-box[2]+1) + (d[3]-d[2]+1)
                if gap < 0 or gap > 0.12*tot_h + 4: continue
                box = [min(box[0], d[0]), max(box[1], d[1]), min(box[2], d[2]), max(box[3], d[3]), box[4]+d[4]]
                used[j] = True; changed = True
        merged.append(box)
    return merged

def _profiles(bgr, x0, x1, y0, y1):
    """Row profiles over the central columns of the bar: V (brightness), R/G ratio, S."""
    w = x1 - x0 + 1
    cx0 = x0 + int(round(0.25*w)); cx1 = x1 - int(round(0.25*w))
    if cx1 < cx0: cx0 = cx1 = (x0+x1)//2
    roi = bgr[y0:y1+1, cx0:cx1+1].astype(np.float32)
    med = np.median(roi, axis=1)                   # per-row median colour (B,G,R)
    B, G, R = med[:, 0], med[:, 1], med[:, 2]
    V = np.max(med, axis=1); mn = np.min(med, axis=1)
    S = (V - mn)/np.maximum(V, 1.0)
    rg = R/np.maximum(G, 1.0)
    return V, S, rg, B, G, R

def _smooth(v, sigma):
    if sigma < 0.3: return v.copy()
    k = int(3*sigma)*2+1
    return cv2.GaussianBlur(v.reshape(-1, 1).astype(np.float32), (1, k), sigma).ravel()

def _runs(mask):
    out = []; n = len(mask); i = 0
    while i < n:
        if mask[i]:
            j = i
            while j < n and mask[j]: j += 1
            out.append((i, j-1)); i = j
        else: i += 1
    return out

_LAST_FAIL = [None]
_DBG = collections.deque(maxlen=64)      # stage trace of the last analyses (debugging aid, bounded)
def _fail(why):
    _LAST_FAIL[0] = why; return None

def _analyse(bgr, box, img_mask):
    """Verify + refine one candidate. Returns result dict (with 'score') or None."""
    Himg, Wimg = bgr.shape[:2]
    x0, x1, y0, y1 = box[:4]
    # ---- interior columns: columns whose gradient-mask fraction over the candidate rows is high
    bw = x1 - x0 + 1
    xa = max(0, x0 - bw - 3); xb = min(Wimg, x1 + bw + 4)        # wider window: the box may be a partial strip
    sub = img_mask[y0:y1+1, xa:xb]
    colfrac = sub.mean(axis=0)
    # column brightness profile: the interior is a bright plateau, the outline a dark valley on each side
    vcol = np.median(bgr[y0:y1+1, xa:xb].max(axis=2), axis=0).astype(np.float32)
    vmx = float(np.percentile(vcol[x0-xa:x1-xa+1], 90)); vmn = float(min(vcol.min(), 0.5*vmx))
    bright = vcol >= vmn + 0.55*(vmx - vmn)
    best = None; cmid = (x0 + x1)//2 - xa
    for a, b in _runs((colfrac >= 0.5) & bright):
        if b < x0-xa or a > x1-xa: continue
        if best is None or b-a > best[1]-best[0]: best = (a, b)
    if best is None: return _fail('cols')
    cx0 = xa + best[0]; cx1 = xa + best[1]
    w = cx1 - cx0 + 1
    if w < 4: return _fail('w<4')
    # ---- row profiles over the central columns (full image height)
    V, S, rg, B, G, R = _profiles(bgr, cx0, cx1, 0, Himg-1)
    Hrows = cv2.cvtColor(np.stack([B, G, R], axis=1).reshape(-1, 1, 3).astype(np.uint8), cv2.COLOR_BGR2HSV)[:, 0, 0].astype(np.float32)
    # side outline darkness per row (columns just outside the interior)
    lx0 = max(0, cx0-3); rx1 = min(Wimg, cx1+4)
    vin0 = np.percentile(V[y0:y1+1], 60)
    # black level of the neighbourhood (outline / needle pixels) -> brightness-offset invariant darkness tests
    nb = bgr[max(0, y0-5):y1+6, max(0, x0-5):x1+6].max(axis=2)
    blk = float(np.percentile(nb, 2)) if nb.size else 0.0
    blk = min(blk, 0.5*vin0)
    def dthr(f): return blk + f*(vin0 - blk)
    # fill rows: gradient mask (global thresholds) OR the local test on the central-column medians -- saturated,
    # hue in red..green, brighter than the local black level (dark frames push the red ends under the global mask)
    rowmask = img_mask[:, cx0 + w//4: cx1 - w//4 + 1].mean(axis=1) >= 0.5
    hue_ok = (Hrows <= 95) | (Hrows >= 160)
    rowmask |= hue_ok & (S >= 0.35) & ((V - blk) >= 0.12*(vin0 - blk)) & (V >= 8)
    # a row is accepted when the outline is dark on at least one side (text / cursor may occlude the other side)
    # outline test is RELATIVE to the interior brightness of the same row: outline ~ black level,
    # interior = fill.  (a dark background next to the bar end is not an outline: its contrast is low)
    sideL = np.zeros(Himg, bool); sideR = np.zeros(Himg, bool)
    # outline test per row: the side columns must be darker than the row's interior by a margin that is significant
    # against the noise (sigma from row-to-row differences of V) and against the row's brightness above black
    dV = np.diff(V[y0:y1+1]); sig_n = float(np.median(np.abs(dV - np.median(dV))))*1.4826/np.sqrt(2.0) if len(dV) > 4 else 2.0
    sidev = np.full(Himg, 1e9, np.float32)
    if cx0 > lx0: sidev = np.minimum(sidev, bgr[:, lx0:cx0].astype(np.float32).max(axis=2).min(axis=1))
    if rx1 > cx1+1: sidev = np.minimum(sidev, bgr[:, cx1+1:rx1].astype(np.float32).max(axis=2).min(axis=1))
    # typical outline darkness of this candidate (thin outlines blur into the fill at small scales): 25th percentile of
    # (outline - black)/(fill - black) over the candidate rows; threshold halfway between it and the fill
    dd = (sidev[y0:y1+1] - blk)/np.maximum(V[y0:y1+1] - blk, 1.0)
    d25 = float(np.percentile(dd[np.isfinite(dd)], 25)) if np.isfinite(dd).any() else 0.3
    thr_d = min(0.8, max(0.45, d25 + 0.5*(1.0 - d25)))
    row_thr = V - np.maximum((1.0 - thr_d)*np.maximum(V - blk, 0.0), max(3.0*sig_n, 4.0))
    if cx0 > lx0:
        left = bgr[:, lx0:cx0].astype(np.float32).max(axis=2).min(axis=1); sideL = left < row_thr
    if rx1 > cx1+1:
        right = bgr[:, cx1+1:rx1].astype(np.float32).max(axis=2).min(axis=1); sideR = right < row_thr
    side = sideL | sideR
    side_both = (sideL.astype(np.float32) + sideR.astype(np.float32))/2.0
    # fill runs over the whole column span: rows whose central columns are gradient-coloured AND whose
    # outline is dark on a side (the candidate box may be truncated when the mask leaks into neighbours)
    runs = [(a, b) for a, b in _runs(rowmask) if float(np.mean(side[a:b+1])) >= 0.6 or (b-a) < 3]
    if not runs: return _fail('noruns')
    yc = (y0+y1)//2
    idx = min(range(len(runs)), key=lambda i: 0 if runs[i][0] <= yc <= runs[i][1] else min(abs(runs[i][0]-yc), abs(runs[i][1]-yc)))
    top, bot = runs[idx]
    darkrow = V < dthr(0.7)
    def can_bridge(ga_, gb_, Lcur):
        """Gap rows ga_..gb_ between two fill runs.  Bridged when the gap is a needle / shadow (mostly dark and
        needle-thick, <= 7 % of the bar) or a tiny non-fill gap (<= 2 % of the bar: compression, text edge),
        AND the fill on both sides of the gap has comparable brightness above the black level (a dim coloured
        background behind the bar's end outline must not be bridged into the bar)."""
        th = gb_ - ga_ + 1
        Lref = max(Lcur, y1 - y0)
        if th > max(3, 0.08*Lref + 2): return False
        k = max(3, int(0.08*Lref) + 2)           # look as far as the thickest bridgeable needle on each side
        vA = float(np.percentile(V[max(0, ga_-k):ga_], 90)) - blk if ga_ > 0 else None
        vB = float(np.percentile(V[gb_+1:gb_+1+k], 90)) - blk if gb_+1 < Himg else None
        if vA is not None and vB is not None and min(vA, vB) < 0.5*max(vA, vB): return False
        if th <= max(2, 0.02*Lref): return True
        return float(np.mean(darkrow[ga_:gb_+1])) >= 0.6
    tops_hist = [top]; bots_hist = [bot]          # run boundaries before each bridge (fallbacks, see below)
    changed = True
    while changed:
        changed = False
        for a, b in runs:
            Lcur = bot - top
            if b < top and can_bridge(b+1, top-1, Lcur):
                top = a; tops_hist.append(a); changed = True
            elif a > bot and can_bridge(bot+1, a-1, Lcur):
                bot = b; bots_hist.append(b); changed = True
    L = bot - top
    _DBG.append(('runs', top, bot))
    if L < 24 or L < 4.0*w: return _fail('L<24')
    # ---- end finishing.  (1) trim rows without an outline beside them / nearly black rows (a dim coloured
    # background behind the end outline of a low-contrast frame passes the gradient mask), (2) trim the end outline
    # band itself (dark relative to the fill just inside), (3) the finished end must have dark rows beyond it:
    # if not, fall back to the boundary before the last bridge at that end (a bridge into a neighbouring element).
    vin = max(vin0, float(np.percentile(V[top:bot+1], 60)))
    verydim = (V - blk) < 0.12*(vin - blk)
    kwin = max(3, int(0.03*L))
    def dark_frac(vals):
        return float(np.mean(vals < blk + 0.5*(vin - blk))) if len(vals) else 0.0
    def finish_end(end, step, other):
        y = end; n = 0
        while abs(other - y) > 24 and 0 <= y < Himg:
            lo_, hi_ = (y-kwin+1, y+1) if step < 0 else (y, y+kwin)
            if verydim[y] or float(np.mean(side[max(0, lo_):hi_])) < 0.5: y += step; n += 1
            else: break
        while abs(other - y) > 24 and 0 <= y < Himg and not side[y] and n < 0.3*L: y += step; n += 1
        n = 0
        while abs(other - y) > 24 and 0 <= y < Himg and n <= 0.1*L:
            ref = float(np.percentile(V[max(0, y-kwin):y+1] if step < 0 else V[y:y+kwin+1], 90))
            if (V[y] - blk) < 0.3*(ref - blk): y += step; n += 1
            else: break
        f_end = dark_frac(V[max(0, y-3):y]) if step > 0 else dark_frac(V[y+1:min(Himg, y+4)])
        if (step > 0 and y <= 1) or (step < 0 and y >= Himg-2): f_end = 0.5      # bar cut by the image border: unknown
        return y, f_end
    def choose_end(hist, step, other):
        first = None
        for cand in reversed(hist):                      # outermost (most bridged) first
            y, f = finish_end(cand, step, other)
            if first is None: first = (y, f)
            if f >= 0.3: return y, f
        return first
    top, f_top = choose_end(tops_hist, +1, bot)
    bot, f_bot = choose_end(bots_hist, -1, top)
    _DBG.append(('finish', top, bot, round(f_top, 2), round(f_bot, 2)))
    L = bot - top
    if L < 24 or L < 4.0*w: return _fail('L<24')
    vin = np.percentile(V[top:bot+1], 60)
    # ---- outline check: side columns (top / bottom dark rows were verified by the end finishing)
    f_side = float(np.mean(side_both[top:bot+1]))
    # ---- needle: local dip of V (morphological closing baseline removes dips narrower than the window)
    sig = max(0.4, 0.004*L)
    Vs = _smooth(V, sig)
    tmax = max(2.0, 0.065*L); tmin = max(1.0, 0.006*L)
    k = int(2*tmax) + 3
    seg = Vs[top:bot+1].astype(np.float32).reshape(-1, 1)
    base = cv2.morphologyEx(seg, cv2.MORPH_CLOSE, np.ones((k, 1), np.uint8)).ravel()
    rel = (base - Vs[top:bot+1])/np.maximum(base - blk, 1.0)       # depth relative to the black level (offset-invariant)
    needle = None; needle_band = None; n_at_end = False
    cands = []
    for dip_thr in (0.25, 0.16):      # second pass: semi-transparent needles on a clipped plateau are shallow
        dipmask = rel >= dip_thr
        dipmask[0] = dipmask[-1] = False
        for a, b in _runs(dipmask):
            pk = float(rel[a:b+1].max())
            th = int(np.sum(rel[a:b+1] >= 0.5*pk))             # width at half depth (blur-tolerant)
            if th > tmax or th < tmin: continue
            if a <= 1 or b >= len(rel) - 2: continue          # the end ramps of a dark frame are not dips (needle at an end: see below)
            depth = float(np.sum(rel[a:b+1]))
            cands.append((depth, top+a, top+b))
        if cands: break
    if cands:
        cands.sort(reverse=True)
        depth, a, b = cands[0]
        a2 = max(top+1, a-1); b2 = min(bot-1, b+1)
        ys = np.arange(a2, b2+1); bl = base[a2-top:b2-top+1]
        wts = np.clip(bl - V[a2:b2+1], 0, None)
        if wts.sum() > 0:
            needle = float((ys*wts).sum()/wts.sum()); needle_band = (int(a), int(b))
    if needle is None:
        def dark_run_out(idx_range):
            c = 0
            for y in idx_range:
                if 0 <= y < Himg and V[y] < blk + 0.5*(vin - blk): c += 1
                else: break
            return c
        th_top = dark_run_out(range(top-1, -1, -1)); th_bot = dark_run_out(range(bot+1, Himg))
        basew = max(1.0, 0.012*L)
        if th_top > tmax + basew: th_top = 0            # a long dark run is background / outline, not a needle
        if th_bot > tmax + basew: th_bot = 0
        if th_top > th_bot + max(2, 0.012*L):
            needle = top - (th_top - basew)/2.0; n_at_end = True
        elif th_bot > th_top + max(2, 0.012*L):
            needle = bot + (th_bot - basew)/2.0; n_at_end = True
    if needle is None: return _fail('needle')
    # ---- photometric self-calibration: estimate the frame's gamma / black level / channel gains / hue rotation
    # from the bar's own colour profile and map the row colours back to source units (bot/photocal.py).  The
    # ground-truth zone edge is a hue-45 crossing in the SOURCE image; on the raw frame that threshold moves by
    # up to 20 rows under gamma / gain / clipping / hue rotation.
    cw0 = cx0 + w//4; cw1 = max(cw0+1, cx1 - w//4)
    roi = bgr[top:bot+1, cw0:cw1+1].astype(np.float32)
    med = np.median(roi, axis=1); p80 = np.percentile(roi, 80, axis=1); p20 = np.percentile(roi, 20, axis=1)
    Vb = med.max(axis=1)
    # needle band (rows relative to top): detected dip, widened by the V-based criterion (< 0.5 x local p80)
    nb_rel = None
    c = int(round(needle - top)); ra = max(0, c - int(0.03*L) - 1); rb = min(len(Vb)-1, c + int(0.03*L) + 1)
    if rb > ra:
        ref = np.percentile(Vb[max(0, ra-10):rb+10], 80); dark = np.where(Vb[ra:rb+1] < 0.5*ref)[0]
        if len(dark): nb_rel = (ra + int(dark.min()), ra + int(dark.max()))
    if needle_band is not None:
        nb_det = (needle_band[0]-top, needle_band[1]-top)
        nb_rel = nb_det if nb_rel is None else (min(nb_rel[0], nb_det[0]), max(nb_rel[1], nb_det[1]))
    ol = []
    if cx0 > lx0: ol.append(np.median(bgr[top+5:bot-4, lx0:cx0].reshape(-1, 3).astype(np.float32), axis=0))
    if rx1 > cx1+1: ol.append(np.median(bgr[top+5:bot-4, cx1+1:rx1].reshape(-1, 3).astype(np.float32), axis=0))
    outline_col = np.mean(ol, axis=0) if ol else None
    params = photocal.predict(photocal.features(med, p80, p20, nb_rel, outline_col)) if photocal.available() else None
    if params is None: params = dict(dh=0, gamma=1.0, beta=0.0, kR=1.0, kB=1.0, alpha=255.0)
    hc_raw, sc_raw = photocal.hue_sat(photocal.unrotate(med, params['dh']))
    rough = (hc_raw >= 40) & (hc_raw <= 95) & (sc_raw >= 0.2)
    if nb_rel is not None: rough[max(0, nb_rel[0]):nb_rel[1]+1] = False
    rr = [r for r in _runs(rough) if r[1]-r[0]+1 >= max(2, 0.012*L)]
    zr = max(rr, key=lambda r: r[1]-r[0]) if rr else None
    if zr is None: return _fail('nogreen_raw')      # a real meter always shows a green run before calibration
    can, hi_c, lo_c = photocal.invert(med, p80, p20, params, zr)
    Hc, Sc = photocal.hue_sat(can)                      # canonical (source-unit) hue / saturation per row
    # ---- colour structure: ends red/orange, yellow present, green run (hue 45..95, saturated)
    ends = max(2, int(0.08*L))
    def red_frac(sl):
        h = Hc[sl]; return float(np.mean((h <= 26) | (h >= 160)))
    f_red = 0.5*(red_frac(slice(0, ends)) + red_frac(slice(L+1-ends, L+1)))
    greenrow = (Hc >= 45) & (Hc <= 95) & (Sc >= 0.25)
    if nb_rel is not None:
        greenrow[max(0, nb_rel[0]):nb_rel[1]+1] = False
    # 3-row majority filter to bridge single-row dropouts (interlaced / resized video frames)
    g3 = greenrow.astype(np.float32)
    maj = cv2.blur(g3.reshape(-1, 1), (1, 3)).ravel() >= 0.5
    maj[0] = greenrow[0]; maj[-1] = greenrow[-1]
    gruns = [(a, b) for a, b in _runs(maj) if b - a + 1 >= max(2, 0.012*L)]
    if nb_rel is not None and len(gruns) >= 2:
        na, nbnd = nb_rel
        mg = []
        for run in gruns:
            if mg and run[0] - mg[-1][1] - 1 <= (nbnd-na+1) + 3 and mg[-1][1] < na and nbnd < run[0]+2:
                mg[-1] = (mg[-1][0], run[1])
            else: mg.append(run)
        gruns = mg
    if not gruns: return _fail('nogreen')
    ga, gb = max(gruns, key=lambda r: r[1]-r[0])
    # sub-pixel zone edges: hue-45 crossing (canonical hue) between the first green row and the row outside
    def cross(i_in, i_out):
        a, b = Hc[i_out], Hc[i_in]
        if b == a: return 0.5*(i_in+i_out)
        f = (45.0 - a)/(b - a); f = min(max(f, 0.0), 1.0)
        return i_out + f*(i_in - i_out)
    in_needle = lambda i: nb_rel is not None and nb_rel[0]-1 <= i <= nb_rel[1]+1
    if ga-1 >= 0 and not in_needle(ga-1):
        z_top = top + cross(ga, ga-1) + 0.5
    elif nb_rel is not None and in_needle(ga-1):
        z_top = top + 0.5*(nb_rel[0] + nb_rel[1]) + 0.5      # edge hidden under the needle: best estimate = band centre
    else:
        z_top = float(top + ga)
    if gb+1 <= L and not in_needle(gb+1):
        z_bot = top + cross(gb, gb+1) + 0.5
    elif nb_rel is not None and in_needle(gb+1):
        z_bot = top + 0.5*(nb_rel[0] + nb_rel[1]) + 0.5
    else:
        z_bot = float(top + gb + 1)
    z_top_row = z_top - 0.5; z_bot_row = z_bot - 0.5
    yellow = float(np.mean((Hc >= 18) & (Hc <= 42)))
    # ---- hard gates + score
    if f_red < 0.30 or yellow < 0.12: return _fail(('red/yellow', top, bot, round(f_red,2), round(yellow,2)))
    if min(f_top, f_bot) < 0.3 or (f_top + f_bot) < 1.0 or f_side < 0.6: return _fail(('outline', top, bot, round(f_top,2), round(f_bot,2), round(f_side,2)))
    if (gb - ga + 1) < max(2, 0.012*L): return _fail('greenlen')
    if ga < 0.05*L or (L - 1 - gb) < 0.05*L: return _fail('zone_at_end')      # red ends always exist
    score = min(1.0, f_top + f_bot)*0.8 + min(1.0, f_side/0.8)*0.8 + (1.0 if f_red >= 0.35 else f_red) + 1.0 + min(1.0, yellow/0.12) + min(1.0, (gb-ga+1)/(0.02*L))
    res = dict(found=True, bar_x0=float(cx0), bar_x1=float(cx1), bar_y0=float(top), bar_y1=float(bot), needle_y=float(needle),
               zone_top=float(z_top_row), zone_bot=float(z_bot_row),
               needle_pos=float((needle-top)/L), zone_lo=float((z_top_row-top)/L), zone_hi=float((z_bot_row+1-top)/L),
               conf=float(score/5.6), score=float(score), needle_at_end=n_at_end, f_outline=(f_top, f_bot, f_side), f_red=f_red, yellow=yellow, photocal=params)
    return res

def detect(img, min_conf=0.62, prev_box=None):
    """prev_box=(bar_x0, bar_x1, bar_y0, bar_y1) of an earlier detection: analyse only its neighbourhood (a few ms
    instead of a full-frame scan).  Falls back to the full frame when the bar is not found there (lost track)."""
    if img is None or img.ndim != 3: return dict(found=False)
    if prev_box is not None:
        r = _detect_roi(img, min_conf, prev_box)
        if r is not None: return r
    return _detect_full(img, min_conf)

def _detect_roi(img, min_conf, box):
    H, W = img.shape[:2]
    try: x0, x1, y0, y1 = [float(v) for v in box]
    except Exception: return None
    bw = max(4.0, x1 - x0); bh = max(20.0, y1 - y0)
    mx = int(round(1.5*bw + 6)); my = int(round(0.3*bh + 12))
    X0 = max(0, int(x0) - mx); X1 = min(W, int(x1) + mx + 1); Y0 = max(0, int(y0) - my); Y1 = min(H, int(y1) + my + 1)
    if X1 - X0 < 6 or Y1 - Y0 < 20: return None
    sub = np.ascontiguousarray(img[Y0:Y1, X0:X1]); Hs, Ws = sub.shape[:2]
    # tracking fast path: analyse the previous bar box directly (one profile analysis, no candidate search)
    mask, _ = _hsv_mask(sub)
    bx = (max(0, int(round(x0)) - X0 - 2), min(Ws - 1, int(round(x1)) - X0 + 2), max(0, int(round(y0)) - Y0), min(Hs - 1, int(round(y1)) - Y0))
    r = _analyse(sub, bx, mask) if (bx[1] > bx[0] and bx[3] > bx[2]) else None
    if r is None or r['conf'] < min_conf:
        r = _detect_full(sub, min_conf)                      # candidate search inside the neighbourhood
    if not r.get('found'): return None
    # the bar must be the one we tracked and must not be cut by the crop border
    if (Y0 > 0 and r['bar_y0'] <= 1) or (Y1 < H and r['bar_y1'] >= (Y1 - Y0) - 2): return None
    if abs(0.5*(r['bar_x0'] + r['bar_x1']) + X0 - 0.5*(x0 + x1)) > bw: return None
    for k in ('bar_x0', 'bar_x1'): r[k] = float(r[k] + X0)
    for k in ('bar_y0', 'bar_y1', 'needle_y', 'zone_top', 'zone_bot'): r[k] = float(r[k] + Y0)
    r['roi'] = (X0, X1, Y0, Y1)
    return r

def _detect_full(img, min_conf=0.62):
    Himg, Wimg = img.shape[:2]
    mask, hsv = _hsv_mask(img)
    # candidate search on a down-scaled mask for big images
    scale = 1.0
    maxdim = max(Himg, Wimg)
    if maxdim > 1400:
        scale = 0.5
        m8 = cv2.erode(mask.astype(np.uint8), np.ones((2, 2), np.uint8))
        small = m8[::2, ::2] > 0; small_img = img[::2, ::2]
    else:
        small = mask; small_img = img
    def run(boxes):
        results = []; seen = []
        for b in boxes:
            x0, x1, y0, y1 = [int(round(v/scale)) for v in b[:4]]
            x0 = max(0, x0-2); x1 = min(Wimg-1, x1+2); y0 = max(0, y0); y1 = min(Himg-1, y1)
            r = _analyse(img, (x0, x1, y0, y1), mask)
            if r is not None and r['conf'] >= min_conf:
                key = (round(r['bar_x0']), round(r['bar_x1']), round(r['bar_y0']), round(r['bar_y1']))
                if key in seen: continue
                seen.append(key); results.append(r)
        return results
    # 1) fast path: connected components of the gradient mask
    results = run(_candidates(small, min_h=10))
    if not results:
        # 2) fallback: per-column run strips (robust to the bar touching other coloured content)
        strips = _merge_boxes(_strip_candidates(small, min_h=10))
        strips = [b for b in strips if (b[3]-b[2]+1) >= 4.0*(b[1]-b[0]+1) and (b[1]-b[0]+1) >= 3]
        strips.sort(key=lambda b: b[3]-b[2], reverse=True)
        strips = [b for b in strips if _dark_flanks(small_img, b)][:40]
        results = run(strips)
    if not results:
        return dict(found=False)
    results.sort(key=lambda r: (r['score'], r['bar_y1']-r['bar_y0']), reverse=True)
    return results[0]
