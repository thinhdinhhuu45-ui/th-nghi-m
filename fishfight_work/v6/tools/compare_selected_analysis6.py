#!/usr/bin/env python3
import sys,json,cv2,numpy as np,subprocess
from pathlib import Path
W=Path(__file__).resolve().parents[2];B=W/'recovered_bench/fishbot';sys.path.insert(0,str(B));from bot import vision
N=json.loads((W/'logs_v6/native_v6_vision_sixth.json').read_text())['results'];P=json.loads((W/'logs_v6/python_reference_fixed_seed.json').read_text())['results'];lines=(W/'runs/v6_native_vision/list.txt').read_text().splitlines();binary=W/'v6/build/vision_one'
for i in map(int,sys.argv[1:]):
 p=Path(lines[i].split()[0]);w,h=map(int,lines[i].split()[1:]);gt=P[i]['gt'];x0,x1=gt['bar_x'];y0,y1=gt['bar_y'];box=(round(x0),round(x1),round(y0),round(y1));a=np.fromfile(p,np.uint8).reshape(h,w,4);im=cv2.cvtColor(a,cv2.COLOR_BGRA2BGR);mask,_=vision._hsv_mask(im);py=vision._analyse(im,box,mask);cp=subprocess.run([str(binary),str(p),str(w),str(h),*map(str,box)],capture_output=True,text=True)
 print('\nINDEX',i,p.name,'box',box,'\nPY',py,'\nC',cp.stdout.strip(),cp.stderr.strip())
