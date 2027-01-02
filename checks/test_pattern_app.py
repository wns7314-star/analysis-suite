"""현미경 비교 화면 (작업방 #404): 정상·불량 사진을 골라 위치를 맞추고, 겹쳐 보고, 결과를 저장·다시 연다.
합성 사진으로만 확인한다.  회사 사진이 아니며 실제 사진에서의 정확도를 뜻하지 않는다."""
import gc
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from functools import lru_cache
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE), str(BASE / 'modules/pattern_compare'), str(BASE / 'checks')]
import pattern_scenes  # noqa: E402
import session  # noqa: E402
from align import CHECK, FAIL, OK, Alignment  # noqa: E402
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


def flat(path, value=90):
    """같은 이름의 다른 사진으로 바꾼다 (무늬 없음: 실제로 맞추면 '비교 못 함')."""
    Image.fromarray(np.full((SIZE[1], SIZE[0], 3), value, np.uint8)).save(path)


def quick(a, b, *_exclude, points=None):
    """위치 계산을 대신한다: 여기서 보는 것은 결과가 어느 사진·설정의 것인지다."""
    r = Alignment(OK, [], manual=points is not None)
    r.matrix = np.eye(3)
    return r


class Version412(unittest.TestCase):
    """맞춘 결과는 계산에 쓴 사진 버전과 설정에만 속한다 (Dot #412 블로커 A·B)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name).resolve()
        (self.n1, self.n2, self.d1), _ = photos(self.dir)

    def fast(self):
        p = patch.object(session, 'align', quick)
        p.start()
        self.addCleanup(p.stop)

    def matched(self):
        work = session.Session()
        work.add([self.n1, self.n2], '정상')
        work.add([self.d1], '불량')
        work.align_all()
        return work

    def reopened(self, name='첫 저장'):
        return session.Session.reopen(self.matched().save(self.dir / name))

    def test_a_photo_swapped_after_reopening_never_takes_over_the_old_match(self):
        work = self.reopened()                                                    # 실제 위치 계산으로 Dot의 재현 그대로
        n2, d1 = work.items
        self.assertEqual((n2.result.status, d1.result.status), (OK, OK))
        flat(self.d1)
        self.assertEqual(work.recheck([d1]), [d1])
        work.image(d1)
        self.assertIsNone(d1.result)
        self.assertIn('다시 맞춰', session.verdict(d1))
        self.assertEqual(n2.result.status, OK)                                    # 바뀌지 않은 사진의 맞춤은 그대로
        saved = work.save(self.dir / '다시 저장')
        entry = json.loads(saved.read_text(encoding='utf-8'))['items'][1]
        self.assertNotIn('result', entry)
        self.assertIsNone(session.Session.reopen(saved).items[1].result)
        work.align_all()
        self.assertEqual(d1.result.status, FAIL)                                  # 새 사진의 실제 결과
        self.assertEqual(d1.basis, (sha(self.n1), sha(self.d1), 0))

    def test_a_photo_swapped_between_the_check_and_the_read_is_caught(self):
        self.fast()
        work = self.reopened()
        flat(self.d1)
        work.image(work.items[1])                                                 # 대조를 건너뛰고 바로 읽어도
        self.assertIsNone(work.items[1].result)

    def test_saving_checks_the_files_whether_or_not_they_were_looked_at(self):
        self.fast()
        for seen in (True, False):
            for how in ('change', 'delete'):
                with self.subTest(seen=seen, how=how):
                    original = self.d1.read_bytes()
                    work = self.matched() if seen else self.reopened(f'저장 {how}')
                    flat(self.d1) if how == 'change' else self.d1.unlink()
                    out = self.dir / f'결과 {seen} {how}'
                    with self.assertRaisesRegex(ValueError, 'D1.png'):
                        work.save(out)
                    self.assertFalse(out.exists())
                    self.assertIsNone(work.items[1].result)
                    saved = work.save(out)                                        # 알린 뒤에는 결과 없이 저장한다
                    self.assertNotIn('result', json.loads(saved.read_text(encoding='utf-8'))['items'][1])
                    self.d1.write_bytes(original)

    def test_a_changed_or_deleted_base_drops_every_match(self):
        self.fast()
        original = self.n1.read_bytes()
        for seen in (True, False):
            for how in ('change', 'delete'):
                with self.subTest(seen=seen, how=how):
                    work = self.matched() if seen else self.reopened(f'저장 {how}')
                    flat(self.n1) if how == 'change' else self.n1.unlink()
                    self.assertEqual(work.recheck([work.items[1]]), [work.base])
                    self.assertEqual([(p.result, p.points) for p in work.items], [(None, None)] * 2)
                    self.assertTrue(all('기준' in p.note for p in work.items))
                    self.n1.write_bytes(original)
                    work.align_all()
                    self.assertEqual([p.result.status for p in work.items], [OK, OK])

    def test_changed_then_restored_or_replaced_photos_can_be_matched_again(self):
        self.fast()
        original = self.d1.read_bytes()
        saved = self.matched().save(self.dir / '저장')
        for restore in (True, False):
            with self.subTest(restore=restore):
                flat(self.d1)
                work = session.Session.reopen(saved)
                self.assertEqual(work.changed, [self.d1])
                if restore:
                    self.d1.write_bytes(original)
                self.assertIsNone(work.items[1].result)                           # 되돌려도 저절로 살아나지 않는다
                work.align_all()
                self.assertIsNotNone(work.items[1].result, '바뀌었다고 알린 사진을 다시 맞추지 않았습니다')
                self.assertEqual((work.items[1].result.status, work.items[1].note), (OK, ''))
                self.assertEqual(work.items[1].basis[1], sha(self.d1))

    def test_a_photo_that_was_missing_is_matched_once_it_is_back(self):
        self.fast()
        for path in (self.d1, self.n1):
            with self.subTest(path.name):
                original = path.read_bytes()
                path.unlink()
                work = self.matched()
                self.assertEqual(work.items[1].result.status, FAIL)
                path.write_bytes(original)
                work.align_all()
                self.assertEqual(work.items[1].result.status, OK)

    def test_a_photo_or_band_changed_while_matching_leaves_no_result(self):
        self.fast()
        for what in ('불량', '기준', '정보 띠'):
            with self.subTest(what):
                work = session.Session()
                work.add([self.n1], '정상')
                work.add([self.d1], '불량')
                path = self.n1 if what == '기준' else self.d1
                original = path.read_bytes()
                done = next(work.begin().run())                                   # 계산은 끝났고 아직 남기지 않았다
                work.set_band(5) if what == '정보 띠' else flat(path)
                self.assertIsNone(work.commit(done))
                self.assertIsNone(work.items[0].result)
                self.assertIn('다시 맞춰', work.items[0].note)
                path.write_bytes(original)

    def test_points_are_not_used_on_another_version_of_the_photo(self):
        self.fast()
        work = self.matched()
        points = ([(60, 50), (480, 330)], [(60, 50), (480, 330)])
        flat(self.d1)
        self.assertIsNone(work.align_one(work.items[1], points))
        self.assertIsNone(work.items[1].points)
        self.assertEqual(work.align_one(work.items[1], points).status, OK)        # 새 사진을 알고 다시 찍으면 쓴다


def old_record(saved):
    """이전 시험판(schema 1)이 남기던 모양으로 바꾼다: 결과마다의 계산 기준이 없다."""
    data = json.loads(saved.read_text(encoding='utf-8'))
    data['schema'] = 1
    for entry in data['items']:
        entry.pop('basis', None)
    saved.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return data


def spoiled_record(saved, d1):
    """#412 오류가 남긴 기록: D1은 단색 사진으로 바뀌었는데 새 SHA-256에 옛 맞춤이 붙어 있다."""
    flat(d1, 70)
    data = old_record(saved)
    data['items'][1]['sha256'] = sha(d1)
    saved.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')


class Record419(unittest.TestCase):
    """저장 기록은 결과마다 계산에 쓴 사진 버전·정보 띠가 적혀 있을 때만 결과로 인정한다 (Dot #419)."""

    setUp, fast, matched = Version412.setUp, Version412.fast, Version412.matched

    def test_a_spoiled_old_record_is_never_taken_as_a_match_even_after_saving_again(self):
        saved = self.matched().save(self.dir / '저장')                              # 실제 위치 계산
        spoiled_record(saved, self.d1)
        work = session.Session.reopen(saved)
        for name in ('다시 저장', '또 저장'):
            self.assertEqual([(p.result, p.basis, p.points) for p in work.items], [(None, None, None)] * 2)
            self.assertEqual({session.verdict(p) for p in work.items}, {'이전 시험판 기록이므로 다시 맞춰 주세요.'})
            work = session.Session.reopen(work.save(self.dir / name))
        work.align_all()
        self.assertEqual([p.result.status for p in work.items], [OK, FAIL])        # 지금 사진의 실제 결과

    def test_a_sound_old_record_gives_back_only_the_photos_and_the_band(self):
        self.fast()
        work = self.matched()
        work.set_band(4)
        work.align_all()
        work.align_one(work.items[1], ([(60, 50), (480, 330)], [(60, 50), (480, 330)]))
        saved = work.save(self.dir / '저장')
        self.assertIsNotNone(old_record(saved)['items'][1]['points'])
        again = session.Session.reopen(saved)
        self.assertTrue(again.old_record)
        self.assertEqual((again.base.path, again.band_percent), (self.n1, 4))
        self.assertEqual([(p.path, p.kind) for p in again.items], [(self.n2, '정상'), (self.d1, '불량')])
        self.assertEqual([(p.result, p.points) for p in again.items], [(None, None)] * 2)
        again.align_all()
        self.assertEqual([(p.result.status, p.note) for p in again.items], [(OK, '')] * 2)
        fresh = session.Session.reopen(again.save(self.dir / '새 저장'))
        self.assertFalse(fresh.old_record)
        self.assertEqual([p.result.status for p in fresh.items], [OK, OK])

    def test_a_new_record_keeps_each_result_with_what_it_was_computed_from(self):
        work = self.matched()                                                     # 실제 위치 계산
        saved = work.save(self.dir / '저장')
        data = json.loads(saved.read_text(encoding='utf-8'))
        self.assertEqual(data['schema'], 2)
        self.assertEqual([e['basis'] for e in data['items']],
                         [{'base_sha256': sha(self.n1), 'sha256': sha(p), 'band_percent': 0} for p in (self.n2, self.d1)])
        again = session.Session.reopen(saved)
        self.assertEqual((again.old_record, again.changed), (False, []))
        for old, new in zip(work.items, again.items):
            self.assertEqual((new.result.status, new.result.reasons, new.basis, new.note),
                             (old.result.status, old.result.reasons, old.basis, old.note))
            np.testing.assert_array_equal(new.result.matrix, old.result.matrix)
        self.assertEqual(json.loads(again.save(self.dir / '다시 저장').read_text(encoding='utf-8')), data)

    def test_a_result_whose_basis_is_missing_or_different_is_not_used(self):
        self.fast()
        saved = self.matched().save(self.dir / '저장')
        good = saved.read_text(encoding='utf-8')
        for key, value in (('base_sha256', '0' * 64), ('sha256', '0' * 64), ('band_percent', 5), (None, None)):
            with self.subTest(key):
                data = json.loads(good)
                if key:
                    data['items'][1]['basis'][key] = value
                else:
                    del data['items'][1]['basis']
                saved.write_text(json.dumps(data), encoding='utf-8')
                n2, d1 = session.Session.reopen(saved).items
                self.assertEqual(n2.result.status, OK)
                self.assertEqual((d1.result, d1.basis, d1.points), (None, None, None))
                self.assertIn('다시 맞춰', d1.note)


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
        self.app = self.root = None
        gc.collect()                   # 닫은 창은 여기서 치운다: 다음 검사의 작업 스레드가 치우면 Tcl이 멈춘다

    def settle(self, seconds=60):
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

    def loaded(self, d):
        (n1, n2, d1), _ = photos(d)
        self.app.add_files([n1, n2], '정상')
        self.app.add_files([d1], '불량')
        return n1, n2, d1

    def press_up(self, times):
        """정보 띠의 위 화살표를 실제로 누른다."""
        spin = self.app.spin
        self.root.update()
        x = y = None
        for px in range(spin.winfo_width() - 1, 0, -1):
            for py in range(spin.winfo_height()):
                if 'uparrow' in spin.identify(px, py):
                    x, y = px, py + 2
                    break
            if x:
                break
        self.assertIsNotNone(x, '위 화살표를 찾지 못했습니다')
        for _ in range(times):
            spin.event_generate('<ButtonPress-1>', x=x, y=y)
            spin.event_generate('<ButtonRelease-1>', x=x, y=y)
        self.root.update()

    def test_the_band_cannot_drift_from_what_is_matched_and_saved(self):
        gate, used = threading.Event(), []

        def slow(a, b, exclude_a, exclude_b, points=None):
            gate.wait(20)
            used.append((exclude_a, exclude_b))
            return quick(a, b)
        with tempfile.TemporaryDirectory() as d, patch.object(session, 'align', slow):
            self.loaded(d)
            self.press_up(2)
            self.assertEqual((self.app.band.get(), self.app.work.band_percent), (2, 2))    # 평소에는 눌린다
            self.app.start_align()
            first = self.app.thread
            try:
                self.press_up(5)
                self.assertEqual((self.app.band.get(), self.app.work.band_percent), (2, 2))
                self.assertTrue(all(w.instate(['disabled']) for w in self.app.locked))
                self.app.band.set(7)                                                       # 다른 길로 바뀌어도 되돌린다
                self.app.band_changed()
                self.assertEqual(self.app.band.get(), 2)
                self.app.start_align()                                                     # 겹쳐 시작하지 않는다
                self.assertIs(self.app.thread, first)
                self.assertIsNone(self.app.save_to(Path(d) / '도중'))
            finally:
                gate.set()
            self.settle()
            self.assertFalse(any(w.instate(['disabled']) for w in self.app.locked))
            self.assertEqual(used, [(session.band(SIZE, 2),) * 2] * 2)
            saved = json.loads(self.app.save_to(Path(d) / '결과').read_text(encoding='utf-8'))
            self.assertEqual((saved['band_percent'], self.app.band.get()), (2, 2))
            self.assertEqual([i['result']['status'] for i in saved['items']], [OK, OK])

    def test_a_typed_band_is_applied_before_matching_and_saving(self):
        """ttk 단추는 눌러도 입력 칸의 포커스를 가져가지 않아, 적은 값이 반영되지 않은 채 맞추고 저장할 수 있었다."""
        with tempfile.TemporaryDirectory() as d, patch.object(session, 'align', quick):
            self.loaded(d)
            self.app.band.set(6)
            self.app.start_align()
            self.settle()
            self.assertEqual({p.basis[2] for p in self.app.work.items}, {6})
            self.app.band.set(9)
            with patch('compare_app.messagebox') as box:
                self.assertIsNone(self.app.save_to(Path(d) / '결과'))
            self.assertTrue(box.showwarning.called)
            self.assertFalse((Path(d) / '결과').exists())
            self.assertEqual([p.result for p in self.app.work.items], [None, None])

    def test_choosing_a_photo_swapped_after_reopening_shows_it_must_be_matched_again(self):
        with tempfile.TemporaryDirectory() as d, patch.object(session, 'align', quick):
            n1, n2, d1 = self.loaded(d)
            self.app.start_align()
            self.settle()
            saved = self.app.save_to(Path(d) / '결과')
            self.assertTrue(self.app.reopen(saved))
            self.root.update()
            flat(d1)
            rows = self.app.tree.get_children()
            self.app.tree.selection_set(rows[1])
            self.root.update()
            self.assertEqual([self.app.tree.item(r, 'values')[2] for r in rows], [OK, '다시 맞춤'])
            self.assertIn('다시 맞춰', self.app.status_text.get())
            n1.unlink()                                                                    # 기준이 없어지면 전부
            self.app.show()
            self.assertEqual([self.app.tree.item(r, 'values')[2] for r in rows], ['다시 맞춤'] * 2)

    def test_opening_an_old_record_says_to_match_again_and_shows_no_result(self):
        with tempfile.TemporaryDirectory() as d, patch.object(session, 'align', quick):
            _n1, _n2, d1 = self.loaded(d)
            self.app.start_align()
            self.settle()
            saved = self.app.save_to(Path(d) / '결과')
            spoiled_record(saved, d1)
            with patch('compare_app.messagebox') as box:
                self.assertTrue(self.app.reopen(saved))
            self.assertTrue(box.showwarning.called, '이전 시험판 기록이라고 알리지 않았습니다')
            self.assertIn('이전 시험판 기록이므로 다시 맞춰 주세요', box.showwarning.call_args.args[1])
            self.root.update()
            rows = self.app.tree.get_children()
            self.assertEqual([self.app.tree.item(r, 'values')[2] for r in rows], ['다시 맞춤'] * 2)
            self.app.tree.selection_set(rows[1])
            self.root.update()
            self.assertIn('이전 시험판 기록', self.app.status_text.get())

    def test_points_being_picked_are_dropped_when_the_photo_changes(self):
        with tempfile.TemporaryDirectory() as d:
            _n1, _n2, d1 = self.loaded(d)
            self.app.tree.selection_set(self.app.tree.get_children()[1])
            self.root.update()
            self.app.start_points()
            self.app.pick_at_image(50, 50)
            self.app.pick_at_image(50, 50)
            self.assertEqual(len(self.app.picks[1]), 1)
            flat(d1)
            self.app.pick_at_image(300, 200)
            self.assertIsNone(self.app.picks)

    def test_closing_while_matching_waits_for_the_photo_in_hand_and_leaves_nothing_scheduled(self):
        gate, calls = threading.Event(), []

        def slow(a, b, *_exclude, points=None):
            calls.append(1)
            gate.wait(20)
            return quick(a, b)
        with tempfile.TemporaryDirectory() as d, patch.object(session, 'align', slow):
            self.loaded(d)
            self.app.start_align()
            worker, closed = self.app.thread, []
            end = time.time() + 20
            while not calls and time.time() < end:
                time.sleep(.01)
            with patch.object(self.root, 'destroy', lambda: closed.append(worker.is_alive())):
                self.app.close()
                self.root.update()
                self.assertEqual(closed, [])
                gate.set()
                while not closed and time.time() < end:
                    self.root.update()
                    time.sleep(.01)
            self.assertEqual((closed, len(calls)), ([False], 1))                           # 다음 사진은 시작하지 않는다
            self.assertIsNone(self.app.poll)


if __name__ == '__main__':
    unittest.main()
