"""Run · TAT 현황 프로그램.  분석 워크스페이스 · 분석 건 없이 혼자 켜진다.

메모 · 열 맞추기 · 목표는 워크스페이스 안에 있던 때와 같은 곳(runtat_store)에 두어 그대로 이어진다.
저장한 그림과 원본 표는 문서 폴더의 RunTAT에 둔다.
"""
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
for folder in (HERE.parents[1], HERE):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
from suite import theme  # noqa: E402
from suite.boot import setup_runtime, startup_failed  # noqa: E402
from suite.core import write_json  # noqa: E402
from suite.guides import GuideView  # noqa: E402

TITLE = "Run · TAT 현황"


class Folder:
    """화면이 저장할 때 쓰는 폴더 (분석 건 대신)."""

    def __init__(self, root=None):
        self.root = Path(root) if root else Path.home() / "Documents" / "RunTAT"

    def output_dir(self, _tool):
        self.root.mkdir(parents=True, exist_ok=True)
        return self.root


class Program:
    def __init__(self, root, folder=None, store=None):
        from panel import RunTat
        self.root, self.guide = root, None
        root.title(TITLE)
        width, height = min(1180, root.winfo_screenwidth() - 24), min(780, root.winfo_screenheight() - 80)
        root.geometry(f"{width}x{height}")
        root.minsize(min(860, width), min(540, height))
        theme.apply(root)
        self.app = RunTat(root, folder or Folder(), store)
        ttk.Button(self.app.buttons["파일 열기"].master, text="사용법", command=self.show_guide, padding=(8, 5)).pack(side="right")
        root.protocol("WM_DELETE_WINDOW", self.close)

    def show_guide(self):
        if self.guide and self.guide.winfo_exists():
            self.guide.lift()
            return
        self.guide = window = tk.Toplevel(self.root)
        window.title(f"{TITLE} 사용법")
        window.geometry("760x620")
        view = GuideView(window, window.destroy)
        view.back.configure(text="닫기")
        view.selector.master.grid_remove()              # 도구가 하나뿐이라 고를 것이 없음
        view.pack(fill="both", expand=True)
        view.render(SimpleNamespace(title=TITLE, entry=HERE / "app.py",
                                    description="MES 일정 Excel을 읽어 목표 일수를 넘었거나 넘을 것 같은 LOT을 먼저 보여 줍니다."))

    def close(self):
        """저장 못 한 메모가 있고 버리지 않겠다고 하면 닫지 않는다."""
        if not self.app.may_close():
            return False
        self.app.close_panel()
        self.root.destroy()
        return True


def check(root, out):
    """설치본 확인: 예제를 열어 LOT 수와 맨 위 LOT을 적는다.  이 PC의 메모와 문서 폴더는 건드리지 않는다."""
    from runtat_store import Store
    with tempfile.TemporaryDirectory() as scratch:
        program = Program(root, Folder(Path(scratch) / "문서"), Store(Path(scratch) / "사용자"))
        app = program.app
        app.open_example()
        end = time.monotonic() + 60
        while not app.view and time.monotonic() < end:
            root.update()
            time.sleep(.02)
        found = {"lots": len(app.rows), "first": next((r.lot.lot for r in app.shown.values()), None),
                 "message": app.message.get()}
        program.close()
    write_json(out, found)
    if not found["lots"]:
        raise SystemExit(1)


def launch():
    setup_runtime()
    try:
        root = tk.Tk()
        if len(sys.argv) == 3 and sys.argv[1] == "--check":
            check(root, Path(sys.argv[2]))
        else:
            Program(root)
            root.mainloop()
    except Exception:
        startup_failed("Run · TAT 현황 시작 오류", TITLE)


if __name__ == "__main__":
    launch()
