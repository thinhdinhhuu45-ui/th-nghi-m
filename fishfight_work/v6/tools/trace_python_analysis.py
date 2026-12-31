import sys,cv2,numpy as np,json
from pathlib import Path
W=Path(__file__).resolve().parents[2];B=W/'recovered_bench/fishbot';sys.path.insert(0,str(B));from bot import vision
p=next((W/'runs/v6_native_vision').glob('00000*'));a=np.fromfile(p,np.uint8).reshape(1080,1920,4);im=cv2.cvtColor(a,cv2.COLOR_BGRA2BGR);mask,_=vision._hsv_mask(im);box=(1516,1566,264,873)
watch={253,257,258,264,268,269,270,271,272,283,290,292,307,309,317,318,319,322,324,326,329,331,332,334,345,346,347,348,353,369,374,375,376,380,382,383,390,391,393,396,397,399,400,405,413,423,431,437,444,446,447,448,449,450,451,455}
def trace(frame,event,arg):
 if frame.f_code.co_name=='_analyse' and event=='line' and frame.f_lineno in watch:
  l=frame.f_locals; print('LINE',frame.f_lineno,end=' ')
  for k in ['cx0','cx1','w','top','bot','L','runs','idx','ga_','gb_','th','Lref','vA','vB','darkrow','ftop','f_top','f_bot','f_side','fside','blk','vin0','vin','sig_n','thr_d','needle','needle_band','cands','depth','a','b','nb_rel','params','zr','ga','gb','f_red','yellow','score']:
   if k in l:
    v=l[k]
    if isinstance(v,np.ndarray):v=f'array{ v.shape } min={np.nanmin(v):.4g} max={np.nanmax(v):.4g}'
    elif isinstance(v,list) and len(v)>15:v=f'list(len={len(v)}) first={v[:5]} last={v[-5:]}'
    print(f'{k}={v}',end='; ')
  print(flush=True)
 return trace
sys.settrace(trace);r=vision._analyse(im,box,mask);sys.settrace(None);print('RESULT',r)
