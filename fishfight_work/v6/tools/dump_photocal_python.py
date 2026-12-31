import sys,cv2,numpy as np
from pathlib import Path
W=Path(__file__).resolve().parents[2];B=W/'recovered_bench/fishbot';sys.path.insert(0,str(B));from bot import vision,photocal
idx=int(sys.argv[1]);box=tuple(map(int,sys.argv[2:6]));lines=(W/'runs/v6_native_vision/list.txt').read_text().splitlines();p=Path(lines[idx].split()[0]);w,h=map(int,lines[idx].split()[1:]);a=np.fromfile(p,np.uint8).reshape(h,w,4);im=cv2.cvtColor(a,cv2.COLOR_BGRA2BGR);mask,_=vision._hsv_mask(im);saved={}
def trace(frame,event,arg):
 if frame.f_code.co_name=='_analyse' and event=='line' and frame.f_lineno==391:
  l=frame.f_locals
  for k in ['med','p80','p20']:
   saved[k]=np.asarray(l[k],np.float32)
  nb=l.get('nb_rel');saved['nb']=np.array(nb if nb is not None else (-1,-1),np.int32)
  ol=l.get('outline_col');saved['outline']=np.asarray(ol if ol is not None else [0,0,0],np.float32);saved['has_outline']=np.array([ol is not None],np.int32)
  feat=photocal.features(l['med'],l['p80'],l['p20'],nb,ol);saved['feat']=feat
  print('PY params',photocal.predict(feat),'n',len(l['med']),'nb',nb,'outline',ol,'feat_sum',float(feat.sum()),'feat_nonzero',np.count_nonzero(feat))
 return trace
sys.settrace(trace);r=vision._analyse(im,box,mask);sys.settrace(None);print('PY result',r)
out=W/'runs'/f'py_photocal_{idx}.npz';np.savez(out,**saved);print('saved',out)
