/* Standalone photometric calibration for the FishFight meter.
 * This is a C port of the bench's photocal.py inference path.  The weights
 * are embedded in photocal_weights_v6.h; no Python or external file is needed
 * by the delivered executable.
 */
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "photocal_weights_v6.h"

typedef struct {
    int dh;
    double dh_raw, gamma, beta, kR, kB, alpha;
} PCParams;

static int pc_cmp_float(const void *a, const void *b) {
    float x = *(const float *)a, y = *(const float *)b;
    return x < y ? -1 : x > y ? 1 : 0;
}
static float pc_percentile(const float *v, int n, float q) {
    if (n <= 0) return 0.0f;
    float *a = (float *)malloc((size_t)n * sizeof(float));
    if (!a) return 0.0f;
    memcpy(a, v, (size_t)n * sizeof(float));
    qsort(a, (size_t)n, sizeof(float), pc_cmp_float);
    float x = (n - 1) * q / 100.0f;
    int i = (int)floorf(x), j = (int)ceilf(x);
    if (i >= n) i = n - 1; if (j >= n) j = n - 1;
    float out = a[i] + (a[j] - a[i]) * (x - i);
    free(a); return out;
}
static float pc_median(const float *v, int n) { return pc_percentile(v, n, 50.0f); }

/* OpenCV's 8-bit BGR->HSV conversion is integer arithmetic, not a rounded
 * floating-point HSV conversion.  In particular, the mask thresholds depend
 * on hues exactly at 90/160 and saturations exactly at 66.3.  Keep the same
 * 12-bit reciprocal tables and rounding as cv2.cvtColor(..., COLOR_BGR2HSV). */
static int pc_hsv8_sdiv[256], pc_hsv8_hdiv[256];
static int pc_hsv8_ready = 0;
static void pc_init_hsv8(void) {
    if (pc_hsv8_ready) return;
    pc_hsv8_sdiv[0] = pc_hsv8_hdiv[0] = 0;
    for (int i = 1; i < 256; i++) {
        pc_hsv8_sdiv[i] = (int)floor((255.0 * 4096.0) / i + 0.5);
        pc_hsv8_hdiv[i] = (int)floor((180.0 * 4096.0) / (6.0 * i) + 0.5);
    }
    pc_hsv8_ready = 1;
}
static void pc_rgb_hsv8(int b, int g, int r, int *h, int *s, int *v) {
    pc_init_hsv8();
    int mx = b > g ? b : g; if (r > mx) mx = r;
    int mn = b < g ? b : g; if (r < mn) mn = r;
    int diff = mx - mn;
    int vr = mx == r ? -1 : 0, vg = mx == g ? -1 : 0;
    int hh = (vr & (g - b)) + (~vr & ((vg & (b - r + 2 * diff)) +
                                      (~vg & (r - g + 4 * diff))));
    hh = (hh * pc_hsv8_hdiv[diff] + 2048) >> 12;
    if (hh < 0) hh += 180;
    *h = hh;
    *s = (diff * pc_hsv8_sdiv[mx] + 2048) >> 12;
    *v = mx;
}

static void pc_rgb_hsv(float b, float g, float r, float *h, float *s, float *v) {
    float mx = fmaxf(r, fmaxf(g, b)), mn = fminf(r, fminf(g, b));
    float d = fmaxf(mx - mn, 1e-6f);
    float hh;
    if (mx == r) hh = 30.0f * (g - b) / d;
    else if (mx == g) hh = 60.0f + 30.0f * (b - r) / d;
    else hh = 120.0f + 30.0f * (r - g) / d;
    hh = fmodf(hh, 180.0f); if (hh < 0) hh += 180.0f;
    *h = hh; *s = mx>1e-6f ? d/mx : 0.0f; *v = mx;
}
static void pc_hue_sat(const float *bgr, int n, float *h, float *s) {
    for (int i = 0; i < n; i++) {
        float v; pc_rgb_hsv(bgr[3*i], bgr[3*i+1], bgr[3*i+2], &h[i], &s[i], &v);
    }
}

/* OpenCV's 8-bit HSV conversion is used by the reference unrotate step. */
static void pc_bgr_to_hsv8(const float *bgr, int n, int *h, int *s, int *v) {
    for (int i = 0; i < n; i++) {
        /* np.clip(...).astype(np.uint8) truncates toward zero. */
        int b = (int)fminf(255.0f, fmaxf(0.0f, bgr[3*i]));
        int g = (int)fminf(255.0f, fmaxf(0.0f, bgr[3*i+1]));
        int r = (int)fminf(255.0f, fmaxf(0.0f, bgr[3*i+2]));
        pc_rgb_hsv8(b, g, r, &h[i], &s[i], &v[i]);
    }
}
static void pc_hsv_to_bgr8(const int *h, const int *s, const int *v, int n, float *bgr) {
    for (int i = 0; i < n; i++) {
        float hh = (float)h[i] * 2.0f;
        float ss = (float)s[i] / 255.0f, vv = (float)v[i] / 255.0f;
        int region = (int)floorf(hh / 60.0f); if (region > 5) region = 5;
        float f = hh / 60.0f - region;
        float p = vv * (1.0f - ss), q = vv * (1.0f - ss * f);
        float t = vv * (1.0f - ss * (1.0f - f));
        float r = 0, g = 0, b = 0;
        switch (region) {
            case 0: r=vv; g=t; b=p; break; case 1: r=q; g=vv; b=p; break;
            case 2: r=p; g=vv; b=t; break; case 3: r=p; g=q; b=vv; break;
            case 4: r=t; g=p; b=vv; break; default: r=vv; g=p; b=q; break;
        }
        bgr[3*i] = fminf(255.0f, fmaxf(0.0f, lroundf(b * 255.0f)));
        bgr[3*i+1] = fminf(255.0f, fmaxf(0.0f, lroundf(g * 255.0f)));
        bgr[3*i+2] = fminf(255.0f, fmaxf(0.0f, lroundf(r * 255.0f)));
    }
}
static void pc_unrotate(const float *src, int n, int dh, float *dst) {
    if (!dh) { memcpy(dst, src, (size_t)n * 3 * sizeof(float)); return; }
    int *h = (int *)malloc((size_t)n * sizeof(int));
    int *s = (int *)malloc((size_t)n * sizeof(int));
    int *v = (int *)malloc((size_t)n * sizeof(int));
    if (!h || !s || !v) { free(h); free(s); free(v); memcpy(dst, src, (size_t)n * 3 * sizeof(float)); return; }
    pc_bgr_to_hsv8(src, n, h, s, v);
    for (int i = 0; i < n; i++) { h[i] = (h[i] - dh) % 180; if (h[i] < 0) h[i] += 180; }
    pc_hsv_to_bgr8(h, s, v, n, dst);
    free(h); free(s); free(v);
}

/* Fill a 48-bin profile exactly as photocal._resample, including nearest
 * valid-bin filling for bins hidden by the needle. */
static void pc_resample(const float *vals, int n, int nv, const unsigned char *valid,
                        float *out, int nt) {
    int *idx = (int *)malloc((size_t)n * sizeof(int));
    int *count = (int *)calloc((size_t)nt, sizeof(int));
    if (!idx || !count) { free(idx); free(count); return; }
    for (int i = 0; i < n; i++) {
        int k = (int)floor((((double)i + 0.5) / n) * nt);
        if (k < 0) k = 0; if (k >= nt) k = nt - 1; idx[i] = k;
    }
    for (int b = 0; b < nt; b++) for (int c = 0; c < nv; c++) {
        double sum = 0; int cnt = 0;
        for (int i = 0; i < n; i++) if (idx[i] == b && valid[i]) { sum += vals[nv*i+c]; cnt++; }
        out[b*nv+c] = cnt ? (float)(sum / cnt) : NAN;
        if (cnt) count[b] = cnt;
    }
    for (int c = 0; c < nv; c++) {
        int any = 0; for (int b = 0; b < nt; b++) if (!isnan(out[b*nv+c])) { any=1; break; }
        if (!any) { for (int b = 0; b < nt; b++) out[b*nv+c] = 0; continue; }
        for (int b = 0; b < nt; b++) if (isnan(out[b*nv+c])) {
            int best = -1, bd = 0x7fffffff;
            /* Python computes nearest-neighbour fill from the original
             * valid bins, not from bins filled earlier in this loop. */
            for (int q = 0; q < nt; q++) if (count[q] > 0) {
                int d = abs(b-q); if (d < bd) { bd=d; best=q; }
            }
            out[b*nv+c] = out[best*nv+c];
        }
    }
    free(idx); free(count);
}

static void pc_features(const float *med, const float *p80, const float *p20, int n,
                        int nb_a, int nb_b, const float *outline, float *feat) {
    float *vals = (float *)malloc((size_t)n * 11 * sizeof(float));
    float *prof = (float *)malloc((size_t)48 * 11 * sizeof(float));
    unsigned char *valid = (unsigned char *)malloc((size_t)n);
    float *h = (float *)malloc((size_t)n * sizeof(float));
    float *s = (float *)malloc((size_t)n * sizeof(float));
    if (!vals || !prof || !valid || !h || !s) goto done;
    for (int i = 0; i < n; i++) {
        valid[i] = 1;
        if (nb_a >= 0 && i >= nb_a-1 && i <= nb_b+1) valid[i] = 0;
        pc_rgb_hsv(med[3*i], med[3*i+1], med[3*i+2], &h[i], &s[i], &(float){0});
        float hs = fmodf(h[i] + 90.0f, 180.0f); if (hs < 0) hs += 180.0f; hs -= 90.0f;
        vals[11*i+0]=med[3*i]; vals[11*i+1]=med[3*i+1]; vals[11*i+2]=med[3*i+2];
        vals[11*i+3]=p80[3*i]; vals[11*i+4]=p80[3*i+1]; vals[11*i+5]=p80[3*i+2];
        vals[11*i+6]=p20[3*i]; vals[11*i+7]=p20[3*i+1]; vals[11*i+8]=p20[3*i+2];
        vals[11*i+9]=hs; vals[11*i+10]=s[i]*255.0f;
    }
    pc_resample(vals, n, 11, valid, prof, 48);
    for (int i = 0; i < 48*11; i++) feat[i] = prof[i] / 255.0f;
    float *vok = (float *)malloc((size_t)n * sizeof(float)); int nvok=0;
    float *p80max = (float *)malloc((size_t)n * sizeof(float));
    float *p20min = (float *)malloc((size_t)n * sizeof(float)); int np80=0, np20=0;
    if (!vok || !p80max || !p20min) { free(vok); free(p80max); free(p20min); goto done; }
    for (int i=0; i<n; i++) if (valid[i]) {
        float v=fmaxf(med[3*i+2],fmaxf(med[3*i+1],med[3*i])); vok[nvok++]=v;
        p80max[np80++]=fmaxf(p80[3*i+2],fmaxf(p80[3*i+1],p80[3*i]));
        p20min[np20++]=fminf(p20[3*i+2],fminf(p20[3*i+1],p20[3*i]));
    }
    if (!nvok) { for (int i=0;i<n;i++) vok[nvok++]=fmaxf(med[3*i+2],fmaxf(med[3*i+1],med[3*i])); }
    int pos=48*11;
    feat[pos++]=(float)n/1000.0f;
    feat[pos++]=pc_percentile(vok,nvok,5)/255.0f;
    feat[pos++]=pc_percentile(vok,nvok,50)/255.0f;
    feat[pos++]=pc_percentile(vok,nvok,95)/255.0f;
    int clip=0; for(int i=0;i<np80;i++) if(p80max[i]>=250)clip++;
    feat[pos++]=np80?(float)clip/np80:0;
    clip=0; for(int i=0;i<np20;i++) if(p20min[i]<=2)clip++;
    feat[pos++]=np20?(float)clip/np20:0;
    for(int c=0;c<3;c++) feat[pos++]=outline ? outline[c]/255.0f : 0.0f;
    if (nb_a >= 0 && nb_b >= nb_a) {
        float *nb=(float *)malloc((size_t)(nb_b-nb_a+1)*3*sizeof(float));
        if (nb) {
            for(int i=nb_a;i<=nb_b;i++) for(int c=0;c<3;c++) nb[3*(i-nb_a)+c]=med[3*i+c];
            for(int c=0;c<3;c++) { float *col=(float *)malloc((size_t)(nb_b-nb_a+1)*sizeof(float)); if(col){for(int i=0;i<nb_b-nb_a+1;i++)col[i]=nb[3*i+c];feat[pos++]=pc_median(col,nb_b-nb_a+1)/255.0f;free(col);}else feat[pos++]=0; }
            free(nb);
        } else for(int c=0;c<3;c++) feat[pos++]=0;
        feat[pos++]=1.0f;
    } else { for(int c=0;c<4;c++) feat[pos++]=0; }
    free(vok); free(p80max); free(p20min);
done:
    free(vals); free(prof); free(valid); free(h); free(s);
}

static PCParams pc_predict(const float *feat) {
    PCParams p; memset(&p,0,sizeof p);
    float x[PC_NFEAT], y[PC_HIDDEN], z[PC_HIDDEN];
    for(int i=0;i<PC_NFEAT;i++) x[i]=(feat[i]-pc_mu[i])/pc_sd[i];
    for(int j=0;j<PC_HIDDEN;j++) { double a=pc_b0[j]; for(int i=0;i<PC_NFEAT;i++) a+=(double)x[i]*pc_W0[i*PC_HIDDEN+j]; y[j]=a>0?(float)a:0; }
    for(int j=0;j<PC_HIDDEN;j++) { double a=pc_b1[j]; for(int i=0;i<PC_HIDDEN;i++) a+=(double)y[i]*pc_W1[i*PC_HIDDEN+j]; z[j]=a>0?(float)a:0; }
    float out[6]; for(int j=0;j<6;j++){double a=pc_b2[j];for(int i=0;i<PC_HIDDEN;i++)a+=(double)z[i]*pc_W2[i*6+j];out[j]=(float)(a*pc_ysd[j]+pc_ymu[j]);}
    p.dh=(int)lroundf(out[0]); if(p.dh < -7)p.dh=-7;if(p.dh>7)p.dh=7;
    p.dh_raw=out[0]; p.gamma=exp(out[1]); if(p.gamma<0.45)p.gamma=0.45;if(p.gamma>2.2)p.gamma=2.2;
    p.beta=out[2]*255.0; if(p.beta < -200)p.beta=-200;if(p.beta>200)p.beta=200;
    p.kR=exp(out[3]);if(p.kR<0.62)p.kR=0.62;if(p.kR>1.6)p.kR=1.6;
    p.kB=exp(out[4]);if(p.kB<0.62)p.kB=0.62;if(p.kB>1.6)p.kB=1.6;
    p.alpha=exp(out[5])*255.0;if(p.alpha<40)p.alpha=40;if(p.alpha>700)p.alpha=700;
    return p;
}

static void pc_invert(const float *med, const float *p80, const float *p20, int n,
                      PCParams p, int za, int zb, float *can, unsigned char *hi, unsigned char *lo) {
    float *f=(float *)malloc((size_t)n*3*sizeof(float));
    float *f80=(float *)malloc((size_t)n*3*sizeof(float));
    float *f20=(float *)malloc((size_t)n*3*sizeof(float));
    if(!f||!f80||!f20)goto done;
    pc_unrotate(med,n,p.dh,f);pc_unrotate(p80,n,p.dh,f80);pc_unrotate(p20,n,p.dh,f20);
    double gains[3]={p.kB,1.0,p.kR};
    for(int i=0;i<n;i++)for(int c=0;c<3;c++) {
        int k=3*i+c;hi[k]=(f80[k]>=250||f[k]>=248);lo[k]=(f20[k]<=3||f[k]<=1);
    }
    double alpha=0;
    if(za>=0&&zb>=za) {
        float *gz=(float *)malloc((size_t)(zb-za+1)*sizeof(float));
        float *fv=(float *)malloc((size_t)(zb-za+1)*sizeof(float));
        unsigned char *ok=(unsigned char *)malloc((size_t)(zb-za+1));
        if(gz&&fv&&ok) {
            int m=zb-za+1,ng=0;float *gvals=(float *)malloc((size_t)m*sizeof(float));
            for(int i=za;i<=zb;i++){float x=fmaxf(0.0f,f[3*i+1]/gains[1]-(float)p.beta);gz[i-za]=x;fv[i-za]=f[3*i+1];}
            float p90=pc_percentile(fv,m,90);
            for(int i=0;i<m;i++){ok[i]=(!hi[3*(za+i)+1]&&fv[i]>=0.6f*p90);if(ok[i])gvals[ng++]=gz[i];}
            if(ng>=(m*3+9)/10&&ng>=3){float med=pc_median(gvals,ng);alpha=med/pow(249.0/255.0,p.gamma);}
            free(gvals);
        }
        free(gz);free(fv);free(ok);
    }
    if(alpha<=1e-3)alpha=p.alpha;
    for(int i=0;i<n;i++)for(int c=0;c<3;c++) {
        int k=3*i+c;double x=fmaxf(0.0f,f[k]/gains[c]-(float)p.beta);
        double u=pow(fmin(4.0,x/alpha),1.0/p.gamma)*255.0;
        if(c==1&&hi[k])u=249.0;if(c==2&&hi[k])u=255.0;if(c==0&&lo[k])u=fmin(10.0,u);
        can[k]=(float)u;
    }
done: free(f);free(f80);free(f20);
}
