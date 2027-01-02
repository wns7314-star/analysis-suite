"""현미경 비교 2단계 다른 점 찾기와 화면 (작업방 #404): 정답을 아는 합성 사진으로만 확인한다."""
import hashlib
import io
import json
import socket
import sys
import tempfile
import time
import unittest
from functools import lru_cache
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

BASE = Path(__file__).resolve().parents[1]
for p in (BASE / 'checks', BASE / 'modules/metrology', BASE / 'modules/pattern_compare', BASE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
import pattern_scenes  # noqa: E402
import session as store  # noqa: E402
from align import CHECK, FAIL, OK, align  # noqa: E402
from detect import LEVELS, STRONG, WEAK, Reference, compare, phase, repeats, same_place  # noqa: E402
from pattern_scenes import shot, stack  # noqa: E402
from session import DEFECT, NORMAL, Work  # noqa: E402
from suite.core import Project  # noqa: E402

SIZE = (560, 420)
canvas = lru_cache(None)(pattern_scenes.canvas)
SPOTS = (('particle', 1000, 1150), ('bridge', 900, 1230), ('open', 1064, 1060))
AT = (1010, 1160)


def jpeg(a, quality=88):
    f = io.BytesIO()
    Image.fromarray(a).save(f, 'JPEG', quality=quality)
    return np.asarray(Image.open(f))


@lru_cache(None)
def normal(i, kind='plain', defects=()):
    return shot(canvas(kind, (0, 0), 0, defects), (1200 + 37 * i, 1200 - 23 * i), .2 * i - .3, SIZE, seed=i, tilt=.05)[0]


@lru_cache(None)
def reference(kind='plain', n=3):
    return Reference([normal(i, kind) for i in range(n)])


def bad(defects=SPOTS, at=AT, layer=(0, 0), kind='plain', **how):
    return shot(canvas(kind, layer, 0, tuple(defects)), at, .9, SIZE, seed=99, **how)


def where(truth, x, y):
    return (np.linalg.inv(truth) @ [x, y, 1])[:2]


def over(c, x, y, room=6):
    return c.box[0] - room <= x <= c.box[2] + room and c.box[1] - room <= y <= c.box[3] + room


class PatternDetect404(unittest.TestCase):
    def test_defects_are_found_and_nothing_else(self):
        for name, change in (('그대로', lambda a: a), ('JPEG', jpeg)):
            with self.subTest(name):
                image, truth = bad(light=.9, tilt=.08)
                r = compare(reference(), change(image))
                self.assertEqual((r.alignment.status, r.alignment.reasons), (OK, []))
                self.assertGreater(r.share, .995)               # 정상의 반복 칸으로 가장자리까지 덮는다
                spots = [where(truth, x + 7, y + 4) for _w, x, y in SPOTS]
                for x, y in spots:
                    self.assertTrue(any(over(c, x, y) and c.kind == STRONG for c in r.candidates), (x, y))
                loose = [c for c in r.candidates if c.score >= LEVELS['기본'] and not any(over(c, *s) for s in spots)]
                self.assertEqual(loose, [])

    def test_a_picture_without_defects_has_no_marks(self):
        for how in (dict(), dict(light=.85, tilt=.1), dict(blur=1.3)):
            with self.subTest(how):
                r = compare(reference(), bad((), **how)[0])
                self.assertEqual((r.alignment.status, [c for c in r.candidates if c.score >= LEVELS['기본']]), (OK, []))

    def test_a_faint_wide_stain_is_found(self):
        image, _truth = bad(())
        y, x = np.mgrid[:SIZE[1], :SIZE[0]]
        stain = 9 * np.exp(-((x - 300) ** 2 + (y - 200) ** 2) / (2 * 22 ** 2))
        r = compare(reference(), np.clip(image + stain[..., None], 0, 255).round().astype(np.uint8))
        self.assertTrue(any(over(c, 300, 200, 0) for c in r.candidates))

    def test_what_no_normal_covers_is_left_out_loudly(self):
        # 표식이 하나뿐인 판: 반복 칸으로 채울 수 없으므로 겹치지 않는 곳은 '비교 못 한 곳'으로 남아야 한다
        ref = Reference([shot(canvas('marker'), (1200, 1200), 0, SIZE, seed=1)[0]])
        self.assertEqual(ref.steps, [])
        r = compare(ref, shot(canvas('marker'), (1260, 1230), 0, SIZE, seed=2)[0])
        self.assertLess(r.share, .9)
        self.assertFalse(r.compared[:, -40:].any())
        self.assertTrue(r.compared[150:250, 150:350].all())

    def test_cells_that_look_alike_but_differ_are_not_used_as_the_same(self):
        for v in repeats(normal(0, 'trio')):
            turn = np.radians(-.3)
            board = np.array([[np.cos(turn), -np.sin(turn)], [np.sin(turn), np.cos(turn)]]) @ v / (288, 128)
            self.assertLess(np.abs(board - board.round()).max(), .01, v)

    def test_a_moved_layer_stays_visible_but_is_not_called_clear(self):
        r = compare(reference(), bad((), layer=(3, 0))[0])
        self.assertEqual(r.alignment.status, CHECK)
        self.assertGreater(len(r.candidates), 5)
        self.assertEqual({c.kind for c in r.candidates}, {WEAK})   # 위치를 믿을 수 없는 사진에서 '뚜렷한 차이'라 하지 않는다

    def test_a_picture_that_cannot_be_compared_gives_no_marks(self):
        r = compare(reference(), shot(canvas('other'), AT, 0, SIZE, seed=5)[0])
        self.assertEqual((r.alignment.status, r.candidates, r.compared), (FAIL, [], None))

    def test_a_flaw_in_one_normal_neither_hides_nor_appears(self):
        flawed = normal(1, 'plain', (('particle', 1237, 1177),))
        ref = Reference([normal(0), flawed, normal(2), normal(3)])
        self.assertIn(1, ref.members)
        self.assertEqual([c for c in compare(ref, bad(())[0]).candidates if c.score >= LEVELS['기본']], [])
        self.assertNotIn(1, [i for i, _m in ref.places(ref.members[1], SIZE, 1)])       # 자기 자신과 견주면 늘 깨끗해 보인다
        alone = Reference([flawed])
        self.assertFalse(any(np.allclose(m, np.eye(3)) for _i, m in alone.places(np.eye(3), SIZE, 0)))
        r = compare(ref, flawed, skip=1)
        self.assertTrue(any(over(c, (SIZE[0] - 1) / 2, (SIZE[1] - 1) / 2) and c.kind == STRONG for c in r.candidates))

    def test_scale_bar_is_left_out_where_told(self):
        box = (SIZE[0] - 200, SIZE[1] - 95, SIZE[0], SIZE[1])
        bar = [shot(canvas('plain'), (1200 + 37 * i, 1200), 0, SIZE, seed=i, overlay=True)[0] for i in range(2)]
        r = compare(Reference(bar, [box]), bad((), overlay=True)[0])
        self.assertEqual(r.alignment.status, OK, r.alignment.reasons)
        self.assertEqual([c for c in r.candidates if c.score >= LEVELS['기본']], [])
        self.assertFalse(r.compared[box[1]:, box[0]:].any())

    def test_the_same_place_in_the_cell(self):
        steps = [np.array([96., 1.]), np.array([-1., 128.])]
        p = phase(steps, (500, 700))
        self.assertTrue(same_place(steps, p, phase(steps, (500 + 2 * 96 - 3, 700 + 2 - 384))))
        self.assertFalse(same_place(steps, p, phase(steps, (540, 700))))
        self.assertTrue(same_place(steps, phase(steps, (1, 300)), phase(steps, (-2, 300))))     # 칸 경계 양쪽


class PatternJpeg404(unittest.TestCase):
    """JPEG 압축 흔적을 다른 칸·밀린 층으로 보아 모든 사진이 '확인 필요'가 되던 문제."""

    def test_compressed_pictures_are_matched(self):
        for quality in (95, 88):
            with self.subTest(quality):
                r = align(jpeg(normal(0), quality), jpeg(bad((), light=.9)[0], quality))
                self.assertEqual((r.status, r.reasons), (OK, []))

    def test_a_moved_layer_is_still_held_back_when_compressed(self):
        for contrast in (110, 140):
            with self.subTest(contrast):
                a, _ = shot(stack(contrast), (700, 700), 0, SIZE, noise=1.2, seed=10)
                b, _ = shot(stack(contrast, (2, 0)), (717, 690), .7, SIZE, noise=1.2, seed=11)
                self.assertEqual(align(jpeg(a), jpeg(b)).status, CHECK)


class Folder(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name).resolve()
        self.project = Project.create(self.root / '건', '현미경')
        self.files = {}
        for name, image in (('정상가', normal(0)), ('정상나', normal(1)), ('불량비밀', bad()[0]), ('불량밀림', bad((), layer=(3, 0))[0])):
            self.files[name] = self.root / f'{name}.png'
            Image.fromarray(image).save(self.files[name])
        self.before = self.hashes()

    def hashes(self):
        return {n: hashlib.sha256(p.read_bytes()).hexdigest() for n, p in self.files.items()}

    def work(self, *defects):
        w = Work(self.project)
        w.add(NORMAL, [self.files['정상가'], self.files['정상나']])
        w.add(DEFECT, [self.files[d] for d in defects or ('불량비밀',)])
        return w


class PatternWork404(Folder):
    def test_results_and_verdicts_come_back_and_originals_stay(self):
        with patch.object(socket, 'socket', side_effect=AssertionError('네트워크를 쓰려고 함')):
            w = self.work()
            w.run()
            path = self.files['불량비밀']
            r = w.photo(DEFECT, path)
            self.assertEqual(r['status'], OK)
            self.assertGreaterEqual(len(w.shown(r)), 3)
            r['candidates'][0]['verdict'], r['missed'] = 'yes', [[100.0, 90.0]]
            w.save()
            folder = w.export()
        self.assertEqual(self.before, self.hashes())
        again = Work(self.project)
        self.assertEqual(json.loads(json.dumps(w.photos)), again.photos)
        self.assertEqual((again.counts(), again.same_places()), (w.counts(), w.same_places()))
        self.assertEqual((again.counts()['yes'], again.counts()['missed'], again.counts()['normal_checked']), (1, 1, 2))
        # 기준이 바뀌면 이전 결과는 결과로 세지 않고, 다시 비교하면 판정이 같은 자리에 이어진다
        again.make_base(self.files['정상나'])
        self.assertEqual((again.counts()['waiting'], again.counts()['marks']), (1, 0))
        again.run()
        r = again.photo(DEFECT, path)
        self.assertEqual(([c['verdict'] for c in r['candidates']].count('yes'), r['missed']), (1, [[100.0, 90.0]]))
        # 저장한 것
        from openpyxl import load_workbook
        book = load_workbook(folder / '후보목록.xlsx')
        self.assertEqual(book['다른 점 후보'].max_row - 1, w.counts()['marks'])
        self.assertEqual(book['사진별']['C2'].value, OK)
        self.assertEqual(len(list(folder.glob('*_표시.png'))), 1)
        text = (folder / '숫자요약.txt').read_text('utf-8')
        self.assertEqual(text.strip(), w.summary())
        for secret in ('비밀', '정상가', '.png', str(self.root)):
            self.assertNotIn(secret, text)

    def test_a_changed_original_is_not_shown_with_old_marks(self):
        w = self.work()
        w.run()
        Image.fromarray(normal(2)).save(self.files['불량비밀'])
        with self.assertRaisesRegex(ValueError, '바뀌었습니다'):
            w.pictures(DEFECT, self.files['불량비밀'])

    def test_an_unreadable_picture_is_listed_and_the_rest_go_on(self):
        broken = self.root / '깨짐.png'
        broken.write_bytes(b'broken')
        w = self.work()
        w.defects.insert(0, broken)
        w.run()
        self.assertEqual(w.photo(DEFECT, broken)['status'], FAIL)
        self.assertEqual(w.photo(DEFECT, self.files['불량비밀'])['status'], OK)
        self.assertEqual((w.counts()['fail'], w.counts()['ok']), (1, 1))

    def test_clicked_places_are_used_and_kept(self):
        w = self.work('불량밀림')
        w.run()
        path = self.files['불량밀림']
        r = w.photo(DEFECT, path)
        self.assertEqual(r['status'], CHECK)
        self.assertEqual(w.counts()['strong'], 0)
        spots = np.array([[90., 80.], [470., 340.]])
        base = (np.array(r['matrix']) @ np.column_stack([spots, [1, 1]]).T)[:2].T + (1.5, 0)
        w.set_points(path, base, spots)
        w.run({Work.key(DEFECT, path)})
        r = w.photo(DEFECT, path)
        self.assertTrue(r['manual'])
        moved = (np.array(r['matrix']) @ np.column_stack([spots, [1, 1]]).T)[:2].T
        self.assertLess(np.abs(moved - base).max(), .1)              # 층이 갈리면 찍은 자리를 지킨다 (#401)
        self.assertEqual(Work(self.project).photo(DEFECT, path)['points'], [base.tolist(), spots.tolist()])
        with self.assertRaises(ValueError):
            w.set_points(path, base[:1], spots[:1])


class PatternScreen404(Folder):
    def setUp(self):
        super().setUp()
        import tkinter as tk
        from suite import theme
        self.tk = tk.Tk()
        self.tk.geometry('1200x760')
        theme.apply(self.tk)
        self.addCleanup(self.close)

    def close(self):
        import gc
        if self.tk:
            self.app.close_panel()
            self.tk.destroy()
            self.tk = None
        gc.collect()

    def wait(self, done, limit=120):
        end = time.monotonic() + limit
        while not done():
            self.assertLess(time.monotonic(), end, '기다리는 시간을 넘김')
            self.tk.update()
            time.sleep(.01)

    def idle(self):
        self.wait(lambda: self.app.worker is None and not self.app.reading)
        self.tk.update()

    def open(self):
        import importlib.util                       # 허브처럼 이름을 따로 주어 읽는다: 다른 도구에도 panel.py가 있다
        spec = importlib.util.spec_from_file_location('_analysis_panel_pattern_compare', BASE / 'modules/pattern_compare/panel.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.app = module.build_panel(self.tk, self.project, None)
        self.tk.update()
        return self.app

    def click(self, side, x, y, to=None):
        """사진 좌표를 누른다 (to까지 끈다)."""
        v = self.app.views[side]
        sx, sy = v.to_screen(x, y)
        v.canvas.event_generate('<ButtonPress-1>', x=round(sx), y=round(sy))
        if to:
            sx, sy = v.to_screen(*to)
            v.canvas.event_generate('<B1-Motion>', x=round(sx), y=round(sy))
        v.canvas.event_generate('<ButtonRelease-1>', x=round(sx), y=round(sy))
        self.tk.update()

    def test_from_pictures_to_verdicts(self):
        app = self.open()
        app.add_paths(NORMAL, [str(self.files['정상가']), str(self.files['정상나'])])
        app.add_paths(DEFECT, [str(self.files['불량비밀']), str(self.files['불량밀림'])])
        app.start()
        self.idle()
        keys = {n: Work.key(DEFECT, self.files[n]) for n in ('불량비밀', '불량밀림')}
        self.assertEqual(app.photos.set(keys['불량비밀'], 'state'), '맞음')
        self.assertEqual(app.photos.set(keys['불량밀림'], 'state'), '확인 필요')
        app.photos.selection_set(keys['불량비밀'])
        self.idle()
        r = app.result()
        self.assertEqual(len(app.table.get_children()), len(app.work.shown(r)))
        # 후보를 고르면 그 자리가 화면 안에 오고, 판정하면 다음으로 넘어가며 저장된다
        first, second = app.rows[:2]
        app.table.selection_set(str(first))
        self.tk.update()
        x, y = app.views['b'].to_screen(*[sum(r['candidates'][first]['box'][i::2]) / 2 for i in (0, 1)])
        w, h = app.views['b'].size()
        self.assertTrue(abs(x - w / 2) < 3 and abs(y - h / 2) < 3, (x, y))
        app.table.focus_force()
        self.tk.update()
        app.judge('yes')
        self.tk.update()
        self.assertEqual(app.selected(), second)
        self.assertEqual(Work(self.project).photo(DEFECT, self.files['불량비밀'])['candidates'][first]['verdict'], 'yes')
        # 가운데값뿐 아니라 정상 원본도 같은 자리에 놓아 볼 수 있다
        name = next(iter(app.normal_names()))
        app.left_name.set(name)
        app.pick_left()
        self.idle()
        box = r['candidates'][second]['box']
        cut = np.s_[max(0, box[1] - 30):box[3] + 30, max(0, box[0] - 30):box[2] + 30]
        gap = np.abs(app.real[name][cut].astype(float) - app.loaded[1][cut])
        self.assertLess(np.median(gap), 8)
        # 놓친 곳: 누르면 생기고 다시 누르면 지워진다
        app.fit()
        app.set_mode('missed')
        self.click('b', 60, 60)
        self.assertEqual(app.work.counts()['missed'], 1)
        self.click('b', 60, 60)
        self.assertEqual(app.work.counts()['missed'], 0)
        # 같은 자리 찍기: 왼쪽은 기준 사진 원본, 번갈아 두 쌍
        app.photos.selection_set(keys['불량밀림'])
        self.idle()
        self.assertIn('위치 확인 필요', app.reason.get())
        app.set_mode('points')
        self.idle()
        m = np.array(app.result()['matrix'])
        for p in ((90, 80), (470, 340)):
            self.click('b', *p)                       # 왼쪽보다 먼저 누른 것은 받지 않는다
            self.click('a', *(m @ [*p, 1])[:2])
            self.click('b', *p)
        self.assertEqual([len(s) for s in app.points], [2, 2])
        app.act()
        self.idle()
        self.assertTrue(app.result()['manual'])
        self.assertFalse(app.work.photo(DEFECT, self.files['불량비밀'])['manual'])
        # 뺄 곳을 바꾸면 이전 결과는 결과로 보이지 않는다
        app.set_mode('exclude')
        self.idle()
        self.click('a', 400, 350, (540, 410))
        self.assertEqual(len(app.work.exclude), 1)
        self.assertLess(np.abs(np.subtract(app.work.exclude[0], (400, 350, 540, 410))).max(), 3)
        self.assertEqual(app.photos.set(keys['불량비밀'], 'state'), '다시 비교')
        self.assertEqual(app.table.get_children(), ())
        self.assertEqual(self.before, self.hashes())
        self.assertEqual({str(p) for p in self.project.inputs()}, {str(p) for p in self.files.values()})


if __name__ == '__main__':
    unittest.main()
