import tkinter as tk
from tkinter import ttk, messagebox
from .core import Project


def native_window(dnd=None):
    try:
        root=dnd.Tk() if dnd else tk.Tk()
    except (tk.TclError,RuntimeError):
        root=tk.Tk()
    style=ttk.Style(root)
    if 'vista' in style.theme_names():
        style.theme_use('vista')
    return root


def output_callback(project,tool,root):
    def record(path):
        try:
            project.record_output(tool,path)
        except Exception as exc:
            messagebox.showwarning('결과 목록 갱신',f'파일은 저장되었습니다.\n{path}\n목록 등록 중 오류가 발생했습니다.\n{exc}',parent=root)
    return record
