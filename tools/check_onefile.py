"""The finished single EXE, used the way people get it (작업방 #292): it is started in the document system's view folder
(Documents/DCTM/view), the folder is then cleared away, and the program has to go on working.

  python tools/check_onefile.py --product AnalysisSuite --exe AnalysisSuite.exe --work <new folder outside TEMP>
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_windows import PRODUCTS, SUITE  # noqa: E402

WARNING_TITLE = "프로그램 폴더 확인"        # suite/boot.py: 'this folder may be cleared'


def need(ok, text):
    if not ok:
        raise SystemExit("ONEFILE 실패: " + text)
    print("ONEFILE ok · " + text, flush=True)


def processes(folder):
    """{pid: file} of the running programs that were started from this folder."""
    if os.name != "nt":
        return {}
    found = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-CimInstance Win32_Process | "
                            "Where-Object ExecutablePath | ForEach-Object { \"$($_.ProcessId)|$($_.ExecutablePath)\" }"],
                           capture_output=True, encoding="utf-8", check=True).stdout.splitlines()
    pairs = (line.split("|", 1) for line in found if "|" in line)
    return {int(pid): path for pid, path in pairs if Path(path).is_relative_to(folder)}


def priorities(pids):
    """The priority class of each of these processes."""
    return subprocess.run(["powershell", "-NoProfile", "-Command",
                           f"Get-Process -Id {','.join(map(str, pids))} | ForEach-Object {{ $_.PriorityClass }}"],
                          capture_output=True, encoding="utf-8", check=True).stdout.split()


def windows(pids):
    """Titles of the visible windows of these processes."""
    import ctypes
    from ctypes import wintypes
    user, titles = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(window, _):
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(window, ctypes.byref(pid))
        if pid.value in pids and user.IsWindowVisible(window):
            text = ctypes.create_unicode_buffer(300)
            user.GetWindowTextW(window, text, 300)
            if text.value:
                titles.append(text.value)
        return True

    user.EnumWindows(each, 0)
    return titles


def main(exe, product, work, runner=()):
    view = work / "Documents" / "DCTM" / "view" / "받은 파일"
    local = work / "사용자 폴더"
    local.mkdir(parents=True)
    env = dict(os.environ, LOCALAPPDATA=str(local))
    programs = local / product.name / "program"
    check = "--check-examples" if product is SUITE else "--check"

    def place(name="받음"):
        view.mkdir(parents=True, exist_ok=True)
        return Path(shutil.copy2(exe, view / f"{name}.exe"))

    def run(file, *args, env=env, low=False):
        begin = time.monotonic()
        flags = subprocess.BELOW_NORMAL_PRIORITY_CLASS if low and os.name == "nt" else 0
        code = subprocess.run([*runner, str(file), *map(str, args)], env=env, cwd=file.parent, timeout=600,
                              creationflags=flags).returncode
        return code, time.monotonic() - begin

    def program():
        folders = [p for p in programs.iterdir() if len(p.name) == 12 and (p / ".ready").read_text("utf-8").startswith(p.name)]
        need(len(folders) == 1, f"프로그램 폴더 하나: {[p.name for p in folders]}")
        return folders[0]

    # 1. the first start from the view folder, to the end of the program's own check
    out = work / "처음.json"
    code, seconds = run(place(), check, out)
    need(code == 0 and json.loads(out.read_text("utf-8"))["ok"], f"DCTM\\view에서 처음 실행 · 프로그램 자체 확인 통과 ({seconds:.0f}초)")
    folder = program()
    if product is SUITE:
        used = json.loads(out.read_text("utf-8"))["first"]["file"]
        need(Path(used).is_relative_to(folder), f"예제를 사용자 폴더의 프로그램에서 읽음: {used}")
    listed = json.loads((folder / "checks/release_files.json").read_text("utf-8"))
    need(all((folder / n).is_file() for n in listed), f"배포 파일 {len(listed)}개가 모두 있음")

    # 2. as a user: a double click, then the view folder is cleared away while the window is open
    old = [programs / f"{n:012x}" for n in (1, 2, 3)]
    for n, other in enumerate(old, 1):
        other.mkdir()
        (other / ".ready").write_text(other.name, "utf-8")
        os.utime(other / ".ready", (1_700_000_000 + n, 1_700_000_000 + n))
    code, seconds = run(place(), "--prepare-only")
    need(code == 0, f"다시 실행할 때 EXE와 프로그램 파일 전체 확인 ({seconds:.1f}초)")
    # two whole versions as left by the EXE before #295 (no list of its own): one only used, one with work saved in it
    used_only, with_work = programs / f"{10:012x}", programs / f"{11:012x}"
    for other in (used_only, with_work):
        shutil.copytree(folder, other)
        (other / ".files").unlink()
        os.utime(other / ".ready", (1_600_000_000, 1_600_000_000))
    saved = with_work / "work" / "시료 1" / "측정.xlsx"
    saved.parent.mkdir(parents=True)
    saved.write_bytes(b"measured")
    code, seconds = run(place(), low=True)       # what opens the file at the company may run at a low priority (이슈 #62)
    need(code == 0, f"다시 실행 ({seconds:.1f}초 뒤 EXE는 끝나고 프로그램만 남음)")
    need([o.exists() for o in old] == [False, False, True], "이전 버전은 바로 앞 하나만 남김")
    need(not used_only.exists(), "실제로 쓴 이전 버전도 작업이 없으면 정리함")
    need(saved.read_bytes() == b"measured" and all((with_work / n).is_file() for n in listed), "작업이 저장된 이전 버전은 그대로 둠")
    shutil.rmtree(view)
    need(not view.exists(), "프로그램이 켜진 채 view 폴더의 EXE를 지울 수 있음")
    if os.name == "nt":
        try:
            titles, end = [], time.monotonic() + 90
            while not titles and time.monotonic() < end:
                time.sleep(1)
                titles = windows(processes(folder))
            time.sleep(5)                       # the folder warning comes shortly after the window
            running = processes(folder)
            titles = windows(running)
            need(running and titles, f"EXE가 지워진 뒤에도 창이 떠 있음: {titles}")
            need(WARNING_TITLE not in titles, "폴더 경고 없음")
            levels = priorities(running)
            need(levels and set(levels) == {"Normal"}, f"낮은 우선순위로 실행해도 프로그램은 보통 우선순위: {levels}")
        finally:
            for pid in processes(folder):       # only what was started from this check's own folder
                subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
            time.sleep(2)
    out = work / "지운 뒤.json"
    code, _ = run(folder / product.exe, check, out)
    need(code == 0 and json.loads(out.read_text("utf-8"))["ok"], "EXE가 없는 상태에서 도구 열기·예제 확인 통과")

    # 3. a program file that went missing is put back by the next start
    lost = folder / next(n for n in listed if n.endswith("/panel.py"))
    before = lost.read_bytes()
    lost.unlink()
    code, seconds = run(place(), "--prepare-only")
    need(code == 0 and lost.read_bytes() == before, f"없어진 {lost.name}을 다시 채움 ({seconds:.1f}초)")

    lost.write_bytes(bytes([before[0] ^ 1]) + before[1:])          # damaged, the same length (Dot #295)
    code, seconds = run(place(), "--prepare-only")
    need(code == 0 and lost.read_bytes() == before, f"길이가 같은 채 손상된 {lost.name}을 다시 채움 ({seconds:.1f}초)")
    out = work / "복구 뒤.json"
    code, _ = run(folder / product.exe, check, out)
    need(code == 0 and json.loads(out.read_text("utf-8"))["ok"], "복구한 뒤 도구 열기·예제 확인 통과")

    # 4. a download that was cut or changed never starts — also where the program is ready
    whole = exe.stat().st_size
    for name, change in (("잘림", lambda f: f.truncate(whole - 1000)),
                         ("바뀜", lambda f: (f.seek(whole // 2), f.write(bytes(255 - b for b in f.read(1)) * 64)))):
        other = work / f"사용자 폴더 {name}"
        file = place(name)
        with file.open("r+b") as f:
            change(f)
        code, _ = run(file, check, work / "없어야 함.json", env=dict(env, LOCALAPPDATA=str(other)))
        said = (other / product.name / "실행_오류.txt").read_text("utf-8-sig")
        need(code == 1 and "다시 내려받아" in said and not (work / "없어야 함.json").exists(), f"{name} 파일은 실행하지 않고 알림")
        code, _ = run(file, "--prepare-only")
        need(code == 1 and "다시 내려받아" in (local / product.name / "실행_오류.txt").read_text("utf-8-sig"),
             f"{name} 파일은 이미 준비된 PC에서도 실행하지 않음")
    shutil.rmtree(view)
    print("ONEFILE 통과 · " + product.name)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", choices=sorted(PRODUCTS), required=True)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--runner", nargs="*", default=(), help="What starts the EXE outside Windows (mono).")
    args = parser.parse_args()
    main(args.exe.resolve(), PRODUCTS[args.product], args.work.resolve(), args.runner)
