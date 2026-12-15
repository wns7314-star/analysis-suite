from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk

sibling=str(Path(__file__).resolve().parents[1]/'metrology')
if sibling not in sys.path:
    sys.path.insert(0,sibling)
from suite import theme
from pair_panel import PairPanel


class Comparison:
    """두 장 겹쳐 비교 — the one screen of this tool (도구 재편 2026-12-16): two images of the same place,
    overlay, difference and the same features measured on both (pair_panel).  The many-image comparison is no
    longer offered here; its old records stay readable in the hub and the reports."""

    def __init__(self,parent,project,tool):
        self.project=project
        page=ttk.Frame(parent,padding=6);page.pack(fill='both',expand=True)
        theme.banner(page,'두 장 겹쳐 비교',project.name)
        body=ttk.Frame(page,padding=4);body.pack(fill='both',expand=True,pady=(4,0))
        self.pair=PairPanel(body,project)

    @property
    def worker(self):
        alive=[w for w in getattr(self.pair,'workers',[]) if w.is_alive()]
        return alive[0] if alive else None  # reading images: the hub keeps the tool open until it finishes

    def show_pair(self):
        self.pair.panel_shown()

    def panel_shown(self):
        self.pair.panel_shown()

    def close_panel(self):
        self.pair.close()


def build_panel(parent,project,tool):
    return Comparison(parent,project,tool)


if __name__=='__main__':
    from suite.core import Project,load_context
    root=tk.Tk();root.title('두 장 겹쳐 비교');root.geometry('1060x740');theme.apply(root)
    app=build_panel(root,Project(load_context()['project_dir']),None)
    root.protocol('WM_DELETE_WINDOW',lambda:(app.close_panel(),root.destroy()))
    root.mainloop()
