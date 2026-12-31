/* FishFight locked timing-agent port, development harness.
 *
 * This file is a C translation of v6/reference/agent_locked.py.  It is not
 * the shipped v6 exe: the Windows capture/input runtime is deliberately not
 * included here.  Build with:
 *   gcc -O2 -Wall -Wextra -DFF_TEST agent_locked_port.c -o fftest_locked -lm
 * Protocol: M/R/Z/U/F/T/Q, with U t pos|none and F ts p_reg.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>
#include "v6_api.h"

#define LO_B 0.012
#define HI_B 0.988
#define SPAN (HI_B - LO_B)
#define JIT_HALF 0.0024
#define EXEC_MEAN 0.0002
#define TAU_LO 0.004
#define TAU_HI 0.085
#define SQ2 1.4142135623730950488
#define MAX_OBS 16384
#define MAX_FRAMES 400
#define MAX_FIT 500
#define LAT_GRID_N 525
#define MAX_SEEN_P 64
#define MAX_CROSS 256

/* Development-only latency-policy switch; zero is the locked reference. */
#ifndef FF_LAT_MODE
#define FF_LAT_MODE 0
#endif
#ifndef FF_LAT_THRESHOLD
#define FF_LAT_THRESHOLD 0.012
#endif
#ifndef FF_LAT_CENTER_WINDOW
#define FF_LAT_CENTER_WINDOW 0.008
#endif
#ifndef FF_LAT_OVERLAP
#define FF_LAT_OVERLAP 0.001
#endif
#ifndef FF_LAT_HIGH_THRESHOLD
#define FF_LAT_HIGH_THRESHOLD 0.020
#endif
#ifndef FF_LAT_Z_THRESHOLD
#define FF_LAT_Z_THRESHOLD 3.0
#endif
#ifndef FF_LAT_Z_HIGH
#define FF_LAT_Z_HIGH 5.0
#endif
#ifndef FF_LAT_KAL_R
#define FF_LAT_KAL_R 0.006
#endif
#ifndef FF_LAT_KAL_Q
#define FF_LAT_KAL_Q 0.002
#endif
/* Development-only planner lead variants.  Zero preserves the locked lead. */
#ifndef FF_LEAD_MODE
#define FF_LEAD_MODE 0
#endif
#ifndef FF_REQUIRE_RESOLVED_LOCK
#define FF_REQUIRE_RESOLVED_LOCK 0
#endif
/* Development-only planner safeguards.  Defaults preserve the locked policy. */
#ifndef FF_MIN_SPAN
#define FF_MIN_SPAN 0.6
#endif
#ifndef FF_NEED_T2
#define FF_NEED_T2 0.985
#endif
#ifndef FF_NEED_T4
#define FF_NEED_T4 0.97
#endif
#ifndef FF_NEED_T55
#define FF_NEED_T55 0.93
#endif
#ifndef FF_NEED_T63
#define FF_NEED_T63 0.80
#endif
#ifndef FF_FRAME_SIG
#define FF_FRAME_SIG 0.0
#endif
#ifndef FF_AMBIG_FEEDBACK
#define FF_AMBIG_FEEDBACK 0
#endif
#ifndef FF_TAU_CLAMP
#define FF_TAU_CLAMP 0
#endif
#ifndef FF_EARLY_NEED
#define FF_EARLY_NEED 1.1
#endif
#ifndef FF_PERSIST_DTCAP
#define FF_PERSIST_DTCAP 0
#endif
#ifndef FF_RELOCK_CONFIRM
#define FF_RELOCK_CONFIRM 2
#endif
#ifndef FF_STRICT_NARROW
#define FF_STRICT_NARROW 0
#endif
#ifndef FF_NARROW_V
#define FF_NARROW_V 1.3
#endif
#ifndef FF_NARROW_HW
#define FF_NARROW_HW 0.04
#endif

static const double NOMINAL_P[3] = {1.0/120.0, 1.0/60.0, 1.0/30.0};
static const double P_HYP[3] = {1.0/120.0, 1.0/60.0, 1.0/30.0};

static double dmax(double a, double b) { return a > b ? a : b; }
static double dmin(double a, double b) { return a < b ? a : b; }
static double tri(double u) {
    u = fmod(u, 2.0); if (u < 0) u += 2.0;
    return 1.0 - fabs(u - 1.0);
}
static double Phi(double x) { return 0.5 * (1.0 + erf(x / SQ2)); }
static int cmp_double(const void *aa, const void *bb) {
    double a = *(const double*)aa, b = *(const double*)bb;
    return a < b ? -1 : a > b ? 1 : 0;
}
static int cmp_int(const void *aa, const void *bb) {
    int a = *(const int*)aa, b = *(const int*)bb;
    return a < b ? -1 : a > b ? 1 : 0;
}
static int cmp_double_desc(const void *aa, const void *bb) {
    double a = *(const double*)aa, b = *(const double*)bb;
    return a > b ? -1 : a < b ? 1 : 0;
}
/* NumPy's median/percentile do not reorder the caller's array.  Keep the
 * input order: residuals must remain paired with their observations. */
static double median_double(const double *v, int n) {
    if (n <= 0) return 0.0;
    double *a = (double*)malloc((size_t)n * sizeof(double));
    if (!a) return 0.0;
    memcpy(a, v, (size_t)n * sizeof(double));
    qsort(a, (size_t)n, sizeof(double), cmp_double);
    double out = (n & 1) ? a[n/2] : 0.5 * (a[n/2 - 1] + a[n/2]);
    free(a);
    return out;
}
/* NumPy's default linear percentile, used by the reference agent. */
static double percentile_double(const double *v, int n, double q) {
    if (n <= 0) return 0.0;
    double *a = (double*)malloc((size_t)n * sizeof(double));
    if (!a) return 0.0;
    memcpy(a, v, (size_t)n * sizeof(double));
    qsort(a, (size_t)n, sizeof(double), cmp_double);
    double out;
    if (n == 1) out = a[0];
    else {
        double x = (n - 1) * q / 100.0;
        int i = (int)floor(x), j = (int)ceil(x);
        if (i >= n) i = n - 1;
        if (j >= n) j = n - 1;
        out = a[i] + (a[j] - a[i]) * (x - i);
    }
    free(a);
    return out;
}
static double mean_double(const double *v, int n) {
    double s = 0; int i; for (i = 0; i < n; i++) s += v[i];
    return n ? s / n : 0.0;
}
static double variance_double(const double *v, int n) {
    if (n <= 0) return 0.0;
    double m = mean_double(v, n), s = 0; int i;
    for (i = 0; i < n; i++) { double d = v[i] - m; s += d*d; }
    return s / n;
}
static int unique_int_count(const int *v, int n) {
    int *a = (int*)malloc((size_t)(n > 0 ? n : 1) * sizeof(int));
    int i, count = 0; if (!a) return 0;
    for (i = 0; i < n; i++) a[i] = v[i];
    qsort(a, (size_t)n, sizeof(int), cmp_int);
    for (i = 0; i < n; i++) if (i == 0 || a[i] != a[i-1]) count++;
    free(a); return count;
}

/* ------------------------------- latency estimator */
typedef struct {
    double Pmax, lo0, hi0, base, df;
} OpenInterval;
typedef struct {
    double lo, hi, sigma;
    int have_fast; double fast_lo, fast_hi;
    int have_pm; OpenInterval pm;
} LatencyInterval;
typedef struct {
    LatencyInterval ivals[25]; int n_ivals;
    LatencyInterval cand[4]; int n_cand;
    int have_P_h; double P_h;
    double lo, hi; int n; double tau, sigma;
    /* Development-only trace of the most recent feedback interval. */
    double dbg_lo, dbg_hi, dbg_sigma; int dbg_have, dbg_consistent, dbg_relock;
    double kal_tau, kal_P; int kal_n;
} LatencyEstimator;

static void latency_init(LatencyEstimator *l) {
    memset(l, 0, sizeof *l);
    l->lo = TAU_LO; l->hi = TAU_HI;
    l->tau = 0.5 * (TAU_LO + TAU_HI); l->sigma = 0.02;
    l->kal_tau=l->tau; l->kal_P=0.025*0.025; l->kal_n=0;
}
static double interval_density(double g, double lo, double hi, double sg) {
    return 0.5 * (erf((g-lo)/(sg*SQ2)) - erf((g-hi)/(sg*SQ2))) /
           dmax(hi-lo, 1e-4);
}
static int searchsorted_cdf(const double *cdf, int n, double target) {
    int i = 0; while (i < n && cdf[i] < target) i++;
    if (i >= n) i = n - 1;
    return i;
}
/* The solver is split out below; this wrapper keeps all array initialization
   in one place and makes the reference equations easier to audit. */
static void latency_update(LatencyEstimator *l) {
    double g[LAT_GRID_N], LP[LAT_GRID_N] = {0}, d[LAT_GRID_N], dP[LAT_GRID_N];
    double post[LAT_GRID_N], cdf[LAT_GRID_N], open_ll[3][LAT_GRID_N] = {{0}};
    int open_seen[3] = {0,0,0}, open_order[3], n_open = 0;
    int i, j, h, has_open = 0;
    for (i = 0; i < LAT_GRID_N; i++) g[i] = -0.008 + i * 0.0002;
    for (i = 0; i < l->n_ivals; i++) {
        LatencyInterval *iv = &l->ivals[i];
        double wgt = pow(0.95, l->n_ivals - 1 - i), floor_value = 0.0;
        if (iv->have_pm) {
            OpenInterval *pm = &iv->pm;
            double hyps[3]; int nh = 0, none_index;
            has_open = 1;
            for (h = 0; h < 3; h++) if (P_HYP[h] < pm->Pmax) hyps[nh++] = P_HYP[h];
            none_index = nh; nh++;
            double wq = nh > 1 ? 1.0 / (nh - 1 + 0.35) : 1.0;
            for (j = 0; j < LAT_GRID_N; j++) d[j] = 0.0;
            double wmax = 0.0;
            for (h = 0; h < nh; h++) {
                int is_none = (h == none_index), hh = 0;
                double P = is_none ? 0.0 : hyps[h], e, Pw, w;
                if (is_none) {
                    e = pm->base + pm->Pmax * pm->df; Pw = pm->Pmax;
                    w = nh > 1 ? 0.35 * wq : 1.0;
                } else {
                    e = pm->base + P * pm->df; Pw = P; w = wq;
                    while (hh < 3 && P_HYP[hh] != P) hh++;
                }
                double sg = dmax(0.0008, 0.5*e);
                for (j = 0; j < LAT_GRID_N; j++) {
                    dP[j] = interval_density(g[j], pm->lo0 - Pw - e, pm->hi0 + e, sg);
                    d[j] += w * dP[j];
                }
                wmax = dmax(wmax, Pw + 2*e);
                if (!is_none) {
                    if (!open_seen[hh]) { open_seen[hh] = 1; open_order[n_open++] = hh; }
                    for (j = 0; j < LAT_GRID_N; j++)
                        open_ll[hh][j] += wgt * log(dP[j] + 0.03/(Pw + 2*e));
                }
            }
            floor_value = 0.03 / wmax;
        } else if (!iv->have_fast) {
            for (j = 0; j < LAT_GRID_N; j++)
                d[j] = interval_density(g[j], iv->lo, iv->hi, iv->sigma);
            floor_value = 0.03 / (iv->hi - iv->lo);
        } else {
            double flo = dmax(iv->lo, iv->fast_lo), fhi = dmin(iv->hi, iv->fast_hi);
            for (j = 0; j < LAT_GRID_N; j++)
                d[j] = 0.5*interval_density(g[j], iv->lo, iv->hi, iv->sigma) +
                       0.5*interval_density(g[j], flo, fhi, iv->sigma);
            floor_value = 0.03 / (iv->hi - iv->lo);
        }
        for (j = 0; j < LAT_GRID_N; j++) LP[j] += wgt * log(d[j] + floor_value);
    }
    double maxLP = LP[0]; for (i = 1; i < LAT_GRID_N; i++) if (LP[i] > maxLP) maxLP = LP[i];
    double sum = 0.0;
    for (i = 0; i < LAT_GRID_N; i++) { post[i] = exp(LP[i] - maxLP); sum += post[i]; }
    if (sum <= 0 || !isfinite(sum)) sum = 1.0;
    for (i = 0; i < LAT_GRID_N; i++) post[i] /= sum;
    int imax = 0; for (i = 1; i < LAT_GRID_N; i++) if (post[i] > post[imax]) imax = i;
    double mean = 0.0; for (i = 0; i < LAT_GRID_N; i++) mean += g[i] * post[i];
    double var = 0.0; for (i = 0; i < LAT_GRID_N; i++) { double x = g[i]-mean; var += x*x*post[i]; }
    double sd = sqrt(dmax(var, 1e-10));
    double acc = 0.0; for (i = 0; i < LAT_GRID_N; i++) { acc += post[i]; cdf[i] = acc; }
    int ilo99 = searchsorted_cdf(cdf, LAT_GRID_N, 0.005);
    int ihi99 = searchsorted_cdf(cdf, LAT_GRID_N, 0.995);
    int lo68 = searchsorted_cdf(cdf, LAT_GRID_N, 0.16);
    int hi68 = searchsorted_cdf(cdf, LAT_GRID_N, 0.84);
    double lo99 = g[ilo99], hi99 = g[ihi99];
    l->tau = 0.5 * (0.5 * (g[lo68] + g[hi68]) + mean);
#if FF_TAU_CLAMP
    l->tau = dmin(TAU_HI, dmax(TAU_LO, l->tau));
#endif
    l->lo = lo99; l->hi = hi99; l->sigma = dmax(0.0007, sd);
    l->have_P_h = 0;
    if (has_open && n_open > 0) {
        double best = open_ll[open_order[0]][imax]; int best_h = open_order[0];
        for (i = 1; i < n_open; i++) {
            h = open_order[i]; if (open_ll[h][imax] > best) { best = open_ll[h][imax]; best_h = h; }
        }
        l->have_P_h = 1; l->P_h = P_HYP[best_h];
    }
}
static void latency_add(LatencyEstimator *l, double lo, double hi, double sigma,
                        int have_fast, double fast_lo, double fast_hi,
                        int have_pm, OpenInterval pm) {
    lo = dmax(lo, TAU_LO - 0.012); hi = dmin(hi, TAU_HI + 0.012);
    if (hi <= lo) return;
    sigma = dmax(sigma, 0.0005); l->n++;
    l->dbg_lo=lo; l->dbg_hi=hi; l->dbg_sigma=sigma; l->dbg_have=1;
    l->dbg_consistent=0; l->dbg_relock=0;
    LatencyInterval iv; memset(&iv, 0, sizeof iv);
    iv.lo = lo; iv.hi = hi; iv.sigma = sigma;
    iv.have_fast = have_fast; iv.fast_lo = fast_lo; iv.fast_hi = fast_hi;
    iv.have_pm = have_pm; iv.pm = pm;
#if FF_LAT_MODE == 12
    /* Scalar random-walk latency filter using the feedback interval centre.
     * This is an experimental estimator, not the locked posterior. */
    double z=0.5*(lo+hi), R=FF_LAT_KAL_R, Q=FF_LAT_KAL_Q;
    double P=l->kal_P+Q*Q, gain=P/(P+R*R), step=gain*(z-l->kal_tau);
    if (step>0.050) step=0.050; else if (step<-0.050) step=-0.050;
    l->kal_tau=dmin(TAU_HI,dmax(TAU_LO,l->kal_tau+step));
    l->kal_P=(1.0-gain)*P; l->kal_n++;
    l->tau=l->kal_tau; l->sigma=dmax(0.0007,sqrt(l->kal_P));
    l->lo=l->tau-2.58*l->sigma; l->hi=l->tau+2.58*l->sigma;
    l->ivals[0]=iv; l->n_ivals=1; l->n_cand=0;
    return;
#endif
    if (l->n_ivals == 0) { l->ivals[0] = iv; l->n_ivals = 1; latency_update(l); return; }
    int consistent = (hi + 2*sigma >= l->lo - 0.001) &&
                     (lo - 2*sigma <= l->hi + 0.001);
#if FF_LAT_MODE == 1 || FF_LAT_MODE == 2 || FF_LAT_MODE == 5 || FF_LAT_MODE == 11
    /* Strict interval overlap is a change detector, not a tuning threshold
     * on the bench: ordinary noisy intervals retain the locked posterior. */
    consistent = (hi >= l->lo - FF_LAT_OVERLAP) && (lo <= l->hi + FF_LAT_OVERLAP);
#endif
#if FF_LAT_MODE == 3 || FF_LAT_MODE == 4 || FF_LAT_MODE == 6
    if (fabs(0.5*(lo+hi)-l->tau) > FF_LAT_THRESHOLD) consistent=0;
#endif
#if FF_LAT_MODE == 7
    int strict_consistent=(hi >= l->lo-FF_LAT_OVERLAP) && (lo <= l->hi+FF_LAT_OVERLAP);
    int immediate_reset=0;
    double residual=0.5*(lo+hi)-l->tau;
    if (fabs(residual)>FF_LAT_THRESHOLD) consistent=0;
    if (fabs(residual)>FF_LAT_HIGH_THRESHOLD && !strict_consistent) immediate_reset=1;
#endif
#if FF_LAT_MODE == 8 || FF_LAT_MODE == 9 || FF_LAT_MODE == 10
    double z_residual=fabs(0.5*(lo+hi)-l->tau)/sqrt(sigma*sigma+l->sigma*l->sigma+0.002*0.002);
    int z_immediate=0;
    if (z_residual>FF_LAT_Z_THRESHOLD) consistent=0;
#if FF_LAT_MODE == 9
    int z_strict=(hi >= l->lo-FF_LAT_OVERLAP) && (lo <= l->hi+FF_LAT_OVERLAP);
    if (z_residual>FF_LAT_Z_HIGH && !z_strict) z_immediate=1;
#endif
#if FF_LAT_MODE == 10
    int z_strict=(hi >= l->lo-FF_LAT_OVERLAP) && (lo <= l->hi+FF_LAT_OVERLAP);
    if (!z_strict) { consistent=0; z_immediate=1; }
#endif
#endif
    l->dbg_consistent=consistent;
    if (consistent) {
        if (l->n_ivals < 25) l->ivals[l->n_ivals++] = iv;
        l->n_cand = 0;
    } else {
#if FF_LAT_MODE == 11
        l->ivals[0]=iv; l->n_ivals=1; l->n_cand=0;
        l->tau=0.5*(lo+hi); l->sigma=dmax(0.0007,(hi-lo)/3.2);
        l->lo=lo; l->hi=hi;
        return;
#endif
#if FF_LAT_MODE == 9 || FF_LAT_MODE == 10
        if (z_immediate) {
            l->ivals[0]=iv; l->n_ivals=1; l->n_cand=0; latency_update(l);
            return;
        }
#endif
#if FF_LAT_MODE == 7
        if (immediate_reset) {
            l->ivals[0]=iv; l->n_ivals=1; l->n_cand=0; latency_update(l);
            return;
        }
#endif
#if FF_LAT_MODE == 1 || FF_LAT_MODE == 2 || FF_LAT_MODE == 3 || FF_LAT_MODE == 4
        l->tau=0.5*(lo+hi); l->sigma=dmax(0.0007,(hi-lo)/3.2);
        l->lo=lo; l->hi=hi; l->dbg_relock=1;
#if FF_LAT_MODE == 2 || FF_LAT_MODE == 4
        l->ivals[0]=iv; l->n_ivals=1; l->n_cand=0; latency_update(l);
#endif
        return;
#endif
        if (l->n_cand < FF_RELOCK_CONFIRM) l->cand[l->n_cand++] = iv;
        if (l->n_cand >= FF_RELOCK_CONFIRM) {
            int confirmed = 1, k;
            for (k = 1; k < FF_RELOCK_CONFIRM; k++) {
                LatencyInterval *c0 = &l->cand[l->n_cand-FF_RELOCK_CONFIRM+k-1];
                LatencyInterval *c1 = &l->cand[l->n_cand-FF_RELOCK_CONFIRM+k];
                if (c0->hi < c1->lo || c1->hi < c0->lo
#if FF_LAT_MODE == 6 || FF_LAT_MODE == 7 || FF_LAT_MODE == 8 || FF_LAT_MODE == 9 || FF_LAT_MODE == 10
                    || fabs(0.5*(c0->lo+c0->hi)-0.5*(c1->lo+c1->hi)) >= FF_LAT_CENTER_WINDOW
#endif
                    ) { confirmed = 0; break; }
            }
            if (confirmed) {
                for (k = 0; k < FF_RELOCK_CONFIRM; k++)
                    l->ivals[k] = l->cand[l->n_cand-FF_RELOCK_CONFIRM+k];
                l->n_ivals = FF_RELOCK_CONFIRM; l->n_cand = 0;
                l->dbg_relock=1; latency_update(l); return;
            }
            /* Keep the longest recent suffix that can still confirm a change. */
            int keep = FF_RELOCK_CONFIRM - 1;
            memmove(l->cand, l->cand + l->n_cand - keep,
                    (size_t)keep * sizeof(LatencyInterval));
            l->n_cand = keep;
        }
        return;
    }
    if (l->n_ivals > 24) {
        memmove(l->ivals, l->ivals + l->n_ivals - 24, 24 * sizeof(LatencyInterval));
        l->n_ivals = 24;
    }
    latency_update(l);
}

/* ------------------------------- frame and round state */
typedef struct {
    double T_mean, t_prev, t_first, q_mean, t_last;
    int have_prev, n;
} Frame;
typedef struct {
    double P, T0, qa, qb, rms, sig_P, P_fit;
    int k0, n, snap, have_sub; double sub;
    double phi, phi_sig, phi_hw;
    int k[MAX_FRAMES], n_cons;
} FrameLock;
typedef struct {
    Frame frames[MAX_FRAMES]; int n_frames;
    FrameLock lock; int have_lock;
    double off, off_sig, P, P90, sig_T, v, rel_b, Pg, dtc, track;
    int resolved, have_Pg, have_track;
} FrameClock;
typedef struct { double t, p, w; } Pending;
typedef struct {
    double *t, *q, *p, *w; int n, cap;
    int dir; Pending pending[12]; int n_pending;
    int have_q_last, have_t_last; double q_last, t_last;
    int have_a, have_b, have_rms; double a, b, b_ls, rms;
    int n_good, n_fit; double t_fit, rel_b, span;
    int n_rej; int have_t_rej; double t_rej;
    double cal; int have_dt_cap; double dt_cap;
    FrameClock *clock; double t_clock;
    /* frame_clock_compute is a pure function of the observation state.  The
     * version lets feedback reuse it without changing the historical 4 ms
     * stale-cache rule used by the Python reference. */
    unsigned long state_version, clock_version;
    int clock_calibrated;
} RoundState;

static void round_init(RoundState *r) {
    memset(r, 0, sizeof *r); r->cal = 1.0; r->rel_b = 1.0;
    r->t_fit = -1.0; r->t_clock = -1.0;
}
static void round_free(RoundState *r) {
    free(r->t); free(r->q); free(r->p); free(r->w); free(r->clock);
    round_init(r);
}
static void round_reset(RoundState *r) {
    int have = r->have_dt_cap; double dtc = r->dt_cap;
    unsigned long version = r->state_version + 1;
    round_free(r);
    r->state_version = version;
    if (have) { r->have_dt_cap = 1; r->dt_cap = dtc; }
}
static int obs_reserve(RoundState *r, int need) {
    if (need <= r->cap) return 1;
    int cap = r->cap ? r->cap : 256; while (cap < need) cap *= 2;
    if (cap > MAX_OBS) cap = MAX_OBS;
    double *t = (double*)realloc(r->t, (size_t)cap*sizeof(double));
    double *q = (double*)realloc(r->q, (size_t)cap*sizeof(double));
    double *p = (double*)realloc(r->p, (size_t)cap*sizeof(double));
    double *w = (double*)realloc(r->w, (size_t)cap*sizeof(double));
    if (!t || !q || !p || !w) { free(t); free(q); free(p); free(w); return 0; }
    r->t=t; r->q=q; r->p=p; r->w=w; r->cap=cap; return 1;
}
static void branches(double p, double q_ref, double out[6]) {
    double s = dmin(dmax((p-LO_B)/SPAN, 0.0), 1.0);
    int m = (int)floor(q_ref/2.0);
    out[0]=2*m-2+s; out[1]=2*m-s; out[2]=2*m+s;
    out[3]=2*m+2-s; out[4]=2*m+2+s; out[5]=2*m+4-s;
}
static double pos_q(double q) { return LO_B + SPAN * tri(q); }
static double round_pos_at(RoundState *r, double T) { return pos_q(r->a + r->b*T); }
static void round_refit(RoundState *r);
static void round_push(RoundState *r, double t, double p, double q, double w, int refit);
static int round_push_nearest(RoundState *r, double t, double p, double w, int refit);

static void round_refit(RoundState *r) {
    int n = r->n; if (n < 3) return;
    r->n_fit = n; r->t_fit = r->t[n-1];
    int k0 = n > MAX_FIT ? n - MAX_FIT : 0, m = n - k0, i, it;
    double tm[MAX_FIT], qv[MAX_FIT], w0[MAX_FIT], w[MAX_FIT], rv[MAX_FIT], dev[MAX_FIT];
    unsigned char good[MAX_FIT];
    for (i = 0; i < m; i++) {
        tm[i] = r->t[k0+i] - r->t[n-1]; qv[i] = r->q[k0+i]; w0[i] = r->w[k0+i]; w[i] = w0[i];
    }
    double a = 0.0, b = 0.0, sw = 0.0, det = 0.0;
    for (it = 0; it < 3; it++) {
        double st=0, sq=0, stt=0, stq=0; sw=0;
        for (i = 0; i < m; i++) {
            sw += w[i]; st += w[i]*tm[i]; sq += w[i]*qv[i];
            stt += w[i]*tm[i]*tm[i]; stq += w[i]*tm[i]*qv[i];
        }
        det = sw*stt - st*st; if (det <= 1e-12) return;
        b = (sw*stq - st*sq)/det; a = (sq - b*st)/sw;
        for (i = 0; i < m; i++) rv[i] = qv[i] - (a + b*tm[i]);
        double med = median_double(rv, m);
        for (i = 0; i < m; i++) dev[i] = fabs(rv[i] - med);
        double s = 1.4826 * median_double(dev, m) + 0.0002;
        for (i = 0; i < m; i++) { good[i] = fabs(rv[i]) < 3.5*s; w[i] = w0[i] * good[i]; }
    }
    int ng = 0; double sumr = 0.0;
    for (i = 0; i < m; i++) if (good[i]) { ng++; sumr += rv[i]*rv[i]; }
    r->n_good = ng; r->have_rms = ng > 0; r->rms = ng ? sqrt(sumr/ng) : 0.0;
    if (n >= 20 && (!r->have_rms || r->rms > 0.06 || fabs(b) > 3.2/SPAN)) { round_reset(r); return; }
    r->b_ls = b; r->b = b * r->cal; r->have_b = 1;
    int rec = 0; for (i = 0; i < m; i++) if (tm[i] > -0.4 && good[i]) rec++;
    double av = 0.0, sw2 = 0.0;
    if (rec >= 8) {
        for (i = 0; i < m; i++) if (tm[i] > -0.4 && good[i]) {
            av += w[i] * (qv[i] - r->b*tm[i]); sw2 += w[i];
        }
    } else {
        for (i = 0; i < m; i++) {
            double ww = dmax(w[i], 1e-6); av += ww * (qv[i] - r->b*tm[i]); sw2 += ww;
        }
    }
    if (sw2 > 0) av /= sw2;
    r->a = av - r->b*r->t[n-1]; r->have_a = 1;
    r->rel_b = (r->have_rms ? r->rms : 0.01) * sqrt(sw/det) / dmax(fabs(r->b), 1e-6);
    /* Python fits only the last 500 observations; span is on that same window. */
    r->span = r->t[n-1] - r->t[k0];
}
static void round_push(RoundState *r, double t, double p, double q, double w, int refit) {
    if (r->n >= MAX_OBS || !obs_reserve(r, r->n+1)) return;
    r->t[r->n]=t; r->q[r->n]=q; r->p[r->n]=p; r->w[r->n]=w; r->n++;
    r->q_last=q; r->t_last=t; r->have_q_last=1; r->have_t_last=1;
    if (refit) {
        int n = r->n;
        if (n < 12 || (n-r->n_fit >= 2 && t-r->t_fit >= 0.003) || n-r->n_fit >= 6) round_refit(r);
    }
}
static int round_push_nearest(RoundState *r, double t, double p, double w, int refit) {
    if (!r->have_t_last || r->dir == 0) return 0;
    double dt = t-r->t_last, q_pred, gate;
    if (r->have_b && r->n_good >= 4) {
        q_pred = r->a + r->b*t;
        gate = dmax(0.03 + 4.0*(r->have_rms ? r->rms : 0.01), 0.09) + 0.4*dt;
    } else {
        q_pred = r->q_last + (r->dir > 0 ? 1.0 : -1.0)*0.9*dt;
        gate = 0.1 + 2.8*dt;
    }
    double bb[6]; branches(p, q_pred, bb);
    double q = bb[0], best = fabs(bb[0]-q_pred); int i;
    for (i = 1; i < 6; i++) if (fabs(bb[i]-q_pred) < best) { best=fabs(bb[i]-q_pred); q=bb[i]; }
    if (fabs(q-q_pred) > gate) {
        r->n_rej++; if (!r->have_t_rej) { r->have_t_rej=1; r->t_rej=t; }
        if (r->n_rej >= 4 && r->n < 12) round_reset(r);
        else if (r->n_rej >= 6 && t-r->t_rej > 0.15) round_reset(r);
        return 0;
    }
    r->n_rej=0; r->have_t_rej=0; round_push(r,t,p,q,w,refit); return 1;
}
static int round_add(RoundState *r, double t, double p, int valid) {
    /* dt_cap can change even for an invalid observation, so every add is a
     * new observation state; the cache must not outlive it. */
    r->state_version++;
    if (r->have_t_last && r->n > 0) {
        double d = t-r->t[r->n-1];
        r->dt_cap = !r->have_dt_cap ? d : 0.9*r->dt_cap + 0.1*d; r->have_dt_cap=1;
    }
    if (!valid || p < -0.05 || p > 1.05) return 0;
    double wgt = (p > 0.03 && p < 0.97) ? 1.0 : 0.12;
    if (r->dir == 0) {
        if (p > 0.03 && p < 0.97) {
            if (r->n_pending == 12) { memmove(r->pending, r->pending+1, 11*sizeof(Pending)); r->n_pending=11; }
            r->pending[r->n_pending].t=t; r->pending[r->n_pending].p=p;
            r->pending[r->n_pending].w=wgt; r->n_pending++;
        } else r->n_pending=0;
        if (r->n_pending >= 4) {
            double d = r->pending[r->n_pending-1].p-r->pending[0].p;
            if (fabs(d) >= 0.015) {
                double sgn = d > 0 ? 1.0 : -1.0, hi_ = sgn*r->pending[0].p;
                int ok=1, i; for (i=1; i<r->n_pending; i++) {
                    double x=sgn*r->pending[i].p;
                    if (x < hi_-0.006) { ok=0; break; } if (x>hi_) hi_=x;
                }
                if (ok) {
                    r->dir = d > 0 ? 1 : -1;
                    double t0=r->pending[0].t, p0=r->pending[0].p, w0=r->pending[0].w;
                    double s0=dmin(dmax((p0-LO_B)/SPAN,0.0),1.0);
                    round_push(r,t0,p0,r->dir>0?s0:2.0-s0,w0,0);
                    for (i=1; i<r->n_pending; i++)
                        round_push_nearest(r,r->pending[i].t,r->pending[i].p,r->pending[i].w,0);
                    r->n_pending=0; round_refit(r); return 1;
                }
                if (r->n_pending > 6) {
                    memmove(r->pending, r->pending+r->n_pending-6, 6*sizeof(Pending)); r->n_pending=6;
                }
            }
        }
        return 0;
    }
    return round_push_nearest(r,t,p,wgt,1);
}

/* ------------------------------- PLL and frame clock */
typedef struct { double lo, hi, sg; } Box;
static void softbox_ml(const Box *boxes, int nb, const double *grid, int ng,
                       double *xbest, double *hwidth, double *maxscore) {
    double *score = (double*)calloc((size_t)(ng > 0 ? ng : 1), sizeof(double));
    int i, j, imax=0; if (!score) { *xbest=0; *hwidth=0; *maxscore=0; return; }
    for (j = 0; j < nb; j++) for (i = 0; i < ng; i++) {
        double z1=(grid[i]-boxes[j].lo)/(boxes[j].sg*SQ2);
        double z2=(grid[i]-boxes[j].hi)/(boxes[j].sg*SQ2);
        score[i] += 0.5*(erf(z1)-erf(z2));
    }
    for (i=1; i<ng; i++) if (score[i]>score[imax]) imax=i;
    double m=ng?score[imax]:0; int lo=imax, hi=imax;
    while (lo>0 && score[lo-1]>=m-0.5) lo--;
    while (hi+1<ng && score[hi+1]>=m-0.5) hi++;
    *xbest=ng?0.5*(grid[lo]+grid[hi]):0; *hwidth=ng?0.5*(grid[hi]-grid[lo]):0; *maxscore=m;
    free(score);
}
static double *make_grid(double lo, double hi, double step, int *ng) {
    if (hi <= lo) { *ng=0; return NULL; }
    int n=(int)ceil((hi-lo)/step), i; if (n<0) n=0;
    double *g=(double*)malloc((size_t)(n>0?n:1)*sizeof(double)); if (!g) { *ng=0; return NULL; }
    for (i=0; i<n; i++) g[i]=lo+i*step;
    *ng=n; return g;
}
static int pll(const Frame *frames, const double *Tk, int nf, double P,
               double sig_T, double thr, int strict, FrameLock *out) {
    (void)thr;
    double ratio[MAX_FRAMES], kd[MAX_FRAMES]; int incr[MAX_FRAMES], bad[MAX_FRAMES], k[MAX_FRAMES];
    int i, j, nd=nf-1;
    for (i=0; i<nd; i++) {
        ratio[i]=(Tk[i+1]-Tk[i])/P; incr[i]=(int)nearbyint(ratio[i]);
        bad[i]=fabs(ratio[i]-incr[i])>0.2;
    }
    k[0]=0; for (i=1; i<nf; i++) k[i]=k[i-1]+incr[i-1];
    double nk[MAX_FRAMES]; for (i=0; i<nf; i++) nk[i]=frames[i].n;
    int nm=nf<20?nf:20; double n_per=0; for (i=nf-nm; i<nf; i++) n_per+=nk[i]; n_per/=nm;
    double tol=dmax(1.5*sig_T/sqrt(n_per),0.0004)+0.0003;
    if (tol>0.15*P) return 0;
    if (strict) tol*=0.75;
    static const int ns_strict[4]={12,20,30,45}, ns_normal[6]={6,9,14,20,30,45};
    int nNs=strict?4:6; FrameLock best; int have_best=0;
    for (int ni=0; ni<nNs; ni++) {
        int N=strict?ns_strict[ni]:ns_normal[ni]; if (N>nf) break;
        int start=nf-N; int kk[MAX_FRAMES]; double TT[MAX_FRAMES], ww[MAX_FRAMES], qq[MAX_FRAMES];
        for (i=0; i<N; i++) { kk[i]=k[start+i]-k[nf-1]; TT[i]=Tk[start+i]; ww[i]=nk[start+i]; qq[i]=frames[start+i].q_mean; }
        int stop=1; for (j=nf-N; j<nf-1; j++) if (bad[j]) { stop=0; break; } if (!stop) break;
        double sw=0,sk=0,sT=0,skk=0,skT=0;
        for (i=0; i<N; i++) { sw+=ww[i]; sk+=ww[i]*kk[i]; sT+=ww[i]*TT[i]; skk+=ww[i]*kk[i]*kk[i]; skT+=ww[i]*kk[i]*TT[i]; }
        double det=sw*skk-sk*sk; if (det<=0) continue;
        double Pf=(sw*skT-sk*sT)/det, T0=(sT-Pf*sk)/sw, r[MAX_FRAMES], rms=0;
        int close=0;
        for (i=0; i<N; i++) { r[i]=TT[i]-(T0+Pf*kk[i]); rms+=r[i]*r[i]; if (fabs(r[i])<2.5*tol) close++; }
        rms=sqrt(rms/N);
        if (fabs(Pf-P)>0.07*P || rms>tol || (double)close/N<0.85 || unique_int_count(kk,N)<4) break;
        double sq=0,skq=0; for (i=0; i<N; i++) { sq+=ww[i]*qq[i]; skq+=ww[i]*kk[i]*qq[i]; }
        double qb=(sw*skq-sk*sq)/det, qa=(sq-qb*sk)/sw;
        double sig_P=dmax(rms,0.0003)*sqrt(sw/det);
        memset(&best,0,sizeof best); best.P=Pf; best.P_fit=Pf; best.T0=T0; best.k0=k[nf-1];
        best.qa=qa; best.qb=qb; best.n=N; best.rms=rms; best.sig_P=sig_P; have_best=1;
    }
    if (!have_best) return 0;
    int n_cons=1; while (n_cons<nf && !bad[nf-1-n_cons] && n_cons<80) n_cons++;
    best.n_cons=n_cons; memcpy(best.k,k,sizeof k);
    double Pf=best.P; best.P_fit=Pf;
    for (i=0; i<3; i++) {
        double Pn=NOMINAL_P[i];
        if (fabs(Pf-Pn)<dmax(0.07*Pn,2.5*best.sig_P)) {
            int N=best.n,start=nf-N; double sw=0,s=0;
            for (j=0; j<N; j++) { int kk=k[start+j]-k[nf-1]; double ww=nk[start+j]; sw+=ww; s+=ww*(Tk[start+j]-Pn*kk); }
            best.P=Pn; best.T0=s/sw; best.snap=1; break;
        }
    }
    best.rms=dmax(best.rms,0.0003); *out=best; (void)kd; return 1;
}
static FrameClock *frame_clock_compute(RoundState *r, int depth) {
    if (!r->have_b || r->n_good<8) return NULL;
    int n=r->n, k0=n>MAX_FRAMES?n-MAX_FRAMES:0, m=n-k0, i, j;
    FrameClock *c=(FrameClock*)calloc(1,sizeof *c); if (!c) return NULL;
    double T[MAX_FRAMES], dT[MAX_FRAMES], pos_d[MAX_FRAMES], dt_c[MAX_FRAMES];
    unsigned char good[MAX_FRAMES]; int npd=0;
    double a=r->a,b=r->b,v=fabs(b)*SPAN,sig_T=0.0015/dmax(v,0.2);
    for (i=0; i<m; i++) { T[i]=(r->q[k0+i]-a)/b; good[i]=(r->p[k0+i]>0.04 && r->p[k0+i]<0.96); }
    double dtc;
    if (r->have_dt_cap && r->dt_cap!=0) dtc=r->dt_cap;
    else if (m>2) { double dif[MAX_FRAMES]; for(i=0;i<m-1;i++)dif[i]=r->t[k0+i+1]-r->t[k0+i]; dtc=median_double(dif,m-1); }
    else dtc=0.01;
    double thr=3.0*sig_T*SQ2;
    int nf=0, have_prev_T=0, have_prev_t=0; double prev_T=0,prev_t=0;
    for (i=0; i<m; i++) {
        double ti=r->t[k0+i];
        if (!good[i]) { have_prev_T=0; have_prev_t=1; prev_t=ti; continue; }
        if (have_prev_T && fabs(T[i]-prev_T)<thr && nf>0 && c->frames[nf-1].t_last==prev_t) {
            Frame *fr=&c->frames[nf-1]; fr->T_mean=(fr->T_mean*fr->n+T[i])/(fr->n+1);
            fr->q_mean=(fr->q_mean*fr->n+r->q[k0+i])/(fr->n+1); fr->n++; fr->t_last=ti; prev_T=fr->T_mean;
        } else {
            Frame *fr=&c->frames[nf++]; memset(fr,0,sizeof *fr); fr->T_mean=T[i]; fr->t_first=ti;
            fr->have_prev=have_prev_t; fr->t_prev=prev_t; fr->n=1; fr->q_mean=r->q[k0+i]; fr->t_last=ti; prev_T=T[i];
        }
        have_prev_T=1;
        prev_t=ti; have_prev_t=1;
    }
    if (nf<5) { free(c); return NULL; }
    for (i=0; i<nf-1; i++) dT[i]=c->frames[i+1].T_mean-c->frames[i].T_mean;
    for (i=0; i<nf-1; i++) if (dT[i]>0.5*thr) pos_d[npd++]=dT[i];
    if (npd<4) { free(c); return NULL; }
    double P0=percentile_double(pos_d,npd,20); int n_caps=0; for(i=0;i<nf;i++)n_caps+=c->frames[i].n;
    int resolved=(thr<0.5*P0) && (n_caps>=1.5*nf), have_track=0; double track=0;
    if (!resolved) {
        for (i=0; i<nf-1; i++) dt_c[i]=c->frames[i+1].t_first-c->frames[i].t_first;
        double x[24],y[24]; int nx=0;
        for (i=0; i<nf-1; i++) if (dt_c[i]<1.5*dtc && dT[i]>0.5*thr) {
            if (nx<24) { x[nx]=dt_c[i]; y[nx]=dT[i]; } else { memmove(x,x+1,23*sizeof(double)); memmove(y,y+1,23*sizeof(double)); x[23]=dt_c[i]; y[23]=dT[i]; }
            nx++;
        }
        int use=nx<24?nx:24;
        if (use>=8) { double vx=variance_double(x,use); if (vx>1e-9) {
            double xm=mean_double(x,use),ym=mean_double(y,use),s=0; for(i=0;i<use;i++)s+=(x[i]-xm)*(y[i]-ym);
            track=s/use/vx; have_track=1;
        } }
    }
    int have_alias=have_track && track>0.5; double alias_cap=have_alias?0.75*dtc:0;
    int have_Pg=0; double Pg=0;
    if (!resolved && nf-1>=8) {
        double tol_g=dmax(2.5*sig_T*SQ2,0.0006); int order[3]={2,1,0};
        for (j=0; j<3; j++) {
            double Pn=NOMINAL_P[order[j]]; if (tol_g>0.3*Pn || (have_alias && Pn>alias_cap)) continue;
            int start=(nf-1)>24?(nf-1)-24:0, cnt=0, ok=0;
            for (i=start; i<nf-1; i++) { double rr=dT[i]/Pn; if (fabs(rr-nearbyint(rr))<tol_g/Pn) ok++; cnt++; }
            if (cnt && (double)ok/cnt>=0.92) { Pg=Pn; have_Pg=1; break; }
        }
    }
    double cands[4]; int nc=0; if (resolved) cands[nc++]=P0;
    for (i=0; i<3; i++) cands[nc++]=NOMINAL_P[i];
    qsort(cands,(size_t)nc,sizeof(double),cmp_double_desc);
    FrameLock fits[4]; int nfits=0;
    /* Build Tk contiguously and run the candidate locks. */
    double Tk[MAX_FRAMES]; for(i=0;i<nf;i++)Tk[i]=c->frames[i].T_mean;
    nfits=0;
    for (i=0; i<nc; i++) {
        if (i>0 && cands[i]==cands[i-1]) continue;
        FrameLock lk; if (pll(c->frames,Tk,nf,cands[i],sig_T,thr,!resolved,&lk)) {
            fits[nfits++]=lk; if (resolved) break;
        }
    }
    if (nfits && have_alias) {
        int w=0; for(i=0;i<nfits;i++)if(fits[i].P<=alias_cap)fits[w++]=fits[i]; nfits=w;
    }
    int lock_idx=-1,fine_idx=-1; double sub=0; int have_sub=0;
    if (nfits) {
        if (resolved || nfits==1) lock_idx=0;
        else {
            fine_idx=nfits-1;
            for (i=0; i<nfits; i++) {
                int mult=(int)nearbyint(fits[i].P/fits[fine_idx].P), ok=(mult<=1);
                if (!ok) {
                    int start=nf-fits[fine_idx].n; ok=1;
                    for (j=0; j<fits[fine_idx].n-1; j++) {
                        int dk=fits[fine_idx].k[start+j+1]-fits[fine_idx].k[start+j];
                        if (dk%mult!=0) { ok=0; break; }
                    }
                }
                if (ok) { lock_idx=i; break; }
            }
            if (lock_idx>=0 && lock_idx!=fine_idx) { sub=fits[fine_idx].P; have_sub=1; }
        }
    }
    if (lock_idx>=0) {
        FrameLock *lk=&fits[lock_idx]; lk->have_sub=have_sub && sub<0.8*lk->P; lk->sub=sub;
        int cal_ok=resolved ? (lk->snap && lk->n>=9) :
            (lk->snap && lk->n>=12 && have_Pg && fabs(lk->P/Pg-nearbyint(lk->P/Pg))<0.05);
        if (cal_ok && depth==0) {
            double ratio=lk->P_fit/lk->P, lim=resolved?0.07:0.05;
            if (fabs(ratio-1.0)>dmax(0.002,3.0*lk->sig_P/lk->P) && 1-lim<ratio && ratio<1+lim) {
                /* A calibration changes the model and Python may calibrate
                 * again on a later call.  Do not treat that result as a pure
                 * reusable cache entry. */
                r->clock_calibrated=1;
                r->cal=dmin(1.1,dmax(0.9,r->cal*ratio)); r->b=r->b_ls*r->cal; r->have_b=1;
                int na=n>MAX_FIT?n-MAX_FIT:0, nm=n-na, rec=0;
                for(i=0;i<nm;i++)if(r->t[na+i]-r->t[n-1]>-0.4)rec++;
                if(rec>=8) { double av=0,sw=0; for(i=0;i<nm;i++)if(r->t[na+i]-r->t[n-1]>-0.4) { av+=r->w[na+i]*(r->q[na+i]-r->b*r->t[na+i]); sw+=r->w[na+i]; }
                    if(sw>0) av/=sw;
                    r->a=av; r->have_a=1; }
                free(c); return frame_clock_compute(r,depth+1);
            }
        }
        if (lk->have_sub==0) lk->sub=0;
        int kk_last=lk->k[nf-1], n_use=dmin(lk->n_cons,dmin(nf,60)), have_P_box=0; double P_box=0;
        if (!resolved) {
            if (!have_Pg) { have_P_box=1; P_box=lk->P; }
            else if (Pg<=1.05*lk->P && nf>=9) {
                int odd_any=0; for(i=nf-9;i<nf-1;i++) { double rr=(c->frames[i+1].T_mean-c->frames[i].T_mean)/lk->P;
                    double ri=nearbyint(rr); if(fabs(rr-ri)<0.2 && ((int)ri%2!=0))odd_any=1; }
                if(odd_any){have_P_box=1;P_box=lk->P;}
            }
        }
        Box boxes[MAX_FRAMES]; int nb=0;
        for(i=nf-n_use;i<nf;i++) {
            Frame *f=&c->frames[i]; if(!f->have_prev || f->t_first<=f->t_prev)continue;
            double d=(lk->k[i]-kk_last)*lk->P, sg=0.0003*sqrt(abs(lk->k[i]-kk_last))+0.0002;
            double flo=have_P_box?dmax(f->t_prev,f->t_first-P_box-0.001):f->t_prev;
            boxes[nb].lo=flo-d; boxes[nb].hi=f->t_first-d; boxes[nb].sg=sg; nb++;
        }
        if(nb>=3) {
            double lo_g=-1e300,hi_g=1e300; for(i=0;i<nb;i++){if(boxes[i].lo>lo_g)lo_g=boxes[i].lo;if(boxes[i].hi<hi_g)hi_g=boxes[i].hi;}
            /* The reference takes max(lower) and min(upper), not the reverse. */
            lo_g=-1e300;hi_g=1e300;for(i=0;i<nb;i++){if(boxes[i].lo>lo_g)lo_g=boxes[i].lo;if(boxes[i].hi<hi_g)hi_g=boxes[i].hi;}
            lo_g-=0.5*dtc+0.003; hi_g+=0.5*dtc+0.003; lo_g=dmin(lo_g,hi_g-0.002);
            int ng=0; double *grid=make_grid(lo_g,hi_g,0.0002,&ng),phi,phi_hw,score;
            if(ng>0)softbox_ml(boxes,nb,grid,ng,&phi,&phi_hw,&score);else{phi=0;phi_hw=0;score=0;}
            free(grid);
            if(score<0.5*nb){phi=0.5*(boxes[nb-1].lo+boxes[nb-1].hi);phi_hw=0.5*(boxes[nb-1].hi-boxes[nb-1].lo);}
            double sg[ MAX_FRAMES],lo_h=-1e300,hi_h=1e300;for(i=0;i<nb;i++){sg[i]=boxes[i].sg;if(boxes[i].lo>lo_h)lo_h=boxes[i].lo;if(boxes[i].hi<hi_h)hi_h=boxes[i].hi;}
            double sg_med=median_double(sg,nb),hw_u=dmax(phi_hw,0.5*(hi_h-lo_h));
            lk->phi=phi;lk->phi_sig=dmax(0.0004,sqrt((hw_u/1.73)*(hw_u/1.73)+sg_med*sg_med));lk->phi_hw=hw_u+1.5*sg_med;
        } else { lk->phi=c->frames[nf-1].t_first-0.5*dtc;lk->phi_sig=0.3*dtc;lk->phi_hw=0.5*dtc; }
    }
    Box boxes[MAX_FRAMES];int nb=0,n_use=lock_idx>=0?fits[lock_idx].n:24;
    if(n_use>nf)n_use=nf;
    for(i=nf-n_use;i<nf;i++) {
        Frame *f=&c->frames[i];if(!f->have_prev||f->t_first<=f->t_prev)continue;
        double sg=sig_T/sqrt(f->n)+0.0003;boxes[nb].lo=f->T_mean-f->t_first;boxes[nb].hi=f->T_mean-f->t_prev;boxes[nb].sg=sg;nb++;
    }
    double Pm=lock_idx>=0?fits[lock_idx].P:(resolved?P0:(have_Pg?Pg:dmin(dtc,0.0085))),off,off_sig;
    if(resolved&&nb>=4) {
        double lo_g=1e300,hi_g=-1e300;for(i=0;i<nb;i++){if(boxes[i].lo<lo_g)lo_g=boxes[i].lo;if(boxes[i].hi>hi_g)hi_g=boxes[i].hi;}
        lo_g=dmax(lo_g-0.002,-0.004);hi_g=dmin(hi_g+0.002,lo_g+0.08);int ng=0;double *grid=make_grid(lo_g,hi_g,0.0002,&ng),oh,sc;
        if(ng>0)softbox_ml(boxes,nb,grid,ng,&off,&oh,&sc);else{off=0;oh=0;sc=0;}free(grid);
        if(sc<0.5*nb){off=0.5*Pm;oh=0.29*Pm;}off_sig=dmax(0.0004,oh/1.6);
    } else if(nb>=4) {
        double lows[MAX_FRAMES];for(i=0;i<nb;i++)lows[i]=boxes[i].lo;
        double mx=percentile_double(lows,nb,90),spread=1.25*(mx-percentile_double(lows,nb,10));
        int have_Pk=lock_idx>=0||have_Pg;double Pk=lock_idx>=0?fits[lock_idx].P:Pg;
        if(have_Pk&&Pk>spread){off=mx+0.5*(Pk-spread);off_sig=dmax(sig_T,(Pk-spread)/3.5);}
        else{off=mx+0.5*sig_T;off_sig=dmax(0.001,sig_T);}
    } else {off=0.5*Pm;off_sig=0.29*Pm;}
    double P90;
    if(lock_idx>=0) P90=Pm;
    else if(npd>30) { double tail[30]; for(i=0;i<30;i++) tail[i]=pos_d[npd-30+i]; P90=percentile_double(tail,30,90); }
    else P90=percentile_double(pos_d,npd,90);
    double rel_b=r->rel_b*sqrt(dmax(1.0,(double)n_caps/nf));off_sig=hypot(off_sig,rel_b*0.25);
    c->n_frames=nf;c->off=off;c->off_sig=off_sig;c->P=Pm;c->P90=P90;c->sig_T=sig_T;c->v=v;c->rel_b=rel_b;
    c->Pg=Pg;c->have_Pg=have_Pg;c->dtc=dtc;c->track=track;c->have_track=have_track;c->resolved=resolved;
    if(lock_idx>=0){c->have_lock=1;c->lock=fits[lock_idx];}else c->have_lock=0;
    return c;
}
static FrameClock *round_frame_clock(RoundState *r, double now) {
    /* Keep the reference's 4 ms stale-cache behavior when new observations
     * arrive.  If the state is unchanged, however, recomputation at a later
     * timestamp has exactly the same result; reuse it and advance t_clock so
     * a later state change retains the same 4 ms semantics as Python. */
    if(r->clock && now-r->t_clock<0.004)return r->clock;
    if(r->clock && !r->clock_calibrated && r->clock_version==r->state_version) {
        r->t_clock=now;
        return r->clock;
    }
    r->t_clock=now;r->clock_calibrated=0;
    FrameClock *nc=frame_clock_compute(r,0);free(r->clock);r->clock=nc;
    if(nc)r->clock_version=r->state_version;
    return nc;
}

/* ------------------------------- agent planning */
typedef struct { double score,ts,pos0; int type,dj; } Plan;
typedef struct {
    LatencyEstimator lat; RoundState *rs; double zone_lo,zone_hi;
    Plan plan; int have_plan; int match,round_idx; double t0; int have_t0; double t_plan;
    double seen_P[MAX_SEEN_P]; int n_seen_P;
    int dbg_feedback_have; double dbg_feedback_lo, dbg_feedback_hi, dbg_feedback_sigma;
    /* Read-only planner diagnostics for the native X/Y protocol.  These fields
     * never participate in a decision and do not change the agent state. */
    int dbg_have_best, dbg_best_type; double dbg_best_score, dbg_best_ts;
    double dbg_need, dbg_t_rel; int dbg_fc, dbg_lock, dbg_nf;
    double dbg_P, dbg_sub, dbg_delta, dbg_s_time, dbg_phi, dbg_T0; int dbg_have_sub;
} Agent;
static void agent_init(Agent *g) {
    memset(g,0,sizeof *g);latency_init(&g->lat);g->zone_lo=0.4;g->zone_hi=0.6;
    g->match=-1;g->round_idx=-1;g->t_plan=-1.0;
}
static void agent_destroy(Agent *g) { if(g->rs){round_free(g->rs);free(g->rs);g->rs=NULL;} }
static void agent_start_match(Agent *g) { g->match++;g->round_idx=-1;g->n_seen_P=0; }
static void agent_start_round(Agent *g) {
#if FF_PERSIST_DTCAP
    int saved_have_dt=0;double saved_dt=0.0;
    if(g->rs && g->rs->have_dt_cap){saved_have_dt=1;saved_dt=g->rs->dt_cap;}
#endif
    g->round_idx++;if(g->rs){round_free(g->rs);free(g->rs);}g->rs=(RoundState*)calloc(1,sizeof(RoundState));
    if(g->rs) round_init(g->rs);
#if FF_PERSIST_DTCAP
    if(g->rs && saved_have_dt){g->rs->have_dt_cap=1;g->rs->dt_cap=saved_dt;}
#endif
    g->have_plan=0; g->have_t0=0; g->t_plan=-1.0;
}
static void agent_set_zone(Agent *g,double l,double h){g->zone_lo=dmin(l,h);g->zone_hi=dmax(l,h);}
static double agent_tau_ms(Agent *g){return 1000.0*g->lat.tau;}
static void seen_add(Agent *g,double P) {
    double key=nearbyint(P*10000.0)/10000.0;int i;for(i=0;i<g->n_seen_P;i++)if(g->seen_P[i]==key)return;
    if(g->n_seen_P<MAX_SEEN_P)g->seen_P[g->n_seen_P++]=key;
}
static double need_at(double t) { if(t<2.0)return FF_NEED_T2;if(t<4.0)return FF_NEED_T4;if(t<5.5)return FF_NEED_T55;if(t<6.3)return FF_NEED_T63;return 0.0; }
typedef struct { RoundState *rs; FrameLock *lk; int dj; double Tj,c,hw,sig_fit,v,rel_b,s_time; } GridContext;
static double pin_value(GridContext *x,double pos,int m) {
    double sp=sqrt(x->sig_fit*x->sig_fit+pow(0.0004*abs(x->dj+m),2)+pow(0.004+0.12*x->hw,2)+
                   pow(x->v*FF_FRAME_SIG,2)+
                   pow(x->v*(x->Tj-x->rs->t[x->rs->n-1])*x->rel_b,2));
    return Phi((x->hw-fabs(pos-x->c))/sp);
}
static double ph_grid(GridContext *x,double step,double dl,int use_frame_fit) {
    double total=0;int m;for(m=-3;m<3;m++) {
        double pm=Phi((m*step+dl)/x->s_time)-Phi(((m-1)*step+dl)/x->s_time);if(pm<1e-5)continue;
        double pos=use_frame_fit?pos_q(x->lk->qa+x->lk->qb*(x->dj+m)):round_pos_at(x->rs,x->Tj+m*step);
        total+=pm*pin_value(x,pos,m);
    }return total;
}
static int centre_crossings(Agent *g,double T0,double T1,double *out) {
    RoundState *r=g->rs;double c=0.5*(g->zone_lo+g->zone_hi),s=(c-LO_B)/SPAN;
    double q0=r->a+r->b*T0,q1=r->a+r->b*T1,qa=q0<q1?q0:q1,qb=q0<q1?q1:q0;
    int m=(int)floor(qa/2.0)-1,n=0;
    while(2*m<=qb+2 && n<MAX_CROSS-1) {
        double qc[2]={2*m+s,2*m+2-s};int j;for(j=0;j<2;j++)if(qa<=qc[j]&&qc[j]<=qb)out[n++]=(qc[j]-r->a)/r->b;m++;
    }
    qsort(out,(size_t)n,sizeof(double),cmp_double);return n;
}
static double agent_plan(Agent *g,double t) {
    RoundState *r=g->rs;double lo=g->zone_lo,hi=g->zone_hi,c=0.5*(lo+hi),hw=0.5*(hi-lo);
    double tau=g->lat.tau,s_tau=g->lat.sigma;FrameClock *fc=round_frame_clock(r,t);
    double v=fabs(r->b)*SPAN,t_rel=t-(g->have_t0?g->t0:t),H=t_rel<5.5?0.45:1.4,need=need_at(t_rel);
    if(r->span<0.6 && t_rel<5.0) need=dmax(need,FF_EARLY_NEED);
    g->dbg_have_best=0; g->dbg_best_score=0; g->dbg_best_ts=0; g->dbg_best_type=0;
    g->dbg_need=need; g->dbg_t_rel=t_rel; g->dbg_fc=fc!=NULL;
    g->dbg_lock=fc && fc->have_lock; g->dbg_nf=fc?fc->n_frames:0;
    if(!fc && t_rel<5.0) return -1;
    if(fc && fc->n_frames<12 && t_rel<5.0) return -1;
    double rel_b=fc?fc->rel_b:r->rel_b*2.0;
    if(fc&&!fc->resolved&&!fc->have_lock)rel_b=sqrt(rel_b*rel_b+pow(0.08/sqrt(dmax(r->n_good,4)),2));
    double sig_fit=dmax(r->rms*SPAN*sqrt(3.0/dmax(r->n_good,3)),0.0008);
    Plan best,best_probe;int have_best=0,have_probe=0;memset(&best,0,sizeof best);memset(&best_probe,0,sizeof best_probe);
    int use_lock=fc && fc->have_lock;
#if FF_REQUIRE_RESOLVED_LOCK
    use_lock=use_lock && fc->resolved;
#endif
#if FF_STRICT_NARROW
    if(fc && !fc->resolved && v>FF_NARROW_V && hw<FF_NARROW_HW) use_lock=0;
#endif
    if(use_lock) {
        FrameLock *lk=&fc->lock;double P=lk->P,phi=lk->phi,phi_sig=lk->phi_sig,T0=lk->T0;
        g->dbg_P=P; g->dbg_phi=phi; g->dbg_T0=T0; g->dbg_have_sub=lk->have_sub; g->dbg_sub=lk->sub;
        seen_add(g,P);double s_time=sqrt(s_tau*s_tau+phi_sig*phi_sig+pow(JIT_HALF/1.7,2)+lk->rms*lk->rms/dmax(lk->n,1));
        g->dbg_s_time=s_time; g->dbg_delta=0;
        int jmin=(int)ceil((t+tau-phi)/P+0.5);if(jmin<1)jmin=1;int jmax=(int)floor((t+H+tau-phi)/P);
        int have_sub=lk->have_sub;double sub=lk->sub;int probe=g->lat.sigma>0.0015&&!have_sub;
        if(have_sub) {
            double delta=dmin(dmax(3.0*s_time,0.0025),0.5*sub);int dj;
            g->dbg_delta=delta;
            for(dj=jmin;dj<=jmax;dj++) {
                double Tj=T0+dj*P,ts=phi+dj*P-delta-tau-EXEC_MEAN;if(ts<t+0.0005)continue;
                double ph=0,pos0=pos_q(lk->qa+lk->qb*dj);int i;
                for(i=-1;i<4;i++) {
                    double pr_t=i<0?1.0-Phi(delta/s_time):Phi((delta-i*sub)/s_time)-Phi((delta-(i+1)*sub)/s_time);
                    if(pr_t<1e-4) continue;
                    double pos=i==0?pos0:round_pos_at(r,Tj-i*sub);
                    double sp=sqrt(sig_fit*sig_fit+pow(0.004+0.12*hw,2)+pow(v*(Tj-r->t[r->n-1])*rel_b,2));
                    ph+=pr_t*Phi((hw-fabs(pos-c))/sp);
                }
                ph-=0.01*(Tj-t);if(!have_best||ph>best.score){best.score=ph;best.ts=ts;best.type=1;best.dj=dj;best.pos0=pos0;have_best=1;}
            }
            jmax=jmin-1;
        }
        int volatile_rate=g->n_seen_P>=2;double lead=P<0.025?0.5*P:dmin(0.5*P,dmax(4.0*s_time,0.005));int dj;
        g->dbg_delta=lead;
#if FF_LEAD_MODE == 1
        lead=0.5*P;
#elif FF_LEAD_MODE == 2
        if (P>=0.025) lead=0.5*P;
#elif FF_LEAD_MODE == 3
        lead=dmin(0.5*P,dmax(lead,0.008));
#elif FF_LEAD_MODE == 4
        lead=dmin(0.5*P,dmax(lead,0.006));
#elif FF_LEAD_MODE == 6
        lead=0.5*P;
#endif
        for(dj=jmin;dj<=jmax;dj++) {
            double Tj=T0+dj*P,hz=Tj-t,pos0=pos_q(lk->qa+lk->qb*dj);
            GridContext x={r,lk,dj,Tj,c,hw,sig_fit,v,rel_b,s_time};
#if FF_LEAD_MODE == 5 || FF_LEAD_MODE == 6
            int nld=1,li;
#else
            int nld=(P>=0.012&&s_time>0.2*P)?2:1,li;
#endif
            for(li=0;li<nld;li++) {
                double ld=li==0?lead:0.0,ts=phi+dj*P-ld-tau-EXEC_MEAN;if(ts<t+0.0005)continue;
                double ph1=ph_grid(&x,P,ld,1),ph;
                if(volatile_rate) {
                    double ps=dmin(0.4,hz/0.7),alt;
                    if(P>=0.025)alt=ph_grid(&x,0.5*P,ld,0);
                    else alt=0.5*ph_grid(&x,2*P,ld,0)+0.5*ph_grid(&x,2*P,ld+P,0);
                    ph=(1-ps)*ph1+ps*alt;
                }else ph=ph1;
                ph-=0.01*hz;if(!have_best||ph>best.score){best.score=ph;best.ts=ts;best.type=1;best.dj=dj;best.pos0=pos0;have_best=1;}
                if(ld==lead&&probe&&!volatile_rate) {
                    double php=ph_grid(&x,P,P,1)-0.01*hz;
                    if(!have_probe||php>best_probe.score){best_probe.score=php;best_probe.ts=ts-(P-lead);best_probe.type=2;best_probe.dj=dj;best_probe.pos0=pos0;have_probe=1;}
                }
            }
        }
        g->dbg_have_best=have_best; g->dbg_best_score=best.score; g->dbg_best_ts=best.ts; g->dbg_best_type=best.type;
        if(have_probe&&best_probe.score>=dmax(need,0.995)){g->plan=best_probe;g->have_plan=1;return best_probe.ts;}
        if(have_best&&best.score>=need){g->plan=best;g->have_plan=1;return best.ts;}
        if(have_best&&t_rel>=6.3){g->plan=best;g->have_plan=1;return best.ts;}
        return -1;
    }
    double P,off,off_sig,Pmax;
    if(fc) {
        P=fc->P;off=fc->off;off_sig=fc->off_sig;Pmax=dmax(fc->P90,P);
        if(!fc->resolved) {
            double P_eff=0;int have_eff=0,i;
            if(g->n_seen_P>=2){P_eff=g->seen_P[0];for(i=1;i<g->n_seen_P;i++)if(g->seen_P[i]>P_eff)P_eff=g->seen_P[i];have_eff=1;}
            else if(fc->have_Pg){P_eff=fc->Pg;have_eff=1;}else if(g->lat.have_P_h){P_eff=g->lat.P_h;have_eff=1;}
            if(have_eff){P=P_eff;Pmax=g->n_seen_P<2?dmin(Pmax,1.25*P_eff):dmax(Pmax,P_eff);}
        }
    }else{P=0.0085;off=0.5*P;off_sig=0.3*P;Pmax=0.012;}
    double mean_wait=0.5*P,Tn=t+tau+off+mean_wait+0.002,cross[MAX_CROSS];int nc=centre_crossings(g,Tn,Tn+H,cross),i;
    for(i=0;i<nc;i++) {
        double T_hit=cross[i],ts=T_hit-mean_wait-off-tau-EXEC_MEAN;if(ts<t+0.0005)continue;
        double horizon=T_hit-r->t[r->n-1],s_t=sqrt(s_tau*s_tau+off_sig*off_sig+pow(Pmax/sqrt(12.0),2)+pow(JIT_HALF/1.7,2));
        double sp=sqrt(sig_fit*sig_fit+pow(v*s_t,2)+pow(v*FF_FRAME_SIG,2)+pow(v*horizon*rel_b,2)+0.003*0.003);
        double ph=Phi(hw/sp)*2-1-0.01*horizon;if(!have_best||ph>best.score){best.score=ph;best.ts=ts;best.type=3;best.dj=-1;best.pos0=c;have_best=1;}
    }
    g->dbg_have_best=have_best; g->dbg_best_score=best.score; g->dbg_best_ts=best.ts; g->dbg_best_type=best.type;
    if(!have_best) return -1;
    if(best.score>=need || t_rel>=6.3) { g->plan=best; g->have_plan=1; return best.ts; }
    return -1;
}
static double agent_update(Agent *g,double t,double p,int valid) {
    if(!g->rs) return -1;
    if(!g->have_t0) { g->t0=t; g->have_t0=1; }
    RoundState *r=g->rs; round_add(r,t,p,valid);
    if(!r->have_b || r->n_good<8 || !r->have_rms) return -1;
    if(t-g->t_plan<0.004) return -1;
    g->t_plan=t;
    double t_rel=t-g->t0;if(r->span<FF_MIN_SPAN&&t_rel<5.0)return -1;if(r->rms>0.03)return -1;return agent_plan(g,t);
}
static void agent_feedback(Agent *g,double ts,double p_reg) {
    g->dbg_feedback_have=0;
    RoundState *r=g->rs;if(!r||!r->have_b)return;FrameClock *fc=round_frame_clock(r,ts+1.0);
    double v=fabs(r->b)*SPAN,off,off_sig,P,Pmax;
    if(fc){off=fc->off;off_sig=fc->off_sig;P=fc->P;Pmax=dmax(fc->P90,P);if(!fc->resolved&&!fc->have_lock)Pmax=dmin(Pmax,0.034);}
    else{off=0.004;off_sig=0.004;P=0.0085;Pmax=0.034;}
    int have_fast=0,have_pm=0;double fast_lo=0,fast_hi=0;OpenInterval pm;memset(&pm,0,sizeof pm);double extra=0,lo=0,hi=0,ambig_pad=0;
    if(fc&&fc->have_lock) {
        FrameLock *lk=&fc->lock;double Pf=lk->P,phi=lk->phi,f_lo=ts+g->lat.lo-0.004,f_hi=ts+g->lat.hi+0.004+Pf;
        double dj_exp=(0.5*(f_lo+f_hi)-phi)/Pf,q_ref=lk->qa+lk->qb*dj_exp,bb[6],cand[6];int i,nin=0,inside[6];
        branches(p_reg,q_ref,bb);for(i=0;i<6;i++)cand[i]=(bb[i]-lk->qa)/lk->qb;
        for(i=0;i<6;i++)if(f_lo-0.002<=phi+cand[i]*Pf&&phi+cand[i]*Pf<=f_hi+0.002)inside[nin++]=i;
        double dj;if(nin==1)dj=cand[inside[0]];else if(nin==0){dj=cand[0];for(i=1;i<6;i++)if(fabs(cand[i]-dj_exp)<fabs(dj-dj_exp))dj=cand[i];
            if(fabs(dj-dj_exp)*Pf>0.5*(f_hi-f_lo)+0.02)return;}
#if FF_AMBIG_FEEDBACK
        else {
            dj=cand[inside[0]];double fmin=phi+cand[inside[0]]*Pf,fmax=fmin;
            for(i=1;i<nin;i++){int k=inside[i];if(fabs(cand[k]-dj_exp)<fabs(dj-dj_exp))dj=cand[k];
                double f=phi+cand[k]*Pf;if(f<fmin)fmin=f;if(f>fmax)fmax=f;}
            ambig_pad=fmax-fmin;
        }
#else
        else return;
#endif
        double sig_dj=0.0015/dmax(fabs(lk->qb)*SPAN,1e-6),ftp;
        if(sig_dj<0.15&&fabs(dj-nearbyint(dj))<0.35&&!lk->have_sub){ftp=phi+nearbyint(dj)*Pf;extra=0.0005+lk->phi_hw+lk->rms;}
        else{ftp=phi+dj*Pf;extra=0.0012/dmax(v,0.3)+lk->phi_hw+lk->rms;}
        extra+=ambig_pad;
        lo=ftp-Pf-ts-JIT_HALF-extra;hi=ftp-ts+JIT_HALF+extra;
        if(lk->have_sub){have_fast=1;fast_lo=ftp-lk->sub-ts-JIT_HALF-extra;fast_hi=hi;}
    }else{
        double T_lo=ts+g->lat.lo-0.004+off,T_hi=ts+g->lat.hi+0.004+off+Pmax,T_exp=0.5*(T_lo+T_hi),q_ref=r->a+r->b*T_exp;
        double bb[6],cand[6];int i,nin=0,inside[6];branches(p_reg,q_ref,bb);for(i=0;i<6;i++)cand[i]=(bb[i]-r->a)/r->b;
        for(i=0;i<6;i++)if(T_lo-0.002<=cand[i]&&cand[i]<=T_hi+0.002)inside[nin++]=i;
        double T_reg;if(nin==1)T_reg=cand[inside[0]];else if(nin==0){T_reg=cand[0];for(i=1;i<6;i++)if(fabs(cand[i]-T_exp)<fabs(T_reg-T_exp))T_reg=cand[i];
            if(fabs(T_reg-T_exp)>0.5*(T_hi-T_lo)+0.02)return;}
#if FF_AMBIG_FEEDBACK
        else {
            T_reg=cand[inside[0]];double tmin=T_reg,tmax=T_reg;
            for(i=1;i<nin;i++){int k=inside[i];if(fabs(cand[k]-T_exp)<fabs(T_reg-T_exp))T_reg=cand[k];
                if(cand[k]<tmin)tmin=cand[k];if(cand[k]>tmax)tmax=cand[k];}
            ambig_pad=tmax-tmin;
        }
#else
        else return;
#endif
        double rel=fc?fc->rel_b:0.01,horizon=dmax(T_reg-(r->t[r->n-1]-0.2),0.05),base=0.0012/dmax(v,0.3)+off_sig+rel*horizon;
        double df=fc&&!fc->resolved?horizon/dmax(r->span,0.3):0;extra=base+Pmax*df+ambig_pad;
        lo=T_reg-Pmax-off-ts-JIT_HALF-extra;hi=T_reg-off-ts+JIT_HALF+extra;
        if(fc&&!fc->resolved){have_pm=1;pm.Pmax=Pmax;pm.lo0=T_reg-off-ts-JIT_HALF;pm.hi0=T_reg-off-ts+JIT_HALF;pm.base=base;pm.df=df;}
    }
    g->dbg_feedback_have=1;g->dbg_feedback_lo=lo;g->dbg_feedback_hi=hi;g->dbg_feedback_sigma=dmax(0.0008,0.5*extra);
    latency_add(&g->lat,lo,hi,dmax(0.0008,0.5*extra),have_fast,fast_lo,fast_hi,have_pm,pm);
}

#ifdef FF_TEST
static int run_agent(void) {
    Agent ag;agent_init(&ag);char line[256];
    while(fgets(line,sizeof line,stdin)) {
        if(line[0]=='M')agent_start_match(&ag);
        else if(line[0]=='R')agent_start_round(&ag);
        else if(line[0]=='Z'){double l,h;if(sscanf(line+1,"%lf %lf",&l,&h)==2)agent_set_zone(&ag,l,h);}
        else if(line[0]=='U') {
            double t,ts;char ps[64];if(sscanf(line+1,"%lf %63s",&t,ps)!=2)continue;
            if(strcmp(ps,"none")==0)ts=agent_update(&ag,t,0,0);else ts=agent_update(&ag,t,atof(ps),1);
            printf("%.17g\n",ts);fflush(stdout);
        } else if(line[0]=='F'){double ts,pr;if(sscanf(line+1,"%lf %lf",&ts,&pr)==2)agent_feedback(&ag,ts,pr);}
        else if(line[0]=='T'){printf("%.17g\n",agent_tau_ms(&ag));fflush(stdout);}
        else if(line[0]=='X'){
            printf("X %d %.17g %.17g %d %d %.17g %.17g %d %d\n",
                   ag.dbg_have_best,ag.dbg_best_score,ag.dbg_best_ts,ag.dbg_best_type,
                   ag.dbg_fc,ag.dbg_need,ag.dbg_t_rel,ag.dbg_lock,ag.dbg_nf);
            fflush(stdout);
        }
        else if(line[0]=='Y'){
            printf("Y %.17g %.17g %.17g %.17g %.17g %.17g %d\n",
                   ag.dbg_P,ag.dbg_sub,ag.dbg_delta,ag.dbg_s_time,ag.dbg_phi,ag.dbg_T0,ag.dbg_have_sub);
            fflush(stdout);
        }
        else if(line[0]=='D'){
            RoundState *r=ag.rs;
            printf("D");
            printf(" %.17g %.17g %.17g %.17g",ag.lat.tau,ag.lat.lo,ag.lat.hi,ag.lat.sigma);
            printf(" %d %d %d",ag.lat.n_ivals,ag.lat.n_cand,ag.dbg_feedback_have);
            printf(" %.17g %.17g %.17g",ag.dbg_feedback_lo,ag.dbg_feedback_hi,ag.dbg_feedback_sigma);
            printf(" %.17g %.17g %.17g",ag.lat.dbg_lo,ag.lat.dbg_hi,ag.lat.dbg_sigma);
            printf(" %d %d %d %d %d",ag.lat.dbg_consistent,ag.lat.dbg_relock,ag.have_plan,ag.plan.type,ag.plan.dj);
            printf(" %.17g %.17g",ag.plan.ts,ag.plan.score);
            printf(" %d %.17g %.17g %.17g %d\n",r?r->n:0,r?r->b:0.0,r?r->rms:0.0,r?r->span:0.0,r?r->n_good:0);
            fflush(stdout);
        }
        else if(line[0]=='Q')break;
    }
    agent_destroy(&ag);return 0;
}
int main(int argc,char **argv) {
    if(argc>1&&strcmp(argv[1],"agent")==0)return run_agent();
    fprintf(stderr,"usage: %s agent\n",argv[0]);return 1;
}
#endif

/* Opaque live-loop API.  Keep this outside FF_TEST: the Windows build links
 * this translation unit without its stdin/stdout test harness. */
V6Agent *v6_agent_create(void) {
    Agent *g=(Agent *)malloc(sizeof *g);if(!g)return NULL;agent_init(g);return (V6Agent *)g;
}
void v6_agent_destroy(V6Agent *p) {
    Agent *g=(Agent *)p;if(!g)return;agent_destroy(g);free(g);
}
void v6_agent_start_match(V6Agent *p) { if(p)agent_start_match((Agent *)p); }
void v6_agent_start_round(V6Agent *p) { if(p)agent_start_round((Agent *)p); }
void v6_agent_set_zone(V6Agent *p,double lo,double hi) { if(p)agent_set_zone((Agent *)p,lo,hi); }
double v6_agent_update(V6Agent *p,double t,double pos,int valid) {
    return p?agent_update((Agent *)p,t,pos,valid):-1.0;
}
void v6_agent_feedback(V6Agent *p,double ts,double p_reg) { if(p)agent_feedback((Agent *)p,ts,p_reg); }
double v6_agent_tau_ms(const V6Agent *p) { return p?agent_tau_ms((Agent *)p):-1.0; }
void v6_agent_set_tau(V6Agent *p,double tau_seconds) {
    Agent *g=(Agent *)p;if(!g)return;
    if(tau_seconds<TAU_LO) tau_seconds=TAU_LO;
    if(tau_seconds>TAU_HI) tau_seconds=TAU_HI;
    g->lat.tau=tau_seconds;g->lat.sigma=0.02;g->lat.lo=TAU_LO;g->lat.hi=TAU_HI;
}
