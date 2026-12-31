#include "vision_v6.c"
#undef malloc
#undef calloc
#undef free
int main(int argc,char **argv){
 if(argc<2)return 2;FILE *f=fopen(argv[1],"rb");if(!f)return 2;fseek(f,0,SEEK_END);long n=ftell(f);fseek(f,0,SEEK_SET);int w=atoi(argv[2]),h=atoi(argv[3]);unsigned char *p=malloc(n);fread(p,1,n,f);fclose(f);V6Image im;v6_prepare(&im,p,w,h);long mc=0;for(int i=0;i<w*h;i++)mc+=im.mask[i]!=0;printf("mask count %ld / %d first hsv %g %g %g mask %d\\n",mc,w*h,im.hs[0],im.ss[0],im.vs[0],im.mask[0]);int nc=0;V6Box *b=v6_components(&im,10,&nc);printf("components %d\n",nc);for(int i=0;i<nc;i++){V6Result r;int ok=v6_analyse(&im,b[i],&r);fprintf(stderr,"c%d fail_line=%d\\n",i,v6_fail_line);printf("c%d box %d %d %d %d ok=%d found=%d score=%g conf=%g\n",i,b[i].x0,b[i].x1,b[i].y0,b[i].y1,ok,r.found,r.score,r.conf);}free(b);nc=0;b=v6_strips(&im,10,&nc);printf("strips %d\n",nc);for(int i=0;i<nc;i++){V6Result r;int ok=v6_analyse(&im,b[i],&r);fprintf(stderr,"s%d fail_line=%d\\n",i,v6_fail_line);printf("s%d box %d %d %d %d ok=%d found=%d score=%g conf=%g\n",i,b[i].x0,b[i].x1,b[i].y0,b[i].y1,ok,r.found,r.score,r.conf);}free(b);v6_free(&im);free(p);return 0;
}
