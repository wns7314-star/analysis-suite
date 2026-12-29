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


class Responsiveness306(unittest.TestCase):

    def setUp(self):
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
        root.after(10, lambda: time.sleep(0.6))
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


if __name__ == "__main__":
    unittest.main()
