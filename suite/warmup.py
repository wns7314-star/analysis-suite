"""Load the tools' heavy libraries in the background right after the program starts.

The first time a tool was opened, the window waited while Python loaded large
libraries (statistics, charts, image processing, OCR).  On company PCs every file
is also scanned by the security program, so this took seconds per tool.  Loading
them quietly in a background thread while the user looks at the main screen makes
the first switch to each tool as fast as later ones.

Only plain library imports happen here: no Tk calls, no files written, nothing sent
anywhere.  ONNX Runtime telemetry is switched off right after it is loaded, the same
as when OCR starts.  A library that fails to load is simply skipped; the tool will
report the problem itself when it is opened.
"""
from __future__ import annotations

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

state = {"done": [], "failed": [], "finished": False, "input": 0.0}

# 작업방 #306·Dot #311: a library import holds Python for a moment, and clicks or keys arriving then wait.  The next
# library is loaded only once the user has left the keyboard and mouse alone this long (the window calls touch()).
IDLE = 3.0


def touch():
    """From the window thread on every click, key or wheel turn: the user is working, wait with the next library."""
    state["input"] = time.monotonic()


def _wait_for_idle():
    while time.monotonic() - state.get("input", 0.0) < IDLE:
        time.sleep(0.2)


def _load():
    os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
    # Loading libraries allocates a lot; Python's cycle collector would then run on this
    # thread and could free a Tk object of the window (Tcl must only be touched by its own
    # thread).  It stays off while loading; finish() turns it back on from the window thread.
    for name in LIBRARIES:
        _wait_for_idle()
        if start_thread_active() and gc.isenabled():
            break   # the window gave up waiting and turned the collector back on: load the rest when a tool opens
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


def start_thread_active():
    """True while start()'s thread runs (the collector was switched off for it)."""
    thread = getattr(start, "thread", None)
    return thread is not None and thread.is_alive()


def start():
    """Start once; returns the thread (or None when already started).  Call from the window thread."""
    if getattr(start, "thread", None) is not None:
        return None
    gc.collect()  # anything already unreachable is freed here, on the window thread
    gc.disable()
    start.thread = threading.Thread(target=_load, name="tool-warmup", daemon=True)
    start.thread.start()
    return start.thread


def finish(force=False):
    """From the window thread: once loading is done, turn the cycle collector back on.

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
