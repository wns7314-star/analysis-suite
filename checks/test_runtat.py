"""Run · TAT 현황 (작업방 #226 단계 3): 화면 문구 · 메모 · 열 맞추기 · 붙여넣기 · 자동 갱신.  전부 가짜 데이터.

계산 자체는 runtat/stage0~2 의 검사가 손계산 기대값과 대조한다.  여기 기대 문구는 그 손계산 표를 보고 손으로 적었다."""
import gc
import hashlib
import os
import sys
import tempfile
import time
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "modules" / "runtat")]
from openpyxl import load_workbook  # noqa: E402

import mes_reader as M  # noqa: E402
import runtat_load as L  # noqa: E402
import runtat_report as R  # noqa: E402
import runtat_store as S  # noqa: E402
import runtat_view as V  # noqa: E402

REF = datetime(2026, 12, 18, 8, 0)


def sheet_xml(ws, skip=("A",)):
    """Excel이 클립보드에 넣는 모양의 XML (빈 칸은 ss:Index로 건너뜀)."""
    out = []
    for row in ws.iter_rows():
        cells = ""
        for c in row:
            if c.value is None:
                continue
            v = c.value
            kind, v = (("DateTime", v.isoformat(timespec="milliseconds")) if isinstance(v, datetime) else
                       ("Number", v) if isinstance(v, (int, float)) else ("String", escape(v)))
            cells += f'<Cell ss:Index="{c.column}"><Data ss:Type="{kind}">{v}</Data></Cell>'
        if cells:
            out.append(f'<Row ss:Index="{row[0].row}">{cells}</Row>')
    return ('<?xml version="1.0"?><Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'
            f'<Worksheet ss:Name="Sheet1"><Table>{"".join(out)}</Table></Worksheet></Workbook>').encode("utf-8") + b"\0"


def sheet_text(ws, form):
    show = lambda v: "" if v is None else v.strftime(form) if isinstance(v, datetime) else str(v)
    return "\r\n".join("\t".join(show(v) for v in row) for row in ws.iter_rows(values_only=True))


WRITE = S.write_json


def blocked(*names):
    """메모 파일만 저장이 막힌 상태 (다른 설정은 저장됨).  '전부'면 폴더 전체 쓰기 금지."""
    def write(path, value):
        if names == ("전부",) or Path(path).name in (names or ("메모.json",)):
            raise PermissionError(13, "막힘")
        WRITE(path, value)
    return patch.object(S, "write_json", write)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="런탯 ")
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.store = S.Store(self.dir / "저장")
        self.addCleanup(S.Store.waiting.clear)

    def book(self, name="일정.xlsx", change=None):
        path = self.dir / name
        wb = load_workbook(L.EXAMPLE)
        if change:
            change(wb)
        wb.save(path)
        return path

    def load(self, path, ref=REF, **options):
        return L.load(L.Source("파일", path), self.store, ref, **options)

    @staticmethod
    def other_titles(wb):
        for r in (2, 3, 4):
            wb["일정"].cell(r, 3).value = "LOT NO"


class RunTatWords(Base):
    def test_urgent_lots_come_first_with_plain_words(self):
        view = self.load(self.book())
        rows, result = V.ordered(view.rows), view.result
        first = [(r.lot.lot, V.verdict(r), V.spent(r), V.finish(r, result.ref), V.reason(result, r)) for r in rows[:7]]
        self.assertEqual(first, [
            ("GK007", "3일 넘음", "13일 / 10일", "12-21 (16일째)", "2100 끝낸 뒤 5일째"),
            ("GK017", "6일 넘을 듯", "9일 / 10일", "12-25 (16일째)", "1100 끝낸 뒤 3일째 · ※재작업 후보"),
            ("GK006", "4일 넘을 듯", "8일 / 10일", "12-24 (14일째)", "1200 끝낸 뒤 6일째"),
            ("GK009", "4일 넘을 듯", "5일 / 8일", "12-25 (12일째)", "1100 끝낸 뒤 4일째"),
            ("GK020", "2.5일 넘을 듯", "6일 / 7.5일", "12-22 (10일째)", "2100 끝낸 뒤 1일째"),
            ("GK018", "확인 필요", "계산 안 함", "계산 안 함", "H22 투입일 없음"),
            ("GK022", "확인 필요", "계산 안 함", "계산 안 함", "26·27행 내용이 서로 다름")])
        self.assertEqual(V.headline(rows), "지금 챙길 LOT 7건 — 목표 넘음 1 · 넘을 것 같음 4 · 확인 필요 2")

    def test_every_lot_is_in_exactly_one_box(self):
        rows = self.load(self.book()).rows
        counts = {name: sum(r.group in groups for r in rows) for name, groups, _ in V.CHIPS}
        self.assertEqual(counts, {"챙길 LOT": 7, "목표 넘음": 1, "넘을 것 같음": 4, "확인 필요": 2, "판정 못 함": 3, "목표 안": 5, "투입 전": 1, "완성": 6, "전체": 22})

    def test_no_urgent_lot_still_tells_about_the_unjudged(self):
        rows = [r for r in self.load(self.book()).rows if r.group not in V.URGENT]
        self.assertEqual(V.headline(rows), "지금 챙길 LOT이 없어요 (판정 못 한 3건은 따로 봐 주세요)")

    def test_a_lot_never_says_calculable_when_it_is_not(self):
        view = self.load(self.book())
        text = {r.lot.lot: " ".join(t for _, t in V.detail(view.result, r)) for r in view.rows}
        self.assertIn("목표 10일(12-15)을 3일 넘었어요", text["GK007"])
        self.assertIn("목표보다 6일 늦음", text["GK007"])
        self.assertIn("목표 안이라는 뜻이 아니에요", text["GK016"])
        self.assertIn("아직 투입 전", text["GK019"])
        self.assertIn("크게 틀릴 수 있어요", text["GK020"])
        for lot in ("GK018", "GK022"):
            self.assertNotIn("예상 완성", text[lot])
        self.assertIn("H22 1000 투입검사", text["GK018"])

    def test_missing_start_column_is_explained_for_every_lot(self):
        def change(wb):
            wb["일정"].cell(2, 8).value = 900
        view = self.load(self.book(change=change))
        row = next(r for r in view.rows if r.lot.lot == "GK007")
        self.assertEqual((V.verdict(row), V.reason(view.result, row)), ("확인 필요", "투입 공정 없음"))
        self.assertTrue(any(p.startswith("투입 공정 없음") for p in V.file_problems(view.result)))


class RunTatStorage(Base):
    def test_notes_follow_the_lot_to_the_next_file_but_not_another_model(self):
        self.store.notes.set("GK007", "FM-D1", "장비 점검\n뒤 재투입")
        again = S.Store(self.store.root).notes
        self.assertEqual(again.get(" gk007 ", "FM-D1"), "장비 점검\n뒤 재투입")
        self.assertEqual(again.get("GK007", "FM-D2"), "")
        self.assertEqual(again.others("GK007", "FM-D2"), [("FM-D1", "장비 점검\n뒤 재투입")])

    def test_two_windows_keep_each_others_notes(self):
        one, two = S.Store(self.store.root).notes, S.Store(self.store.root).notes
        one.set("A1", "M", "하나")
        two.set("A2", "M", "둘")
        one.set("A1", "M", "")
        last = S.Store(self.store.root).notes
        self.assertEqual((last.get("A1", "M"), last.get("A2", "M")), ("", "둘"))

    def test_a_broken_note_file_is_kept_aside(self):
        path = self.store.notes.path
        path.parent.mkdir(parents=True)
        path.write_bytes(b"{broken")
        notes = S.Store(self.store.root).notes
        self.assertIn("손상", notes.warning)
        notes.set("A1", "M", "새 메모")
        self.assertEqual([p.read_bytes() for p in path.parent.glob("메모_읽지못함_*.json")], [b"{broken"])

    def test_an_unreadable_note_file_is_never_overwritten(self):
        notes = self.store.notes
        notes.set("A1", "M", "하나")
        before = notes.path.read_bytes()
        with patch.object(Path, "read_bytes", side_effect=PermissionError(13, "잠김")):
            with self.assertRaises(OSError):
                notes.set("A2", "M", "둘")
        self.assertEqual(notes.path.read_bytes(), before)

    def test_a_failed_note_is_kept_until_it_is_saved(self):
        notes = self.store.notes
        notes.set("GK007", "FM-D1", "옛 글")
        with blocked():
            for lot, text in (("GK007", "새 글"), ("GK006", "둘째")):
                with self.assertRaises(OSError):
                    notes.set(lot, "FM-D1", text)
            notes.reload()                                        # 파일 전환 · 자동 갱신 때마다 다시 읽음
            self.assertEqual([notes.get(x, "FM-D1") for x in ("GK007", "GK006")], ["새 글", "둘째"])
            self.assertEqual(notes.others("GK006", "FM-D2"), [("FM-D1", "둘째")])
        self.assertEqual(S.Store(self.store.root).notes.get("GK007", "FM-D1"), "옛 글")
        notes.set("GK009", "FM-D2", "셋째")                       # 다른 LOT 저장이 초안을 지우지 않고 함께 저장함
        last = S.Store(self.store.root).notes
        self.assertEqual([last.get(*x) for x in (("GK007", "FM-D1"), ("GK006", "FM-D1"), ("GK009", "FM-D2"))], ["새 글", "둘째", "셋째"])
        self.assertEqual(notes.drafts, {})

    def test_a_late_save_keeps_what_another_window_wrote(self):
        one, two = self.store.notes, S.Store(self.store.root).notes
        with blocked(), self.assertRaises(OSError):
            one.set("A1", "M", "내 글")
        with blocked(), self.assertRaises(OSError):
            one.set("A1", "M", "내 글 고침")
        two.set("A1", "M", "다른 창 글")
        two.set("A2", "M", "둘")
        self.assertEqual(one.flush(), {one.key("A1", "M")})
        last = S.Store(self.store.root).notes
        self.assertEqual((last.get("A1", "M"), last.get("A2", "M")), ("다른 창 글\n\n내 글 고침", "둘"))

    def test_erasing_a_note_or_going_back_to_the_old_text_while_blocked(self):
        notes = self.store.notes
        notes.set("A1", "M", "하나")
        notes.set("A2", "M", "둘")
        with blocked():
            for lot, text in (("A1", ""), ("A2", "둘째")):
                with self.assertRaises(OSError):
                    notes.set(lot, "M", text)
            self.assertEqual(notes.get("A1", "M"), "")            # 지운 글이 되살아나 보이지 않음
            notes.keep("A2", "M", "둘")
            self.assertFalse(notes.unsaved("A2", "M"))
        notes.flush()
        last = S.Store(self.store.root).notes
        self.assertEqual((last.get("A1", "M"), last.get("A2", "M")), ("", "둘"))

    def test_saved_columns_are_used_again_only_when_titles_match(self):
        path = self.book("다른제목.xlsx", self.other_titles)
        with self.assertRaises(L.NeedLayout) as caught:
            self.load(path)
        book = caught.exception.book
        layout = M.find_layout(book, fields={"조회대상 LOT": 3})
        self.load(path, layout=layout, save_as="양식/1")
        self.assertEqual([p.name for p in self.store.preset_files()], ["양식_1.json"])
        self.assertIn("양식_1", self.load(path).result.layout.how)
        self.assertEqual(self.load(self.book()).result.layout.how, "자동")       # 원래 제목의 파일에는 쓰지 않음
        self.assertNotIn("GK0", self.store.preset_files()[0].read_text("utf-8"))   # 데이터 값은 저장하지 않음

    def test_a_layout_that_cannot_be_read_is_not_saved(self):
        path = self.book(change=lambda wb: [wb["일정"].cell(2, c, None) for c in range(8, 16)])
        layout = M.Layout("일정", 2, 5, {f: i + 2 for i, f in enumerate(M.FIELDS)}, 15, 15)
        wb = load_workbook(path)
        for r in (2, 3, 4):
            wb["일정"].cell(r, 15).value = None
        wb.save(path)
        with self.assertRaises(L.NeedLayout):
            self.load(path, layout=layout, save_as="나쁜 양식")
        self.assertEqual(self.store.preset_files(), [])

    def test_the_source_and_the_example_leave_no_trace(self):
        path = self.book()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self.load(path)
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
        clean = S.Store(self.dir / "깨끗")
        L.load(L.Source("예제", L.EXAMPLE), clean)
        self.assertFalse(clean.root.exists())        # 가짜 목표 · 가짜 파일이 실제 설정으로 남지 않음


class RunTatPaste(Base):
    def paste(self, data):
        return L.load(L.Source("붙여넣기", data=data), self.store, REF)

    @staticmethod
    def told(view):
        return [(r.lot.lot, r.group, r.gap, r.days, r.forecast, V.reason(view.result, r)) for r in view.rows]

    def test_excel_copy_gives_the_same_result_as_the_file(self):
        path = self.book()
        opened = self.load(path)                     # 목표(TAT 시트)는 마지막으로 연 파일 것
        pasted = self.paste(sheet_xml(load_workbook(path)["일정"]))
        self.assertEqual(self.told(pasted), self.told(opened))
        self.assertEqual(pasted.result.lots[0].dates, opened.result.lots[0].dates)      # 연도와 초까지
        self.assertIn("일정.xlsx", pasted.targets_from)

    def test_without_a_target_sheet_nothing_is_called_within_target(self):
        view = self.paste(sheet_xml(load_workbook(self.book())["일정"]))
        self.assertEqual({r.group for r in view.rows}, {V.NO_TARGET, V.CHECK, V.BEFORE})
        self.assertEqual(view.targets_from, "")

    @staticmethod
    def goals(value):
        """TAT 시트의 목표 칸(C열)을 전부 value로.  None이면 빈칸."""
        def change(wb):
            for (cell,) in wb["TAT"].iter_rows(min_row=1, min_col=3, max_col=3):
                if isinstance(cell.value, (int, float)):
                    cell.value = value
        return change

    NO_GOALS = {"시트 없음": lambda wb: wb.remove(wb["TAT"]), "빈칸": goals(None), "확인 중": goals("확인 중"), "0일": goals(0), "시간 단위": goals("240시간")}

    def gk007(self, view):
        row = next(r for r in view.rows if r.lot.lot == "GK007")
        return V.verdict(row), V.spent(row)

    def test_a_new_file_without_targets_never_brings_back_the_old_ones(self):
        for name, change in self.NO_GOALS.items():                # A(목표 10일) → B(목표 없음) → 붙여넣기
            with self.subTest(name):
                self.assertEqual(self.gk007(self.load(self.book("A.xlsx"))), ("3일 넘음", "13일 / 10일"))
                path = self.book("B.xlsx", change)
                opened = self.load(path)
                pasted = self.paste(sheet_xml(load_workbook(path)["일정"]))
                for view in (opened, pasted):
                    self.assertEqual(self.gk007(view), ("목표 없음", "13일 / 목표 없음"))
                    self.assertEqual({r.group for r in view.rows}, {V.NO_TARGET, V.CHECK, V.BEFORE})
                self.assertEqual(self.told(pasted), self.told(opened))
                short, warning = V.goal_source(pasted)
                self.assertEqual(short, "목표 없음")
                self.assertIn("판정하지 못했어요 — 마지막으로 연 파일(B.xlsx", warning)
                self.assertNotIn("A.xlsx", warning)

    def test_a_new_file_with_targets_replaces_the_old_ones(self):
        self.load(self.book("A.xlsx"))
        path = self.book("B.xlsx", self.goals(20))
        opened = self.load(path)
        pasted = self.paste(sheet_xml(load_workbook(path)["일정"]))
        self.assertEqual([self.gk007(v) for v in (opened, pasted)], [("4일 여유", "13일 / 20일")] * 2)
        self.assertEqual(self.told(pasted), self.told(opened))
        self.assertTrue(V.goal_source(pasted)[0].startswith("목표: B.xlsx"))
        self.assertEqual(V.goal_source(pasted)[1], "")

    def test_a_target_missing_only_in_the_new_file_is_not_filled_from_the_old_one(self):
        def change(wb):
            for name, goal in wb["TAT"].iter_rows(min_col=2, max_col=3):
                if isinstance(goal.value, (int, float)) and str(name.value).startswith("FM-D1"):
                    goal.value = None
        self.load(self.book("A.xlsx"))
        path = self.book("B.xlsx", change)
        opened = self.load(path)
        pasted = self.paste(sheet_xml(load_workbook(path)["일정"]))
        self.assertEqual(self.gk007(pasted), ("목표 없음", "13일 / 목표 없음"))
        self.assertIn("2.5일 넘을 듯", [V.verdict(r) for r in pasted.rows])     # GK020(다른 모델)은 그대로 판정
        self.assertEqual(self.told(pasted), self.told(opened))

    def test_a_failed_file_and_the_example_do_not_touch_the_targets(self):
        good = self.book("A.xlsx", self.goals(20))
        self.load(good)
        before = self.store.targets.read_bytes()
        bad = self.dir / "깨짐.xlsx"
        bad.write_bytes(b"not an excel file")
        with self.assertRaises(M.ReadError):
            self.load(bad)
        with self.assertRaises(L.NeedLayout):
            self.load(self.book("다른제목.xlsx", lambda wb: (self.other_titles(wb), wb.remove(wb["TAT"]))))
        L.load(L.Source("예제", L.EXAMPLE), self.store)
        self.assertEqual(self.store.targets.read_bytes(), before)
        pasted = self.paste(sheet_xml(load_workbook(good)["일정"]))
        self.assertEqual(self.gk007(pasted), ("4일 여유", "13일 / 20일"))

    def restart(self):
        """프로그램을 껐다 켬: 저장하지 못하고 들고 있던 것이 사라짐."""
        S.Store.waiting.clear()
        return S.Store(self.store.root)

    def test_a_folder_that_cannot_be_written_still_opens_and_never_judges_by_the_old_targets(self):
        """피클 N-0: A(목표 10일) → 폴더 전체 쓰기 금지 → B(20일) · C(목표 없음) → 붙여넣기 → 복구."""
        self.load(self.book("A.xlsx"))
        b, c = self.book("B.xlsx", self.goals(20)), self.book("C.xlsx", self.NO_GOALS["시트 없음"])
        data = sheet_xml(load_workbook(b)["일정"])
        disk = self.store.targets.read_bytes()
        with blocked("전부"):
            for path, verdict in ((c, ("목표 없음", "13일 / 목표 없음")), (b, ("4일 여유", "13일 / 20일"))):
                with self.subTest(path.name):
                    self.assertEqual(self.gk007(self.load(path)), verdict)
                    self.store = S.Store(self.store.root)             # 다른 분석 건에서 도구를 새로 열어도 같음
                    pasted = self.paste(data)
                    self.assertEqual(self.gk007(pasted), verdict)
                    self.assertIn(path.name, pasted.targets_from)
                    self.assertEqual(self.store.last_file(), path)
            self.assertEqual({name for name, _ in self.store.retry()}, {"목표", "최근 파일"})
        self.assertEqual(self.store.targets.read_bytes(), disk)
        self.assertEqual(self.store.retry(), [])
        self.store = self.restart()
        self.assertEqual((self.gk007(self.paste(data)), self.store.last_file()), (("4일 여유", "13일 / 20일"), b))

    def test_a_late_save_never_replaces_what_another_window_opened_later(self):
        self.load(self.book("A.xlsx"))
        with blocked("전부"):
            self.load(self.book("B.xlsx", self.goals(20)))
        S.write_json(self.store.targets, {"schema": 2, "file": "C.xlsx", "at": "나중", "rows": [["x", 5]]})   # 다른 프로그램 창
        self.assertEqual(self.store.last_targets(), ([["x", 5]], "C.xlsx · 나중에 읽음"))
        self.assertEqual(self.store.retry(), [])
        self.assertEqual(self.restart().last_targets()[0], [["x", 5]])

    def test_columns_that_cannot_be_saved_are_still_used(self):
        path = self.book("다른제목.xlsx", self.other_titles)
        with self.assertRaises(L.NeedLayout) as caught:
            self.load(path)
        layout = M.find_layout(caught.exception.book, "일정", 2, None, {**caught.exception.error.found, "조회대상 LOT": 3})
        with blocked("전부"):
            self.assertEqual(len(self.load(path, layout=layout, save_as="양식").rows), 22)
            self.assertIn("양식", self.load(path).result.layout.how)    # 자동으로 다시 읽을 때도 다시 묻지 않음
            self.assertEqual([p.stem for p in self.store.preset_files()], ["양식"])
            self.assertIn("열 맞추기 '양식'", [name for name, _ in self.store.retry()])
            self.assertFalse(self.store.presets.exists())
        self.assertEqual(self.store.retry(), [])
        self.store = self.restart()
        self.assertIn("양식", self.load(path).result.layout.how)

    def test_dates_without_a_year_are_refused_not_guessed(self):
        ws = load_workbook(self.book())["일정"]
        for form in ("%m/%d", "%y-%m-%d"):
            with self.subTest(form), self.assertRaisesRegex(L.PasteError, "연도"):
                self.paste(sheet_text(ws, form))

    def test_text_with_full_dates_is_read(self):
        path = self.book()
        opened = self.load(path)
        pasted = self.paste(sheet_text(load_workbook(path)["일정"], "%Y-%m-%d %H:%M:%S"))
        self.assertEqual(self.told(pasted), self.told(opened))

    def test_merged_titles_rounding_and_bad_clipboards(self):
        head = b'<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"><Worksheet><Table>'
        tail = b"</Table></Worksheet></Workbook>"
        book = L.pasted_book(head + b'<Row><Cell ss:MergeDown="2"><Data ss:Type="String">PJT</Data></Cell><Cell><Data ss:Type="DateTime">2026-12-09T08:59:59.999</Data></Cell></Row>' + tail, [])
        s = book.sheet("일정")
        self.assertEqual((s.head(3, 1), s.get(1, 2)), ("PJT", datetime(2026, 12, 9, 9)))
        for bad in (b"<Workbook", b"<!DOCTYPE a><a/>", head + tail, "   \t \r\n"):
            with self.subTest(bad), self.assertRaises(L.PasteError):
                L.pasted_book(bad, [])


class RunTatReport(Base):
    """단계 4: 보고용 1장.  화면과 같은 LOT · 같은 글, 고정된 조건, 다시 만들면 같은 그림."""
    def report(self, chip=0, find="", path=None, ref=REF, note=lambda r: ""):
        view = self.load(path or self.book(), ref)
        return R.build(view, V.ordered(view.rows), chip, find, note)

    def test_urgent_lots_first_with_the_words_of_the_screen(self):
        r = self.report()
        self.assertEqual([(i.rank, i.lot, i.verdict, i.spent, i.finish, i.days, i.goal, i.ahead) for i in r.items], [
            (1, "GK007", "3일 넘음", "13일 / 10일", "12-21 (16일째)", 13, 10, 16),
            (2, "GK017", "6일 넘을 듯", "9일 / 10일", "12-25 (16일째)", 9, 10, 16),
            (3, "GK006", "4일 넘을 듯", "8일 / 10일", "12-24 (14일째)", 8, 10, 14),
            (4, "GK009", "4일 넘을 듯", "5일 / 8일", "12-25 (12일째)", 5, 8, 12),
            (5, "GK020", "2.5일 넘을 듯", "6일 / 7.5일", "12-22 (10일째)", 6, 7.5, 10),
            (6, "GK018", "확인 필요", "계산 안 함", "계산 안 함", None, None, None),
            (7, "GK022", "확인 필요", "계산 안 함", "계산 안 함", None, None, None)])
        self.assertEqual([(n, c) for n, c, _ in r.counts],
                         [("챙길 LOT", 7), ("목표 넘음", 1), ("넘을 것 같음", 4), ("확인 필요", 2), ("판정 못 함", 3), ("목표 안", 5), ("투입 전", 1), ("완성", 6), ("전체", 22)])
        words = R.text(r, R.first_words(r))
        self.assertIn("1. GK007 (FM-D1 · 신뢰성평가) — 3일 넘음 · 13일 / 10일 · 예상 완성 12-21 (16일째) · 2100 끝낸 뒤 5일째", words)
        self.assertIn("비교한 LOT 2건뿐", words)
        self.assertIn(f"기준 시각 2026-12-18 08:00 · 보기: 챙길 LOT · 원본: 일정.xlsx · 내용 번호 {r.code}", words)

    def test_the_same_input_time_and_filter_give_the_same_page(self):
        first, again = self.report(), self.report(path=self.book("다른 이름.xlsx"))
        self.assertEqual(first.code, again.code)
        same = self.report()
        self.assertEqual(first, same)
        self.assertEqual(R.png(R.draw(first, R.first_words(first))[0]), R.png(R.draw(same, R.first_words(same))[0]))

        def goal(wb):
            ws = wb["TAT"]
            c = next(c for row in ws.iter_rows() for c in row if c.value == 10)
            c.value = 11
        others = [self.report(chip=8), self.report(find="GK00"), self.report(ref=datetime(2026, 12, 18, 8, 1)), self.report(path=self.book("목표.xlsx", goal))]
        self.assertEqual(len({first.code, *(o.code for o in others)}), 5)

    def test_a_filter_never_hides_that_urgent_lots_exist(self):
        r = self.report(chip=5)
        self.assertEqual((r.shown, len(r.items), r.hidden, r.counts[1][:2]), ("목표 안", 5, 7, ("목표 넘음", 1)))
        self.assertIn("챙길 LOT 7건은 이 보기에 없어요", R.text(r, R.first_words(r)))
        r = self.report(find=" gk00 7")
        self.assertEqual((r.shown, [i.lot for i in r.items], r.hidden), ('LOT 찾기 "gk00 7"', ["GK007"], 6))

    def test_lots_that_do_not_fit_are_counted(self):
        words = R.text(r := self.report(chip=8), R.first_words(r))
        self.assertIn("외 10건은 넣지 못했어요 (목표 안 4 · 투입 전 1 · 완성 5)", words)
        self.assertEqual(sum(line[:1].isdigit() for line in words.splitlines()), R.MOST)

    def test_file_problems_and_notes(self):
        def change(wb):
            wb["일정"].cell(2, 8).value = 900
        r = self.report(path=self.book("투입 없음.xlsx", change), note=lambda r: "내부 메모")
        self.assertTrue(r.problems[0].startswith("투입 공정 없음"))
        self.assertIn("※ 투입 공정 없음", R.text(r, R.first_words(r)))
        self.assertNotIn("내부 메모", R.text(r, R.first_words(r)))                 # 고르지 않으면 메모는 나가지 않음
        self.assertIn("메모: 내부 메모", R.text(r, R.Words("", "", notes=True)))
        self.assertNotEqual(R.draw(r, R.first_words(r))[0].tobytes(), R.draw(r, R.Words(R.TITLE, r.headline, notes=True))[0].tobytes())

    def test_long_words_are_reported_as_cut_and_stay_on_the_page(self):
        r = self.report(chip=8)
        self.assertFalse(R.draw(r, R.first_words(r))[1])
        image, cut = R.draw(r, R.Words("가" * 200, "나" * 300, "다 " * 900, True))
        self.assertTrue(cut)
        self.assertEqual(image.size, R.SIZE)
        inside = image.crop((R.SIZE[0] - R.EDGE + 6, 0, *R.SIZE))
        self.assertEqual(inside.getcolors(), [(inside.width * inside.height, (255, 255, 255))])      # 오른쪽 여백을 넘은 글 없음

    def test_nothing_is_overlapped_by_the_label_after_a_bar(self):
        """막대 끝 글이 오른쪽 '예상 완성' 칸을 가리지 않음 (긴 날수에서도)."""
        from dataclasses import replace
        r = self.report()
        for days in (13, 1300):
            items = tuple(replace(i, days=i.days and days, ahead=i.ahead and days + 300) for i in r.items)
            page = R.draw(replace(r, items=items), R.first_words(r))[0]
            gap = page.crop((R.EDGE + 1540 - 20, 560, R.EDGE + 1540 - 4, 1000)).getcolors()
            self.assertLessEqual({c for _, c in gap}, {(255, 255, 255), (212, 211, 221)})

    def test_saving_never_replaces_another_wording(self):
        r = self.report()
        one, two = (R.draw(r, R.Words("제목", h))[0] for h in ("하나", "둘"))
        first = R.save(one, self.dir, r)
        self.assertEqual(R.save(one, self.dir, r), first)
        second = R.save(two, self.dir, r)
        self.assertEqual((first.name, second.name), (f"TAT 보고_20261218_0800_{r.code}.png", f"TAT 보고_20261218_0800_{r.code} (2).png"))
        self.assertEqual(first.read_bytes(), R.png(one))


class RunTatScreen(Base):
    def setUp(self):
        super().setUp()
        import tkinter as tk
        from suite import theme
        from suite.core import Project, discover
        self.root = tk.Tk()
        theme.apply(self.root)
        self.project = Project.create(self.dir / "작업", "가짜 건")
        self.assertIn("runtat", [t.id for t in discover()[0]])
        import importlib.util
        spec = importlib.util.spec_from_file_location("runtat_panel_checked", ROOT / "modules" / "runtat" / "panel.py")
        self.panel = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.panel)
        self.panel.WATCH_MS = 60
        self.root.geometry("1060x560")
        self.app = self.panel.RunTat(self.root, self.project, self.store)
        self.addCleanup(self.finish)
        self.root.update()

    def finish(self):
        if not self.app.closed:
            self.app.close_panel()
        self.root.destroy()
        self.app = self.root = None
        gc.collect()

    def until(self, condition, seconds=20):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.root.update()
            if condition():
                return
            time.sleep(.01)
        self.fail("화면이 기다린 상태가 되지 않음: " + self.app.message.get() + self.app.state.get())

    def resize(self, size):
        """창을 정확히 이 크기로.  Windows는 창을 화면보다 크게 만들지 않으므로(CI 화면 1024×768에서 너비 1060이 안 됨) 한도를 먼저 푼다."""
        want = tuple(map(int, size.split("x")))
        self.root.maxsize(2000, 1500)
        self.root.geometry(size)
        self.until(lambda: (self.root.winfo_width(), self.root.winfo_height()) == want)
        self.root.update()

    def open(self, path, ref=REF):
        self.app.begin(L.Source("파일", path), ref)
        self.until(lambda: not self.app.worker)
        self.root.update()

    def lots(self):
        return [r.lot.lot for r in self.app.shown.values()]

    def pick(self, lot):
        self.app.tree.selection_set(next(i for i, r in self.app.shown.items() if r.lot.lot == lot))
        self.root.update()

    def test_first_screen_shows_urgent_lots_in_six_columns_without_sideways_scroll(self):
        self.open(self.book())
        self.assertEqual(self.lots(), ["GK007", "GK017", "GK006", "GK009", "GK020", "GK018", "GK022"])
        tree = self.app.tree
        for size in ("1060x710", "1060x548", "740x510"):         # 허브 1320×850 · 1366×768 노트북 · 허브 최소 창의 도구 자리
            self.resize(size)
            with self.subTest(size):
                columns = ["#0", *tree["columns"]]
                self.assertEqual(len(columns), 6)
                self.assertLessEqual(sum(tree.column(c, "width") for c in columns), tree.winfo_width())
                self.assertTrue(self.app.note.winfo_ismapped())
                self.assertLessEqual(self.app.note.winfo_rooty() + self.app.note.winfo_height(), self.root.winfo_rooty() + self.root.winfo_height())
                self.assertGreaterEqual(sum(bool(tree.bbox(i)) for i in self.app.shown), 7 if size != "740x510" else 5)
                last = self.app.buttons["원본 표 보기"]
                self.assertLessEqual(last.winfo_rootx() + last.winfo_width(), self.root.winfo_rootx() + self.root.winfo_width())

    def test_boxes_and_search_reach_every_lot(self):
        self.open(self.book())
        self.app.choose(8)
        self.assertEqual(len(self.lots()), 22)
        self.app.choose(0)
        self.app.find.set("gk01 0")
        self.assertEqual(self.lots(), ["GK010"])                  # 챙길 LOT이 아니어도 찾음
        self.app.choose(0)
        self.assertEqual((self.app.find.get(), len(self.lots())), ("", 7))

    def test_saved_file_is_read_again_and_typing_is_kept(self):
        path = self.book()
        self.open(path)
        self.pick("GK006")
        self.app.note.insert("1.0", "쓰던 메모")
        def later(wb):
            wb["일정"]["J10"] = None                               # GK006: 1200 진행일이 지워짐
            wb["일정"]["G10"] = 1100
        self.book(change=later)
        self.until(lambda: self.app.view.result.lots[5].current == "1100")
        self.assertEqual(self.app.selected().lot.lot, "GK006")
        self.assertEqual(self.app.note.get("1.0", "end-1c"), "쓰던 메모")
        self.until(lambda: self.store.notes.get("GK006", "FM-D1") == "쓰던 메모")
        self.assertEqual(self.app.view.ref, REF)

    def test_targets_removed_from_the_open_file_are_gone_for_the_next_paste(self):
        path = self.book()
        self.open(path)
        self.assertIn("GK007", self.lots())
        self.book(change=lambda wb: wb.remove(wb["TAT"]))         # 열어 둔 파일이 TAT 시트 없이 다시 저장됨
        self.until(lambda: not self.app.view.result.targets)
        data = sheet_xml(load_workbook(path)["일정"])
        self.app.begin(L.Source("붙여넣기", data=data), REF)
        self.until(lambda: not self.app.worker and self.app.view.source.kind == "붙여넣기")
        self.assertEqual(self.lots(), ["GK018", "GK022"])         # 목표 넘음 · 넘을 것 같음이 하나도 없음
        self.assertIn("목표 없음", self.app.state.get())
        self.assertIn("마지막으로 연 파일(일정.xlsx", self.app.message.get())
        self.book()                                               # 목표가 있는 파일을 다시 열면 회복
        self.open(path)
        self.app.begin(L.Source("붙여넣기", data=data), REF)
        self.until(lambda: not self.app.worker and self.app.view.source.kind == "붙여넣기")
        self.assertIn("GK007", self.lots())
        self.assertNotIn("판정하지 못했어요", self.app.message.get())

    def test_a_file_that_breaks_keeps_the_old_screen_and_says_so(self):
        path = self.book()
        self.open(path)
        path.write_bytes(b"not an excel file")
        self.until(lambda: "바뀐 파일을 읽지 못했어요" in self.app.message.get())
        self.assertEqual(len(self.lots()), 7)
        self.assertIn("에 읽은 일정.xlsx 내용", self.app.message.get())
        self.book()                                               # 다시 제대로 저장되면 저절로 회복
        self.until(lambda: not self.app.message.get())

    def test_note_shows_in_the_next_file(self):
        self.open(self.book())
        self.pick("GK007")
        self.app.note.insert("1.0", "부품 대기")
        self.open(self.book("다음주.xlsx"))
        self.assertIn("메모: 부품 대기", self.app.tree.item(next(iter(self.app.shown)), "values")[4])
        self.assertEqual(self.app.note.get("1.0", "end-1c"), "부품 대기")

    def test_a_note_that_cannot_be_saved_stays_on_screen(self):
        self.open(self.book())
        self.pick("GK007")
        self.app.note.insert("1.0", "중요")
        with blocked():
            self.assertFalse(self.app.save_note())
            self.root.update()
            self.assertEqual(self.app.note.get("1.0", "end-1c"), "중요")
            self.assertIn("GK007 메모를 저장하지 못했어요 (막힘)", self.app.unsaved.get())
            self.assertTrue(self.app.unsaved_bar.winfo_ismapped())
            self.assertIn("저장 안 됨", self.app.note_state.get())
            self.assertFalse(self.app.ready_to_reset())
        self.assertTrue(self.app.save_note())
        self.root.update()
        self.assertFalse(self.app.unsaved_bar.winfo_ismapped())
        self.assertIn("저장됨", self.app.note_state.get())

    def write(self, text):
        self.app.note.delete("1.0", "end")
        self.app.note.insert("1.0", text)
        self.root.update()

    def on_disk(self, lot, model="FM-D1"):
        return S.Store(self.store.root).notes.get(lot, model)

    def test_a_failed_note_survives_moving_to_another_lot(self):
        self.store.notes.set("GK007", "FM-D1", "old memo")        # Dot #235의 순서 그대로
        self.open(self.book())
        self.pick("GK007")
        self.write("new unsaved memo")
        with blocked():
            self.pick("GK006")
            self.assertEqual(self.app.note.get("1.0", "end-1c"), "")
            self.assertIn("GK007", self.app.unsaved.get())
            line = next(self.app.tree.item(i, "values")[4] for i, r in self.app.shown.items() if r.lot.lot == "GK007")
            self.assertIn("메모(저장 안 됨): new unsaved memo", line)
        self.assertEqual(self.on_disk("GK007"), "old memo")
        self.write("GK006 memo")
        self.app.save_note()
        self.pick("GK007")
        self.assertEqual(self.app.note.get("1.0", "end-1c"), "new unsaved memo")
        self.assertEqual((self.on_disk("GK007"), self.on_disk("GK006")), ("new unsaved memo", "GK006 memo"))
        self.assertEqual(self.app.unsaved.get(), "")

    def test_a_failed_note_survives_the_automatic_reread_and_is_saved_by_itself(self):
        self.panel.RETRY_MS = 100
        path = self.book()
        self.open(path)
        self.pick("GK006")
        with blocked():
            self.write("쓰던 메모")
            self.until(lambda: self.app.unsaved.get())            # 0.8초 뒤 자동 저장이 실패함
            self.pick("GK007")
            self.write("또 하나")
            def later(wb):
                wb["일정"]["J10"] = None
                wb["일정"]["G10"] = 1100
            self.book(change=later)
            self.until(lambda: self.app.view.result.lots[5].current == "1100")
            self.assertEqual(self.app.note.get("1.0", "end-1c"), "또 하나")
            self.app.reload()
            self.until(lambda: not self.app.worker)
            self.assertIn("GK006, GK007 메모를 저장하지 못했어요", self.app.unsaved.get())
            self.pick("GK006")
            self.assertEqual(self.app.note.get("1.0", "end-1c"), "쓰던 메모")
            self.assertEqual(self.on_disk("GK006"), "")
            self.app.page.after_cancel(self.app.timers["note"])   # 글을 쓴 뒤의 자동 저장이 아니라 다시 시도로 저장되는지 봄
        self.until(lambda: not self.app.unsaved.get())            # 아무것도 누르지 않아도 저장됨
        self.assertEqual((self.on_disk("GK006"), self.on_disk("GK007")), ("쓰던 메모", "또 하나"))

    @staticmethod
    def next_week(wb):
        """파일 B: GK007은 같은 번호의 다른 모델, GK006은 완성 이력이 없는 새 모델, 목표는 전부 20일."""
        for line in wb["일정"].iter_rows(min_row=5):
            for cell in line:
                if cell.value in ("GK007", "GK006"):
                    model = next(c for c in line if str(c.value).startswith("FM-"))
                    model.value = "FM-NEW" if cell.value == "GK006" else "FM-D2"
        RunTatPaste.goals(20)(wb)

    def screen(self, app):
        """화면에 보이는 값 전부 (읽은 시각만 뺌)."""
        app.choose(8)
        self.root.update()
        out = []
        for item, row in app.shown.items():
            app.tree.selection_set(item)
            self.root.update()
            out.append((app.tree.item(item, "text"), app.tree.item(item, "values"), app.detail.get("1.0", "end"), app.note.get("1.0", "end-1c")))
        app.choose(0)
        return out, app.headline.get(), [b.cget("text") for b in app.chips], app.message.get()

    def test_file_a_fails_to_save_then_file_b_with_a_new_model_then_a_again(self):
        """제미나이 #242: A → 메모 저장 실패 → B(새 모델) → A 다시 열기 → 프로그램 다시 열기."""
        a, b = self.book("A.xlsx"), self.book("B.xlsx", self.next_week)
        self.open(a)
        self.app.choose(3)
        self.app.choose(0)
        self.app.find.set("GK00")
        self.pick("GK006")
        with blocked():
            self.write("A의 GK006 메모")
            self.pick("GK007")
            self.write("A의 GK007 메모")
            self.app.find.set("GK009")
            self.app.find.set("GK00")
            self.pick("GK009")
            self.app.choose(3)
            self.pick("GK022")                                     # B의 첫 화면에도 있지만 첫 줄은 아닌 LOT
            self.app.find.set("GK02")
            self.open(b)
            # 찾기 · 묶음 · 고른 줄 · 기준은 새 파일의 처음 상태
            self.assertEqual((self.app.find.get(), self.app.chip), ("", 0))
            self.assertIn("GK022", self.lots()[1:])
            self.assertEqual(self.app.tree.selection()[0], next(iter(self.app.shown)))
            self.assertIn("GK006, GK007", self.app.unsaved.get())  # 남은 메모는 계속 알림
            rows = {r.lot.lot: r for r in self.app.rows}
            new = rows["GK006"]                                    # A에서는 목표 10일 · 예상 12-24였음
            self.assertEqual((new.lot.model, V.verdict(new), V.finish(new, REF), new.samples), ("FM-NEW", "목표 없음", "예상 못 함", 0))
            self.assertEqual({r.lot.target for r in self.app.rows} - {20, None}, set())
            for lot in ("GK006", "GK007"):                         # 이전 파일 LOT의 메모가 다른 모델에 붙지 않음
                self.assertEqual(self.app.note_text(rows[lot]), "")
            after = self.screen(self.app)
            self.open(a)
            self.app.choose(8)
            for lot in ("GK006", "GK007"):
                self.pick(lot)
                self.assertEqual(self.app.note.get("1.0", "end-1c"), f"A의 {lot} 메모")
                self.assertEqual(self.app.note_state.get(), "메모 · 아직 저장 안 됨")
        self.assertEqual((self.on_disk("GK006"), self.on_disk("GK007")), ("", ""))
        self.assertTrue(self.app.save_note())
        self.assertEqual([self.on_disk("GK006"), self.on_disk("GK007"), self.on_disk("GK006", "FM-NEW"), self.on_disk("GK007", "FM-D2")],
                         ["A의 GK006 메모", "A의 GK007 메모", "", ""])
        # A를 거쳐 온 B 화면은 B만 처음 연 화면과 같음 (목표 · 중앙값 · 예상 · 문구 잔존 0건).  다른 모델 메모 안내 줄만 다름
        self.app.close_panel()
        self.app.page.destroy()
        self.app = self.panel.RunTat(self.root, self.project, S.Store(self.dir / "처음"))
        self.open(b)
        clean = self.screen(self.app)
        plain = lambda s: ([(t, v, "\n".join(x for x in d.splitlines() if not x.startswith("번호가 같은 다른 모델")), m) for t, v, d, m in s[0]], *s[1:])
        self.assertEqual(plain(after), plain(clean))
        self.assertEqual(sum(d.count("번호가 같은 다른 모델") for _, _, d, _ in after[0]), 2)
        # 프로그램을 다시 연 뒤에도 A의 메모가 보임
        self.app.close_panel()
        self.app.page.destroy()
        self.app = self.panel.RunTat(self.root, self.project, S.Store(self.store.root))
        self.open(a)
        self.pick("GK006")
        self.assertEqual(self.app.note.get("1.0", "end-1c"), "A의 GK006 메모")

    def test_the_example_and_real_notes_stay_apart_while_blocked(self):
        with blocked("메모.json", "메모_예제.json"):
            self.app.open_example()
            self.until(lambda: self.app.view is not None)
            self.pick("GK007")
            self.write("연습")
            self.open(self.book())
            self.pick("GK007")
            self.assertEqual(self.app.note.get("1.0", "end-1c"), "")
            self.write("진짜")
            self.app.save_note()
            self.assertIn("GK007, 예제 GK007", self.app.unsaved.get())
        self.assertTrue(self.app.save_note())
        last = S.Store(self.store.root)
        self.assertEqual((last.notes.get("GK007", "FM-D1"), last.example_notes.get("GK007", "FM-D1")), ("진짜", "연습"))

    def test_closing_asks_before_throwing_a_failed_note_away(self):
        self.open(self.book())
        self.pick("GK007")
        self.write("중요")
        ask = patch.object(self.panel.messagebox, "askyesno", return_value=False)
        with blocked(), ask as asked:
            self.assertFalse(self.app.may_close())
            self.assertIn("[GK007]\n중요", asked.call_args[0][1])
            asked.return_value = True
            self.assertTrue(self.app.may_close())
        with ask as asked:
            self.assertTrue(self.app.may_close())                 # 저장되면 묻지 않음
            asked.assert_not_called()
        self.assertEqual(self.on_disk("GK007"), "중요")

    def test_the_unsaved_line_leaves_room_for_the_table(self):
        self.open(self.book())
        self.pick("GK007")
        with blocked():
            self.write("중요")
            self.app.save_note()
            for size in ("1060x710", "1060x548", "740x510"):
                self.resize(size)
                with self.subTest(size):
                    bar = self.app.unsaved_bar
                    self.assertLessEqual(bar.winfo_rooty() + bar.winfo_height(), self.root.winfo_rooty() + self.root.winfo_height())
                    self.assertGreaterEqual(bar.winfo_height(), bar.winfo_reqheight())
                    self.assertGreaterEqual(sum(bool(self.app.tree.bbox(i)) for i in self.app.shown), 3)
        self.app.save_note()

    def test_a_folder_that_cannot_be_written_opens_the_file_with_a_warning(self):
        """피클 N-0: 폴더 전체 쓰기 금지에서 다른 파일을 열면 열리고, 빨간 줄로 알리고, 풀리면 스스로 저장."""
        self.panel.RETRY_MS = 100
        self.open(self.book("A.xlsx"))
        self.pick("GK007")
        b = self.book("B.xlsx", RunTatPaste.goals(20))
        disk = self.store.recent.read_bytes()
        with blocked("전부"):
            self.open(b)
            self.assertEqual((self.app.view.source.name, self.app.message.get()), ("B.xlsx", ""))
            self.assertEqual({r.lot.target for r in self.app.rows} - {20, None}, set())
            self.assertIn("파일은 열었지만 다음에 쓸 목표 · 최근 파일 저장을 못 했어요 (막힘)", self.app.unsaved.get())
            self.assertNotIn("메모", self.app.unsaved.get())
            with patch.object(self.panel.messagebox, "askyesno") as asked:      # 잃을 글이 없으므로 닫기 · 초기화를 막지 않음
                self.assertTrue(self.app.may_close())
                self.assertTrue(self.app.ready_to_reset())
                asked.assert_not_called()
            self.app.choose(8)
            self.pick("GK007")
            self.write("중요")
            self.assertFalse(self.app.save_note())
            self.assertRegex(self.app.unsaved.get(), "GK007 메모를 저장하지 못했어요[^\n]*\n파일은 열었지만")
            for size in ("1060x710", "1060x548", "740x510"):
                self.resize(size)
                with self.subTest(size):
                    bar = self.app.unsaved_bar
                    self.assertLessEqual(bar.winfo_rooty() + bar.winfo_height(), self.root.winfo_rooty() + self.root.winfo_height())
                    self.assertGreaterEqual(bar.winfo_height(), bar.winfo_reqheight())
                    self.assertGreaterEqual(sum(bool(self.app.tree.bbox(i)) for i in self.app.shown), 3)
            self.assertEqual(self.store.recent.read_bytes(), disk)
        self.until(lambda: not self.app.unsaved.get())
        self.assertFalse(S.Store.waiting)
        self.assertEqual((S.Store(self.store.root).last_file(), self.on_disk("GK007")), (b, "중요"))

    def test_unknown_titles_open_the_column_screen_and_save_the_choice(self):
        path = self.book("다른제목.xlsx", self.other_titles)
        self.open(path)
        page = self.app.mapping
        self.assertIsNotNone(page)
        self.assertEqual(page.values["조회대상 LOT"].get(), "")
        self.assertEqual(page.column("공정 시작 열"), 8)
        page.apply()
        self.assertIn("조회대상 LOT", page.message.get())          # 안 고른 채로는 읽지 않음
        page.values["조회대상 LOT"].set(next(v for v in page.boxes["조회대상 LOT"]["values"] if v.startswith("C ")))
        page.apply()
        self.until(lambda: not self.app.worker and not self.app.mapping)
        self.assertEqual(len(self.app.rows), 22)
        self.open(path)                                           # 다음에는 묻지 않음
        self.assertIsNone(self.app.mapping)
        self.assertIn("일정 양식 1", self.app.view.result.layout.how)

    def test_only_the_last_of_quick_requests_is_shown(self):
        first, second = self.book("하나.xlsx"), self.book("둘.xlsx")
        self.app.begin(L.Source("파일", first), REF)
        self.app.begin(L.Source("파일", second), REF)
        self.until(lambda: not self.app.worker and self.app.view is not None)
        self.assertEqual(self.app.view.source.path, second)
        self.assertTrue(gc.isenabled())

    def test_paste_button_and_example(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(sheet_text(load_workbook(self.book())["일정"], "%m/%d"))
        with patch.object(L, "clipboard", return_value=self.root.clipboard_get()):
            self.app.paste()
        self.until(lambda: "연도" in self.app.message.get())
        self.assertIsNone(self.app.view)
        self.app.open_example()
        self.until(lambda: self.app.view is not None)
        self.assertIn("전부 가짜 데이터", self.app.state.get())
        self.pick("GK007")
        self.app.note.insert("1.0", "연습")
        self.app.save_note()
        self.assertFalse(self.store.notes.path.exists())          # 예제 메모는 실제 메모와 섞이지 않음

    def test_original_table_opens_at_the_problem_cell(self):
        self.open(self.book())
        self.pick("GK018")
        with patch.object(self.panel.webbrowser, "open") as opened:
            out = self.app.open_original()
        self.assertTrue(opened.call_args[0][0].endswith("#H22"))
        self.assertIn('id="H22" class="err"', out.read_text("utf-8"))
        self.assertTrue(out.is_relative_to(self.project.folder))

    def test_the_report_keeps_what_the_screen_showed(self):
        path = self.book()
        self.open(path)
        self.app.choose(2)
        self.app.report_button.invoke()
        page = self.app.report
        self.assertEqual([i.lot for i in page.report.items], self.lots())
        self.assertEqual((page.report.shown, page.report.ref_text), ("넘을 것 같음", "기준 시각 2026-12-18 08:00"))
        self.assertEqual(str(self.app.buttons["다시 읽기"].cget("state")), "disabled")
        before = page.report

        def later(wb):
            wb["일정"].cell(5, 3).value = "GK999"
        self.book(path.name, later)
        self.until(lambda: "다시 저장됐어요" in self.app.message.get())
        self.assertIs(page.report, before)                            # 연 때의 내용 그대로
        self.assertIsNone(self.app.worker)
        page.boxes[1].insert("1.0", "다듬은 글")
        page.buttons["글 복사"].invoke()                                # 막 고친 글도 들어감
        self.assertIn("다듬은 글", self.root.clipboard_get())
        page.buttons["그림 저장"].invoke()
        self.assertTrue(page.saved.is_relative_to(self.project.folder))
        self.assertEqual(page.saved.read_bytes(), R.png(R.draw(before, page.words())[0]))
        self.app.close_report()
        self.app.open_report()
        self.assertEqual(self.app.report.words().more, "다듬은 글")       # 같은 내용이면 다듬은 글이 남음
        self.app.report.reset()
        self.assertEqual(self.app.report.words(), R.first_words(before))
        self.app.close_report()
        self.until(lambda: any(r.lot.lot == "GK999" for r in self.app.rows))

    def test_the_report_fits_small_windows_and_a_new_file_closes_it(self):
        self.open(self.book())
        self.app.open_report()
        page = self.app.report
        for size in ("1060x710", "1060x548", "740x510"):
            self.resize(size)
            with self.subTest(size):
                for w in (*page.buttons.values(), *page.boxes, page.preview):
                    self.assertTrue(w.winfo_ismapped())
                    self.assertLessEqual(w.winfo_rootx() + w.winfo_width(), self.root.winfo_rootx() + self.root.winfo_width())
                    self.assertLessEqual(w.winfo_rooty() + w.winfo_height(), self.root.winfo_rooty() + self.root.winfo_height())
                self.assertGreater(page.photo.width(), 380)
                self.assertLessEqual(page.photo.height(), page.preview.winfo_height())
        self.open(self.book("새 파일.xlsx"))
        self.assertIsNone(self.app.report)
        self.assertTrue(self.app.main.winfo_ismapped())

    def test_the_report_says_when_it_cannot_be_saved_or_copied(self):
        self.open(self.book())
        self.app.open_report()
        page = self.app.report
        with patch.object(R, "save", side_effect=PermissionError(13, "막힘")):
            page.save()
        self.assertIn("저장하지 못했어요 (막힘)", page.state.get())
        self.assertEqual(str(page.buttons["저장한 그림 열기"].cget("state")), "disabled")
        with patch.object(R, "copy_image", side_effect=OSError("막고 있어요")):
            page.copy_image()
        self.assertIn("막고 있어요", page.state.get())
        page.boxes[0].insert("1.0", "긴 글 " * 200)
        page.save()
        self.assertIn("끝이 잘려", page.state.get())

    @unittest.skipUnless(os.name == "nt", "Windows 클립보드")
    def test_the_picture_reaches_the_windows_clipboard(self):
        from PIL import ImageGrab
        self.open(self.book())
        self.app.open_report()
        self.app.report.copy_image()
        self.assertIn("복사했어요", self.app.report.state.get())
        self.assertEqual(ImageGrab.grabclipboard().convert("RGB").tobytes(), self.app.report.image.tobytes())

    def test_reference_time_words(self):
        self.assertEqual(self.panel.parse_ref("2026-12-18"), date(2026, 12, 18))
        self.assertEqual(self.panel.parse_ref(" 2026-12-18 00:00 "), datetime(2026, 12, 18))
        self.assertIsNone(self.panel.parse_ref(""))
        with self.assertRaises(ValueError):
            self.panel.parse_ref("12/18")


class RunTatProgram(Base):
    """분석 워크스페이스와 별개 프로그램 (작업방 #277)."""

    def user(self):
        return patch.dict(os.environ, {"LOCALAPPDATA": str(self.dir / "사용자"), "ANALYSIS_PRELAUNCH": "0"})

    def test_the_workspace_no_longer_offers_it_but_names_its_old_results(self):
        import tkinter as tk
        from suite.core import Project
        from suite.ui import Hub
        with self.user():
            case = Project.create(self.dir / "작업", "가짜 건")
            (case.output_dir("runtat") / "보고.png").write_bytes(b"x")
            root = tk.Tk()
            try:
                hub = Hub(root, self.dir / "작업")
                root.update()
                self.assertFalse(hub.tool_tree.exists("runtat"))
                hub.open_in_tool("runtat")
                self.assertIsNone(hub.active)
                rows = [hub.result_tree.item(i, "values") for i in hub.result_tree.get_children()]
                self.assertEqual([r[1] for r in rows], ["Run · TAT 현황"])
            finally:
                root.destroy()
                hub = None
                gc.collect()

    def test_it_runs_alone_with_the_notes_kept_from_the_workspace(self):
        import tkinter as tk
        import app as program
        with self.user():
            S.Store(self.dir / "사용자" / "AnalysisSuite" / "runtat").notes.set("GK007", "FM-D1", "남는 메모")
            root = tk.Tk()
            try:
                p = program.Program(root, program.Folder(self.dir / "문서"))
                p.app.begin(L.Source("파일", self.book()), REF)
                end = time.monotonic() + 20
                while not p.app.view and time.monotonic() < end:
                    root.update()
                    time.sleep(.01)
                self.assertEqual(p.app.selected().lot.lot, "GK007")
                self.assertEqual(p.app.note.get("1.0", "end-1c"), "남는 메모")
                with patch("webbrowser.open"):
                    self.assertEqual(p.app.open_original().parent, self.dir / "문서")
                p.show_guide()
                root.update()
                self.assertIn("표 가져오기", p.guide.winfo_children()[0].body.get("1.0", "end"))
                p.app.store.notes.keep("GK006", "FM-D1", "막힌 메모")
                with blocked(), patch("tkinter.messagebox.askyesno", return_value=False) as asked:
                    self.assertFalse(p.close())                   # 버리겠다고 답하지 않으면 닫지 않음
                    self.assertEqual(asked.call_count, 1)
                self.assertFalse(p.app.closed)
                self.assertTrue(p.close())                        # 저장되면 묻지 않고 닫음
            finally:
                try:
                    root.destroy()
                except tk.TclError:
                    pass
                p = None
                gc.collect()
            self.assertEqual(S.Store(self.dir / "사용자" / "AnalysisSuite" / "runtat").notes.get("GK006", "FM-D1"), "막힌 메모")

    def test_the_start_file_opens_the_example_by_itself(self):
        import json
        import subprocess
        out = self.dir / "확인.json"
        with self.user():
            done = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "start_runtat.py"), "--check", str(out)],
                                  cwd=self.dir, capture_output=True, text=True, encoding="utf-8", timeout=90)
        self.assertEqual(done.returncode, 0, done.stderr)
        found = json.loads(out.read_text("utf-8"))
        self.assertEqual((found["lots"], found["first"]), (22, "GK007"))
        self.assertFalse((self.dir / "사용자").exists())          # 확인은 이 PC의 메모 자리를 건드리지 않음


if __name__ == "__main__":
    unittest.main(verbosity=2)
