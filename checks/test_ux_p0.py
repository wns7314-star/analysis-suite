"""2026-12-10 처음 쓰는 동료의 UX 시험에서 나온 P0 7건 (병합 전 수정).

P0-1 두 장 겹쳐 비교의 기본 선택은 정상부 첫 장 vs 불량부 첫 장, 목록에 [정상]/[불량] 표시
P0-2 장비 정보(Aperture Size, Mag, WD …)는 이름이 붙어도 측정값이 아님
P0-3 바깥 폴더에 저장한 결과도 진행 현황·통합 보고서에 들어감
P0-4 확정 판정이 하나도 없으면 비교 결과를 저장하지 못하고 이유를 보여 줌
P0-5 독립 단위 미확정이면 결론 칸에서 1클릭으로 정하고 다시 계산
P0-6 Δ 일괄 확인 · 확인 전(?) 값 경고
P0-7 측정 데이터 분석: ‘분석 요청’ 한 번에 읽기+분석, Δ 뜻·제안값 안내와 [제안값으로 다시 분석]
"""
import json
import os
import sys
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('ANALYSIS_PRELAUNCH', '0')
BASE = Path(__file__).resolve().parents[1]
for p in (BASE, BASE / 'modules/comparison', BASE / 'modules/metrology', BASE / 'modules/ocr',
          BASE / 'modules/statistics_tool', BASE / 'modules/ocr/tests', BASE / 'checks'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
from suite.boot import setup_runtime  # noqa: E402

setup_runtime()
from PIL import Image  # noqa: E402
from suite.core import Project  # noqa: E402
import group_compare as gc  # noqa: E402


def entry(side, path, value):
    Image.new('RGB', (40, 30), 'gray').save(path)
    return dict(side=side, path=str(path), sha256=gc.file_digest(path), status='read', width=1000, height=800,
                detections=[dict(value=value, text=str(value), unit='nm', box=[400, 120, 90, 24], name='',
                                 included=True, review=False)])


def wait(root, check, seconds=60):
    stop = time.monotonic() + seconds
    while time.monotonic() < stop:
        root.update()
        if check():
            return True
        time.sleep(.02)
    return False


class PairDefaults(unittest.TestCase):
    """P0-1: 겹쳐 비교의 A/B는 탭을 보일 때의 ‘여러 장 비교’ 역할로 정함 (숨은 탭이 미리 고른 두 장이 남지 않음)."""

    def case(self, t, names):
        t = Path(t)
        project = Project.create(t / 'case', '겹쳐 비교')
        paths = []
        for i, name in enumerate(names, 1):
            path = t / f'{name}.png'
            Image.new('RGB', (400, 300), (60 + i * 30,) * 3).save(path)
            paths.append(path)
        project.add_inputs(paths)
        return t, project, paths

    def open_tool(self, t, project):
        from suite.ui import Hub
        root = tk.Tk()
        root.geometry('1400x900')
        hub = Hub(root, t / 'case')
        hub.reload_projects(project.id)
        root.update()
        hub.tool_tree.selection_set('comparison')
        root.update()
        return root, hub, hub.active.app

    def saved(self, p, a=((100, 100), (200, 100)), b=((100, 100), (220, 100))):
        """One measured line (A 100 px, B 120 px unless told otherwise), saved through the screen; the saved files
        opened again: the record, the CSV, the case Excel sheet and the slide text."""
        import csv
        from openpyxl import load_workbook
        from suite import case_results as cr
        from suite.case_pptx import build_pptx
        from pptx import Presentation
        p.rows = [__import__('pair_compare').PairRow('가로', [list(a[0]), list(a[1])], [list(b[0]), list(b[1])])]
        folder = p.save()
        self.assertIsNotNone(folder, p.status.get())
        record = json.loads((folder / '겹쳐비교기록.json').read_text('utf-8'))
        with (folder / '측정값_비교.csv').open(encoding='utf-8-sig') as f:
            rows = list(csv.reader(f))
        sheet = load_workbook(cr.build_report(p.project))['두 장 겹쳐 비교']
        excel = [[c.value for c in row] for row in sheet.iter_rows(max_row=6)]
        deck = Presentation(build_pptx(p.project))
        slides = ' '.join(sh.text_frame.text for sl in deck.slides for sh in sl.shapes if sh.has_text_frame
                          and '두 장' in ' '.join(x.text_frame.text for x in sl.shapes if x.has_text_frame))
        return record, rows, excel, slides

    def test_p0_1_roles_set_after_the_tool_opened(self):
        """입력 순서 N1·N2·D1, 비교 화면을 연 뒤 화면에서 B=D1을 고르고 A·B 옆 [정상]/[불량]을 누름 → 정상 A N1 / 불량 B D1.
        화면·CSV·JSON·통합 Excel·PPT 모두 정상 A N1 / 불량 B D1, 차이 = 불량 B − 정상 A.
        (도구 재편 단계 1, 2026-12-16: 역할은 여러 장 탭 대신 두 장 겹쳐 비교 화면에서 정함 — 뮤즈 결정 (A).
        누르기 전에는 A·B 역할 미확인으로 비교.)"""
        from unittest.mock import patch as _patch
        with tempfile.TemporaryDirectory() as t:
            t, project, (n1, n2, d1) = self.case(t, ['N1', 'N2', 'D1'])
            root, hub, app = self.open_tool(t, project)
            try:
                p = app.pair
                self.assertEqual((p.titles['a'].cget('text'), p.titles['b'].cget('text')), ('A (역할 미확인)', 'B (역할 미확인)'))
                p.pickers['b'].current(2); p.choose('b'); root.update()
                p.set_role('a', 'normal'); p.set_role('b', 'defect'); root.update()
                self.assertEqual((p.a.path.name, p.b.path.name), ('N1.png', 'D1.png'))
                self.assertEqual((p.pickers['a'].get(), p.pickers['b'].get()), ('[정상] 1. N1.png', '[불량] 3. D1.png'))
                self.assertEqual((p.titles['a'].cget('text'), p.titles['b'].cget('text')), ('정상 A', '불량 B'))
                self.assertEqual(p.table.heading('diff', 'text'), '차이 불량B−정상A')
                record, rows, excel, slides = self.saved(p)
                self.assertEqual((record['a']['file'], record['b']['file']), ('N1.png', 'D1.png'))
                self.assertEqual((record['roles']['a_label'], record['roles']['b_label'], record['roles']['confirmed'],
                                  record['difference_definition']), ('정상 A', '불량 B', True, '불량 B − 정상 A'))
                self.assertEqual((rows[0][3], rows[0][7]), ('정상 A', '불량 B'))
                self.assertEqual(rows[1][-2:], ['N1.png (정상부)', 'D1.png (불량부)'])
                self.assertIn('불량 B − 정상 A', excel[0][0])
                self.assertEqual(excel[4][2:5], ['정상 A', '불량 B', '차이 (불량 B − 정상 A)'])
                self.assertIn('정상 A N1.png', slides)
            finally:
                with _patch('tkinter.messagebox.askyesno', return_value=True):
                    hub.request_close()
                try:
                    root.destroy()
                except tk.TclError:
                    pass

    def test_p0_1_roles_known_after_the_tool_opened_pick_n1_d1(self):
        """입력 순서 N1·N2·D1, 비교 화면을 먼저 연 뒤(역할 없음: A N1 · B N2) 정상/불량이 정해지면(이전 정상부·불량부
        목록 — 단계 2 이후에는 측정값 자동 읽기 태그) 다시 보일 때 사용자가 고르지 않은 칸은 N1/D1로 바뀜."""
        from unittest.mock import patch as _patch
        with tempfile.TemporaryDirectory() as t:
            t, project, (n1, n2, d1) = self.case(t, ['N1', 'N2', 'D1'])
            root, hub, app = self.open_tool(t, project)
            try:
                p = app.pair
                self.assertEqual((p.a.path.name, p.b.path.name), ('N1.png', 'N2.png'))
                state = gc.load_state(project)
                state['entries'] = [dict(side=s, path=str(f), status='pending') for s, f in
                                    (('normal', n1), ('normal', n2), ('defect', d1))]
                gc.save_state(project, state)
                app.show_pair(); root.update()
                self.assertEqual((p.a.path.name, p.b.path.name), ('N1.png', 'D1.png'))
                self.assertEqual((p.titles['a'].cget('text'), p.titles['b'].cget('text')), ('정상 A', '불량 B'))
            finally:
                with _patch('tkinter.messagebox.askyesno', return_value=True):
                    hub.request_close()
                try:
                    root.destroy()
                except tk.TclError:
                    pass

    def test_p0_1_two_normals_are_never_a_defect_comparison(self):
        """정상 N1/N2를 직접 골라 100/120 px를 저장: +20 px는 ‘B − A’ (정상 A, 정상 B)이고 어디에도 불량 비교로 나가지 않음."""
        import pair_panel
        with tempfile.TemporaryDirectory() as t:
            t, project, (n1, n2, d1) = self.case(t, ['N1', 'N2', 'D1'])
            state = gc.load_state(project)
            state['entries'] = [dict(side=s, path=str(p), status='pending') for s, p in
                                (('normal', n1), ('normal', n2), ('defect', d1))]
            gc.save_state(project, state)
            root = tk.Tk()
            try:
                frame = tk.Frame(root); frame.pack(fill='both', expand=True)
                p = pair_panel.PairPanel(frame, project); root.update()
                p.pickers['b'].current(1); p.choose('b'); root.update()
                self.assertEqual((p.a.path.name, p.b.path.name), ('N1.png', 'N2.png'))
                self.assertEqual((p.titles['a'].cget('text'), p.titles['b'].cget('text')), ('정상 A', '정상 B'))
                p.panel_shown(); root.update()                    # the user's pick stays
                self.assertEqual(p.b.path.name, 'N2.png')
                record, rows, excel, slides = self.saved(p)
                self.assertEqual(record['measurements'][0]['difference'], 20)
                self.assertEqual((record['roles']['confirmed'], record['difference_definition'],
                                  record['roles']['b_label']), (False, 'B − A', '정상 B'))
                self.assertEqual((rows[0][3], rows[0][7]), ('정상 A', '정상 B'))
                self.assertEqual(rows[1][-1], 'N2.png (정상부)')
                text = json.dumps(record, ensure_ascii=False) + ' '.join(map(str, rows)) + str(excel) + slides
                self.assertNotIn('불량 B', text)
                self.assertNotIn('정상·불량 두 장 비교', slides)
                self.assertEqual(excel[4][2:5], ['정상 A', '정상 B', '차이 (B − A)'])
                p.close()
            finally:
                root.destroy()

    def test_p0_1_measured_first_then_roles_asks_before_replacing(self):
        """역할을 정하기 전에 측정을 시작했다면, 역할 지정 뒤 돌아와도 측정점을 지우지 않음: 물어보고 ‘아니요’면 그대로,
        ‘예’면 그때 N1/D1로 바꿈."""
        import pair_panel
        from unittest.mock import patch as _patch
        with tempfile.TemporaryDirectory() as t:
            t, project, (n1, n2, d1) = self.case(t, ['N1', 'N2', 'D1'])
            root = tk.Tk()
            try:
                frame = tk.Frame(root); frame.pack(fill='both', expand=True)
                p = pair_panel.PairPanel(frame, project); root.update()
                self.assertEqual((p.a.path.name, p.b.path.name), ('N1.png', 'N2.png'))   # no roles yet
                p.rows = [__import__('pair_compare').PairRow('가로', [[100, 100], [200, 100]], [[100, 100], [220, 100]])]
                state = gc.load_state(project)
                state['entries'] = [dict(side=s, path=str(x), status='pending') for s, x in
                                    (('normal', n1), ('normal', n2), ('defect', d1))]
                gc.save_state(project, state)
                with _patch('tkinter.messagebox.askyesno', return_value=False) as asked:
                    p.panel_shown(); root.update()
                self.assertEqual(asked.call_count, 1)
                self.assertEqual((p.a.path.name, p.b.path.name, len(p.rows)), ('N1.png', 'N2.png', 1))
                self.assertEqual(p.titles['b'].cget('text'), '정상 B')
                with _patch('tkinter.messagebox.askyesno', return_value=True) as asked:
                    p.panel_shown(); root.update()
                self.assertEqual(asked.call_count, 0)          # answered once: the pick is now the user's
                p2 = pair_panel.PairPanel(tk.Frame(root), project); root.update()
                p2.rows = list(p.rows)
                p2.owner = {'a': 'auto', 'b': 'auto'}
                with _patch('tkinter.messagebox.askyesno', return_value=True):
                    p2.panel_shown(); root.update()
                self.assertEqual((p2.a.path.name, p2.b.path.name), ('N1.png', 'D1.png'))
                p.close(); p2.close()
            finally:
                root.destroy()

    def test_p0_1_partial_or_no_roles_are_not_shown_as_confirmed(self):
        """역할이 일부만 있거나(N1만 정상) 두 장뿐이면 같은 이미지를 두 번 고르지 않고, 미확인 역할을 확정 표시하지 않음."""
        import pair_panel
        for names, known in ((['N1', 'X2', 'X3'], {'N1': 'normal'}), (['P1', 'P2'], {}), (['D1', 'X2'], {'D1': 'defect'})):
            with self.subTest(names=names), tempfile.TemporaryDirectory() as t:
                t, project, paths = self.case(t, names)
                state = gc.load_state(project)
                state['entries'] = [dict(side=known[p.stem], path=str(p), status='pending') for p in paths if p.stem in known]
                gc.save_state(project, state)
                root = tk.Tk()
                try:
                    frame = tk.Frame(root); frame.pack(fill='both', expand=True)
                    p = pair_panel.PairPanel(frame, project); root.update()
                    self.assertNotEqual(p.a.path, p.b.path)
                    self.assertNotEqual((p.titles['a'].cget('text'), p.titles['b'].cget('text')), ('정상 A', '불량 B'))
                    for side in 'ab':
                        if known.get(getattr(p, side).path.stem) is None:
                            self.assertEqual(p.titles[side].cget('text'), f'{side.upper()} (역할 미확인)')
                            self.assertFalse(p.pickers[side].get().startswith('['))
                    record, rows, excel, slides = self.saved(p)
                    self.assertFalse(record['roles']['confirmed'])
                    self.assertEqual(record['difference_definition'], 'B − A')
                    self.assertIn('역할 미확인', rows[1][-1] + rows[1][-2])
                    p.close()
                finally:
                    root.destroy()


class InstrumentLabels(unittest.TestCase):
    def test_p0_2_aperture_size_is_not_a_measurement(self):
        """동봉 샘플 A_Normal.png의 ‘Aperture Size = 30.00 um’은 측정값 후보에서 빠짐 (OCR 도구·여러 장 비교 모두)."""
        from measurement_ocr_v2 import RapidOCREngine, scan_image, ImageIdentity
        engine = RapidOCREngine()
        sample = BASE / 'checks/samples/Comparison/A_Normal.png'
        result = scan_image(ImageIdentity(sample, '1', 1), engine)
        size = [d for d in result.detections if 'aperture' in d.raw_text.lower()]
        self.assertTrue(size, [(d.raw_text, d.included) for d in result.detections])
        for d in size:
            self.assertFalse(d.included, (d.raw_text, d.note))
            self.assertIn('장비 정보', d.note)
        self.assertNotIn(('30.00', 'µm'), [(d.value_text, d.unit) for d in result.included_detections])
        read = gc.scan(sample, engine)
        self.assertNotIn(30.0, [d['value'] for d in read['detections'] if d['included']])

    def test_p0_2_instrument_names_anywhere(self):
        """이름 붙은 장비 설정값(Mag, WD, EHT, Detector, HFW …)은 장비 정보; ‘Spot-1’·‘Size’·‘CD’ 같은 측정 라벨은 아님."""
        from measurement_ocr_v2 import is_instrument_label
        for text in ('Aperture Size = 30.00 um', 'Mag = 50.00 K X', 'WD = 4.1 mm', 'EHT = 2.00 kV',
                     'Detector = InLens', 'HFW 2.07 µm', 'Spot size 3.0', 'Tilt 52°', 'Pixel Size = 2.0 nm'):
            self.assertTrue(is_instrument_label(text, ''), text)
        for text, name in (('123.4 nm', ''), ('CD = 45.6 nm', 'CD'), ('Depth 300 nm', 'Depth'),
                           ('Size 30 nm', 'Size'), ('W1 45 nm', 'W1'), ('Spot-1 = 456.7 nm', 'Spot-1')):
            self.assertFalse(is_instrument_label(text, name), text)

    def scan_and_save(self, image, name):
        """Real OCR → saved Excel numbers → group comparison's included values, with the source hash kept."""
        import hashlib
        from measurement_ocr_v2 import RapidOCREngine, scan_image, ImageIdentity, export_excel
        from openpyxl import load_workbook
        engine = RapidOCREngine()
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / f'{name}.png'
            image.save(path)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            result = scan_image(ImageIdentity(path, '1', 1), engine)
            out = Path(t) / f'{name}.xlsx'
            try:
                export_excel([result], out)
            except ValueError:                     # nothing left to save: no numbers in Excel at all
                excel = []
            else:
                sheet = load_workbook(out).worksheets[0]
                excel = sorted(c.value for row in sheet.iter_rows(min_row=2, max_row=2) for c in row
                               if isinstance(c.value, (int, float)))
            group = sorted((d['value'], d['unit']) for d in gc.scan(path, engine)['detections'] if d['included'])
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
        return result, excel, group

    def test_p0_2_each_number_by_its_own_label(self):
        """장비 분류는 파싱 때 숫자에 연결된 라벨로: ‘Spot-1 = 456.7 nm’는 실측, ‘Aperture Size = 30.00 um’만 제외 — 두 줄,
        한 줄, 쉼표 소수(30,00), 같은 숫자(30.00 um / 30.00 nm)를 한 줄에. 실제 OCR → 저장 Excel 다시 열기 → 여러 장 비교 입력값."""
        from PIL import ImageDraw
        from benchmark_regressions import test_font
        cases = (('two_lines', [(60, 80, 'Spot-1 = 456.7 nm'), (60, 420, 'Aperture Size = 30.00 um')], [456.7], 'nm'),
                 ('one_line', [(40, 420, 'Aperture Size = 30.00 um      CD = 456.7 nm')], [456.7], 'nm'),
                 ('comma', [(40, 420, 'Aperture Size = 30,00 um      CD = 456.7 nm')], [456.7], 'nm'),
                 ('same_number', [(40, 420, 'Aperture Size = 30.00 um      CD = 30.00 nm')], [30.0], 'nm'))
        for name, lines, kept, unit in cases:
            with self.subTest(name):
                image = Image.new('RGB', (1000, 600), (70, 70, 70))
                draw = ImageDraw.Draw(image)
                for x, y, text in lines:
                    draw.text((x, y), text, font=test_font(24), fill=(240, 240, 240))
                result, excel, group = self.scan_and_save(image, name)
                report = [(d.value_text, d.unit, d.point_name, d.label, d.included, d.note) for d in result.detections]
                self.assertEqual(excel, kept, report)
                self.assertEqual([v for v, u in group], kept, report)
                self.assertEqual({u for v, u in group}, {unit}, report)
                shown = [d for d in result.included_detections]
                self.assertEqual([(float(d.value_text), d.unit) for d in shown], [(kept[0], unit)], report)
                self.assertFalse(any('장비 정보' in d.note for d in shown), report)
                aperture = [d for d in result.detections if d.unit == 'µm']
                self.assertTrue(aperture and all(not d.included and '장비 정보 — 측정값 아님' in d.note
                                                 for d in aperture), report)

    def scan_columns(self, lines, name, size=24, background=(70, 70, 70)):
        """Real RapidOCR → saved Excel re-opened (column name, value) → ‘여러 장 비교’ included (value, unit)."""
        from PIL import ImageDraw
        from benchmark_regressions import test_font
        from measurement_ocr_v2 import RapidOCREngine, scan_image, ImageIdentity, export_excel
        from openpyxl import load_workbook
        image = Image.new('RGB', (1000, 600), background)
        draw = ImageDraw.Draw(image)
        for x, y, text in lines:
            draw.text((x, y), text, font=test_font(size), fill=(240, 240, 240))
        engine = RapidOCREngine()
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / f'{name}.png'
            image.save(path)
            result = scan_image(ImageIdentity(path, '1', 1), engine)
            out = Path(t) / f'{name}.xlsx'
            try:
                export_excel([result], out)
            except ValueError:
                excel = []
            else:
                sheet = load_workbook(out).worksheets[0]
                excel = sorted((h.value, c.value) for h, c in zip(sheet[1], sheet[2]) if isinstance(c.value, (int, float)))
            group = sorted((d['value'], d['unit']) for d in gc.scan(path, engine)['detections'] if d['included'])
        return result, excel, group

    def test_p0_2b_same_value_is_not_the_same_item(self):
        """한 줄에 같은 값·단위의 서로 다른 항목: 라벨이 다르면 따로 남음 — H1·H2는 둘 다 30 nm, HFW·CD는 순서와
        무관하게 CD만 남고 HFW는 장비 정보로 제외. 다른 단위도 그대로. (저장 Excel 열 이름·값, 여러 장 비교 입력)"""
        cases = (('H1_H2', 'H1 = 30.00 nm      H2 = 30.00 nm',
                  [('H1 (nm)', 30), ('H2 (nm)', 30)], [(30.0, 'nm'), (30.0, 'nm')], set()),
                 ('HFW_CD', 'HFW = 2.07 µm      CD = 2.07 µm',
                  [('CD (µm)', 2.07)], [(2.07, 'µm')], {('HFW', '2.07', 'µm')}),
                 ('CD_HFW', 'CD = 2.07 µm      HFW = 2.07 µm',
                  [('CD (µm)', 2.07)], [(2.07, 'µm')], {('HFW', '2.07', 'µm')}),
                 ('units', 'H1 = 30.00 nm      H2 = 30.00 µm',
                  [('H1 (nm)', 30), ('H2 (µm)', 30)], [(30.0, 'nm'), (30.0, 'µm')], set()))
        for name, line, excel_want, group_want, out_want in cases:
            with self.subTest(name):
                result, excel, group = self.scan_columns([(40, 420, line)], name)
                report = [(d.point_name, d.label, d.value_text, d.unit, d.included, d.note) for d in result.detections]
                self.assertEqual(excel, excel_want, report)
                self.assertEqual(group, group_want, report)
                left_out = {(d.point_name, d.value_text, d.unit) for d in result.detections if not d.included}
                if name.startswith(('HFW', 'CD')):
                    self.assertEqual(left_out, out_want, report)
                    self.assertTrue(all('장비' in d.note for d in result.detections if not d.included), report)
                else:
                    self.assertEqual(left_out, out_want, report)

    def test_p0_2c_neighbour_value_never_moves_over(self):
        """앞자리만 다른 이웃 항목(123.4 / 23.4, 456.7 / 6.7)이 한 줄에: 각자 값 그대로, 순서를 바꿔도 같음.
        1000×600 회색, DejaVu Sans 18, (310,320) 줄 + (310,200) W1 = 210.5 nm. 실제 RapidOCR → 저장 Excel 재열기
        (열 이름·숫자 셀) → 여러 장 비교 입력(값·단위)·검토 상태."""
        cases = (('123_23', 'H1 = 123.4 nm  H2 = 23.4 nm', [('H1 (nm)', 123.4), ('H2 (nm)', 23.4)]),
                 ('23_123', 'H1 = 23.4 nm  H2 = 123.4 nm', [('H1 (nm)', 23.4), ('H2 (nm)', 123.4)]),
                 ('456_6', 'H1 = 456.7 nm  H2 = 6.7 nm', [('H1 (nm)', 456.7), ('H2 (nm)', 6.7)]),
                 ('6_456', 'H1 = 6.7 nm  H2 = 456.7 nm', [('H1 (nm)', 6.7), ('H2 (nm)', 456.7)]))
        for name, line, want in cases:
            with self.subTest(name):
                result, excel, group = self.scan_columns([(310, 320, line), (310, 200, 'W1 = 210.5 nm')], name,
                                                         size=18, background=(128, 128, 128))
                report = [(d.point_name, d.value_text, d.unit, d.included, d.review_required, d.note,
                           [(x.text, x.item_index, x.value_text) for x in d.alternatives]) for d in result.detections]
                self.assertEqual(excel, sorted(want + [('W1 (nm)', 210.5)]), report)
                self.assertEqual(group, sorted([(v, 'nm') for _, v in want] + [(210.5, 'nm')]), report)
                shown = {d.point_name: (float(d.value_text), d.unit) for d in result.detections if d.included}
                self.assertEqual(shown, {**{k.split()[0]: (v, 'nm') for k, v in want}, 'W1': (210.5, 'nm')}, report)
                # the second item (the one a neighbour's digits could be moved onto) and W1 are never put under
                # review by the other item; the first item may be, only for a differing reading of its own
                # number (Windows RapidOCR read H1's 123.4 also as 23.4, its 456.7 as 156.7) — its value is kept
                review = {d.point_name: d.note for d in result.detections if d.included and d.review_required}
                self.assertLessEqual(set(review), {'H1'}, report)
                for note in review.values():
                    self.assertRegex(note, '앞자리 불일치|전체 OCR와 불일치', report)
                self.assertFalse([d for d in result.detections if not d.included], report)

    def test_p0_2b_one_point_read_in_two_tiles_counts_once(self):
        """인접 타일이 겹치는 자리(x 512~640)의 한 측정점: 여러 번 읽혀도 값은 하나."""
        result, excel, group = self.scan_columns([(560, 300, 'CD = 456.7 nm')], 'tile_edge')
        report = [(d.point_name, d.value_text, d.unit, d.included, len(d.alternatives)) for d in result.detections]
        self.assertEqual(excel, [('CD (nm)', 456.7)], report)
        self.assertEqual(group, [(456.7, 'nm')], report)
        self.assertEqual(len(result.detections), 1, report)
        self.assertGreaterEqual(len(result.detections[0].alternatives), 2, report)   # read more than once

    def test_p0_2b_unknown_identity_is_kept_for_review(self):
        """같은 자리·같은 값인데 같은 항목인지 알 수 없으면 합쳐 버리지 않고 검토로 남김(값에는 넣지 않음).
        라벨·이름·같은 토큰이 같은 항목임을 말할 때만 하나로 합침."""
        from measurement_ocr_v2 import (Box, ImageScanResult, OCRAttempt, _merge_full_image_attempts,
                                        exclude_instrument_labels)
        box = Box(100, 400, 300, 30)

        def merged(*attempts):
            result = ImageScanResult(Path('x.png'), '1', 1, 1000, 600)
            _merge_full_image_attempts(result, [a if isinstance(a, tuple) else (box, a) for a in attempts])
            exclude_instrument_labels(result)
            return [(d.point_name, d.value_text, d.unit, d.included, d.review_required, d.note) for d in result.detections]

        # the label of one reading is not known (not parsed from text): unsure → second kept, for review
        # (a reading with no text to place it, e.g. from a colour anchor)
        rows = merged(OCRAttempt('', 0.9, 'anchor', '2.07', 'µm', '', 0, None),
                      OCRAttempt('CD = 2.07 µm', 0.9, 'tile', '2.07', 'µm', 'CD', 0, 'CD'))
        self.assertEqual(len(rows), 2, rows)
        self.assertEqual(rows[1][3:5], (False, True), rows)
        self.assertIn('같은 항목인지 확인 필요', rows[1][5])
        # the same token read again (same text, same number in it): one item
        rows = merged(OCRAttempt('CD = 2.07 µm', 0.9, 'full', '2.07', 'µm', 'CD', 0, 'CD'),
                      OCRAttempt('CD = 2.07 µm', 0.8, 'tile', '2.07', 'µm', 'CD', 0, 'CD'))
        self.assertEqual(len(rows), 1, rows)
        # a tile edge cut the label (‘Aperture Size’ → ‘ze’) of the same text: one item, still the instrument
        line = 'Aperture Size = 30.00 um  CD = 456.7 nm'
        rows = merged(OCRAttempt(line, 0.9, 'full', '30.00', 'µm', 'Aperture Size', 0, 'Aperture Size'),
                      OCRAttempt('ze = 30.00 um  CD = 456.7 nm', 0.8, 'tile', '30.00', 'µm', 'ze', 0, 'ze'))
        self.assertEqual([(r[1], r[3]) for r in rows], [('30.00', False)], rows)
        # a tile edge cut the front of the number and its label (Windows RapidOCR read ‘i 6.7 nm’ from
        # ‘Spot-1 = 456.7 nm’): the same item, kept as 456.7 nm for review, never a second value
        rows = merged((box, OCRAttempt('Spot-1 = 456.7 nm', 0.9, 'full', '456.7', 'nm', 'Spot-1', 0, 'Spot-1')),
                      (Box(220, 400, 180, 30), OCRAttempt('i 6.7 nm', 0.8, 'tile', '6.7', 'nm', '', 0, 'i')))
        self.assertEqual([(r[0], r[1], r[3], r[4]) for r in rows], [('Spot-1', '456.7', True, True)], rows)
        self.assertIn('앞자리 불일치', rows[0][5])
        # the same digits at the end, but the number of the next item in the line (where H2's number sits):
        # never attached to H1, never H1's value changed
        line = 'H1 = 123.4 nm  H2 = 23.4 nm'
        rows = merged((box, OCRAttempt(line, 0.9, 'full', '123.4', 'nm', 'H1', 0, 'H1')),
                      (Box(310, 400, 90, 30), OCRAttempt('23.4 nm', 0.8, 'tile', '23.4', 'nm', '', 0, '')))
        self.assertEqual(rows[0][:4], ('H1', '123.4', 'nm', True), rows)
        self.assertNotIn('앞자리 불일치', rows[0][5])
        self.assertTrue(all(r[1] == '23.4' for r in rows[1:]), rows)
        # nothing places the reading (its text holds no position to compare): a separate candidate, for review
        rows = merged((box, OCRAttempt(line, 0.9, 'full', '123.4', 'nm', 'H1', 0, 'H1')),
                      (box, OCRAttempt('23.4', 0.5, 'tile', '23.4', 'nm', '', 0, None)))
        self.assertEqual(rows[0][:4], ('H1', '123.4', 'nm', True), rows)
        # two labelled items with the same value: both stay
        rows = merged(OCRAttempt('H1 = 30.00 nm  H2 = 30.00 nm', 0.9, 'full', '30.00', 'nm', 'H1', 0, 'H1'),
                      OCRAttempt('H1 = 30.00 nm  H2 = 30.00 nm', 0.9, 'full', '30.00', 'nm', 'H2', 1, 'H2'))
        self.assertEqual([(r[0], r[3]) for r in rows], [('H1', True), ('H2', True)], rows)

    def test_p0_2_unsure_is_kept_for_review(self):
        """다른 판독 일부에만 장비명이 섞이면(귀속이 애매함) 값을 빼지 않고 검토로 남김."""
        from measurement_ocr_v2 import (Box, MeasurementDetection, OCRAttempt, ImageScanResult,
                                        exclude_instrument_labels, parse_measurement_items)
        def attempt(text):
            item = parse_measurement_items(text)[-1]
            return OCRAttempt(text, .6, 'contrast', item.value_text, item.unit, item.point_name, label=item.label)
        item = MeasurementDetection('d1', Box(10, 10, 80, 20), 1000, 600, value_text='30.00', unit='µm',
                                    raw_text='30.00 um', confidence=.9, source_mode='raw', label='',
                                    alternatives=[attempt(t) for t in
                                                  ('Aperture Size = 30.00 um', 'CD = 30.00 um', 'W2 = 30.00 um')])
        result = ImageScanResult(Path('x.png'), '1', 1, 1000, 600)
        result.detections.append(item)
        exclude_instrument_labels(result)
        self.assertTrue(item.included)
        self.assertTrue(item.review_required)
        self.assertIn('장비 정보일 수 있음', item.note)


class ExternalResults(unittest.TestCase):
    def test_p0_3_result_saved_outside_counts(self):
        """OCR Excel을 사례 폴더 밖(공유 폴더)에 저장해도 진행 현황·통합 보고서가 읽음."""
        from measurement_ocr_v2 import export_excel
        from test_regressions_v22 import SimpleExcelTests
        from suite import case_results as cr
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            project = Project.create(t / 'case', '바깥 저장')
            share = t / 'share'
            share.mkdir()
            results = SimpleExcelTests().results()
            for r in results:
                r.path = share / r.path.name
                Image.new('RGB', (200, 150), 'gray').save(r.path)
            out = share / '측정값.xlsx'
            export_excel(results, out)
            project.record_output('ocr', out)
            self.assertIn(out.resolve(), [p.resolve() for p, tool, _ in project.results() if tool == 'ocr'])
            status = cr.case_status(project)
            self.assertTrue(status['ocr']['done'], status['ocr'])
            path, headers, rows = cr.latest_ocr(project)
            self.assertEqual(Path(path).resolve(), out.resolve())
            self.assertTrue(rows)
            report = load_workbook(cr.build_report(project))
            self.assertIn('측정값 (OCR)', report.sheetnames)
            text = ' '.join(str(c.value) for row in report['측정값 (OCR)'].iter_rows() for c in row if c.value)
            for r in results:
                self.assertIn(r.path.name, text)


class GroupScreen(unittest.TestCase):
    """Three normal and three defect images, one measurement (CD), clearly different."""

    def panel(self, t):
        import group_panel
        project = Project.create(Path(t) / 'case', '여러 장')
        root = tk.Tk()
        root.geometry('1320x850')
        frame = tk.Frame(root)
        frame.pack(fill='both', expand=True)
        g = group_panel.GroupPanel(frame, project)
        es = [entry('normal', Path(t) / f'정상_{i}.png', v) for i, v in enumerate((100.0, 101.0, 99.5))]
        es += [entry('defect', Path(t) / f'불량_{i}.png', v) for i, v in enumerate((110.0, 111.0, 109.5))]
        g.state['entries'] = es
        g.persist()
        g.refresh()
        root.update()
        return root, g

    def test_p0_4_no_save_without_a_real_verdict(self):
        """설계 미확정 · Δ 확인 필요만 있으면 저장 버튼이 꺼지고 이유가 보임; 확정 판정이 생기면 켜짐."""
        with tempfile.TemporaryDirectory() as t:
            root, g = self.panel(t)
            try:
                self.assertEqual(g.results[0]['level'], 'design')
                self.assertTrue(g.save_button.instate(['disabled']))
                self.assertIn('독립 단위', g.save_why.get())
                g.design_choice.set(gc.DESIGNS['image']); g.choose_design(); root.update()
                self.assertEqual(g.results[0]['level'], 'pending')
                self.assertTrue(g.save_button.instate(['disabled']))
                self.assertIn('Δ', g.save_why.get())
                g.confirm_deltas({g.items[0]['id']: 2.0}); root.update()
                self.assertIn(g.results[0]['level'], ('diff', 'equiv', 'unclear'))
                self.assertFalse(g.save_button.instate(['disabled']))
                self.assertEqual(g.save_why.get(), '')
            finally:
                root.destroy()

    def observed_files(self, folder, project):
        """The observed-only save opened again: its Excel, record, the case report sheet, the progress summary,
        the slide text."""
        from openpyxl import load_workbook
        from suite import case_results as cr
        from suite.case_pptx import build_pptx
        from pptx import Presentation
        book = load_workbook(next(folder.glob('*.xlsx')))
        record = json.loads((folder / gc.RECORD).read_text('utf-8'))
        report = load_workbook(cr.build_report(project))['정상·불량 여러장 비교']
        status = cr.case_status(project)['comparison']
        deck = Presentation(build_pptx(project))
        slides = ' '.join(sh.text_frame.text for sl in deck.slides for sh in sl.shapes if sh.has_text_frame)
        return book, record, report, status, slides

    def test_p0_8_observed_only_save(self):
        """판정 전(설계 미확정 · Δ 미확인)에도 [관찰값만 저장 (판정 없음)]으로 중간 저장: 확정 판정 저장 버튼은 그대로 꺼짐,
        이름 끝 ‘_관찰값만’, 결론 시트 첫 줄 고지, p·신뢰구간·판정 없음, 통합 보고서·진행 현황·PPT에 ‘관찰 기록(판정 없음)’."""
        note = '판정 전 관찰 기록입니다 · p·신뢰구간·판정이 없습니다'
        with tempfile.TemporaryDirectory() as t:
            root, g = self.panel(t)
            try:
                for design in ('unconfirmed', 'image'):          # design not set · design set but Δ not confirmed
                    if design == 'image':
                        g.design_choice.set(gc.DESIGNS['image']); g.choose_design(); root.update()
                    self.assertTrue(g.save_button.instate(['disabled']), design)
                    self.assertFalse(g.observed_button.instate(['disabled']), design)
                    self.assertEqual(g.observed_button.cget('text'), '관찰값만 저장 (판정 없음)')
                    right = root.winfo_rootx() + root.winfo_width()
                    for b in (g.observed_button, g.save_button):     # both in the 1320 px window, not cut
                        self.assertTrue(b.winfo_ismapped())
                        self.assertLessEqual(b.winfo_rootx() + b.winfo_width(), right)
                        self.assertGreaterEqual(b.winfo_width(), b.winfo_reqwidth() - 1)
                    folder = g.save_observed()
                    root.update()
                    self.assertIsNotNone(folder, g.status.get())
                    self.assertTrue(folder.name.endswith('_관찰값만'), folder.name)
                    self.assertTrue(g.save_button.instate(['disabled']), design)     # never opened by this
                    xlsx = next(folder.glob('*.xlsx'))
                    self.assertTrue(xlsx.stem.endswith('_관찰값만'), xlsx.name)
                    book, record, report, status, slides = self.observed_files(folder, g.project)
                    first = book['결론']['A1'].value
                    self.assertEqual(first, note, design)
                    table = book['항목별 비교']
                    heads = [c.value for c in table[1]]
                    for row in table.iter_rows(min_row=2, values_only=True):
                        if not row[0]:
                            continue
                        for name in ('95% CI 하한', '95% CI 상한', '90% CI 하한', '90% CI 상한', 'p값'):
                            self.assertIn(row[heads.index(name)], (None, ''), (design, name, row))
                        self.assertEqual(row[heads.index('판정')], '관찰 기록(판정 없음)', row)
                    self.assertTrue(record['observed_only'])
                    self.assertEqual(record['design']['state'], '관찰 기록(판정 없음)')
                    self.assertTrue(record['conclusion']['headline'].startswith('관찰 기록(판정 없음)'),
                                    record['conclusion']['headline'])
                    self.assertTrue(all(r.get('p') is None and not r.get('ci95') for r in record['results']))
                    self.assertIn('관찰 기록(판정 없음)', str(report['A2'].value))
                    self.assertIn('관찰 기록(판정 없음)', json.dumps(status, ensure_ascii=False, default=str))
                    self.assertIn('관찰 기록(판정 없음)', slides)
                    for word in ('차이 있음', '실무적으로 동등', '판단 불가'):
                        self.assertNotIn(word, str(report['A2'].value))
            finally:
                root.destroy()

    def test_b2_confirmed_verdict_stays_the_headline(self):
        """B-2: 확정 판정 저장 뒤 관찰값만 저장(더 최신)을 눌러도 진행 현황·통합 보고서(요약 A3·비교 시트)·PPT의 대표
        결론은 확정 판정 — 관찰 기록은 보조로만. 이때 [관찰값만 저장]은 먼저 묻고, ‘아니요’면 저장하지 않음.
        관찰 기록만 있을 때는 그것이 대표."""
        import group_panel
        from openpyxl import load_workbook
        from suite import case_results as cr
        from suite.case_pptx import build_pptx
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as t:
            root, g = self.panel(t)
            asked = []
            answer = [False]
            original = group_panel.messagebox.askyesno
            group_panel.messagebox.askyesno = lambda *a, **k: asked.append(a) or answer[0]
            try:
                g.design_choice.set(gc.DESIGNS['image']); g.choose_design(); root.update()
                g.confirm_deltas({g.items[0]['id']: 2.0}); root.update()
                self.assertFalse(g.save_button.instate(['disabled']))
                # a verdict can be saved now: the observed save asks first; ‘no’ saves nothing
                self.assertIsNone(g.save_observed())
                self.assertEqual(len(asked), 1)
                self.assertIn('확정 판정', ' '.join(map(str, asked[0])))
                self.assertEqual(cr.group_comparison_records(g.project), [])
                confirmed = g.save()
                self.assertIsNotNone(confirmed)
                verdict = json.loads((confirmed / gc.RECORD).read_text('utf-8'))['conclusion']['headline']
                self.assertFalse(verdict.startswith('관찰 기록'), verdict)
                time.sleep(1.1)                                  # the observation record is newer on disk
                answer[0] = True
                observed = g.save_observed()
                self.assertIsNotNone(observed)
                self.assertEqual(len(asked), 2)
                self.assertGreater(observed.stat().st_mtime, confirmed.stat().st_mtime)
                status = cr.case_status(g.project)['comparison']
                text = json.dumps(status, ensure_ascii=False, default=str)
                self.assertIn(verdict, text)
                book = load_workbook(cr.build_report(g.project))
                summary = ' '.join(str(c.value) for row in book['요약'].iter_rows() for c in row if c.value)
                self.assertIn(verdict, summary)
                sheet = book['정상·불량 여러장 비교']
                self.assertIn(verdict, str(sheet['A2'].value))
                self.assertNotIn('관찰 기록(판정 없음) —', str(sheet['A2'].value))
                self.assertIn('관찰 기록(판정 없음)', str(sheet['A1'].value))   # the later observation, as a side note
                deck = Presentation(build_pptx(g.project))
                slides = ' '.join(sh.text_frame.text for sl in deck.slides for sh in sl.shapes if sh.has_text_frame)
                self.assertIn(verdict, slides)
            finally:
                group_panel.messagebox.askyesno = original
                root.destroy()

    def test_p0_8_observed_button_needs_a_reading(self):
        """판독된 비교 결과가 없으면 [관찰값만 저장]도 꺼짐."""
        import group_panel
        with tempfile.TemporaryDirectory() as t:
            project = Project.create(Path(t) / 'case', '빈 비교')
            root = tk.Tk()
            root.geometry('1320x850')
            try:
                frame = tk.Frame(root)
                frame.pack(fill='both', expand=True)
                g = group_panel.GroupPanel(frame, project)
                g.refresh()
                root.update()
                self.assertTrue(g.observed_button.instate(['disabled']))
                self.assertTrue(g.save_button.instate(['disabled']))
            finally:
                root.destroy()

    def test_p0_5_one_click_independent_unit(self):
        """독립 단위 미확정: 결론 칸의 [사진 1장 = 서로 다른 패널]을 누르면 바로 다시 계산되어 판정 칸이 바뀜; 콤보는 안 잘림."""
        with tempfile.TemporaryDirectory() as t:
            root, g = self.panel(t)
            try:
                self.assertEqual(g.item_tree.set(g.items[0]['key'], 'verdict'), '설계 미확정')
                self.assertTrue(g.design_bar.winfo_ismapped())
                buttons = {b.cget('text'): b for b in g.design_bar.winfo_children() if hasattr(b, 'invoke')}
                self.assertIn('사진 1장 = 서로 다른 패널', buttons)
                self.assertIn('같은 폴더 = 같은 패널', buttons)
                buttons['사진 1장 = 서로 다른 패널'].invoke(); root.update()
                self.assertEqual(g.state.get('design'), 'image')
                self.assertEqual(g.design_choice.get(), gc.DESIGNS['image'])
                self.assertNotEqual(g.item_tree.set(g.items[0]['key'], 'verdict'), '설계 미확정')
                self.assertFalse(g.design_bar.winfo_ismapped())
                g.confirm_deltas({g.items[0]['id']: 2.0}); root.update()
                self.assertEqual(g.item_tree.set(g.items[0]['key'], 'verdict'), '차이 있음')
                longest = max(len(v) for v in gc.DESIGNS.values())
                self.assertGreaterEqual(int(g.design_box.cget('width')), longest)
                self.assertGreaterEqual(g.design_box.winfo_width(), g.design_box.winfo_reqwidth() - 2)
            finally:
                root.destroy()

    def test_p0_6_delta_batch_and_unconfirmed_value_banner(self):
        """Δ 미확인 항목이 있으면 [Δ 일괄 확인] 배너 → 팝업의 제안값을 한 번에 확정; ‘?’ 값이 빠지면 경고 배너와 이동 버튼."""
        with tempfile.TemporaryDirectory() as t:
            root, g = self.panel(t)
            try:
                g.design_choice.set(gc.DESIGNS['image']); g.choose_design(); root.update()
                self.assertTrue(g.delta_bar.winfo_ismapped())
                self.assertIn('Δ 확인 필요 1개', g.delta_text.get())
                g.delta_button.invoke(); root.update()
                popup = g.delta_popup
                self.assertIsNotNone(popup)
                key = g.items[0]['id']
                self.assertEqual(float(popup.values[key].get()), g.results[0]['delta'])   # the suggestion, editable
                popup.ok.invoke(); root.update()
                self.assertTrue(g.results[0]['delta_confirmed'])
                self.assertIn(g.results[0]['level'], ('diff', 'equiv', 'unclear'))
                self.assertFalse(g.delta_bar.winfo_ismapped())
                self.assertFalse(g.review_bar.winfo_ismapped())
                # an unsure reading (‘?’) is left out of the comparison: say so, and go to it
                e = g.entries()[4]
                e['detections'][0]['review'] = True
                g.refresh(); root.update()
                self.assertTrue(g.review_bar.winfo_ismapped())
                # 2026-12-15 보완 ①-2: 확인 단계 문구가 ‘확인 필요 n건 (종류별)’로 바뀜 — 빠진 값 수를 알리는 뜻은 그대로
                self.assertEqual(g.review_text.get(), '확인 필요 1건 (판독 확인 1건) — 확인 전 값 1개가 비교에서 빠져 있습니다')
                g.review_button.invoke(); root.update()
                self.assertEqual(g.value_tree.selection(), ('4',))
            finally:
                root.destroy()


class OneClickAnalysis(unittest.TestCase):
    def test_p0_7_one_press_reads_and_analyses(self):
        """파일만 고르고 ‘분석 요청’ 1번: 표 구조를 읽고 이어서 분석해 결과 탭으로 감. Δ 칸 옆에 뜻·제안값 안내와
        [제안값으로 다시 분석]: 제안값을 Δ 칸에 넣고 다시 분석(사용자가 확인한 Δ로 판정)."""
        from suite.ui import Hub
        from data_stats import PAIR
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            case = Project.create(path, '분석 1클릭')
            case.add_inputs([BASE / 'checks/samples/DIDOV/paired.csv'])
            root = tk.Tk()
            hub = Hub(root, path)
            hub.reload_projects(case.id)
            root.update()
            try:
                hub.choose_tool(next(t for t in hub.tools if t.id == 'statistics_tool'))  # 도구 재편 단계 1: 메뉴에서 빠짐, 직접 열기; root.update()
                app = hub.active.app
                self.assertIsNone(app.table)
                app.runbutton.invoke()
                self.assertTrue(wait(root, lambda: app.result is not None), app.status.get())
                self.assertNotEqual(app.var['mode'].get(), PAIR)         # numbers alone never pair (P0-7 2차)
                self.assertFalse(app.result['test']['paired'])
                self.assertEqual(app.tabs.select(), str(app.verdict_tab))
                self.assertIn('기준 평균의 5%', app.delta_help.cget('text'))
                self.assertEqual(app.result['test']['delta_note'][:3], '제안값')
                suggested = app.result['test']['delta']
                app.suggest_button.invoke()
                self.assertTrue(wait(root, lambda: not app.busy and app.result is not None
                                     and app.result['test']['delta_note'] == '사용자 지정'), app.status.get())
                self.assertAlmostEqual(app.result['test']['delta'], suggested, places=6)
                self.assertNotEqual(app.var['delta'].get(), '')
            finally:
                root.destroy()


class PairedOnlyWhenConfirmed(unittest.TestCase):
    """P0-7: 정상·불량이 같은 번호(P1~P5)를 다시 썼다고 같은 패널로 짝짓지 않음; Δ 확인과 설계 확인은 따로."""

    ROWS = ([('P%d' % i, '정상', v) for i, v in enumerate(('0.100', '0.120', '0.140', '0.160', '0.180'), 1)]
            + [('P%d' % i, '불량', v) for i, v in enumerate(('0.102', '0.123', '0.143', '0.164', '0.185'), 1)])

    def setUp(self):
        from suite.ui import Hub
        self.dir = tempfile.TemporaryDirectory()
        path = Path(self.dir.name)
        csv_path = path / 'reused_numbers.csv'
        csv_path.write_text('Panel ID,구분,CD (µm)\n' + ''.join(f'{a},{b},{c}\n' for a, b, c in self.ROWS), 'utf-8-sig')
        case = Project.create(path, '번호 재사용')
        case.add_inputs([csv_path])
        self.root = tk.Tk()
        self.hub = Hub(self.root, path)
        self.hub.reload_projects(case.id)
        self.root.update()
        self.hub.choose_tool(next(t for t in self.hub.tools if t.id == 'statistics_tool'))  # 도구 재편 단계 1: 메뉴에서 빠짐, 직접 열기
        self.root.update()
        self.app = self.hub.active.app

    def tearDown(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass
        self.dir.cleanup()

    def run_once(self):
        app = self.app
        before = app.result
        app.runbutton.invoke()
        self.assertTrue(wait(self.root, lambda: not app.busy and app.result is not None and app.result is not before),
                        app.status.get())
        from data_verdict import verdict
        return app.result, verdict(app.result)

    def test_p0_7_reused_numbers_are_not_pairs(self):
        from data_stats import PAIR, GROUP
        app = self.app
        r, v = self.run_once()                                   # one press: read + descriptive statistics
        self.assertEqual(app.var['mode'].get(), GROUP)
        self.assertIn(app.var['id'].get(), ('', '(없음)', None) + (('(없음)',) if True else ()))
        self.assertFalse(r['test']['paired'])
        self.assertFalse(r['test']['design']['independent'])
        self.assertNotEqual(v['label'], '실무적으로 동등')
        app.var['delta'].set('0.007')                            # Δ 7 nm, in the table's unit (µm)
        r, v = self.run_once()
        self.assertNotEqual(v['label'], '실무적으로 동등', v)
        self.assertFalse(r['test']['paired'])
        # ‘제안값으로 다시 분석’ confirms only Δ — never the design
        app.var['delta'].set('')
        r, v = self.run_once()
        app.suggest_button.invoke()
        self.assertTrue(wait(self.root, lambda: not app.busy and app.result['test']['delta_note'] == '사용자 지정'))
        self.assertFalse(app.result['test']['paired'])
        self.assertFalse(app.result['test']['design']['independent'])
        self.assertFalse(app.var['paired'].get() or app.var['independent'].get())
        # the user confirms independent panels: Welch, Δ 0.007 µm → 판단 불가
        app.var['independent'].set(True)
        app.var['delta'].set('0.007')
        r, v = self.run_once()
        self.assertTrue(r['test']['design']['independent'])
        self.assertFalse(r['test']['paired'])
        self.assertEqual(v['label'], '판단 불가', v)
        # the same Δ written as 7 nm (unit set to nm) gives the same verdict
        app.var['unit'].set('nm'); app.var['delta'].set('7')
        r2, v2 = self.run_once()
        self.assertEqual(v2['label'], '판단 불가')
        self.assertAlmostEqual(r['test']['delta'], r2['test']['delta'], places=9)   # 0.007 µm and 7 nm: one Δ
        self.assertEqual(r['verdict'] if 'verdict' in r else v['label'], v2['label'] if 'verdict' not in r else r2['verdict'])

    def test_p0_7_confirmed_pairs_still_pair(self):
        """대조: 사용자가 대응 설계를 확인하면(같은 패널을 정상·불량으로 측정) 대응 분석, Δ 0.007 µm."""
        from data_stats import PAIR
        app = self.app
        self.run_once()
        app.var['paired'].set(True); app.pairing_changed()
        self.assertEqual((app.var['mode'].get(), app.var['id'].get()), (PAIR, 'Panel ID'))
        app.var['delta'].set('0.007')
        r, v = self.run_once()
        self.assertTrue(r['test']['paired'])
        self.assertEqual(r['test']['delta_note'], '사용자 지정')
        self.assertEqual(v['label'], '실무적으로 동등', v)


class OcrTableLayouts(unittest.TestCase):
    """B-1: OCR 기본 저장(Excel에 이미지 넣기 = 측정값 열이 ‘파일명’ 앞)과 이미지 없이(측정값 열이 ‘파일명’ 뒤) 저장한
    두 배치 모두: 통합 보고서 ‘측정값 (OCR)’의 값 열과 진행 현황의 ‘측정 항목 N개’가 같음 — 실제 RapidOCR 판독을 저장·재개봉."""

    @classmethod
    def setUpClass(cls):
        from PIL import ImageDraw
        from benchmark_regressions import test_font
        from measurement_ocr_v2 import RapidOCREngine, scan_image, ImageIdentity
        cls.dir = tempfile.TemporaryDirectory()
        image = Image.new('RGB', (1000, 600), (70, 70, 70))
        draw = ImageDraw.Draw(image)
        draw.text((60, 80), 'W2 = 345.6 nm', font=test_font(24), fill=(240, 240, 240))
        draw.text((60, 300), 'W1 = 210.5 nm', font=test_font(24), fill=(240, 240, 240))
        cls.image = Path(cls.dir.name) / 'P1_정상.png'
        image.save(cls.image)
        cls.result = scan_image(ImageIdentity(cls.image, 'P1', 1), RapidOCREngine())

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_b1_value_columns_before_and_after_the_file_name(self):
        from openpyxl import load_workbook
        from measurement_ocr_v2 import export_excel
        from suite import case_results as cr
        for layout, cell in (('이미지 포함 (기본)', (17.0, 80.0)), ('이미지 없음', None)):
            with self.subTest(layout), tempfile.TemporaryDirectory() as t:
                case = Project.create(Path(t), 'OCR 배치')
                case.add_inputs([self.image])
                out = case.output_dir('ocr') / 'OCR_측정값.xlsx'
                export_excel([self.result], out, image_cell=cell)
                names = [c.value for c in load_workbook(out)['측정 데이터'][1]]
                values = [n for n in names if n and cr.VALUE_HEADER.match(str(n)) and n not in cr.OCR_TAIL]
                where = names.index('파일명') if '파일명' in names else None
                self.assertEqual(sorted(values), ['W1 (nm)', 'W2 (nm)'], names)
                if cell:                                     # the layout this check is about: values come first
                    self.assertTrue(where is None or all(names.index(v) < where for v in values), names)
                # the readings saved as approved values (a reading left for review is not a value)
                approved = {f'{d.point_name} ({d.unit})': float(d.value_text) for d in self.result.detections
                            if d.included and not d.review_required}
                headers, rows = cr.read_ocr_table(out)
                self.assertEqual(sorted(headers), sorted(values), (layout, names))
                self.assertEqual(len(rows), 1, layout)
                self.assertEqual({k: v[0] for k, v in rows[0]['values'].items()}, approved, layout)
                self.assertEqual(rows[0]['sample'], 'P1', layout)
                self.assertEqual(rows[0]['file'], self.image.name, layout)
                status = cr.case_status(case)['ocr']
                self.assertIn(f'측정 항목 {len(values)}개', json.dumps(status, ensure_ascii=False, default=str), layout)
                sheet = load_workbook(cr.build_report(case))['측정값 (OCR)']
                shown = [c.value for c in sheet[2]]
                self.assertEqual(shown[:2], ['시료', '파일명'], layout)
                self.assertEqual(sorted(v for v in shown[2:] if v), sorted(values), layout)
                line = dict(zip(shown, [c.value for c in sheet[3]]))
                self.assertEqual((line['시료'], line['파일명']), ('P1', self.image.name), layout)
                self.assertEqual({k: line[k] for k in approved}, approved, layout)


class StatisticsCheckboxes(unittest.TestCase):
    """기본 창 1320×850(및 1366·1440 노트북 폭): 설정의 두 체크박스(독립 시료·대응 분석)가 창 안에 잘림 없이 보이고
    눌러짐 — 대응 분석은 이 체크박스로만 허용되므로 보이지 않으면 대응 분석 자체를 못 함."""

    def test_both_checkboxes_inside_the_default_window(self):
        from suite.ui import Hub
        for width, height in ((1320, 850), (1366, 768), (1440, 900)):
            with self.subTest(f'{width}x{height}'), tempfile.TemporaryDirectory() as t:
                path = Path(t)
                case = Project.create(path, '창 폭')
                root = tk.Tk()
                try:
                    root.geometry(f'{width}x{height}+0+0')
                    hub = Hub(root, path)
                    root.geometry(f'{width}x{height}+0+0')
                    hub.reload_projects(case.id)
                    hub.choose_tool(next(t for t in hub.tools if t.id == 'statistics_tool'))  # 도구 재편 단계 1: 메뉴에서 빠짐, 직접 열기
                    root.update()
                    app = hub.active.app
                    app.panel_shown()
                    root.update()
                    boxes = {}
                    stack = [app.frame if hasattr(app, 'frame') else root]
                    while stack:
                        w = stack.pop()
                        stack.extend(w.winfo_children())
                        if w.winfo_class() == 'TCheckbutton':
                            boxes[str(w.cget('text'))] = w
                    right = root.winfo_rootx() + root.winfo_width()
                    for key in ('각 행이 서로 다른 시료', '같은 패널을 정상·불량으로 짝지어 측정함 (대응 분석)'):
                        w = next(b for text, b in boxes.items() if text.startswith(key))
                        self.assertTrue(w.winfo_ismapped(), key)
                        self.assertLessEqual(w.winfo_rootx() + w.winfo_width(), right,
                                             (key, w.winfo_rootx(), w.winfo_width(), right))
                        self.assertGreaterEqual(w.winfo_width(), w.winfo_reqwidth() - 1, key)   # not cut
                    paired = next(b for text, b in boxes.items() if '대응 분석' in text and text.startswith('같은'))
                    paired.invoke()
                    root.update()
                    self.assertTrue(app.var['paired'].get())
                finally:
                    root.destroy()


class PairEvidence(unittest.TestCase):
    """P0-7 3차: 대응 분석은 계산 직전의 한 검증(data_stats.paired_design)을 거침 — 기본 화면·고급 설정·정량 비교 기록·Δ 버튼.
    서로 다른 패널 정상 [100,120,140,160,180], 불량 [102,123,144,165,184] nm, 번호 P1~P5 재사용."""

    NORMAL = (100, 120, 140, 160, 180)
    DEFECT = (102, 123, 144, 165, 184)

    def setUp(self):
        from suite.ui import Hub
        self.dir = tempfile.TemporaryDirectory()
        path = Path(self.dir.name)
        self.csv = path / 'different_panels.csv'
        self.csv.write_text('Panel ID,구분,CD (nm)\n' + ''.join(
            f'P{i},정상,{a}\nP{i},불량,{b}\n' for i, (a, b) in enumerate(zip(self.NORMAL, self.DEFECT), 1)), 'utf-8-sig')
        self.case = Project.create(path, '다른 패널')
        self.case.add_inputs([self.csv])
        m = dict(mode='CD', axis='가로', unit='nm', points=[[0, 0], [100, 0]])
        for i, (a, b) in enumerate(zip(self.NORMAL, self.DEFECT), 1):
            folder = self.case.output_dir('comparison') / f'비교_{i}'
            folder.mkdir()
            side = lambda name, value, sha: dict(image=f'{name}.png', sha256=sha * 64, frame=1,
                                                 measurement=dict(m, value=value))
            (folder / '비교기록.json').write_text(json.dumps(dict(
                normal=side(f'N{i}', a, 'ABCDE'[i - 1]), defect=side(f'D{i}', b, 'FGHIJ'[i - 1]), delta=b - a)), 'utf-8')
        self.root = tk.Tk()
        self.hub = Hub(self.root, path)
        self.hub.reload_projects(self.case.id)
        self.root.update()
        self.hub.choose_tool(next(t for t in self.hub.tools if t.id == 'statistics_tool'))  # 도구 재편 단계 1: 메뉴에서 빠짐, 직접 열기
        self.root.update()
        self.app = self.hub.active.app

    def tearDown(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass
        self.dir.cleanup()

    def run_once(self):
        from data_verdict import verdict
        app, before = self.app, self.app.result
        app.runbutton.invoke()
        self.assertTrue(wait(self.root, lambda: not app.busy and app.result is not None and app.result is not before),
                        app.status.get())
        return app.result, verdict(app.result)

    def use(self, source):
        app = self.app
        BUNDLE_CMP = sys.modules[type(app).__module__].BUNDLE_CMP     # the statistics panel's own module
        app.panel_shown()
        app.source.set(BUNDLE_CMP if source == 'records' else str(self.csv.resolve()))
        app.source_change()
        self.assertTrue(app.files.get(app.source.get()), (source, list(app.files)))

    def not_equivalent_without_design(self, source, advanced=False):
        """Δ=7 nm confirmed, no design confirmed: never ‘실무적으로 동등’, never paired."""
        from data_stats import PAIR
        app = self.app
        self.use(source)
        r, v = self.run_once()
        if advanced:                             # 고급 설정: 분석 종류=대응 비교, 대응 키를 직접 고름
            app.var['mode'].set(PAIR)
            app.var['id'].set(app.pair_key)
        app.var['delta'].set('7')
        if source == 'records':
            app.var['unit'].set('nm')
        r, v = self.run_once()
        self.assertFalse(r['test']['paired'], (source, advanced))
        self.assertNotEqual(v['label'], '실무적으로 동등', (source, advanced, v))
        self.assertEqual(r['test']['delta_note'], '사용자 지정')
        return r

    def test_p0_7_csv_basic_screen(self):
        self.not_equivalent_without_design('csv')

    def test_p0_7_csv_advanced_settings(self):
        from data_stats import PAIR_UNCONFIRMED
        r = self.not_equivalent_without_design('csv', advanced=True)
        self.assertIn(PAIR_UNCONFIRMED, r['notes'])

    def test_p0_7_comparison_records(self):
        """정량 비교 기록의 쌍 ID(항목을 나란히 비교한 기록)는 같은 패널 반복 측정의 증거가 아님."""
        r = self.not_equivalent_without_design('records', advanced=True)
        self.assertEqual(self.app.pair_key, '쌍 ID')

    def test_p0_7_delta_button_confirms_only_delta(self):
        app = self.app
        self.use('csv')
        r, v = self.run_once()
        app.suggest_button.invoke()
        self.assertTrue(wait(self.root, lambda: not app.busy and app.result['test']['delta_note'] == '사용자 지정'))
        self.assertFalse(app.result['test']['paired'])
        self.assertFalse(app.result['test']['design']['independent'])

    def test_p0_7_independent_is_inconclusive_and_paired_still_pairs(self):
        """독립 설계 확인 → Welch, Δ 7 nm → ‘판단 불가’ · 대응 설계 확인(같은 번호 = 같은 패널) → 대응 분석."""
        app = self.app
        self.use('csv')
        self.run_once()
        app.var['independent'].set(True)
        app.var['delta'].set('7')
        r, v = self.run_once()
        self.assertTrue(r['test']['design']['independent'])
        self.assertFalse(r['test']['paired'])
        self.assertEqual(v['label'], '판단 불가', v)
        app.var['independent'].set(False)
        app.var['paired'].set(True); app.pairing_changed()
        r, v = self.run_once()
        self.assertTrue(r['test']['paired'])
        self.assertAlmostEqual(r['effect'], 3.6, places=6)


if __name__ == '__main__':
    unittest.main()
