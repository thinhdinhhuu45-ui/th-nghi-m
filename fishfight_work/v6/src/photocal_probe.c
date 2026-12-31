#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "photocal_v6.c"
int main(int argc,char **argv){
 if(argc!=2)return 2;FILE *f=fopen(argv[1],"rb");if(!f)return 2;
 int32_t hdr[4];if(fread(hdr,sizeof(int32_t),4,f)!=4)return 2;int n=hdr[0],na=hdr[1],nb=hdr[2],ho=hdr[3];
 float *med=malloc(3*n*4),*p80=malloc(3*n*4),*p20=malloc(3*n*4),*expected=malloc(541*4),out[3]={0,0,0};
 fread(med,4,3*n,f);fread(p80,4,3*n,f);fread(p20,4,3*n,f);fread(out,4,3,f);fread(expected,4,541,f);fclose(f);
 float *feat=malloc(541*4);pc_features(med,p80,p20,n,na,nb,ho?out:NULL,feat);PCParams p=pc_predict(feat);
 double md=0;int mi=0;for(int i=0;i<541;i++){double d=fabs((double)feat[i]-expected[i]);if(d>md){md=d;mi=i;}}
 printf("n=%d nb=%d,%d ho=%d feat_sum=%.9g expected_sum=%.9g maxdiff=%.9g at=%d c=%.9g p=%.9g\n",n,na,nb,ho,({double s=0;for(int i=0;i<541;i++)s+=feat[i];s;}),({double s=0;for(int i=0;i<541;i++)s+=expected[i];s;}),md,mi,feat[mi],expected[mi]);
 printf("C dh=%d raw=%.9g gamma=%.9g beta=%.9g kR=%.9g kB=%.9g alpha=%.9g\n",p.dh,p.dh_raw,p.gamma,p.beta,p.kR,p.kB,p.alpha);
 int shown=0;for(int i=0;i<541;i++)if(fabs(feat[i]-expected[i])>1e-5){if(shown<40)printf("feat %d (bin=%d ch=%d) c=%.9g p=%.9g diff=%.9g\n",i,i/11,i%11,feat[i],expected[i],feat[i]-expected[i]);shown++;}printf("diff_count=%d\n",shown);
 for(int b=32;b<=36;b++){printf("bin %d C ",b);for(int c=0;c<11;c++)printf("%.6g ",feat[b*11+c]);printf("P ");for(int c=0;c<11;c++)printf("%.6g ",expected[b*11+c]);printf("\n");}
 free(med);free(p80);free(p20);free(expected);free(feat);return 0;
}
