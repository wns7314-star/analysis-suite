from pathlib import Path
from suite.core import Project, load_context
from suite.adapters import native_window,output_callback
import excel_image_organizer_final_ux as organizer


def image_paths(inputs):
    images=[]
    for raw in inputs:
        p=Path(raw)
        if p.suffix.lower() in {'.csv','.tsv','.txt','.json','.xlsx','.html','.pdf'}:
            try:
                with organizer.Image.open(p):
                    pass
            except (OSError,ValueError):
                continue
        images.append(p)
    return images


def build(context,root):
    project=Project(context['project_dir'])
    settings=project.folder/'.analysis'/'image_settings.json'
    # Retain the user's size preferences, then isolate settings for this case.
    previous=organizer.load_settings()
    if previous and not settings.exists():
        organizer.save_settings(previous,settings)
    app=organizer.ImageOrganizerApp(root,settings_file=settings,project_name=context["name"],on_export=output_callback(project,'image',root))
    app.output_dir.set(context['output_dir'])
    images=image_paths(context['inputs'])
    app._add_paths(images)
    if images:
        app.last_source_dir=str(images[0].parent)
        app.status_text.set(f'분석 건에서 이미지 {len(images)}개를 불러왔습니다.')
    if hasattr(root,"title"):
        root.title(f"{context['name']} · {organizer.APP_TITLE}")
    attach_measurements(app,project)
    return app


def attach_measurements(app,project):
    """Optional: put OCR / direct-measurement values next to each photo in the same workbook.

    The callbacks hold only a weak reference to the app.  A strong one would make
    app -> callback -> app a reference cycle, so the Tk variables would be freed later
    by the cyclic garbage collector, possibly on a worker thread, which Tcl does not
    allow ("Tcl_AsyncDelete: async handler deleted by the wrong thread").
    """
    import tkinter as tk
    import weakref
    from tkinter import ttk
    from suite import case_results
    app.with_values=tk.BooleanVar(app.root,value=False)
    row=ttk.Frame(app.output_frame)
    row.grid(row=5,column=0,columnspan=3,sticky='w',pady=(10,0))
    app.values_check=ttk.Checkbutton(row,text='사진 옆에 측정값 함께 넣기',variable=app.with_values)
    app.values_check.pack(side='left')
    app.values_hint=ttk.Label(row,foreground='#52677b')
    app.values_hint.pack(side='left',padx=(8,0))
    owner=weakref.ref(app)

    def refresh():
        current=owner()
        if current is None:
            return
        try:
            with case_results.for_screen():   # only the hint; the workbook itself checks every original again
                headers,values=case_results.measurement_map(project)
        except Exception:
            headers,values=[],{}
        if headers:
            current.values_check.state(['!disabled'])
            current.values_hint.configure(text=f'저장된 측정값: 이미지 {len(values)}장 · 항목 {len(headers)}개 → ‘사진·측정값’ 시트 추가')
        else:
            current.with_values.set(False)
            current.values_check.state(['disabled'])
            current.values_hint.configure(text='저장된 측정값이 없습니다. 측정값 자동 읽기·직접 측정 결과를 저장하면 사용할 수 있습니다.')

    def extension():
        current=owner()
        if current is None or not current.with_values.get():
            return None
        try:
            width,height=organizer.validate_image_cell_size(current.image_column_width.get(),current.image_row_height.get())
        except ValueError:
            width,height=organizer.IMAGE_COLUMN_WIDTH,organizer.IMAGE_ROW_HEIGHT
        return case_results.ledger_extension(project,column_width=width,row_height=height)

    app.workbook_extension=extension
    app.panel_shown=refresh
    refresh()


def build_panel(parent, project, tool):
    import json
    app = build(json.loads(project.context(tool).read_text("utf-8")), parent)
    return app


if __name__=='__main__':
    window=native_window(organizer.TkinterDnD if organizer.DND_AVAILABLE else None)
    build(load_context(),window)
    window.mainloop()
