from pathlib import Path
from suite.core import Project,load_context
from suite.adapters import native_window,output_callback
from display_measurement_automator_v2 import MeasurementAutomatorApp


def build(context,root):
    project=Project(context['project_dir'])
    app=MeasurementAutomatorApp(root,project_name=context["name"],output_dir=context['output_dir'],on_export=output_callback(project,'ocr',root))
    app._add_paths([Path(p) for p in context['inputs']])
    if hasattr(root,"title"):
        root.title(f"{context['name']} · FIB/SEM OCR v2.3.0")
    return app


def build_panel(parent, project, tool):
    import json
    app = build(json.loads(project.context(tool).read_text("utf-8")), parent)
    return app


if __name__=='__main__':
    window=native_window()
    build(load_context(),window)
    window.mainloop()
