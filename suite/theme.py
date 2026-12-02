"""Shared local desktop theme for the project hub and registered Python tools."""
import tkinter as tk
from tkinter import ttk, font

NAVY = '#15243b'
RAIL = '#e4eee5'
RAIL_INK = '#254b3d'
RAIL_MUTED = '#436350'
RAIL_SELECTED = '#29604b'
INK = '#172d42'
MUTED = '#52677b'
BLUE = '#1761cc'
TEAL = '#007e80'
LINE = '#cfdae4'
PAPER = '#ffffff'
BG = '#f0f5f8'


def font_family(widget):
    return font.nametofont("TkDefaultFont",root=widget).actual("family")


def apply(root):
    style = ttk.Style(root)
    style.theme_use('clam')
    root.configure(bg=BG)
    style.configure('.', background=PAPER, foreground=INK, bordercolor=LINE,
                    lightcolor=PAPER, darkcolor=LINE, focuscolor=BLUE, font=(font_family(root), 10))
    style.configure('TFrame', background=PAPER)
    style.configure('Page.TFrame', background=BG)
    style.configure('TLabel', background=PAPER, foreground=INK)
    style.configure('Page.TLabel',background=BG,foreground=MUTED)
    style.configure('TLabelframe', background=PAPER, bordercolor=LINE, relief='solid', borderwidth=1)
    style.configure('TLabelframe.Label', background=PAPER, foreground=TEAL, font=(font_family(root),10,'bold'))
    style.configure('TButton', width=0, padding=(9,5), background='#f8fafc', bordercolor=LINE, relief='flat')
    style.map('TButton', background=[('disabled','#eef1f4'),('pressed','#d4e4f9'),('active','#e7f0fb')],
              foreground=[('disabled','#6b7886')])
    style.configure('Primary.TButton', background=BLUE, foreground='white', bordercolor=BLUE, font=(font_family(root),10,'bold'))
    style.map('Primary.TButton', background=[('disabled','#e5ebf1'),('pressed','#114c9c'),('active','#144faa')],
              foreground=[('disabled','#637587'),('!disabled','white')])
    style.configure('TEntry', padding=4, fieldbackground=PAPER)
    style.configure('TCombobox', padding=4, fieldbackground=PAPER)
    style.map('TCombobox', fieldbackground=[('readonly',PAPER)])
    style.configure('Treeview', background=PAPER, fieldbackground=PAPER, borderwidth=0, rowheight=29)
    style.configure('Treeview.Heading', background='#eaf1f6', foreground='#354c61', padding=(5,6), relief='flat')
    style.map('Treeview', background=[('selected','#dbeafa')], foreground=[('selected','#123f76')])
    style.configure('Rail.Treeview', background=RAIL, fieldbackground=RAIL, foreground=RAIL_INK, rowheight=40,
                    bordercolor=RAIL, lightcolor=RAIL, darkcolor=RAIL, font=(font_family(root),10,'bold'))
    style.map('Rail.Treeview', background=[('selected',RAIL_SELECTED)], foreground=[('selected','white')])
    style.configure('TNotebook', background=BG, borderwidth=0)
    style.configure('TNotebook.Tab', padding=(15,7), background='#e8eff4', foreground=MUTED)
    style.map('TNotebook.Tab', background=[('selected',PAPER)], foreground=[('selected',BLUE)])
    style.configure('Horizontal.TProgressbar', background=TEAL, troughcolor='#e6eef3', borderwidth=0)
    for option,value in [('background',PAPER),('foreground',INK),('selectBackground','#cde4fb'),
                         ('selectForeground',INK),('highlightColor',BLUE),('highlightBackground',LINE)]:
        root.option_add('*Listbox.'+option,value)


def mark(parent, rail=False):
    c=tk.Canvas(parent,width=32,height=32,bg=RAIL if rail else NAVY,highlightthickness=0)
    colors = ('#77aa8e', '#488365', RAIL_INK) if rail else ('#43d5cd', '#66acf3', '#e2f1ff')
    for y,color in zip((17,12,7),colors):
        c.create_polygon(2,y+3,16,y-3,30,y+3,16,y+9,fill=color)
    return c


def banner(parent,title,case):
    bar=tk.Frame(parent,bg=NAVY,padx=17,pady=10)
    mark(bar).pack(side='left',padx=(0,10))
    tk.Label(bar,text=title,bg=NAVY,fg='white',font=(font_family(parent),16,'bold')).pack(side='left')
    tk.Label(bar,text=case[:45],bg=NAVY,fg='#b9dbef',font=(font_family(parent),10)).pack(side='right')
    bar.pack(fill='x')
