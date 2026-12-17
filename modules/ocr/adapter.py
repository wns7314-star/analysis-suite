from pathlib import Path
from suite.core import Project,load_context
from suite.adapters import native_window,output_callback
from display_measurement_automator_v2 import MeasurementAutomatorApp


def build(context,root):
    project=Project(context['project_dir'])
    app=MeasurementAutomatorApp(root,project_name=context["name"],output_dir=context['output_dir'],on_export=output_callback(project,'ocr',root),project_dir=context['project_dir'])
    app._add_paths([Path(p) for p in context['inputs']])
    if hasattr(root,"title"):
        root.title(f"{context['name']} · 측정값 자동 읽기")
    return app


def build_panel(parent, project, tool):
    import json
    from tkinter import ttk
    from suite import panels
    app = build(json.loads(project.context(tool).read_text("utf-8")), parent)

    def measure_selected():
        selected = app.path_tree.selection()
        if not selected:
            app.status_var.set("직접 측정할 이미지를 목록에서 선택하세요. 노란 줄은 판독 확인이 필요한 이미지입니다.")
            return
        panels.navigate("metrology", app.paths[int(selected[0])])

    app.measure_button = ttk.Button(app.actions, text="선택 이미지 직접 측정", command=measure_selected)
    app.measure_button.pack(side="left", padx=(12, 0))
    return app


if __name__=='__main__':
    window=native_window()
    build(load_context(),window)
    window.mainloop()
