"""Photometric self-calibration of the meter (bench/augment.py photometric model).

The green-zone edges of the ground truth are defined by a hue threshold (hue = 45 in OpenCV units) in the
*source* image.  Gamma, per-channel gains, clipping and hue rotation move that threshold, so the detector
estimates the photometric parameters of the observed frame and inverts them before thresholding:

    observed_c = Rot_dh( clip( g_c * (alpha * u_c**gamma + beta) ) ),   c in {B, G, R},  u = source/255

Parameters estimated per frame (bot/photocal_weights.npz, MLP trained by tools/photocal_train.py on
simulated distortions of the benchmark sources):  dh (integer hue rotation), gamma, beta_abs (observed
black level, G-channel units, may be negative = dark clipping), kR = gR/gG, kB = gB/gG.

Pure numpy at inference time (no sklearn dependency).
"""
import os
import numpy as np
import cv2

NT = 48                       # profile samples along the bar
_W = None                     # cached weights

# ----------------------------------------------------------------------------------------------------------
# colour helpers (float, OpenCV hue scale 0..180)
def hue_sat(bgr):
    b, g, r = bgr[:, 0], bgr[:, 1], bgr[:, 2]
    mx = np.maximum(np.maximum(r, g), b); mn = np.minimum(np.minimum(r, g), b); d = np.maximum(mx - mn, 1e-6)
    h = np.where(mx == r, 30*(g - b)/d, np.where(mx == g, 60 + 30*(b - r)/d, 120 + 30*(r - g)/d))
    return np.mod(h, 180), (mx - mn)/np.maximum(mx, 1e-6)

def unrotate(bgr, dh):
    """Undo an integer HSV hue rotation (applied by the distortion on uint8 HSV)."""
    if not dh: return bgr.astype(np.float32).copy()
    hsv = cv2.cvtColor(np.clip(bgr, 0, 255).reshape(-1, 1, 3).astype(np.uint8), cv2.COLOR_BGR2HSV).astype(np.int16)
    hsv[..., 0] = (hsv[..., 0] - int(dh)) % 180
    return cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR).reshape(-1, 3).astype(np.float32)

# ----------------------------------------------------------------------------------------------------------
def _resample(vals, t, valid, nt=NT):
    """Bin-average a per-row signal (rows x k) onto nt equal t-bins in [0,1]; fill empty bins from neighbours."""
    vals = np.asarray(vals, np.float32)
    if vals.ndim == 1: vals = vals[:, None]
    out = np.full((nt, vals.shape[1]), np.nan, np.float32)
    idx = np.clip((t*nt).astype(int), 0, nt-1)
    for i in range(nt):
        m = (idx == i) & valid
        if m.any(): out[i] = vals[m].mean(axis=0)
    # fill NaNs by nearest valid bin
    for c in range(out.shape[1]):
        col = out[:, c]; bad = np.isnan(col)
        if bad.all(): col[:] = 0.0
        elif bad.any():
            good = np.where(~bad)[0]
            col[bad] = col[good[np.abs(np.where(bad)[0][:, None] - good[None, :]).argmin(axis=1)]]
    return out

def features(rows_bgr, p80, p20, needle_band=None, outline=None):
    """Feature vector for the photometric calibrator.
    rows_bgr: (n,3) float row medians over the interior columns for rows top..bot of the bar
    p80/p20 : (n,3) per-row 80th / 20th percentiles (clipping evidence)
    needle_band: (a,b) row indices (relative) of the dark needle band to exclude, or None
    outline: (3,) median BGR of the outline next to the bar (black reference) or None"""
    n = len(rows_bgr)
    t = (np.arange(n) + 0.5)/n
    valid = np.ones(n, bool)
    if needle_band is not None:
        a, b = needle_band; valid[max(0, a-1):min(n, b+2)] = False
    h, s = hue_sat(rows_bgr)
    hs = np.mod(h + 90, 180) - 90                     # red centred at 0 (-90..90)
    V = rows_bgr.max(axis=1)
    prof = _resample(np.column_stack([rows_bgr, p80, p20, hs, s*255.0]), t, valid)   # NT x 11
    f = [prof.ravel()/255.0]
    V_ok = V[valid] if valid.any() else V
    glob = [n/1000.0, np.percentile(V_ok, 5)/255.0, np.percentile(V_ok, 50)/255.0, np.percentile(V_ok, 95)/255.0,
            float(np.mean(p80[valid].max(axis=1) >= 250)), float(np.mean(p20[valid].min(axis=1) <= 2))]
    if outline is None: outline = np.zeros(3, np.float32)
    glob += list(np.asarray(outline, np.float32)/255.0)
    if needle_band is not None and needle_band[1] >= needle_band[0]:
        nb = rows_bgr[needle_band[0]:needle_band[1]+1]
        glob += list(np.median(nb, axis=0)/255.0) + [1.0]
    else:
        glob += [0.0, 0.0, 0.0, 0.0]
    f.append(np.asarray(glob, np.float32))
    return np.concatenate(f).astype(np.float32)

# ----------------------------------------------------------------------------------------------------------
def _load():
    global _W
    if _W is None:
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'photocal_weights.npz')
        if os.path.exists(p):
            z = np.load(p)
            _W = dict(mu=z['mu'], sd=z['sd'], ymu=z['ymu'], ysd=z['ysd'],
                      layers=[(z['W%d' % i], z['b%d' % i]) for i in range(int(z['nlayers']))])
        else:
            _W = False
    return _W

def available():
    return bool(_load())

def predict(feat):
    """-> dict(dh, gamma, beta, kR, kB) or None when no weights are installed."""
    W = _load()
    if not W: return None
    x = (feat - W['mu'])/W['sd']
    L = W['layers']
    for i, (A, b) in enumerate(L):
        x = x @ A + b
        if i < len(L) - 1: x = np.maximum(x, 0.0)            # ReLU
    y = x*W['ysd'] + W['ymu']
    dh = int(np.clip(np.round(y[0]), -7, 7))
    return dict(dh=dh, dh_raw=float(y[0]), gamma=float(np.clip(np.exp(y[1]), 0.45, 2.2)),
                beta=float(np.clip(y[2]*255.0, -200, 200)),
                kR=float(np.clip(np.exp(y[3]), 0.62, 1.6)), kB=float(np.clip(np.exp(y[4]), 0.62, 1.6)),
                alpha=float(np.clip(np.exp(y[5])*255.0, 40.0, 700.0)))

def targets_from_desc(desc):
    """Training targets from a bench.augment description dict (same parametrisation as predict())."""
    gain = desc.get('gain', 1.0); offset = desc.get('offset', 0.0); contrast = desc.get('contrast', 1.0)
    gamma = desc.get('gamma', 1.0); cg = desc.get('chan_gain', [1.0, 1.0, 1.0])     # order B,G,R
    beta = (128.0*(1.0 - contrast)*gain + offset)*cg[1]
    alpha = 255.0*gain*contrast*cg[1]
    return np.array([desc.get('hue_shift', 0), np.log(gamma), beta/255.0, np.log(cg[2]/cg[1]), np.log(cg[0]/cg[1]), np.log(alpha/255.0)], np.float32)

# ----------------------------------------------------------------------------------------------------------
def invert(rows_bgr, p80, p20, params, zone_rows=None, g_prior=249.0, b_prior=10.0):
    """Map observed row colours back to (scaled) source units using the estimated parameters.
    Returns (src (n,3) in 0..255-like units, hi (n,3) bright-clip flags, lo (n,3) dark-clip flags)."""
    dh = params['dh']; gamma = params['gamma']; beta = params['beta']
    g = np.array([params['kB'], 1.0, params['kR']], np.float32)
    f = unrotate(rows_bgr, dh); f80 = unrotate(p80, dh); f20 = unrotate(p20, dh)
    hi = (f80 >= 250) | (f >= 248)
    lo = (f20 <= 3) | (f <= 1)
    x = f/g[None, :] - beta                           # = alpha * u**gamma  (alpha unknown, cancels in hue)
    x = np.maximum(x, 0.0)
    # scale: alpha estimated from the bright reference (unclipped G in the zone) else lower bound from 255
    alpha = None
    if zone_rows is not None:
        a, b = zone_rows
        gz = x[a:b+1, 1]; ok = (~hi[a:b+1, 1]) & (f[a:b+1, 1] >= 0.6*np.percentile(f[a:b+1, 1], 90))
        if ok.sum() >= max(3, 0.3*(b - a + 1)):
            alpha = float(np.median(gz[ok]))/((g_prior/255.0)**gamma)
    if alpha is None or alpha <= 1e-3:
        alpha = float(params.get('alpha', max(1e-3, 255.0 - beta)))
    u = np.clip(x/alpha, 0.0, 4.0)**(1.0/gamma)*255.0
    # clipped channels -> priors.  G is ~max throughout the yellow->green transition; a bright-clipped R means
    # R is above the clipping level, which (when the clipping is not information-destroying) lies above the
    # hue-45 edge value, i.e. the row is on the yellow side -> R := 255.  Dark-clipped B -> small.
    u[:, 1] = np.where(hi[:, 1], g_prior, u[:, 1])
    u[:, 2] = np.where(hi[:, 2], 255.0, u[:, 2])
    u[:, 0] = np.where(lo[:, 0], np.minimum(b_prior, u[:, 0]), u[:, 0])
    return u, hi, lo
