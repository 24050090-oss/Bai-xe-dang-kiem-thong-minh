import argparse
from pathlib import Path
import cv2
def main():
    p=argparse.ArgumentParser()
    p.add_argument('video'); p.add_argument('--session',required=True)
    p.add_argument('--camera',choices=['entry','parking','exit'],required=True)
    p.add_argument('--every',type=float,default=1.0)
    a=p.parse_args()
    if not a.session.replace('-','').replace('_','').isalnum() or a.every<=0: p.error('Invalid session or interval')
    out=Path('raw')/a.session/a.camera
    out.mkdir(parents=True,exist_ok=True)
    cap=cv2.VideoCapture(a.video); fps=cap.get(cv2.CAP_PROP_FPS)
    if not cap.isOpened() or fps<=0: raise RuntimeError('Cannot read video/FPS')
    step=max(1,round(fps*a.every)); i=n=0
    while True:
        ok,frame=cap.read()
        if not ok: break
        if i%step==0:
            f=out/f'{Path(a.video).stem}_{i:08d}.jpg'
            if f.exists(): raise FileExistsError(f)
            if not cv2.imwrite(str(f),frame): raise RuntimeError(f)
            n+=1
        i+=1
    cap.release(); print(f'{n} real frames -> {out}')
if __name__=='__main__': main()
