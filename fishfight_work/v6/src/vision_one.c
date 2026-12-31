#include "vision_v6.c"
#undef malloc
#undef calloc
#undef free
int main(int argc,char **argv){
 if(argc!=8){fprintf(stderr,"usage: %s raw w h x0 x1 y0 y1\n",argv[0]);return 2;}
 FILE *f=fopen(argv[1],"rb");if(!f)return 2;fseek(f,0,SEEK_END);long n=ftell(f);fseek(f,0,SEEK_SET);int w=atoi(argv[2]),h=atoi(argv[3]);unsigned char *p=(unsigned char *)malloc((size_t)n);if(fread(p,1,(size_t)n,f)!=(size_t)n)return 2;fclose(f);
 V6Image im;v6_prepare(&im,p,w,h);V6Box b={atoi(argv[4]),atoi(argv[5]),atoi(argv[6]),atoi(argv[7]),0};V6Result r;int ok=v6_analyse(&im,b,&r);
 printf("ok=%d fail_line=%d found=%d x0=%g x1=%g y0=%g y1=%g needle_y=%g zone_top=%g zone_bot=%g needle_pos=%g zone_lo=%g zone_hi=%g conf=%g score=%g\n",ok,v6_fail_line,r.found,r.x0,r.x1,r.y0,r.y1,r.needle_y,r.zone_top,r.zone_bot,r.needle_pos,r.zone_lo,r.zone_hi,r.conf,r.score);
 v6_free(&im);free(p);return 0;
}
