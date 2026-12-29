"""Mount and retain a registered tool for one analysis case."""
import gc
import importlib.util
import sys
import tkinter as tk
from tkinter import ttk
from .core import still_there


# Set by the hub: callable(tool_id, path) that switches the right-hand work area to
# another tool and opens ``path`` there.  None when a tool runs on its own.
NAVIGATOR = None


def navigate(tool_id, path=None):
    if NAVIGATOR is None:
        return False
    NAVIGATOR(tool_id, path)
    return True


def release_import_tracebacks():
    """Collect reference cycles left by importing a tool, on the main thread.

    Importing matplotlib (DIDOV charts) leaves pyparsing exceptions whose tracebacks
    form reference cycles with the hub's call frames, keeping the hub and its Tk
    variables alive.  If the garbage collector frees them later on a worker thread
    (e.g. while a chart is drawn), Tk objects are deleted off the main thread, which
    can abort Tcl ("async handler deleted by the wrong thread").  Collecting here
    frees them on the main thread.
    """
    gc.collect()


class Session:
    def __init__(self, parent, project, tool):
        self.frame = ttk.Frame(parent)
        self.frame.grid(row=0, column=0, sticky="nsew")
        self.frame.columnconfigure(0,weight=1)
        self.frame.rowconfigure(0,weight=1)
        host=self.frame
        if tool.id in ('image','ocr'):
            host=self.scrollable_host()
        self.mount=ttk.Frame(host)
        self.mount.grid(row=0,column=0,sticky="nsew")
        self.project = project
        self.tool = tool
        self.inputs = set(project.inputs())
        try:
            entry = tool.panel_entry
            key = '_analysis_panel_' + tool.id
            module = sys.modules.get(key)
            if module is None or module.__file__ != str(entry):
                directory = str(entry.parent)
                if directory not in sys.path:
                    sys.path.insert(0, directory)
                spec = importlib.util.spec_from_file_location(key, entry)
                module = importlib.util.module_from_spec(spec)
                sys.modules[key] = module
                try:
                    spec.loader.exec_module(module)
                except Exception:
                    sys.modules.pop(key, None)
                    raise
            self.app = module.build_panel(self.mount, project, tool)
            self.module = module
            release_import_tracebacks()
        except Exception:
            self.frame.destroy()
            raise

    def scrollable_host(self):
        canvas=tk.Canvas(self.frame,highlightthickness=0,borderwidth=0)
        canvas.grid(row=0,column=0,sticky="nsew")
        vertical=ttk.Scrollbar(self.frame,orient="vertical",command=canvas.yview)
        horizontal=ttk.Scrollbar(self.frame,orient="horizontal",command=canvas.xview)
        canvas.configure(yscrollcommand=vertical.set,xscrollcommand=horizontal.set)
        host=ttk.Frame(canvas)
        host.rowconfigure(0,weight=1)
        host.columnconfigure(0,weight=1)
        item=canvas.create_window(0,0,window=host,anchor="nw")
        def resize(event):
            width=max(850,event.width)
            height=max(675,event.height)
            canvas.itemconfigure(item,width=width,height=height)
            canvas.configure(scrollregion=(0,0,width,height))
            if event.width < 850:
                horizontal.grid(row=1,column=0,sticky="ew")
            else:
                horizontal.grid_remove()
            if event.height < 675:
                vertical.grid(row=0,column=1,sticky="ns")
            else:
                vertical.grid_remove()
        canvas.bind("<Configure>",resize)
        return host

    def show(self):
        self.frame.grid()
        self.frame.tkraise()
        registered=[p for p in self.project.inputs() if still_there(p)]
        current=set(registered)
        added=[p for p in registered if p not in self.inputs]
        if added and self.tool.id in ('image', 'ocr') and not self.busy():
            self.app._add_paths(self.module.image_paths(added) if self.tool.id == 'image' else added)
        if not self.busy():
            self.inputs = current
        if hasattr(self.app, 'panel_shown'):
            self.app.panel_shown()

    def hide(self):
        self.frame.grid_remove()

    def busy(self):
        worker = getattr(self.app, 'worker', None)
        if self.tool.id == 'ocr' and self.app.cancel_button.instate(['!disabled']):
            return True
        return getattr(self.app, 'is_generating', False) or (worker is not None and worker.is_alive())

    def may_close(self):
        """False: the tool still holds something it could not save and the user chose to stay."""
        ask = getattr(self.app, 'may_close', None)
        return ask is None or ask()

    def close(self, *, remember=True):
        if self.tool.id == 'image':
            if remember:
                self.app._save_current_settings()
            self.mount.after_cancel(self.app._poll_timer)
        if hasattr(self.app, 'close_panel'):
            self.app.close_panel()
        self.frame.destroy()

def detail_page(content, title):
    """Temporarily replace a tool's primary controls, preserving their values."""
    host=content.master
    content.grid_remove()
    page=ttk.Frame(host)
    page.grid(row=0,column=0,sticky="nsew")
    page.tkraise()
    from .theme import banner
    banner(page,title,'')
    def restore(event):
        if event.widget is page and content.winfo_exists():
            content.grid()
    page.bind('<Destroy>',restore)
    return page
