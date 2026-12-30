/*  FishFight Meter v3 — external-vision measurement / prediction tool, DRY-RUN ONLY (never sends input).
 *
 *  Core (platform independent, verified on Linux with -DFF_TEST against the locked bench):
 *    vision : 1-D colour profiles of the meter, brightness-adaptive thresholds, vertical or horizontal bar,
 *             dark or light needle (full-darkness sub-pixel centroid, 0.02 px), green-zone edges by 0.5-crossing
 *             interpolation, structural fail-closed detector (0/231 false positives).
 *    timing : billiard unfolding + per-leg least squares over TIME-based windows (rate independent), change-point
 *             test (speed jumps), F-test gated constant-acceleration model, learned bounce points,
 *             dead-time (Smith) prediction of the zone-centre crossing, scalar-Kalman latency model (simulation).
 *  Platform:
 *    Windows : GDI capture (BitBlt into a DIB section), sampling synchronised to the desktop compositor (DwmFlush,
 *              one capture per displayed frame, byte-identical frames skipped), high-resolution waitable timer,
 *              power-throttling (EcoQoS) opt-out, MMCSS "Games" thread, hotkeys F10/F8/F12, foreground "Roblox"
 *              window check (title only, no process handles), black-frame refusal.
 *              RHYTHM CUE: tick-tick-tick-TOCK (0.4 s apart) ending at the predicted zone-centre crossing; the player
 *              presses on the TOCK.  The offset between the TOCK and the player's registered press is learned from
 *              where the needle stops (same dead-time regulator as the bot, applied to the human).  For the ~1.3 s
 *              horizon the plan uses the round-level speed (span^2-weighted over the legs), a confidence gate waits
 *              for the next crossing while the fit is too fresh, and the beats follow the latest estimate of the
 *              chosen crossing (the last tick is placed from a ~0.45 s prediction).
 *              No SendInput / no process access of any kind.
 *    Test    : -DFF_TEST builds the Linux harness ("vis <list>" and "agent" stdin protocol).
 *
 *  Build:  zig cc -target x86_64-windows-gnu -O2 -s fishfight.c -o FishFight_Meter.exe -lgdi32 -luser32 -lwinmm
 *          gcc -O2 -DFF_TEST fishfight.c -o fftest -lm
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>

typedef unsigned char u8;
static int imax(int a, int b) { return a > b ? a : b; }
static int imin(int a, int b) { return a < b ? a : b; }
static double dmax(double a, double b) { return a > b ? a : b; }
static double dmin(double a, double b) { return a < b ? a : b; }
static int iround(double x) { return (int)floor(x + 0.5); }

/* growable scratch buffer */
typedef struct { void* p; size_t cap; } Buf;
static void* need(Buf* b, size_t n) { if (n > b->cap) { b->p = realloc(b->p, n); b->cap = n; } return b->p; }

/* ============================================================================================ vision */
static double g_gain = 1.0;
static int T_MX = 90, T_SAT = 70, T_DARK = 80, T_FLANK = 90, T_GB = 10, T_ACHRO = 30;
static int USE_ACHRO = 0;
static int NEEDLE_MODE = 2;   /* needle centre: 2 = full-darkness centroid (0.019 px, baseline a82 style), 0 = half-peak-thresholded centroid (v2, 0.027 px) */   /* flank may be achromatic (grey/white outline) instead of dark: theme robustness, see REPORT_v3 */
/* 'outline' pixel for the flank tests: dark, or (optionally) achromatic = not part of the coloured gradient */
static inline int outline_px(const u8* img, int i, const u8* V) {
    if (V[i] <= T_DARK) return 1;
    if (!USE_ACHRO) return 0;
    int b = img[i * 4], g = img[i * 4 + 1], r = img[i * 4 + 2];
    int mx = r > g ? r : g; if (b > mx) mx = b; int mn = r < g ? r : g; if (b < mn) mn = b;
    return mx - mn <= T_ACHRO;
}
#define HIST 20
#define FLANK 3

/* every absolute level scales with the frame's own white point (99.5th percentile of max(R,G,B), ref 235) */
static void vis_set_gain(const u8* img, int np) {
    int h[256]; memset(h, 0, sizeof h);
    int step = np > 40000 ? np / 40000 : 1, cnt = 0;
    for (int i = 0, o = 0; i < np; i += step, o += 4 * step) {
        int mx = img[o] > img[o + 1] ? img[o] : img[o + 1]; if (img[o + 2] > mx) mx = img[o + 2];
        h[mx]++; cnt++;
    }
    int acc = 0, wp = 255;
    for (int v = 255; v >= 0; v--) { acc += h[v]; if (acc * 200 >= cnt) { wp = v; break; } }
    double g = wp / 235.0; if (g > 1) g = 1; if (g < 0.3) g = 0.3;
    g_gain = g;
    T_MX = iround(90 * g); T_SAT = iround(70 * g); T_DARK = iround(80 * g); T_FLANK = iround(90 * g); T_GB = iround(10 * g); T_ACHRO = iround(30 * g);
}
/* dst (h x w) = transpose of src (w x h): the vertical-bar code then reads a horizontal meter */
static void vis_transpose(const u8* src, int w, int h, u8* dst) {
    for (int y = 0; y < h; y++) {
        const u8* s = src + (size_t)y * w * 4;
        for (int x = 0; x < w; x++, s += 4) {
            u8* d = dst + ((size_t)x * h + y) * 4;
            d[0] = s[0]; d[1] = s[1]; d[2] = s[2]; d[3] = s[3];
        }
    }
}
static int colourful(int b, int g, int r) {
    int mx = r > g ? r : g; if (b > mx) mx = b;
    int mn = r < g ? r : g; if (b < mn) mn = b;
    return mx >= T_MX && (mx - mn) >= T_SAT && b * 100 <= 60 * mx;
}
/* longest run of 1s allowing up to maxGap consecutive 0s inside; returns its length (0 if none) */
static int longest_run(const u8* f, int n, int maxGap, int* start, int* end) {
    int bestLen = 0, s = -1, gap = 0, last = -1; *start = -1; *end = -1;
    for (int i = 0; i < n; i++) {
        if (f[i]) { if (s < 0) s = i; last = i; gap = 0; }
        else if (s >= 0) {
            gap++;
            if (gap > maxGap) {
                if (last - s + 1 > bestLen) { bestLen = last - s + 1; *start = s; *end = last; }
                s = -1; gap = 0;
            }
        }
    }
    if (s >= 0 && last - s + 1 > bestLen) { bestLen = last - s + 1; *start = s; *end = last; }
    return bestLen;
}
/* absorb further runs separated by gaps <= max(3, frac * current length) */
static int extend_run(const u8* f, int n, int* start, int* end, double frac) {
    int changed = 1;
    while (changed) {
        changed = 0; int maxGap = imax(3, (int)(frac * (*end - *start + 1)));
        int j = *end + 1, g = 0;
        while (j < n && !f[j] && g < maxGap) { j++; g++; }
        if (j < n && f[j] && g > 0 && g <= maxGap) { while (j + 1 < n && f[j + 1]) j++; *end = j; changed = 1; }
        j = *start - 1; g = 0;
        while (j >= 0 && !f[j] && g < maxGap) { j--; g++; }
        if (j >= 0 && f[j] && g > 0 && g <= maxGap) { while (j - 1 >= 0 && f[j - 1]) j--; *start = j; changed = 1; }
    }
    return *end - *start + 1;
}
static Buf fb_cm, fb_V, fb_run, fb_col, fb_cov;
/* search a (half-size) image for the meter; out = {x0, x1, top, bot} in that image; returns 1 when found */
static int find_bar(const u8* img, int w, int h, int out[4]) {
    u8* cm = (u8*)need(&fb_cm, (size_t)w * h); u8* V = (u8*)need(&fb_V, (size_t)w * h);
    for (int i = 0, o = 0; i < w * h; i++, o += 4) {
        int b = img[o], g = img[o + 1], r = img[o + 2];
        cm[i] = (u8)colourful(b, g, r);
        int mx = r > g ? r : g; if (b > mx) mx = b; V[i] = (u8)mx;
    }
    int minLen = imax(30, (int)(0.10 * h));
    int* runLen = (int*)need(&fb_run, sizeof(int) * (size_t)w);
    u8* col = (u8*)need(&fb_col, (size_t)h); u8* cov = (u8*)need(&fb_cov, (size_t)h);
    for (int x = 0; x < w; x++) {
        int cnt = 0;
        for (int y = 0; y < h; y++) { col[y] = cm[y * w + x]; if (col[y]) cnt++; }
        if (cnt < minLen) { runLen[x] = 0; continue; }
        int a, b; int L = longest_run(col, h, 3, &a, &b);
        runLen[x] = L > 0 ? extend_run(col, h, &a, &b, 0.10) : 0;
    }
    int found = 0, bestHt = 0, xx = 0;
    while (xx < w) {
        if (runLen[xx] < minLen) { xx++; continue; }
        int x0 = xx; xx++;
        while (xx < w && runLen[xx] >= minLen) xx++;
        int x1 = xx - 1, wd = x1 - x0 + 1;
        if (wd < 3) continue;
        for (int y = 0; y < h; y++) {
            int c = 0; for (int x = x0; x <= x1; x++) if (cm[y * w + x]) c++;
            cov[y] = (u8)(c * 10 >= wd * 7);
        }
        int top, bot; int ht = longest_run(cov, h, 3, &top, &bot);
        if (ht <= 0) continue;
        ht = extend_run(cov, h, &top, &bot, 0.10);
        if (ht < minLen || ht < 5 * wd || ht > 40 * wd) continue;
        int ok = 1;                                     /* dark outline on both sides (image border counts) */
        for (int side = 0; side < 2 && ok; side++) {
            int ca = side == 0 ? x0 - 1 : x1 + 1, cb = side == 0 ? x0 - 2 : x1 + 2;
            int ha = ca >= 0 && ca < w, hb = cb >= 0 && cb < w;
            if (!ha && !hb) continue;
            int c = 0;
            for (int y = top; y <= bot; y++) {
                int d = (ha && outline_px(img, y * w + ca, V)) || (hb && outline_px(img, y * w + cb, V));
                if (d) c++;
            }
            if (c * 2 < ht) ok = 0;
        }
        if (!ok) continue;
        int xc = (x0 + x1) / 2, n = ht, e = imax(2, (int)(0.08 * n));   /* red at >= 1 end, green inside */
        int redTop = 0, redBot = 0, nGreen = 0;
        for (int i = 0; i < n; i++) {
            int o = ((top + i) * w + xc) * 4; int b = img[o], g = img[o + 1], r = img[o + 2];
            if (i < e && r * 10 >= 14 * g) redTop++;
            if (i >= n - e && r * 10 >= 14 * g) redBot++;
            if (i >= e && i < n - e && g > r && g > b) nGreen++;
        }
        if (redTop * 10 < 4 * e && redBot * 10 < 4 * e) continue;
        if (nGreen < imax(2, (int)(0.02 * n))) continue;
        if (!found || ht > bestHt) { out[0] = x0; out[1] = x1; out[2] = top; out[3] = bot; bestHt = ht; found = 1; }
    }
    return found;
}

typedef struct { int x0, x1, top, bot; int* hist; int histLen; int frame; } BarState;
typedef struct { double needle, zlo, zhi; int top, bot, x0, x1, L; } Meas;
static void bar_state_init(BarState* st) { st->x0 = st->x1 = st->top = st->bot = -1; st->hist = NULL; st->histLen = 0; st->frame = 1; }

/* relative dip profile: d[i] = 1 - X[i] / max(X over +-k rows), k = max(3, 4 % of the bar length) */
static void dip_profile(const double* X, int top, int n, int L, double* d) {
    int k = imax(3, (int)(0.04 * L));
    const double* Xs = X + top;
    for (int i = 0; i < n; i++) {
        double vl = 0; int a0 = imax(0, i - k), b0 = imin(n - 1, i + k);
        for (int j = a0; j <= b0; j++) if (Xs[j] > vl) vl = Xs[j];
        if (vl < 1e-6) vl = 1e-6;
        d[i] = 1.0 - Xs[i] / vl;
    }
}
static Buf pd_dip;
/* deepest run of d >= 0.35 (gaps of 1 allowed) with a needle-like length; runs touching the ends are ignored */
static void pick_dip(const double* d, int n, int L, int* bestA, int* bestB, double* bestPk) {
    u8* dip = (u8*)need(&pd_dip, (size_t)n);
    for (int i = 0; i < n; i++) dip[i] = (u8)(d[i] >= 0.35);
    if (n >= 4) { dip[0] = 0; dip[1] = 0; dip[n - 1] = 0; dip[n - 2] = 0; }
    *bestA = -1; *bestB = -1; *bestPk = -1;
    int minLd = imax(2, (int)(0.006 * L)), maxLd = (int)(0.08 * L), i0 = 0;
    while (i0 < n) {
        if (!dip[i0]) { i0++; continue; }
        int a = i0, b = i0;
        while (b + 1 < n && (dip[b + 1] || (b + 2 < n && dip[b + 2]))) b++;
        int Ld = b - a + 1; double pk = 0; for (int j = a; j <= b; j++) if (d[j] > pk) pk = d[j];
        if (Ld >= minLd && Ld <= maxLd && pk > *bestPk) { *bestPk = pk; *bestA = a; *bestB = b; }
        i0 = b + 1;
    }
}
static Buf ms_cm, ms_V, ms_frac, ms_rows, ms_flags, ms_d, ms_ratio, ms_green;
/* per-frame measurement on a full-res ROI (bar roughly vertical); returns 1 and fills m, or 0 when unreadable */
static int measure(const u8* roi, int W, int H, BarState* st, Meas* m) {
    u8* cm = (u8*)need(&ms_cm, (size_t)W * H); u8* Vimg = (u8*)need(&ms_V, (size_t)W * H);
    for (int i = 0, o = 0; i < W * H; i++, o += 4) {
        int b = roi[o], g = roi[o + 1], r = roi[o + 2];
        cm[i] = (u8)colourful(b, g, r);
        int mx = r > g ? r : g; if (b > mx) mx = b; Vimg[i] = (u8)mx;
    }
    int ra = 0, rb = H - 1;
    if (st->top >= 0) { ra = imax(0, st->top); rb = imin(H - 1, st->bot); }
    int nr = rb - ra + 1;
    double* frac = (double*)need(&ms_frac, sizeof(double) * (size_t)W); int jmax = 0;
    for (int x = 0; x < W; x++) {
        int c = 0; for (int y = ra; y <= rb; y++) if (cm[y * W + x]) c++;
        frac[x] = (double)c / nr; if (frac[x] > frac[jmax]) jmax = x;
    }
    int xc = st->x0 >= 0 ? (st->x0 + st->x1) / 2 : jmax;
    if (xc < 0 || xc >= W || frac[xc] < 0.5) { if (frac[jmax] < 0.5) return 0; xc = jmax; }
    int x0 = xc, x1 = xc;
    while (x0 > 0 && frac[x0 - 1] >= 0.5) x0--;
    while (x1 < W - 1 && frac[x1 + 1] >= 0.5) x1++;
    if (x1 - x0 + 1 < 4) return 0;
    st->x0 = x0; st->x1 = x1;
    int bw = x1 - x0 + 1, c0 = x0 + bw / 4, c1 = x1 - bw / 4;
    if (c1 < c0) { c0 = (x0 + x1) / 2; c1 = c0; }
    int nc = c1 - c0 + 1;
    double* rows = (double*)need(&ms_rows, sizeof(double) * 6 * (size_t)H);
    double *Rm = rows, *Gm = rows + H, *Bm = rows + 2 * H, *Vm = rows + 3 * H, *Sm = rows + 4 * H, *covf = rows + 5 * H;
    u8* flags = (u8*)need(&ms_flags, 2 * (size_t)H); u8 *good = flags, *seen = flags + H;
    for (int y = 0; y < H; y++) {
        double sr = 0, sg = 0, sb = 0;
        for (int x = c0; x <= c1; x++) { int o = (y * W + x) * 4; sb += roi[o]; sg += roi[o + 1]; sr += roi[o + 2]; }
        Rm[y] = sr / nc; Gm[y] = sg / nc; Bm[y] = sb / nc;
        double v = Rm[y] > Gm[y] ? Rm[y] : Gm[y]; if (Bm[y] > v) v = Bm[y]; Vm[y] = v;
        double mn3 = Rm[y] < Gm[y] ? Rm[y] : Gm[y]; if (Bm[y] < mn3) mn3 = Bm[y]; Sm[y] = v > 1 ? (v - mn3) / v : 0;
        int cc = 0; for (int x = x0; x <= x1; x++) if (cm[y * W + x]) cc++;
        covf[y] = (double)cc / bw;
        int l = 1, r = 1;
        if (x0 > 0) { int mn = 255, ac = 0; for (int x = imax(0, x0 - FLANK); x < x0; x++) { if (Vimg[y * W + x] < mn) mn = Vimg[y * W + x]; if (USE_ACHRO && outline_px(roi, y * W + x, Vimg)) ac = 1; } l = mn <= T_FLANK || ac; }
        if (x1 < W - 1) { int mn = 255, ac = 0; for (int x = x1 + 1; x <= imin(W - 1, x1 + FLANK); x++) { if (Vimg[y * W + x] < mn) mn = Vimg[y * W + x]; if (USE_ACHRO && outline_px(roi, y * W + x, Vimg)) ac = 1; } r = mn <= T_FLANK || ac; }
        good[y] = (u8)((l && r) || covf[y] >= 0.7 || ((l || r) && covf[y] >= 0.5));
    }
    int Lest = st->top >= 0 ? (st->bot - st->top) : H;
    if (st->hist == NULL || st->histLen != H) {
        st->hist = (int*)realloc(st->hist, sizeof(int) * (size_t)H); st->histLen = H;
        for (int y = 0; y < H; y++) st->hist[y] = -1000000;
    }
    for (int y = 0; y < H; y++) if (good[y]) st->hist[y] = st->frame;
    st->frame++;
    for (int y = 0; y < H; y++) seen[y] = (u8)(st->hist[y] > st->frame - 1 - HIST);
    int top, bot; int Lr = longest_run(seen, H, 3, &top, &bot);
    if (Lr < 20) return 0;
    while (top < bot && covf[top] < 0.3) top++;
    while (bot > top && covf[bot] < 0.3) bot--;
    if (bot - top + 1 < 20) return 0;
    if (st->top >= 0 && abs(top - st->top) <= 0.06 * Lest && abs(bot - st->bot) <= 0.06 * Lest) {
        top = imin(top, st->top); bot = imax(bot, st->bot);
    }
    st->top = top; st->bot = bot;
    int L = bot - top, n = L + 1;
    m->needle = -1; m->zlo = -1; m->zhi = -1; m->top = top; m->bot = bot; m->x0 = x0; m->x1 = x1; m->L = L;
    /* needle: dark dip of brightness first, light needle = dip of saturation as the fallback */
    int ndA = -1, ndB = -1, bestA, bestB; double bestPk;
    double* d = (double*)need(&ms_d, sizeof(double) * (size_t)n);
    dip_profile(Vm, top, n, L, d);
    pick_dip(d, n, L, &bestA, &bestB, &bestPk);
    if (bestA < 0) { dip_profile(Sm, top, n, L, d); pick_dip(d, n, L, &bestA, &bestB, &bestPk); }
    if (bestA >= 0) {
        int a2 = imax(0, bestA - 1), b2 = imin(n - 1, bestB + 1);
        double sw = 0, swi = 0;
        for (int j = a2; j <= b2; j++) {
            double ww = NEEDLE_MODE == 2 ? d[j] : d[j] - 0.5 * bestPk;
            if (ww > 0) { sw += ww; swi += ww * j; }
        }
        if (sw > 0) {
            m->needle = (swi / sw) / L; ndA = bestA; ndB = bestB;
            while (ndA - 1 > 0 && d[ndA - 1] >= 0.2) ndA--;
            while (ndB + 1 < n - 1 && d[ndB + 1] >= 0.2) ndB++;
        }
    }
    /* green zone: ratio (R-B)/(G-B) <= 0.5, sub-pixel edges by linear interpolation of the 0.5 crossing */
    double* ratio = (double*)need(&ms_ratio, sizeof(double) * (size_t)n); u8* green = (u8*)need(&ms_green, (size_t)n);
    for (int i = 0; i < n; i++) {
        double R = Rm[top + i], G = Gm[top + i], B = Bm[top + i];
        double den = G - B; if (den < 1) den = 1;
        ratio[i] = (R - B) / den;
        green[i] = (u8)((G > B + T_GB) && ratio[i] <= 0.5);
    }
    if (ndA >= 0) for (int i = ndA; i <= ndB; i++) green[i] = 1;
    int ga, gb; int Lg = longest_run(green, n, imax(2, (int)(0.02 * L)), &ga, &gb);
    if (Lg >= imax(3, (int)(0.015 * L)) && ga > 0 && gb < n - 1) {
        int hidLo = ndA >= 0 && ndA - 1 <= ga && ga <= ndB + 1;
        int hidHi = ndA >= 0 && ndA - 1 <= gb && gb <= ndB + 1;
        if (!hidLo) {
            double r0 = ratio[ga - 1], r1 = ratio[ga];
            double f = r0 > r1 ? (r0 - 0.5) / (r0 - r1) : 0.5; if (f < 0) f = 0; if (f > 1) f = 1;
            m->zlo = (ga - 1 + f + 0.5) / L;
        }
        if (!hidHi) {
            double r0 = ratio[gb], r1 = ratio[gb + 1];
            double f = r1 > r0 ? (0.5 - r0) / (r1 - r0) : 0.5; if (f < 0) f = 0; if (f > 1) f = 1;
            m->zhi = (gb + f + 0.5) / L;
        }
    }
    return 1;
}
/* (almost) entirely black capture -> never press on it */
static int is_black(const u8* img, int np) {
    long dark = 0;
    for (int i = 0, o = 0; i < np; i++, o += 4) {
        int mx = img[o] > img[o + 1] ? img[o] : img[o + 1]; if (img[o + 2] > mx) mx = img[o + 2];
        if (mx <= 3) dark++;
    }
    return dark * 1000 >= (long)np * 999;
}

/* ============================================================================================ agent */
#define TAU_MIN 0.005
#define TAU_MAX 0.120
#define NMAX 512
static int FIT_N = 400;                 /* fit window: newest <= FIT_N samples within 0.5 s (time-based, rate independent) */
static double CHG_SPAN = 0.10;          /* change-point test spans the newest >= 0.10 s (min 6 samples) */
static int USE_CA = 1, USE_CHANGE = 1, USE_KALMAN = 1, RVAR_MODE = 0, USE_GATE = 0, USE_LEAD = 1;   /* GATE: tried, no gain (DESIGN.md); LEAD: displayed-period lead, +0.17 % on g4 */
static double GATE_P0 = 0.985, GATE_T = 6.3, LEAD_K = 1.0;   /* lead = LEAD_K x current displayed period (staircase delay P/2 + registration delay P/2) */   /* required hit probability at round start, decays linearly to 0 at GATE_T seconds */
#define KAL_P0 (0.025 * 0.025)      /* prior variance of the latency (s^2): +-25 ms */
#define KAL_R  (0.006 * 0.006)      /* one press measures the latency to about +-6 ms (frame quantisation) */
#define KAL_Q  (0.002 * 0.002)      /* the latency may drift ~2 ms per round */
typedef struct {
    double tau; int nUpd;
    double lo, hi; int nLo, nHi;
    double period;
    double t[NMAX], p[NMAX]; int n;
    int dir; double ext; int extI; int haveExt;
    int fitOk; double a, b, rms; int nFit; double span;
    int havePrev; double pa, pb; int pn;
    int haveZone; double zlo, zhi;
    int havePlan; double planTc, planQc, planBq, planLo, planS;
    int havePrevT; double prevT; int nOut;
    int caOk; double caA, caB, caC, caT; int nChange, nCa; double tFresh;
    double nextTc;                       /* earliest predicted crossing (for adaptive read rate); -1 unknown */
    double tauP;                         /* Kalman variance of tau */
    double fitTref, fitXbar, fitSxx; int fitNn;   /* regression geometry for the crossing-time variance */
    double t0; int haveT0;               /* first sample time of the round */
    double stepP, lastP, tLastChg; int haveLastP, haveLastChg; double stepHist[8]; int stepK; double rqHist[8]; int rqK; double rqP;   /* displayed-frame period estimate (staircase step length) */
    double lastP_hit;                    /* last computed hit probability (for logs) */
    int nSkip;                           /* crossings skipped by the confidence gate */
    double planR;                        /* measurement variance for the pending press */
    int useVRound; double vrSum, vrW; int vrN;   /* cue mode: round-level speed = span^2*n weighted mean of |b| over the finished legs (speed is constant inside a round) */
} Agent;
static void agent_init(Agent* g) { memset(g, 0, sizeof *g); g->tau = 0.040; g->lo = 0.0; g->hi = 1.0; g->period = 0.016; g->rms = 1; g->tFresh = -1; g->nextTc = -1; g->tauP = KAL_P0; }
static void agent_start_round(Agent* g) {
    g->n = 0; g->dir = 0; g->haveExt = 0; g->extI = -1;
    g->fitOk = 0; g->a = 0; g->b = 0; g->rms = 1; g->nFit = 0; g->span = 0;
    g->havePrev = 0; g->haveZone = 0; g->havePlan = 0; g->havePrevT = 0; g->nOut = 0; g->caOk = 0; g->tFresh = -1; g->nextTc = -1;
    g->haveT0 = 0; g->stepP = -1; g->haveLastP = 0; g->haveLastChg = 0; g->stepK = 0; g->rqK = 0; g->rqP = -1; g->lastP_hit = -1; g->fitSxx = 0; g->fitNn = 0;
    g->vrSum = 0; g->vrW = 0; g->vrN = 0;
}
static void agent_set_zone(Agent* g, double l, double h) { g->zlo = dmin(l, h); g->zhi = dmax(l, h); g->haveZone = 1; }
static void agent_drop_front(Agent* g, int cut) {
    memmove(g->t, g->t + cut, sizeof(double) * (size_t)(g->n - cut));
    memmove(g->p, g->p + cut, sizeof(double) * (size_t)(g->n - cut));
    g->n -= cut;
}
static void agent_fit_inner(Agent* g, int allowChange);
static void agent_fit(Agent* g) { agent_fit_inner(g, 1); }
static void agent_fit_inner(Agent* g, int allowChange) {
    g->caOk = 0;
    int nAll = g->n;
    if (nAll < 4) return;
    const double* t = g->t; const double* p = g->p;
    int i0 = imax(0, nAll - FIT_N);
    while (i0 < nAll - 1 && t[i0] < t[nAll - 1] - 0.5) i0++;
    int m = nAll - i0;
    u8 keep[NMAX]; for (int i = 0; i < m; i++) keep[i] = 1;
    double tref = t[nAll - 1], a0 = 0, bb = 0, r = 0;
    for (int it = 0; it < 2; it++) {
        int n = 0; double sx = 0, sy = 0, sxx = 0, sxy = 0;
        for (int i = 0; i < m; i++) {
            if (!keep[i]) continue;
            double x = t[i0 + i] - tref, y = p[i0 + i];
            n++; sx += x; sy += y; sxx += x * x; sxy += x * y;
        }
        if (n < 4) return;
        g->fitTref = tref; g->fitXbar = sx / n; g->fitSxx = sxx - sx * sx / n; g->fitNn = n;
        double den = n * sxx - sx * sx;
        if (den <= 1e-12) return;
        bb = (n * sxy - sx * sy) / den; a0 = (sy - bb * sx) / n;
        double ss = 0;
        for (int i = 0; i < m; i++) if (keep[i]) { double rr = p[i0 + i] - (a0 + bb * (t[i0 + i] - tref)); ss += rr * rr; }
        r = sqrt(ss / n);
        if (it == 0) {
            double thr = dmax(3 * r, 0.006); int changed = 0;
            for (int i = 0; i < m; i++) if (keep[i] && fabs(p[i0 + i] - (a0 + bb * (t[i0 + i] - tref))) > thr) { keep[i] = 0; changed = 1; }
            if (!changed) break;
        }
    }
    double first = 0, last = 0; int cnt = 0;
    for (int i = 0; i < m; i++) if (keep[i]) { if (cnt == 0) first = t[i0 + i]; last = t[i0 + i]; cnt++; }
    /* change-point test: newest 6 samples all on one side of the line by clearly more than the older noise,
       needle away from the ends (a bounce looks the same) -> the speed changed: forget everything before them */
    int K = 6;                                       /* newest K samples = at least CHG_SPAN seconds, at least 6 samples */
    while (K < m && t[nAll - 1] - t[nAll - K] < CHG_SPAN) K++;
    if (USE_CHANGE && allowChange && cnt >= K + 8 && nAll >= K + 8 && m >= K + 4) {
        int c6 = 0, pos = 0; double sAbs = 0, ssOld = 0; int nOld = 0;
        for (int i = m - 1; i >= m - K; i--) {
            double rr = p[i0 + i] - (a0 + bb * (t[i0 + i] - tref));
            c6++; if (rr > 0) pos++; sAbs += fabs(rr);
        }
        for (int i = 0; i < m - K; i++) if (keep[i]) { double rr = p[i0 + i] - (a0 + bb * (t[i0 + i] - tref)); ssOld += rr * rr; nOld++; }
        double rOld = nOld > 0 ? sqrt(ssOld / nOld) : 1;
        double pl = p[nAll - 1], S0 = g->hi - g->lo, u = S0 > 0.3 ? (pl - g->lo) / S0 : 0.5;
        if (c6 == K && (pos == 0 || pos == K) && sAbs / K > dmax(3 * rOld, 0.004) && u > 0.1 && u < 0.9) {
            int cut = nAll - K;
            agent_drop_front(g, cut); g->extI -= cut; if (g->extI < 0) { g->extI = 0; g->ext = g->p[0]; }
            g->havePrev = 0; g->nChange++; g->tFresh = g->t[g->n - 1]; g->vrSum = 0; g->vrW = 0; g->vrN = 0;
            agent_fit_inner(g, 0);
            return;
        }
    }
    g->a = a0 - bb * tref; g->b = bb; g->rms = r; g->nFit = cnt; g->span = last - first;
    g->fitOk = cnt >= 8 && g->span >= 0.12 && fabs(bb) >= 0.05 && r <= 0.02;
    if (!g->fitOk && g->tFresh >= 0 && t[nAll - 1] - g->tFresh < 0.25 && cnt >= 6 && g->span >= 0.05 && fabs(bb) >= 0.05 && r <= 0.015) g->fitOk = 1;
    /* F-test gated constant-acceleration model */
    if (USE_CA && g->fitOk && cnt >= 16 && g->span >= 0.25 && r >= 0.004) {
        double s0 = 0, s1 = 0, s2 = 0, s3 = 0, s4 = 0, sy = 0, sxy = 0, sxxy = 0;
        for (int i = 0; i < m; i++) {
            if (!keep[i]) continue;
            double x = t[i0 + i] - tref, y = p[i0 + i], x2 = x * x;
            s0++; s1 += x; s2 += x2; s3 += x2 * x; s4 += x2 * x2; sy += y; sxy += x * y; sxxy += x2 * y;
        }
        double D = s0 * (s2 * s4 - s3 * s3) - s1 * (s1 * s4 - s3 * s2) + s2 * (s1 * s3 - s2 * s2);
        if (fabs(D) > 1e-18) {
            double A = (sy * (s2 * s4 - s3 * s3) - s1 * (sxy * s4 - s3 * sxxy) + s2 * (sxy * s3 - s2 * sxxy)) / D;
            double B = (s0 * (sxy * s4 - s3 * sxxy) - sy * (s1 * s4 - s3 * s2) + s2 * (s1 * sxxy - sxy * s2)) / D;
            double C = (s0 * (s2 * sxxy - sxy * s3) - s1 * (s1 * sxxy - sxy * s2) + sy * (s1 * s3 - s2 * s2)) / D;
            double rssCa = 0;
            for (int i = 0; i < m; i++) if (keep[i]) { double x = t[i0 + i] - tref; double rr = p[i0 + i] - (A + B * x + C * x * x); rssCa += rr * rr; }
            double rssCv = r * r * cnt;
            double F = rssCa > 1e-12 ? (rssCv - rssCa) / (rssCa / (cnt - 3)) : 1e9;
            if (F >= 40 && fabs(C) * 0.09 >= 0.01 && (B > 0) == (bb > 0)) { g->caOk = 1; g->caA = A; g->caB = B; g->caC = C; g->caT = tref; g->nCa++; }
        }
    }
    if (g->fitOk && g->havePrev && cnt >= 10) {        /* bounce point from the intersection of two legs */
        if ((g->pb > 0) != (bb > 0) && fabs(g->pb - bb) > 0.1) {
            double ts = (g->a - g->pa) / (g->pb - bb), ps = g->pa + g->pb * ts;
            if (g->pb > 0 && ps >= 0.85 && ps <= 1.06) { g->nHi++; double gg = g->nHi <= 3 ? 0.5 : 0.2; g->hi += gg * (ps - g->hi); }
            else if (g->pb < 0 && ps >= -0.06 && ps <= 0.15) { g->nLo++; double gg = g->nLo <= 3 ? 0.5 : 0.2; g->lo += gg * (ps - g->lo); }
        }
        g->havePrev = 0;
    }
}
static void agent_new_leg(Agent* g, double tt, double pp) {
    if (g->fitOk && g->nFit >= 8) { g->havePrev = 1; g->pa = g->a; g->pb = g->b; g->pn = g->nFit; } else g->havePrev = 0;
    if (g->fitOk && g->nFit >= 8 && g->span >= 0.12) {   /* weight ~ 1/var(b) of a uniformly sampled LS slope */
        double w = g->nFit * g->span * g->span; g->vrSum += w * fabs(g->b); g->vrW += w; g->vrN++;
    }
    int i = imax(0, g->extI);
    if (i > 0) agent_drop_front(g, i);
    if (g->n >= NMAX) agent_drop_front(g, 1);
    g->t[g->n] = tt; g->p[g->n] = pp; g->n++;
    g->dir = -g->dir; g->ext = pp; g->extI = g->n - 1; g->haveExt = 1;
    g->fitOk = 0; g->nFit = 0;
    agent_fit(g);
}
static double trimmed_mean8(const double* h, int m) {   /* mean of the central values of up to 8 samples (2 trimmed each side when m >= 6) */
    double v[8]; memcpy(v, h, m * sizeof(double));
    for (int i = 1; i < m; i++) { double x = v[i]; int j = i - 1; while (j >= 0 && v[j] > x) { v[j + 1] = v[j]; j--; } v[j + 1] = x; }
    int lo = m >= 6 ? 2 : (m >= 3 ? 1 : 0), hi = m - lo; double acc = 0; for (int i = lo; i < hi; i++) acc += v[i];
    return acc / (hi - lo);
}
static void agent_add(Agent* g, double tt, double pp, int valid) {
    if (g->havePrevT) {
        double dt = tt - g->prevT;
        if (dt > 0.002 && dt < 0.1) {
            g->period = 0.9 * g->period + 0.1 * dt;
            g->rqHist[g->rqK % 8] = dt; g->rqK++;            /* read period for the lead: same trimmed-mean statistic as stepP, so both follow a rate change together */
            g->rqP = trimmed_mean8(g->rqHist, g->rqK < 8 ? g->rqK : 8);
        }
    }
    g->prevT = tt; g->havePrevT = 1;
    if (!g->haveT0) { g->t0 = tt; g->haveT0 = 1; }
    if (!valid) return;
    {   /* displayed-frame period from the staircase of read values: a read shows a NEW frame when it moved by more than half
           the expected per-frame step (threshold adapts to speed x period, floor 4 mbar = 3 sigma of the read noise difference);
           the period is the median of the last 3 step lengths (one stutter cannot corrupt it). */
        double thr = 0.004; if (g->fitOk && g->stepP > 0) thr = dmax(0.004, 0.5 * fabs(g->b) * g->stepP);
        if (g->haveLastP && fabs(pp - g->lastP) > thr) {
            if (g->haveLastChg) {
                double ds = tt - g->tLastChg;
                if (ds > 0.003 && ds < 0.1) {       /* trimmed mean of the last 8 step lengths (drops the 2 shortest + 2 longest: stutters, double steps) */
                    g->stepHist[g->stepK % 8] = ds; g->stepK++;
                    g->stepP = trimmed_mean8(g->stepHist, g->stepK < 8 ? g->stepK : 8);
                }
            }
            g->tLastChg = tt; g->haveLastChg = 1; g->lastP = pp;
        } else if (!g->haveLastP) { g->lastP = pp; }
        g->haveLastP = 1;
    }
    if (g->fitOk) { double pr = g->a + g->b * tt; if (fabs(pp - pr) > 0.12 && g->nOut < 3) { g->nOut++; return; } }
    g->nOut = 0;
    if (g->dir != 0 && g->haveExt) {
        double back = g->dir > 0 ? (g->ext - pp) : (pp - g->ext);
        if (back >= 0.02) { agent_new_leg(g, tt, pp); return; }
    }
    if (g->n >= NMAX) { agent_drop_front(g, 1); g->extI -= 1; }
    g->t[g->n] = tt; g->p[g->n] = pp; g->n++;
    if (g->dir == 0) {
        if (g->n >= 5 && g->t[g->n - 1] - g->t[0] >= 0.03) {
            double dp = g->p[g->n - 1] - g->p[0];
            if (fabs(dp) >= 0.02) { g->dir = dp > 0 ? 1 : -1; g->ext = pp; g->extI = g->n - 1; g->haveExt = 1; }
        }
    } else {
        if ((g->dir > 0 && pp >= g->ext) || (g->dir < 0 && pp <= g->ext)) { g->ext = pp; g->extI = g->n - 1; }
    }
    { int cut = 0; while (g->n - cut > 8 && g->t[g->n - 1] - g->t[cut] > 1.0) cut++;   /* keep <= 1 s of history (rate independent) */
      if (cut > 0) { agent_drop_front(g, cut); g->extI -= cut; if (g->extI < 0) { g->extI = 0; g->ext = g->p[0]; } } }
    agent_fit(g);
}
/* press time (same clock as tt) or a negative number when no press is due yet */
static double agent_update(Agent* g, double tt, double pp, int valid) {
    agent_add(g, tt, pp, valid);
    g->nextTc = -1;
    if (!g->haveZone || !g->fitOk) return -1;
    double S = g->hi - g->lo;
    if (S < 0.5) return -1;
    double c = 0.5 * (g->zlo + g->zhi), uc = (c - g->lo) / S, aq, bq;
    if (g->b > 0) { aq = (g->a - g->lo) / S; bq = g->b / S; } else { aq = 2.0 - (g->a - g->lo) / S; bq = -g->b / S; }
    if (g->useVRound) {   /* long-horizon (cue) planning: a fresh leg's slope is far too noisy for a 1 s extrapolation (staircase noise
                             over a 0.12 s span -> up to 0.07 bar/s), so use the round-level speed; keep the current leg only for the
                             position anchor at its newest sample (that part is precise). */
        double wc = g->nFit * g->span * g->span, v = (g->vrSum + wc * fabs(g->b)) / (g->vrW + wc);
        double tr = g->fitTref, qr = aq + bq * tr;     /* unfolded position on the current line at the newest sample */
        bq = v / S; aq = qr - bq * tr;
    }
    double lead = 0;      /* registration lead, see below */
    if (USE_LEAD) {   /* displayed-period lead: the part of the frame quantisation (staircase age P/2 + registration wait P/2 = one
                         displayed period) that the reads can resolve beyond their own period; the constant remainder is absorbed by
                         the latency model.  Follows 60<->30 Hz segment switches inside a round, which a per-round latency cannot. */
        double Pd = g->stepP; if (Pd > 0.05) Pd = 0.05;
        double rq = g->rqP > 0 ? g->rqP : g->period;
        if (Pd > 0) lead = LEAD_K * dmax(0.0, Pd - rq);
    }
    double tMin = tt + g->tau + lead + 0.004; int have = 0; double bestTc = 0, bestQc = 0;
    for (int mm = -1; mm < 4; mm++) {
        for (int s = 0; s < 2; s++) {
            double qc = s == 0 ? 2 * mm + uc : 2 * mm + 2 - uc;
            double tc = (qc - aq) / bq;
            if (tc >= tMin && (!have || tc < bestTc)) { have = 1; bestTc = tc; bestQc = qc; }
        }
    }
    if (!have || bestTc - tt > 2.5) return -1;
    g->nextTc = bestTc;
    double useBq = bq; int usedCa = 0;
    if (g->caOk && !g->useVRound) {                   /* same leg -> quadratic time, speed at the crossing */
        double qNow = aq + bq * tt;
        if (bestQc <= ceil(qNow - 1e-9) + 1e-9) {
            double qa = g->caC, qb = g->caB, qd = g->caA - c, xMin = tMin - g->caT, xs = -1;
            if (fabs(qa) < 1e-9) { if (fabs(qb) > 1e-9) xs = -qd / qb; }
            else {
                double disc = qb * qb - 4 * qa * qd;
                if (disc >= 0) {
                    double sq = sqrt(disc), x1 = (-qb - sq) / (2 * qa), x2 = (-qb + sq) / (2 * qa);
                    double lo1 = dmin(x1, x2), hi1 = dmax(x1, x2);
                    if (lo1 >= xMin && ((qb + 2 * qa * lo1 > 0) == (qb > 0))) xs = lo1;
                    else if (hi1 >= xMin && ((qb + 2 * qa * hi1 > 0) == (qb > 0))) xs = hi1;
                }
            }
            if (xs >= 0) {
                double tcCa = g->caT + xs;
                if (tcCa >= tMin && fabs(tcCa - bestTc) < 0.4) { bestTc = tcCa; useBq = fabs(qb + 2 * qa * xs) / S; g->nextTc = bestTc; usedCa = 1; }
            }
        }
    }
    /* registration lead: the game registers the press on the FIRST displayed frame after it arrives, i.e. up to one
       displayed-frame period late.  Aim the arrival half a displayed period early so the registered position is centred
       on the zone (the period is measured live from the staircase, so it follows 30<->60 Hz segment switches at once). */
    double ts = bestTc - g->tau - lead;
    if (ts - tt > dmax(2.0 * g->period, 0.010)) return -1;
    if (USE_GATE) {   /* confidence gate: commit only when the predicted hit probability beats a threshold that decays with round age */
        double x = bestTc - g->fitTref, varFit = 0;
        if (g->fitSxx > 1e-9 && g->fitNn > 0 && fabs(g->b) > 1e-6) varFit = (g->rms * g->rms) / (g->b * g->b) * (1.0 / g->fitNn + (x - g->fitXbar) * (x - g->fitXbar) / g->fitSxx);
        if (g->useVRound && g->fitNn > 0 && fabs(bq) * S > 1e-6) {   /* round speed: slope variance 12 sigma^2 / sum(n span^2) over the legs */
            double v = fabs(bq) * S, wc = g->fitNn * g->span * g->span, wAll = g->vrW + wc, r2 = dmax(g->rms * g->rms, 0.002 * 0.002);
            varFit = r2 / (v * v) * (1.0 / g->fitNn + (wAll > 1e-9 ? 12.0 * x * x / wAll : 1e9));
        }
        double Pq = dmax(g->stepP > 0 ? g->stepP : 0, g->period), varQ = Pq * Pq / 12.0;
        double varTau = USE_KALMAN && !g->useVRound ? g->tauP : (g->useVRound ? g->tauP : 0.006 * 0.006);
        double sig = sqrt(varFit + varQ + varTau + 0.002 * 0.002);
        double half = 0.5 * (g->zhi - g->zlo) / (fabs(useBq) * S > 1e-6 ? fabs(useBq) * S : 1e-6);   /* zone half-width in seconds */
        double pHit = erf(half / (sig * 1.4142135623730951));
        double age = g->haveT0 ? tt - g->t0 : 0, thr = GATE_P0 * (1.0 - age / GATE_T);
        g->lastP_hit = pHit;
        if (thr > 0 && pHit < thr) { g->nSkip++; return -1; }
    }
    g->havePlan = 1; g->planTc = bestTc; g->planQc = bestQc; g->planBq = useBq; g->planLo = g->lo; g->planS = S;
    {   /* measurement variance of the latency estimate this press will give: frame quantisation + crossing-time uncertainty of the fit (+ extra when the model just changed) */
        double sb = fabs(g->b) > 1e-6 ? fabs(g->b) : 1e-6, st = g->rms / sb, extra = 0;
        int fresh = (g->tFresh >= 0 && tt - g->tFresh < 0.5) || usedCa;
        if (RVAR_MODE == 1) extra = st * st * (4.0 / dmax(1, g->nFit)) + (fresh ? 100e-6 : 0);
        else if (RVAR_MODE == 2) extra = st * st + (fresh ? 100e-6 : 0);
        else if (RVAR_MODE == 3) extra = fresh ? 100e-6 : 0;
        g->planR = KAL_R + extra;
    }
    return ts;
}
static double agent_planned_needle(const Agent* g) {
    if (!g->havePlan) return -1;
    double u = fmod(g->planQc, 2.0); if (u < 0) u += 2.0; double cpos = u <= 1 ? u : 2 - u;
    return g->planLo + cpos * g->planS;
}
static void agent_feedback(Agent* g, double ts, double pReg) {
    (void)ts;
    if (!g->havePlan) return;
    g->havePlan = 0;
    double u = fmod(g->planQc, 2.0); if (u < 0) u += 2.0; double cpos = u <= 1 ? u : 2 - u;
    if (cpos < 0.08 || cpos > 0.92) return;
    double ur = (pReg - g->planLo) / g->planS; int have = 0; double qReg = 0;
    for (int mm = -1; mm < 4; mm++) {
        for (int s = 0; s < 2; s++) {
            double q = s == 0 ? 2 * mm + ur : 2 * mm + 2 - ur;
            if (!have || fabs(q - g->planQc) < fabs(qReg - g->planQc)) { have = 1; qReg = q; }
        }
    }
    double e = (qReg - g->planQc) / g->planBq;
    if (fabs(e) > 0.06) return;
    if (fabs(e) < 0.001) return;
    double gain, lim;
    if (USE_KALMAN) {
        /* scalar Kalman filter on the latency: measurement tau + e with variance R, random-walk drift Q */
        double Pp = g->tauP + KAL_Q; gain = Pp / (Pp + g->planR); g->tauP = (1 - gain) * Pp;
        lim = g->nUpd < 3 ? 0.050 : 0.015;
    } else { gain = g->nUpd < 3 ? 0.7 : 0.35; lim = g->nUpd < 3 ? 0.030 : 0.012; }
    double step = gain * e; if (step > lim) step = lim; if (step < -lim) step = -lim;
    g->tau = dmin(TAU_MAX, dmax(TAU_MIN, g->tau + step)); g->nUpd++;
}

/* zone edges: median of the last 5 visible readings per edge (edges hidden by the needle are skipped) */
typedef struct { double lo[5], hi[5]; int nlo, nhi; int have; double zlo, zhi; } ZoneTracker;
static void zt_reset(ZoneTracker* z) { z->nlo = 0; z->nhi = 0; z->have = 0; }
static double med5(const double* v, int n) {
    double a[5]; memcpy(a, v, sizeof(double) * (size_t)n);
    for (int i = 1; i < n; i++) { double x = a[i]; int j = i - 1; while (j >= 0 && a[j] > x) { a[j + 1] = a[j]; j--; } a[j + 1] = x; }
    return n % 2 == 1 ? a[n / 2] : 0.5 * (a[n / 2 - 1] + a[n / 2]);
}
static void push5(double* v, int* n, double x) { if (*n < 5) v[(*n)++] = x; else { memmove(v, v + 1, sizeof(double) * 4); v[4] = x; } }
static void zt_update(ZoneTracker* z, const Meas* m) {
    if (m->zlo >= 0 && (m->needle < 0 || fabs(m->needle - m->zlo) > 0.03)) push5(z->lo, &z->nlo, m->zlo);
    if (m->zhi >= 0 && (m->needle < 0 || fabs(m->needle - m->zhi) > 0.03)) push5(z->hi, &z->nhi, m->zhi);
    if (z->nlo >= 2 && z->nhi >= 2) { z->zlo = med5(z->lo, z->nlo); z->zhi = med5(z->hi, z->nhi); z->have = z->zhi - z->zlo >= 0.01; }
}

/* ROI around a detected bar: a narrow strip (12 px beside the bar, 15 % beyond its ends) */
static void strip_roi(int bx0, int bx1, int by0, int by1, int horiz, int winW, int winH, int roi[4]) {
    int bw = bx1 - bx0 + 1, bh = by1 - by0 + 1;
    int mx = horiz ? (int)(0.15 * bw) : 12, my = horiz ? 12 : (int)(0.15 * bh);
    int X0 = imax(0, bx0 - mx), X1 = imin(winW - 1, bx1 + mx), Y0 = imax(0, by0 - my), Y1 = imin(winH - 1, by1 + my);
    roi[0] = X0; roi[1] = Y0; roi[2] = X1 - X0 + 1; roi[3] = Y1 - Y0 + 1;
}

/* ============================================================================================ test harness */
#ifdef FF_TEST
#include <time.h>
static double now_s(void) { struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts); return ts.tv_sec + ts.tv_nsec * 1e-9; }
static int run_vis(const char* list) {
    FILE* f = fopen(list, "r"); if (!f) { perror(list); return 1; }
    char line[4096]; int wide = getenv("FF_WIDE") != NULL;
    Buf img = {0}, half = {0}, halfT = {0}, roi = {0}, roiT = {0};
    while (fgets(line, sizeof line, f)) {
        char path[4000]; int w, h;
        if (sscanf(line, "%3999s %d %d", path, &w, &h) != 3) continue;
        FILE* fi = fopen(path, "rb"); if (!fi) continue;
        u8* im = (u8*)need(&img, (size_t)w * h * 4); size_t got = fread(im, 1, (size_t)w * h * 4, fi); fclose(fi); (void)got;
        int wn = w / 2, hn = h / 2; u8* hf = (u8*)need(&half, (size_t)wn * hn * 4);
        for (int y = 0; y < hn; y++) for (int x = 0; x < wn; x++) memcpy(hf + ((size_t)y * wn + x) * 4, im + ((size_t)(2 * y) * w + 2 * x) * 4, 4);
        const char* name = strrchr(path, '/'); name = name ? name + 1 : path;
        double t0 = now_s();
        vis_set_gain(hf, wn * hn); double gS = g_gain; int fb[4]; int found = find_bar(hf, wn, hn, fb), hz = 0;
        if (!found) {
            u8* ht = (u8*)need(&halfT, (size_t)wn * hn * 4); vis_transpose(hf, wn, hn, ht);
            int ft[4]; if (find_bar(ht, hn, wn, ft)) { fb[0] = ft[2]; fb[1] = ft[3]; fb[2] = ft[0]; fb[3] = ft[1]; found = 1; hz = 1; }
        }
        double tFind = (now_s() - t0) * 1000;
        if (!found) { printf("%s NOTFOUND gain=%.2f find_ms=%.1f\n", name, gS, tFind); continue; }
        int bx0 = 2 * fb[0], bx1 = 2 * fb[1] + 1, by0 = 2 * fb[2], by1 = 2 * fb[3] + 1, R[4];
        if (wide) {
            int bw = bx1 - bx0 + 1, bh = by1 - by0 + 1; double mx = hz ? 0.6 : 1.5, my = hz ? 1.5 : 0.6;
            int X0 = imax(0, (int)(bx0 - mx * bw)), X1 = imin(w - 1, (int)(bx1 + mx * bw)), Y0 = imax(0, (int)(by0 - my * bh)), Y1 = imin(h - 1, (int)(by1 + my * bh));
            R[0] = X0; R[1] = Y0; R[2] = X1 - X0 + 1; R[3] = Y1 - Y0 + 1;
        } else strip_roi(bx0, bx1, by0, by1, hz, w, h, R);
        int rw = R[2], rh = R[3]; u8* ro = (u8*)need(&roi, (size_t)rw * rh * 4);
        for (int y = 0; y < rh; y++) memcpy(ro + (size_t)y * rw * 4, im + ((size_t)(R[1] + y) * w + R[0]) * 4, (size_t)rw * 4);
        const u8* use = ro; int W_ = rw, H_ = rh, axisOff = R[1];
        if (hz) { u8* rt = (u8*)need(&roiT, (size_t)rw * rh * 4); vis_transpose(ro, rw, rh, rt); use = rt; W_ = rh; H_ = rw; axisOff = R[0]; }
        BarState st; bar_state_init(&st); Meas m;
        t0 = now_s(); vis_set_gain(use, W_ * H_); double gR = g_gain; int ok = measure(use, W_, H_, &st, &m); double tMeas = (now_s() - t0) * 1000;
        if (!ok) { printf("%s MEASURE_NULL box=%d,%d,%d,%d\n", name, bx0, bx1, by0, by1); free(st.hist); continue; }
        printf("%s %s box=%d,%d,%d,%d needle=%.4f zlo=%.4f zhi=%.4f top=%d bot=%d L=%d cols=%d,%d gain=%.2f/%.2f find_ms=%.1f meas_ms=%.2f\n",
               name, hz ? "HORIZ" : "VERT", bx0, bx1, by0, by1, m.needle, m.zlo, m.zhi, m.top + axisOff, m.bot + axisOff, m.L, m.x0, m.x1, gS, gR, tFind, tMeas);
        free(st.hist);
    }
    fclose(f); return 0;
}
static int run_agent(void) {
    if (getenv("NO_CA")) USE_CA = 0;
    if (getenv("NO_CHANGE")) USE_CHANGE = 0;
    if (getenv("NO_KALMAN")) USE_KALMAN = 0;
    if (getenv("RVAR")) RVAR_MODE = atoi(getenv("RVAR"));
    if (getenv("FITN")) FIT_N = atoi(getenv("FITN"));
    if (getenv("GATE")) USE_GATE = atoi(getenv("GATE"));
    if (getenv("FF_ACHRO")) USE_ACHRO = atoi(getenv("FF_ACHRO"));
    if (getenv("LEAD")) USE_LEAD = atoi(getenv("LEAD"));
    if (getenv("LEADK")) LEAD_K = atof(getenv("LEADK"));
    if (getenv("GATEP0")) GATE_P0 = atof(getenv("GATEP0"));
    if (getenv("GATET")) GATE_T = atof(getenv("GATET"));
    if (getenv("CHGSPAN")) CHG_SPAN = atof(getenv("CHGSPAN"));
    Agent ag; agent_init(&ag); char line[256];
    while (fgets(line, sizeof line, stdin)) {
        if (line[0] == 'R') agent_start_round(&ag);
        else if (line[0] == 'Z') { double l, h; if (sscanf(line + 1, "%lf %lf", &l, &h) == 2) agent_set_zone(&ag, l, h); }
        else if (line[0] == 'U') {
            double t; char ps[64]; double ts;
            if (sscanf(line + 1, "%lf %63s", &t, ps) != 2) continue;
            if (strcmp(ps, "none") == 0) ts = agent_update(&ag, t, 0, 0); else ts = agent_update(&ag, t, atof(ps), 1);
            printf("%.17g\n", ts); fflush(stdout);
        }
        else if (line[0] == 'F') { double ts, pr; if (sscanf(line + 1, "%lf %lf", &ts, &pr) == 2) agent_feedback(&ag, ts, pr); }
        else if (line[0] == 'T') { printf("%.17g\n", 1000 * ag.tau); fflush(stdout); }
        else if (line[0] == 'S') { double x; if (sscanf(line + 1, "%lf", &x) == 1) ag.tau = x; }                  /* set the planning horizon (cue mode) */
        else if (line[0] == 'V') { ag.useVRound = atoi(line + 1); }                                                /* round-level speed (cue mode) */
        else if (line[0] == 'P') { printf("%d %.17g %.17g %.17g %d %.17g %d\n", ag.havePlan, ag.planTc, ag.planQc, ag.b, ag.nChange, ag.nextTc, ag.vrN); fflush(stdout); }
        else if (line[0] == 'N') { printf("%d %d\n", ag.nChange, ag.nCa); fflush(stdout); }
        else if (line[0] == 'Q') break;
    }
    return 0;
}
int main(int argc, char** argv) {
    if (getenv("FF_ACHRO")) USE_ACHRO = atoi(getenv("FF_ACHRO"));
    if (getenv("FF_NEEDLE")) NEEDLE_MODE = atoi(getenv("FF_NEEDLE"));
    if (argc > 2 && strcmp(argv[1], "vis") == 0) return run_vis(argv[2]);
    if (argc > 1 && strcmp(argv[1], "agent") == 0) return run_agent();
    fprintf(stderr, "usage: fftest vis <list> | fftest agent\n"); return 1;
}
#endif

/* ============================================================================================ Windows */
#ifdef _WIN32
#ifndef FF_TEST
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <mmsystem.h>
#include <dwmapi.h>
#include <psapi.h>
#include <stdarg.h>

#define VK_TOGGLE 0x79                      /* F10: on / off           */
#define VK_SOUND  0x77                      /* F8 : cue sound on / off */
#define VK_QUIT   0x7B                      /* F12: quit               */
#define BEATS      4                        /* tick, tick, tick, TOCK                                  */
#define BEAT_DT    0.40                     /* seconds between beats (sensorimotor synchronisation sweet spot) */
#define CUE_MARGIN 0.06                     /* plan this long before the first tick so every beat is scheduled at an exact time */
#define STOP_DT    0.22                     /* needle unchanged this long = the player pressed (needle frozen) */

static LARGE_INTEGER qpf;
static double now_s(void) { LARGE_INTEGER c; QueryPerformanceCounter(&c); return (double)c.QuadPart / (double)qpf.QuadPart; }
static FILE* g_log = NULL;
static void vlogline(int console, const char* fmt, va_list ap) {
    SYSTEMTIME st; GetLocalTime(&st); char line[1024]; int k = snprintf(line, sizeof line, "[%02d:%02d:%02d.%03d] ", st.wHour, st.wMinute, st.wSecond, st.wMilliseconds);
    vsnprintf(line + k, sizeof line - k, fmt, ap);
    if (console) { fputs(line + 15, stdout); fputc('\n', stdout); fflush(stdout); }
    if (g_log) { fputs(line, g_log); fputc('\n', g_log); fflush(g_log); }
}
static void logmsg(const char* fmt, ...) { va_list ap; va_start(ap, fmt); vlogline(1, fmt, ap); va_end(ap); }   /* console + file */
static void logdbg(const char* fmt, ...) { va_list ap; va_start(ap, fmt); vlogline(0, fmt, ap); va_end(ap); }   /* file only      */

/* ---- optional OS services, all resolved at run time (the exe loads on any Windows 7+; features degrade gracefully) */
typedef HRESULT (WINAPI *PDwmFlush)(void);
typedef HRESULT (WINAPI *PDwmGCTI)(HWND, DWM_TIMING_INFO*);
typedef BOOL (WINAPI *PSetProcInfo)(HANDLE, int, LPVOID, DWORD);
typedef HANDLE (WINAPI *PAvSet)(LPCWSTR, LPDWORD);
typedef HANDLE (WINAPI *PCreateWT)(LPSECURITY_ATTRIBUTES, LPCWSTR, DWORD, DWORD);
typedef BOOL (WINAPI *PGetPMI)(HANDLE, PROCESS_MEMORY_COUNTERS*, DWORD);
static PDwmFlush pDwmFlush; static PDwmGCTI pDwmGCTI; static PGetPMI pGetPMI;
static HANDLE g_timer = NULL; static int g_vsyncOk = 0, g_vsyncImmediate = 0; static double g_vsyncRetry = 0, g_refreshHz = 0;
static int g_powerOptOut = 0, g_mmcss = 0, g_hrTimer = 0;
static HANDLE make_timer(void) {
    PCreateWT cwt = (PCreateWT)GetProcAddress(GetModuleHandleA("kernel32.dll"), "CreateWaitableTimerExW");
    HANDLE t = cwt ? cwt(NULL, NULL, 0x2 /*CREATE_WAITABLE_TIMER_HIGH_RESOLUTION*/, TIMER_ALL_ACCESS) : NULL;
    if (t) g_hrTimer = 1; else t = CreateWaitableTimerW(NULL, FALSE, NULL);
    return t;
}
static void timer_wait(HANDLE tm, double sec) {          /* relative wait, ms precision with the high-resolution timer */
    if (sec <= 0) return;
    if (tm) { LARGE_INTEGER due; due.QuadPart = -(LONGLONG)(sec * 1e7); if (SetWaitableTimer(tm, &due, 0, NULL, NULL, FALSE)) { WaitForSingleObject(tm, 200); return; } }
    Sleep((DWORD)(sec * 1000 + 0.5));
}
static void sleep_s(double sec) { timer_wait(g_timer, sec); }
static void os_setup(void) {
    HMODULE k = GetModuleHandleA("kernel32.dll");
    if (k) {
        pGetPMI = (PGetPMI)GetProcAddress(k, "K32GetProcessMemoryInfo");
        /* Windows 11 may put a background console process into EcoQoS (slower clocks, coarse timers): opt out */
        PSetProcInfo spi = (PSetProcInfo)GetProcAddress(k, "SetProcessInformation");
        if (spi) { struct { ULONG Version, ControlMask, StateMask; } pt = { 1, 0x1 | 0x4, 0 }; g_powerOptOut = spi(GetCurrentProcess(), 4 /*ProcessPowerThrottling*/, &pt, sizeof pt) != 0; }
    }
    g_timer = make_timer();
    HMODULE u = GetModuleHandleA("user32.dll");
    if (u) { typedef BOOL (WINAPI *PSDAC)(HANDLE); PSDAC f = (PSDAC)GetProcAddress(u, "SetProcessDpiAwarenessContext"); if (!f || !f((HANDLE)-4)) SetProcessDPIAware(); }
    HMODULE d = LoadLibraryA("dwmapi.dll");
    if (d) { pDwmFlush = (PDwmFlush)GetProcAddress(d, "DwmFlush"); pDwmGCTI = (PDwmGCTI)GetProcAddress(d, "DwmGetCompositionTimingInfo"); }
    g_vsyncOk = pDwmFlush != NULL;
    if (pDwmGCTI) { DWM_TIMING_INFO ti; memset(&ti, 0, sizeof ti); ti.cbSize = sizeof ti; if (pDwmGCTI(NULL, &ti) == S_OK && ti.rateRefresh.uiDenominator) g_refreshHz = (double)ti.rateRefresh.uiNumerator / ti.rateRefresh.uiDenominator; }
    HMODULE a = LoadLibraryA("avrt.dll");
    if (a) { PAvSet f = (PAvSet)GetProcAddress(a, "AvSetMmThreadCharacteristicsW"); DWORD idx = 0; if (f && f(L"Games", &idx)) g_mmcss = 1; }
    SetPriorityClass(GetCurrentProcess(), ABOVE_NORMAL_PRIORITY_CLASS);
    SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_HIGHEST);
}
/* wait for the next displayed frame: DwmFlush returns when the compositor has finished a frame (~vblank).
   Falls back to a 2 ms wait when DWM is unavailable or returns immediately (display off / remote session). */
static double wait_frame(void) {
    double t0 = now_s();
    if (g_vsyncOk) {
        HRESULT hr = pDwmFlush(); double t1 = now_s();
        if (hr == S_OK) {
            if (t1 - t0 < 0.0003) { if (++g_vsyncImmediate >= 30) { g_vsyncOk = 0; g_vsyncRetry = t1 + 5.0; g_vsyncImmediate = 0; logdbg("DWM vsync khong phan hoi -> poll 2 ms."); } }
            else g_vsyncImmediate = 0;
            if (g_vsyncOk) return t1;
        } else { g_vsyncOk = 0; g_vsyncRetry = t1 + 5.0; }
    } else if (pDwmFlush && g_vsyncRetry > 0 && t0 >= g_vsyncRetry) { g_vsyncOk = 1; g_vsyncRetry = 0; }
    sleep_s(0.002); return now_s();                /* poll fallback: byte-dedup still yields one sample per displayed frame */
}
/* ---- rhythm cue: a worker thread plays the scheduled beats at exact QPC times (Beep blocks, so never in the capture loop) */
/* The beats are NOT fixed when the cue starts: beat k fires at (latest crossing estimate) - R - (BEATS-1-k) x BEAT_DT, and the main loop
   keeps refreshing that estimate with a shrinking horizon, so the last tick is placed from a ~0.45 s prediction instead of a 1.3 s one.
   The player extrapolates the tempo of the ticks, so a few ms of drift between ticks is harmless (human_cue_sim.py: +2 %). */
static CRITICAL_SECTION g_cueCs; static HANDLE g_cueEvt; static double g_cueTarget = -1, g_cueR = 0; static int g_cueIdx = 0, g_cueActive = 0, g_cueGen = 0;
static volatile LONG g_cueOn = 1; static volatile LONG g_beepFail = 0;
static DWORD WINAPI cue_thread(LPVOID p) {
    (void)p; HANDLE tm = make_timer();
    for (;;) {
        double tNext = -1; int gen, idx = 0;
        EnterCriticalSection(&g_cueCs); gen = g_cueGen; if (g_cueActive && g_cueIdx < BEATS) { idx = g_cueIdx; tNext = g_cueTarget - g_cueR - (BEATS - 1 - idx) * BEAT_DT; } LeaveCriticalSection(&g_cueCs);
        if (tNext < 0) { WaitForSingleObject(g_cueEvt, INFINITE); continue; }
        double d = tNext - now_s();
        if (d > 0.0015) { double w = d - 0.001; if (w > 0.02) w = 0.02; timer_wait(tm, w); continue; }   /* short waits: a cancel / moved target is seen within 20 ms */
        while (now_s() < tNext) YieldProcessor();
        int fire = 0;
        EnterCriticalSection(&g_cueCs); if (gen == g_cueGen && g_cueActive && g_cueIdx == idx) { fire = 1; g_cueIdx++; } LeaveCriticalSection(&g_cueCs);
        if (fire && g_cueOn) { BOOL ok = idx == BEATS - 1 ? Beep(1900, 50) : Beep(1100, 25); if (!ok) InterlockedExchange(&g_beepFail, 1); }
    }
    return 0;
}
static void cue_init(void) { InitializeCriticalSection(&g_cueCs); g_cueEvt = CreateEventW(NULL, FALSE, FALSE, NULL); HANDLE h = CreateThread(NULL, 0, cue_thread, NULL, 0, NULL); if (h) { SetThreadPriority(h, THREAD_PRIORITY_TIME_CRITICAL); CloseHandle(h); } }
static void cue_start(double target, double R, double tNow) {   /* beats already in the past are skipped (the first tick may be due right now) */
    int idx = 0; while (idx < BEATS - 1 && target - R - (BEATS - 1 - idx) * BEAT_DT < tNow - 0.02) idx++;
    EnterCriticalSection(&g_cueCs); g_cueTarget = target; g_cueR = R; g_cueIdx = idx; g_cueActive = 1; g_cueGen++; LeaveCriticalSection(&g_cueCs); SetEvent(g_cueEvt);
}
static void cue_retarget(double target) { EnterCriticalSection(&g_cueCs); if (g_cueActive) g_cueTarget = target; LeaveCriticalSection(&g_cueCs); }
static void cue_cancel(void) { EnterCriticalSection(&g_cueCs); g_cueActive = 0; g_cueIdx = 0; g_cueGen++; LeaveCriticalSection(&g_cueCs); }
/* ---- GDI capture: two DIB slots (0 = ROI strip, 1 = half-size window); the DIB memory is read in place */
static HDC g_screen, g_dc[2]; static HBITMAP g_bmp[2]; static HGDIOBJ g_old[2]; static void* g_bits[2]; static int g_bw[2], g_bh[2];
static void cap_init(void) { g_screen = GetDC(NULL); g_dc[0] = CreateCompatibleDC(g_screen); g_dc[1] = CreateCompatibleDC(g_screen); }
static void cap_slot(int k, int w, int h) {
    if (w == g_bw[k] && h == g_bh[k]) return;
    if (g_bmp[k]) { SelectObject(g_dc[k], g_old[k]); DeleteObject(g_bmp[k]); g_bmp[k] = NULL; }
    BITMAPINFO bi; memset(&bi, 0, sizeof bi);
    bi.bmiHeader.biSize = sizeof(BITMAPINFOHEADER); bi.bmiHeader.biWidth = w; bi.bmiHeader.biHeight = -h;
    bi.bmiHeader.biPlanes = 1; bi.bmiHeader.biBitCount = 32; bi.bmiHeader.biCompression = BI_RGB;
    g_bmp[k] = CreateDIBSection(g_dc[k], &bi, DIB_RGB_COLORS, &g_bits[k], NULL, 0);
    g_old[k] = SelectObject(g_dc[k], g_bmp[k]); g_bw[k] = w; g_bh[k] = h;
}
static const u8* cap_full(int x, int y, int w, int h) {
    cap_slot(0, w, h); if (!g_bmp[0]) return NULL;
    BOOL ok = BitBlt(g_dc[0], 0, 0, w, h, g_screen, x, y, SRCCOPY | CAPTUREBLT); GdiFlush();
    return ok ? (const u8*)g_bits[0] : NULL;
}
static const u8* cap_half(int x, int y, int w, int h, int wn, int hn) {
    cap_slot(1, wn, hn); if (!g_bmp[1]) return NULL;
    SetStretchBltMode(g_dc[1], COLORONCOLOR);
    BOOL ok = StretchBlt(g_dc[1], 0, 0, wn, hn, g_screen, x, y, w, h, SRCCOPY | CAPTUREBLT); GdiFlush();
    return ok ? (const u8*)g_bits[1] : NULL;
}
/* ---- game window: the foreground window titled exactly "Roblox" (player client; Studio is "... - Roblox Studio").  No process handles. */
static HWND g_lastH = NULL; static int g_lastGame = 0;
static int is_game(void) {
    HWND h = GetForegroundWindow();
    if (h && h == g_lastH) return g_lastGame;
    char title[128] = ""; if (h) GetWindowTextA(h, title, sizeof title);
    int game = h != NULL && strcmp(title, "Roblox") == 0;
    g_lastH = h; g_lastGame = game; return game;
}
static int game_rect(int r[4]) {
    if (!is_game()) return 0;
    HWND h = GetForegroundWindow(); RECT rc; POINT pt = {0, 0};
    if (!GetClientRect(h, &rc) || !ClientToScreen(h, &pt)) return 0;
    r[0] = pt.x; r[1] = pt.y; r[2] = rc.right - rc.left; r[3] = rc.bottom - rc.top;
    return r[2] >= 200 && r[3] >= 200;
}
/* ---- hotkeys: RegisterHotKey (no key-state polling); falls back to polling if another program owns the keys */
static int g_hkOk = 0;
static int key_down(int vk) { return (GetAsyncKeyState(vk) & 0x8000) != 0; }
static void hotkeys_init(void) {
    g_hkOk = RegisterHotKey(NULL, 1, 0x4000 /*MOD_NOREPEAT*/, VK_TOGGLE) && RegisterHotKey(NULL, 2, 0x4000, VK_SOUND) && RegisterHotKey(NULL, 3, 0x4000, VK_QUIT);
    if (!g_hkOk) { UnregisterHotKey(NULL, 1); UnregisterHotKey(NULL, 2); UnregisterHotKey(NULL, 3); }
}
static void poll_keys(int* tog, int* snd, int* quit) {
    static int pT = 0, pS = 0; *tog = *snd = *quit = 0;
    if (g_hkOk) { MSG msg; while (PeekMessageA(&msg, NULL, WM_HOTKEY, WM_HOTKEY, PM_REMOVE)) { if (msg.wParam == 1) *tog = 1; else if (msg.wParam == 2) *snd = 1; else if (msg.wParam == 3) *quit = 1; } }
    else { int t = key_down(VK_TOGGLE), s = key_down(VK_SOUND); *tog = t && !pT; *snd = s && !pS; pT = t; pS = s; *quit = key_down(VK_QUIT); }
}
static void log_path(char* out, int cap, const char* name) {
    char exe[MAX_PATH]; DWORD n = GetModuleFileNameA(NULL, exe, MAX_PATH);
    if (n == 0 || n >= MAX_PATH) GetTempPathA(MAX_PATH, exe); else { char* s = strrchr(exe, '\\'); if (s) s[1] = 0; }
    size_t L = strlen(exe); snprintf(out, cap, "%s%s%s", exe, (L && exe[L - 1] == '\\') ? "" : "\\", name);
}
static double peak_rss_mb(void) {
    if (!pGetPMI) return -1;
    PROCESS_MEMORY_COUNTERS pmc; pmc.cb = sizeof pmc; if (!pGetPMI(GetCurrentProcess(), &pmc, sizeof pmc)) return -1;
    return pmc.PeakWorkingSetSize / (1024.0 * 1024.0);
}
/* ---- running statistics (median via small reservoir) */
typedef struct { double v[256]; int n; double sum, mx; } Stat;
static void stat_add(Stat* s, double x) { if (s->n < 256) s->v[s->n] = x; else s->v[rand() % 256] = x; s->n++; s->sum += x; if (x > s->mx || s->n == 1) s->mx = x; }
static int cmp_d(const void* a, const void* b) { double x = *(const double*)a, y = *(const double*)b; return x < y ? -1 : x > y; }
static double stat_q(Stat* s, double q) { int m = s->n < 256 ? s->n : 256; if (m == 0) return 0; double t[256]; memcpy(t, s->v, m * sizeof(double)); qsort(t, m, sizeof(double), cmp_d); int i = (int)(q * (m - 1) + 0.5); return t[i]; }

static Buf g_T, g_prev; static int g_prevValid = 0; static size_t g_prevLen = 0;
/* capture + measure the tracked strip.  dedup: byte-identical captures (no new displayed frame in the strip) are
   skipped without measuring (changed = 0) so the agent only ever sees one sample per displayed frame. */
static const Meas* read_roi(const int roi[4], int horiz, BarState* st, Meas* m, int* black, int dedup, int* changed) {
    int w = roi[2], h = roi[3]; size_t len = (size_t)w * h * 4;
    const u8* img = cap_full(roi[0], roi[1], w, h);
    *black = img == NULL || is_black(img, w * h);
    if (changed) *changed = 1;
    if (*black) return NULL;
    if (dedup) {
        u8* pv = (u8*)need(&g_prev, len);
        if (g_prevValid && g_prevLen == len && memcmp(pv, img, len) == 0) { if (changed) *changed = 0; return NULL; }
        memcpy(pv, img, len); g_prevValid = 1; g_prevLen = len;
    }
    int W_ = w, H_ = h;
    if (horiz) { u8* t = (u8*)need(&g_T, (size_t)w * h * 4); vis_transpose(img, w, h, t); img = t; W_ = h; H_ = w; }
    vis_set_gain(img, W_ * H_);
    return measure(img, W_, H_, st, m) ? m : NULL;
}

/* ---- live state */
typedef struct {
    Agent ag; ZoneTracker zt; BarState st;
    int on, horiz, haveRoi, roi[4], lastWin[4], phase, nRound, nPress, nHit, nPred, nSync, hadMotion, lastDir, warnedWin, warnedBlack;
    double tSearch, tRound0, tLost, tNoBar, tLastSample, tStopped, prevNeedle, prevT, pLastGood;
    int haveZone0, zoneDev; double zone0Lo, zone0Hi;
    int pend, pendDir, cueActive; double pendTc, pendTc0, pendC, cueT0;   /* pendTc0 = estimate when the cue started (for the log) */
    double R;                                     /* learned offset: beats end this long BEFORE the predicted crossing (player + input latency) */
    Stat sPredErr, sFrame, sProc, sPressErr, sSync;
} Live;
static void round_start(Live* L, double tc) {
    L->phase = 1; L->nRound++; L->tRound0 = tc; L->tLost = -1; L->tNoBar = -1;
    agent_start_round(&L->ag); zt_reset(&L->zt);
    L->tLastSample = -1; L->tStopped = -1; L->hadMotion = 0; L->lastDir = 0; L->pend = 0; L->cueActive = 0; L->prevNeedle = -1; L->pLastGood = -1;
    L->haveZone0 = 0; L->zoneDev = 0; cue_cancel();
    logdbg("Luot %d: bat dau.", L->nRound);
}
/* the player's press: where the needle ended relative to the zone centre, converted to time with the measured speed.
   Updates the rhythm offset R when the press followed a cue (clipped regulator, like the bot's latency model). */
static void round_result(Live* L, double tc, double pStop, const char* why) {
    ZoneTracker* zt = &L->zt; Agent* ag = &L->ag;
    if (pStop < 0) return;
    L->nPress++;
    double c = 0.5 * (zt->zlo + zt->zhi); int inside = zt->have && pStop >= zt->zlo && pStop <= zt->zhi; if (inside) L->nHit++;
    char extra[200] = "";
    if (zt->have && fabs(ag->b) >= 0.05 && L->lastDir != 0) {
        double e = L->lastDir * (pStop - c) / fabs(ag->b);
        if (fabs(e) < 0.4) {
            stat_add(&L->sPressErr, 1000 * e);
            int synced = L->cueActive && tc - L->cueT0 < 3.0;
            if (synced) {
                double de = e > 0.08 ? 0.08 : (e < -0.08 ? -0.08 : e);
                double gain = L->nSync < 2 ? 0.6 : (L->nSync < 6 ? 0.4 : 0.25);   /* fast first corrections, then a quiet regulator */
                L->R += gain * de; if (L->R > 0.30) L->R = 0.30; if (L->R < -0.10) L->R = -0.10;
                L->nSync++; stat_add(&L->sSync, 1000 * e);
            }
            snprintf(extra, sizeof extra, " | %+.0f ms (%s)%s", 1000 * e, e < 0 ? "SOM" : "MUON", synced ? "" : ", khong theo nhip");
        }
    }
    logmsg("Luot %d: %s -> %s | kim %.3f, vung %.3f-%.3f%s | tong %d/%d | nhip %+.0f ms",
           L->nRound, why, zt->have ? (inside ? "TRUNG" : "TRUOT") : "?", pStop, zt->zlo, zt->zhi, extra, L->nHit, L->nPress, 1000 * L->R);
    L->cueActive = 0; L->pend = 0; L->ag.havePlan = 0; cue_cancel();
}

int main(int argc, char** argv) {
    (void)argc; (void)argv;
    QueryPerformanceFrequency(&qpf);
    os_setup(); cue_init(); hotkeys_init();
    { HANDLE hin = GetStdHandle(STD_INPUT_HANDLE); DWORD mode; if (GetConsoleMode(hin, &mode)) SetConsoleMode(hin, (mode & ~0x40u) | 0x80u); }   /* no QuickEdit freeze */
    SetConsoleTitleA("FishFight Meter v3  |  F10 bat/tat   F8 tieng   F12 thoat  |  khong bam phim ho ban");
    cap_init();
    char lp[MAX_PATH]; log_path(lp, sizeof lp, "FishFight_log.txt"); g_log = fopen(lp, "a");
    printf("============================================================================\n");
    printf("  FishFight Meter v3  -  bao NHIP bam, KHONG bam phim ho ban (chi doc man hinh)\n");
    printf("  Choi binh thuong.  Nghe  tich - tich - tich - TOC  ->  bam dung tieng TOC.\n");
    printf("  Sau 3-5 luot nhip tu chinh theo tay ban (cot 'nhip').  Dang BAT san.\n");
    printf("  F10 bat/tat   F8 tat/mo tieng   F12 thoat   |  Roblox: cua so hoac borderless\n");
    printf("  Log: %s\n", lp);
    printf("============================================================================\n"); fflush(stdout);
    logdbg("Khoi dong. vsync(DwmFlush)=%s refresh=%.0f Hz | hi-res timer=%s | EcoQoS opt-out=%s | MMCSS=%s | hotkeys=%s",
           g_vsyncOk ? "co" : "khong", g_refreshHz, g_hrTimer ? "co" : "khong", g_powerOptOut ? "co" : "khong", g_mmcss ? "co" : "khong", g_hkOk ? "RegisterHotKey" : "poll");

    Live L; memset(&L, 0, sizeof L); agent_init(&L.ag); zt_reset(&L.zt); bar_state_init(&L.st);
    L.on = 1; L.R = 0.03; L.tLost = -1; L.tNoBar = -1; L.tLastSample = -1; L.tStopped = -1; L.prevNeedle = -1; L.pLastGood = -1;
    L.ag.useVRound = 1;                               /* 1 s horizon: round-level speed instead of the current leg's slope (plan_err.log) */
    USE_GATE = 1; GATE_P0 = 0.90; GATE_T = 5.0;        /* wait for the next crossing while the fit is too fresh for the horizon (same log) */
    memset(L.lastWin, -1, sizeof L.lastWin);
    timeBeginPeriod(1);
    Meas m; int beepWarned = 0;
    for (;;) {
        int tog, snd, quit; poll_keys(&tog, &snd, &quit);
        if (quit) { logmsg("F12 -> thoat."); break; }
        if (snd) { InterlockedExchange(&g_cueOn, !g_cueOn); logmsg(g_cueOn ? "F8 -> tieng BAT." : "F8 -> tieng TAT."); }
        if (tog) {
            L.on = !L.on; logmsg(L.on ? "F10 -> BAT. Dang tim thanh do trong cua so Roblox..." : "F10 -> TAT.");
            L.haveRoi = 0; L.phase = 0; L.tNoBar = -1; cue_cancel(); L.pend = 0; L.cueActive = 0;
            if (L.on) timeBeginPeriod(1); else timeEndPeriod(1);
        }
        if (!L.on) { Sleep(40); continue; }
        if (g_beepFail && !beepWarned) { beepWarned = 1; logmsg("Khong phat duoc am thanh (khong co thiet bi am thanh?) - van ghi ket qua tung luot."); }

        int win[4];
        if (!game_rect(win)) {
            if (!L.warnedWin) { logmsg("Roblox khong o truoc mat (bam vao cua so game). Dang cho..."); L.warnedWin = 1; }
            L.haveRoi = 0; L.phase = 0; cue_cancel(); Sleep(150); continue;
        }
        if (L.warnedWin) { logmsg("Thay cua so Roblox."); L.warnedWin = 0; }
        if (memcmp(win, L.lastWin, sizeof win) != 0) { L.haveRoi = 0; L.phase = 0; memcpy(L.lastWin, win, sizeof win); }

        if (!L.haveRoi) {                                 /* ---------- search the whole window (half-size), 4 Hz */
            double t = now_s();
            if (t - L.tSearch < 0.25) { sleep_s(0.020); continue; }
            L.tSearch = t;
            int wn = win[2] / 2, hn = win[3] / 2;
            const u8* hf = cap_half(win[0], win[1], win[2], win[3], wn, hn);
            if (!hf || is_black(hf, wn * hn)) {
                if (!L.warnedBlack) { logmsg("Anh chup DEN (Roblox fullscreen doc quyen?). Chuyen sang cua so / borderless."); L.warnedBlack = 1; }
                continue;
            }
            L.warnedBlack = 0;
            vis_set_gain(hf, wn * hn);
            int fb[4]; int found = find_bar(hf, wn, hn, fb), hz = 0;
            if (!found) {
                u8* ht = (u8*)need(&g_T, (size_t)wn * hn * 4); vis_transpose(hf, wn, hn, ht);
                int ft[4]; if (find_bar(ht, hn, wn, ft)) { fb[0] = ft[2]; fb[1] = ft[3]; fb[2] = ft[0]; fb[3] = ft[1]; found = 1; hz = 1; }
            }
            if (!found) continue;
            int bx0 = 2 * fb[0], bx1 = 2 * fb[1] + 1, by0 = 2 * fb[2], by1 = 2 * fb[3] + 1, Rr[4];
            strip_roi(bx0, bx1, by0, by1, hz, win[2], win[3], Rr);
            L.roi[0] = win[0] + Rr[0]; L.roi[1] = win[1] + Rr[1]; L.roi[2] = Rr[2]; L.roi[3] = Rr[3];
            L.horiz = hz; L.haveRoi = 1; bar_state_init(&L.st); L.phase = 0; L.tNoBar = -1; g_prevValid = 0;
            logmsg("Thay thanh do %s: x=%d y=%d rong=%d cao=%d. Theo doi dai %dx%d.", hz ? "NGANG" : "DOC", bx0, by0, bx1 - bx0 + 1, by1 - by0 + 1, L.roi[2], L.roi[3]);
            continue;
        }

        /* ---------- one iteration per displayed frame */
        double tc = L.phase == 1 ? wait_frame() : now_s();
        double tp0 = now_s(); int blk, changed = 1;
        const Meas* mm = read_roi(L.roi, L.horiz, &L.st, &m, &blk, L.phase == 1, &changed);
        int seen = mm != NULL;
        if (L.phase == 1 && changed) stat_add(&L.sProc, 1000.0 * (now_s() - tp0));

        if (L.phase == 0) {                               /* waiting for the meter (new round) */
            if (seen) { round_start(&L, tc); g_prevValid = 0; }
            else {
                if (L.tNoBar < 0) L.tNoBar = tc;
                else if (tc - L.tNoBar > 1.5) { L.haveRoi = 0; L.tNoBar = -1; }
                sleep_s(0.015);
            }
            continue;
        }
        if (L.phase == 2) {                               /* after a press: needle frozen; wait for the meter to vanish or run again */
            if (seen) {
                L.tLost = -1;
                if (m.needle >= 0 && L.prevNeedle >= 0 && fabs(m.needle - L.prevNeedle) > 0.08) L.phase = 0;
                if (m.needle >= 0) L.prevNeedle = m.needle;
            } else { if (L.tLost < 0) L.tLost = tc; else if (tc - L.tLost > 0.4) L.phase = 0; }
            sleep_s(0.020);
            continue;
        }
        /* ---------- phase 1: measuring + cueing */
        if (!changed) {                                   /* same displayed frame: nothing new in the strip */
            if (L.tLost >= 0 && tc - L.tLost > 0.4) { if (L.hadMotion) round_result(&L, tc, L.prevNeedle, "thanh bien mat"); L.phase = 0; continue; }
            if (L.hadMotion && L.tLastSample >= 0 && tc - L.tLastSample > STOP_DT && L.tStopped < 0) {   /* needle frozen = the player pressed */
                L.tStopped = tc; round_result(&L, tc, L.prevNeedle, "kim DUNG"); L.phase = 2; L.tLost = -1; continue;
            }
            if (L.pend && tc > L.pendTc + 0.35) { L.pend = 0; L.cueActive = 0; L.ag.havePlan = 0; }
            continue;
        }
        if (!seen) {
            if (L.tLost < 0) L.tLost = tc;
            else if (tc - L.tLost > 0.4) { if (L.hadMotion) round_result(&L, tc, L.prevNeedle, "thanh bien mat"); L.phase = 0; }
            agent_update(&L.ag, tc, 0, 0);
            continue;
        }
        L.tLost = -1;
        if (L.tLastSample >= 0) stat_add(&L.sFrame, 1000.0 * (tc - L.tLastSample));
        L.tLastSample = tc;
        /* new round without a visible freeze: the needle jumps, or the green zone changes (next round of the same fight) */
        {
            int newRound = 0; const char* why = NULL;
            if (m.needle >= 0 && L.prevNeedle >= 0 && fabs(m.needle - L.prevNeedle) > 0.30) { newRound = 1; why = "kim nhay sang luot moi"; }
            if (L.haveZone0 && m.zlo >= 0 && m.zhi >= 0 && (fabs(m.zlo - L.zone0Lo) > 0.06 || fabs(m.zhi - L.zone0Hi) > 0.06)) { if (++L.zoneDev >= 2) { newRound = 1; why = "vung xanh doi (luot moi)"; } }
            else { L.zoneDev = 0; if (m.needle >= 0) L.pLastGood = m.needle; }
            if (newRound) { if (L.hadMotion) round_result(&L, tc, L.pLastGood >= 0 ? L.pLastGood : L.prevNeedle, why); round_start(&L, tc); }
        }
        zt_update(&L.zt, &m);
        if (L.zt.have) { if (!L.haveZone0) { L.zone0Lo = L.zt.zlo; L.zone0Hi = L.zt.zhi; L.haveZone0 = 1; } agent_set_zone(&L.ag, L.zt.zlo, L.zt.zhi); }
        if (m.needle >= 0) {
            if (L.prevNeedle >= 0) { double d = m.needle - L.prevNeedle; if (fabs(d) >= 0.004) { L.hadMotion = 1; L.lastDir = d > 0 ? 1 : -1; } }
            /* self check (log only): did the needle cross the predicted centre when predicted? */
            if (L.pend && L.prevNeedle >= 0 && (m.needle - L.pendC) * (L.prevNeedle - L.pendC) <= 0 && (m.needle - L.prevNeedle) * L.pendDir > 0) {
                double f = fabs(m.needle - L.prevNeedle) > 1e-9 ? (L.pendC - L.prevNeedle) / (m.needle - L.prevNeedle) : 0.5;
                double tCross = L.prevT + f * (tc - L.prevT), err = 1000.0 * (tCross - L.pendTc), err0 = 1000.0 * (tCross - L.pendTc0);
                stat_add(&L.sPredErr, fabs(err));
                logdbg("Luot %d: giao cat thuc te %+.1f ms so voi du bao cuoi (%+.1f ms so voi du bao dau, truoc %.2f s)", L.nRound, err, err0, (BEATS - 1) * BEAT_DT + CUE_MARGIN + L.R);
            }
            L.prevNeedle = m.needle; L.prevT = tc;
        }
        /* horizon: the whole beat pattern until a cue is running, then shrink it so the agent keeps re-estimating the SAME crossing */
        L.ag.tau = L.pend ? dmax(0.0, L.pendTc - tc - 0.15) : L.R + (BEATS - 1) * BEAT_DT + CUE_MARGIN;
        double ts = agent_update(&L.ag, tc, m.needle, m.needle >= 0);
        if (ts >= 0 && !L.pend) {                         /* target chosen: tick, tick, tick, TOCK ending at the crossing minus R */
            L.pend = 1; L.pendTc = L.pendTc0 = L.ag.planTc; L.pendC = 0.5 * (L.zt.zlo + L.zt.zhi); L.nPred++;
            { double u = fmod(L.ag.planQc, 2.0); if (u < 0) u += 2.0; L.pendDir = u <= 1.0 ? 1 : -1; }
            cue_start(L.pendTc, L.R, tc); L.cueActive = 1; L.cueT0 = tc;
            logdbg("Luot %d: nhip -> TOC luc +%.3f s (giao cat +%.3f s, R %+.0f ms), toc do %.2f thanh/s, vung %.3f-%.3f%s",
                   L.nRound, L.pendTc - L.R - L.tRound0, L.pendTc - L.tRound0, 1000 * L.R, fabs(L.ag.b), L.zt.zlo, L.zt.zhi, L.ag.nChange ? ", doi toc do" : "");
        } else if (L.pend && L.ag.nextTc > 0 && fabs(L.ag.nextTc - L.pendTc) < 0.10) {   /* same crossing, fresher estimate -> move the beats */
            L.pendTc = L.ag.nextTc; cue_retarget(L.pendTc);
        }
        if (L.pend && tc > L.pendTc + 0.35) { L.pend = 0; L.cueActive = 0; L.ag.havePlan = 0; }
    }
    timeEndPeriod(1); cue_cancel();
    logmsg("TONG KET: %d luot, bam %d, TRUNG %d | lech tam trung vi %+.0f ms (theo nhip: %d lan, trung vi %+.0f ms) | nhip cuoi %+.0f ms",
           L.nRound, L.nPress, L.nHit, stat_q(&L.sPressErr, 0.5), L.nSync, stat_q(&L.sSync, 0.5), 1000 * L.R);
    logmsg("DU BAO: %d lan | sai so |giao cat - du bao cuoi| trung vi %.1f ms, p90 %.1f ms (nhip bat dau truoc ~%.1f s, tick cuoi truoc ~%.2f s)", L.nPred, stat_q(&L.sPredErr, 0.5), stat_q(&L.sPredErr, 0.9), (BEATS - 1) * BEAT_DT + CUE_MARGIN, BEAT_DT);
    logmsg("TAI NGUYEN: khung hinh trung vi %.1f ms (~%.0f fps hien thi) | xu ly 1 khung %.2f ms TB, %.2f ms max | RAM dinh %.1f MB | %s",
           stat_q(&L.sFrame, 0.5), stat_q(&L.sFrame, 0.5) > 0 ? 1000.0 / stat_q(&L.sFrame, 0.5) : 0, L.sProc.n ? L.sProc.sum / L.sProc.n : 0, L.sProc.mx, peak_rss_mb(), g_vsyncOk ? "vsync" : "poll");
    if (g_log) fclose(g_log);
    return 0;
}
#endif
#endif
