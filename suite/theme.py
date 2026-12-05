"""Shared local desktop theme for the project hub and registered Python tools.

Colours follow the Neutral theme of Astryx (Meta, MIT licence): a monochrome base, white
cards on a light grey page, near-black primary actions, and colour kept for meaning only
(blue = information, green = no difference / done, red = difference, yellow = check)."""
import os
import tkinter as tk
from tkinter import ttk, font

# Light-mode tokens of three Astryx themes (palette values from the Astryx source).
# ZONE is the tinted fill that sets areas apart: side menu, title rows, table headings, tabs.
PALETTES = {
    "stone": {
        "BG": "#f0f0f7",
        "PAPER": "#ffffff",
        "SUBTLE": "#f8f8fb",
        "ZONE": "#e2e2e8",
        "INK": "#1b1b21",
        "MUTED": "#5f5f64",
        "FAINT": "#848489",
        "LINE": "#d4d3dd",
        "CONTROL": "#c6c5d0",
        "HOVER": "#e2e2e8",
        "SELECTED": "#d4d3dd",
        "ACCENT": "#25252a",
        "ACCENT_HOVER": "#3a3a42",
        "BLUE": "#516074",
        "BLUE_SOFT": "#e8f2ff",
        "BLUE_INK": "#293c56",
        "GREEN": "#354f31",
        "GREEN_SOFT": "#e7f6e5",
        "GREEN_INK": "#2d4229",
        "RED": "#603c37",
        "RED_SOFT": "#ffece9",
        "RED_INK": "#53312c",
        "YELLOW": "#524818",
        "YELLOW_SOFT": "#fdf0d3",
        "YELLOW_INK": "#443b13"
    },
    "matcha": {
        "BG": "#f0f0e0",
        "PAPER": "#ffffff",
        "SUBTLE": "#f8f8f0",
        "ZONE": "#e7ead4",
        "INK": "#21270a",
        "MUTED": "#707e46",
        "FAINT": "#92a06f",
        "LINE": "#dce3ce",
        "CONTROL": "#ced7bc",
        "HOVER": "#e7ead4",
        "SELECTED": "#dce3ce",
        "ACCENT": "#3e481d",
        "ACCENT_HOVER": "#5a6b2a",
        "BLUE": "#3a5e8c",
        "BLUE_SOFT": "#e8f2ff",
        "BLUE_INK": "#1c3659",
        "GREEN": "#4d9900",
        "GREEN_SOFT": "#defbd0",
        "GREEN_INK": "#285600",
        "RED": "#dd0000",
        "RED_SOFT": "#ffece8",
        "RED_INK": "#920000",
        "YELLOW": "#836700",
        "YELLOW_SOFT": "#fff0c8",
        "YELLOW_INK": "#4b3900"
    },
    "butter": {
        "BG": "#fdfbe4",
        "PAPER": "#ffffff",
        "SUBTLE": "#fefdf2",
        "ZONE": "#f3f2e2",
        "INK": "#15150c",
        "MUTED": "#725538",
        "FAINT": "#79786a",
        "LINE": "#e5e3d4",
        "CONTROL": "#d6d3b8",
        "HOVER": "#f3f2e2",
        "SELECTED": "#e5e3d4",
        "ACCENT": "#225bff",
        "ACCENT_HOVER": "#4278ff",
        "BLUE": "#225bff",
        "BLUE_SOFT": "#eaf1ff",
        "BLUE_INK": "#0a2ea5",
        "GREEN": "#004a05",
        "GREEN_SOFT": "#ddfadc",
        "GREEN_INK": "#004a05",
        "RED": "#821b00",
        "RED_SOFT": "#ffece7",
        "RED_INK": "#6f1400",
        "YELLOW": "#443c00",
        "YELLOW_SOFT": "#fff7c0",
        "YELLOW_INK": "#443c00"
    }
}
THEME = os.environ.get('ANALYSIS_THEME', 'butter')
if THEME not in PALETTES:
    THEME = 'butter'
globals().update(PALETTES[THEME])
# Older names still used by the tools
NAVY = ACCENT
TEAL = ACCENT
RAIL = ZONE
RAIL_INK = INK
RAIL_MUTED = MUTED
RAIL_SELECTED = ACCENT


def css_variables():
    """The same tokens for the EDS web screen."""
    names = {'BG': 'body', 'PAPER': 'card', 'SUBTLE': 'subtle', 'ZONE': 'zone', 'INK': 'ink', 'MUTED': 'muted',
             'FAINT': 'faint', 'LINE': 'line', 'CONTROL': 'control', 'HOVER': 'hover', 'SELECTED': 'selected',
             'ACCENT': 'accent', 'ACCENT_HOVER': 'accent-hover', 'BLUE': 'info', 'BLUE_SOFT': 'info-soft',
             'BLUE_INK': 'info-ink', 'GREEN': 'good', 'GREEN_SOFT': 'good-soft', 'GREEN_INK': 'good-ink',
             'RED': 'bad', 'RED_SOFT': 'bad-soft', 'RED_INK': 'bad-ink', 'YELLOW_SOFT': 'warn-soft', 'YELLOW_INK': 'warn-ink'}
    return ':root,html.suite-embedded{' + ';'.join(f'--ax-{v}:{PALETTES[THEME][k]}' for k, v in names.items()) + '}'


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
    style.configure('TLabelframe', background=PAPER, bordercolor=CONTROL, relief='solid', borderwidth=1)
    style.configure('TLabelframe.Label', background=PAPER, foreground=INK, font=(family, 10, 'bold'))
    style.configure('TButton', width=0, padding=(12, 6), background=PAPER, foreground=INK, bordercolor=CONTROL,
                    lightcolor=PAPER, darkcolor=PAPER, relief='solid', borderwidth=1)
    style.map('TButton', background=[('disabled', BG), ('pressed', SELECTED), ('active', HOVER)],
              foreground=[('disabled', FAINT)], bordercolor=[('focus', INK), ('disabled', LINE)])
    style.configure('Primary.TButton', background=ACCENT, foreground='white', bordercolor=ACCENT,
                    lightcolor=ACCENT, darkcolor=ACCENT, font=(family, 10, 'bold'))
    style.map('Primary.TButton', background=[('disabled', SELECTED), ('pressed', INK), ('active', ACCENT_HOVER)],
              foreground=[('disabled', FAINT), ('!disabled', 'white')], bordercolor=[('disabled', SELECTED), ('!disabled', ACCENT)])
    for name in ('TEntry', 'TCombobox', 'TSpinbox'):
        style.configure(name, padding=5, fieldbackground=PAPER, bordercolor=CONTROL, lightcolor=PAPER, darkcolor=PAPER,
                        arrowcolor=MUTED, background=PAPER)
        style.map(name, bordercolor=[('focus', BLUE)], lightcolor=[('focus', BLUE)])
    style.map('TCombobox', fieldbackground=[('readonly', PAPER)], background=[('readonly', PAPER)])
    style.configure('TCheckbutton', background=PAPER, indicatorbackground=PAPER, indicatorforeground=INK)
    style.configure('TRadiobutton', background=PAPER, indicatorbackground=PAPER, indicatorforeground=INK)
    style.configure('Treeview', background=PAPER, fieldbackground=PAPER, borderwidth=0, rowheight=30,
                    bordercolor=LINE, lightcolor=PAPER, darkcolor=PAPER)
    style.configure('Treeview.Heading', background=ZONE, foreground=MUTED, padding=(6, 7), relief='flat',
                    bordercolor=LINE, lightcolor=ZONE, darkcolor=LINE, font=(family, 9, 'bold'))
    style.map('Treeview.Heading', background=[('active', HOVER)])
    style.map('Treeview', background=[('selected', BLUE_SOFT)], foreground=[('selected', INK)])
    style.configure('Rail.Treeview', background=RAIL, fieldbackground=RAIL, foreground=INK, rowheight=38,
                    bordercolor=RAIL, lightcolor=RAIL, darkcolor=RAIL, font=(family, 10))
    style.map('Rail.Treeview', background=[('selected', ACCENT)], foreground=[('selected', 'white')])
    style.configure('TNotebook', background=PAPER, borderwidth=0, tabmargins=(0, 0, 0, 0))
    style.configure('TNotebook.Tab', padding=(16, 7), background=ZONE, foreground=MUTED, bordercolor=LINE,
                    lightcolor=ZONE, darkcolor=LINE)
    style.map('TNotebook.Tab', background=[('selected', PAPER), ('active', HOVER)], foreground=[('selected', INK)],
              lightcolor=[('selected', PAPER)], font=[('selected', (family, 10, 'bold'))])
    style.configure('Horizontal.TProgressbar', background=ACCENT, troughcolor=SELECTED, borderwidth=0,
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
    """Three stacked layers: the analysis workspace mark."""
    c = tk.Canvas(parent, width=28, height=28, bg=bg or (RAIL if rail else ZONE), highlightthickness=0)
    for y, color in zip((16, 11, 6), (CONTROL, MUTED, ACCENT)):
        c.create_polygon(2, y + 3, 14, y - 2, 26, y + 3, 14, y + 8, fill=color)
    return c


def banner(parent, title, case):
    """Tool title row: a tinted band so the tool area reads as its own zone."""
    bar = tk.Frame(parent, bg=ZONE, padx=18, pady=11, highlightbackground=CONTROL, highlightthickness=1)
    mark(bar).pack(side='left', padx=(0, 10))
    tk.Label(bar, text=title, bg=ZONE, fg=INK, font=(font_family(parent), 15, 'bold')).pack(side='left')
    tk.Label(bar, text=case[:45], bg=PAPER, fg=MUTED, padx=10, pady=3, font=(font_family(parent), 9)).pack(side='right')
    bar.pack(fill='x')
