"""파일 또는 붙여넣은 표 → 읽기 · 계산.  화면(Tk)을 쓰지 않으므로 다른 스레드에서 돌려도 된다."""
import csv
import io
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

from openpyxl import Workbook

import mes_reader as M
import tat_calc as T

EXAMPLE = Path(__file__).resolve().parent / "examples" / "가짜_TAT_일정.xlsx"
EXAMPLE_REF = datetime(2026, 12, 18, 8, 0)
XML_FORMAT = "XML Spreadsheet"


class PasteError(Exception):
    """붙여넣은 내용을 표로 쓸 수 없음."""


class NeedLayout(Exception):
    """열을 못 맞춤.  book: 열 맞추기 화면에 보일 표."""

    def __init__(self, error, book):
        super().__init__(str(error))
        self.error, self.book = error, book


@dataclass
class Source:
    kind: str                           # "파일" · "붙여넣기" · "예제"
    path: Path | None = None
    data: object = None                 # 붙여넣기: bytes(Excel XML) 또는 str(탭으로 나뉜 글자)

    @property
    def name(self):
        return self.path.name if self.path else "붙여넣은 표"


@dataclass
class Loaded:
    source: Source
    book: M.Book
    result: M.Result
    rows: list
    at: datetime
    signature: tuple | None
    ref: object = None                  # 사용자가 정한 기준.  None이면 읽은 때
    targets_from: str = ""              # 붙여넣은 표: 마지막으로 연 파일 (쓸 목표가 없는 파일이어도)


def signature(path):
    """파일이 바뀌었는지 보는 값.  없거나 잠깐 못 보면 None."""
    try:
        s = os.stat(path)
        return s.st_mtime_ns, s.st_size
    except OSError:
        return None


# ── 붙여넣기 ─────────────────────────────────────────────────────────────────────────────────────
def _clean(v):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", v)


def xml_rows(raw, ws):
    """Excel이 복사할 때 함께 넣는 'XML Spreadsheet'.  월/일로만 보이는 칸도 연도 · 시각이 그대로 있다."""
    raw = raw.rstrip(b"\0")
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise PasteError("Excel에서 복사한 표가 아니에요.")
    n = "{urn:schemas-microsoft-com:office:spreadsheet}"
    try:
        table = ElementTree.fromstring(raw).find(f"{n}Worksheet/{n}Table")
        if table is None:
            raise PasteError("복사한 내용에 표가 없어요.")
        r, merges = 0, []
        for row in table.findall(f"{n}Row"):
            r = int(row.get(f"{n}Index", r + 1))
            c = 0
            for cell in row.findall(f"{n}Cell"):
                c = int(cell.get(f"{n}Index", c + 1))
                data = cell.find(f"{n}Data")
                if data is not None:
                    v, kind = _clean("".join(data.itertext())), data.get(f"{n}Type")
                    if kind == "DateTime":
                        v = datetime.fromisoformat(v)
                        v = (v + timedelta(milliseconds=500)).replace(microsecond=0)        # Excel 소수 오차 (08:59:59.999)
                    elif kind == "Number":
                        v = float(v)
                    if v != "":
                        ws.cell(r, c).value = v
                across, down = int(cell.get(f"{n}MergeAcross", 0)), int(cell.get(f"{n}MergeDown", 0))
                if across or down:
                    merges.append((r, c, r + down, c + across))
                c += across
            r += int(row.get(f"{n}Span", 0))
        for r1, c1, r2, c2 in merges:
            ws.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)
    except (ElementTree.ParseError, ValueError) as error:
        raise PasteError(f"복사한 표를 읽지 못했어요 ({error}). 파일 열기로 열어 주세요.") from None


def text_rows(data, ws):
    for r, line in enumerate(csv.reader(io.StringIO(data.replace("\0", "")), delimiter="\t"), 1):
        for c, v in enumerate(line, 1):
            if v.strip():
                ws.cell(r, c).value = _clean(v)


def pasted_book(data, targets):
    """일정 표 + 마지막으로 연 파일의 TAT 기준(B · C열)."""
    wb = Workbook()
    ws = wb.active
    ws.title = M.SHEET
    (xml_rows if isinstance(data, bytes) else text_rows)(data, ws)
    if not ws._cells:
        raise PasteError("복사한 표가 비어 있어요.")
    if targets:
        tat = wb.create_sheet(M.TAT_SHEET)
        for r, pair in enumerate(targets, 1):
            for c, v in zip((2, 3), pair):
                tat.cell(r, c).value = v
    return M.Book.from_workbook(wb, "붙여넣은 표")


def check_years(result):
    """글자로만 붙은 표는 화면에 보이던 '12/9'뿐이라 연도를 알 수 없다.  짐작하지 않고 파일로 열게 한다."""
    kinds = [i.kind for i in result.issues]
    if "두 자리 연도" in kinds or ("연도 없는 날짜" in kinds and not result.counts["읽음"]):
        i = next(i for i in result.issues if i.kind in ("두 자리 연도", "연도 없는 날짜"))
        raise PasteError(f"붙여넣은 날짜에 연도가 제대로 없어요 (예: '{i.value}'). [파일 열기]로 Excel 파일을 열어 주세요.")


def windows_clipboard():
    """(Excel XML bytes | None, 글자)."""
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    user.OpenClipboard.argtypes = [wintypes.HWND]
    user.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    user.RegisterClipboardFormatW.restype = wintypes.UINT
    user.GetClipboardData.argtypes = [wintypes.UINT]
    user.GetClipboardData.restype = wintypes.HANDLE
    for f in (kernel.GlobalLock, kernel.GlobalUnlock, kernel.GlobalSize):
        f.argtypes = [wintypes.HGLOBAL]
    kernel.GlobalLock.restype, kernel.GlobalSize.restype = ctypes.c_void_p, ctypes.c_size_t
    for _ in range(20):                                                 # 다른 프로그램이 잠깐 쓰고 있을 수 있음
        if user.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise PasteError("다른 프로그램이나 보안 프로그램이 복사한 내용을 막고 있어요. [파일 열기]를 써 주세요.")

    def take(number):
        handle = user.GetClipboardData(number)
        pointer = kernel.GlobalLock(handle) if handle else None
        if not pointer:
            return None
        try:
            return ctypes.string_at(pointer, kernel.GlobalSize(handle))
        finally:
            kernel.GlobalUnlock(handle)
    try:
        return take(user.RegisterClipboardFormatW(XML_FORMAT)), (take(13) or b"").decode("utf-16-le", "replace").split("\0")[0]
    finally:
        user.CloseClipboard()


def clipboard(widget):
    """붙여넣을 내용: Excel XML이 있으면 그것(연도 · 시각이 정확함), 없으면 글자."""
    if os.name == "nt":
        xml, words = windows_clipboard()
    else:
        import tkinter as tk
        xml = None
        try:
            words = widget.clipboard_get()
        except tk.TclError:
            words = ""
    if xml:
        return xml
    if not words.strip():
        raise PasteError("복사한 표가 없어요. Excel에서 일정 표를 제목 세 줄까지 골라 복사한 뒤 눌러 주세요.")
    return words


# ── 읽기 ─────────────────────────────────────────────────────────────────────────────────────────
def load(source, store, ref=None, layout=None, save_as=None):
    """layout · save_as: 열 맞추기 화면에서 정한 것.  끝까지 읽힌 뒤에만 저장한다.
    목표 · 최근 파일 · 열 맞추기를 저장하지 못해도 파일은 열린다 (Store가 들고 있다가 다시 저장).

    ReadError · PasteError · NeedLayout을 낼 수 있다."""
    seen = signature(source.path) if source.path else None              # 읽는 동안 바뀌면 다음 확인 때 다시 읽게 먼저 본다
    came = ""
    if source.path:
        book = M.Book(source.path)
    else:
        targets, came = store.last_targets()
        book = pasted_book(source.data, targets)
    when = ref or (EXAMPLE_REF if source.kind == "예제" else None)
    try:
        used = layout or (M.find_layout(book) if source.kind == "예제" else store.find_layout(book))
        if not source.path:
            used.tat_sheet, used.tat_key, used.tat_value = M.TAT_SHEET, 2, 3
        result = M.read(book, used, when)
    except M.LayoutError as error:
        raise NeedLayout(error, book) from None
    if isinstance(source.data, str):
        check_years(result)
    if save_as:
        store.save_preset(book, used, save_as)
    if source.kind == "파일":
        store.remember_targets(book, used)                              # 목표가 없는 파일도: 이전 파일의 목표가 남지 않게
        store.remember_file(source.path)
    return Loaded(source, book, result, T.calculate(result), datetime.now(), seen, ref, came)
