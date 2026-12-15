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


def check_examples(root,out):
    """The installed package itself, as a user starts it: in a first case and in a second case switched to,
    '예제로 해보기' of the measurement analysis tool shows the bundled table.  Writes the result to out and exits 1
    when either case did not show it."""
    import time
    from tempfile import TemporaryDirectory
    from .core import Project,write_json
    from .ui import Hub
    found={}
    with TemporaryDirectory() as scratch:
        hub=Hub(root,Path(scratch))
        for key,name in (('first','첫 프로젝트'),('second','두 번째 프로젝트')):
            case=Project.create(scratch,name)
            hub.reload_projects(case.id)
            root.update()
            # 도구 재편(2026-12-16) 단계 1~7: 측정 데이터 분석은 메뉴에서 빠졌지만 패키지에는 남아 있음 —
            # 같은 예제(24×5)를 메뉴 없이 직접 열어 패키지 확인을 이어 감(단계 8에서 비교표 예제로 바뀜)
            hub.choose_tool(next(t for t in hub.tools if t.id=='statistics_tool'))
            root.update()
            app=hub.active.app
            app.try_example()
            end=time.monotonic()+60
            while time.monotonic()<end and (app.table is None or app.busy):
                root.update()
                time.sleep(.05)
            table=app.table
            found[key]=dict(case=name,case_id=case.id,
                            active_case=getattr(hub.project,'id',None),source=app.source.get(),status=app.status.get(),
                            columns=list(table.columns) if table else [],rows=len(table.rows) if table else 0,
                            file=(table.source or {}).get('file','') if table else '')
        root.destroy()
    ok=(all(v['rows']>0 and v['source'].startswith('예제 · ') and v['active_case']==v['case_id'] for v in found.values())
        and found['first']['case_id']!=found['second']['case_id'])
    write_json(out,dict(ok=ok,**found))
    if not ok:
        raise SystemExit(1)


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
        if len(sys.argv)==3 and sys.argv[1]=='--check-examples':
            check_examples(root,Path(sys.argv[2]))
        elif len(sys.argv)==3 and sys.argv[1]=='--check-launcher':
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
        if '--check-launcher' in sys.argv or '--check-examples' in sys.argv:
            raise
        if os.name=='nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,'통합 프로그램 시작 오류\n'+str(log),'분석 결과 통합 시스템',16)
        else:
            raise

