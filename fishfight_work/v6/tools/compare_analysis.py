#!/usr/bin/env python3
import sys,json,cv2,numpy as np,subprocess
from pathlib import Path
W=Path(__file__).resolve().parents[2];B=W/'recovered_bench/fishbot';sys.path.insert(0,str(B));from bot import vision
rawdir=W/'runs/v6_native_vision'; binary=W/'v6/build/vision_one'
gts=json.loads((B/'bench/data/real_gt.json').read_text())
for line in (rawdir/'list.txt').read_text().splitlines():
 p=Path(line.split()[0]);w,h=map(int,line.split()[1:]);
 if '__ORIG__' not in p.name:continue
 src=p.name.split('__ORIG__')[1][:-4];gt=gts[src];x0,x1=gt['bar_x'];y0,y1=gt['bar_y'];box=(round(x0),round(x1),round(y0),round(y1))
 a=np.fromfile(p,np.uint8).reshape(h,w,4);im=cv2.cvtColor(a,cv2.COLOR_BGRA2BGR);mask,_=vision._hsv_mask(im);py=vision._analyse(im,box,mask)
 cmd=[str(binary),str(p),str(w),str(h),*map(str,box)];cp=subprocess.run(cmd,capture_output=True,text=True)
 print(src,'box',box,'\n PY',py,'\n C ',cp.stdout.strip(),cp.stderr.strip())
