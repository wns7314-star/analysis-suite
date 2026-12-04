import os
import sys
import traceback
from pathlib import Path
from .core import BASE,user_dir


def setup_runtime():
    # Offline policy: ONNX Runtime (OCR) telemetry must be off in every tool process.
    # This variable covers non-Windows builds; Windows ETW events are switched off by
    # measurement_ocr_v2.disable_onnxruntime_telemetry() when the OCR engine starts.
    os.environ['ORT_DISABLE_TELEMETRY'] = '1'
    if os.name == 'nt' and (BASE/'runtime/tcl').is_dir():
        os.environ['TCL_LIBRARY'] = str(BASE/'runtime/tcl/tcl8.6')
        os.environ['TK_LIBRARY'] = str(BASE/'runtime/tcl/tk8.6')


def launch():
    setup_runtime()
    try:
        import tkinter as tk
        from .ui import Hub
        from .adapters import native_window
        try:
            from tkinterdnd2 import TkinterDnD
        except ImportError:
            TkinterDnD=None
        root=native_window(TkinterDnD)
        if len(sys.argv)==3 and sys.argv[1]=='--check-launcher':
            from tempfile import TemporaryDirectory
            from .core import write_json
            with TemporaryDirectory() as scratch:
                window=Hub(root,Path(scratch))
                root.update()
                write_json(Path(sys.argv[2]),{'tools':[t.id for t in window.tools],'tk':root.tk.call('info','patchlevel')})
                root.destroy()
        else:
            Hub(root)
            root.mainloop()
    except Exception:
        message=traceback.format_exc()
        folder=user_dir()
        folder.mkdir(parents=True,exist_ok=True)
        log=folder/'startup_error.txt'
        log.write_text(message,encoding='utf-8')
        if '--check-launcher' in sys.argv:
            raise
        if os.name=='nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,'통합 프로그램 시작 오류\n'+str(log),'분석 결과 통합 시스템',16)
        else:
            raise

