"""Load the tools' heavy libraries in the background right after the program starts.

The first time a tool was opened, the window waited while Python loaded large
libraries (statistics, charts, image processing, OCR).  On company PCs every file
is also scanned by the security program, so this took seconds per tool.  Loading
them quietly in a background thread while the user looks at the main screen makes
the first switch to each tool as fast as later ones.

It gives way to the user (이슈 #62): right after the single EXE was started for the first time the security program scans
every library as it is loaded, and doing that while the user adds files or changes images made everything slow.  The hub
pauses it at the first click or key and goes on with the rest once nothing has been pressed for a while.

Only plain library imports happen here: no Tk calls, no files written, nothing sent
anywhere.  ONNX Runtime telemetry is switched off right after it is loaded, the same
as when OCR starts.  A library that fails to load is simply skipped; the tool will
report the problem itself when it is opened.
"""
from __future__ import annotations

import atexit
import gc
import importlib
import os
import threading
import time

LIBRARIES = (
    "numpy", "PIL.Image", "PIL.ImageDraw", "openpyxl", "xlsxwriter", "cv2",
    "matplotlib", "matplotlib.figure", "matplotlib.ticker", "scipy.stats", "scipy.signal",
    "pptx", "onnxruntime", "rapidocr.main",
)

state = {"done": [], "failed": [], "finished": False}
_pause = threading.Event()


def _load():
    os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
    # Loading libraries allocates a lot; Python's cycle collector would then run on this
    # thread and could free a Tk object of the window (Tcl must only be touched by its own
    # thread).  It stays off while loading; finish() turns it back on from the window thread.
    for name in LIBRARIES:
        if name in state["done"] or name in state["failed"]:
            continue
        if _pause.is_set():
            return
        try:
            module = importlib.import_module(name)
            if name == "onnxruntime":
                disable = getattr(module, "disable_telemetry_events", None)
                if disable:
                    disable()
            state["done"].append(name)
        except Exception:
            state["failed"].append(name)
        time.sleep(0.02)  # let the window stay responsive between libraries
    state["finished"] = True


def start():
    """Start, or go on after pause(); returns the thread (None when it is running or all is loaded).  Call from the
    window thread."""
    thread = getattr(start, "thread", None)
    if state["finished"] or (thread is not None and thread.is_alive()):
        return None
    _pause.clear()
    gc.collect()  # anything already unreachable is freed here, on the window thread
    gc.disable()
    start.thread = threading.Thread(target=_load, name="tool-warmup", daemon=True)
    start.thread.start()
    return start.thread


@atexit.register
def stop():
    """The program ends: let the library being loaded finish.  Ending in the middle of one aborted the process."""
    _pause.set()
    thread = getattr(start, "thread", None)
    if thread is not None and thread.is_alive():
        thread.join(10)


def pause():
    """Stop after the library that is being loaded now."""
    _pause.set()


def finish(force=False):
    """From the window thread: once loading is done or paused, turn the cycle collector back on.

    force=True turns it back on even if loading is unusually slow.
    Returns True when finished (call again later otherwise)."""
    thread = getattr(start, "thread", None)
    if thread is None:
        return True
    if thread.is_alive() and not force:
        return False
    if not gc.isenabled():
        gc.enable()
        gc.collect()
    return True
