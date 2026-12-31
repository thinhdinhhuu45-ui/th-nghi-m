#!/usr/bin/env python3
import sys,json,cv2,numpy as np
from pathlib import Path
W=Path(__file__).resolve().parents[2]; B=W/'recovered_bench/fishbot';sys.path.insert(0,str(B))
from bot import vision
listfile=Path(sys.argv[1]);out=Path(sys.argv[2]); rows=[]
for line in listfile.read_text().splitlines():
 p=Path(line.split()[0]);w,h=map(int,line.split()[1:]); a=np.fromfile(p,dtype=np.uint8).reshape(h,w,4); im=cv2.cvtColor(a,cv2.COLOR_BGRA2BGR)
 r=vision.detect(im)
 rows.append({'file':p.name,'result':r})
out.write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n')
print(len(rows),out)
