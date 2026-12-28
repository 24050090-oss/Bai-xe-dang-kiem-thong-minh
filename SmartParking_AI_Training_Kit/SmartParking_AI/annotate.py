"""Mouse-based annotation app for local Windows/Linux with Tk."""
import json, tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from pathlib import Path
from PIL import Image, ImageTk, ImageOps
from plates import normalize
BASE=Path('raw'); ANN=Path('annotations')
class App:
    def __init__(self, root):
        self.root=root; root.title('Smart Parking — Annotation')
        self.files=sorted(p for p in BASE.rglob('*') if p.suffix.lower() in {'.jpg','.jpeg','.png'})
        if not self.files: messagebox.showerror('Dataset','Put real images in raw/session/camera first.'); root.destroy(); return
        self.index=0; self.mode=tk.StringVar(value='car'); self.boxes=[]; self.start=None
        bar=ttk.Frame(root);bar.pack(fill='x')
        for name in ('car','plate1','plate2'):
            ttk.Radiobutton(bar,text=name,value=name,variable=self.mode).pack(side='left')
        for name,func in [('Undo', self.undo),('Save',self.save),('Previous',lambda:self.go(-1)),('Next',lambda:self.go(1))]:
            ttk.Button(bar,text=name,command=func).pack(side='left')
        self.status=ttk.Label(root);self.status.pack(fill='x')
        self.canvas=tk.Canvas(root,width=1000,height=620,bg='#172033');self.canvas.pack()
        self.canvas.bind('<ButtonPress-1>', self.down);self.canvas.bind('<B1-Motion>',self.move);self.canvas.bind('<ButtonRelease-1>',self.up)
        root.protocol('WM_DELETE_WINDOW',self.close);self.load()
    def load(self):
        self.path=self.files[self.index]; self.rel=self.path.relative_to(BASE)
        self.target=ANN/self.rel.with_suffix('.json')
        self.im=Image.open(self.path).convert('RGB'); self.w,self.h=self.im.size
        self.scale=min(1000/self.w,620/self.h,1)
        self.photo=ImageTk.PhotoImage(self.im.resize((round(self.w*self.scale),round(self.h*self.scale))))
        self.boxes=json.loads(self.target.read_text(encoding='utf-8'))['objects'] if self.target.exists() else []
        self.refresh()
    def refresh(self):
        self.canvas.delete('all');self.canvas.create_image(0,0,image=self.photo,anchor='nw')
        for b in self.boxes:
            x1,y1,x2,y2=[v*self.scale for v in b['box']]
            col='#38df8e' if b['class']=='car' else '#ffe082'
            self.canvas.create_rectangle(x1,y1,x2,y2,outline=col,width=2)
            self.canvas.create_text(x1,max(8,y1-3),text=b['class']+' '+b.get('text',''),fill=col,anchor='sw')
        self.status.config(text=f'{self.index+1}/{len(self.files)} | {self.rel} | {len(self.boxes)} objects')
    def down(self,e):
        self.start=(e.x,e.y)
    def move(self,e):
        if self.start:
            self.canvas.delete('drag'); self.canvas.create_rectangle(*self.start,e.x,e.y,outline='white',tags='drag')
    def up(self,e):
        if self.start is None:return
        xx=sorted([self.start[0],e.x]);yy=sorted([self.start[1],e.y]);self.start=None
        box=[max(0,min(self.w,round(xx[0]/self.scale))),max(0,min(self.h,round(yy[0]/self.scale))),max(0,min(self.w,round(xx[1]/self.scale))),max(0,min(self.h,round(yy[1]/self.scale)))]
        if box[2]-box[0]<3 or box[3]-box[1]<3:self.refresh();return
        obj={'class':self.mode.get(),'box':box}
        if obj['class']!='car':
            hint='Enter exact characters; use / between rows, e.g. 93A/12345. Leave blank if unreadable.'
            val=simpledialog.askstring('Plate OCR',hint,parent=self.root)
            if val is None:self.refresh();return
            val=val.strip().upper()
            if val and (not normalize(val.replace('/','')) or (obj['class']=='plate2' and (val.count('/')!=1 or not all(val.split('/')))) or (obj['class']=='plate1' and '/' in val)):
                messagebox.showwarning('OCR','Unsupported or invalid plate. Leave blank; never guess.');self.refresh();return
            obj['text']=val
        self.boxes.append(obj);self.refresh()
    def undo(self):
        if self.boxes:self.boxes.pop();self.refresh()
    def save(self):
        if len(self.rel.parts)<3: messagebox.showerror('Path','Use raw/session/camera/image.jpg');return False
        self.target.parent.mkdir(parents=True,exist_ok=True)
        self.target.write_text(json.dumps({'image':self.rel.as_posix(),'group':self.rel.parts[0],'camera':self.rel.parts[1],'objects':self.boxes},ensure_ascii=False,indent=2),encoding='utf-8')
        return True
    def go(self,delta):
        if self.save(): self.index=max(0,min(len(self.files)-1,self.index+delta));self.load()
    def close(self):
        if self.save():self.root.destroy()
if __name__=='__main__':
    root=tk.Tk(); App(root);root.mainloop()
