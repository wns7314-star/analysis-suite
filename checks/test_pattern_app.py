"""현미경 비교 화면 (작업방 #404): 정상·불량 사진을 골라 위치를 맞추고, 겹쳐 보고, 결과를 저장·다시 연다.
합성 사진으로만 확인한다.  회사 사진이 아니며 실제 사진에서의 정확도를 뜻하지 않는다."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE), str(BASE / 'modules/pattern_compare'), str(BASE / 'checks')]
import pattern_scenes  # noqa: E402
import session  # noqa: E402
from align import CHECK, OK  # noqa: E402
from pattern_scenes import CELL, miss, shot  # noqa: E402

SIZE = (560, 420)
canvas = lru_cache(None)(pattern_scenes.canvas)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def photos(folder, layer=(0, 0)):
    """정상 두 장과 불량 한 장을 PNG로: 불량은 같은 무늬의 다른 자리, 작은 회전."""
    folder = Path(folder).resolve()        # Windows 임시 폴더의 짧은 이름(RUNNER~1)도 실제 이름으로: 화면은 실제 경로로 기억한다
    (folder / '정상').mkdir()
    (folder / '불량').mkdir()
    a, ta = shot(canvas('plain'), (1200, 1200), -.3, SIZE, seed=1)
    a2, t2 = shot(canvas('plain'), (1240, 1130), .6, SIZE, seed=3)
    b, tb = shot(canvas('plain', layer), (1010, 1160), 1.4, SIZE, seed=2)
    paths = folder / '정상/N1.png', folder / '정상/N2.png', folder / '불량/D1.png'
    for p, img in zip(paths, (a, a2, b)):
        Image.fromarray(img).save(p)
    return paths, (ta, t2, tb)


def stacked(folder, layer):
    """Dot #401 판: Data 층만 밀린 불량 → 위치는 '확인 필요'."""
    folder = Path(folder).resolve() / '사진'
    folder.mkdir()
    a, ta = shot(pattern_scenes.stack(140), (700, 700), 0, SIZE, blur=.9, noise=1.2, seed=10)
    b, tb = shot(pattern_scenes.stack(140, layer), (700, 700), 0, SIZE, blur=.9, noise=1.2, seed=11)
    pa, pb = folder / 'A.png', folder / 'B.png'
    Image.fromarray(a).save(pa)
    Image.fromarray(b).save(pb)
    return pa, pb, ta, tb


class Session404(unittest.TestCase):
    def test_align_save_and_reopen_keep_the_same_places_and_leave_originals_alone(self):
        with tempfile.TemporaryDirectory() as d:
            (n1, n2, d1), (ta, t2, tb) = photos(d)
            before = [sha(p) for p in (n1, n2, d1)]
            work = session.Session()
            work.add([n1, n2], '정상')
            work.add([d1], '불량')
            self.assertEqual(work.base.path, n1)
            work.align_all()
            got = {p.path.name: p for p in work.items}
            self.assertEqual([p.kind for p in work.items], ['정상', '불량'])       # 기준은 목록에 따로 두지 않는다
            self.assertEqual(got['D1.png'].result.status, OK)
            self.assertLess(miss(got['D1.png'].result.matrix, ta, tb, SIZE, CELL), .3)
            out = Path(d) / '결과'
            saved = work.save(out)
            names = sorted(p.name for p in out.iterdir())
            self.assertIn('위치맞춤.csv', names)
            self.assertIn('위치맞춤.json', names)
            self.assertTrue(any(n.endswith('_불량_D1.png') for n in names), names)
            self.assertEqual(saved, out / '위치맞춤.json')
            again = session.Session.reopen(saved)
            self.assertEqual(again.changed, [])
            self.assertEqual(again.base.path, n1)
            for old, new in zip(work.items, again.items):
                self.assertEqual((new.path, new.kind, new.result.status, new.result.reasons),
                                 (old.path, old.kind, old.result.status, old.result.reasons))
                np.testing.assert_allclose(new.result.matrix, old.result.matrix, atol=1e-9)
            self.assertEqual([sha(p) for p in (n1, n2, d1)], before)

    def test_results_go_only_to_an_empty_folder_outside_the_photos(self):
        with tempfile.TemporaryDirectory() as d:
            (n1, n2, d1), _ = photos(d)
            work = session.Session()
            work.add([n1], '정상')
            work.add([d1], '불량')
            work.align_all()
            for inside in (Path(d) / '정상', Path(d) / '정상/결과', Path(d) / '불량/x'):
                with self.assertRaises(ValueError):
                    work.save(inside)
            full = Path(d) / '찬폴더'
            full.mkdir()
            (full / 'keep.txt').write_text('x')
            with self.assertRaises(ValueError):
                work.save(full)
            self.assertEqual((full / 'keep.txt').read_text(), 'x')

    def test_a_photo_changed_after_saving_is_named_on_reopen(self):
        with tempfile.TemporaryDirectory() as d:
            (n1, n2, d1), _ = photos(d)
            work = session.Session()
            work.add([n1], '정상')
            work.add([d1], '불량')
            work.align_all()
            saved = work.save(Path(d) / '결과')
            Image.fromarray(np.zeros((SIZE[1], SIZE[0], 3), np.uint8)).save(d1)
            again = session.Session.reopen(saved)
            self.assertEqual(again.changed, [d1])
            self.assertIsNone(again.items[0].result)                                # 바뀐 사진의 옛 맞춤은 쓰지 않는다
            self.assertIn('저장 뒤 바뀜', again.items[0].note)

    def test_layer_shift_stays_a_check_and_the_overlay_is_only_a_candidate(self):
        with tempfile.TemporaryDirectory() as d:
            pa, pb, _, _ = stacked(d, (2, 0))
            work = session.Session()
            work.add([pa], '정상')
            work.add([pb], '불량')
            work.align_all()
            item = work.items[0]
            self.assertEqual(item.result.status, CHECK)
            words = session.verdict(item)
            self.assertIn('확인 필요', words)
            self.assertIn('후보', words)
            self.assertNotIn('맞음', words)

    def test_points_picked_by_hand_are_kept_and_saved(self):
        with tempfile.TemporaryDirectory() as d:
            pa, pb, ta, tb = stacked(d, (0, 0))
            work = session.Session()
            work.add([pa], '정상')
            work.add([pb], '불량')
            item = work.items[0]
            pts_b = np.array([[60.0, 50.0], [480.0, 330.0], [300.0, 90.0]])
            m = tb @ np.linalg.inv(ta)                                            # 정답: B px → A px
            pts_a = (m[:2, :2] @ pts_b.T).T + m[:2, 2]
            work.align_one(item, points=(pts_a, pts_b))
            self.assertTrue(item.result.manual)
            out = work.save(Path(d) / '결과')
            data = json.loads(out.read_text(encoding='utf-8'))
            self.assertIsNotNone(data['items'][0]['points'], '찍은 기준점이 저장되지 않았습니다')
            np.testing.assert_allclose(data['items'][0]['points'][0], pts_a)
            np.testing.assert_allclose(data['items'][0]['points'][1], pts_b)
            again = session.Session.reopen(out)
            self.assertTrue(again.items[0].result.manual)
            np.testing.assert_allclose(again.items[0].points[1], pts_b)

    def test_the_part_outside_the_normal_photo_is_dimmed_not_coloured(self):
        """겹치지 않는 곳이 청록(차이처럼)으로 보이면 비교하지 못한 곳을 불량으로 읽는다 (Dot #401 후속)."""
        a = Image.new('RGB', (200, 100), (128, 128, 128))
        b = Image.new('RGB', (200, 100), (128, 128, 128))
        moved = np.array([[1, 0, 60], [0, 1, 0]], float)                           # B의 x<140만 A와 겹친다
        view = np.asarray(session.overlay(a, b, moved)).astype(int)
        inside, outside = view[50, 20], view[50, 180]
        self.assertEqual(tuple(inside), (128, 128, 128))
        self.assertEqual(len(set(outside)), 1)                                     # 색 없음
        self.assertLess(outside[0], 80)                                            # 어둡게
        mask = np.asarray(session.covered(a, b, moved))
        self.assertEqual((mask[50, 20], mask[50, 180]), (255, 0))

    def test_the_launcher_opens_this_screen_with_the_bundled_python(self):
        cmd = (BASE / 'modules/pattern_compare/현미경비교_시험판.cmd').read_bytes().decode('utf-8')
        self.assertIn(r'"%~dp0..\..\runtime\python.exe" -X utf8 "%~dp0..\..\run_module.py" "%~dp0compare_app.py"', cmd)
        self.assertIn('\r\n', cmd)                                                # Windows 줄바꿈

    def test_bottom_band_is_left_out_of_both_photos(self):
        self.assertEqual(session.band((1000, 800), 0), ())
        self.assertEqual(session.band((1000, 800), 10), ((0, 720.0, 1000, 800),))


@unittest.skipUnless(os.environ.get('DISPLAY') or sys.platform == 'win32', 'needs a display')
class Screen404(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import compare_app
        self.tk = tk
        self.root = tk.Tk()
        self.root.geometry('1200x800')
        self.app = compare_app.CompareApp(self.root)

    def tearDown(self):
        self.root.destroy()

    def settle(self, seconds=60):
        import time
        end = time.time() + seconds
        while self.app.busy() and time.time() < end:
            self.root.update()
            time.sleep(.02)
        self.root.update()
        self.assertFalse(self.app.busy())

    def test_pick_align_look_and_save_from_the_screen(self):
        with tempfile.TemporaryDirectory() as d:
            (n1, n2, d1), _ = photos(d)
            self.app.add_files([n1, n2], '정상')
            self.app.add_files([d1], '불량')
            self.app.start_align()
            self.settle()
            rows = [self.app.tree.item(i, 'values') for i in self.app.tree.get_children()]
            self.assertEqual([r[:2] for r in rows], [('정상', 'N2.png'), ('불량', 'D1.png')])
            self.assertEqual(rows[1][2], OK)
            self.app.tree.selection_set(self.app.tree.get_children()[1])
            self.root.update()
            for mode in ('겹침', '정상', '불량', '번갈아'):
                self.app.mode.set(mode)
                self.app.show()
                self.root.update()
                self.assertTrue(self.app.view.find_withtag('photo'), mode)
            self.assertIn('맞음', self.app.status_text.get())
            self.app.mode.set('겹침')
            out = Path(d) / '결과'
            self.assertEqual(self.app.save_to(out), out / '위치맞춤.json')
            self.assertTrue((out / '위치맞춤.csv').exists())

    def test_points_clicked_on_the_screen_align_the_selected_photo(self):
        with tempfile.TemporaryDirectory() as d:
            pa, pb, ta, tb = stacked(d, (0, 0))
            self.app.add_files([pa], '정상')
            self.app.add_files([pb], '불량')
            self.app.tree.selection_set(self.app.tree.get_children()[0])
            self.root.update()
            self.app.start_points()
            m = tb @ np.linalg.inv(ta)
            for xb, yb in ((60.0, 50.0), (480.0, 330.0)):
                xa, ya = m[:2, :2] @ (xb, yb) + m[:2, 2]
                self.app.pick_at_image(xa, ya)
                self.app.pick_at_image(xb, yb)
            self.assertEqual(len(self.app.picks[0]), 2)
            self.app.finish_points()
            self.settle()
            item = self.app.work.items[0]
            self.assertTrue(item.result.manual)
            self.assertEqual(self.app.tree.item(self.app.tree.get_children()[0], 'values')[2], item.result.status)


if __name__ == '__main__':
    unittest.main()
