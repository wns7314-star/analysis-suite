from __future__ import annotations

import copy
import json
import math
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from measurement_ocr_v2 import (
    settled,
    APP_VERSION,
    SUPPORTED_SUFFIXES,
    Box,
    ImageScanResult,
    MeasurementDetection,
    MeasurementTemplate,
    RapidOCREngine,
    complete_group_order,
    create_template_from_result,
    derive_group_order,
    excel_columns,
    excel_states,
    undo_export_marks,
    column_choices,
    apply_column_like,
    assign_export_columns,
    user_column_token,
    matching_unassigned,
    unassigned_counts,
    UNASSIGNED,
    NEW_COLUMN,
    export_excel,
    identity_warnings,
    infer_identities,
    load_template,
    mark_duplicate_point_names,
    measurement_group_label,
    move_detection_within_group,
    switch_use,
    order_result_by_groups,
    order_result_by_template,
    save_template,
    scan_images,
    validate_manual_measurement,
    validate_point_name,
)
from PIL import Image, ImageOps, ImageTk

# Dot #155: a value whose same point cannot be told is left column-less — said so, with why
UNSURE_PLACE = ("같은 측정점인지 확인할 수 없는 열 미배정 값 {n}개는 그대로 두었습니다 "
                "(그 이미지의 같은 종류 값 개수가 기준과 다름 — 빠지거나 지운 값이 있음 · [값 수정]에서 열을 골라 주세요).")

import image_tags


def default_criteria_file():
    """지난 기준: 이 PC 전체 (항목명 + 단위) — 비교 화면과 Excel 비교표가 같은 파일을 쓴다."""
    from tag_compare import default_criteria_file as where
    return where()


def CriteriaStore(path):
    from tag_compare import CriteriaStore as store
    return store(path)


def open_path(path: Path) -> None:
    if sys.platform.startswith("win"):
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


DETECTION_WIDTHS = {   # the review screen's value list (px); ‘Excel 열’ fits ‘열 미배정 값’ whole
    "order": 48,
    "use": 48,
    "point": 105,
    "group": 62,
    "value": 90,
    "unit": 55,
    "conf": 70,
    "status": 100,
    "excel": 150,
    "raw": 180,
}


def excel_column_width(font) -> int:
    """‘Excel 열’ width in px: never narrower than ‘열 미배정 값’ in the list's own font (large fonts and DPI scaling
    made a fixed width cut it to ‘열 미…’)."""
    return max(DETECTION_WIDTHS["excel"], font.measure(UNASSIGNED) + 30)


class MeasurementEditDialog:
    def __init__(
        self,
        parent: tk.Misc,
        *,
        title: str,
        point_name: str = "",
        value: str = "",
        unit: str = "",
        allow_blank: bool = False,
        columns=(),
        column: str = "",
        others: int = 0,
    ) -> None:
        self.result: tuple[str, str, str] | None = None
        self.allow_blank = allow_blank
        self.column = column   # the Excel column chosen (a label or UNASSIGNED); shown only when columns are given
        window = self.window = tk.Toplevel(parent)
        window.title(title)
        window.transient(parent.winfo_toplevel())
        window.resizable(False, False)

        body = ttk.Frame(window, padding=16)
        body.grid(sticky="nsew")
        ttk.Label(body, text="포인트명 (없으면 빈칸)").grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        self.point_var = tk.StringVar(value=point_name)
        point_entry = ttk.Entry(body, textvariable=self.point_var, width=36)
        point_entry.grid(row=1, column=0, columnspan=2, pady=(4, 12), sticky="ew")

        ttk.Label(body, text="수치값 (숫자만)").grid(row=2, column=0, sticky="w")
        self.value_var = tk.StringVar(value=value)
        value_entry = ttk.Entry(body, textvariable=self.value_var, width=24)
        value_entry.grid(row=3, column=0, padx=(0, 10), pady=(4, 12), sticky="ew")

        ttk.Label(body, text="단위").grid(row=2, column=1, sticky="w")
        self.unit_var = tk.StringVar(value=unit or "nm")
        unit_combo = ttk.Combobox(
            body,
            textvariable=self.unit_var,
            values=("nm", "µm", "°"),
            state="readonly",
            width=8,
        )
        unit_combo.grid(row=3, column=1, pady=(4, 12), sticky="ew")
        self.column_var = tk.StringVar(value=column or UNASSIGNED)
        if columns:
            # where this value goes in the Excel: the user's choice is kept on every save
            ttk.Label(body, text="Excel 열 (고르면 저장할 때 그대로 유지)").grid(row=6, column=0, columnspan=2, sticky="w")
            ttk.Combobox(body, textvariable=self.column_var, values=(*columns, UNASSIGNED), state="readonly",
                         width=24).grid(row=7, column=0, columnspan=2, pady=(4, 12), sticky="ew")
        # 149-1: the same column for the other images' readings at this place that have none yet (at once)
        self.apply_all = False
        self.apply_all_var = tk.BooleanVar(value=bool(others))
        if columns and others:
            ttk.Checkbutton(body, text=f"나머지 이미지의 같은 순서 값에도 이 열 적용 (열 미배정 {others}개)",
                            variable=self.apply_all_var).grid(row=9, column=0, columnspan=2, sticky="w",
                                                              pady=(0, 12))

        note = "빈 값으로 두면 검토 필요 상태로 저장됩니다." if allow_blank else "예: 428.0 또는 56.85"
        ttk.Label(body, text=note, foreground="#666666").grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(0, 12)
        )
        buttons = ttk.Frame(body)
        buttons.grid(row=10, column=0, columnspan=2, sticky="e")
        ttk.Button(buttons, text="취소", command=window.destroy).pack(side="right")
        ttk.Button(buttons, text="적용", command=self._accept).pack(
            side="right", padx=(0, 8)
        )
        window.bind("<Return>", lambda _event: self._accept())
        window.bind("<Escape>", lambda _event: window.destroy())
        value_entry.focus_set()
        window.grab_set()
        window.wait_visibility()
        window.update_idletasks()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - window.winfo_width()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - window.winfo_height()) // 2)
        window.geometry(f"+{x}+{y}")
        parent.wait_window(window)

    def _accept(self) -> None:
        self.column = self.column_var.get()
        self.apply_all = bool(self.apply_all_var.get())
        point_name = self.point_var.get().strip()
        value = self.value_var.get().strip()
        unit = self.unit_var.get().strip()
        try:
            point_name = validate_point_name(point_name)
        except ValueError as exc:
            messagebox.showerror("입력 확인", str(exc), parent=self.window)
            return
        if not value and self.allow_blank:
            self.result = (point_name, "", unit)
            self.window.destroy()
            return
        try:
            normalized_value, normalized_unit = validate_manual_measurement(value, unit)
            self.result = (point_name, normalized_value, normalized_unit)
        except ValueError as exc:
            messagebox.showerror("입력 확인", str(exc), parent=self.window)
            return
        self.window.destroy()


WHEEL = 1.1                 # one notch of the wheel in the review preview, as in 두 장 겹쳐 비교
MAX_PREVIEW_SCALE = 12.0    # screen pixels per image pixel


def waiting_for_check(results, template) -> int:
    """How many values the saved Excel will ask to check — those that only have no column are counted apart."""
    return sum(status != "정상" and (column != UNASSIGNED or results[i].detections[j].status != "정상")
               for (i, j), (column, status) in excel_states(results, template).items() if column)


class ReviewDialog:
    _states: dict = {}      # {(image, value): (Excel column, state)} as a save would have it now (_look_ahead)

    def __init__(
        self,
        parent: tk.Misc,
        results: list[ImageScanResult],
        template: MeasurementTemplate | None,
        on_accept=None,
    ) -> None:
        self.results = copy.deepcopy(results)
        self.template = copy.deepcopy(template)
        self.accepted = False
        self.current_result_index = 0
        self.current_detection_index: int | None = None
        self._photo: ImageTk.PhotoImage | None = None
        self._preview_map = (1.0, 0.0, 0.0)
        self._times = 1.0                # how much larger than the whole picture (the wheel); 1 = whole, in the middle
        self._centre = None              # the image point in the middle of the preview while enlarged
        self._source = None              # (path, its picture): the wheel does not read the file again
        self._add_mode = False
        self.group_order = list(template.group_order) if template else []
        for result in self.results:
            self.group_order = complete_group_order(
                self.group_order or derive_group_order(result.detections),
                result.detections,
            )
        for result in self.results:
            order_result_by_groups(result, self.group_order, preserve_within_group=True)

        self.on_accept=on_accept
        if on_accept is None:
            window = self.window = tk.Toplevel(parent)
            window.title("후보 이미지 · 측정값 검토")
            window.geometry("1280x820")
            window.minsize(980, 680)
            window.transient(parent.winfo_toplevel())
            window.protocol("WM_DELETE_WINDOW", self._cancel)
        else:
            from suite.panels import detail_page
            window=self.window=detail_page(parent,'후보 이미지 · 측정값 검토')

        toolbar = ttk.Frame(window, padding=(10, 8))
        toolbar.pack(fill="x")
        ttk.Label(
            toolbar,
            text="값을 확인하고, 그룹 순서와 그룹 안의 값 순서를 지정하세요.",
            font=("맑은 고딕", 10, "bold"),
        ).pack(side="left")
        self.summary_var = tk.StringVar()
        ttk.Label(toolbar, textvariable=self.summary_var, foreground="#A05A00").pack(
            side="right"
        )

        paned = ttk.Panedwindow(window, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        left = ttk.Frame(paned)
        right = ttk.Frame(paned)
        paned.add(left, weight=2)
        paned.add(right, weight=3)

        # 도구 재편 단계 2: [정상]/[불량] — one click in the list's 정상/불량 cell (again: cleared, the other: replaced),
        # or several images at once with the buttons below; the panel number pairs a normal and a defect image
        self._build_tag_bar(left)
        list_area = ttk.Frame(left)
        list_area.pack(side="top", fill="both", expand=True)
        # the file name right after 사용, then the tags: which picture was tagged reads off the row (피클 V1)
        image_columns = ("use", "file", "normal", "defect", "panel", "status", "sample", "seq", "count")
        self.image_tree = ttk.Treeview(
            list_area, columns=image_columns, show="headings", selectmode="extended"
        )
        image_headings = {
            "use": "사용",
            "status": "상태",
            "normal": "정상",
            "defect": "불량",
            "panel": "패널",
            "sample": "시료",
            "seq": "순번",
            "count": "검출",
            "file": "파일명",
        }
        image_widths = {"use": 40, "status": 76, "normal": 60, "defect": 60, "panel": 100, "sample": 64,
                        "seq": 40, "count": 40, "file": 150}
        try:   # ‘패널 99 · 확인’ whole with the PC's own list font (피클 V2: ‘쌍’ showed as ‘상’)
            import tkinter.font as tkfont
            listfont = ttk.Style().lookup("Treeview", "font") or "TkDefaultFont"
            font = (tkfont.nametofont(listfont) if isinstance(listfont, str) and listfont.startswith("Tk")
                    else tkfont.Font(font=listfont))
            image_widths["panel"] = max(image_widths["panel"], font.measure("패널 99 · 확인") + 18)
        except Exception:
            pass
        for column in image_columns:
            self.image_tree.heading(column, text=image_headings[column])
            self.image_tree.column(column, width=image_widths[column], stretch=column == "file",
                                   anchor="center" if column in ("normal", "defect") else "w")
        self.image_tree.tag_configure("tag_normal", background="#E6F0FB")
        self.image_tree.tag_configure("tag_defect", background="#FBE7E5")
        image_scroll = ttk.Scrollbar(list_area, orient="vertical", command=self.image_tree.yview)
        self.image_xscroll = ttk.Scrollbar(list_area, orient="horizontal", command=self.image_tree.xview)
        self.image_tree.configure(yscrollcommand=image_scroll.set, xscrollcommand=self.image_xscroll.set)
        list_area.columnconfigure(0, weight=1)
        list_area.rowconfigure(0, weight=1)
        self.image_tree.grid(row=0, column=0, sticky="nsew")
        image_scroll.grid(row=0, column=1, sticky="ns")
        self.image_xscroll.grid(row=1, column=0, sticky="ew")
        self.image_tree.bind("<<TreeviewSelect>>", self._on_image_select)
        self.image_tree.bind("<Button-1>", self._image_click)
        self.image_tree.bind("<Double-1>", self._image_double_click)

        preview_frame = ttk.LabelFrame(right, text="원본 미리보기 · 검출 위치 (휠로 확대/축소 · 오른쪽 단추로 끌어 이동)")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)
        preview_frame.grid(row=0, column=0, sticky="nsew")
        self.canvas = tk.Canvas(preview_frame, width=150, height=120, bg="#242424", highlightthickness=0)
        # on the picture's corner and only while enlarged: the picture keeps the whole height
        self.fit_button = ttk.Button(self.canvas, command=self._fit_preview, padding=(8, 3))
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _event: self._draw_preview())
        self.canvas.bind("<Button-1>", self._canvas_click)
        self.canvas.bind("<MouseWheel>", lambda e: self._zoom_preview(WHEEL ** (e.delta / 120), e.x, e.y))
        self.canvas.bind("<Button-4>", lambda e: self._zoom_preview(WHEEL, e.x, e.y))
        self.canvas.bind("<Button-5>", lambda e: self._zoom_preview(1 / WHEEL, e.x, e.y))
        self.canvas.bind("<ButtonPress-3>", self._pan_start)
        self.canvas.bind("<B3-Motion>", self._pan_move)

        detail_frame = ttk.LabelFrame(right, text="현재 이미지 측정값")
        detail_frame.grid(row=1, column=0, sticky="ew", pady=(7, 0))
        detection_columns = (
            "order",
            "use",
            "point",
            "group",
            "value",
            "unit",
            "conf",
            "status",
            "excel",
            "raw",
        )
        self.detection_tree = ttk.Treeview(
            detail_frame,
            columns=detection_columns,
            show="headings",
            height=4,           # the rest scrolls: the height goes to the picture the values are checked against
            selectmode="browse",
        )
        detection_headings = {
            "order": "순서",
            "use": "사용",
            "point": "포인트명",
            "group": "그룹",
            "value": "수치값",
            "unit": "단위",
            "conf": "신뢰도",
            "status": "상태",
            "excel": "Excel 열",
            "raw": "OCR 원문",
        }
        detection_widths = dict(DETECTION_WIDTHS)
        try:
            import tkinter.font as tkfont
            listfont = ttk.Style().lookup("Treeview", "font") or "TkDefaultFont"
            detection_widths["excel"] = excel_column_width(tkfont.nametofont(listfont) if isinstance(listfont, str)
                                                           and listfont.startswith("Tk") else tkfont.Font(font=listfont))
        except Exception:
            pass
        for column in detection_columns:
            self.detection_tree.heading(column, text=detection_headings[column])
            self.detection_tree.column(column, width=detection_widths[column], stretch=column == "raw")
        detail_scroll = ttk.Scrollbar(
            detail_frame, orient="vertical", command=self.detection_tree.yview
        )
        self.detection_tree.configure(yscrollcommand=detail_scroll.set)
        horizontal = ttk.Scrollbar(detail_frame, orient="horizontal", command=self.detection_tree.xview)
        self.detection_tree.configure(xscrollcommand=horizontal.set)
        detail_frame.columnconfigure(0, weight=1)
        self.detection_tree.grid(row=0, column=0, sticky="ew")
        detail_scroll.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.detection_tree.bind("<<TreeviewSelect>>", self._on_detection_select)
        self.detection_tree.bind("<Double-1>", lambda _event: self._edit_detection())

        controls = ttk.Frame(right, padding=(0, 6, 0, 0))
        controls.grid(row=2, column=0, sticky="ew")
        ttk.Button(controls, text="이미지 사용 전환", command=self._toggle_image, padding=(8, 3)).pack(side="left")
        ttk.Separator(controls, orient="vertical").pack(side="left", fill="y", padx=7)
        ttk.Button(controls, text="값 수정", command=self._edit_detection, padding=(8, 3)).pack(side="left")
        ttk.Button(controls, text="값 사용 전환", command=self._toggle_detection, padding=(8, 3)).pack(side="left", padx=(5, 0))
        ttk.Button(controls, text="누락 위치 추가", command=self._start_add, padding=(8, 3)).pack(side="left", padx=(5, 0))

        value_controls = ttk.Frame(right, padding=(0, 4, 0, 0))     # moving a value, moving its group: one line
        value_controls.grid(row=3, column=0, sticky="ew")
        ttk.Label(value_controls, text="같은 그룹 안").pack(side="left", padx=(0, 5))
        self.move_value_up_button = ttk.Button(
            value_controls, text="값 위로", command=lambda: self._move_detection(-1), padding=(8, 3)
        )
        self.move_value_up_button.pack(side="left")
        self.move_value_down_button = ttk.Button(
            value_controls, text="값 아래로", command=lambda: self._move_detection(1), padding=(8, 3)
        )
        self.move_value_down_button.pack(side="left", padx=(5, 0))

        ttk.Label(value_controls, text="그룹 전체").pack(side="left", padx=(14, 5))
        ttk.Button(
            value_controls, text="그룹 위로", command=lambda: self._move_group(-1), padding=(8, 3)
        ).pack(side="left")
        ttk.Button(
            value_controls, text="그룹 아래로", command=lambda: self._move_group(1), padding=(8, 3)
        ).pack(side="left", padx=(5, 0))

        template_row = ttk.Frame(right)
        template_row.grid(row=5, column=0, sticky="w", pady=(5, 3))
        self.set_template_button = ttk.Button(
            template_row,
            text="현재 순서를 기준으로 설정",
            command=self._set_template,
            padding=(8, 3),
        )
        self.set_template_button.pack(side="left")
        # 149-1: like the order, this image's Excel columns for the other images' unassigned readings (at once)
        self.set_columns_button = ttk.Button(
            template_row,
            text="현재 이미지 열 배정을 기준으로 설정",
            command=self._set_column_template,
            padding=(8, 3),
        )
        self.set_columns_button.pack(side="left", padx=(6, 0))

        self.hint_var = tk.StringVar(value="값 선택 → 위/아래 이동 → [현재 순서를 기준으로 설정]")
        ttk.Label(right, textvariable=self.hint_var, foreground="#555555", wraplength=480).grid(
            row=6, column=0, sticky="ew", pady=(0, 2)
        )

        bottom = ttk.Frame(window, padding=(10, 4, 10, 10))
        bottom.pack(side="bottom", before=paned, fill="x")
        ttk.Button(bottom, text="취소", command=self._cancel).pack(side="right")
        ttk.Button(bottom, text="검토 완료", command=self._accept).pack(
            side="right", padx=(0, 8)
        )

        self._refresh_image_tree()
        if self.results:
            self.image_tree.selection_set("0")
            self.image_tree.focus("0")
            self._show_result(0)
        self._update_summary()
        if on_accept is None:
            window.grab_set()
            parent.wait_window(window)

    def _current_result(self) -> ImageScanResult | None:
        if not self.results:
            return None
        return self.results[self.current_result_index]

    def _current_detection(self) -> MeasurementDetection | None:
        result = self._current_result()
        if result is None or self.current_detection_index is None:
            return None
        if not (0 <= self.current_detection_index < len(result.detections)):
            return None
        return result.detections[self.current_detection_index]

    def _image_state(self, index: int, unplaced: dict | None = None) -> str:
        """The image list's state: values that go in no Excel column are named, never shown as ‘정상’."""
        if unplaced is None:
            unplaced = unassigned_counts(self.results, self.template)
        result = self.results[index]
        n = unplaced.get(index, 0) if result.selected else 0
        if not n and any(i == index and column and status != "정상"
                         for (i, _j), (column, status) in self._states.items()):
            return "확인 필요"
        return f"{UNASSIGNED[:-2]} {n}개" if n else result.status

    def _look_ahead(self) -> dict:
        """The export's own rule, now: the check it will ask for is shown here, not found in the Excel (#349)."""
        try:
            self._states = excel_states(self.results, self.template)
        except Exception:
            self._states = {}
        return self._states

    def _status(self, index: int) -> str:
        """The state of the current image's value `index`, as the saved Excel will have it."""
        detection = self._current_result().detections[index]
        return self._states.get((self.current_result_index, index), ("", detection.status))[1]

    def _refresh_image_tree(self) -> None:
        selected_iids = self.image_tree.selection()
        for item in self.image_tree.get_children():
            self.image_tree.delete(item)
        unplaced = {}
        for (i, _j), (column, _status) in self._look_ahead().items():
            if column == UNASSIGNED:
                unplaced[i] = unplaced.get(i, 0) + 1
        for index, result in enumerate(self.results):
            tag = getattr(result, "tag", "")
            self.image_tree.insert(
                "",
                "end",
                iid=str(index),
                values=(
                    "예" if result.selected else "아니오",
                    result.path.name,
                    self._tag_cell(result, image_tags.NORMAL),
                    self._tag_cell(result, image_tags.DEFECT),
                    image_tags.panel_label(self.results, index),
                    self._image_state(index, unplaced),
                    result.sample_id,
                    result.image_index,
                    len(result.detections),
                ),
                tags=("tag_normal",) if tag == image_tags.NORMAL else ("tag_defect",) if tag == image_tags.DEFECT else (),
            )
        keep = [iid for iid in selected_iids if self.image_tree.exists(iid)]
        if keep:
            self.image_tree.selection_set(keep)
        self._update_tag_summary()

    def _refresh_detection_tree(self) -> None:
        for item in self.detection_tree.get_children():
            self.detection_tree.delete(item)
        result = self._current_result()
        if result is None:
            return
        # where each value goes in the Excel (the export's own rule) — a value in no column says so
        where = self._look_ahead()
        for index, detection in enumerate(result.detections):
            self.detection_tree.insert(
                "",
                "end",
                iid=str(index),
                values=(
                    detection.order,
                    "예" if detection.included else "아니오",
                    detection.point_name,
                    measurement_group_label(detection.group_key),
                    detection.value_text,
                    detection.unit,
                    f"{detection.confidence:.2f}",
                    self._status(index),
                    where.get((self.current_result_index, index), ("",))[0],
                    detection.raw_text,
                ),
            )
        if self.current_detection_index is not None and self.detection_tree.exists(str(self.current_detection_index)):
            self.detection_tree.selection_set(str(self.current_detection_index))

    def _on_image_select(self, _event: object = None) -> None:
        selection = self.image_tree.selection()
        if not selection:
            return
        focus = self.image_tree.focus()
        index = int(focus) if focus in selection else int(selection[0])
        # Rebuilding the image list queues another selection event. Do not
        # clear the selected measurement unless the user changed the image.
        if index != self.current_result_index:
            self._show_result(index)
        self._show_tag_help(index)

    # ------------------------------------------------------------ [정상]/[불량] · 패널 번호 (도구 재편 단계 2)

    TAG_HELP = ("목록의 정상·불량 칸을 한 번 누르면 정해지고, 다시 누르면 풀립니다. 같은 패널의 정상·불량은 같은 패널 "
                "번호를, 다른 패널이면 비워 두세요. 태그가 없어도 측정표·Excel은 그대로입니다.")

    def _build_tag_bar(self, left) -> None:
        bar = ttk.Frame(left, padding=(0, 6, 0, 0))
        bar.pack(side="bottom", fill="x")
        self.tag_summary_var = tk.StringVar(left)
        self.tag_warning_var = tk.StringVar(left)
        self.tag_hint_var = tk.StringVar(left, value=self.TAG_HELP)
        self.panel_var = tk.StringVar(left)
        ttk.Label(bar, textvariable=self.tag_summary_var, font=("맑은 고딕", 10, "bold")).grid(
            row=0, column=0, columnspan=6, sticky="w")
        ttk.Label(bar, text="선택한 이미지", width=12).grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.tag_buttons = {}
        for k, tag in enumerate(image_tags.TAGS):
            button = ttk.Button(bar, text=tag, width=7, command=lambda t=tag: self.tag_selected(t))
            button.grid(row=1, column=1 + k, sticky="w", padx=(0, 4), pady=(4, 0))
            self.tag_buttons[tag] = button
        ttk.Label(bar, text="패널 번호", width=12).grid(row=2, column=0, sticky="w", pady=(4, 0))
        self.panel_box = ttk.Spinbox(bar, from_=1, to=999, increment=1, width=6, textvariable=self.panel_var)
        self.panel_box.grid(row=2, column=1, sticky="w", pady=(4, 0))
        self.panel_box.bind("<Return>", lambda _e: self.apply_panel())
        self.panel_apply_button = ttk.Button(bar, text="적용", width=7, command=self.apply_panel)
        self.panel_apply_button.grid(row=2, column=2, sticky="w", padx=(0, 4), pady=(4, 0))
        self.panel_clear_button = ttk.Button(bar, text="비우기", width=7, command=self.clear_panel)
        self.panel_clear_button.grid(row=2, column=3, sticky="w", pady=(4, 0))
        self.tag_warning_label = ttk.Label(bar, textvariable=self.tag_warning_var, foreground="#B54708",
                                           wraplength=360)
        self.tag_warning_label.grid(row=3, column=0, columnspan=6, sticky="w", pady=(4, 0))
        self.tag_hint_label = ttk.Label(bar, textvariable=self.tag_hint_var, foreground="#555555", wraplength=360)
        self.tag_hint_label.grid(row=4, column=0, columnspan=6, sticky="w")

        def fit(event):   # the text wraps inside the list's width, whatever it is (피클 V3: cut at ‘…풀립니’)
            width = max(120, event.width - 8)
            self.tag_warning_label.configure(wraplength=width)
            self.tag_hint_label.configure(wraplength=width)
        bar.bind("<Configure>", fit)

    def _tag_cell(self, result, tag) -> str:
        """‘● 정상’ (정해짐) · ‘○ 정상’ · ‘○ 정상?’ (파일명 제안 — 눌러야 정해짐)."""
        if getattr(result, "tag", "") == tag:
            return f"● {tag}"
        if not getattr(result, "tag", "") and image_tags.suggest_from_name(result.path.name) == tag:
            return f"○ {tag}?"
        return f"○ {tag}"

    def _selected_rows(self) -> list[int]:
        rows = sorted(int(iid) for iid in self.image_tree.selection())
        return rows or ([self.current_result_index] if self.results else [])

    def _update_tag_summary(self) -> None:
        self.tag_summary_var.set(image_tags.summary(self.results))
        self.tag_warning_var.set("\n".join(f"⚠ {w}" for w in image_tags.warnings(self.results)))

    def _show_tag_help(self, index: int) -> None:
        if not (0 <= index < len(self.results)):
            return
        result = self.results[index]
        offer = image_tags.next_panel_suggestion(self.results, index)
        self.panel_var.set(result.panel or offer)
        hint = image_tags.suggest_from_name(result.path.name)
        if offer:
            self.tag_hint_var.set(f"앞의 정상 이미지가 패널 {offer}입니다 — 같은 패널이면 [적용]을 누르세요 "
                                  "(다른 패널이면 그대로 두세요).")
        elif hint and not result.tag:
            self.tag_hint_var.set(f"파일명 기준 {hint}? — 맞으면 목록의 ‘{hint}’ 칸이나 [{hint}]을 누르세요. "
                                  "누르기 전에는 정해지지 않습니다.")
        else:
            self.tag_hint_var.set(self.TAG_HELP)

    def _tags_changed(self, focus: int | None = None) -> None:
        self._refresh_image_tree()
        if focus is not None:
            self._show_tag_help(focus)

    def toggle_tag(self, index: int, tag: str) -> None:
        """One image: the same tag again clears it, the other replaces it."""
        result = self.results[index]
        result.tag = "" if result.tag == tag else tag
        self._tags_changed(index)

    def tag_selected(self, tag: str) -> None:
        """Every selected image gets the tag; when all already have it, pressing again clears them."""
        rows = self._selected_rows()
        if not rows:
            return
        clear = all(self.results[i].tag == tag for i in rows)
        for i in rows:
            self.results[i].tag = "" if clear else tag
        self._tags_changed(rows[0])

    def apply_panel(self) -> None:
        try:
            panel = image_tags.normalize_panel(self.panel_var.get())
        except ValueError as exc:
            self.tag_hint_var.set(f"{exc}. 다른 패널이면 [비우기]를 누르세요.")
            return
        rows = self._selected_rows()
        for i in rows:
            self.results[i].panel = panel
        self._tags_changed(rows[0] if rows else None)

    def clear_panel(self) -> None:
        rows = self._selected_rows()
        for i in rows:
            self.results[i].panel = ""
        self._tags_changed(rows[0] if rows else None)
        self.panel_var.set("")

    def _tag_column_at(self, event) -> tuple[int, str] | None:
        tree = self.image_tree
        if tree.identify_region(event.x, event.y) != "cell":
            return None
        row = tree.identify_row(event.y)
        number = tree.identify_column(event.x)        # '#3' — the n-th shown column
        try:
            column = tree["columns"][int(number.lstrip("#")) - 1]
        except (ValueError, IndexError):
            return None
        if not row or column not in ("normal", "defect"):
            return None
        return int(row), image_tags.NORMAL if column == "normal" else image_tags.DEFECT

    def _image_click(self, event) -> str | None:
        hit = self._tag_column_at(event)
        if hit is None:
            return None
        index, tag = hit
        self.image_tree.selection_set(str(index))
        self.image_tree.focus(str(index))
        if index != self.current_result_index:
            self._show_result(index)
        self.toggle_tag(index, tag)
        return "break"

    def _image_double_click(self, event) -> str | None:
        if self._tag_column_at(event) is not None:   # the second of two quick clicks on a tag cell is a tag click too
            return self._image_click(event)
        self._toggle_image()
        return None

    def _show_result(self, index: int) -> None:
        if index != self.current_result_index:
            self._times, self._centre = 1.0, None
        self.current_result_index = index
        self.current_detection_index = None
        self._refresh_detection_tree()
        self._draw_preview()

    def _on_detection_select(self, _event: object = None) -> None:
        selection = self.detection_tree.selection()
        self.current_detection_index = int(selection[0]) if selection else None
        self._look_at_detection()
        self._draw_preview()

    def _draw_preview(self) -> None:
        self.canvas.delete("all")
        result = self._current_result()
        if result is None or result.error:
            self.canvas.create_text(
                20,
                20,
                anchor="nw",
                fill="white",
                text=result.error if result else "이미지 없음",
            )
            return
        try:
            image = self._preview_source(result.path)
        except Exception as exc:
            self.canvas.create_text(20, 20, anchor="nw", fill="white", text=str(exc))
            return
        canvas_w, canvas_h = self._preview_size()
        scale = min(canvas_w / image.width, canvas_h / image.height) * self._times
        # the part in view: its middle never lets the picture's edge come further in than it has to
        offsets = []
        for k, (seen, length) in enumerate(((canvas_w, image.width), (canvas_h, image.height))):
            space = seen - length * scale
            offsets.append(space / 2 if space >= 0 or self._centre is None
                           else min(0.0, max(space, seen / 2 - self._centre[k] * scale)))
        offset_x, offset_y = offsets
        if self._times > 1:
            self._centre = ((canvas_w / 2 - offset_x) / scale, (canvas_h / 2 - offset_y) / scale)
        left, top = max(0, int(-offset_x / scale)), max(0, int(-offset_y / scale))
        right = min(image.width, math.ceil((canvas_w - offset_x) / scale))
        bottom = min(image.height, math.ceil((canvas_h - offset_y) / scale))
        size = max(1, round((right - left) * scale)), max(1, round((bottom - top) * scale))
        preview = image.resize(size, Image.Resampling.LANCZOS, box=(left, top, right, bottom))
        self._photo = ImageTk.PhotoImage(preview, master=self.canvas)
        self._preview_map = (scale, offset_x, offset_y)
        self.canvas.create_image(offset_x + left * scale, offset_y + top * scale, image=self._photo, anchor="nw")
        self.fit_button.configure(text=f"{self._times:.1f}배 · 전체 보기")
        if self._times == 1:
            self.fit_button.place_forget()
        else:
            self.fit_button.place(relx=1, x=-4, y=4, anchor="ne")
        for index, detection in enumerate(result.detections):
            x1 = offset_x + detection.box.x * scale
            y1 = offset_y + detection.box.y * scale
            x2 = offset_x + detection.box.x2 * scale
            y2 = offset_y + detection.box.y2 * scale
            selected = index == self.current_detection_index
            color = "#2D8CFF" if selected else "#9B9B9B" if not detection.included else "#FF9D00" if self._status(index) != "정상" else "#27C26A"
            width = 3 if selected else 2
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=color, width=width)
            self.canvas.create_text(
                x1 + 3,
                max(offset_y + 8, y1 - 7),
                text=(
                    f"{detection.order} {detection.point_name}"
                    if detection.point_name
                    else str(detection.order)
                ),
                anchor="sw",
                fill=color,
                font=("Arial", 10, "bold"),
            )

    def _preview_size(self) -> tuple[int, int]:
        return max(100, self.canvas.winfo_width()), max(100, self.canvas.winfo_height())

    def _preview_source(self, path) -> Image.Image:
        stamp = (str(path), Path(path).stat().st_mtime_ns)
        if self._source is None or self._source[0] != stamp:
            with Image.open(path) as source:
                self._source = stamp, ImageOps.exif_transpose(source).convert("RGB")
        return self._source[1]

    def _fit_preview(self) -> None:
        self._times, self._centre = 1.0, None
        self._draw_preview()

    def _zoom_preview(self, factor: float, x: float, y: float) -> str:
        """The wheel: larger around the pointer, never smaller than the whole picture."""
        result = self._current_result()
        if result is None or result.error or self._photo is None:
            return "break"
        scale, offset_x, offset_y = self._preview_map
        whole = scale / self._times
        times = max(1.0, min(self._times * factor, max(1.0, MAX_PREVIEW_SCALE / whole)))
        if times < 1 + 1e-6:
            self._fit_preview()
            return "break"
        point = (x - offset_x) / scale, (y - offset_y) / scale
        canvas_w, canvas_h = self._preview_size()
        self._times = times
        self._centre = (point[0] + (canvas_w / 2 - x) / (whole * times),
                        point[1] + (canvas_h / 2 - y) / (whole * times))
        self._draw_preview()
        return "break"

    def _pan_start(self, event) -> None:
        self._drag = event.x, event.y, self._centre

    def _pan_move(self, event) -> None:
        x, y, centre = self._drag
        if centre is None or self._times == 1:
            return
        scale = self._preview_map[0]
        self._centre = centre[0] - (event.x - x) / scale, centre[1] - (event.y - y) / scale
        self._draw_preview()

    def _look_at_detection(self) -> None:
        """While enlarged, a value picked in the table is brought into view when it is not there."""
        detection = self._current_detection()
        if self._times == 1 or detection is None:
            return
        scale, offset_x, offset_y = self._preview_map
        x, y = offset_x + detection.box.cx * scale, offset_y + detection.box.cy * scale
        canvas_w, canvas_h = self._preview_size()
        if not (0 <= x <= canvas_w and 0 <= y <= canvas_h):
            self._centre = detection.box.cx, detection.box.cy

    def _toggle_image(self) -> None:
        result = self._current_result()
        if result is None:
            return
        result.selected = not result.selected
        self._refresh_image_tree()
        self.image_tree.selection_set(str(self.current_result_index))
        self._update_summary()

    def _toggle_detection(self) -> None:
        detection = self._current_detection()
        if detection is None:
            messagebox.showinfo("선택 필요", "측정값 한 행을 선택하세요.", parent=self.window)
            return
        switch_use(self._current_result(), detection)
        self._apply_group_order(detection)
        self._refresh_detection_tree()
        self._refresh_image_tree()
        self._draw_preview()
        self._update_summary()

    def _edit_detection(self) -> None:
        detection = self._current_detection()
        if detection is None:
            messagebox.showinfo("선택 필요", "수정할 측정값을 선택하세요.", parent=self.window)
            return
        choices, current = column_choices(self.results, self.template, self.current_result_index,
                                          self.current_detection_index)
        try:
            others = len(matching_unassigned(self.results, self.template, self.current_result_index,
                                             self.current_detection_index))
        except Exception:
            others = 0
        dialog = MeasurementEditDialog(
            self.window,
            title="측정값 수정",
            point_name=detection.point_name,
            value=detection.value_text,
            unit=detection.unit or "nm",
            allow_blank=True,
            columns=[label for _key, label in choices],
            column=current,
            others=others,
        )
        if dialog.result is None:
            return
        point_name, value, unit = dialog.result
        # confirming keeps the value in the column the user saw or chose — later saves do not place it again
        chosen = getattr(dialog, "column", current)
        kind, before = detection.group_key, detection.user_column
        before_all = self._places_now()
        columns_before = {key: label for key, (label, _token, _why) in before_all.items()}
        renamed = point_name != detection.point_name and current == detection.point_name
        if chosen != current or not before:        # confirmed as it is: the choice made before stays
            detection.user_column = next((key for key, label in choices if label == chosen), "")
        freed = (self._free_column(detection, chosen, columns_before)
                 if chosen not in (current, NEW_COLUMN, UNASSIGNED) else [])
        detection._column_was = detection._column_held = None      # the user has looked at this value now
        detection.point_name = point_name
        detection.value_text = value
        detection.unit = unit if value else ""
        detection.raw_text = detection.raw_text or "사용자 입력"
        detection.confidence = 1.0 if value else 0.0
        detection.source_mode = "manual_review"
        detection.review_required = not bool(value)
        detection.note = "사용자 확인/수정" if value else "사용자가 빈 값으로 유지"
        if not detection.included:
            switch_use(self._current_result(), detection)
        if chosen == current and (renamed or detection.group_key != kind):
            detection.user_column = ""             # its column went by the old name or the old kind of unit
        mark_duplicate_point_names(self._current_result())
        self._apply_group_order(detection)
        as_shown = chosen == current               # no column was given away: every image keeps its columns
        self._keep_others([detection, *freed], before_all, as_shown)
        moved = self._check_moved([detection], before_all)
        told = self._tell_column(detection, chosen, [d for d in freed if getattr(d, "_column_was", None)])
        if chosen == NEW_COLUMN:                   # it has its number only now: the others are looked at with it
            self._keep_others([detection], before_all, as_shown)
            moved += self._check_moved([detection], before_all)
        if getattr(dialog, "apply_all", False) and chosen != UNASSIGNED:
            index = self.current_result_index
            j = next((n for n, d in enumerate(self.results[index].detections) if d is detection), None)
            applied, skipped, unsure = apply_column_like(self.results, self.template, index,
                                                         [] if j is None else [j])
            self.hint_var.set(f"나머지 이미지의 같은 순서 값 {len(applied)}개에도 ‘{chosen}’ 열을 적용했습니다."
                              + (f" 그 열에 들어가지 못한 {skipped}개는 그대로 두었습니다." if skipped else "")
                              + (f" {UNSURE_PLACE.format(n=unsure)}" if unsure else ""))
            told = True
            given = [self.results[i2].detections[j2] for i2, j2, _label in applied]
            for other in given:
                other._column_held = None          # chosen by the user, with this value
            self._keep_others([detection, *freed, *given], before_all, as_shown)
            moved += self._check_moved([detection, *given], before_all)
        moved = [d for d in moved if getattr(d, "_column_was", None) and all(d is not f for f in freed)]
        if moved:
            said = self.hint_var.get() + " " if told else ""
            self.hint_var.set(f"{said}다른 값 {len(moved)}개도 Excel 열이 바뀌어 ‘확인 필요’로 두었습니다.")
        self._refresh_detection_tree()
        if value and not told and not moved and self._status(self.current_detection_index) != "정상":
            column = self._states.get((self.current_result_index, self.current_detection_index), (UNASSIGNED,))[0]
            self.hint_var.set("값은 적용했지만 Excel 열이 없어 ‘확인 필요’입니다. [값 수정]에서 ‘Excel 열’을 골라 주세요."
                              if column == UNASSIGNED else
                              f"값은 적용했지만 새로 정해진 Excel 열(‘{column}’)은 ‘확인 필요’입니다. "
                              "맞으면 [값 수정] → [적용]을 한 번 더 눌러 주세요.")
        self._refresh_image_tree()
        self._draw_preview()
        self._update_summary()

    def _keep_others(self, touched, before: dict, everywhere: bool) -> None:
        """Work room #336, Dot #338: applying one value moves no other value.  Every change places the values afresh, so
        a value the user did not touch can lose its column or slide into another one: it is kept in the column it was
        shown in.  In the other images only when no column was given away (everywhere) — else they follow Dot #291.
        A column kept so is the program's (_column_held), not a check by the user."""
        rest = [d for r in self.results if everywhere or r is self._current_result() for d in r.detections
                if all(d is not x for x in touched) and before[id(d)][0] not in ("", UNASSIGNED)
                and not self._user_chose(d)]
        first = {id(d): d.user_column for d in rest}
        while rest:                                # each value is kept once and given up once at most
            now = self._places_now()
            moved = [d for d in rest if now[id(d)][0] != before[id(d)][0]]
            if not moved:
                break
            for d in moved:
                token = before[id(d)][1]
                if d.user_column == token:         # it cannot stay there: as the export places it, and asked for
                    d.user_column = first[id(d)]
                    rest = [x for x in rest if x is not d]
                else:
                    d.user_column = d._column_held = token

    @staticmethod
    def _user_chose(detection: MeasurementDetection) -> bool:
        return bool(detection.user_column) and detection.user_column != getattr(detection, "_column_held", None)

    def _places_now(self) -> dict[int, tuple[str, str, str]]:
        """{id(value): (the Excel column it is in now, that column as a choice is kept, why a save asks for a check)}
        for every image — by the export's own rule, on copies."""
        copies = copy.deepcopy(self.results)
        columns = {c.key: c for c in assign_export_columns(copies, self.template)}
        out = {}
        for real, copied in zip(self.results, copies):
            for mine, d in zip(real.detections, copied.detections):
                if not real.selected or real.error or not d.included:
                    out[id(mine)] = "", "", ""
                    continue
                column = columns.get(d.column_key)
                why = "".join(added for added, raised in getattr(d, "_export_marks", None) or [] if raised)
                out[id(mine)] = ((column.label, user_column_token(column)) if column else (UNASSIGNED, "")) + (
                    why.removeprefix("; "),)
        return out

    def _free_column(self, detection: MeasurementDetection, chosen: str, before: dict) -> list[MeasurementDetection]:
        """The newest choice wins: another value of this image that is in that column — put there by the user or by
        the program — gives it up and asks for a check."""
        freed = []
        for other in self._current_result().detections:
            if other is not detection and other.included and (
                    before.get(id(other)) == chosen or other.user_column.rpartition("|")[2] == chosen):
                other.user_column = ""
                self._ask_column(other, chosen, f"‘{chosen}’ 열을 다른 값에 넘김 · 열 확인 필요")
                freed.append(other)
        return freed

    @staticmethod
    def _unask_column(detection: MeasurementDetection) -> None:
        undo_export_marks(detection)               # what the last save added is decided afresh, not kept under this
        if getattr(detection, "_column_was", None):
            _was, added, raised = detection._column_was
            detection.note = detection.note.replace(added, "", 1)
            if raised:
                detection.review_required = False
        detection._column_was = None

    def _ask_column(self, detection: MeasurementDetection, was: str, text: str) -> None:
        was = (getattr(detection, "_column_was", None) or (was,))[0]     # where it was before the first change
        self._unask_column(detection)
        added = ("; " if detection.note else "") + text
        detection._column_was = was, added, not detection.review_required
        detection.note += added
        detection.review_required = True

    def _check_moved(self, touched, before: dict) -> list[MeasurementDetection]:
        """After a change: no other value, in any image, sits approved in a column other than the one it was in
        (Dot #291), nor in one it did not have (#336), nor without the check a save asked for before (Dot #338).  It
        asks for a check until the user looks at it, gives it a column, or it is back."""
        now, moved = self._places_now(), []
        for other in (d for r in self.results for d in r.detections):
            (column, _token, why), (was, _token, asked) = now[id(other)], before[id(other)]
            marked = getattr(other, "_column_was", None)
            if other is touched[0]:
                continue
            if marked:
                if (self._user_chose(other) and column != UNASSIGNED) or column == marked[0]:
                    self._unask_column(other)
            elif any(other is x for x in touched) or not was or not column:
                continue
            elif column != was:
                self._ask_column(other, was, f"Excel 열이 ‘{was}’에서 바뀜 · 열 확인 필요")
                moved.append(other)
            elif asked and not why:
                self._ask_column(other, asked, asked)
        return moved

    def _tell_column(self, detection: MeasurementDetection, chosen: str, freed) -> bool:
        """After [값 수정]: a new column keeps the number it got; a choice that did not work out is said (True)."""
        if not detection.user_column:
            return False
        index = self.current_result_index
        j = next(n for n, d in enumerate(self.results[index].detections) if d is detection)
        now = excel_columns(self.results, self.template).get((index, j), "")
        if detection.user_column == NEW_COLUMN and now not in ("", UNASSIGNED):
            detection.user_column = f"{NEW_COLUMN}|{now}"
        elif now and chosen not in (now, NEW_COLUMN):
            self.hint_var.set(f"‘{chosen}’ 열에 넣지 못했습니다 (지금: {now}). [값 수정]에서 다른 열을 골라 주세요.")
            return True
        if freed:
            values = ", ".join(f"{d.value_text} {d.unit}".strip() for d in freed)
            self.hint_var.set(f"‘{chosen}’ 열을 이 값으로 바꿨습니다. 그 열에 있던 {values}은(는) 열을 다시 확인해 주세요.")
        return bool(freed)

    def _move_detection(self, direction: int) -> None:
        result = self._current_result()
        detection = self._current_detection()
        if result is None or detection is None:
            self.hint_var.set("이동할 측정값 한 행을 먼저 선택하세요.")
            return
        if not detection.included:
            self.hint_var.set("제외된 값입니다. [값 사용 전환] 후 순서를 바꿀 수 있습니다.")
            return
        if not move_detection_within_group(result, detection, direction):
            self.hint_var.set("이 그룹의 처음 또는 마지막 값입니다. 다른 그룹으로는 이동하지 않습니다.")
            return
        self.current_detection_index = result.detections.index(detection)
        self._refresh_detection_tree()
        self.detection_tree.see(str(self.current_detection_index))
        self._draw_preview()
        self._update_summary()
        self.hint_var.set("순서를 바꿨습니다. 다른 이미지·Excel에 적용하려면 [현재 순서를 기준으로 설정]")

    def _move_group(self, direction: int) -> None:
        result = self._current_result()
        detection = self._current_detection()
        if result is None or detection is None:
            return
        self.group_order = complete_group_order(self.group_order, result.detections)
        try:
            index = self.group_order.index(detection.group_key)
        except ValueError:
            return
        target = index + direction
        if not (0 <= target < len(self.group_order)):
            return
        self.group_order[index], self.group_order[target] = (
            self.group_order[target],
            self.group_order[index],
        )
        for item in self.results:
            order_result_by_groups(item, self.group_order, preserve_within_group=True)
        self.current_detection_index = result.detections.index(detection)
        self._refresh_detection_tree()
        self.detection_tree.selection_set(str(self.current_detection_index))
        self._draw_preview()
        self._update_summary()
        self.hint_var.set("그룹을 옮겼습니다. Excel에 적용하려면 [현재 순서를 기준으로 설정]")

    def _apply_group_order(
        self, selected_detection: MeasurementDetection | None = None
    ) -> None:
        for item in self.results:
            self.group_order = complete_group_order(self.group_order, item.detections)
        for item in self.results:
            order_result_by_groups(item, self.group_order, preserve_within_group=True)
        result = self._current_result()
        if result is not None and selected_detection in result.detections:
            self.current_detection_index = result.detections.index(selected_detection)

    def _renumber(self) -> None:
        result = self._current_result()
        if result is None:
            return
        for order, detection in enumerate(result.detections, 1):
            detection.order = order

    def _start_add(self) -> None:
        self._add_mode = True
        self.hint_var.set("추가할 측정값 위치의 중심을 미리보기에서 클릭하세요.")

    def _canvas_click(self, event: tk.Event) -> None:
        result = self._current_result()
        if result is None:
            return
        scale, offset_x, offset_y = self._preview_map
        image_x = (event.x - offset_x) / max(scale, 1e-9)
        image_y = (event.y - offset_y) / max(scale, 1e-9)
        if not (0 <= image_x < result.image_width and 0 <= image_y < result.image_height):
            return
        if self._add_mode:
            self._add_mode = False
            self.hint_var.set("상자를 선택하면 해당 위치가 파란색으로 표시됩니다.")
            dialog = MeasurementEditDialog(
                self.window,
                title="누락 측정값 추가",
                unit="nm",
                allow_blank=True,
            )
            if dialog.result is None:
                return
            point_name, value, unit = dialog.result
            box_w = max(40, round(result.image_width * 0.18))
            box_h = max(24, round(result.image_height * 0.08))
            box = Box(
                round(image_x - box_w / 2),
                round(image_y - box_h / 2),
                box_w,
                box_h,
            ).clipped(result.image_width, result.image_height)
            detection = MeasurementDetection(
                detection_id=f"M{len(result.detections) + 1}",
                box=box,
                image_width=result.image_width,
                image_height=result.image_height,
                order=len(result.detections) + 1,
                value_text=value,
                unit=unit if value else "",
                point_name=point_name,
                raw_text="사용자 추가",
                confidence=1.0 if value else 0.0,
                source_mode="manual_add",
                included=True,
                review_required=not bool(value),
                note="사용자가 누락 위치를 추가",
            )
            result.detections.append(detection)
            result.selected = True
            mark_duplicate_point_names(result)
            self._apply_group_order(detection)
            self._refresh_detection_tree()
            self.detection_tree.selection_set(str(self.current_detection_index))
            self._refresh_image_tree()
            self._draw_preview()
            self._update_summary()
            return

        containing = [
            (index, detection)
            for index, detection in enumerate(result.detections)
            if detection.box.x <= image_x <= detection.box.x2
            and detection.box.y <= image_y <= detection.box.y2
        ]
        if not containing:
            return
        index, _ = min(
            containing,
            key=lambda item: (item[1].box.cx - image_x) ** 2
            + (item[1].box.cy - image_y) ** 2,
        )
        self.current_detection_index = index
        self.detection_tree.selection_set(str(index))
        self.detection_tree.see(str(index))
        self._draw_preview()

    def _set_template(self) -> None:
        result = self._current_result()
        if result is None:
            return
        try:
            self.template = create_template_from_result(result, self.group_order)
            for other in self.results:
                order_result_by_template(other, self.template)
        except ValueError as exc:
            messagebox.showerror("기준 순서", str(exc), parent=self.window)
            return
        self._refresh_image_tree()
        self._show_result(self.current_result_index)
        messagebox.showinfo(
            "기준 순서 설정",
            f"{result.path.name}의 그룹 순서와 그룹 안의 값 순서를 적용했습니다.\n"
            "다른 이미지는 포인트명 또는 위치로 대응시킵니다.\n"
            "Excel 열에도 이 순서가 적용됩니다. 새 값은 해당 그룹 뒤에 추가됩니다.",
            parent=self.window,
        )
        self.hint_var.set("기준 순서를 적용했습니다. [검토 완료] 후 [기준 순서 저장]으로 다시 사용할 수 있습니다.")

    def _set_column_template(self) -> None:
        """149-1: every used reading of this image that has an Excel column gives it to the readings at the same place
        (same kind, same order) in the other images that have no column yet — never to a placed reading."""
        result = self._current_result()
        if result is None:
            return
        index = self.current_result_index
        applied, skipped, unsure = apply_column_like(self.results, self.template, index,
                                                     range(len(result.detections)))
        self._refresh_image_tree()
        self._show_result(index)
        self._update_summary()
        if not applied and not skipped and not unsure:
            text = ("다른 이미지에 같은 순서의 열 미배정 값이 없습니다.\n"
                    "열이 정해진 이미지(이미지 목록 상태가 ‘열 미배정’이 아닌 것)를 고른 뒤 누르세요.")
        else:
            images = len({i for i, _j, _l in applied})
            text = (f"{result.path.name}의 Excel 열 배정을 기준으로 다른 이미지 {images}장의 열 미배정 값 "
                    f"{len(applied)}개에 같은 순서의 열을 정했습니다."
                    + (f"\n그 열에 들어가지 못한 {skipped}개는 그대로 두었습니다 ([값 수정]에서 확인)." if skipped else "")
                    + (f"\n{UNSURE_PLACE.format(n=unsure)}" if unsure else ""))
        messagebox.showinfo("열 배정 기준 설정", text, parent=self.window)
        self.hint_var.set(text.splitlines()[0])

    def _update_summary(self) -> None:
        selected = [result for result in self.results if result.selected]
        values = [d for result in selected for d in result.detections if d.included]
        # as the Excel will say it: a value in no column waits for a check as well
        states = [state for state in self._look_ahead().values() if state[0]]
        unplaced = sum(column == UNASSIGNED for column, _status in states)
        unresolved = sum(status != "정상" for _column, status in states)
        group_text = " → ".join(
            measurement_group_label(key) for key in self.group_order
        )
        self.summary_var.set(
            f"선택 이미지 {len(selected)}장 · 사용 값 {len(values)}개 · "
            f"확인 필요 {unresolved}개" + (f" (열 미배정 {unplaced}개)" if unplaced else "")
            + f" · 그룹 {group_text or '없음'}"
        )

    def _accept(self) -> None:
        if not any(result.selected for result in self.results):
            messagebox.showerror("검토 확인", "사용할 이미지를 한 장 이상 선택하세요.", parent=self.window)
            return
        self.accepted = True
        self.window.destroy()
        if self.on_accept is not None:
            self.on_accept(self)

    def _cancel(self) -> None:
        self.accepted = False
        self.window.destroy()


class MeasurementAutomatorApp:
    def __init__(self, root: tk.Tk, *, output_dir=None, on_export=None, project_name=None, project_dir=None) -> None:
        self.project_dir = project_dir       # 분석 건 폴더: 1페이지 요약에 두 장 겹쳐 비교 캡처·EDS 한 줄을 넣을 때
        self.output_dir = output_dir
        self.project_name = project_name
        self.on_export = on_export
        self.root = root
        self.paths: list[Path] = []
        self.results: list[ImageScanResult] = []
        self.template: MeasurementTemplate | None = None
        self.events: queue.Queue[tuple[object, ...]] = queue.Queue()
        self.cancel_event = threading.Event()
        self.worker: threading.Thread | None = None

        if isinstance(root, (tk.Tk, tk.Toplevel)):
            root.title(f"디스플레이 측정값 자동 정리 v{APP_VERSION}")
            root.geometry("1040x690")
            root.minsize(820, 580)
        self._build_ui()

    def _build_ui(self) -> None:
        if self.project_name is not None:
            from suite.theme import apply, banner
            if isinstance(self.root, (tk.Tk, tk.Toplevel)):
                apply(self.root)
            banner(self.root, '측정값 자동 읽기', self.project_name)
        if self.project_name is None:
            header = ttk.Frame(self.root, padding=14)
            header.pack(fill="x")
            ttk.Label(
                header,
                text="FIB · SEM 측정값 자동 검출 → 검토 → Excel",
                font=("맑은 고딕", 16, "bold"),
            ).pack(anchor="w")
            ttk.Label(
                header,
                text="고정 ROI 없이 이미지 전체의 측정선과 수치 위치를 찾습니다. 모든 처리는 PC 내부에서 수행됩니다.",
                foreground="#555555",
            ).pack(anchor="w", pady=(4, 0))

        actions = ttk.Frame(self.root, padding=(14, 12, 14, 12))
        actions.pack(fill="x")
        self.actions = actions
        ttk.Button(actions, text="이미지 파일 추가", command=self._add_files).pack(side="left")
        ttk.Button(actions, text="폴더 추가", command=self._add_folder).pack(side="left", padx=(6, 0))
        ttk.Button(actions, text="목록 비우기", command=self._clear).pack(side="left", padx=(6, 0))
        ttk.Separator(actions, orient="vertical").pack(side="left", fill="y", padx=10)
        ttk.Button(actions, text="기준 순서 불러오기", command=self._load_template).pack(side="left")
        self.save_template_button = ttk.Button(
            actions, text="기준 순서 저장", command=self._save_template, state="disabled"
        )
        self.save_template_button.pack(side="left", padx=(6, 0))
        self.deep_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            actions,
            text="더 작은 글자 정밀 검사",
            variable=self.deep_var,
        ).pack(side="right")

        list_frame = ttk.LabelFrame(self.root, text="검사 대상 이미지", padding=8)
        list_frame.pack(fill="both", expand=True, padx=14)
        columns = ("sample", "seq", "file", "path")
        self.path_tree = ttk.Treeview(list_frame, columns=columns, show="headings")
        for column, heading, width in [
            ("sample", "시료", 100),
            ("seq", "이미지 순번", 90),
            ("file", "파일명", 230),
            ("path", "경로", 430),
        ]:
            self.path_tree.heading(column, text=heading)
            self.path_tree.column(column, width=width, stretch=column in {"file", "path"})
        scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.path_tree.yview)
        self.path_tree.configure(yscrollcommand=scroll.set)
        self.path_tree.tag_configure("review", background="#fff4dc")
        self.path_tree.tag_configure("failed", background="#fdecea")
        self.source_preview = None
        if self.project_name is not None:
            from suite.preview import Preview
            self.source_preview = Preview(list_frame, histogram=False)
            self.source_preview.panel.pack(side="right", fill="both", padx=(8, 0))
            self.path_tree.bind("<<TreeviewSelect>>", self._preview_selection)
            self.path_tree.column("file", width=160)
            self.path_tree.column("path", width=190)
        self.path_tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        progress_frame = ttk.Frame(self.root, padding=(14, 10))
        progress_frame.pack(side="bottom", before=list_frame, fill="x")
        self.status_var = tk.StringVar(value="이미지를 추가한 뒤 '전체 검사'를 누르세요.")
        ttk.Label(progress_frame, textvariable=self.status_var).pack(anchor="w")
        self.progress = ttk.Progressbar(progress_frame, mode="determinate")
        self.progress.pack(fill="x", pady=(5, 0))

        bottom = ttk.Frame(self.root, padding=(14, 0, 14, 14))
        bottom.pack(side="bottom", before=list_frame, fill="x")
        self._build_excel_settings(list_frame)
        self.detailed_excel_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(bottom, text="상세 Excel", variable=self.detailed_excel_var).pack(side="left", padx=(0, 8))
        self.scan_button = ttk.Button(bottom, text="전체 검사", style="Primary.TButton" if self.project_name is not None else "TButton", command=self._start_scan)
        self.scan_button.pack(side="left")
        self.cancel_button = ttk.Button(bottom, text="검사 취소", command=self._cancel_scan, state="disabled")
        self.cancel_button.pack(side="left", padx=(6, 0))
        self.review_button = ttk.Button(bottom, text="후보·값 검토", command=self._review, state="disabled")
        self.review_button.pack(side="right")
        self.export_button = ttk.Button(bottom, text="Excel 저장", command=self._export, state="disabled")
        self.export_button.pack(side="right", padx=(0, 6))
        # 도구 재편 단계 3: the normal/defect comparison of the tagged images (its own screen)
        self.compare_button = ttk.Button(bottom, text="정상·불량 비교", command=self._open_compare, state="disabled")
        self.compare_button.pack(side="right", padx=(0, 6))
        self.compare_view = None

    # Same cell sizes as the image→Excel tool's "Excel 저장 설정".
    SIZE_PRESETS = {
        "기본 (17 × 80)": (17.0, 80.0),
        "작게 (12 × 60)": (12.0, 60.0),
        "중간 (20 × 100)": (20.0, 100.0),
        "크게 (25 × 130)": (25.0, 130.0),
        "사용자 설정": None,
    }

    def _settings_file(self):
        try:
            from suite.core import user_dir
            return user_dir() / "ocr_excel.json"
        except Exception:
            return None

    def _build_excel_settings(self, list_frame) -> None:
        saved = {}
        path = self._settings_file()
        try:
            saved = json.loads(path.read_text("utf-8")) if path else {}
        except (OSError, ValueError):
            saved = {}
        self.excel_image_var = tk.BooleanVar(value=bool(saved.get("image", True)))
        self.excel_width_var = tk.StringVar(value=f"{saved.get('width', 17.0):g}")
        self.excel_height_var = tk.StringVar(value=f"{saved.get('height', 80.0):g}")
        self.excel_preset_var = tk.StringVar()
        frame = ttk.LabelFrame(self.root, text="Excel 저장 설정", padding=(10, 6))
        frame.pack(side="bottom", before=list_frame, fill="x", padx=14, pady=(8, 6))
        ttk.Checkbutton(frame, text="첫 열에 측정한 이미지 넣기 (옆 열에 측정 위치별 값)",
                        variable=self.excel_image_var, command=self._excel_settings_changed).pack(side="left")
        ttk.Label(frame, text="크기 프리셋").pack(side="left", padx=(16, 4))
        preset = ttk.Combobox(frame, textvariable=self.excel_preset_var, values=list(self.SIZE_PRESETS),
                              state="readonly", width=16)
        preset.pack(side="left")
        preset.bind("<<ComboboxSelected>>", self._apply_excel_preset)
        ttk.Label(frame, text="열 너비").pack(side="left", padx=(12, 4))
        ttk.Entry(frame, textvariable=self.excel_width_var, width=6).pack(side="left")
        ttk.Label(frame, text="행 높이").pack(side="left", padx=(10, 4))
        ttk.Entry(frame, textvariable=self.excel_height_var, width=6).pack(side="left")
        ttk.Label(frame, text="(기본값 17 / 80)", foreground="#666666").pack(side="left", padx=(6, 0))
        for var in (self.excel_width_var, self.excel_height_var):
            var.trace_add("write", lambda *_: self._excel_settings_changed())
        self._excel_settings_changed(save=False)

    def _apply_excel_preset(self, _event=None) -> None:
        values = self.SIZE_PRESETS.get(self.excel_preset_var.get())
        if values:
            self.excel_width_var.set(f"{values[0]:g}")
            self.excel_height_var.set(f"{values[1]:g}")

    def _excel_settings_changed(self, save: bool = True) -> None:
        try:
            size = (float(self.excel_width_var.get()), float(self.excel_height_var.get()))
        except ValueError:
            self.excel_preset_var.set("사용자 설정")
            return
        self.excel_preset_var.set(next((k for k, v in self.SIZE_PRESETS.items() if v == size), "사용자 설정"))
        path = self._settings_file() if save else None
        if path:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"image": self.excel_image_var.get(), "width": size[0], "height": size[1]}),
                                "utf-8")
            except OSError:
                pass

    def excel_image_cell(self) -> tuple[float, float] | None:
        """(열 너비, 행 높이) when images go in the first column; ValueError for a bad size."""
        if not self.excel_image_var.get():
            return None
        try:
            width, height = float(self.excel_width_var.get()), float(self.excel_height_var.get())
        except ValueError as exc:
            raise ValueError("이미지 셀 크기(열 너비·행 높이)는 숫자로 입력해 주세요.") from exc
        if not (math.isfinite(width) and math.isfinite(height)) or not 0.1 <= width <= 255 or not 1 <= height <= 409:
            raise ValueError("열 너비는 0.1~255, 행 높이는 1~409 사이로 입력해 주세요.")
        return width, height

    def _add_paths(self, paths: list[Path]) -> None:
        known = {os.path.normcase(str(settled(path))) for path in self.paths}
        for path in paths:
            resolved = settled(path)
            key = os.path.normcase(str(resolved))
            if resolved.suffix.lower() in SUPPORTED_SUFFIXES and key not in known:
                self.paths.append(resolved)
                known.add(key)
        self._refresh_paths()

    def _add_files(self) -> None:
        selected = filedialog.askopenfilenames(
            parent=self.root,
            title="분석 이미지 선택",
            filetypes=[("지원 이미지", "*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.gif *.webp"), ("모든 파일", "*.*")],
        )
        self._add_paths([Path(path) for path in selected])

    def _add_folder(self) -> None:
        selected = filedialog.askdirectory(parent=self.root, title="이미지 폴더 선택")
        if not selected:
            return
        folder = Path(selected)
        paths = [path for path in folder.rglob("*") if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES]
        self._add_paths(paths)

    def _refresh_paths(self) -> None:
        identities = infer_identities(self.paths)
        self.paths = [identity.path for identity in identities]
        for item in self.path_tree.get_children():
            self.path_tree.delete(item)
        for index, identity in enumerate(identities):
            sample = identity.sample_id + ("*" if identity.inferred else "")
            self.path_tree.insert(
                "", "end", iid=str(index), values=(sample, identity.image_index, identity.path.name, str(identity.path.parent))
            )
        self.status_var.set(f"검사 대상 {len(self.paths)}장" if self.paths else "이미지를 추가하세요.")

        self._preview_selection()

    def _preview_selection(self, event=None) -> None:
        if self.source_preview is not None:
            selected = self.path_tree.selection()
            index = int(selected[0]) if selected else 0
            self.source_preview.show(self.paths[index] if index < len(self.paths) else None)

    def _clear(self) -> None:
        if self.worker and self.worker.is_alive():
            return
        self.paths.clear()
        self.results.clear()
        self._refresh_paths()
        self.review_button.configure(state="disabled")
        self.export_button.configure(state="disabled")

    def _start_scan(self) -> None:
        if not self.paths:
            messagebox.showinfo("검사 대상", "이미지 파일이나 폴더를 먼저 추가하세요.", parent=self.root)
            return
        if self.worker and self.worker.is_alive():
            return
        warnings = identity_warnings(infer_identities(self.paths))
        if warnings and not messagebox.askyesno(
            "파일명 확인",
            "OCR 전에 파일명을 확인하세요. 잘못된 이미지가 다른 시료·순번 행에 들어갈 수 있습니다.\n\n"
            + "\n".join("· " + text for text in warnings)
            + "\n\n이대로 검사를 계속할까요?",
            parent=self.root,
        ):
            self.status_var.set("파일명 확인 후 다시 검사하세요.")
            return
        self.cancel_event.clear()
        self.progress.configure(maximum=len(self.paths), value=0)
        self.scan_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.review_button.configure(state="disabled")
        self.export_button.configure(state="disabled")
        # Tk variables must be read on the UI thread, before the worker starts.
        deep_verify = bool(self.deep_var.get())

        def progress(index: int, total: int, path: Path) -> None:
            self.events.put(("progress", index, total, path.name))

        def run() -> None:
            try:
                results = scan_images(
                    self.paths,
                    deep_verify=deep_verify,
                    progress=progress,
                    cancelled=self.cancel_event.is_set,
                )
                self.events.put(("done", results))
            except Exception as exc:
                self.events.put(("error", str(exc)))

        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()
        self.root.after(100, self._poll_events)

    def _poll_events(self) -> None:
        active = True
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            kind = event[0]
            if kind == "progress":
                _, index, total, name = event
                self.progress.configure(value=index)
                self.status_var.set(f"{index}/{total} 검사 중: {name}")
            elif kind == "done":
                self.results = event[1]  # type: ignore[assignment]
                if self.template is not None:
                    for result in self.results:
                        order_result_by_template(result, self.template)
                try:
                    restored = image_tags.restore_tags(self.output_dir, self.results)
                except Exception:
                    restored = 0
                failed = sum(bool(result.error) for result in self.results)
                candidates = sum(result.selected for result in self.results)
                values = sum(len(result.detections) for result in self.results)
                review = self._mark_review_rows()
                self.status_var.set(
                    f"검사 완료 · 후보 이미지 {candidates}장 · 위치 {values}개 · 실패 {failed}장"
                    + (f" · 확인 필요 {review}장(노란 줄)" if review else "")
                    + (f" · 지난번 정상/불량 태그 {restored}장 복원" if restored else "")
                )
                self.scan_button.configure(state="normal")
                self.cancel_button.configure(state="disabled")
                self.review_button.configure(state="normal")
                self.export_button.configure(state="normal")
                self.compare_button.configure(state="normal")
                active = False
            elif kind == "error":
                messagebox.showerror("검사 실패", str(event[1]), parent=self.root)
                self.status_var.set("검사가 중단되었습니다.")
                self.scan_button.configure(state="normal")
                self.cancel_button.configure(state="disabled")
                active = False
        # A terminal event can arrive just after the last empty-queue check.
        if active and self.worker is not None:
            self.root.after(100, self._poll_events)

    def _mark_review_rows(self) -> int:
        """Colour list rows whose reading needs a look; returns how many need review."""
        by_path = {os.path.normcase(str(result.path)): result for result in self.results}
        review = 0
        for iid in self.path_tree.get_children():
            index = int(iid)
            if index >= len(self.paths):
                continue
            result = by_path.get(os.path.normcase(str(self.paths[index])))
            tag = ()
            if result is not None and result.error:
                tag = ("failed",)
                review += 1
            elif result is not None and result.status == "확인 필요":
                tag = ("review",)
                review += 1
            self.path_tree.item(iid, tags=tag)
        return review

    def _cancel_scan(self) -> None:
        self.cancel_event.set()
        self.status_var.set("현재 이미지 처리가 끝나면 취소됩니다…")

    def _review(self) -> None:
        if not self.results:
            return
        if not isinstance(self.root,(tk.Tk,tk.Toplevel)):
            self.review_page=ReviewDialog(self.root,self.results,self.template,on_accept=self._apply_review)
            return
        dialog=ReviewDialog(self.root,self.results,self.template)
        self._apply_review(dialog)

    def _apply_review(self,dialog):
        if not dialog.accepted:
            return
        self.results = dialog.results
        self.template = dialog.template
        if self.template:
            self.save_template_button.configure(state="normal")
        unresolved = waiting_for_check(self.results, self.template)
        unplaced = sum(unassigned_counts(self.results, self.template).values())
        saved = ""
        try:
            image_tags.save_tags(self.output_dir, self.results)   # 다시 열면 복원 (분석 건의 측정값 자동 읽기 폴더)
        except OSError as exc:
            saved = f" · 태그 저장 실패({exc})"
        self.status_var.set(f"검토 반영 완료 · 남은 확인 필요 {unresolved}개"
                            + (f" · 열 미배정 {unplaced}개" if unplaced else "")
                            + f" · {image_tags.summary(self.results)}" + saved
                            + (" · [정상·불량 비교]에서 비교표를 볼 수 있습니다"
                               if any(r.selected and r.tag == image_tags.NORMAL for r in self.results)
                               and any(r.selected and r.tag == image_tags.DEFECT for r in self.results) else ""))

    def _open_compare(self) -> None:
        """정상·불량 비교 화면 — 태그가 없으면 표시하는 법 한 줄만."""
        from compare_view import ComparisonView
        if not self.results:
            return
        if isinstance(self.root, (tk.Tk, tk.Toplevel)):
            window = tk.Toplevel(self.root)
            window.title("정상·불량 비교")
            window.geometry("1000x820")
            self.compare_view = ComparisonView(window, self.results, self.template, on_close=window.destroy,
                                               criteria_file=default_criteria_file(), on_summary=self._save_summary)
        else:
            from suite.panels import detail_page
            page = detail_page(self.root, "정상·불량 비교")
            self.compare_view = ComparisonView(page, self.results, self.template, on_close=page.destroy,
                                               criteria_file=default_criteria_file(), on_summary=self._save_summary)

    EXAMPLE = Path(__file__).resolve().parent / "examples" / "정상불량_비교표_예제.json"

    def load_example(self) -> Path:
        """예제(합성, 회사 자료 아님): 같은 패널의 정상부·불량부 4쌍 · 항목 3개 — 읽은 뒤의 결과처럼 열고 [정상]/[불량]과
        패널 번호까지 붙여 바로 비교표를 볼 수 있게 한다. 그림은 임시 폴더에 만든다(분석 건에는 등록하지 않음)."""
        import tempfile
        from PIL import Image
        from measurement_ocr_v2 import Box, ImageScanResult, MeasurementDetection, file_sha256
        data = json.loads(self.EXAMPLE.read_text("utf-8"))
        folder = Path(tempfile.mkdtemp(prefix="측정값_예제_"))
        results = []
        for n, entry in enumerate(data["images"], 1):
            path = folder / entry["file"]
            Image.new("RGB", (1000, 800), (110, 110, 110)).save(path)
            detections = [MeasurementDetection(f"{path.stem}-{k}", Box(120 + 260 * (k - 1), 390, 80, 20), 1000, 800,
                                               order=k, value_text=f"{value:g}", unit=data.get("unit", "nm"),
                                               confidence=.99)
                          for k, value in enumerate(entry["values"], 1)]
            results.append(ImageScanResult(path, path.stem, n, 1000, 800, detections=detections,
                                           source_sha256=file_sha256(path)))
        self.events.put(("done", results))
        self._poll_events()
        for result, entry in zip(self.results, data["images"]):
            result.tag, result.panel = entry.get("tag", ""), entry.get("panel", "")
        self.status_var.set(f"예제 · {self.EXAMPLE.name} · 이미지 {len(self.results)}장 (정상·불량 표시됨) — "
                            "[정상·불량 비교]로 비교표를 보세요")
        return self.EXAMPLE

    def _save_summary(self, view) -> None:
        """[1페이지 요약]: A4 한 장 HTML을 결과 폴더에 저장하고 연다 (허브 결과 목록에도 등록)."""
        import datetime
        import one_page
        capture, eds = None, ""
        if self.project_dir:
            try:
                from suite import case_results
                from suite.core import Project
                capture, eds = case_results.one_page_extras(Project(self.project_dir))
            except Exception:
                capture, eds = None, ""
        now = datetime.datetime.now()
        try:
            text = one_page.build(view.summary_data(), title=self.project_name or "정상·불량 비교",
                                  date=now.strftime("%Y-%m-%d %H:%M"), capture=capture, eds=eds)
            if self.output_dir:
                folder = Path(self.output_dir)
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / f"1페이지요약_{now:%Y%m%d_%H%M%S}.html"
                k = 2
                while path.exists():
                    path = folder / f"1페이지요약_{now:%Y%m%d_%H%M%S}_{k}.html"
                    k += 1
            else:
                chosen = filedialog.asksaveasfilename(parent=self.root, title="1페이지 요약 저장",
                                                      defaultextension=".html", filetypes=[("HTML", "*.html")],
                                                      initialfile=f"1페이지요약_{now:%Y%m%d_%H%M%S}.html")
                if not chosen:
                    return
                path = Path(chosen)
            path.write_text(text, "utf-8")
        except Exception as exc:
            messagebox.showerror("1페이지 요약 저장 실패", str(exc), parent=self.root)
            return
        if self.on_export:
            self.on_export(path)
        self.status_var.set(f"1페이지 요약 저장 · {path}")
        open_path(path)

    def _load_template(self) -> None:
        selected = filedialog.askopenfilename(
            parent=self.root,
            title="기준 순서 템플릿 불러오기",
            filetypes=[("JSON 템플릿", "*.json")],
        )
        if not selected:
            return
        try:
            self.template = load_template(selected)
            for result in self.results:
                order_result_by_template(result, self.template)
        except Exception as exc:
            messagebox.showerror("템플릿 오류", str(exc), parent=self.root)
            return
        self.save_template_button.configure(state="normal")
        self.status_var.set(f"기준 순서 불러옴: {Path(selected).name}")

    def _save_template(self) -> None:
        if self.template is None:
            return
        selected = filedialog.asksaveasfilename(
            parent=self.root,
            title="기준 순서 템플릿 저장",
            defaultextension=".json",
            filetypes=[("JSON 템플릿", "*.json")],
            initialfile="measurement_order_template.json",
        )
        if not selected:
            return
        try:
            save_template(self.template, selected)
        except Exception as exc:
            messagebox.showerror("저장 실패", str(exc), parent=self.root)
            return
        self.status_var.set(f"기준 순서 저장 완료: {Path(selected).name}")

    def _export(self) -> None:
        if not self.results:
            return
        try:
            image_cell = self.excel_image_cell()
        except ValueError as exc:
            messagebox.showerror("Excel 저장 설정", str(exc), parent=self.root)
            return
        unresolved = waiting_for_check(self.results, self.template)
        unplaced = sum(unassigned_counts(self.results, self.template).values())
        if unresolved or unplaced:
            proceed = messagebox.askyesno(
                "확인 필요 값 존재",
                (f"아직 확인 필요 값이 {unresolved}개 있습니다.\n" if unresolved else "")
                + (f"어느 열인지 정하지 못한 값(열 미배정 {unplaced}개)은 값 칸에 쓰지 않고 "
                   "‘열 미배정 값’ 열과 ‘열 배정 검토’ 시트에 따로 남깁니다.\n" if unplaced else "")
                + "Excel에는 빈 셀 또는 노란색 셀로 표시됩니다. 그대로 저장할까요?\n"
                "(아니요: 검토 화면에서 [수정] → ‘Excel 열’을 고를 수 있습니다)",
                parent=self.root,
            )
            if not proceed:
                self._review()
                return
        selected = filedialog.asksaveasfilename(
            parent=self.root,
            title="측정값 Excel 저장",
            defaultextension=".xlsx",
            filetypes=[("Excel 통합문서", "*.xlsx")],
            initialfile="display_measurement_results.xlsx",
            initialdir=self.output_dir,
        )
        if not selected:
            return
        try:
            summary = export_excel(
                self.results,
                selected,
                template=self.template,
                overwrite=True,
                compact=not self.detailed_excel_var.get(),
                image_cell=image_cell,
                criteria=CriteriaStore(default_criteria_file()),   # 비교표 화면에서 넣은 이 PC의 기준 그대로
            )
        except Exception as exc:
            messagebox.showerror("Excel 저장 실패", str(exc), parent=self.root)
            return
        if self.on_export:
            self.on_export(summary.output_path)
            if summary.comparison_record:
                self.on_export(summary.comparison_record)       # 허브 결과 목록에서 열 수 있게
        self.status_var.set(
            f"Excel 저장 완료 · 이미지 {summary.selected_images}장 · 측정값 {summary.measurement_count}개"
            + (" · 정상·불량 비교표 포함" if summary.comparison_record else "")
        )
        table = (f"\n\n‘정상·불량 비교표’ 시트(막대그래프 포함)를 함께 넣고, 비교 기록을 남겼습니다.\n"
                 f"{summary.comparison_record}" if summary.comparison_record else "")
        if messagebox.askyesno(
            "저장 완료",
            f"Excel 파일을 저장했습니다.\n\n{summary.output_path}{table}\n\n지금 폴더를 열까요?",
            parent=self.root,
        ):
            open_path(summary.output_path.parent)


def runtime_smoke_test() -> bool:
    """Exercise local OCR, custom order, reference round-trip and Excel export."""

    import cv2
    import numpy as np

    image = np.full((120, 420, 3), 70, dtype=np.uint8)
    cv2.putText(
        image,
        "2.35 um",
        (35, 75),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.6,
        (20, 255, 20),
        3,
        cv2.LINE_AA,
    )
    engine = RapidOCREngine()
    attempts = engine.recognize_region(
        image, Box(0, 0, image.shape[1], image.shape[0]), "internal_horizontal"
    )
    if not any(
        (attempt.value_text, attempt.unit) == ("2.35", "µm")
        for attempt in attempts
    ):
        return False
    import tempfile
    from PIL import ImageDraw, ImageFont
    from measurement_ocr_v2 import ImageIdentity, scan_image, verify_xlsx

    image = Image.new("RGB", (640, 400), (150, 150, 150))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=24)
    draw.text((0, 40), "15.2 deg", font=font, fill=(245, 245, 245))
    text = "28.4 deg"
    width = draw.textbbox((0, 0), text, font=font)[2]
    draw.text((640 - width, 130), text, font=font, fill=(30, 240, 240))
    draw.text((245, 265), "167.5 nm", font=ImageFont.load_default(size=16), fill=(178, 178, 178))
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "self_test.png"
        image.save(path)
        result = scan_image(ImageIdentity(path, "self-test", 1), engine)
        values = {(d.value_text, d.unit) for d in result.included_detections}
        if result.error or values != {("15.2", "°"), ("28.4", "°"), ("167.5", "nm")}:
            return False
        order_result_by_groups(result, ["angle", "length"])
        angle = next(d for d in result.detections if d.value_text == "28.4")
        if not move_detection_within_group(result, angle, -1):
            return False
        template = create_template_from_result(result, ["angle", "length"])
        template_path = Path(directory) / "order.json"
        save_template(template, template_path)
        template = load_template(template_path)
        restored = copy.deepcopy(result)
        order_result_by_groups(restored, ["length", "angle"])
        order_result_by_template(restored, template)
        if [d.value_text for d in restored.included_detections] != ["28.4", "15.2", "167.5"]:
            return False
        from measurement_ocr_v2 import assign_export_columns
        columns = assign_export_columns([restored], template)
        if [d.column_key for d in restored.included_detections] != [c.key for c in columns]:
            return False
        output = Path(directory) / "self_test.xlsx"
        export_excel([restored], output, template=template)
        verify_xlsx(output)
    return True


def main() -> int:
    if "--smoke-test" in sys.argv:
        return 0 if runtime_smoke_test() else 1

    root = tk.Tk()
    try:
        style = ttk.Style(root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
    except tk.TclError:
        pass
    suite_dir = Path(__file__).resolve().parents[2]
    if (suite_dir / "suite" / "theme.py").is_file():
        sys.path.insert(0, str(suite_dir))
        MeasurementAutomatorApp(root, project_name="단독 실행")
    else:
        MeasurementAutomatorApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
