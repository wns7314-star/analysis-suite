"""Run · TAT 현황 — 분석 워크스페이스와 따로 실행하는 프로그램 (쥬드님 #277).

메모 · 열 맞추기 · 최근 파일은 도구가 분석 워크스페이스 안에 있을 때와 같은 자리(사용자 폴더/AnalysisSuite/runtat)를 그대로 쓴다.
보고용 그림과 원본 표 확인 파일은 문서/RunTAT 에 저장한다."""
import json
import os
import sys
import traceback
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path[:0] = [str(BASE), str(BASE / "runtat" / "app")]
from suite.boot import setup_runtime  # noqa: E402
from suite.core import user_dir  # noqa: E402

TITLE = "Run · TAT 현황"


def output_folder():
    return Path.home() / "Documents" / "RunTAT"


def open_window(root, out=None, store=None):
    """창 하나 = 도구 하나.  저장하지 못한 메모가 있으면 닫기 전에 묻는다."""
    from panel import RunTat
    from suite import theme
    theme.apply(root)
    root.title(TITLE)
    width, height = min(1200, root.winfo_screenwidth() - 24), min(760, root.winfo_screenheight() - 80)
    root.geometry(f"{width}x{height}")
    root.minsize(min(740, width), min(510, height))
    app = RunTat(root, out or output_folder(), store)

    def close():
        if app.may_close():
            app.close_panel()
            root.destroy()
    root.protocol("WM_DELETE_WINDOW", close)
    return app


def check(root, out):
    """설치본 확인: 예제를 읽어 첫 화면까지 나오는지 (사용자 폴더에는 쓰지 않음)."""
    import time
    from tempfile import TemporaryDirectory
    from runtat_store import Store
    with TemporaryDirectory() as scratch:
        app = open_window(root, Path(scratch) / "결과", Store(Path(scratch) / "저장"))
        app.open_example()
        end = time.monotonic() + 60
        while app.worker and time.monotonic() < end:
            root.update()
            time.sleep(.02)
        root.update()
        result = dict(ok=bool(app.rows), lots=len(app.rows), headline=app.headline.get(), tk=root.tk.call("info", "patchlevel"))
        Path(out).write_text(json.dumps(result, ensure_ascii=False), "utf-8")
        app.close_panel()
        root.destroy()
    if not result["ok"]:
        raise SystemExit(1)


def main():
    checking = len(sys.argv) == 3 and sys.argv[1] == "--check"
    try:
        setup_runtime()
        import tkinter as tk
        root = tk.Tk()
        if checking:
            check(root, sys.argv[2])
        else:
            open_window(root)
            root.mainloop()
    except Exception:
        if checking or os.name != "nt":
            raise
        log = user_dir() / "runtat" / "시작_오류.txt"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(traceback.format_exc(), encoding="utf-8")
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, f"프로그램을 시작하지 못했어요.\n{log}", TITLE, 16)


if __name__ == "__main__":
    main()
