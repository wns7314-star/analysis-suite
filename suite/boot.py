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


def launch_tool(tool_id='excel_insight'):
    """Start one tool on its own window (ExcelAutoReport.exe), without analysis cases."""
    setup_runtime()
    try:
        import importlib.util
        path=BASE/'modules'/tool_id/'panel.py'
        if str(path.parent) not in sys.path:
            sys.path.insert(0,str(path.parent))
        spec=importlib.util.spec_from_file_location(f'{tool_id}_standalone',path)
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if len(sys.argv)==3 and sys.argv[1]=='--check-launcher':
            import tkinter as tk
            from .core import write_json
            from . import theme
            root=tk.Tk()
            theme.apply(root)
            app=module.InsightApp(root)
            root.update()
            write_json(Path(sys.argv[2]),{'tool':tool_id,'title':module.TITLE,'tk':root.tk.call('info','patchlevel')})
            app.close_panel()
            root.destroy()
            return
        module.standalone(sys.argv[1:])
    except Exception:
        message=traceback.format_exc()
        folder=user_dir()
        folder.mkdir(parents=True,exist_ok=True)
        log=folder/f'{tool_id}_startup_error.txt'
        log.write_text(message,encoding='utf-8')
        if '--check-launcher' in sys.argv:
            raise
        if os.name=='nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,'엑셀 자동 분석 시작 오류\n'+str(log),'엑셀 자동 분석',16)
        else:
            raise
