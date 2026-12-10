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
    def test_p0_1_normal_first_vs_defect_first(self):
        """정상 3장·불량 3장(입력 순서 N1 N2 N3 D1 D2 D3): A=정상부 첫 장, B=불량부 첫 장, 목록에 [정상]/[불량]."""
        import pair_panel
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            project = Project.create(t / 'case', '겹쳐 비교')
            files = []
            for i, (side, name) in enumerate([('normal', 'N1'), ('normal', 'N2'), ('normal', 'N3'),
                                               ('defect', 'D1'), ('defect', 'D2'), ('defect', 'D3')], 1):
                path = t / f'{i}.{name}.png'
                Image.new('RGB', (400, 300), (90 + i * 10,) * 3).save(path)
                files.append((side, path))
            project.add_inputs([p for _, p in files])
            state = gc.load_state(project)
            state['entries'] = [dict(side=s, path=str(p), status='pending') for s, p in files]
            gc.save_state(project, state)
            root = tk.Tk()
            try:
                frame = tk.Frame(root)
                frame.pack(fill='both', expand=True)
                p = pair_panel.PairPanel(frame, project)
                root.update()
                self.assertEqual((p.a.path.name, p.b.path.name), ('1.N1.png', '4.D1.png'))
                self.assertEqual(p.pickers['a'].get(), '[정상] 1. 1.N1.png')
                self.assertEqual(p.pickers['b'].get(), '[불량] 4. 4.D1.png')
                names = list(p.pickers['a'].cget('values'))
                self.assertEqual([n.split(']')[0] + ']' for n in names], ['[정상]'] * 3 + ['[불량]'] * 3)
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
        """이름 붙은 장비 설정값(Mag, WD, EHT, Detector, HFW …)은 화면 어디에 있어도 측정값이 아님; 측정 라벨은 그대로."""
        from measurement_ocr_v2 import is_instrument_label
        for text in ('Aperture Size = 30.00 um', 'Mag = 50.00 K X', 'WD = 4.1 mm', 'EHT = 2.00 kV',
                     'Detector = InLens', 'HFW 2.07 µm', 'Spot size 3.0', 'Tilt 52°', 'Pixel Size = 2.0 nm'):
            self.assertTrue(is_instrument_label(text, ''), text)
        for text, name in (('123.4 nm', ''), ('CD = 45.6 nm', 'CD'), ('Depth 300 nm', 'Depth'),
                           ('Size 30 nm', 'Size'), ('W1 45 nm', 'W1')):
            self.assertFalse(is_instrument_label(text, name), text)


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
                self.assertEqual(g.review_text.get(), '확인 전 값 1개가 비교에서 빠져 있습니다')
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
                hub.tool_tree.selection_set('statistics_tool'); root.update()
                app = hub.active.app
                self.assertIsNone(app.table)
                app.runbutton.invoke()
                self.assertTrue(wait(root, lambda: app.result is not None), app.status.get())
                self.assertEqual(app.var['mode'].get(), PAIR)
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


if __name__ == '__main__':
    unittest.main()
