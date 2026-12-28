"""Live or video-based ALPR preview, no physical gate control."""
import argparse
from collections import defaultdict,deque,Counter
import cv2,torch
from PIL import Image
from ultralytics import YOLO
from train_ocr import OCR
from evaluate import read_plate
from plates import display
def main():
    p=argparse.ArgumentParser();p.add_argument('--source',default='0');p.add_argument('--detector',default='runs/detector/parking/weights/best.pt');p.add_argument('--ocr',default='runs/ocr/best.pt');p.add_argument('--device',default='cpu');p.add_argument('--imgsz',type=int,default=960);p.add_argument('--ocr-conf',type=float,default=.8);a=p.parse_args()
    dev='cuda:'+a.device if a.device.isdigit() else a.device
    det=YOLO(a.detector);ocr=OCR().to(dev);ocr.load_state_dict(torch.load(a.ocr,map_location=dev,weights_only=True));ocr.eval()
    cap=cv2.VideoCapture(int(a.source) if a.source.isdecimal() else a.source)
    if not cap.isOpened():raise RuntimeError('Camera/video unavailable')
    hist=defaultdict(lambda:deque(maxlen=5));last_seen={};frame_id=0
    try:
        while True:
            ok,frame=cap.read()
            if not ok:break
            frame_id+=1;im=Image.fromarray(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB))
            r=det.track(frame,persist=True,tracker='bytetrack.yaml',device=a.device,imgsz=a.imgsz,conf=.35,verbose=False)[0]
            for b in r.boxes:
                cls=int(b.cls.item());x1,y1,x2,y2=map(int,b.xyxy[0].tolist());tid=int(b.id.item()) if b.id is not None else None
                if cls==0:
                    cv2.rectangle(frame,(x1,y1),(x2,y2),(50,180,90),2);continue
                if cls not in (1,2):continue
                key,score=read_plate(ocr,im.crop((x1,y1,x2,y2)),'plate1' if cls==1 else 'plate2',dev)
                current=key if score>=a.ocr_conf else None;stable=None
                if tid is not None:
                    if frame_id-last_seen.get(tid,frame_id)>5:hist[tid].clear()
                    last_seen[tid]=frame_id;hist[tid].append(current)
                    votes=Counter(x for x in hist[tid] if x)
                    if current and votes[current]>=3 and sum(votes.values())==votes[current]:stable=current
                label=(display(stable) or ('READING '+(display(current) or ''))) if tid is not None else 'UNCONFIRMED'
                if tid is not None:label=f'#{tid} '+label
                cv2.rectangle(frame,(x1,y1),(x2,y2),(0,210,255),2);cv2.putText(frame,label,(x1,max(20,y1-5)),cv2.FONT_HERSHEY_SIMPLEX,.6,(0,210,255),2)
            for tid in list(last_seen):
                if frame_id-last_seen[tid]>90:hist.pop(tid,None);last_seen.pop(tid,None)
            cv2.imshow('Smart Parking AI - PREVIEW ONLY',frame)
            if cv2.waitKey(1)&255 in (27,ord('q')):break
    finally:cap.release();cv2.destroyAllWindows()
if __name__=='__main__':main()
