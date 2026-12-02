"""Zoomable image plane with all geometry recorded in original pixel-centre coordinates."""
import math
import tkinter as tk
from PIL import Image,ImageTk

class ImageView(tk.Canvas):
    def __init__(self,parent,click,hover,overlay):
        super().__init__(parent,bg='#182626',highlightthickness=0,width=320,height=260,cursor='crosshair')
        self.click=click
        self.hover=hover
        self.overlay=overlay
        self.raster=None
        self.zoom=1.
        self.y_ratio=1.
        self.ox=self.oy=0.
        self.pending=None
        self.want_fit=False
        self.pan_start=None
        self.bind('<Configure>',lambda e:self.repaint())
        self.bind('<Button-1>',self.left)
        self.bind('<Motion>',self.motion)
        self.bind('<Leave>',lambda e:self.hover(None))
        self.bind('<MouseWheel>',lambda e:self.scale_at(1.35 if e.delta>0 else 1/1.35,e.x,e.y))
        self.bind('<Button-4>',lambda e:self.scale_at(1.35,e.x,e.y))
        self.bind('<Button-5>',lambda e:self.scale_at(1/1.35,e.x,e.y))
        for button in (2,3):
            self.bind(f'<Button-{button}>',self.pan)
            self.bind(f'<B{button}-Motion>',self.drag)

    def set_image(self,image):
        self.raster=image
        self.want_fit=True
        self.repaint()

    def screen(self,p):
        return (p[0]+.5)*self.zoom+self.ox,(p[1]+.5)*self.zoom*self.y_ratio+self.oy

    def raw(self,x,y):
        if self.raster is None:return None
        a,b=(x-self.ox)/self.zoom,(y-self.oy)/(self.zoom*self.y_ratio)
        w,h=self.raster.size
        if 0<=a<w and 0<=b<h:
            return max(0.,min(w-1.,a-.5)),max(0.,min(h-1.,b-.5))
        return None

    def left(self,e):
        p=self.raw(e.x,e.y)
        if p is not None:
            self.focus_set()
            self.click(p)

    def motion(self,e):
        self.hover(self.raw(e.x,e.y))

    def pan(self,e):
        self.pan_start=e.x,e.y,self.ox,self.oy

    def drag(self,e):
        if self.pan_start:
            x,y,ox,oy=self.pan_start
            self.ox,self.oy=ox+e.x-x,oy+e.y-y
            self.repaint()

    def scale_at(self,amount,x=None,y=None):
        if self.raster is None:return
        self.want_fit=False
        x=self.winfo_width()/2 if x is None else x
        y=self.winfo_height()/2 if y is None else y
        new=max(.01,min(96,self.zoom*amount))
        r=new/self.zoom
        self.ox,self.oy=x-(x-self.ox)*r,y-(y-self.oy)*r
        self.zoom=new
        self.repaint()

    def fit(self,box=None):
        if self.raster is None:return
        w,h=self.raster.size
        x0,y0,x1,y1=box or (0,0,w,h)
        cw,ch=self.winfo_width(),self.winfo_height()
        if min(cw,ch)<=2:
            self.want_fit=True
            return
        self.want_fit=False
        self.zoom=min(96,max(.005,min((cw-8)/max(1,x1-x0),(ch-8)/max(1,(y1-y0)*self.y_ratio))))
        self.ox=(cw-(x0+x1)*self.zoom)/2
        self.oy=(ch-(y0+y1)*self.zoom*self.y_ratio)/2
        self.repaint()

    def repaint(self):
        if self.pending is None:
            self.pending=self.after_idle(self.draw)

    def draw(self):
        self.pending=None
        self.delete('all')
        if self.raster is None:
            self.create_text(self.winfo_width()/2,self.winfo_height()/2,text='측정할 이미지를 추가하세요',fill='#c5d5cf')
            return
        if self.want_fit:
            self.fit()
        cw,ch=self.winfo_width(),self.winfo_height()
        if min(cw,ch)<2:return
        scale=1/self.zoom
        resample=Image.Resampling.NEAREST if self.zoom>=2 else Image.Resampling.BILINEAR
        img=self.raster.transform((cw,ch),Image.Transform.AFFINE,
                    (scale,0,-self.ox*scale,0,scale/self.y_ratio,-self.oy*scale/self.y_ratio),
                    resample=resample,fillcolor=(24,38,38))
        self.photo=ImageTk.PhotoImage(img,master=self)
        self.create_image(0,0,image=self.photo,anchor='nw')
        self.overlay()

    def shutdown(self):
        if self.pending is not None:
            self.after_cancel(self.pending)
            self.pending=None
