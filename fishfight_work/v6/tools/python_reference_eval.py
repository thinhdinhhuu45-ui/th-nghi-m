#!/usr/bin/env python3
"""Reproducible locked-Python vision reference on the same additional G2 set."""
from __future__ import annotations
import argparse, json, random, shutil, sys, time
from pathlib import Path
import cv2
W=Path(__file__).resolve().parents[2]; B=W/'recovered_bench/fishbot'; sys.path.insert(0,str(B))
from bench import augment, hash_lock, real_eval
from bot import vision

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--per-image',type=int,default=12);ap.add_argument('--seed',type=int,default=20261229);ap.add_argument('--out',type=Path,required=True);a=ap.parse_args()
 lock0=hash_lock.verify();run=W/'runs'/'v6_python_reference';shutil.rmtree(run,ignore_errors=True);(run/'distorted').mkdir(parents=True)
 gts=json.loads((B/'bench/data/real_gt.json').read_text());rows=[];rng=random.Random(a.seed)
 def one(tag,src,img,gt=None,desc=None):
  t=time.perf_counter();r=vision.detect(img);ms=(time.perf_counter()-t)*1000
  row={'file':f'{len(rows):05d}__{tag}__{src}','src':src,'result':r,'ms':ms}
  if gt is not None:
   ok,detail=real_eval._check(r,gt);row.update(ok=bool(ok),detail=detail,description=desc or {},gt=gt)
  elif tag=='NEG':row['ok']=not r.get('found',False);row['detail']={'false_positive':bool(r.get('found',False))}
  rows.append(row)
 for src in sorted(gts):one('ORIG',src,cv2.imread(str(B/'bench/data/real'/src),cv2.IMREAD_COLOR),gts[src])
 for p in sorted((B/'bench/data/negatives').iterdir()):
  im=cv2.imread(str(p),cv2.IMREAD_COLOR)
  if im is not None:one('NEG',p.name,im)
 made=augment.make_set(str(B/'bench/data/real'),str(B/'bench/data/real_gt.json'),str(run/'distorted'),per_image=a.per_image,rng=rng)
 for fn,meta in made.items():one('G2',meta['src'],cv2.imread(str(run/'distorted'/fn),cv2.IMREAD_COLOR),meta['gt'],meta.get('desc'))
 positives=[r for r in rows if r['file'].split('__')[1]=='ORIG'];negatives=[r for r in rows if r['file'].split('__')[1]=='NEG'];distorted=[r for r in rows if r['file'].split('__')[1]=='G2']
 report={'seed':a.seed,'per_image':a.per_image,'g1':{'ok':sum(r['ok'] for r in positives),'total':len(positives),'false_positives':sum(not r['ok'] for r in negatives),'negative_total':len(negatives)},'g2':{'ok':sum(r['ok'] for r in distorted),'total':len(distorted),'rate':sum(r['ok'] for r in distorted)/len(distorted)},'results':rows,'bench_lock_before':lock0,'bench_lock_after':hash_lock.verify()}
 report['bench_unchanged']=report['bench_lock_before']==report['bench_lock_after'];a.out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:report[k] for k in ('g1','g2','bench_unchanged')}));return 0
if __name__=='__main__':raise SystemExit(main())
