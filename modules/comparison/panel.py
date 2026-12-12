from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk

sibling=str(Path(__file__).resolve().parents[1]/'metrology')
if sibling not in sys.path:
    sys.path.insert(0,sibling)
from suite import theme
from group_panel import GroupPanel
from pair_panel import PairPanel


class Comparison:
    """Tab 1: many images, values by position (group_panel).  Tab 2: two images of the same
    place — overlay, difference and the same features measured on both (pair_panel)."""

    def __init__(self,parent,project,tool):
        self.project=project
        page=ttk.Frame(parent,padding=6);page.pack(fill='both',expand=True)
        theme.banner(page,'정상·불량 이미지 비교',project.name)
        self.tabs=ttk.Notebook(page);self.tabs.pack(fill='both',expand=True,pady=(4,0))
        group_tab=ttk.Frame(self.tabs,padding=4)
        pair_tab=ttk.Frame(self.tabs,padding=4)
        self.tabs.add(group_tab,text='여러 장 측정값 비교 (정상부 vs 불량부)')
        self.tabs.add(pair_tab,text='두 장 겹쳐 비교 (같은 위치)')
        self.group=GroupPanel(group_tab,project)
        self.pair=PairPanel(pair_tab,project)
        # the two-image tab picks its images from the roles set in the first tab: look again when it is shown
        self.tabs.bind('<<NotebookTabChanged>>',lambda _e:self.pair.panel_shown() if self.tabs.index('current')==1 else None)

    @property
    def worker(self):
        return self.group.worker  # reading images: the hub keeps the tool open until it finishes

    def show_pair(self):
        self.tabs.select(1)

    def panel_shown(self):
        self.pair.panel_shown()

    def close_panel(self):
        self.group.close()
        self.pair.close()


def build_panel(parent,project,tool):
    return Comparison(parent,project,tool)


if __name__=='__main__':
    from suite.core import Project,load_context
    root=tk.Tk();root.title('정상·불량 이미지 비교');root.geometry('1060x740');theme.apply(root)
    app=build_panel(root,Project(load_context()['project_dir']),None)
    root.protocol('WM_DELETE_WINDOW',lambda:(app.close_panel(),root.destroy()))
    root.mainloop()
