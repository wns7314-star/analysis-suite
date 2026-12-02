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
    return app


def build_panel(parent, project, tool):
    import json
    app = build(json.loads(project.context(tool).read_text("utf-8")), parent)
    return app


if __name__=='__main__':
    window=native_window(organizer.TkinterDnD if organizer.DND_AVAILABLE else None)
    build(load_context(),window)
    window.mainloop()
