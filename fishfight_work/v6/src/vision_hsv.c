#include "vision_v6.c"
#undef malloc
#undef calloc
#undef free
int main(int argc,char **argv){if(argc!=5)return 2;FILE *f=fopen(argv[1],"rb");if(!f)return 2;fseek(f,0,SEEK_END);long n=ftell(f);fseek(f,0,SEEK_SET);int w=atoi(argv[2]),h=atoi(argv[3]);unsigned char *p=malloc(n);if(fread(p,1,n,f)!=(size_t)n)return 2;fclose(f);V6Image im;v6_prepare(&im,p,w,h);FILE *o=fopen(argv[4],"wb");fwrite(im.hs,sizeof(float),(size_t)w*h,o);fwrite(im.ss,sizeof(float),(size_t)w*h,o);fwrite(im.vs,sizeof(float),(size_t)w*h,o);fclose(o);v6_free(&im);free(p);return 0;}
