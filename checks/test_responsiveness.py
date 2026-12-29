"""작업방 #306·#307·#310: 단일 EXE에서 파일 추가·이미지 바꾸기 등 모든 조작이 느림 (다시 켜도 같음).

The hub's window thread must stay free for clicks and key presses:
- the main screen's 2.5 s check of the case lists (are the originals still there, which results exist) must not
  run on the window thread: on company PCs the originals often sit in a network/document-system folder where every
  existence check can take a long time, and the window froze for all of them every 2.5 s;
- EDS (a separate browser-engine process whose window is put inside ours) is no longer started hidden on its own;
  it starts when it is opened (ANALYSIS_PRELAUNCH=1 keeps the old behaviour);
- moments when the window thread was blocked are written to a small local log (반응기록.log) so a slow PC can
  tell us what was going on.
"""
from __future__ import annotations
import os
os.environ.setdefault('ANALYSIS_PRELAUNCH', '0')  # hubs in checks start EDS only when a check asks for it

import gc
import pathlib
import sys
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

BASE = Path(__file__).resolve().parents[1]
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

from suite.core import Project  # noqa: E402


class SlowFolder(unittest.TestCase):

    def setUp(self):
        # Windows closed by earlier checks go now, on this thread: a Tk variable freed on a thread that looks for files
        # waits up to 10 s for the window's thread (Windows CI 52462990307)
        gc.collect()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()     # as the case stores it: TEMP is a short 8.3 path on some PCs
        self.net = self.dir / "network"
        self.net.mkdir()
        self.paths = []
        for i in range(10):
            p = self.net / f"image_{i}.txt"
            p.write_text("x")
            self.paths.append(p)
        self.local = self.dir / "local"
        for name in ("suite.core.user_dir", "suite.ui.user_dir"):
            patcher = mock.patch(name, return_value=self.local)
            patcher.start()
            self.addCleanup(patcher.stop)

    def hub(self, case):
        from suite.ui import Hub
        root = tk.Tk()
        root.geometry("1320x850")
        hub = Hub(root, self.dir / "store")
        self.addCleanup(self.close, hub)
        hub.reload_projects(case.id)
        for _ in range(10):
            root.update()
        return root, hub

    @staticmethod
    def close(hub):
        try:
            with mock.patch("tkinter.messagebox.askyesno", return_value=True):
                hub.request_close()
        except tk.TclError:
            pass

    def slow_network(self, delay=0.1):
        real = pathlib.Path.is_file
        net = str(self.net)

        def is_file(path, *a, **k):
            if str(path).startswith(net):
                time.sleep(delay)
            return real(path, *a, **k)
        return mock.patch.object(pathlib.Path, "is_file", is_file)

    def heartbeat(self, root, seconds):
        gaps, state = [], {"last": time.perf_counter()}
        end = time.perf_counter() + seconds

        def beat():
            now = time.perf_counter()
            gaps.append(now - state["last"])
            state["last"] = now
            if now < end:
                root.after(50, beat)
        root.after(50, beat)
        while time.perf_counter() < end + 0.2:
            root.update()
            time.sleep(0.005)
        return gaps

    def pictures(self, n=8):
        from PIL import Image
        paths = []
        for i in range(n):
            p = self.net / f"사진_{i}.png"
            Image.new("L", (80, 60), 30 + i).save(p)
            paths.append(p)
        return paths

    def looks(self):
        """Counts what the window's thread asks the slow folder (existence and path look-ups)."""
        import threading
        seen, net = [], str(self.net)

        def counted(real):
            def call(path, *a, **k):
                if threading.current_thread() is threading.main_thread() and str(path).startswith(net):
                    seen.append(str(path))
                return real(path, *a, **k)
            return call
        real_file, real_resolve = pathlib.Path.is_file, pathlib.Path.resolve
        return seen, (mock.patch.object(pathlib.Path, "is_file", counted(real_file)),
                      mock.patch.object(pathlib.Path, "resolve", counted(real_resolve)))


class Responsiveness306(SlowFolder):

    def test_main_screen_checks_do_not_freeze_the_window_on_a_slow_folder(self):
        """원본 10개가 느린 폴더(확인마다 0.1초)에 있어도 2.5초마다 1초씩 멈추지 않음: 창의 50 ms 박동 최대 간격 < 300 ms."""
        case = Project.create(self.dir / "store", "느린 폴더")
        case.add_inputs(self.paths)
        root, hub = self.hub(case)
        with self.slow_network(), mock.patch.object(hub.root, "focus_displayof", return_value=root):
            gaps = self.heartbeat(root, 7)
        self.assertLess(max(gaps), 0.3, f"최대 {max(gaps):.2f}초 멈춤")

    def test_adding_a_file_does_not_look_for_every_other_original_first(self):
        """파일 하나를 넣을 때 이미 있던 원본 10개를 창 스레드에서 다시 확인하지 않음 — 그 사이 사라진 원본은 곧이어 표시."""
        case = Project.create(self.dir / "store", "파일 추가")
        case.add_inputs(self.paths)
        root, hub = self.hub(case)
        root.after_cancel(hub.poll_timer)       # only the look that follows the addition itself
        new = self.net / "new.png"
        new.write_bytes(b"x")
        with self.slow_network():
            if hub.look_timer:
                root.after_cancel(hub.look_timer)
            hub.looking = False
            hub.look_for_changes()              # a look is under way (it sees image_3 still there) …
            time.sleep(1.2)
            self.paths[3].unlink()              # … when this one goes and another is added
            start = time.perf_counter()
            hub.add_paths([new])
            took = time.perf_counter() - start
            self.assertEqual(len(hub.input_tree.get_children()), 11)
            end = time.monotonic() + 10
            while time.monotonic() < end and hub.input_tree.item("3", "values")[1] != "경로 확인":
                root.update()
                time.sleep(0.02)
        self.assertLess(took, 0.6, f"파일 1개 추가에 {took:.2f}초")
        self.assertEqual([hub.input_tree.item(i, "values")[1] for i in hub.input_tree.get_children()].count("경로 확인"), 1)
        self.assertEqual(hub.input_tree.item("3", "values")[1], "경로 확인")

    def test_opening_the_comparison_and_changing_an_image_do_not_look_for_every_original(self):
        """작업방 #315: 메인 → 두 장 겹쳐 비교 전환과 이미지 변경이 등록된 원본 전체를 다시 찾지 않음."""
        case = Project.create(self.dir / "store", "비교 전환")
        case.add_inputs(self.pictures())
        root, hub = self.hub(case)
        seen, patches = self.looks()
        with patches[0], patches[1]:
            hub.tool_tree.selection_set("comparison")
            root.update()
            app = hub.active.app
            app.show_pair()
            root.update()
            self.assertLess(len(seen), 8, f"화면을 여는 동안 {len(seen)}번 확인")
            pair = app.pair
            self.assertEqual(len(pair.files), 8)
            del seen[:]
            for n in (3, 4):
                pair.pickers["b"].current(n)
                pair.choose("b")
                root.update()
                self.assertEqual(pair.b.path, pair.files[n])
            self.assertLess(len(seen), 8, f"이미지를 바꾸는 동안 {len(seen)}번 확인")

    def test_no_tool_looks_for_every_original_again_when_it_opens(self):
        """작업방 #315: 메인에서 방금 확인한 원본 8장을 도구를 열 때 다시 찾거나 경로를 다시 풀지 않음."""
        case = Project.create(self.dir / "store", "도구 전환")
        case.add_inputs(self.pictures())
        root, hub = self.hub(case)
        for tool in ("ocr", "metrology", "image"):
            seen, patches = self.looks()
            with self.subTest(tool=tool), patches[0], patches[1]:
                hub.tool_tree.selection_set(tool)
                root.update()
                self.assertEqual(hub.active.tool.id, tool)
                self.assertLess(len(seen), 8, f"{len(seen)}번 확인")

    def test_a_role_kept_before_is_still_found(self):
        """전에 정한 역할(확정된 경로로 저장)이 그대로 보임 — 경로를 다시 풀지 않게 바꾼 뒤에도."""
        import json
        case = Project.create(self.dir / "store", "역할")
        paths = self.pictures(3)
        case.add_inputs(paths)
        kept = case.output_dir("comparison") / "두장_역할.json"
        kept.write_text(json.dumps({"schema": 1, "roles": {
            os.path.normcase(str(paths[1].resolve())): "normal", os.path.normcase(str(paths[2].resolve())): "defect"}}), "utf-8")
        root, hub = self.hub(case)
        hub.tool_tree.selection_set("comparison")
        root.update()
        app = hub.active.app
        app.show_pair()
        self.assertEqual(app.pair.file_sides(), [None, "normal", "defect"])

    def test_an_original_gone_for_a_while_is_not_listed(self):
        """‘방금 있던 파일’은 잠깐만 인정: 그 뒤에는 실제로 확인하고, 확인해서 없으면 바로 잊음."""
        from suite import core
        p = self.paths[0]
        self.assertTrue(core.look_for(p))
        p.unlink()
        self.assertTrue(core.still_there(p))
        with mock.patch.object(core.time, "monotonic", return_value=time.monotonic() + core.SEEN_FOR + 1):
            self.assertFalse(core.still_there(p))
        self.assertFalse(core.still_there(p))

    def test_a_tool_is_never_handed_an_original_that_was_just_deleted(self):
        """방금 있던 원본이라도 도구에 넘길 때는 실제로 확인: 지워진 파일은 ‘없음’으로 (이슈 #65). 느린 폴더에서도 오래 걸리지 않음."""
        import json
        import types
        case = Project.create(self.dir / "store", "방금 지움")
        case.add_inputs(self.paths)
        self.paths[3].unlink()
        with self.slow_network():
            start = time.perf_counter()
            context = json.loads(case.context(types.SimpleNamespace(id="ocr")).read_text("utf-8"))
            took = time.perf_counter() - start
        self.assertEqual(context["missing_inputs"], [str(self.paths[3].resolve())])
        self.assertEqual(len(context["inputs"]), 9)
        self.assertLess(took, 0.6)                     # one after the other: 1 s

    def test_adding_a_folder_does_not_freeze_the_window(self):
        """작업방 #315: 폴더 첨부 중에도 창이 답하고, 끝나면 모두 목록에 있음."""
        case = Project.create(self.dir / "store", "폴더 첨부")
        self.pictures(10)
        root, hub = self.hub(case)
        root.after_cancel(hub.poll_timer)
        with self.slow_network(), mock.patch("tkinter.filedialog.askdirectory", return_value=str(self.net)):
            root.after(100, hub.add_folder)
            gaps = self.heartbeat(root, 3)
        self.assertLess(max(gaps), 0.3, f"최대 {max(gaps):.2f}초 멈춤")
        self.assertEqual(len(hub.input_tree.get_children()), 10)
        self.assertIn("10개 추가", hub.status.get())
        self.assertIsNone(hub.adding)

    def test_the_lists_still_follow_changes_on_disk(self):
        """확인을 뒤에서 해도 결과는 그대로 화면에 반영: 원본이 사라지면 ‘경로 확인’, 새 결과 파일은 목록에."""
        case = Project.create(self.dir / "store", "변화 반영")
        case.add_inputs(self.paths)
        root, hub = self.hub(case)
        self.assertEqual({hub.input_tree.set(i, "status") if "status" in hub.input_tree["columns"] else
                          hub.input_tree.item(i, "values")[1] for i in hub.input_tree.get_children()}, {"등록됨"})
        self.paths[3].unlink()
        (case.output_dir("ocr") / "새결과.xlsx").write_bytes(b"x")
        with mock.patch.object(hub.root, "focus_displayof", return_value=root):
            end = time.monotonic() + 10
            while time.monotonic() < end:
                root.update()
                time.sleep(0.02)
                states = [hub.input_tree.item(i, "values")[1] for i in hub.input_tree.get_children()]
                names = [hub.result_tree.item(i, "values")[0] for i in hub.result_tree.get_children()]
                if states.count("경로 확인") == 1 and "새결과.xlsx" in names:
                    break
        self.assertEqual(states[3], "경로 확인")
        self.assertEqual(states.count("경로 확인"), 1)
        self.assertIn("새결과.xlsx", names)

    def test_a_check_started_for_one_case_is_not_shown_in_another(self):
        """확인 도중 다른 분석 건으로 바꾸면 이전 건의 목록이 새 건 화면에 나오지 않음."""
        a = Project.create(self.dir / "store", "건 A")
        a.add_inputs(self.paths)
        b = Project.create(self.dir / "store", "건 B")
        b.add_inputs(self.paths[:2])
        root, hub = self.hub(a)
        while hub.looking:                   # the look from opening the case is over: the next one is A's alone
            root.update()
            time.sleep(0.01)
        with self.slow_network(0.2), mock.patch.object(hub.root, "focus_displayof", return_value=root):
            self.paths[9].unlink()           # so that A's look has something new to show
            root.after_cancel(hub.poll_timer)
            hub._poll()                      # a check of case A starts (takes ~2 s on the slow folder)
            hub.reload_projects(b.id)
            seen = set()
            end = time.monotonic() + 5
            while time.monotonic() < end:
                root.update()
                seen.add(len(hub.input_tree.get_children()))   # never A's 10 rows, not even for a moment
                time.sleep(0.02)
        self.assertEqual(seen, {2})
        self.assertEqual(len(hub.input_tree.get_children()), 2)
        self.assertEqual(hub.project.id, b.id)

    def test_eds_is_not_started_hidden_on_its_own(self):
        """분석 건을 열어도 EDS(별도 브라우저 엔진 창)는 저절로 숨은 채 시작되지 않음."""
        case = Project.create(self.dir / "store", "EDS 자동 시작 없음")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ANALYSIS_PRELAUNCH", None)
            root, hub = self.hub(case)
            with mock.patch("suite.ui.Session") as session:
                hub.prepare_tools()
                session.assert_not_called()
            self.assertEqual(hub.prepared, {})
            os.environ["ANALYSIS_PRELAUNCH"] = "0"

    def test_eds_prelaunch_can_still_be_switched_on(self):
        case = Project.create(self.dir / "store", "EDS 미리 시작")
        root, hub = self.hub(case)
        with mock.patch.dict(os.environ, {"ANALYSIS_PRELAUNCH": "1"}), mock.patch("suite.ui.Session") as session:
            hub.prepare_tools()
        self.assertEqual(session.call_count, 1)

    def test_a_blocked_window_is_written_to_the_local_response_log(self):
        """창이 0.5초 이상 막히면 반응기록.log에 시각·길이·화면 상태가 남음 (이 PC 안에만, 원본 내용 없음)."""
        case = Project.create(self.dir / "store", "반응 기록")
        root, hub = self.hub(case)
        log = self.local / "반응기록.log"
        root.after(10, lambda: time.sleep(0.8))      # 0.5 + one beat (0.1) + room for the PC's clock
        end = time.monotonic() + 3
        while time.monotonic() < end:
            root.update()
            time.sleep(0.01)
        self.assertTrue(log.is_file(), "반응기록.log가 없음")
        text = log.read_text("utf-8")
        self.assertIn("멈춤", text)
        line = text.strip().splitlines()[-1]
        self.assertRegex(line, r"멈춤 0\.[5-9]\d*초|멈춤 [1-9]")
        self.assertIn("화면=", line)
        self.assertNotIn(str(self.net), text)

    def test_the_response_log_stays_small(self):
        from suite import ui
        case = Project.create(self.dir / "store", "기록 크기")
        root, hub = self.hub(case)
        log = self.local / "반응기록.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("x" * (ui.RESPONSE_LOG_LIMIT + 10), "utf-8")
        hub.note_stall(1.0)
        self.assertLessEqual(log.stat().st_size, ui.RESPONSE_LOG_LIMIT)
        self.assertIn("멈춤 1.0초", log.read_text("utf-8"))


class AddingInTheBackground327(SlowFolder):
    """작업방 #327 (Dot): 원본을 추가하는 동안 도구를 열거나 프로그램을 닫아도 추가한 원본을 잃지 않음."""

    def start_adding(self, name="추가 중", n=12):
        case = Project.create(self.dir / "store", name)
        paths = self.pictures(n)
        root, hub = self.hub(case)
        slow = self.slow_network(0.15)
        slow.start()
        self.addCleanup(slow.stop)
        with mock.patch("tkinter.filedialog.askdirectory", return_value=str(self.net)):
            hub.add_folder()
        self.assertTrue(hub.adding)
        return case, sorted(paths), root, hub

    def wait(self, root, condition, seconds=10):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            root.update()
            if condition():
                return
            time.sleep(0.01)
        self.fail("기다리던 상태가 되지 않음")

    def test_a_tool_chosen_meanwhile_opens_with_every_file(self):
        """12장 추가 → 곧바로 두 장 겹쳐 비교: 끝나면 저절로 열리고 12장이 모두 있으며 고른 A·B가 그 파일."""
        case, paths, root, hub = self.start_adding()
        hub.tool_tree.selection_set("comparison")
        root.update()
        self.assertIsNone(hub.active)
        self.assertIn("저절로 열립니다", hub.status.get())
        self.assertEqual(hub.next_text.get(), hub.status.get())
        gaps = self.heartbeat(root, 1)
        self.assertTrue(hub.adding)
        self.assertLess(max(gaps), 0.3)                 # still not on the window's thread
        self.wait(root, lambda: hub.active)
        self.assertEqual(hub.active.tool.id, "comparison")
        self.assertIn("12개 추가", hub.status.get())
        self.assertNotIn("추가하는 중", hub.next_text.get())
        app = hub.active.app
        app.show_pair()
        root.update()
        self.assertEqual(sorted(app.pair.files), paths)
        for side, n in (("a", 2), ("b", 9)):
            app.pair.pickers[side].current(n)
            app.pair.choose(side)
            root.update()
        self.assertEqual((app.pair.a.path, app.pair.b.path), (app.pair.files[2], app.pair.files[9]))

    def test_a_long_addition_is_not_looked_through_again_on_the_window(self):
        """추가가 오래 걸려도(확인 기억 시간보다 길게) 끝난 뒤 목록 표시와 도구 열기가 창을 멈추지 않음."""
        with mock.patch("suite.core.SEEN_FOR", 1):      # 12 files take 1.8 s: the first ones would be forgotten
            case, paths, root, hub = self.start_adding()
            seen, patches = self.looks()
            with patches[0], patches[1]:
                hub.tool_tree.selection_set("comparison")
                self.wait(root, lambda: hub.active)
        self.assertLess(len(seen), 12, f"창 스레드에서 {len(seen)}번 확인")

    def test_a_tool_opened_before_also_waits(self):
        """전에 열어 둔 비교 화면도 추가가 끝난 뒤의 목록으로 나옴."""
        case = Project.create(self.dir / "store", "열어 둔 도구")
        root, hub = self.hub(case)
        hub.tool_tree.selection_set("comparison")
        root.update()
        hub.active.app.show_pair()
        hub.show_overview()
        root.update()
        paths = self.pictures(12)
        with self.slow_network(0.15), mock.patch("tkinter.filedialog.askdirectory", return_value=str(self.net)):
            hub.add_folder()
            hub.tool_tree.selection_set("comparison")
            root.update()
            self.assertIsNone(hub.active)
            self.wait(root, lambda: hub.active)
        self.assertEqual(sorted(hub.active.app.pair.files), sorted(paths))

    def test_going_elsewhere_meanwhile_does_not_open_the_tool(self):
        """기다리는 동안 메인으로 돌아가면 화면이 저절로 바뀌지 않음. 보고서·결과 목록은 끝날 때까지 만들지 않음."""
        case, paths, root, hub = self.start_adding()
        hub.tool_tree.selection_set("comparison")
        root.update()
        hub.show_overview()
        root.update()
        with mock.patch("suite.ui.ask_report_options") as ask, mock.patch("suite.report.write_index") as index:
            hub.make_report()
            hub.save_index()
        ask.assert_not_called()
        index.assert_not_called()
        self.assertIn("추가하는 중", hub.status.get())
        self.wait(root, lambda: not hub.adding)
        root.update()
        self.assertIsNone(hub.active)
        self.assertEqual(len(hub.input_tree.get_children()), 12)

    def test_the_files_stay_with_their_case(self):
        """추가 중 다른 분석 건으로 바꿔 도구를 써도 원본은 처음 건에만 들어가고, 알림에 건 이름이 나옴."""
        other = Project.create(self.dir / "store", "다른 건")
        case, paths, root, hub = self.start_adding("처음 건")
        hub.tool_tree.selection_set("comparison")       # waits …
        root.update()
        hub.reload_projects(other.id)                   # … but the user goes to another case
        hub.tool_tree.selection_set("comparison")       # whose tools open at once
        root.update()
        self.assertEqual(hub.active.project.id, other.id)
        hub.show_overview()
        hub.reload_projects(case.id)                    # the same case, read again: still being added to
        with mock.patch("suite.ui.messagebox.askyesno") as ask:
            hub.reset_tools()
        ask.assert_not_called()
        self.assertIn("초기화 대기", hub.status.get())
        hub.reload_projects(other.id)
        self.wait(root, lambda: not hub.adding)
        self.assertIn("「처음 건」", hub.status.get())
        self.assertIsNone(hub.active)
        self.assertEqual((len(case.inputs()), other.inputs()), (12, []))
        self.assertEqual(len(hub.input_tree.get_children()), 0)

    def test_a_failed_addition_is_said_and_keeps_the_program_open(self):
        """등록에 실패하면 알리고, 닫는 중이었어도 닫지 않음 — 다시 고를 수 있음."""
        case = Project.create(self.dir / "store", "실패")
        root, hub = self.hub(case)

        def fail(paths, stopped=None):
            time.sleep(0.5)
            raise OSError("디스크 오류")
        with mock.patch.object(hub.project, "add_inputs", fail), \
                mock.patch("tkinter.filedialog.askopenfilenames", return_value=("x.png",)), \
                mock.patch("suite.ui.messagebox.askyesno", return_value=True), \
                mock.patch("suite.ui.messagebox.showerror") as error:
            hub.add_files()
            hub.tool_tree.selection_set("comparison")
            root.update()
            hub.request_close()
            self.wait(root, lambda: error.called)
        self.assertIn("「실패」", error.call_args.args[1])
        self.assertIn("디스크 오류", error.call_args.args[1])
        root.update()
        self.assertIsNone(hub.close_wait)
        self.assertIsNone(hub.active)
        self.assertFalse(hub.closing)
        self.assertTrue(root.winfo_exists())

    def close_a_real_program(self, press=""):
        """The hub in a process of its own, closed with X right after 12 files were chosen; its exit code and the case
        as the next start finds it.  In this process the thread would live on and hide the loss."""
        import subprocess
        case = Project.create(self.dir / "store", "닫기")
        self.pictures(12)
        script = f"""
import os, pathlib, sys, time, tkinter as tk
from unittest import mock
sys.path.insert(0, {str(BASE)!r})
from suite.ui import Hub
net, real = {str(self.net)!r}, pathlib.Path.is_file
def is_file(path, *a, **k):
    if str(path).startswith(net):
        time.sleep(0.15)
    return real(path, *a, **k)
pathlib.Path.is_file = is_file
root = tk.Tk()
hub = Hub(root, {str(self.dir / "store")!r})
def go():
    with mock.patch("tkinter.filedialog.askdirectory", return_value=net):
        hub.add_folder()
    root.after(100, hub.request_close)
    press = {press!r}
    if press:
        root.after(600, lambda: next(b for b in hub.close_buttons if press in b.cget("text")).invoke())
root.after(300, go)
root.after(20000, lambda: os._exit(7))
root.mainloop()
"""
        env = dict(os.environ, LOCALAPPDATA=str(self.local), PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        done = subprocess.run([sys.executable, "-X", "utf8", "-c", script], env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return len(Project(case.folder).inputs())

    def test_closing_meanwhile_waits_until_every_file_is_registered(self):
        """12장 추가 → 곧바로 X: 등록이 끝난 뒤 닫히고, 다시 열면 12장."""
        self.assertEqual(self.close_a_real_program(), 12)

    def test_closing_without_the_files_only_when_the_user_says_so(self):
        """[추가를 취소하고 닫기]를 누른 때만 등록 없이 닫힘."""
        self.assertEqual(self.close_a_real_program("취소하고"), 0)

    def test_files_given_up_are_not_registered_later(self):
        """취소를 누른 뒤에는 뒤에서 하던 확인이 끝나도 등록하지 않음."""
        import threading
        case, paths, root, hub = self.start_adding()
        hub.request_close()
        root.update()
        next(b for b in hub.close_buttons if "취소하고" in b.cget("text")).invoke()
        for thread in threading.enumerate():
            if thread.name == "case-add":
                thread.join(10)
        self.assertEqual(case.inputs(), [])

    def test_the_user_can_stay_instead_of_closing(self):
        """[닫지 않고 계속 쓰기]: 추가는 이어지고 프로그램도 그대로."""
        case, paths, root, hub = self.start_adding()
        hub.request_close()
        root.update()
        hub.request_close()                             # X again: the same window, not another one
        self.assertEqual(len([w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]), 1)
        next(b for b in hub.close_buttons if "계속" in b.cget("text")).invoke()
        self.wait(root, lambda: not hub.adding)
        self.assertIsNone(hub.close_wait)
        self.assertFalse(hub.closing)
        self.assertEqual(len(hub.input_tree.get_children()), 12)


if __name__ == "__main__":
    unittest.main()
