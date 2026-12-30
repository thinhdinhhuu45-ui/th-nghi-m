/*  FishFight bot v3 — external-vision bot: reads the meter from the screen, predicts the zone-centre crossing, presses Space.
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
 *              power-throttling (EcoQoS) opt-out, MMCSS "Games" thread, hotkeys F10/F12, foreground "Roblox"
 *              window check (title only, no process handles), black-frame refusal.
 *              PRESS: SendInput hardware scan code 0x39 (Space) at the predicted time; the frozen needle after the
 *              press is the game's own record of the registration -> scalar-Kalman latency update, persisted in
 *              FishFight_tau.txt.  "dry" argument = measure and log only.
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
/* v4 hypothesis switches (all 0 = exact v3 behaviour; set via atoi in the test harness only) */
static int H_SNAP = 0, H_SWITCH = 0, H_KALFAST = 0, H_BOUNDS = 0, H_VROUND = 0;
static int H_CHGEARLY = 0, H_FRAMEFIT = 0, H_ZONE3 = 0, H_TAUMED = 0;
static double H_CAF_THR = 40.0;
static double med5(const double* v, int n);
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
    double tauErr[5]; int tauErrK, tauErrN;      /* v4 H_TAUMED: recent latency residuals for robust re-lock */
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
    /* H_FRAMEFIT: collapse the read staircase into displayed-frame events at the midpoint of the detection
       bracket (t[i-1], t[i]], removing the variable frame-age bias of plain time-domain LS. */
    double te[NMAX];
    for (int i = 0; i < m; i++) te[i] = (H_FRAMEFIT && i > 0 && p[i0 + i] != p[i0 + i - 1]) ? 0.5 * (t[i0 + i] + t[i0 + i - 1]) : t[i0 + i];
#define FIT_T(i) ((H_FRAMEFIT ? te[i] : t[i0 + (i)]) - tref)
    u8 keep[NMAX]; for (int i = 0; i < m; i++) keep[i] = 1;
    double tref = H_FRAMEFIT ? te[m - 1] : t[nAll - 1], a0 = 0, bb = 0, r = 0;
    for (int it = 0; it < 2; it++) {
        int n = 0; double sx = 0, sy = 0, sxx = 0, sxy = 0;
        for (int i = 0; i < m; i++) {
            if (!keep[i]) continue;
            double x = FIT_T(i), y = p[i0 + i];
            n++; sx += x; sy += y; sxx += x * x; sxy += x * y;
        }
        if (n < 4) return;
        g->fitTref = tref; g->fitXbar = sx / n; g->fitSxx = sxx - sx * sx / n; g->fitNn = n;
        double den = n * sxx - sx * sx;
        if (den <= 1e-12) return;
        bb = (n * sxy - sx * sy) / den; a0 = (sy - bb * sx) / n;
        double ss = 0;
        for (int i = 0; i < m; i++) if (keep[i]) { double rr = p[i0 + i] - (a0 + bb * FIT_T(i)); ss += rr * rr; }
        r = sqrt(ss / n);
        if (it == 0) {
            double thr = dmax(3 * r, 0.006); int changed = 0;
            for (int i = 0; i < m; i++) if (keep[i] && fabs(p[i0 + i] - (a0 + bb * FIT_T(i))) > thr) { keep[i] = 0; changed = 1; }
            if (!changed) break;
        }
    }
    double first = 0, last = 0; int cnt = 0;
    for (int i = 0; i < m; i++) if (keep[i]) { if (cnt == 0) first = t[i0 + i]; last = t[i0 + i]; cnt++; }
    /* change-point test: newest K samples all on one side of the line by clearly more than the older noise,
       needle away from the ends (a bounce looks the same) -> the speed changed: forget everything before them */
    int K = H_CHGEARLY ? 4 : 6;                      /* newest K samples = at least CHG_SPAN seconds, at least K samples */
    while (K < m && t[nAll - 1] - t[nAll - K] < (H_CHGEARLY ? 0.6 * CHG_SPAN : CHG_SPAN)) K++;
    if (USE_CHANGE && allowChange && cnt >= K + 8 && nAll >= K + 8 && m >= K + 4) {
        int c6 = 0, pos = 0; double sAbs = 0, ssOld = 0; int nOld = 0;
        for (int i = m - 1; i >= m - K; i--) {
            double rr = p[i0 + i] - (a0 + bb * FIT_T(i));
            c6++; if (rr > 0) pos++; sAbs += fabs(rr);
        }
        for (int i = 0; i < m - K; i++) if (keep[i]) { double rr = p[i0 + i] - (a0 + bb * FIT_T(i)); ssOld += rr * rr; nOld++; }
        double rOld = nOld > 0 ? sqrt(ssOld / nOld) : 1;
        double pl = p[nAll - 1], S0 = g->hi - g->lo, u = S0 > 0.3 ? (pl - g->lo) / S0 : 0.5;
        double chgThr = H_CHGEARLY ? dmax(2.5 * rOld, 0.003) : dmax(3 * rOld, 0.004);
        if (c6 == K && (pos == 0 || pos == K) && sAbs / K > chgThr && u > 0.1 && u < 0.9) {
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
            double x = FIT_T(i), y = p[i0 + i], x2 = x * x;
            s0++; s1 += x; s2 += x2; s3 += x2 * x; s4 += x2 * x2; sy += y; sxy += x * y; sxxy += x2 * y;
        }
        double D = s0 * (s2 * s4 - s3 * s3) - s1 * (s1 * s4 - s3 * s2) + s2 * (s1 * s3 - s2 * s2);
        if (fabs(D) > 1e-18) {
            double A = (sy * (s2 * s4 - s3 * s3) - s1 * (sxy * s4 - s3 * sxxy) + s2 * (sxy * s3 - s2 * sxxy)) / D;
            double B = (s0 * (sxy * s4 - s3 * sxxy) - sy * (s1 * s4 - s3 * s2) + s2 * (s1 * sxxy - sxy * s2)) / D;
            double C = (s0 * (s2 * sxxy - sxy * s3) - s1 * (s1 * sxxy - sxy * s2) + sy * (s1 * s3 - s2 * s2)) / D;
            double rssCa = 0;
            for (int i = 0; i < m; i++) if (keep[i]) { double x = FIT_T(i); double rr = p[i0 + i] - (A + B * x + C * x * x); rssCa += rr * rr; }
            double rssCv = r * r * cnt;
            double F = rssCa > 1e-12 ? (rssCv - rssCa) / (rssCa / (cnt - 3)) : 1e9;
            if (F >= H_CAF_THR && fabs(C) * 0.09 >= 0.01 && (B > 0) == (bb > 0)) { g->caOk = 1; g->caA = A; g->caB = B; g->caC = C; g->caT = tref; g->nCa++; }
        }
    }
#undef FIT_T
    if (g->fitOk && g->havePrev && cnt >= 10) {        /* bounce point from the intersection of two legs */
        if ((g->pb > 0) != (bb > 0) && fabs(g->pb - bb) > 0.1) {
            double ts = (g->a - g->pa) / (g->pb - bb), ps = g->pa + g->pb * ts;
            if (g->pb > 0 && ps >= 0.85 && ps <= 1.06) { g->nHi++; double gg = g->nHi <= 3 ? 0.5 : 0.2; g->hi += gg * (ps - g->hi); }
            else if (g->pb < 0 && ps >= -0.06 && ps <= 0.15) { g->nLo++; double gg = g->nLo <= 3 ? 0.5 : 0.2; g->lo += gg * (ps - g->lo); }
        }
        g->havePrev = 0;
    }
    if (H_BOUNDS) {   /* physical bounce points of the needle centre: keep the unfolded axis anchored */
        if (g->lo < 0.0) g->lo = 0.0; else if (g->lo > 0.06) g->lo = 0.06;
        if (g->hi < 0.94) g->hi = 0.94; else if (g->hi > 1.0) g->hi = 1.0;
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
            if (H_SNAP) {
                const double nom[4] = { 1.0 / 240, 1.0 / 120, 1.0 / 60, 1.0 / 30 };
                double bp = g->rqP, bd = 0.04;
                for (int k = 0; k < 4; k++) { double d = fabs(g->rqP - nom[k]) / nom[k]; if (d < bd) { bd = d; bp = nom[k]; } }
                g->rqP = bp;
            }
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
                    if (H_SWITCH && g->stepP > 0 && (ds > 1.4 * g->stepP || ds < 0.7 * g->stepP)) { g->stepK = 0; g->rqK = 0; }
                    g->stepHist[g->stepK % 8] = ds; g->stepK++;
                    g->stepP = trimmed_mean8(g->stepHist, g->stepK < 8 ? g->stepK : 8);
                    if (H_SNAP) {   /* the game renders at a fixed frame rate: snap the measured step period to a nominal rate */
                        const double nom[4] = { 1.0 / 240, 1.0 / 120, 1.0 / 60, 1.0 / 30 };
                        double bp = g->stepP, bd = 0.04;
                        for (int k = 0; k < 4; k++) { double d = fabs(g->stepP - nom[k]) / nom[k]; if (d < bd) { bd = d; bp = nom[k]; } }
                        g->stepP = bp;
                    }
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
    if (H_VROUND && g->vrW > 0 && g->tFresh >= 0 && tt - g->tFresh < 0.6) {   /* fresh leg: blend slope with the round-level speed, anchored at the newest sample */
        double wc = g->nFit * g->span * g->span, v = (g->vrSum + wc * fabs(g->b)) / (g->vrW + wc);
        double tr = g->fitTref, qr = aq + bq * tr;
        bq = 0.5 * (bq + v / S); aq = qr - bq * tr;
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
    if (H_TAUMED) { g->tauErr[g->tauErrK % 5] = e; g->tauErrK++; if (g->tauErrN < 5) g->tauErrN++; }
    double sigR = sqrt(g->planR > 0 ? g->planR : KAL_R);
    int outlier = (H_KALFAST || H_TAUMED) && fabs(e) > 3.0 * sigR;
    if (H_KALFAST && outlier) g->tauP = KAL_P0;   /* sudden latency shift: reopen the Kalman filter */
    if (H_TAUMED && outlier && g->tauErrN >= 3) {
        double v[5]; memcpy(v, g->tauErr, sizeof(double) * (size_t)g->tauErrN);
        for (int i = 1; i < g->tauErrN; i++) { double x = v[i]; int j = i - 1; while (j >= 0 && v[j] > x) { v[j + 1] = v[j]; j--; } v[j + 1] = x; }
        double me = med5(v, g->tauErrN);
        if (fabs(me) > 0.008) {
            double st = 0.6 * me; if (st > 0.050) st = 0.050; if (st < -0.050) st = -0.050;
            g->tau = dmin(TAU_MAX, dmax(TAU_MIN, g->tau + st)); g->tauP = KAL_P0; g->nUpd++;
            return;
        }
    }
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
    if (m->zlo >= 0 && (m->needle < 0 || fabs(m->needle - m->zlo) > 0.03)) {
        if (H_ZONE3 && z->nlo == 3) memmove(z->lo, z->lo + 1, sizeof(double) * 2);
        if (!H_ZONE3 || z->nlo < 3) push5(z->lo, &z->nlo, m->zlo); else z->lo[2] = m->zlo;
    }
    if (m->zhi >= 0 && (m->needle < 0 || fabs(m->needle - m->zhi) > 0.03)) {
        if (H_ZONE3 && z->nhi == 3) memmove(z->hi, z->hi + 1, sizeof(double) * 2);
        if (!H_ZONE3 || z->nhi < 3) push5(z->hi, &z->nhi, m->zhi); else z->hi[2] = m->zhi;
    }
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
    if (getenv("HSNAP")) H_SNAP = atoi(getenv("HSNAP"));
    if (getenv("HSWITCH")) H_SWITCH = atoi(getenv("HSWITCH"));
    if (getenv("HKALFAST")) H_KALFAST = atoi(getenv("HKALFAST"));
    if (getenv("HBOUNDS")) H_BOUNDS = atoi(getenv("HBOUNDS"));
    if (getenv("HVROUND")) H_VROUND = atoi(getenv("HVROUND"));
    if (getenv("HCHGEARLY")) H_CHGEARLY = atoi(getenv("HCHGEARLY"));
    if (getenv("HFRAMEFIT")) H_FRAMEFIT = atoi(getenv("HFRAMEFIT"));
    if (getenv("HZONE3")) H_ZONE3 = atoi(getenv("HZONE3"));
    if (getenv("HTAUMED")) H_TAUMED = atoi(getenv("HTAUMED"));
    if (getenv("HCAFTHR")) H_CAF_THR = atof(getenv("HCAFTHR"));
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

#define VK_TOGGLE 0x79                      /* F10: on / off */
#define VK_QUIT   0x7B                      /* F12: quit     */
#define HOLD_S    0.030                     /* key held this long                                         */
#define SETTLE_S  0.70                      /* max wait for the needle to freeze after a press (feedback)  */
#define ROUND_MAX 7.0                       /* no press within this -> give the round up                   */
static int DRY = 0;                         /* "dry" argument: measure + log, never press                  */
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
static HANDLE g_timer = NULL; static int g_vsyncOk = 0, g_vsyncImmediate = 0, g_flushFast = 0; static double g_vsyncRetry = 0, g_refreshHz = 0, g_pollStep = 0.002;
static int g_powerOptOut = 0, g_mmcss = 0, g_hrTimer = 0, g_mmTime = 0;
/* Win32: timeBeginPeriod/timeEndPeriod must be balanced; F10 can toggle off before F12 quits. */
static void mm_time_on(void) { if (!g_mmTime) { timeBeginPeriod(1); g_mmTime = 1; } }
static void mm_time_off(void) { if (g_mmTime) { timeEndPeriod(1); g_mmTime = 0; } }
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
    /* Win32: SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2) requires Win10 1703 and must run before any
       window/DC API; on Win8.1+ shcore.SetProcessDpiAwareness(2) gives per-monitor awareness too, and
       SetProcessDPIAware() (Vista+) is the last system-DPI fallback. */
    HMODULE u = GetModuleHandleA("user32.dll");
    if (u) { typedef BOOL (WINAPI *PSDAC)(HANDLE); PSDAC f = (PSDAC)GetProcAddress(u, "SetProcessDpiAwarenessContext"); if (f && f((HANDLE)-4)) goto dpi_done; }
    { HMODULE sh = LoadLibraryA("shcore.dll");
      if (sh) { typedef HRESULT (WINAPI *PSDA)(int); PSDA f = (PSDA)GetProcAddress(sh, "SetProcessDpiAwareness"); if (f && f(2 /*PROCESS_PER_MONITOR_DPI_AWARE*/) == S_OK) { FreeLibrary(sh); goto dpi_done; } FreeLibrary(sh); } }
    SetProcessDPIAware();
dpi_done: ;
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
            if (t1 - t0 < 0.0003) { g_flushFast++; if (++g_vsyncImmediate >= 30) { g_vsyncOk = 0; g_vsyncRetry = t1 + 5.0; g_vsyncImmediate = 0; logdbg("DWM vsync khong phan hoi -> poll 2 ms."); } }
            else g_vsyncImmediate = 0;
            if (g_vsyncOk) return t1;
        } else { g_vsyncOk = 0; g_vsyncRetry = t1 + 5.0; }
    } else if (pDwmFlush && g_vsyncRetry > 0 && t0 >= g_vsyncRetry) { g_vsyncOk = 1; g_vsyncRetry = 0; }
    sleep_s(g_pollStep); return now_s();           /* poll fallback: adaptive pace, byte-dedup yields one sample per displayed frame */
}
/* Tu dong thich ung voi may: do 24 khoang chup (khong bam phim, khong ghi file) de chon buoc poll
   bang ~1/2 chu ky man hinh, va gioi han 2..8 ms. Khi DwmFlush hoat dong thi khong ton them gi
   (chi chay 0,4 s luc khoi dong); khi DWM khong phan hoi thi tranh poll 500 Hz lam ton pin. */
static int cmp_d(const void* a, const void* b);
static void auto_pace(void) {
    double d[24]; int n = 0, prev = -1;
    for (int i = 0; i < 24; i++) {
        double t = wait_frame();
        if (prev >= 0 && n < 24) { double x = 1000.0 * (t - prev); if (x > 2 && x < 60) d[n++] = x; }
        prev = t;
    }
    double frameMs = 0;
    if (n > 0) { qsort(d, (size_t)n, sizeof(double), cmp_d); frameMs = d[n / 2]; }
    if (frameMs <= 0 && g_refreshHz > 0) frameMs = 1000.0 / g_refreshHz;
    double step = frameMs > 0 ? 0.5 * frameMs / 1000.0 : 0.004;
    if (step < 0.002) step = 0.002; else if (step > 0.008) step = 0.008;
    g_pollStep = step;
    logdbg("Tu dong nhip: khung %.1f ms (~%.0f Hz), poll %.1f ms, DwmFlush=%s.", frameMs, frameMs > 0 ? 1000.0 / frameMs : 0, 1000 * g_pollStep, g_vsyncOk ? "co" : "khong");
}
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
    g_hkOk = RegisterHotKey(NULL, 1, 0x4000 /*MOD_NOREPEAT*/, VK_TOGGLE) && RegisterHotKey(NULL, 3, 0x4000, VK_QUIT);
    if (!g_hkOk) { UnregisterHotKey(NULL, 1); UnregisterHotKey(NULL, 3); }
}
static void poll_keys(int* tog, int* quit) {
    static int pT = 0; *tog = *quit = 0;
    if (g_hkOk) { MSG msg; while (PeekMessageA(&msg, NULL, WM_HOTKEY, WM_HOTKEY, PM_REMOVE)) { if (msg.wParam == 1) *tog = 1; else if (msg.wParam == 3) *quit = 1; } }
    else { int t = key_down(VK_TOGGLE); *tog = t && !pT; pT = t; *quit = key_down(VK_QUIT); }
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
static unsigned g_rng = 1;
/* CRT rand() is seeded with 1 at startup, so rand()%256 would overwrite the same reservoir slots every run;
   a small LCG gives a uniform, repeatable reservoir. */
static void stat_add(Stat* s, double x) { if (s->n < 256) s->v[s->n] = x; else { g_rng = g_rng * 1664525u + 1013904223u; s->v[(g_rng >> 16) % 256] = x; } s->n++; s->sum += x; if (x > s->mx || s->n == 1) s->mx = x; }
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

/* ---- input: hardware scan code through SendInput (the only input API used; no hooks, no process access) */
/* Win32: SendInput returns the number of events inserted (0 on failure, e.g. UIPI when the target runs
   elevated).  Checking it prevents counting a blocked key as a press and corrupting the latency filter. */
static int key_scan(WORD scan, int up) {
    INPUT in; memset(&in, 0, sizeof in); in.type = INPUT_KEYBOARD; in.ki.wScan = scan; in.ki.dwFlags = KEYEVENTF_SCANCODE | (up ? KEYEVENTF_KEYUP : 0);
    return SendInput(1, &in, sizeof in) == 1;
}
static int act_down(void) { return key_scan(0x39, 0); }   /* 0x39 = Space */
static int act_up(void)   { return key_scan(0x39, 1); }
/* ---- precise wait: high-resolution timer for the bulk, spin for the last 1.5 ms */
static void wait_until(double ts) {
    for (;;) { double rem = ts - now_s(); if (rem <= 0) return; if (rem > 0.0025) timer_wait(g_timer, rem - 0.0015); else YieldProcessor(); }
}
/* ---- learned latency persisted next to the exe (loaded as the prior of the next session; keeps adapting) */
static char g_tauPath[MAX_PATH];
static double load_tau(void) {
    FILE* f = fopen(g_tauPath, "r"); if (!f) return -1;
    double v = -1; if (fscanf(f, "%lf", &v) != 1) v = -1; fclose(f);
    if (v < 1000 * TAU_MIN || v > 1000 * TAU_MAX) return -1;
    return v;
}
static void save_tau(double ms) { FILE* f = fopen(g_tauPath, "w"); if (f) { fprintf(f, "%.1f\n", ms); fclose(f); } }

/* ---- live state */
typedef struct {
    Agent ag; ZoneTracker zt; BarState st;
    int on, horiz, haveRoi, roi[4], lastWin[4], phase, nRound, nPress, nHit, nNoPress, nNoFocus, warnedWin, warnedBlack, warnedInput, lastDir;
    double tSearch, tRound0, tLost, tNoBar, tLastSample, tPressed, prevNeedle, settled, tauSaved, tTauSaved, pLastGood;
    int haveZone0, zoneDev; double zone0Lo, zone0Hi;
    Stat sFrame, sProc, sErr;
} Live;
static void round_start(Live* L, double tc) {
    L->phase = 1; L->nRound++; L->tRound0 = tc; L->tLost = -1; L->tNoBar = -1;
    agent_start_round(&L->ag); zt_reset(&L->zt);
    L->tLastSample = -1; L->prevNeedle = -1; L->pLastGood = -1; L->lastDir = 0; L->haveZone0 = 0; L->zoneDev = 0; L->settled = -1;
    logdbg("Luot %d: bat dau.", L->nRound);
}
/* the press: wait for the exact time, send the key (only when Roblox is the foreground window), then watch the needle
   freeze.  The frozen position is the game's own record of when the key registered -> latency feedback (Kalman). */
static void do_press(Live* L, double ts) {
    Agent* ag = &L->ag; ZoneTracker* zt = &L->zt;
    wait_until(ts);
    double tPress = now_s(); int safe = is_game(), pressed = safe && !DRY, inputOk = 1;
    if (pressed) {
        inputOk = act_down();
        if (inputOk) L->nPress++;
        else {
            pressed = 0; L->nNoFocus++;
            if (!L->warnedInput) { logmsg("SendInput that bai (0 phim duoc gui; thuong la UIPI khi Roblox chay quyen cao hon bot). Khong tinh lan bam nay."); L->warnedInput = 1; }
        }
    } else if (!safe) L->nNoFocus++;
    double tUp = tPress + HOLD_S; int up = !pressed;
    double stopDt = dmax(0.06, 3.0 * (ag->stepP > 0 ? ag->stepP : ag->period));   /* no new needle position for 3 displayed frames = frozen */
    double last = -1, tLastChange = tPress, pReg = -1;
    while (now_s() < tPress + SETTLE_S) {
        double tn = now_s();
        if (!up && tn >= tUp) { act_up(); up = 1; }
        int b2, chg = 1; Meas m2; const Meas* r2 = read_roi(L->roi, L->horiz, &L->st, &m2, &b2, 1, &chg);
        if (chg && r2 && m2.needle >= 0) { if (last < 0 || fabs(m2.needle - last) >= 0.004) { last = m2.needle; tLastChange = tn; } }
        if (last >= 0 && tn - tLastChange >= stopDt) { pReg = last; break; }
        sleep_s(0.002);
    }
    if (!up) act_up();
    char msg[512]; int k = snprintf(msg, sizeof msg, "Luot %d: %s +%.2fs | du doan kim %.3f | vung %.3f-%.3f", L->nRound,
                                    DRY ? "DRY (khong bam)" : (safe ? (inputOk ? "BAM" : "KHONG BAM (SendInput that bai)") : "KHONG BAM (Roblox mat focus)"), tPress - L->tRound0, agent_planned_needle(ag), zt->zlo, zt->zhi);
    if (pReg >= 0) {
        int inside = zt->have && pReg >= zt->zlo && pReg <= zt->zhi;
        double c = 0.5 * (zt->zlo + zt->zhi), e = fabs(ag->b) >= 0.05 && L->lastDir != 0 ? L->lastDir * (pReg - c) / fabs(ag->b) : 0;
        if (pressed) {
            if (inside) L->nHit++;
            agent_feedback(ag, tPress, pReg);
            if (fabs(e) < 0.4) stat_add(&L->sErr, 1000 * e);
            /* ghi tau khong qua 1 lan / 3 s va chi khi doi >= 1 ms: khong ghi file lien tuc */
            if (ag->nUpd >= 3 && fabs(1000 * ag->tau - L->tauSaved) >= 1.0 && tPress - L->tTauSaved >= 3.0) { L->tauSaved = 1000 * ag->tau; L->tTauSaved = tPress; save_tau(L->tauSaved); }
        }
        k += snprintf(msg + k, sizeof msg - k, " | kim dung %.3f -> %s | lech tam %+.0f ms", pReg, inside ? "TRUNG" : "TRUOT", 1000 * e);
    } else k += snprintf(msg + k, sizeof msg - k, " | (khong doc duoc kim sau khi bam)");
    if (ag->nChange + ag->nCa > 0) k += snprintf(msg + k, sizeof msg - k, " | doi toc do %d, gia toc %d", ag->nChange, ag->nCa);
    snprintf(msg + k, sizeof msg - k, " | tre %.0f ms | tong %d/%d", 1000 * ag->tau, L->nHit, L->nPress);
    logmsg("%s", msg);
    L->phase = 2; L->tLost = -1; L->tPressed = tPress; L->settled = pReg >= 0 ? pReg : -1; L->prevNeedle = -1;
    mm_time_off();   /* het vong dang do: tra timer ve 15,6 ms de CPU tiet kiem pin */
}

static double q_arr(double* v, int n, double q) {
    if (n <= 0) return -1;
    qsort(v, (size_t)n, sizeof(double), cmp_d);
    return v[(int)(q * (n - 1) + 0.5)];
}
/* CALIB: real-machine measurement of display cadence, DwmFlush pacing and SendInput -> GetAsyncKeyState
   loopback latency (Win32 docs: GetAsyncKeyState returns the key state at call time).  No hooks, no process
   memory.  Run with a harmless window (Notepad) foreground, NOT Roblox. */
static int run_calib(void) {
    double dt[256], capT[256]; int n = 0;
    mm_time_on();
    printf("CALIB: do 120 khung hinh, xin doi v giay...\n"); fflush(stdout);
    g_flushFast = 0;
    double tPrev = -1;
    for (int i = 0; i < 120; i++) {
        double a = now_s();
        double b = wait_frame(); (void)a;
        if (tPrev > 0 && n < 256) dt[n] = 1000.0 * (b - tPrev);
        tPrev = b;
        double c = now_s();
        const u8* px = cap_full(0, 0, 640, 360);
        double d = now_s();
        if (n < 256) capT[n] = px ? 1000.0 * (d - c) : -1;
        if (px) n++;
        sleep_s(0.001);
    }
    int loopMs[16], nl = 0, blocked = 0;
    if (is_game()) {
        printf("CALIB: Roblox dang o truoc mat -> bo qua do tre phim (mo Notepad roi chay lai calib).\n");
    } else {
        printf("CALIB: do 10 lan SendInput(0x39) -> GetAsyncKeyState(VK_SPACE)...\n"); fflush(stdout);
        for (int i = 0; i < 10; i++) {
            double t0 = now_s();
            if (!act_down()) { blocked = 1; break; }
            double tHit = -1;
            while (now_s() - t0 < 0.100) { if (key_down(VK_SPACE)) { tHit = now_s(); break; } YieldProcessor(); }
            act_up();
            while (now_s() - t0 < 0.200 && key_down(VK_SPACE)) sleep_s(0.001);
            if (tHit > 0 && nl < 16) loopMs[nl++] = (int)(1000.0 * (tHit - t0) + 0.5);
            sleep_s(0.010);
        }
    }
    char cp[MAX_PATH]; log_path(cp, sizeof cp, "FishFight_calib.txt");
    FILE* f = fopen(cp, "w");
    #define CALIB_OUT(...) do { printf(__VA_ARGS__); if (f) fprintf(f, __VA_ARGS__); } while (0)
    CALIB_OUT("CALIB (may that) - DwmFlush=%s refresh=%.0f Hz | khong phan hoi nhanh %d/%d\n",
              g_vsyncOk ? "co" : "khong", g_refreshHz, g_flushFast, n);
    CALIB_OUT("  chu ky chup: trung vi %.2f ms (~%.0f fps), p90 %.2f ms, max %.2f ms\n",
              q_arr(dt, n - 1, 0.5), q_arr(dt, n - 1, 0.5) > 0 ? 1000.0 / q_arr(dt, n - 1, 0.5) : 0,
              q_arr(dt, n - 1, 0.9), q_arr(dt, n - 1, 1.0));
    CALIB_OUT("  thoi gian BitBlt 640x360: trung vi %.2f ms, max %.2f ms\n", q_arr(capT, n, 0.5), q_arr(capT, n, 1.0));
    double lm[16]; for (int i = 0; i < nl; i++) lm[i] = loopMs[i];
    if (blocked) CALIB_OUT("  phim: SendInput that bai (0 phim; kiem tra UIPI / quyen Administrator)\n");
    else if (nl > 0) CALIB_OUT("  vong lap phim SendInput -> GetAsyncKeyState: trung vi %d ms, p90 %d ms, max %d ms (%d lan)\n",
                               (int)q_arr(lm, nl, 0.5), (int)q_arr(lm, nl, 0.9), (int)q_arr(lm, nl, 1.0), nl);
    else CALIB_OUT("  phim: khong do duoc (chay calib khi Roblox KHONG o truoc mat)\n");
    if (f) { fclose(f); printf("  Da luu: %s\n", cp); }
    #undef CALIB_OUT
    mm_time_off();
    return 0;
}
int main(int argc, char** argv) {
    if (argc > 1 && _stricmp(argv[1], "calib") == 0) { QueryPerformanceFrequency(&qpf); os_setup(); cap_init(); return run_calib(); }
    DRY = (argc > 1 && _stricmp(argv[1], "dry") == 0) || (getenv("FISHBOT_DRY") && strcmp(getenv("FISHBOT_DRY"), "1") == 0);
    QueryPerformanceFrequency(&qpf);
    os_setup(); hotkeys_init();
    { HANDLE hin = GetStdHandle(STD_INPUT_HANDLE); DWORD mode; if (GetConsoleMode(hin, &mode)) SetConsoleMode(hin, (mode & ~0x40u) | 0x80u); }   /* no QuickEdit freeze */
    SetConsoleTitleA(DRY ? "FishFight bot v5 (DRY)  |  F10 bat/tat   F12 thoat" : "FishFight bot v5  |  F10 bat/tat   F12 thoat");
    cap_init();
    auto_pace();   /* do nhip may tu dong luc mo may, khong bam phim, khong ghi file */
    char lp[MAX_PATH]; log_path(lp, sizeof lp, "FishFight_log.txt"); g_log = fopen(lp, "a");
    log_path(g_tauPath, sizeof g_tauPath, "FishFight_tau.txt");
    printf("============================================================================\n");
    printf("  FishFight bot v5  -  tu bam SPACE khi kim vao giua vung xanh (1 file, khong cai gi them)\n");
    printf("  F10 : BAT / TAT (dang BAT san)      F12 : thoat\n");
    printf("  Chay 'FishFight_Bot_v5.exe calib' truoc khi choi (mo Notepad, KHONG focus Roblox) de do tre may that.\n");
    printf("  Roblox: cua so hoac borderless; chi bam khi cua so Roblox dang o truoc mat.\n");
    printf("  Do tre may ban tu hoc sau moi lan bam (cot 'tre'), luu vao FishFight_tau.txt.\n");
    if (DRY) printf("  CHE DO THU (DRY): chi do va in ra, KHONG bam phim.\n");
    printf("  Log: %s\n", lp);
    printf("============================================================================\n"); fflush(stdout);
    logdbg("Khoi dong. vsync(DwmFlush)=%s refresh=%.0f Hz | hi-res timer=%s | EcoQoS opt-out=%s | MMCSS=%s | hotkeys=%s%s",
           g_vsyncOk ? "co" : "khong", g_refreshHz, g_hrTimer ? "co" : "khong", g_powerOptOut ? "co" : "khong", g_mmcss ? "co" : "khong", g_hkOk ? "RegisterHotKey" : "poll", DRY ? " | DRY" : "");

    Live L; memset(&L, 0, sizeof L); agent_init(&L.ag); zt_reset(&L.zt); bar_state_init(&L.st);
    L.on = 1; L.tLost = -1; L.tNoBar = -1; L.tLastSample = -1; L.prevNeedle = -1; L.pLastGood = -1; L.settled = -1;
    memset(L.lastWin, -1, sizeof L.lastWin);
    { double tf = load_tau(); L.tauSaved = tf; if (tf > 0) { L.ag.tau = tf / 1000.0; logmsg("Nap do tre da hoc lan truoc: %.0f ms (van tu chinh tiep).", tf); } }
    Meas m;
    for (;;) {
        int tog, quit; poll_keys(&tog, &quit);
        if (quit) { logmsg("F12 -> thoat."); break; }
        if (tog) {
            L.on = !L.on; logmsg(L.on ? "F10 -> BAT. Dang tim thanh do trong cua so Roblox..." : "F10 -> TAT.");
            L.haveRoi = 0; L.phase = 0; L.tNoBar = -1; mm_time_off();
        }
        if (!L.on) { mm_time_off(); Sleep(80); continue; }

        int win[4];
        if (!game_rect(win)) {
            if (!L.warnedWin) { logmsg("Roblox khong o truoc mat (bam vao cua so game). Dang cho..."); L.warnedWin = 1; }
            L.haveRoi = 0; L.phase = 0; mm_time_off(); Sleep(150); continue;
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
                if (!L.warnedBlack) { logmsg("Anh chup DEN (Roblox fullscreen doc quyen?). Chuyen sang cua so / borderless. Khong bam."); L.warnedBlack = 1; }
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
        /* Microsoft: giu timeBeginPeriod(1) co the ngan CPU vao che do tiet kiem dien (~+20% hao pin).
           Chi bat trong vong dang do/bam (phase 1), tat ngay khi cho vong moi hoac khong co Roblox. */
        if (L.phase == 1) mm_time_on(); else mm_time_off();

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
                sleep_s(0.025);
            }
            continue;
        }
        if (L.phase == 2) {                               /* after the press: meter vanishes or the needle runs again */
            if (seen) {
                L.tLost = -1;
                if (m.needle >= 0 && tc - L.tPressed > 0.5) {
                    if (L.settled < 0) L.settled = m.needle;
                    else if (fabs(m.needle - L.settled) > 0.08) L.phase = 0;
                }
            } else { if (L.tLost < 0) L.tLost = tc; else if (tc - L.tLost > 0.4) L.phase = 0; }
            if (L.phase == 2 && tc - L.tRound0 > 15.0) { L.phase = 0; L.haveRoi = 0; }
            sleep_s(0.025);
            continue;
        }
        /* ---------- phase 1: measuring + pressing */
        if (!changed) {                                   /* same displayed frame: nothing new in the strip */
            if (L.tLost >= 0 && tc - L.tLost > 0.4) { logdbg("Luot %d: thanh do bien mat truoc khi bam.", L.nRound); L.phase = 0; continue; }
            if (tc - L.tRound0 > ROUND_MAX) { logmsg("Luot %d: khong bam (het %.0f s, kim/vung khong du ro).", L.nRound, ROUND_MAX); L.nNoPress++; L.phase = 2; L.tPressed = tc; L.settled = -1; }
            continue;
        }
        if (!seen) {
            if (L.tLost < 0) L.tLost = tc;
            else if (tc - L.tLost > 0.4) { logdbg("Luot %d: thanh do bien mat truoc khi bam.", L.nRound); L.phase = 0; }
            agent_update(&L.ag, tc, 0, 0);
            continue;
        }
        L.tLost = -1;
        if (L.tLastSample >= 0) stat_add(&L.sFrame, 1000.0 * (tc - L.tLastSample));
        L.tLastSample = tc;
        /* new round without a visible freeze: the needle jumps, or the green zone changes (next round of the same fight) */
        {
            int newRound = 0;
            if (m.needle >= 0 && L.prevNeedle >= 0 && fabs(m.needle - L.prevNeedle) > 0.30) newRound = 1;
            if (L.haveZone0 && m.zlo >= 0 && m.zhi >= 0 && (fabs(m.zlo - L.zone0Lo) > 0.06 || fabs(m.zhi - L.zone0Hi) > 0.06)) { if (++L.zoneDev >= 2) newRound = 1; }
            else L.zoneDev = 0;
            if (newRound) { logdbg("Luot %d: kim nhay / vung doi -> luot moi.", L.nRound); round_start(&L, tc); }
        }
        zt_update(&L.zt, &m);
        if (L.zt.have) { if (!L.haveZone0) { L.zone0Lo = L.zt.zlo; L.zone0Hi = L.zt.zhi; L.haveZone0 = 1; } agent_set_zone(&L.ag, L.zt.zlo, L.zt.zhi); }
        if (m.needle >= 0) { if (L.prevNeedle >= 0) { double d = m.needle - L.prevNeedle; if (fabs(d) >= 0.004) L.lastDir = d > 0 ? 1 : -1; } L.prevNeedle = m.needle; }
        double ts = agent_update(&L.ag, tc, m.needle, m.needle >= 0);
        if (ts >= 0) { do_press(&L, ts); continue; }
        if (tc - L.tRound0 > ROUND_MAX) { logmsg("Luot %d: khong bam (het %.0f s, kim/vung khong du ro).", L.nRound, ROUND_MAX); L.nNoPress++; L.phase = 2; L.tPressed = tc; L.settled = -1; }
    }
    mm_time_off();
    logmsg("TONG KET: %d luot, bam %d, TRUNG %d, bo qua %d, mat focus %d | lech tam trung vi %+.0f ms, p90 |lech| %.0f ms | tre cuoi %.0f ms (%d lan hoc)",
           L.nRound, L.nPress, L.nHit, L.nNoPress, L.nNoFocus, stat_q(&L.sErr, 0.5), stat_q(&L.sErr, 0.9), 1000 * L.ag.tau, L.ag.nUpd);
    logmsg("TAI NGUYEN: khung hinh trung vi %.1f ms (~%.0f fps hien thi) | xu ly 1 khung %.2f ms TB, %.2f ms max | RAM dinh %.1f MB | %s",
           stat_q(&L.sFrame, 0.5), stat_q(&L.sFrame, 0.5) > 0 ? 1000.0 / stat_q(&L.sFrame, 0.5) : 0, L.sProc.n ? L.sProc.sum / L.sProc.n : 0, L.sProc.mx, peak_rss_mb(), g_vsyncOk ? "vsync" : "poll");
    if (g_log) fclose(g_log);
    return 0;
}
#endif
#endif
