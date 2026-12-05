"""Shared local desktop theme for the project hub and registered Python tools.

Colours follow the Neutral theme of Astryx (Meta, MIT licence): a monochrome base, white
cards on a light grey page, near-black primary actions, and colour kept for meaning only
(blue = information, green = no difference / done, red = difference, yellow = check)."""
import tkinter as tk
from tkinter import ttk, font

# Neutral scale (Astryx neutral palette)
BG = '#f1f1f1'          # page (neutral 95)
PAPER = '#ffffff'       # cards, tables (neutral 100)
SUBTLE = '#f7f7f7'      # table headings, quiet fills
INK = '#1b1b1b'         # text, primary actions (neutral 10)
MUTED = '#5e5e5e'       # secondary text (neutral 40)
FAINT = '#919191'       # disabled text (neutral 60)
LINE = '#e2e2e2'        # card borders (neutral 90)
CONTROL = '#c6c6c6'     # control borders (neutral 80)
HOVER = '#ebebeb'
SELECTED = '#e2e2e2'
# Meaning colours (Astryx status roles)
BLUE = '#0074e2'        # information, focus
BLUE_SOFT = '#e8f2ff'
BLUE_INK = '#003978'
GREEN = '#198100'
GREEN_SOFT = '#e7f4e4'
GREEN_INK = '#00490b'
RED = '#c9303a'
RED_SOFT = '#ffeceb'
RED_INK = '#76000c'
YELLOW = '#ffce2f'
YELLOW_SOFT = '#fdf1cc'
YELLOW_INK = '#4b3900'
# Older names still used by the tools
NAVY = INK
TEAL = INK
RAIL = PAPER
RAIL_INK = INK
RAIL_MUTED = MUTED
RAIL_SELECTED = SELECTED


def font_family(widget):
    return font.nametofont("TkDefaultFont",root=widget).actual("family")


def apply(root):
    style = ttk.Style(root)
    style.theme_use('clam')
    root.configure(bg=BG)
    family = font_family(root)
    style.configure('.', background=PAPER, foreground=INK, bordercolor=LINE, troughcolor=BG,
                    lightcolor=PAPER, darkcolor=LINE, focuscolor=BLUE, font=(family, 10))
    style.configure('TFrame', background=PAPER)
    style.configure('Page.TFrame', background=BG)
    style.configure('TLabel', background=PAPER, foreground=INK)
    style.configure('Page.TLabel', background=BG, foreground=MUTED)
    style.configure('TLabelframe', background=PAPER, bordercolor=LINE, relief='solid', borderwidth=1)
    style.configure('TLabelframe.Label', background=PAPER, foreground=INK, font=(family, 10, 'bold'))
    style.configure('TButton', width=0, padding=(12, 6), background=PAPER, foreground=INK, bordercolor=CONTROL,
                    lightcolor=PAPER, darkcolor=PAPER, relief='solid', borderwidth=1)
    style.map('TButton', background=[('disabled', BG), ('pressed', SELECTED), ('active', HOVER)],
              foreground=[('disabled', FAINT)], bordercolor=[('focus', INK), ('disabled', LINE)])
    style.configure('Primary.TButton', background=INK, foreground='white', bordercolor=INK,
                    lightcolor=INK, darkcolor=INK, font=(family, 10, 'bold'))
    style.map('Primary.TButton', background=[('disabled', SELECTED), ('pressed', '#000000'), ('active', '#303030')],
              foreground=[('disabled', FAINT), ('!disabled', 'white')], bordercolor=[('disabled', SELECTED), ('!disabled', INK)])
    for name in ('TEntry', 'TCombobox', 'TSpinbox'):
        style.configure(name, padding=5, fieldbackground=PAPER, bordercolor=CONTROL, lightcolor=PAPER, darkcolor=PAPER,
                        arrowcolor=MUTED, background=PAPER)
        style.map(name, bordercolor=[('focus', BLUE)], lightcolor=[('focus', BLUE)])
    style.map('TCombobox', fieldbackground=[('readonly', PAPER)], background=[('readonly', PAPER)])
    style.configure('TCheckbutton', background=PAPER, indicatorbackground=PAPER, indicatorforeground=INK)
    style.configure('TRadiobutton', background=PAPER, indicatorbackground=PAPER, indicatorforeground=INK)
    style.configure('Treeview', background=PAPER, fieldbackground=PAPER, borderwidth=0, rowheight=30,
                    bordercolor=LINE, lightcolor=PAPER, darkcolor=PAPER)
    style.configure('Treeview.Heading', background=SUBTLE, foreground=MUTED, padding=(6, 7), relief='flat',
                    bordercolor=LINE, lightcolor=SUBTLE, darkcolor=LINE, font=(family, 9, 'bold'))
    style.map('Treeview.Heading', background=[('active', HOVER)])
    style.map('Treeview', background=[('selected', BLUE_SOFT)], foreground=[('selected', INK)])
    style.configure('Rail.Treeview', background=PAPER, fieldbackground=PAPER, foreground=INK, rowheight=38,
                    bordercolor=PAPER, lightcolor=PAPER, darkcolor=PAPER, font=(family, 10))
    style.map('Rail.Treeview', background=[('selected', SELECTED)], foreground=[('selected', INK)])
    style.configure('TNotebook', background=PAPER, borderwidth=0, tabmargins=(0, 0, 0, 0))
    style.configure('TNotebook.Tab', padding=(16, 7), background=BG, foreground=MUTED, bordercolor=LINE,
                    lightcolor=BG, darkcolor=LINE)
    style.map('TNotebook.Tab', background=[('selected', PAPER), ('active', HOVER)], foreground=[('selected', INK)],
              lightcolor=[('selected', PAPER)], font=[('selected', (family, 10, 'bold'))])
    style.configure('Horizontal.TProgressbar', background=INK, troughcolor=SELECTED, borderwidth=0,
                    lightcolor=INK, darkcolor=INK)
    style.configure('TScrollbar', background=SUBTLE, troughcolor=PAPER, bordercolor=PAPER, arrowcolor=MUTED,
                    lightcolor=SUBTLE, darkcolor=SUBTLE, gripcount=0)
    style.map('TScrollbar', background=[('active', SELECTED)])
    style.configure('Vertical.TScrollbar', arrowsize=12)
    style.configure('Horizontal.TScrollbar', arrowsize=12)
    style.configure('TPanedwindow', background=PAPER)
    style.configure('Sash', sashthickness=6, gripcount=0, background=PAPER)
    for option, value in [('background', PAPER), ('foreground', INK), ('selectBackground', BLUE_SOFT),
                          ('selectForeground', INK), ('highlightColor', BLUE), ('highlightBackground', LINE)]:
        root.option_add('*Listbox.' + option, value)


def mark(parent, rail=False, bg=None):
    """Three stacked layers: the analysis workspace mark, in the neutral scale."""
    c = tk.Canvas(parent, width=28, height=28, bg=bg or PAPER, highlightthickness=0)
    for y, color in zip((16, 11, 6), ('#b9b9b9', '#6a6a6a', INK)):
        c.create_polygon(2, y + 3, 14, y - 2, 26, y + 3, 14, y + 8, fill=color)
    return c


def banner(parent, title, case):
    """Tool title row: white card header with a hairline underneath (no coloured band)."""
    bar = tk.Frame(parent, bg=PAPER, padx=18, pady=12, highlightbackground=LINE, highlightthickness=1)
    mark(bar).pack(side='left', padx=(0, 10))
    tk.Label(bar, text=title, bg=PAPER, fg=INK, font=(font_family(parent), 15, 'bold')).pack(side='left')
    tag = tk.Label(bar, text=case[:45], bg=BG, fg=MUTED, padx=10, pady=3, font=(font_family(parent), 9))
    tag.pack(side='right')
    bar.pack(fill='x')
