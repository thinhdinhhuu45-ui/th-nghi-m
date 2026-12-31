#include "vision_v6.c"
#include <time.h>
static double v6_now(void){struct timespec ts;clock_gettime(CLOCK_MONOTONIC,&ts);return ts.tv_sec+ts.tv_nsec*1e-9;}
int main(int argc,char **argv){
    if(argc!=3){fprintf(stderr,"usage: %s vis list\n",argv[0]);return 2;}
    FILE *f=fopen(argv[2],"r");if(!f)return 2;char line[4096];
    while(fgets(line,sizeof line,f)){
        char path[4000];int w,h;if(sscanf(line,"%3999s %d %d",path,&w,&h)!=3)continue;
        FILE *fi=fopen(path,"rb");if(!fi)continue;unsigned char *im=(unsigned char *)malloc((size_t)w*h*4);if(!im){fclose(fi);continue;}
        size_t got=fread(im,1,(size_t)w*h*4,fi);fclose(fi);if(got!=(size_t)w*h*4){free(im);continue;}
        const char *name=strrchr(path,'/');name=name?name+1:path;double t0=v6_now();V6Result r;v6_detect(im,w,h,&r);double ms=(v6_now()-t0)*1000;
        if(!r.found)printf("%s NOTFOUND find_ms=%.3f\n",name,ms);
        else printf("%s VERT box=%d,%d,%d,%d needle=%.9g zlo=%.9g zhi=%.9g top=%d bot=%d L=%d cols=%d,%d gain=1.00/1.00 find_ms=%.3f meas_ms=%.3f full_x0=%.9g full_x1=%.9g full_y0=%.9g full_y1=%.9g full_needle_y=%.9g full_zone_top=%.9g full_zone_bot=%.9g full_conf=%.9g full_score=%.9g\n",
                    name,(int)r.x0,(int)r.x1,(int)r.y0,(int)r.y1,r.needle_pos,r.zone_lo,r.zone_hi,(int)r.y0,(int)r.y1,(int)(r.y1-r.y0),(int)r.x0,(int)r.x1,ms,ms,
                    r.x0,r.x1,r.y0,r.y1,r.needle_y,r.zone_top,r.zone_bot,r.conf,r.score);
        free(im);
    }
    fclose(f);return 0;
}
