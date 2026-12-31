import cv2,numpy as np,subprocess,sys
from pathlib import Path
W=Path('.').resolve();idx=int(sys.argv[1]);p=next((W/'fishfight_work/runs/v6_native_vision').glob(f'{idx:05d}*'));line=next(x for x in (W/'fishfight_work/runs/v6_native_vision/list.txt').read_text().splitlines() if x.startswith(str(p)));w,h=map(int,line.split()[1:]);a=np.fromfile(p,np.uint8).reshape(h,w,4);im=cv2.cvtColor(a,cv2.COLOR_BGRA2BGR);hsv=cv2.cvtColor(im,cv2.COLOR_BGR2HSV);H,S,V=[hsv[:,:,i] for i in range(3)];out=W/'fishfight_work/runs'/f'hsv_{idx}.bin';subprocess.run([str(W/'fishfight_work/v6/build/vision_hsv'),str(p),str(w),str(h),str(out)],check=True);z=np.fromfile(out,np.float32).reshape(3,h,w);ch,cs,cv=z;cm=np.fromfile(W/'fishfight_work/runs'/f'c_mask_{idx}.bin',np.uint8).reshape(h,w).astype(bool) if (W/'fishfight_work/runs'/f'c_mask_{idx}.bin').exists() else None
if cm is None:
 cmout=W/'fishfight_work/runs'/f'c_mask_{idx}.bin';subprocess.run([str(W/'fishfight_work/v6/build/vision_mask'),str(p),str(w),str(h),str(cmout)],check=True);cm=np.fromfile(cmout,np.uint8).reshape(h,w).astype(bool)
vhi=np.percentile(V[::4,::4],97);dark=(V<max(40.,.35*vhi)).astype(np.uint8);print('image',idx,im.shape,'vhi',vhi,'dark',dark.sum(),'py/c',end=' ')
sys.path.insert(0,str(W/'fishfight_work/recovered_bench/fishbot'));from bot import vision;py,_=vision._hsv_mask(im);print(py.sum(),cm.sum(),'diff',(py!=cm).sum())
for border in [cv2.BORDER_CONSTANT,cv2.BORDER_REPLICATE,cv2.BORDER_REFLECT,cv2.BORDER_REFLECT_101]:
 nbh=cv2.boxFilter(dark,-1,(3,3),normalize=False,borderType=border);d2=dark&(nbh>=2).astype(np.uint8)
 for dborder in [cv2.BORDER_CONSTANT,cv2.BORDER_REPLICATE,cv2.BORDER_REFLECT,cv2.BORDER_REFLECT_101]:
  dil=cv2.dilate(d2,np.ones((3,3),np.uint8),borderType=dborder)
  for hsvname,hh,ss,vv in [('py',H,S,V),('c',ch,cs,cv)]:
   mask=((hh<=90)|(hh>=160))&(ss>=66.3)&(vv>=35.7)&(dil==0)
   print('box',border,'dil',dborder,hsvname,'diffC',(mask!=cm).sum(),'diffPY',(mask!=py).sum(),'count',mask.sum())
