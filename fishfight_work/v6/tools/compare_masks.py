import sys,cv2,numpy as np,json,subprocess
from pathlib import Path
W=Path(__file__).resolve().parents[2];B=W/'recovered_bench/fishbot';sys.path.insert(0,str(B));from bot import vision
N=json.loads((W/'logs_v6/native_v6_vision_fifth.json').read_text())['results'];P=json.loads((W/'logs_v6/python_reference_fixed_seed.json').read_text())['results'];lines=(W/'runs/v6_native_vision/list.txt').read_text().splitlines()
for i in map(int,sys.argv[1:]):
 p=Path(lines[i].split()[0]);w,h=map(int,lines[i].split()[1:]);a=np.fromfile(p,np.uint8).reshape(h,w,4);im=cv2.cvtColor(a,cv2.COLOR_BGRA2BGR);py,_=vision._hsv_mask(im);out=W/'runs'/f'c_mask_{i}.bin';subprocess.run([str(W/'v6/build/vision_mask'),str(p),str(w),str(h),str(out)],check=True);cm=np.fromfile(out,np.uint8).reshape(h,w).astype(bool);d=cm!=py
 print(i,p.name,'shape',im.shape,'py',py.sum(),'c',cm.sum(),'diff',d.sum(),'c_only',(cm&~py).sum(),'py_only',(py&~cm).sum())
 # save diff visualization data summary rows/cols
 if d.any():
  ys,xs=np.where(d);print(' diff bbox',xs.min(),xs.max(),ys.min(),ys.max(),'samples',list(zip(xs[:10],ys[:10],cm[ys[:10],xs[:10]],py[ys[:10],xs[:10]])))
