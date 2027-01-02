"""현미경 비교 1단계 위치 맞춤 (작업방 #398): 정답을 아는 합성 사진으로만 확인한다."""
import csv
import hashlib
import io
import sys
import tempfile
import unittest
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE), str(BASE / 'modules/pattern_compare'), str(BASE / 'checks')]
import check_align  # noqa: E402
import pattern_scenes  # noqa: E402
from align import CHECK, FAIL, OK, align, from_points  # noqa: E402
from pattern_scenes import CELL, miss, shot  # noqa: E402

SIZE = (560, 420)
canvas = lru_cache(None)(pattern_scenes.canvas)
CONTRASTS = (110, 120, 130, 140)


def pair(kind='plain', other=None, at=(1010, 1160), angle=1.4, layer=(0, 0), defects=(), size=SIZE, **b):
    """정상 사진, 불량 사진, 두 정답."""
    ia, ta = shot(canvas(kind), (1200, 1200), -.3, size, seed=1)
    ib, tb = shot(canvas(other or kind, layer, 0, tuple(defects)), at, angle, size, seed=2, **b)
    return ia, ib, ta, tb


def stacked(contrast, layer=(0, 0), camera=(0, 0), angle=0.0):
    ia, ta = shot(pattern_scenes.stack(contrast), (700, 700), 0, SIZE, blur=.9, noise=1.2, seed=10)
    ib, tb = shot(pattern_scenes.stack(contrast, layer), (700 + camera[0], 700 + camera[1]), angle, SIZE, blur=.9, noise=1.2, seed=11)
    return ia, ib, ta, tb


class PatternAlign398(unittest.TestCase):
    def right(self, r, ta, tb, period=CELL, limit=.3, size=SIZE):
        self.assertEqual((r.status, r.reasons), (OK, []))
        self.assertLess(miss(r.matrix, ta, tb, size, period), limit)

    def test_another_place_of_the_same_pattern_with_turn_and_light(self):
        ia, ib, ta, tb = pair(light=.85, tilt=.1)
        r = align(ia, ib)
        self.right(r, ta, tb)
        self.assertAlmostEqual(r.scale, 1, delta=.001)

    def test_cells_that_repeat_every_three_are_not_matched_one_cell_off(self):
        for i in range(3):
            with self.subTest(i=i):
                ia, ib, ta, tb = pair('trio', at=(1010 + 96 * i, 1160), size=(800, 600))
                self.right(align(ia, ib), ta, tb, (3 * CELL[0], CELL[1]), size=(800, 600))

    def test_defects_neither_pull_the_fit_nor_drop_out_of_the_compared_area(self):
        spots = [('particle', 1000, 1150), ('bridge', 900, 1230), ('open', 1060, 1060)]
        ia, ib, ta, tb = pair(defects=spots)
        clean = align(ia, pair()[1])
        r = align(ia, ib)
        self.right(r, ta, tb)
        self.assertGreater(r.coverage, clean.coverage - .02)     # 결함을 피해 덜 겹치는 칸을 고르지 않는다
        self.assertGreater(r.coverage, .8)
        self.assertGreater(np.nanmax(r.tiles), .12)              # 결함은 맞춰 없애지 않고 어긋난 채로 남긴다

    def test_the_widest_equal_cell_is_taken_with_defects_at_the_middle(self):
        # 반복 시험에서 실제로 절반만 겹치는 칸을 골랐던 장면 (고치기 전 겹침 49%)
        size = (800, 600)
        ia, ta = shot(canvas('plain'), (1119.81, 1019.58), -0.0453, size, seed=3)
        spots = (('open', 768.23, 1597.03),
                 ('bridge', 964.34, 1521.67),
                 ('particle', 564.28, 1380.86),
                 ('particle', 842.29, 1128.26))
        ib, tb = shot(canvas('plain', (0, 0), 0, spots), (788.56, 1353.19), -0.6817, size, seed=1002)
        r = align(ia, ib)
        self.assertEqual((r.status, r.reasons), (OK, []))
        self.assertLess(miss(r.matrix, ta, tb, size), .3)
        self.assertGreater(r.coverage, .8)

    def test_a_small_overlap_is_not_called_matched(self):
        ia, ib, *_ = pair()
        r = align(ia[:230], ib)
        self.assertEqual(r.status, CHECK)
        self.assertTrue(any('겹칩니다' in x for x in r.reasons), r.reasons)

    def test_a_stain_over_a_large_part_does_not_move_the_fit(self):
        ia, ib, ta, tb = pair(defects=[('stain', 1100, 1220)])
        r = align(ia, ib)                                        # 넓은 얼룩은 '확인 필요'일 수 있으나 자리와 범위는 그대로다
        self.assertNotEqual(r.status, FAIL)
        self.assertLess(miss(r.matrix, ta, tb, SIZE), .3)
        self.assertGreater(r.coverage, .8)

    def test_a_layer_moved_as_a_whole_is_never_called_matched(self):
        for layer in ((3, 0), (6, 0), (0, 6)):
            with self.subTest(layer=layer):
                ia, ib, *_ = pair(layer=layer)
                r = align(ia, ib)
                self.assertEqual(r.status, CHECK)
                self.assertTrue(any('한 층 전체' in x for x in r.reasons), r.reasons)

    def test_a_strong_layer_that_moved_does_not_pass_as_the_place(self):
        # Dot #401: 뚜렷한 Data 층만 밀리면 맞춤이 그 층을 따라가고, 사진을 둘로 나눠도 둘 다 같은 층에 끌려간다
        for contrast in CONTRASTS:
            with self.subTest(contrast):
                r = align(*stacked(contrast, (2, 0))[:2])
                self.assertEqual(r.status, CHECK)
                self.assertTrue(any('층(구조)마다' in x for x in r.reasons), r.reasons)
                self.assertAlmostEqual(r.layer_gap, 2, delta=.2)          # 층끼리의 실제 차이를 다음 단계로 넘긴다

    def test_a_moved_camera_is_not_taken_for_a_moved_layer(self):
        for contrast in CONTRASTS:
            with self.subTest(contrast):
                ia, ib, ta, tb = stacked(contrast, camera=(2, 0))
                r = align(ia, ib)
                self.right(r, ta, tb, limit=.1)
                self.assertLess(r.layer_gap, .5)
        ia, ib, ta, tb = stacked(140, camera=(31, -17), angle=1.7)
        self.right(align(ia, ib), ta, tb, limit=.1)

    def test_clicked_points_are_kept_when_the_layers_disagree(self):
        ia, ib, ta, tb = stacked(140, (2, 0))
        spots = [(80, 90), (460, 330)]                                    # 움직이지 않은 층의 같은 자리
        r = align(ia, ib, points=(spots, spots))
        self.assertEqual(r.status, CHECK)
        self.assertLess(miss(r.matrix, ta, tb, SIZE, None), .01)          # Data 층을 따라 2 px 옮기지 않는다
        self.assertTrue(any(abs(s - 2) < .3 for d, s, n, sure in r.layers if d == 0 and sure), r.layers)
        self.assertTrue(any(abs(s) < .3 for d, s, n, sure in r.layers if d == 0 and sure), r.layers)

    def test_what_cannot_be_compared_is_not_called_matched(self):
        cases = {'다른 제품': dict(other='other'), '12도 회전': dict(angle=12), '배율 10%': dict(scale=1.1)}
        for name, how in cases.items():
            with self.subTest(name):
                ia, ib, *_ = pair(**how)
                self.assertEqual(align(ia, ib).status, FAIL)
        ia, ib, *_ = pair()
        self.assertEqual(align(ia, np.full_like(ib, 100)).status, FAIL)
        self.assertEqual(align(ia, ib[:40, :40]).status, FAIL)

    def test_doubtful_pictures_say_why(self):
        for word, how in (('초점', dict(blur=3.0)), ('배율', dict(scale=1.03)), ('방향', dict(kind='lines'))):
            with self.subTest(word):
                ia, ib, *_ = pair(**how)
                r = align(ia, ib)
                self.assertEqual(r.status, CHECK)
                self.assertTrue(any(word in x for x in r.reasons), r.reasons)

    def test_two_clicked_points_get_the_same_checks(self):
        ia, ib, ta, tb = pair('trio', at=(1130, 1170))
        to_a = np.linalg.inv(ta) @ tb @ [[80, 460], [90, 330], [1, 1]]
        near = [(x + 2, y - 2) for x, y in to_a[:2].T]
        self.right(align(ia, ib, points=(near, [(80, 90), (460, 330)])), ta, tb, None)
        wrong = [(x + 40, y + 50) for x, y in to_a[:2].T]
        r = align(ia, ib, points=(wrong, [(80, 90), (460, 330)]))
        self.assertNotEqual(r.status, OK)
        self.assertTrue(any('어긋' in x or '겹쳐지지' in x for x in r.reasons), r.reasons)   # 겹침 부족이 아니라 자리가 틀려서
        for bad in (([(1, 1)], [(1, 1)]), ([(1, 1), (2, 1)], [(1, 1), (2, 1)])):
            with self.assertRaises(ValueError):
                from_points(*bad)

    def test_folder_check_keeps_the_originals_and_lists_every_picture(self):
        ia, ib, *_ = pair()
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            for d in ('정상', '불량'):
                (t / d).mkdir()
            Image.fromarray(ia).save(t / '정상/n1.png')
            Image.fromarray(ib).save(t / '정상/n2.png')
            Image.fromarray(ib).save(t / '불량/d1.png')
            (t / '불량/d2.png').write_bytes(b'broken')
            files = sorted(p for p in t.rglob('*') if p.is_file())
            before = [hashlib.sha256(p.read_bytes()).hexdigest() for p in files]
            self.assertEqual(check_align.main(['--normal', str(t / '정상'), '--defect', str(t / '불량'), '--out', str(t / '결과')]), 0)
            self.assertEqual(before, [hashlib.sha256(p.read_bytes()).hexdigest() for p in files])
            with (t / '결과/위치맞춤.csv').open(encoding='utf-8-sig', newline='') as f:
                rows = list(csv.reader(f))[1:]
            self.assertEqual([r[:3] for r in rows], [['정상', 'n2.png', OK], ['불량', 'd1.png', OK], ['불량', 'd2.png', FAIL]])
            self.assertEqual(len(list((t / '결과').glob('*.png'))), 2)
            for bad in (t / '불량', t / '불량/안쪽', t / '결과'):          # 사진 폴더 안, 이미 쓴 폴더는 거절
                self.assertEqual(check_align.main(['--normal', str(t / '정상'), '--defect', str(t / '불량'), '--out', str(bad)]), 2)


def jpeg(a, quality=88):
    f = io.BytesIO()
    Image.fromarray(a).save(f, 'JPEG', quality=quality)
    return np.asarray(Image.open(f))


class PatternJpeg404(unittest.TestCase):
    """JPEG 압축 흔적을 다른 칸·밀린 층으로 보아 모든 사진이 '확인 필요'가 되던 문제 (작업방 #404)."""

    def test_compressed_pictures_are_matched(self):
        ia, ta = shot(canvas('plain'), (1200, 1200), -.3, SIZE, seed=0, tilt=.05)
        ib, tb = shot(canvas('plain'), (1010, 1160), .9, SIZE, seed=99, light=.9)
        for quality in (95, 88):
            with self.subTest(quality):
                r = align(jpeg(ia, quality), jpeg(ib, quality))
                self.assertEqual((r.status, r.reasons), (OK, []))
                self.assertLess(miss(r.matrix, ta, tb, SIZE, CELL), .3)

    def test_a_moved_layer_is_still_held_back_when_compressed(self):
        for contrast in (110, 140):
            with self.subTest(contrast):
                a, _ = shot(pattern_scenes.stack(contrast), (700, 700), 0, SIZE, noise=1.2, seed=10)
                b, _ = shot(pattern_scenes.stack(contrast, (2, 0)), (717, 690), .7, SIZE, noise=1.2, seed=11)
                self.assertEqual(align(jpeg(a), jpeg(b)).status, CHECK)


if __name__ == '__main__':
    unittest.main()
