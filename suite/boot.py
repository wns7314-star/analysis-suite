import os
import sys
import traceback
from pathlib import Path
from .core import BASE,start_problem,user_dir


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
    the measurement reader's bundled example (synthetic normal/defect pairs, 도구 재편 단계 8 — the old measurement
    analysis example went with that tool) opens with its [정상]/[불량] marks and makes the comparison table.
    In each case the two-image comparison opens with two registered originals (#286).
    Writes the result to out and exits 1 when either case did not show it."""
    import shutil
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
            hub.choose_tool(next(t for t in hub.tools if t.id=='ocr'))
            root.update()
            app=hub.active.app
            example=app.load_example()
            import tag_compare
            result=tag_compare.compare(app.results,app.template)
            found[key]=dict(case=name,case_id=case.id,active_case=getattr(hub.project,'id',None),
                            status=app.status_var.get(),rows=len(app.results),
                            columns=[item.label for item in result.items],file=str(example),
                            normal=result.normal_images,defect=result.defect_images,
                            conclusion=result.items[0].conclusion if result.items else '')
            originals=Path(scratch)/f'원본 {key}'
            originals.mkdir()
            for picture in ('A_Normal.png','B_Defect.png'):
                shutil.copy2(BASE/'checks/samples/Comparison'/picture,originals/picture)
            case.add_inputs(sorted(originals.iterdir()))
            hub.choose_tool(next(t for t in hub.tools if t.id=='comparison'))
            root.update()
            pair=hub.active.app.pair
            found[key]['pair']=[p.path.name if p else None for p in (pair.a,pair.b)]
        root.destroy()
    ok=(all(v['rows']==8 and len(v['columns'])==3 and v['normal']==4 and v['defect']==4
            and v['status'].startswith('예제 · ') and v['active_case']==v['case_id']
            and set(v['pair'])=={'A_Normal.png','B_Defect.png'} for v in found.values())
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
            problem=start_problem()
            if problem:
                from tkinter import messagebox
                root.after(300,lambda:messagebox.showwarning('프로그램 폴더 확인',problem,parent=root))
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

