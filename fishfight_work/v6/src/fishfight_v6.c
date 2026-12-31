/* FishFight v6: one-file Win32 screen-reading bot.
 *
 * The live loop is deliberately limited to screen capture and SendInput.
 * It does not open a Roblox process handle, read/write process memory, install
 * a hook, inject a DLL, or use an executor.  F10 toggles the bot and F12 exits.
 *
 * Build (Zig, from fishfight_work/v6):
 *   python -m ziglang cc -target x86_64-windows-gnu -O2 -s \
 *     src/fishfight_v6.c src/vision_v6.c src/agent_locked_port.c \
 *     -o build/FishFight_Bot_v6_MAX.exe -lgdi32 -luser32 -lwinmm -ldwmapi
 * Add -DV6_PRACTICAL for the second build from the same source.
 */
#ifdef _WIN32
#ifndef V6_PRACTICAL
#define V6_PRACTICAL 0
#endif
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <mmsystem.h>
#include <dwmapi.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>
#include "v6_api.h"

typedef unsigned char u8;
#define VK_TOGGLE 0x79                 /* F10: on / off */
#define VK_QUIT   0x7B                 /* F12: quit     */
#define HOLD_S    0.030
#define SETTLE_S  0.70
#define ROUND_MAX 7.0

static LARGE_INTEGER qpf;
static double now_s(void) { LARGE_INTEGER c; QueryPerformanceCounter(&c); return (double)c.QuadPart/(double)qpf.QuadPart; }
static double v6dmax(double a,double b){return a>b?a:b;}
static double v6dmin(double a,double b){return a<b?a:b;}
static FILE *g_log=NULL;
static int DRY=0;                 /* "dry" argument: measure and log, never send input. */
static void vlogline(int console,const char *fmt,va_list ap){
    SYSTEMTIME st;GetLocalTime(&st);char line[2048];
    int k=snprintf(line,sizeof line,"[%02d:%02d:%02d.%03d] ",st.wHour,st.wMinute,st.wSecond,st.wMilliseconds);
    vsnprintf(line+k,sizeof line-k,fmt,ap);
    if(console){fputs(line+15,stdout);fputc('\n',stdout);fflush(stdout);}
    if(g_log){fputs(line,g_log);fputc('\n',g_log);fflush(g_log);}
}
static void logmsg(const char *fmt,...){va_list ap;va_start(ap,fmt);vlogline(1,fmt,ap);va_end(ap);}
static void logdbg(const char *fmt,...){va_list ap;va_start(ap,fmt);vlogline(0,fmt,ap);va_end(ap);}

/* Optional OS services are resolved at runtime; absence degrades to a timer
 * fallback rather than making the executable depend on a particular Windows
 * release. */
typedef HRESULT (WINAPI *PDwmFlush)(void);
typedef HRESULT (WINAPI *PDwmGCTI)(HWND,DWM_TIMING_INFO*);
typedef BOOL (WINAPI *PSetProcInfo)(HANDLE,int,LPVOID,DWORD);
typedef HANDLE (WINAPI *PAvSet)(LPCWSTR,LPDWORD);
typedef HANDLE (WINAPI *PCreateWT)(LPSECURITY_ATTRIBUTES,LPCWSTR,DWORD,DWORD);
static PDwmFlush pDwmFlush;static PDwmGCTI pDwmGCTI;
static HANDLE g_timer=NULL;
static unsigned long long g_wakeups=0; /* completed Sleep/waitable-timer waits, for C3 measurement. */
static int g_vsyncOk=0,g_vsyncImmediate=0,g_refreshHz=0,g_powerOptOut=0,g_mmcss=0,g_hrTimer=0,g_mmTime=0;
static double g_vsyncRetry=0,g_pollStep=0.002;
static void mm_time_on(void){if(!g_mmTime){timeBeginPeriod(1);g_mmTime=1;}}
static void mm_time_off(void){if(g_mmTime){timeEndPeriod(1);g_mmTime=0;}}
static HANDLE make_timer(void){
    PCreateWT cwt=(PCreateWT)GetProcAddress(GetModuleHandleA("kernel32.dll"),"CreateWaitableTimerExW");
    HANDLE t=cwt?cwt(NULL,NULL,0x2,TIMER_ALL_ACCESS):NULL; /* high resolution */
    if(t)g_hrTimer=1;else t=CreateWaitableTimerW(NULL,FALSE,NULL);return t;
}
static void timer_wait(HANDLE tm,double sec){
    if(sec<=0)return;
    if(tm){LARGE_INTEGER due;due.QuadPart=-(LONGLONG)(sec*1e7);if(SetWaitableTimer(tm,&due,0,NULL,NULL,FALSE)){WaitForSingleObject(tm,200);g_wakeups++;return;}}
    Sleep((DWORD)(sec*1000+0.5));g_wakeups++;
}
static void sleep_s(double sec){timer_wait(g_timer,sec);}
static void os_setup(void){
    HMODULE k=GetModuleHandleA("kernel32.dll");
    if(k){
#if !V6_PRACTICAL
        PSetProcInfo spi=(PSetProcInfo)GetProcAddress(k,"SetProcessInformation");
        if(spi){struct{ULONG Version,ControlMask,StateMask;}pt={1,0x1|0x4,0};g_powerOptOut=spi(GetCurrentProcess(),4,&pt,sizeof pt)!=0;}
#endif
    }
    g_timer=make_timer();
    HMODULE u=GetModuleHandleA("user32.dll");
    if(u){typedef BOOL(WINAPI *PSDAC)(HANDLE);PSDAC f=(PSDAC)GetProcAddress(u,"SetProcessDpiAwarenessContext");if(f&&f((HANDLE)-4))goto dpi_done;}
    {HMODULE sh=LoadLibraryA("shcore.dll");if(sh){typedef HRESULT(WINAPI *PSDA)(int);PSDA f=(PSDA)GetProcAddress(sh,"SetProcessDpiAwareness");if(f&&f(2)==S_OK){FreeLibrary(sh);goto dpi_done;}FreeLibrary(sh);}}
    SetProcessDPIAware();
dpi_done: (void)0;
    HMODULE d=LoadLibraryA("dwmapi.dll");if(d){pDwmFlush=(PDwmFlush)GetProcAddress(d,"DwmFlush");pDwmGCTI=(PDwmGCTI)GetProcAddress(d,"DwmGetCompositionTimingInfo");}
    g_vsyncOk=pDwmFlush!=NULL;
    if(pDwmGCTI){DWM_TIMING_INFO ti;memset(&ti,0,sizeof ti);ti.cbSize=sizeof ti;if(pDwmGCTI(NULL,&ti)==S_OK&&ti.rateRefresh.uiDenominator)g_refreshHz=(double)ti.rateRefresh.uiNumerator/ti.rateRefresh.uiDenominator;}
#if !V6_PRACTICAL
    HMODULE a=LoadLibraryA("avrt.dll");if(a){PAvSet f=(PAvSet)GetProcAddress(a,"AvSetMmThreadCharacteristicsW");DWORD idx=0;if(f&&f(L"Games",&idx))g_mmcss=1;}
    SetPriorityClass(GetCurrentProcess(),ABOVE_NORMAL_PRIORITY_CLASS);SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_HIGHEST);
#else
    SetPriorityClass(GetCurrentProcess(),NORMAL_PRIORITY_CLASS);SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_NORMAL);
#endif
}
static double wait_frame(void){
    double t0=now_s();
    if(g_vsyncOk){HRESULT hr=pDwmFlush();double t1=now_s();if(hr==S_OK){if(t1-t0<0.0003){if(++g_vsyncImmediate>=30){g_vsyncOk=0;g_vsyncRetry=t1+5.0;g_vsyncImmediate=0;}}else g_vsyncImmediate=0;if(g_vsyncOk)return t1;}else{g_vsyncOk=0;g_vsyncRetry=t1+5.0;}}
    else if(pDwmFlush&&g_vsyncRetry>0&&t0>=g_vsyncRetry){g_vsyncOk=1;g_vsyncRetry=0;}
    sleep_s(g_pollStep);return now_s();
}

/* GDI capture into top-down 32-bit DIB sections (BGRA). */
static HDC g_screen,g_dc[2];static HBITMAP g_bmp[2];static HGDIOBJ g_old[2];static void *g_bits[2];static int g_bw[2],g_bh[2];
static void cap_init(void){g_screen=GetDC(NULL);g_dc[0]=CreateCompatibleDC(g_screen);g_dc[1]=CreateCompatibleDC(g_screen);}
static void cap_slot(int k,int w,int h){
    if(w==g_bw[k]&&h==g_bh[k])return;
    if(g_bmp[k]){SelectObject(g_dc[k],g_old[k]);DeleteObject(g_bmp[k]);g_bmp[k]=NULL;}
    BITMAPINFO bi;memset(&bi,0,sizeof bi);bi.bmiHeader.biSize=sizeof(BITMAPINFOHEADER);bi.bmiHeader.biWidth=w;bi.bmiHeader.biHeight=-h;bi.bmiHeader.biPlanes=1;bi.bmiHeader.biBitCount=32;bi.bmiHeader.biCompression=BI_RGB;
    g_bmp[k]=CreateDIBSection(g_dc[k],&bi,DIB_RGB_COLORS,&g_bits[k],NULL,0);g_old[k]=SelectObject(g_dc[k],g_bmp[k]);g_bw[k]=w;g_bh[k]=h;
}
static const u8 *cap_full(int x,int y,int w,int h){cap_slot(0,w,h);if(!g_bmp[0])return NULL;BOOL ok=BitBlt(g_dc[0],0,0,w,h,g_screen,x,y,SRCCOPY|CAPTUREBLT);GdiFlush();return ok?(const u8*)g_bits[0]:NULL;}
static const u8 *cap_half(int x,int y,int w,int h,int wn,int hn){cap_slot(1,wn,hn);if(!g_bmp[1])return NULL;SetStretchBltMode(g_dc[1],COLORONCOLOR);BOOL ok=StretchBlt(g_dc[1],0,0,wn,hn,g_screen,x,y,w,h,SRCCOPY|CAPTUREBLT);GdiFlush();return ok?(const u8*)g_bits[1]:NULL;}
static int is_black(const u8 *p,size_t n){if(!p)return 1;for(size_t i=0;i<n;i+=16){if(p[4*i]||p[4*i+1]||p[4*i+2])return 0;}return 1;}

/* Only the foreground window title is inspected; no process handle is used. */
static HWND g_lastH=NULL;static int g_lastGame=0;
static int is_game(void){HWND h=GetForegroundWindow();if(h&&h==g_lastH)return g_lastGame;char title[128]="";if(h)GetWindowTextA(h,title,sizeof title);int game=h!=NULL&&strcmp(title,"Roblox")==0;g_lastH=h;g_lastGame=game;return game;}
static int game_rect(int r[4]){if(!is_game())return 0;HWND h=GetForegroundWindow();RECT rc;POINT pt={0,0};if(!GetClientRect(h,&rc)||!ClientToScreen(h,&pt))return 0;r[0]=pt.x;r[1]=pt.y;r[2]=rc.right-rc.left;r[3]=rc.bottom-rc.top;return r[2]>=200&&r[3]>=200;}

static int g_hkOk=0;static double g_keyEvent=-1;static int key_down(int vk){return (GetAsyncKeyState(vk)&0x8000)!=0;}
static void hotkeys_init(void){g_hkOk=RegisterHotKey(NULL,1,0x4000,VK_TOGGLE)&&RegisterHotKey(NULL,3,0x4000,VK_QUIT);if(!g_hkOk){UnregisterHotKey(NULL,1);UnregisterHotKey(NULL,3);}}
static void poll_keys(int *tog,int *quit){static int pT=0;*tog=*quit=0;if(g_hkOk){MSG msg;while(PeekMessageA(&msg,NULL,WM_HOTKEY,WM_HOTKEY,PM_REMOVE)){g_keyEvent=now_s();if(msg.wParam==1)*tog=1;else if(msg.wParam==3)*quit=1;}}else{int t=key_down(VK_TOGGLE);if(t&&!pT)g_keyEvent=now_s();*tog=t&&!pT;pT=t;if(key_down(VK_QUIT))g_keyEvent=now_s();*quit=key_down(VK_QUIT);}}
static void log_path(char *out,int cap,const char *name){char exe[MAX_PATH];DWORD n=GetModuleFileNameA(NULL,exe,MAX_PATH);if(n==0||n>=MAX_PATH)GetTempPathA(MAX_PATH,exe);else{char *s=strrchr(exe,'\\');if(s)s[1]=0;}size_t L=strlen(exe);snprintf(out,cap,"%s%s%s",exe,(L&&exe[L-1]=='\\')?"":"\\",name);}
static double process_cpu_ms(void){FILETIME a,b,c,d;if(!GetProcessTimes(GetCurrentProcess(),&a,&b,&c,&d))return-1;ULARGE_INTEGER k,u;k.LowPart=c.dwLowDateTime;k.HighPart=c.dwHighDateTime;u.LowPart=d.dwLowDateTime;u.HighPart=d.dwHighDateTime;return (k.QuadPart+u.QuadPart)/10000.0;}

typedef struct{double v[256];int n;double sum,mx;}Stat;static unsigned g_rng=1;
static void stat_add(Stat*s,double x){if(s->n<256)s->v[s->n]=x;else{g_rng=g_rng*1664525u+1013904223u;s->v[(g_rng>>16)%256]=x;}s->n++;s->sum+=x;if(x>s->mx||s->n==1)s->mx=x;}
static int cmp_d(const void*a,const void*b){double x=*(const double*)a,y=*(const double*)b;return x<y?-1:x>y;}
static double stat_q(Stat*s,double q){int m=s->n<256?s->n:256;if(!m)return 0;double t[256];memcpy(t,s->v,m*sizeof(double));qsort(t,m,sizeof(double),cmp_d);return t[(int)(q*(m-1)+0.5)];}

static int key_scan(WORD scan,int up){INPUT in;memset(&in,0,sizeof in);in.type=INPUT_KEYBOARD;in.ki.wScan=scan;in.ki.dwFlags=KEYEVENTF_SCANCODE|(up?KEYEVENTF_KEYUP:0);return SendInput(1,&in,sizeof in)==1;}
static int act_down(void){return key_scan(0x39,0);}static int act_up(void){return key_scan(0x39,1);}
static void wait_until(double ts){for(;;){double rem=ts-now_s();if(rem<=0)return;if(rem>0.0025)timer_wait(g_timer,rem-0.0015);else YieldProcessor();}}

static char g_tauPath[MAX_PATH];
static double load_tau(void){FILE*f=fopen(g_tauPath,"r");if(!f)return-1;double v=-1;if(fscanf(f,"%lf",&v)!=1)v=-1;fclose(f);if(v<4||v>85)return-1;return v;}
static void save_tau(double ms){FILE*f=fopen(g_tauPath,"w");if(f){fprintf(f,"%.1f\n",ms);fclose(f);}}

/* The previous ROI is used only to skip identical displayed frames. */
static u8 *g_prev=NULL;static size_t g_prevLen=0;static int g_prevValid=0;
static u8 *g_trans=NULL;static size_t g_transCap=0;
static double g_lastCapMs=0,g_lastDetectMs=0;
static void transpose_bgra(const u8 *src,int w,int h,u8 *dst){for(int y=0;y<h;y++)for(int x=0;x<w;x++){const u8*s=src+4*((size_t)y*w+x);u8*d=dst+4*((size_t)x*h+y);d[0]=s[0];d[1]=s[1];d[2]=s[2];d[3]=s[3];}}

typedef struct{
    V6Agent *ag;int on,horiz,haveRoi,roi[4],lastWin[4],phase,nRound,nPress,nHit,nNoPress,nNoFocus,nDry,warnedWin,warnedBlack,warnedInput;
    double tSearch,tRound0,tLost,tNoBar,tLastSample,tPressed,prevNeedle,settled,tauSaved,tTauSaved,pressLo,pressHi;
    int haveZone0,zoneDev;double zone0Lo,zone0Hi;V6PublicResult last;Stat sFrame,sProc,sErr,sCapture,sDetect,sInput,sLock;
}Live;

static void reset_prev(void){g_prevValid=0;g_prevLen=0;}
static int read_roi(Live*L,int dedup,int*changed,V6PublicResult*r){
    int w=L->roi[2],h=L->roi[3];size_t len=(size_t)w*h*4;double cap0=now_s();const u8*img=cap_full(L->roi[0],L->roi[1],w,h);g_lastCapMs=1000*(now_s()-cap0);*changed=1;memset(r,0,sizeof *r);
    if(!img||is_black(img,(size_t)w*h))return 0;
    if(dedup){if(g_prevValid&&g_prevLen==len&&memcmp(g_prev,img,len)==0){*changed=0;return 0;}u8*p=(u8*)realloc(g_prev,len);if(!p)return 0;g_prev=p;memcpy(g_prev,img,len);g_prevLen=len;g_prevValid=1;}
    const u8*use=img;int W=w,H=h;
    if(L->horiz){if(g_transCap<len){u8*p=(u8*)realloc(g_trans,len);if(!p)return 0;g_trans=p;g_transCap=len;}transpose_bgra(img,w,h,g_trans);use=g_trans;W=h;H=w;}
    double det0=now_s();int ok=v6_public_detect(use,W,H,r);g_lastDetectMs=1000*(now_s()-det0);return ok;
}

static void set_roi_from_result(Live*L,const V6PublicResult*r,int win[4],int scale){
    int bx0=(int)floor(r->x0*scale),bx1=(int)ceil(r->x1*scale),by0=(int)floor(r->y0*scale),by1=(int)ceil(r->y1*scale);
    if(L->horiz){int t=bx0;bx0=by0;by0=t;t=bx1;bx1=by1;by1=t;}
    int padx=v6dmax(10,(bx1-bx0+1)*1.5),pady=v6dmax(18,(by1-by0+1)*0.18);
    int x0=v6dmax(0,bx0-padx),x1=v6dmin(win[2]-1,bx1+padx),y0=v6dmax(0,by0-pady),y1=v6dmin(win[3]-1,by1+pady);
    L->roi[0]=win[0]+(int)x0;L->roi[1]=win[1]+(int)y0;L->roi[2]=(int)(x1-x0+1);L->roi[3]=(int)(y1-y0+1);L->haveRoi=1;reset_prev();
}
static void round_start(Live*L,double tc,const V6PublicResult*r){
    if(L->nRound%5==0)v6_agent_start_match(L->ag);
    L->phase=1;L->nRound++;L->tRound0=tc;L->tLost=-1;L->tNoBar=-1;L->tLastSample=-1;L->prevNeedle=-1;L->settled=-1;L->zoneDev=0;L->haveZone0=0;
    v6_agent_start_round(L->ag);reset_prev();
    if(r){L->prevNeedle=r->needle_pos;L->zone0Lo=r->zone_lo;L->zone0Hi=r->zone_hi;L->haveZone0=1;v6_agent_set_zone(L->ag,r->zone_lo,r->zone_hi);}
    if(L->tSearch>=0)stat_add(&L->sLock,1000*(tc-L->tSearch));
    logdbg("Luot %d: bat dau.",L->nRound);
}
static void do_press(Live*L,double ts){
    wait_until(ts);double tPress=now_s(),input0=now_s();int safe=is_game(),inputOk=0,pressed=0;
    if(DRY){
        if(safe){L->nDry++;logmsg("Luot %d: DRY (khong bam), du dinh bam sau %.1f ms",L->nRound,1000*(ts-tPress));}
        else{L->nNoFocus++;logmsg("Luot %d: DRY, Roblox mat focus; khong bam.",L->nRound);}
        L->phase=2;L->tLost=-1;L->tPressed=tPress;L->settled=-1;L->prevNeedle=-1;reset_prev();mm_time_off();return;
    }
    if(safe){inputOk=act_down();pressed=inputOk;if(pressed)L->nPress++;}else L->nNoFocus++;
    stat_add(&L->sInput,1000*(now_s()-input0));
    if(!safe&&!L->warnedInput){logmsg("Roblox mat focus; khong bam. Bam vao cua so game roi thu lai.");L->warnedInput=1;}
    if(safe&&!inputOk&&!L->warnedInput){logmsg("SendInput that bai; khong tinh lan bam nay. Kiem tra quyen UIPI.");L->warnedInput=1;}
    double tUp=tPress+HOLD_S;int up=!pressed;double last=-1,tLastChange=tPress,pReg=-1;int stable=0;
    while(now_s()<tPress+SETTLE_S){double tn=now_s();if(!up&&tn>=tUp){act_up();up=1;}int changed=1;V6PublicResult rr;if(read_roi(L,1,&changed,&rr)&&changed){double p=rr.needle_pos;if(last<0||fabs(p-last)>=0.004){last=p;tLastChange=tn;stable=0;}else stable++;if(last>=0&&(stable>=3||tn-tLastChange>=0.08)){pReg=last;break;}}sleep_s(0.001);}
    if(!up)act_up();
    if(pressed&&pReg>=0){int inside=pReg>=L->pressLo&&pReg<=L->pressHi;if(inside)L->nHit++;v6_agent_feedback(L->ag,ts,pReg);stat_add(&L->sErr,1000*(pReg-0.5*(L->pressLo+L->pressHi)));double tau=v6_agent_tau_ms(L->ag);if(fabs(tau-L->tauSaved)>=1.0&&tPress-L->tTauSaved>=3.0){L->tauSaved=tau;L->tTauSaved=tPress;save_tau(tau);}logmsg("Luot %d: BAM | kim dung %.4f -> %s | tre %.1f ms",L->nRound,pReg,inside?"TRUNG":"TRUOT",tau);}
    else logmsg("Luot %d: %s; khong doc duoc kim dung de hoc do tre.",L->nRound,safe?"BAM/KHONG DOC":"KHONG BAM (mat focus)");
    L->phase=2;L->tLost=-1;L->tPressed=tPress;L->settled=pReg;L->prevNeedle=-1;reset_prev();mm_time_off();
}

static int search_window(Live*L,int win[4]){
    int wn=v6dmax(200,win[2]/2),hn=v6dmax(200,win[3]/2);const u8*hf=cap_half(win[0],win[1],win[2],win[3],wn,hn);V6PublicResult r;
    L->horiz=0;
    if(hf&&!is_black(hf,(size_t)wn*hn)&&v6_public_detect(hf,wn,hn,&r)){set_roi_from_result(L,&r,win,2);return 1;}
    /* A horizontal meter is transposed only for detection; normalized needle
     * and zone coordinates remain in the bar's own coordinate system. */
    if(hf&&!is_black(hf,(size_t)wn*hn)){size_t len=(size_t)wn*hn*4;if(g_transCap<len){u8*p=(u8*)realloc(g_trans,len);if(!p)return 0;g_trans=p;g_transCap=len;}transpose_bgra(hf,wn,hn,g_trans);if(v6_public_detect(g_trans,hn,wn,&r)){L->horiz=1;set_roi_from_result(L,&r,win,2);return 1;}}
    /* Full-resolution fallback for a meter lost by half-size sampling. */
    const u8*ff=cap_full(win[0],win[1],win[2],win[3]);L->horiz=0;
    if(ff&&!is_black(ff,(size_t)win[2]*win[3])&&v6_public_detect(ff,win[2],win[3],&r)){set_roi_from_result(L,&r,win,1);return 1;}
    return 0;
}

int main(int argc,char**argv){
    DRY=(argc>1&&strcmp(argv[1],"dry")==0);
    QueryPerformanceFrequency(&qpf);double tBoot=now_s();os_setup();hotkeys_init();cap_init();
    {HANDLE hin=GetStdHandle(STD_INPUT_HANDLE);DWORD mode;if(GetConsoleMode(hin,&mode))SetConsoleMode(hin,(mode&~0x40u)|0x80u);}
    SetConsoleTitleA(DRY?"FishFight bot v6 (DRY) | F10 bat/tat   F12 thoat":"FishFight bot v6 | F10 bat/tat   F12 thoat");
    char lp[MAX_PATH];log_path(lp,sizeof lp,"FishFight_log_v6.txt");g_log=fopen(lp,"a");log_path(g_tauPath,sizeof g_tauPath,"FishFight_tau_v6.txt");
    printf("FishFight bot v6 - tu bam SPACE; F10: BAT/TAT, F12: thoat\n");if(DRY)printf("CHE DO THU (DRY): chi do va in ra, KHONG bam phim.\n");printf("Log: %s\n",lp);fflush(stdout);
    logdbg("Khoi dong v6: vsync=%s refresh=%.1f Hz hi-res=%s practical=%d",g_vsyncOk?"co":"khong",g_refreshHz,g_hrTimer?"co":"khong",V6_PRACTICAL);
    logdbg("Thoi gian khoi dong den san sang: %.3f ms",1000*(now_s()-tBoot));
    Live L;memset(&L,0,sizeof L);L.ag=v6_agent_create();if(!L.ag){logmsg("Khong cap phat du du lieu agent.");return 1;}v6_agent_start_match(L.ag);L.on=1;L.tSearch=-1;L.tLost=-1;L.tNoBar=-1;L.tLastSample=-1;L.prevNeedle=-1;L.settled=-1;memset(L.lastWin,-1,sizeof L.lastWin);
    double tf=load_tau();L.tauSaved=tf;if(tf>0){v6_agent_set_tau(L.ag,tf/1000.0);logmsg("Nap do tre da hoc: %.1f ms.",tf);}
    for(;;){
        int tog,quit;poll_keys(&tog,&quit);if((tog||quit)&&g_keyEvent>=0)logdbg("Phan hoi hotkey: %.3f ms",1000*(now_s()-g_keyEvent));if(quit){logmsg("F12 -> thoat.");break;}
        if(tog){L.on=!L.on;L.haveRoi=0;L.phase=0;L.tNoBar=-1;reset_prev();mm_time_off();logmsg(L.on?"F10 -> BAT.":"F10 -> TAT.");}
        if(!L.on){mm_time_off();Sleep(V6_PRACTICAL?80:20);continue;}
        int win[4];if(!game_rect(win)){if(!L.warnedWin){logmsg("Roblox khong o truoc mat. Bam vao cua so game.");L.warnedWin=1;}L.haveRoi=0;L.phase=0;mm_time_off();Sleep(100);continue;}if(L.warnedWin){L.warnedWin=0;logmsg("Thay cua so Roblox.");}
        if(memcmp(win,L.lastWin,sizeof win)!=0){L.haveRoi=0;L.phase=0;memcpy(L.lastWin,win,sizeof win);v6_agent_start_match(L.ag);reset_prev();}
        if(!L.haveRoi){double t=now_s();if(t-L.tSearch<0.10){sleep_s(0.010);continue;}L.tSearch=t;if(search_window(&L,win)){logmsg("Thay thanh do %s; theo doi %dx%d.",L.horiz?"NGANG":"DOC",L.roi[2],L.roi[3]);}else{if(!L.warnedBlack){logmsg("Chua thay thanh do. Kiem tra cua so Roblox va che do cua so/borderless.");L.warnedBlack=1;}}continue;}
        if(L.phase==1)mm_time_on();else mm_time_off();
        double tc=L.phase==1?wait_frame():now_s();double tp0=now_s();int changed=1;V6PublicResult r;int seen=read_roi(&L,L.phase==1,&changed,&r);if(L.phase==1&&changed){stat_add(&L.sProc,1000*(now_s()-tp0));stat_add(&L.sCapture,g_lastCapMs);stat_add(&L.sDetect,g_lastDetectMs);}
        if(L.phase==0){if(seen){round_start(&L,tc,&r);}else{if(L.tNoBar<0)L.tNoBar=tc;else if(tc-L.tNoBar>1.5){L.haveRoi=0;L.tNoBar=-1;reset_prev();}sleep_s(0.010);}continue;}
        if(L.phase==2){if(seen&&changed){L.tLost=-1;if(tc-L.tPressed>0.5){if(L.settled<0)L.settled=r.needle_pos;else if(fabs(r.needle_pos-L.settled)>0.08)L.phase=0;}}else if(!seen){if(L.tLost<0)L.tLost=tc;else if(tc-L.tLost>0.4)L.phase=0;}if(L.phase==2&&tc-L.tRound0>15){L.phase=0;L.haveRoi=0;}sleep_s(0.010);continue;}
        if(!changed){if(L.tLost>=0&&tc-L.tLost>0.4)L.phase=0;if(tc-L.tRound0>ROUND_MAX){logmsg("Luot %d: het 7 s, khong bam.",L.nRound);L.nNoPress++;L.phase=2;L.tPressed=tc;L.settled=-1;}continue;}
        if(!seen){if(L.tLost<0)L.tLost=tc;else if(tc-L.tLost>0.4)L.phase=0;v6_agent_update(L.ag,tc,0,0);if(tc-L.tRound0>ROUND_MAX){L.nNoPress++;L.phase=2;L.tPressed=tc;}continue;}
        L.tLost=-1;if(L.tLastSample>=0)stat_add(&L.sFrame,1000*(tc-L.tLastSample));L.tLastSample=tc;
        int newRound=0;if(r.needle_pos>=0&&L.prevNeedle>=0&&fabs(r.needle_pos-L.prevNeedle)>0.30)newRound=1;
        if(L.haveZone0&&(fabs(r.zone_lo-L.zone0Lo)>0.06||fabs(r.zone_hi-L.zone0Hi)>0.06)){if(++L.zoneDev>=2)newRound=1;}else L.zoneDev=0;
        if(newRound){round_start(&L,tc,&r);L.last=r;continue;}
        L.last=r;v6_agent_set_zone(L.ag,r.zone_lo,r.zone_hi);if(!L.haveZone0){L.zone0Lo=r.zone_lo;L.zone0Hi=r.zone_hi;L.haveZone0=1;}L.prevNeedle=r.needle_pos;
        double ts=v6_agent_update(L.ag,tc,r.needle_pos,1);if(ts>=0){L.pressLo=r.zone_lo;L.pressHi=r.zone_hi;do_press(&L,ts);continue;}
        if(tc-L.tRound0>ROUND_MAX){logmsg("Luot %d: het 7 s, khong bam.",L.nRound);L.nNoPress++;L.phase=2;L.tPressed=tc;L.settled=-1;}
    }
    mm_time_off();logmsg("TONG KET: %d luot, bam %d, TRUNG %d, bo qua %d, mat focus %d, DRY %d",L.nRound,L.nPress,L.nHit,L.nNoPress,L.nNoFocus,L.nDry);logmsg("TAI NGUYEN: khung %.1f ms | chup %.3f ms | detector %.3f ms | xu ly %.2f ms TB, %.2f ms max | input %.3f ms | lock %.2f ms | CPU %.1f ms | WAKE(Sleep/timer) %llu",stat_q(&L.sFrame,0.5),stat_q(&L.sCapture,0.5),stat_q(&L.sDetect,0.5),L.sProc.n?L.sProc.sum/L.sProc.n:0,L.sProc.mx,stat_q(&L.sInput,0.5),stat_q(&L.sLock,0.5),process_cpu_ms(),g_wakeups);v6_agent_destroy(L.ag);if(g_log)fclose(g_log);return 0;
}
#else
int main(void){return 0;}
#endif
