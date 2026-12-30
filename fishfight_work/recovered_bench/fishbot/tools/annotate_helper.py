"""Ground-truth annotation helper (NOT part of the bot). Given a manual rough box per image,
compute 1-D profiles along the bar to measure: bar interior top/bottom/left/right, needle band, green zone edges.
Outputs numbers + zoomed verification crops for manual visual check."""
import cv2, numpy as np, json, sys, os
def analyze(path, box, out_png):
    im = cv2.imread(path); x0,x1,y0,y1 = box
    roi = im[y0:y1, x0:x1]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV).astype(np.float32)
    H,S,V = hsv[...,0],hsv[...,1],hsv[...,2]
    sat = (S>90)&(V>90)&((H<=40)|(H>=160)|((H>=40)&(H<=95)))  # gradient hues only (red/orange/yellow/green)
    # columns belonging to the bar interior: high fraction of saturated pixels
    colfrac = sat.mean(0); cols = np.where(colfrac>0.5)[0]
    cx0,cx1 = cols.min(), cols.max()           # interior columns (inclusive)
    inner = slice(cx0+ max(1,(cx1-cx0)//4), cx1 - max(1,(cx1-cx0)//4)+1)  # central columns
    rowsat = sat[:, inner].mean(1); rows = np.where(rowsat>0.5)[0]
    ry0, ry1 = rows.min(), rows.max()          # interior rows (inclusive) -- needle gap is inside
    Vp = np.median(V[:, inner],axis=1); Hp = np.median(H[:, inner],axis=1); Sp=np.median(S[:,inner],axis=1)
    # needle: rows inside (ry0,ry1) with low V relative to the bar brightness
    vref = np.percentile(Vp[ry0:ry1+1], 60)
    dark = (Vp < 0.55*vref)
    dark[:ry0] = False; dark[ry1+1:] = False
    # dark bands
    bands=[]; y=ry0
    while y<=ry1:
        if dark[y]:
            s=y
            while y<=ry1 and dark[y]: y+=1
            bands.append((s,y-1))
        else: y+=1
    # green zone: hue in green range with saturation
    green = (Hp>=45)&(Hp<=95)&(Sp>80); green[:ry0]=False; green[ry1+1:]=False
    gz=[]; y=ry0
    while y<=ry1:
        if green[y]:
            s=y
            while y<=ry1 and green[y]: y+=1
            gz.append((s,y-1))
        else: y+=1
    res = dict(path=path, box=box, interior_x=(int(x0+cx0),int(x0+cx1)), interior_y=(int(y0+ry0),int(y0+ry1)),
               dark_bands=[(int(y0+a),int(y0+b)) for a,b in bands], green_runs=[(int(y0+a),int(y0+b)) for a,b in gz], vref=float(vref))
    # verification crop: zoom x4 with markers
    z = 4 if roi.shape[0] < 500 else 2
    big = cv2.resize(roi, None, fx=z, fy=z, interpolation=cv2.INTER_NEAREST)
    for a,b in bands:
        cv2.line(big,(0,int((a+0.5)*z)),(big.shape[1]-1,int((a+0.5)*z)),(255,0,255),1); cv2.line(big,(0,int((b+0.5)*z)),(big.shape[1]-1,int((b+0.5)*z)),(255,0,255),1)
    for a,b in gz:
        cv2.line(big,(0,int(a*z)),(big.shape[1]-1,int(a*z)),(255,255,255),1); cv2.line(big,(0,int((b+1)*z)),(big.shape[1]-1,int((b+1)*z)),(255,255,255),1)
    cv2.line(big,(int(cx0*z),0),(int(cx0*z),big.shape[0]-1),(255,0,0),1); cv2.line(big,(int((cx1+1)*z),0),(int((cx1+1)*z),big.shape[0]-1),(255,0,0),1)
    cv2.line(big,(0,int(ry0*z)),(big.shape[1]-1,int(ry0*z)),(0,255,255),1); cv2.line(big,(0,int((ry1+1)*z)),(big.shape[1]-1,int((ry1+1)*z)),(0,255,255),1)
    cv2.imwrite(out_png, big)
    return res, Vp, Hp
if __name__=='__main__':
    boxes=json.load(open(sys.argv[1]))
    os.makedirs('data/annot_view',exist_ok=True)
    for name,box in boxes.items():
        res,Vp,Hp=analyze('data/real_raw/'+name, box, 'data/annot_view/'+name.rsplit('.',1)[0]+'.png')
        print(json.dumps(res))
