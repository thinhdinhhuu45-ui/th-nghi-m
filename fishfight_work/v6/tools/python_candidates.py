import sys,cv2,numpy as np,json
from pathlib import Path
W=Path(__file__).resolve().parents[2];B=W/'recovered_bench/fishbot';sys.path.insert(0,str(B));from bot import vision
idx=int(sys.argv[1]);N=json.loads((W/'logs_v6/native_v6_vision_sixth.json').read_text())['results'];lines=(W/'runs/v6_native_vision/list.txt').read_text().splitlines();p=Path(lines[idx].split()[0]);w,h=map(int,lines[idx].split()[1:]);a=np.fromfile(p,np.uint8).reshape(h,w,4);im=cv2.cvtColor(a,cv2.COLOR_BGRA2BGR);mask,_=vision._hsv_mask(im);gt=N[idx].get('gt');
# get GT from Python reference instead
P=json.loads((W/'logs_v6/python_reference_fixed_seed.json').read_text())['results'];gt=P[idx]['gt'];x0,x1=gt['bar_x'];y0,y1=gt['bar_y'];print('target',x0,x1,y0,y1,'shape',im.shape,'mask',mask.sum())
cs=vision._candidates(mask,min_h=10);print('components',len(cs));
for b in cs:
 if b[1]>=x0-10 and b[0]<=x1+10 and b[3]>=y0-10 and b[2]<=y1+10:print(' C',b,'dark',vision._dark_flanks(im,b),'analyse',vision._analyse(im,tuple(b),mask))
rawss=vision._strip_candidates(mask,min_h=10);print('raw strips',len(rawss));
for b in rawss:
 if b[1]>=x0-10 and b[0]<=x1+10 and b[3]>=y0-10 and b[2]<=y1+10:print(' RAW',b)
ss=vision._merge_boxes(rawss);ss=[b for b in ss if (b[3]-b[2]+1)>=4*(b[1]-b[0]+1) and (b[1]-b[0]+1)>=3];ss.sort(key=lambda b:b[3]-b[2],reverse=True);ss=[b for b in ss if vision._dark_flanks(im,b)][:40];print('strips filtered',len(ss));
for rank,b in enumerate(ss):
 if b[1]>=x0-10 and b[0]<=x1+10 and b[3]>=y0-10 and b[2]<=y1+10:print(' S',rank,b,'analyse',vision._analyse(im,tuple(b),mask))
print('detect',vision.detect(im))
