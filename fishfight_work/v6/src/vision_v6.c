/* Native screen-vision for the FishFight meter.
 * C port of the recovered Python detector's structural analysis and
 * photometric calibration.  Input is BGRA, matching the Win32 GDI path.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>
#include "photocal_v6.c"
#include "v6_api.h"

typedef struct {
    const unsigned char *p; int w, h;
    unsigned char *mask; float *hs, *ss, *vs;
} V6Image;
typedef struct {
    int found, needle_at_end;
    float x0, x1, y0, y1, needle_y, zone_top, zone_bot;
    float needle_pos, zone_lo, zone_hi, conf, score;
} V6Result;
typedef struct { int a, b; } V6Run;

static float v6_max3(float a,float b,float c){return fmaxf(a,fmaxf(b,c));}
static float v6_min3(float a,float b,float c){return fminf(a,fminf(b,c));}
static float v6_pct(const float *v,int n,float q){
    if(n<=0)return 0;float *a=(float *)malloc((size_t)n*sizeof(float));if(!a)return 0;
    memcpy(a,v,(size_t)n*sizeof(float));qsort(a,(size_t)n,sizeof(float),pc_cmp_float);
    float x=(n-1)*q/100.0f;int i=(int)floorf(x),j=(int)ceilf(x);if(i>=n)i=n-1;if(j>=n)j=n-1;
    float o=a[i]+(a[j]-a[i])*(x-i);free(a);return o;
}
static float v6_med(const float *v,int n){return v6_pct(v,n,50);}
static float v6_range_pct(const float *v,int a,int b,float q){
    if(a>b)return -INFINITY;float *tmp=(float *)malloc((size_t)(b-a+1)*sizeof(float));if(!tmp)return -INFINITY;
    for(int i=a;i<=b;i++)tmp[i-a]=v[i];float out=v6_pct(tmp,b-a+1,q);free(tmp);return out;
}
static int v6_can_bridge(const float *V,const unsigned char *darkrow,int H,int ga,int gb,int Lcur,int y0,int y1,float blk){
    int th=gb-ga+1,Lref=Lcur>y1-y0?Lcur:y1-y0;
    if((float)th>fmaxf(3.0f,0.08f*Lref+2.0f))return 0;
    int k=(int)fmaxf(3.0f,(float)(int)(0.08f*Lref)+2.0f);
    int have_a=ga>0,have_b=gb+1<H;float va=have_a?v6_range_pct(V,fmax(0,ga-k),ga-1,90)-blk:-INFINITY;
    float vb=have_b?v6_range_pct(V,gb+1,fmin(H-1,gb+k),90)-blk:-INFINITY;
#ifdef V6_DEBUG
    int dark_dbg=0;for(int i=ga;i<=gb;i++)dark_dbg+=darkrow[i];
    fprintf(stderr,"BRIDGE ga=%d gb=%d th=%d Lref=%d k=%d va=%g vb=%g dark=%g\\n",ga,gb,th,Lref,k,va,vb,(float)dark_dbg/th);
#endif
    if(have_a&&have_b&&fminf(va,vb)<0.5f*fmaxf(va,vb))return 0;
    if((float)th<=fmaxf(2.0f,0.02f*Lref))return 1;
    int dark=0;for(int i=ga;i<=gb;i++)dark+=darkrow[i];return (float)dark/th>=0.6f;
}
static int v6_runs(const unsigned char *m,int n,V6Run *out,int cap){
    int nr=0,i=0;while(i<n&&nr<cap){if(!m[i]){i++;continue;}int a=i;while(i<n&&m[i])i++;out[nr].a=a;out[nr].b=i-1;nr++;}return nr;
}
static void v6_rgb_hsv8(unsigned char b,unsigned char g,unsigned char r,float *h,float *s,float *v){
    int hh,ss,vv;pc_rgb_hsv8((int)b,(int)g,(int)r,&hh,&ss,&vv);
    *h=(float)hh;*s=(float)ss;*v=(float)vv;
}
static void v6_prepare(V6Image *im,const unsigned char *p,int w,int h){
    memset(im,0,sizeof *im);im->p=p;im->w=w;im->h=h;size_t np=(size_t)w*h;
    im->mask=(unsigned char *)calloc(np,1);im->hs=(float *)malloc(np*sizeof(float));
    im->ss=(float *)malloc(np*sizeof(float));im->vs=(float *)malloc(np*sizeof(float));
    if(!im->mask||!im->hs||!im->ss||!im->vs)return;
    float *sample=(float *)malloc((size_t)((h+3)/4)*((w+3)/4)*sizeof(float));int ns=0;
    for(int y=0;y<h;y++)for(int x=0;x<w;x++){
        size_t k=(size_t)y*w+x;const unsigned char *q=p+4*k;float hh,ss,vv;
        v6_rgb_hsv8(q[0],q[1],q[2],&hh,&ss,&vv);im->hs[k]=hh;im->ss[k]=ss;im->vs[k]=vv;
        if((y&3)==0&&(x&3)==0&&sample)sample[ns++]=vv;
    }
    float vhi=sample&&ns?v6_pct(sample,ns,97):255;free(sample);
#ifdef V6_DEBUG
    fprintf(stderr,"PREPARE w=%d h=%d ns=%d vhi=%g\\n",w,h,ns,vhi);
#endif
    unsigned char *dark=(unsigned char *)calloc(np,1),*nb=(unsigned char *)calloc(np,1);
    if(dark&&nb)for(size_t k=0;k<np;k++)dark[k]=im->vs[k]<fmaxf(40.0f,0.35f*vhi);
    if(dark&&nb)for(int y=0;y<h;y++)for(int x=0;x<w;x++){
        int c=0;for(int dy=-1;dy<=1;dy++)for(int dx=-1;dx<=1;dx++){int yy=y+dy,xx=x+dx;if(yy>=0&&yy<h&&xx>=0&&xx<w)c+=dark[(size_t)yy*w+xx];}
        nb[(size_t)y*w+x]=(unsigned char)(dark[(size_t)y*w+x]&&(c>=2));
    }
    if(im->mask&&dark&&nb)for(size_t k=0;k<np;k++){
        int dil=0;if(nb[k])dil=1;else{int x=(int)(k%(size_t)w),y=(int)(k/(size_t)w);for(int dy=-1;dy<=1&&!dil;dy++)for(int dx=-1;dx<=1;dx++){int yy=y+dy,xx=x+dx;if(yy>=0&&yy<h&&xx>=0&&xx<w&&nb[(size_t)yy*w+xx]){dil=1;break;}}}
        im->mask[k]=(im->hs[k]<=90||im->hs[k]>=160)&&im->ss[k]>=66.3f&&im->vs[k]>=35.7f&&!dil;
    }
#ifdef V6_DEBUG
    int dc=0,nc=0,mc=0;for(size_t k=0;k<np;k++){dc+=dark[k]!=0;nc+=nb[k]!=0;mc+=im->mask[k]!=0;}fprintf(stderr,"PREPARE dark=%d nb=%d mask=%d\\n",dc,nc,mc);
#endif
    free(dark);free(nb);
}
static void v6_free(V6Image *im){free(im->mask);free(im->hs);free(im->ss);free(im->vs);memset(im,0,sizeof *im);}
static inline float v6pix(const V6Image *im,int x,int y,int c){return im->p[4*((size_t)y*im->w+x)+c];}

/* Connected components of the colour mask, with the same elongated-box
 * filters as the reference. */
typedef struct {int x0,x1,y0,y1,area;} V6Box;
static int v6_cmp_box(const void *aa,const void *bb){const V6Box*a=aa,*b=bb;if(a->x0!=b->x0)return a->x0-b->x0;return a->y0-b->y0;}
static int v6_cmp_box_height(const void *aa,const void *bb){const V6Box*a=aa,*b=bb;int ha=a->y1-a->y0,hb=b->y1-b->y0;return hb-ha;}
static V6Box *v6_components(const V6Image *im,int min_h,int *nout){
    int w=im->w,h=im->h,n=w*h;int *lab=(int *)malloc((size_t)n*sizeof(int));int *stack=(int *)malloc((size_t)n*sizeof(int));
    V6Box *comps=NULL;int nc=0,cap=0;if(!lab||!stack)goto done;
    for(int i=0;i<n;i++)lab[i]=-1;
    for(int y=0;y<h;y++)for(int x=0;x<w;x++){
        int start=y*w+x;if(!im->mask[start]||lab[start]>=0)continue;
        int sp=0,label=nc;stack[sp++]=start;lab[start]=label;int x0=x,x1=x,y0=y,y1=y,area=0;
        while(sp){int k=stack[--sp],xx=k%w,yy=k/w;area++;if(xx<x0)x0=xx;if(xx>x1)x1=xx;if(yy<y0)y0=yy;if(yy>y1)y1=yy;
            for(int dy=-1;dy<=1;dy++)for(int dx=-1;dx<=1;dx++){if(!dx&&!dy)continue;int xxx=xx+dx,yyy=yy+dy;if(xxx<0||xxx>=w||yyy<0||yyy>=h)continue;int q=yyy*w+xxx;if(im->mask[q]&&lab[q]<0){lab[q]=label;stack[sp++]=q;}}
        }
        nc++;
        int bw=x1-x0+1,bh=y1-y0+1;
#ifdef V6_DEBUG
        fprintf(stderr,"comp %d box=%d,%d,%d,%d bw=%d bh=%d area=%d mask=%d\\n",nc,x0,x1,y0,y1,bw,bh,area,im->mask[start]);
#endif
        if(bh>=min_h&&bw>=2&&bh>=2.2*bw&&area>=0.45*bw*bh){
            if(nc>cap){cap=cap?2*cap:16;V6Box *tmp=(V6Box *)realloc(comps,(size_t)cap*sizeof(V6Box));if(!tmp)goto done;comps=tmp;}
            comps[nc-1]=(V6Box){x0,x1,y0,y1,area};
        } else { /* Keep a compact component list: rejected components are removed below. */ nc--; }
    }
    /* The component label is not needed after statistics have been collected. */
done:
    free(lab);free(stack);
    if(!comps){*nout=0;return NULL;}
#ifdef V6_DEBUG
    fprintf(stderr,"v6 components raw=%d ptr=%p\\n",nc,(void *)comps);
#endif
    qsort(comps,(size_t)nc,sizeof(V6Box),v6_cmp_box);
    unsigned char *used=(unsigned char *)calloc((size_t)nc,1);V6Box *merged=(V6Box *)malloc((size_t)nc*sizeof(V6Box));int nm=0;
    if(!used||!merged){free(used);free(merged);free(comps);*nout=0;return NULL;}
    for(int i=0;i<nc;i++){
        if(used[i])continue;V6Box box=comps[i];used[i]=1;int changed=1;
        while(changed){changed=0;for(int j=0;j<nc;j++){if(used[j])continue;V6Box d=comps[j];
            int ox=fmin(box.x1,d.x1)-fmax(box.x0,d.x0)+1;int wmin=fmin(box.x1-box.x0,d.x1-d.x0)+1;
            if(ox<0.7f*wmin)continue;int gap=fmax(box.y0,d.y0)-fmin(box.y1,d.y1)-1;int tot_h=(box.y1-box.y0+1)+(d.y1-d.y0+1);
            if(gap<0||gap>0.12f*tot_h+4)continue;
            box.x0=fmin(box.x0,d.x0);box.x1=fmax(box.x1,d.x1);box.y0=fmin(box.y0,d.y0);box.y1=fmax(box.y1,d.y1);box.area+=d.area;used[j]=1;changed=1;
        }}
        int bw=box.x1-box.x0+1,bh=box.y1-box.y0+1;if(bh>=4.0f*bw&&bh>=min_h)merged[nm++]=box;
    }
    free(used);free(comps);*nout=nm;return merged;
}

/* A second candidate path based on vertical colour runs.  It deliberately
 * does not require the bar to be one connected component. */
typedef struct {int x0,x1,smin,emax,n,sref,eref;} V6Strip;
static void v6_strip_add(V6Strip **a,int *n,int *cap,V6Strip v){
    if(*n>=*cap){int nc=*cap?*cap*2:64;V6Strip *tmp=(V6Strip *)realloc(*a,(size_t)nc*sizeof(V6Strip));if(!tmp)return;*a=tmp;*cap=nc;}
    (*a)[(*n)++]=v;
}
static V6Box *v6_strips(const V6Image *im,int min_h,int *nout){
    int w=im->w,h=im->h,na=0,ca=0,ns=0,cs=0;V6Strip *active=NULL,*done=NULL;
    for(int x=0;x<w;x++){
        int y=0;
        while(y<h){
            while(y<h&&!im->mask[y*w+x])y++;if(y>=h)break;int a=y;
            while(y<h&&im->mask[y*w+x])y++;int e=y,l=e-a;if(l<min_h)continue;
            double tol=fmax(3.0,0.08*l);int hit=-1;
            for(int i=0;i<na;i++)if(x-active[i].x1<=2&&fabs((double)(a-active[i].sref))<=tol&&fabs((double)(e-active[i].eref))<=tol){hit=i;break;}
            if(hit<0){V6Strip st={x,x,(float)a,(float)e,1,(float)a,(float)e};v6_strip_add(&active,&na,&ca,st);}
            else {active[hit].x1=x;active[hit].n++;active[hit].smin=fminf(active[hit].smin,(float)a);active[hit].emax=fmaxf(active[hit].emax,(float)e);}
            if(na>64){
                V6Strip *still=NULL;int nstill=0,cstill=0;
                for(int i=0;i<na;i++)if(x-active[i].x1>2)v6_strip_add(&done,&ns,&cs,active[i]);else v6_strip_add(&still,&nstill,&cstill,active[i]);
                free(active);active=still;na=nstill;ca=cstill;
            }
        }
    }
    for(int i=0;i<na;i++)v6_strip_add(&done,&ns,&cs,active[i]);free(active);
    V6Box *out=NULL;int no=0,co=0;
    for(int i=0;i<ns;i++){
        V6Strip *st=&done[i];int bw=st->x1-st->x0+1,bh=(int)(st->emax-st->smin);
        if(st->n<fmax(3.0,0.6*bw)||bh<min_h||bh<2.2*bw)continue;
        V6Box box={st->x0,st->x1,(int)st->smin,(int)st->emax-1,st->n*bh};
        if(no>=co){co=co?co*2:64;V6Box *tmp=(V6Box *)realloc(out,(size_t)co*sizeof(V6Box));if(!tmp)break;out=tmp;}
        out[no++]=box;
    }
    free(done);if(!out){*nout=0;return NULL;}qsort(out,(size_t)no,sizeof(V6Box),v6_cmp_box);
    V6Box *merged=(V6Box *)malloc((size_t)no*sizeof(V6Box));int nm=0;if(!merged){free(out);*nout=0;return NULL;}
    for(int i=0;i<no;i++){
        V6Box b=out[i];
        if(nm){V6Box *m=&merged[nm-1];int ov=fmin(m->y1,b.y1)-fmax(m->y0,b.y0)+1;
            if(b.x0-m->x1<=2&&ov>=0.8f*fmin(m->y1-m->y0+1,b.y1-b.y0+1)){
                m->x1=fmax(m->x1,b.x1);m->y0=fmin(m->y0,b.y0);m->y1=fmax(m->y1,b.y1);m->area+=b.area;continue;
            }
        }
        merged[nm++]=b;
    }
    free(out);
    /* _detect_full applies the same vertical needle-gap merge after the
     * horizontal strip merge.  Without this pass a bar split by its needle
     * remains two candidates and the full-height analysis is never tried. */
    qsort(merged,(size_t)nm,sizeof(V6Box),v6_cmp_box);
    unsigned char *used=(unsigned char *)calloc((size_t)nm,1);V6Box *vertical=(V6Box *)malloc((size_t)nm*sizeof(V6Box));int nv=0;
    if(!used||!vertical){free(used);free(vertical);free(merged);*nout=0;return NULL;}
    for(int i=0;i<nm;i++){
        if(used[i])continue;V6Box box=merged[i];used[i]=1;int changed=1;
        while(changed){changed=0;for(int j=0;j<nm;j++){if(used[j])continue;V6Box d=merged[j];
            int ox=fmin(box.x1,d.x1)-fmax(box.x0,d.x0)+1;int wmin=fmin(box.x1-box.x0,d.x1-d.x0)+1;
            if(ox<0.7f*wmin)continue;int gap=fmax(box.y0,d.y0)-fmin(box.y1,d.y1)-1;int tot_h=(box.y1-box.y0+1)+(d.y1-d.y0+1);
            if(gap<0||gap>0.12f*tot_h+4)continue;
            box.x0=fmin(box.x0,d.x0);box.x1=fmax(box.x1,d.x1);box.y0=fmin(box.y0,d.y0);box.y1=fmax(box.y1,d.y1);box.area+=d.area;used[j]=1;changed=1;
        }}
        vertical[nv++]=box;
    }
    free(used);free(merged);*nout=nv;return vertical;
}
static int v6_dark_flanks(const V6Image *im,V6Box b){
    int W=im->w;if(b.x0<2||b.x1>W-3)return 1;
    float *v=(float *)malloc((size_t)(b.y1-b.y0+1)*(b.x1-b.x0+1)*sizeof(float));if(!v)return 1;int n=0;
    for(int y=b.y0;y<=b.y1;y++)for(int x=b.x0;x<=b.x1;x++)v[n++]=v6_max3(v6pix(im,x,y,0),v6pix(im,x,y,1),v6pix(im,x,y,2));
    float inner=v6_med(v,n),left=1e9f,right=1e9f;int nl=0,nr=0;
    float *lv=(float *)malloc((size_t)(b.y1-b.y0+1)*3*sizeof(float)),*rv=(float *)malloc((size_t)(b.y1-b.y0+1)*3*sizeof(float));
    if(lv&&rv){
        int y0=fmax(0,b.y0),y1=fmin(im->h-1,b.y1);
        for(int y=y0;y<=y1;y++){
            for(int x=fmax(0,b.x0-3);x<b.x0;x++)lv[nl++]=v6_max3(v6pix(im,x,y,0),v6pix(im,x,y,1),v6pix(im,x,y,2));
            for(int x=b.x1+1;x<=fmin(im->w-1,b.x1+3);x++)rv[nr++]=v6_max3(v6pix(im,x,y,0),v6pix(im,x,y,1),v6pix(im,x,y,2));
        }
        left=v6_med(lv,nl);right=v6_med(rv,nr);
    }
    free(v);free(lv);free(rv);return left<0.6f*inner||right<0.6f*inner;
}
static void v6_profiles(const V6Image *im,int x0,int x1,int y0,int y1,float *V,float *S,float *B,float *G,float *R){
    int w=x1-x0+1;
    int quarter=(int)floorf(0.25f*w+0.5f);
    int px0=x0+quarter,px1=x1-quarter;
    if(px1<px0)px0=px1=(x0+x1)/2;
    int pw=px1-px0+1;
    float *tmp=(float *)malloc((size_t)pw*sizeof(float));if(!tmp)return;
    for(int y=y0;y<=y1;y++){
        for(int c=0;c<3;c++){
            for(int x=px0;x<=px1;x++)tmp[x-px0]=v6pix(im,x,y,c);
            float med=v6_med(tmp,pw);
            if(c==0)B[y]=med;else if(c==1)G[y]=med;else R[y]=med;
        }
        float b=B[y],g=G[y],r=R[y],v=v6_max3(b,g,r),mn=v6_min3(b,g,r);
        V[y]=v;S[y]=(v-mn)/fmaxf(v,1.0f);
    }
    free(tmp);
}

static float *v6_smooth(const float *v,int n,float sigma){
    float *out=(float *)malloc((size_t)n*sizeof(float));if(!out)return NULL;if(sigma<0.3){memcpy(out,v,(size_t)n*sizeof(float));return out;}
    int k=(int)(3*sigma)*2+1,r=k/2;float *ker=(float *)malloc((size_t)k*sizeof(float));double sum=0;
    for(int i=0;i<k;i++){int x=i-r;ker[i]=expf(-0.5f*(x*x)/(sigma*sigma));sum+=ker[i];}for(int i=0;i<k;i++)ker[i]/=(float)sum;
    for(int i=0;i<n;i++){double a=0;for(int j=0;j<k;j++){int q=i+j-r;if(q<0)q=-q-1;if(q>=n)q=2*n-q-1;q=q<0?0:(q>=n?n-1:q);a+=v[q]*ker[j];}out[i]=(float)a;}free(ker);return out;
}
static float *v6_close1(const float *v,int n,int k){
    float *tmp=(float *)malloc((size_t)n*sizeof(float)),*out=(float *)malloc((size_t)n*sizeof(float));if(!tmp||!out){free(tmp);free(out);return NULL;}int r=k/2;
    for(int i=0;i<n;i++){float m=-INFINITY;for(int j=-r;j<=r;j++){int q=i+j;if(q<0)q=0;if(q>=n)q=n-1;m=fmaxf(m,v[q]);}tmp[i]=m;}
    for(int i=0;i<n;i++){float m=INFINITY;for(int j=-r;j<=r;j++){int q=i+j;if(q<0)q=0;if(q>=n)q=n-1;m=fminf(m,tmp[q]);}out[i]=m;}free(tmp);return out;
}

/* Allocation tracking makes every early rejection release its workspace.
 * Helpers compiled before these macros use the normal allocator; pointers
 * returned by v6_smooth/v6_close1 are explicitly registered by v6_analyse. */
typedef struct { void **items; int n, cap; } V6AllocTracker;
static V6AllocTracker v6_allocs;
static int v6_tracking=0;
static int v6_fail_line=0;
static void *v6_track_alloc(void *p) {
    if (!p || !v6_tracking) return p;
    if (v6_allocs.n == v6_allocs.cap) {
        int cap = v6_allocs.cap ? 2*v6_allocs.cap : 32;
        void **tmp = (void **)realloc(v6_allocs.items, (size_t)cap*sizeof(void *));
        if (!tmp) { free(p); return NULL; }
        v6_allocs.items=tmp; v6_allocs.cap=cap;
    }
    v6_allocs.items[v6_allocs.n++]=p; return p;
}
static void *v6_xmalloc(size_t n) { return v6_track_alloc((malloc)(n)); }
static void *v6_xcalloc(size_t n,size_t s) { return v6_track_alloc((calloc)(n,s)); }
static void v6_track_free(void *p) {
    if (!p) return;
    if (!v6_tracking) { free(p); return; }
    for (int i=0;i<v6_allocs.n;i++) if (v6_allocs.items[i]==p) {
        v6_allocs.items[i]=v6_allocs.items[--v6_allocs.n]; free(p); return;
    }
    free(p); /* helper-owned allocation */
}
static void v6_track_reset(void) { if(v6_tracking)v6_allocs.n=0; }
static void v6_track_all(void) {
    if(v6_tracking) for (int i=0;i<v6_allocs.n;i++) free(v6_allocs.items[i]);
    if(v6_tracking)v6_allocs.n=0;
}
static void v6_track_to(int base) {
    if (!v6_tracking) return;
    while (v6_allocs.n>base) free(v6_allocs.items[--v6_allocs.n]);
}
#define malloc(n) v6_xmalloc(n)
#define calloc(n,s) v6_xcalloc(n,s)
#define free(p) v6_track_free(p)
#define V6_FAIL() do { v6_fail_line=__LINE__; goto fail; } while(0)
/* Reset at each analysis so a rejected candidate cannot retain its rows. */

/* The main structural analysis.  Coordinates are inclusive pixel indices;
 * L=bot-top, exactly as in the locked Python implementation. */
static int v6_analyse(const V6Image *im,V6Box box,V6Result *res){
    v6_fail_line=0;int W=im->w,H=im->h,x0=box.x0,x1=box.x1,y0=box.y0,y1=box.y1;memset(res,0,sizeof *res);
    int bw=x1-x0+1,xa=fmax(0,x0-bw-3),xb=fmin(W,x1+bw+4);if(xb<=xa||y1<y0)return 0;
    int alloc_base=v6_allocs.n;v6_tracking=1;
    int nw=xb-xa,nh=y1-y0+1;float *colfrac=(float *)calloc((size_t)nw,sizeof(float)),*vcol=(float *)malloc((size_t)nw*sizeof(float));
    float *V=(float *)calloc((size_t)H,sizeof(float)),*S=(float *)calloc((size_t)H,sizeof(float)),*B=(float *)calloc((size_t)H,sizeof(float)),*G=(float *)calloc((size_t)H,sizeof(float)),*R=(float *)calloc((size_t)H,sizeof(float));
    unsigned char *sideL=(unsigned char *)calloc((size_t)H,1),*sideR=(unsigned char *)calloc((size_t)H,1),*rowmask=(unsigned char *)calloc((size_t)H,1);
    if(!colfrac||!vcol||!V||!S||!B||!G||!R||!sideL||!sideR||!rowmask)V6_FAIL();
    for(int x=xa;x<xb;x++){int cnt=0;for(int y=y0;y<=y1;y++)cnt+=im->mask[(size_t)y*W+x];colfrac[x-xa]=(float)cnt/nh;float *vv=(float *)malloc((size_t)nh*sizeof(float));if(!vv)V6_FAIL();for(int y=y0;y<=y1;y++)vv[y-y0]=v6_max3(v6pix(im,x,y,0),v6pix(im,x,y,1),v6pix(im,x,y,2));vcol[x-xa]=v6_med(vv,nh);free(vv);}
    float vmx=v6_pct(vcol+x0-xa,x1-x0+1,90),vmn=fminf(vcol[0],0.5f*vmx);for(int i=1;i<nw;i++)vmn=fminf(vmn,vcol[i]);vmn=fminf(vmn,0.5f*vmx);
    int bestA=-1,bestB=-1;for(int i=0;i<nw;i++){int ok=colfrac[i]>=0.5f&&vcol[i]>=vmn+0.55f*(vmx-vmn);if(!ok)continue;int a=i;while(i+1<nw&&colfrac[i+1]>=0.5f&&vcol[i+1]>=vmn+0.55f*(vmx-vmn))i++;int b=i;if(b<x0-xa||a>x1-xa)continue;if(bestA<0||b-a>bestB-bestA){bestA=a;bestB=b;}}
    if(bestA<0)V6_FAIL();int cx0=xa+bestA,cx1=xa+bestB,w=cx1-cx0+1;if(w<4)V6_FAIL();
    v6_profiles(im,cx0,cx1,0,H-1,V,S,B,G,R);
    int lx0=fmax(0,cx0-3),rx1=fmin(W,cx1+4);float *candidateV=(float *)malloc((size_t)nh*sizeof(float));if(!candidateV)V6_FAIL();for(int y=y0;y<=y1;y++)candidateV[y-y0]=V[y];float vin0=v6_pct(candidateV,nh,60);free(candidateV);
    float *nbv=(float *)malloc((size_t)H*W*sizeof(float));int nbn=0;if(!nbv)V6_FAIL();
    for(int y=fmax(0,y0-5);y<=fmin(H-1,y1+5);y++)for(int x=fmax(0,x0-5);x<=fmin(W-1,x1+5);x++)nbv[nbn++]=v6_max3(v6pix(im,x,y,0),v6pix(im,x,y,1),v6pix(im,x,y,2));float blk=v6_pct(nbv,nbn,2);free(nbv);blk=fminf(blk,0.5f*vin0);
    int cw0=cx0+w/4,cw1=cx1-w/4;int central_n=cw1-cw0+1;
    float *dv=(float *)malloc((size_t)fmax(1,nh-1)*sizeof(float));if(!dv)V6_FAIL();for(int i=0;i<nh-1;i++)dv[i]=V[y0+i+1]-V[y0+i];float dmed=nh-1?v6_med(dv,nh-1):0,*dev=(float *)malloc((size_t)fmax(1,nh-1)*sizeof(float));if(!dev)V6_FAIL();int nd=0;for(int i=0;i<nh-1;i++)dev[nd++]=fabsf(dv[i]-dmed);float sig_n=nh-1>4?1.4826f*v6_med(dev,nd)/sqrtf(2.0f):2.0f;free(dev);free(dv);
    float *sidev=(float *)malloc((size_t)H*sizeof(float));if(!sidev)V6_FAIL();for(int y=0;y<H;y++)sidev[y]=1e9f;
    for(int y=0;y<H;y++){float l=1e9f,r=1e9f;if(cx0>lx0)for(int x=lx0;x<cx0;x++)l=fminf(l,v6_max3(v6pix(im,x,y,0),v6pix(im,x,y,1),v6pix(im,x,y,2)));if(rx1>cx1+1)for(int x=cx1+1;x<rx1;x++)r=fminf(r,v6_max3(v6pix(im,x,y,0),v6pix(im,x,y,1),v6pix(im,x,y,2)));sidev[y]=fminf(l,r);}
    float *dd=(float *)malloc((size_t)nh*sizeof(float));if(!dd)V6_FAIL();for(int i=0;i<nh;i++)dd[i]=(sidev[y0+i]-blk)/fmaxf(V[y0+i]-blk,1.0f);float d25=v6_pct(dd,nh,25);free(dd);float thr_d=fminf(0.8f,fmaxf(0.45f,d25+0.5f*(1.0f-d25)));
    for(int y=0;y<H;y++){
        int cnt=0;for(int x=cw0;x<=cw1;x++)cnt+=im->mask[(size_t)y*W+x];rowmask[y]=central_n>0&&(float)cnt/central_n>=0.5f;
        float hh; v6_rgb_hsv8((unsigned char)(int)B[y],(unsigned char)(int)G[y],(unsigned char)(int)R[y],&hh,&(float){0},&(float){0});
        int hueok=hh<=95||hh>=160;if(hueok&&S[y]>=0.35f&&(V[y]-blk)>=0.12f*(vin0-blk)&&V[y]>=8)rowmask[y]=1;
        float row_thr=V[y]-fmaxf((1.0f-thr_d)*fmaxf(V[y]-blk,0.0f),fmaxf(3.0f*sig_n,4.0f));
        if(cx0>lx0){float left=1e9f;for(int x=lx0;x<cx0;x++)left=fminf(left,v6_max3(v6pix(im,x,y,0),v6pix(im,x,y,1),v6pix(im,x,y,2)));sideL[y]=left<row_thr;}
        if(rx1>cx1+1){float right=1e9f;for(int x=cx1+1;x<rx1;x++)right=fminf(right,v6_max3(v6pix(im,x,y,0),v6pix(im,x,y,1),v6pix(im,x,y,2)));sideR[y]=right<row_thr;}
    }
    V6Run *runs=(V6Run *)malloc((size_t)H*sizeof(V6Run));if(!runs)V6_FAIL();int nr=v6_runs(rowmask,H,runs,H),keep=0;for(int i=0;i<nr;i++){int a=runs[i].a,b=runs[i].b,sc=0;for(int y=a;y<=b;y++)sc+=sideL[y]||sideR[y];if((float)sc/(b-a+1)>=0.6f||b-a<3)runs[keep++]=runs[i];}nr=keep;if(!nr)V6_FAIL();
#ifdef V6_DEBUG
    fprintf(stderr,"RUNS nr=%d",nr);for(int i=0;i<nr;i++)fprintf(stderr," [%d,%d]",runs[i].a,runs[i].b);fprintf(stderr,"\\n");
#endif
    int yc=(y0+y1)/2,ri=0,bestdist=0x7fffffff;for(int i=0;i<nr;i++){int d=runs[i].a<=yc&&runs[i].b>=yc?0:fmin(abs(runs[i].a-yc),abs(runs[i].b-yc));if(d<bestdist){bestdist=d;ri=i;}}int top=runs[ri].a,bot=runs[ri].b;
    unsigned char *darkrow=(unsigned char *)malloc((size_t)H);if(!darkrow)V6_FAIL();for(int y=0;y<H;y++)darkrow[y]=V[y]<blk+0.7f*(vin0-blk);
    int tops[64],bots[64],nt=1,nb=1;tops[0]=top;bots[0]=bot;int changed=1;
    while(changed){
        changed=0;
        for(int i=0;i<nr;i++){
            int a=runs[i].a,b=runs[i].b,Lcur=bot-top;
            if(b<top&&v6_can_bridge(V,darkrow,H,b+1,top-1,Lcur,y0,y1,blk)){
                top=a;if(nt<64)tops[nt++]=a;changed=1;
            }else if(a>bot&&v6_can_bridge(V,darkrow,H,bot+1,a-1,Lcur,y0,y1,blk)){
                bot=b;if(nb<64)bots[nb++]=b;changed=1;
            }
        }
    }
#ifdef V6_DEBUG
    fprintf(stderr,"BRIDGED top=%d bot=%d nt=%d nb=%d\\n",top,bot,nt,nb);
#endif
    int L=bot-top;if(L<24||L<4.0f*w)V6_FAIL();
    float *segV=(float *)malloc((size_t)(bot-top+1)*sizeof(float));if(!segV)V6_FAIL();for(int y=top;y<=bot;y++)segV[y-top]=V[y];float vin=fmaxf(vin0,v6_pct(segV,bot-top+1,60));int kwin=fmax(3,(int)(0.03f*L));
    /* End finishing, retaining the unbridged boundaries as fallbacks. */
    float ftop=0,fbot=0;for(int pass=0;pass<2;pass++){int *hist=pass?bots:tops,nhist=pass?nb:nt,step=pass?-1:1,other=pass?top:bot,end=pass?bot:top,y=end,n=0;float firstf=-1;int firsty=y;
        for(int hi=nhist-1;hi>=0;hi--){y=hist[hi];n=0;while(abs(other-y)>24&&y>=0&&y<H){int lo_=step<0?y-kwin+1:y,hi_=step<0?y+1:y+kwin;int sc=0,ct=0;for(int q=fmax(0,lo_);q<fmin(H,hi_);q++){ct++;sc+=sideL[q]||sideR[q];}int verydim=(V[y]-blk)<0.12f*(vin-blk);if(verydim||(ct&&(float)sc/ct<0.5f)){y+=step;n++;}else break;}
            while(abs(other-y)>24&&y>=0&&y<H&&!(sideL[y]||sideR[y])&&n<0.3f*L){y+=step;n++;}n=0;while(abs(other-y)>24&&y>=0&&y<H&&n<=0.1f*L){float ref=v6_range_pct(V,step<0?fmax(0,y-kwin):y,step<0?y:fmin(H-1,y+kwin),90);if((V[y]-blk)<0.3f*(ref-blk)){y+=step;n++;}else break;}
            int dc=0,ct=0;if(step>0){for(int q=fmax(0,y-3);q<y;q++){ct++;dc+=V[q]<blk+0.5f*(vin-blk);}}else for(int q=y+1;q<=fmin(H-1,y+3);q++){ct++;dc+=V[q]<blk+0.5f*(vin-blk);}float fe=ct?(float)dc/ct:0;if((step>0&&y<=1)||(step<0&&y>=H-2))fe=0.5f;if(hi==nhist-1){firsty=y;firstf=fe;}if(fe>=0.3f){firsty=y;firstf=fe;break;}
        }
        if(pass){bot=firsty;fbot=firstf;}else{top=firsty;ftop=firstf;}
    }
#ifdef V6_DEBUG
    fprintf(stderr,"FINISHED top=%d bot=%d ftop=%g fbot=%g\\n",top,bot,ftop,fbot);
#endif
    L=bot-top;if(L<24||L<4.0f*w)V6_FAIL();for(int y=top;y<=bot;y++)segV[y-top]=V[y];vin=v6_pct(segV,L+1,60);float fside=0;for(int y=top;y<=bot;y++)fside+=0.5f*(sideL[y]+sideR[y]);fside/=L+1;
    float *Vs=v6_track_alloc(v6_smooth(V,H,fmaxf(0.4f,0.004f*L)));if(!Vs)V6_FAIL();int tmax=(int)fmaxf(2,0.065f*L),tmin=(int)fmaxf(1,0.006f*L),kk=(int)(2*tmax)+3;float *base=v6_track_alloc(v6_close1(Vs+top,L+1,kk));if(!base)V6_FAIL();float *rel=(float *)malloc((size_t)(L+1)*sizeof(float));if(!rel)V6_FAIL();for(int i=0;i<=L;i++)rel[i]=(base[i]-Vs[top+i])/fmaxf(base[i]-blk,1.0f);
    int needle_band_a=-1,needle_band_b=-1,found_needle=0;float needle=0;int n_at_end=0;
    /* Needle candidate selection (kept separate to avoid retaining masks). */
    for(int pass=0;pass<2&&!found_needle;pass++){float thr=pass?0.16f:0.25f,bestdepth=-1;int ba=-1,bb=-1;int i=0;while(i<=L){while(i<=L&&(rel[i]<thr||i==0||i==L))i++;if(i>L)break;int a=i;while(i+1<=L&&rel[i+1]>=thr&&i+1<L)i++;int b=i;float pk=-INFINITY,depth=0;int th=0;for(int q=a;q<=b;q++){pk=fmaxf(pk,rel[q]);depth+=rel[q];}for(int q=a;q<=b;q++)if(rel[q]>=0.5f*pk)th++;if(a>1&&b<L-1&&th<=tmax&&th>=tmin&&depth>bestdepth){bestdepth=depth;ba=a;bb=b;}i++;}
        if(ba>=0){needle_band_a=top+ba;needle_band_b=top+bb;int a2=fmax(top+1,top+ba-1),b2=fmin(bot-1,top+bb+1);double sw=0,swi=0;for(int y=a2;y<=b2;y++){double wt=fmaxf(0.0f,base[y-top]-V[y]);sw+=wt;swi+=wt*y;}if(sw>0){needle=(float)(swi/sw);found_needle=1;}}
    }
    if(!found_needle){int ct=0;for(int y=top-1;y>=0;y--){if(V[y]<blk+0.5f*(vin-blk))ct++;else break;}int cb=0;for(int y=bot+1;y<H;y++){if(V[y]<blk+0.5f*(vin-blk))cb++;else break;}float basew=fmaxf(1,0.012f*L);if(ct>tmax+basew)ct=0;if(cb>tmax+basew)cb=0;if(ct>cb+fmaxf(2,0.012f*L)){needle=top-(ct-basew)/2;n_at_end=1;found_needle=1;}else if(cb>ct+fmaxf(2,0.012f*L)){needle=bot+(cb-basew)/2;n_at_end=1;found_needle=1;}}
    if(!found_needle)V6_FAIL();
    /* Photometric calibration and canonical hue zone edges.  The Python
     * photocal ROI guarantees at least one column, unlike the row-mask ROI. */
    cw1=fmax(cw0+1,cw1);int pw=cw1-cw0+1;float *med=(float *)malloc((size_t)(L+1)*3*sizeof(float)),*p80=(float *)malloc((size_t)(L+1)*3*sizeof(float)),*p20=(float *)malloc((size_t)(L+1)*3*sizeof(float));float *col=(float *)malloc((size_t)pw*sizeof(float));if(!med||!p80||!p20||!col)V6_FAIL();
    for(int y=top;y<=bot;y++)for(int c=0;c<3;c++){for(int x=cw0;x<=cw1;x++)col[x-cw0]=v6pix(im,x,y,c);med[3*(y-top)+c]=v6_med(col,pw);float *tmp=(float *)malloc((size_t)pw*sizeof(float));if(!tmp)V6_FAIL();for(int x=cw0;x<=cw1;x++)tmp[x-cw0]=v6pix(im,x,y,c);p80[3*(y-top)+c]=v6_pct(tmp,pw,80);p20[3*(y-top)+c]=v6_pct(tmp,pw,20);free(tmp);}
    int nba=-1,nbb=-1,c=(int)lroundf(needle-top),ra=fmax(0,c-(int)(0.03f*L)-1),rb=fmin(L,c+(int)(0.03f*L)+1);
    if(rb>ra){
        float *vb=(float *)malloc((rb-ra+21)*sizeof(float));int vn=0;
        for(int i=fmax(0,ra-10);i<fmin(L+1,rb+10);i++)vb[vn++]=fmaxf(med[3*i+2],fmaxf(med[3*i+1],med[3*i]));
        float ref=v6_pct(vb,vn,80);int da=-1,db=-1;
        for(int i=ra;i<=rb;i++){float vv=fmaxf(med[3*i+2],fmaxf(med[3*i+1],med[3*i]));if(vv<0.5f*ref){if(da<0)da=i;db=i;}}
        if(da>=0){nba=da;nbb=db;}free(vb);
    }
    if(needle_band_a>=0){int a=needle_band_a-top,b=needle_band_b-top;nba=nba<0?a:fmin(nba,a);nbb=nbb<0?b:fmax(nbb,b);}
    float outline[3]={0,0,0};int no=0;for(int side=0;side<2;side++){if((side==0&&cx0<=lx0)||(side==1&&rx1<=cx1+1))continue;int xa2=side==0?lx0:cx1+1,xb2=side==0?cx0-1:rx1-1;float *oc=(float *)malloc((size_t)H*W*3*sizeof(float));if(!oc)continue;int on=0;for(int y=top+5;y<=bot-4;y++)for(int x=xa2;x<=xb2;x++){oc[3*on]=v6pix(im,x,y,0);oc[3*on+1]=v6pix(im,x,y,1);oc[3*on+2]=v6pix(im,x,y,2);on++;}for(int ch=0;ch<3;ch++){float *cv=(float *)malloc((size_t)on*sizeof(float));if(cv){for(int i=0;i<on;i++)cv[i]=oc[3*i+ch];outline[ch]+=v6_med(cv,on);free(cv);}}no++;free(oc);}if(no){for(int ch=0;ch<3;ch++)outline[ch]/=no;}else no=0;float *feat=(float *)malloc(541*sizeof(float));if(!feat)V6_FAIL();pc_features(med,p80,p20,L+1,nba,nbb,no?outline:NULL,feat);PCParams params=pc_predict(feat);free(feat);
    float *un=(float *)malloc((size_t)(L+1)*3*sizeof(float)),*hc=(float *)malloc((size_t)(L+1)*sizeof(float)),*sc=(float *)malloc((size_t)(L+1)*sizeof(float));if(!un||!hc||!sc)V6_FAIL();pc_unrotate(med,L+1,params.dh,un);pc_hue_sat(un,L+1,hc,sc);unsigned char *rough=(unsigned char *)calloc(L+1,1);if(!rough)V6_FAIL();for(int i=0;i<=L;i++)rough[i]=hc[i]>=40&&hc[i]<=95&&sc[i]>=0.2;if(nba>=0)for(int i=fmax(0,nba);i<=fmin(L,nbb);i++)rough[i]=0;
    V6Run *rr=(V6Run *)malloc((L+1)*sizeof(V6Run));if(!rr)V6_FAIL();int nrr=v6_runs(rough,L+1,rr,L+1),zr=-1;for(int i=0;i<nrr;i++)if(rr[i].b-rr[i].a+1>=fmax(2,0.012f*L)&&(zr<0||rr[i].b-rr[i].a>rr[zr].b-rr[zr].a))zr=i;if(zr<0)V6_FAIL();int za=rr[zr].a,zb=rr[zr].b;free(rr);free(rough);
    unsigned char *hi=(unsigned char *)malloc((size_t)(L+1)*3),*lo=(unsigned char *)malloc((size_t)(L+1)*3);if(!hi||!lo)V6_FAIL();pc_invert(med,p80,p20,L+1,params,za,zb,un,hi,lo);pc_hue_sat(un,L+1,hc,sc);
    int ends=fmax(2,(int)(0.08f*L)),red=0;for(int i=0;i<ends;i++){red+=(hc[i]<=26||hc[i]>=160);red+=(hc[L-i]<=26||hc[L-i]>=160);}float fred=red/(2.0f*ends);unsigned char *green=(unsigned char *)calloc(L+1,1);if(!green)V6_FAIL();for(int i=0;i<=L;i++)green[i]=hc[i]>=45&&hc[i]<=95&&sc[i]>=0.25;if(nba>=0)for(int i=fmax(0,nba);i<=fmin(L,nbb);i++)green[i]=0;unsigned char *maj=(unsigned char *)calloc(L+1,1);if(!maj)V6_FAIL();for(int i=0;i<=L;i++){int sum=0,ct=0;for(int q=i-1;q<=i+1;q++){int qq=q<0?-q-1:(q>L?2*L-q:q);if(qq>=0&&qq<=L){sum+=green[qq];ct++;}}maj[i]=ct&&(float)sum/ct>=0.5f;}maj[0]=green[0];maj[L]=green[L];V6Run *gr=(V6Run *)malloc((L+1)*sizeof(V6Run));if(!gr)V6_FAIL();int ng=v6_runs(maj,L+1,gr,L+1),keepg=0;for(int i=0;i<ng;i++)if(gr[i].b-gr[i].a+1>=fmax(2,0.012f*L))gr[keepg++]=gr[i];ng=keepg;if(nba>=0&&ng>=2){int mg=0;for(int i=0;i<ng;i++){if(mg&&gr[i].a-gr[mg-1].b-1<=(nbb-nba+1)+3&&gr[mg-1].b<nba&&nbb<gr[i].a+2)gr[mg-1].b=gr[i].b;else gr[mg++]=gr[i];}ng=mg;}if(!ng)V6_FAIL();int gi=0;for(int i=1;i<ng;i++)if(gr[i].b-gr[i].a>gr[gi].b-gr[gi].a)gi=i;int ga=gr[gi].a,gb=gr[gi].b;free(gr);
    float ztop,zbot;if(ga-1>=0&&!(nba>=0&&ga-1>=nba-1&&ga-1<=nbb+1)){float a=hc[ga-1],b=hc[ga],f=b==a?0.5f:(45.0f-a)/(b-a);f=fminf(1,fmaxf(0,f));ztop=top+(ga-1)+f*(ga-(ga-1))+0.5f;}else if(nba>=0&&ga-1>=nba-1&&ga-1<=nbb+1)ztop=top+0.5f*(nba+nbb)+0.5f;else ztop=top+ga;
    if(gb+1<=L&&!(nba>=0&&gb+1>=nba-1&&gb+1<=nbb+1)){float a=hc[gb+1],b=hc[gb],f=b==a?0.5f:(45.0f-a)/(b-a);f=fminf(1,fmaxf(0,f));zbot=top+gb+1-f+0.5f;}else if(nba>=0&&gb+1>=nba-1&&gb+1<=nbb+1)zbot=top+0.5f*(nba+nbb)+0.5f;else zbot=top+gb+1;
    float ztr=ztop-0.5f,zbr=zbot-0.5f,yellow=0;for(int i=0;i<=L;i++)yellow+=(hc[i]>=18&&hc[i]<=42);yellow/=(L+1);
#ifdef V6_DEBUG
    fprintf(stderr,"FINAL L=%d top=%d bot=%d fred=%g yellow=%g ftop=%g fbot=%g fside=%g ga=%d gb=%d needle=%g nba=%d nbb=%d dh=%d gamma=%g beta=%g kR=%g kB=%g alpha=%g\\n",L,top,bot,fred,yellow,ftop,fbot,fside,ga,gb,needle,nba,nbb,params.dh,params.gamma,params.beta,params.kR,params.kB,params.alpha);
#endif
    int ftopok=ftop>=0.3f,fbotok=fbot>=0.3f;if(fred<0.30f||yellow<0.12f||!ftopok||!fbotok||ftop+fbot<1.0f||fside<0.6f||gb-ga+1<fmax(2,0.012f*L)||ga<0.05f*L||(L-1-gb)<0.05f*L)V6_FAIL();
    float score=fminf(1.0f,ftop+fbot)*0.8f+fminf(1.0f,fside/0.8f)*0.8f+(fred>=0.35f?1.0f:fred)+1.0f+fminf(1.0f,yellow/0.12f)+fminf(1.0f,(gb-ga+1)/(0.02f*L));
    res->found=1;res->needle_at_end=n_at_end;res->x0=cx0;res->x1=cx1;res->y0=top;res->y1=bot;res->needle_y=needle;res->zone_top=ztr;res->zone_bot=zbr;res->needle_pos=(needle-top)/L;res->zone_lo=(ztr-top)/L;res->zone_hi=(zbr+1-top)/L;res->conf=score/5.6f;res->score=score;
    free(med);free(p80);free(p20);free(col);free(un);free(hc);free(sc);free(hi);free(lo);free(green);free(maj);free(Vs);free(base);free(rel);free(segV);free(vcol);free(colfrac);free(V);free(S);free(B);free(G);free(R);free(sideL);free(sideR);free(rowmask);free(sidev);free(runs);free(darkrow);v6_track_to(alloc_base);v6_tracking=0;return 1;
fail:
    v6_track_to(alloc_base);v6_tracking=0;return 0;
}

static void v6_run_boxes(const V6Image *im,const V6Box *boxes,int nc,double scale,V6Result *out,int *have){
    if(!boxes)return;
    for(int i=0;i<nc;i++){
        /* _detect_full.run always expands the horizontal candidate by two
         * pixels, including the full-resolution path. */
        V6Box b=boxes[i];b.x0=(int)lround(b.x0/scale)-2;b.x1=(int)lround(b.x1/scale)+2;
        b.y0=(int)lround(b.y0/scale);b.y1=(int)lround(b.y1/scale);
        b.x0=fmax(0,b.x0);b.x1=fmin(im->w-1,b.x1);b.y0=fmax(0,b.y0);b.y1=fmin(im->h-1,b.y1);
        V6Result r;if(!v6_analyse(im,b,&r)||r.conf<0.62)continue;
        if(!*have||r.score>out->score||(r.score==out->score&&r.y1-r.y0>out->y1-out->y0)){*out=r;*have=1;}
    }
}

/* Prepare the same half-resolution candidate-search image as the locked
 * Python path.  Analysis still runs on the original full-resolution image. */
static int v6_search_image(const V6Image *im,V6Image *small,unsigned char **pixels,double *scale){
    *scale=1.0;*small=*im;*pixels=NULL;
    if(fmax(im->w,im->h)<=1400)return 1;
    int w=(im->w+1)/2,h=(im->h+1)/2;size_t np=(size_t)w*h;
    unsigned char *p=(unsigned char *)malloc(np*4),*m=(unsigned char *)calloc(np,1);
    if(!p||!m){free(p);free(m);return 0;}
    for(int y=0;y<h;y++)for(int x=0;x<w;x++){
        int fx=2*x,fy=2*y;size_t sk=(size_t)y*w+x,fk=(size_t)fy*im->w+fx;
        for(int c=0;c<4;c++)p[4*sk+c]=im->p[4*fk+c];
        int v=1;for(int dy=0;dy<2;dy++)for(int dx=0;dx<2;dx++){
            int yy=fy+dy-1,xx=fx+dx-1;
            if(yy>=0&&yy<im->h&&xx>=0&&xx<im->w)v&=im->mask[(size_t)yy*im->w+xx];
        }
        m[sk]=(unsigned char)v;
    }
    memset(small,0,sizeof *small);small->p=p;small->w=w;small->h=h;small->mask=m;*pixels=p;*scale=0.5;return 1;
}
static void v6_detect_full(const V6Image *im,V6Result *out){
    memset(out,0,sizeof *out);int have=0;V6Image search;unsigned char *pixels=NULL;double scale=1.0;
    if(!v6_search_image(im,&search,&pixels,&scale))return;
    int nc=0;V6Box *boxes=v6_components(&search,10,&nc);v6_run_boxes(im,boxes,nc,scale,out,&have);free(boxes);
    if(!have){
        nc=0;boxes=v6_strips(&search,10,&nc);
        if(boxes){
            V6Box *filtered=(V6Box *)malloc((size_t)nc*sizeof(V6Box));int nf=0;
            if(filtered)for(int i=0;i<nc;i++)if(boxes[i].y1-boxes[i].y0+1>=4.0f*(boxes[i].x1-boxes[i].x0+1)&&boxes[i].x1-boxes[i].x0+1>=3)filtered[nf++]=boxes[i];
            if(filtered)qsort(filtered,(size_t)nf,sizeof(V6Box),v6_cmp_box_height);
            int used=0;for(int i=0;i<nf&&used<40;i++){if(!v6_dark_flanks(&search,filtered[i]))continue;used++;
                V6Box one=filtered[i];v6_run_boxes(im,&one,1,scale,out,&have);
            }
            free(filtered);free(boxes);
        }
    }
    if(pixels){free((void *)search.mask);free(pixels);}
}
static int v6_detect(const unsigned char *p,int w,int h,V6Result *out){
    V6Image im;v6_prepare(&im,p,w,h);if(!im.mask){v6_free(&im);return 0;}v6_detect_full(&im,out);int found=out->found;
    v6_free(&im);return found;
}

int v6_public_detect(const unsigned char *p,int w,int h,V6PublicResult *out){
    if(!out || !p || w<=0 || h<=0) return 0;
    memset(out,0,sizeof *out);
    V6Result r;int ok=v6_detect(p,w,h,&r);
    if(!ok) return 0;
    out->found=r.found;out->needle_at_end=r.needle_at_end;
    out->x0=r.x0;out->x1=r.x1;out->y0=r.y0;out->y1=r.y1;
    out->needle_y=r.needle_y;out->zone_top=r.zone_top;out->zone_bot=r.zone_bot;
    out->needle_pos=r.needle_pos;out->zone_lo=r.zone_lo;out->zone_hi=r.zone_hi;
    out->conf=r.conf;out->score=r.score;
    return 1;
}
