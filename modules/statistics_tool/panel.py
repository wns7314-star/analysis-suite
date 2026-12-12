"""In-process Tk panel for a case's measurement tables."""

import io
import json
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog
from PIL import Image, ImageTk
from suite import theme
from data_input import read_table, json_records, sheets, role, heading_unit
from data_stats import (
    analyze,
    fmt,
    MODES,
    suggest,
    DIST,
    GROUP,
    PAIR,
    CORR,
    MATRIX,
    CROSS,
    TIME,
    MAP,
    STAGES,
)
from data_charts import choices, render, WHY
from data_report import stage_text, export, report_rows, stage_bars
from data_verdict import verdict, CLEAR, CALM, HOLD

NONE = "(없음)"
BUNDLE_MET = "현재 건 · 전체 직접 측정 기록"
BUNDLE_CMP = "현재 건 · 전체 정량 비교 기록"
AUTO = "자동 추천"
QUESTIONS = [
    (AUTO, None, "열 이름을 보고 알맞은 분석을 자동으로 고릅니다. 잘 모르겠으면 이대로 두세요."),
    ("정상·불량 비교", PAIR, "정상부와 불량부 값이 다른지 봅니다. 필요한 열: 측정값 + 정상/불량 구분 + 패널(시료) 번호."),
    ("조건별 비교", GROUP, "설비·조건·Lot끼리 값이 다른지 봅니다. 필요한 열: 측정값 + 조건(그룹) 열."),
    ("시간에 따른 변화", TIME, "측정 순서·날짜에 따라 값이 변하거나 관리한계를 벗어나는지 봅니다. 필요한 열: 측정값 + 순서/날짜 열."),
    ("값 분포·규격 확인", DIST, "값이 어떻게 퍼져 있고 규격을 벗어난 값이 있는지 봅니다. 필요한 열: 측정값 (규격 하한·상한 입력)."),
    ("두 값의 관계", CORR, "한 값이 커질 때 다른 값도 같이 변하는지 봅니다. 필요한 열: 측정값 두 개."),
]
EXAMPLES = Path(__file__).resolve().parent / "examples"
EXAMPLE_PREFIX = "예제 · "
# The five DIDOV stages, shown as plain Korean sub-tabs of '세부 근거'.
STAGE_NAMES = {"Define": "1 분석 대상", "Identify": "2 제외·변환", "Design": "3 차트·방법",
               "Optimize": "4 값 표", "Verify": "5 검증"}
LEVEL_COLORS = {CLEAR: (theme.RED_INK, theme.RED_SOFT), CALM: (theme.GREEN_INK, theme.GREEN_SOFT), HOLD: (theme.YELLOW_INK, theme.YELLOW_SOFT)}


class App:
    def __init__(self, parent, project, tool):
        self.parent, self.project = parent, project
        self.table = self.result = self.png = None
        self.files = {}
        self.roles = {}
        self.filters = {}
        self.options = {}
        self.var = {}
        self.frames = []
        self.tasks = queue.Queue()
        self.generation = 0
        self.busy = False
        self.closed = False
        self.guard = True
        self.stop_event = None
        self.body = ttk.Frame(parent, padding=5)
        self.body.pack(fill="both", expand=True)
        theme.banner(self.body, "측정 데이터 분석", project.name)
        top = ttk.Frame(self.body)
        top.pack(fill="x", pady=3)
        self.source = ttk.Combobox(top, state="readonly", width=32)
        self.source.pack(side="left", fill="x", expand=True)
        self.source.bind("<<ComboboxSelected>>", self.source_change)
        ttk.Button(top, text="파일 추가", command=self.add).pack(side="left")
        self.runbutton = ttk.Button(top, text="분석 요청", command=self.run, style="Primary.TButton")
        self.runbutton.pack(side="left")
        ttk.Button(top, text="취소", command=self.cancel).pack(side="left")
        self.savebutton = ttk.Button(top, text="결과 저장", command=self.save, state="disabled")
        self.savebutton.pack(side="left")
        self.status = tk.StringVar(parent, value="CSV/XLSX 또는 현재 분석 건의 기록을 선택하세요.")
        ttk.Label(self.body, textvariable=self.status, wraplength=870).pack(side="bottom", fill="x")
        self.tabs = ttk.Notebook(self.body)
        self.tabs.pack(fill="both", expand=True)
        setup = ttk.Frame(self.tabs)
        self.tabs.add(setup, text="설정")
        canvas = tk.Canvas(setup, highlightthickness=0, background=theme.PAPER)
        sb = ttk.Scrollbar(setup, orient="vertical", command=canvas.yview)
        sb.pack(side="right", fill="y")
        canvas.pack(fill="both", expand=True, side="left")
        canvas.configure(yscrollcommand=sb.set)
        inner = ttk.Frame(canvas, padding=6)
        win = canvas.create_window(0, 0, window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=e.width))
        self.setup_inner = inner
        self._build_howto(inner)
        self.simple = ttk.LabelFrame(inner, text="② 무엇을 볼지 고르기", padding=(10, 8))
        self.simple.pack(fill="x", pady=(0, 6))
        # Detailed DIDOV settings stay available but are folded away by default.
        self.advanced = ttk.Frame(inner)
        inner = self.advanced
        self.sheetbox = tk.Listbox(inner, selectmode="extended", exportselection=False, height=3)
        ttk.Label(
            inner, text="시트 선택 · Ctrl로 여러 시트를 선택하면 동일한 관측 단위로 병합합니다."
        ).pack(anchor="w")
        self.sheetbox.pack(fill="x")
        self.sheetbox.bind("<<ListboxSelect>>", lambda e: self.invalidate_input())
        line = ttk.Frame(inner)
        line.pack(fill="x", pady=3)
        for key, title, default in [
            ("header", "헤더 행 (0 자동)", "0"),
            ("depth", "헤더 줄", "1"),
            ("start", "첫 데이터 행 (0 자동)", "0"),
            ("end", "마지막 (0 끝)", "0"),
        ]:
            ttk.Label(line, text=title).pack(side="left")
            v = tk.StringVar(inner, value=default)
            self.var[key] = v
            ttk.Entry(line, textvariable=v, width=4).pack(side="left", padx=2)
            v.trace_add("write", lambda *_: self.invalidate_input())
        ttk.Label(line, text="소수점").pack(side="left", padx=(8, 0))
        self.var["decimal"] = tk.StringVar(inner, value="자동")
        decimal = ttk.Combobox(line, textvariable=self.var["decimal"], values=("자동", ".", ","), width=4, state="readonly")
        decimal.pack(side="left", padx=2)
        self.var["decimal"].trace_add("write", lambda *_: self.invalidate_input())
        ttk.Button(line, text="구조 읽기", command=self.load).pack(side="right")
        self.cols = ttk.Treeview(
            inner,
            columns=("name", "role", "reason", "examples", "filter"),
            show="headings",
            height=5,
            selectmode="browse",
        )
        for k, title, width in [
            ("name", "열", 125),
            ("role", "역할", 66),
            ("reason", "추천 근거", 155),
            ("examples", "앞 3개 관측값", 170),
            ("filter", "적용 필터", 85),
        ]:
            self.cols.heading(k, text=title)
            self.cols.column(k, width=width, minwidth=48)
        self.cols.pack(fill="x")
        self.cols.bind("<<TreeviewSelect>>", self.column_selected)
        line = ttk.Frame(inner)
        line.pack(fill="x", pady=2)
        ttk.Label(line, text="선택 열 역할").pack(side="left")
        from data_input import ROLES

        self.rolebox = ttk.Combobox(line, values=ROLES, width=9, state="readonly")
        self.rolebox.pack(side="left")
        self.rolebox.bind("<<ComboboxSelected>>", self.set_role)
        ttk.Label(line, text="  포함할 값").pack(side="left")
        self.filterbox = ttk.Combobox(line, width=18)
        self.filterbox.pack(side="left")
        ttk.Button(line, text="필터 적용", command=self.apply_filter).pack(side="left")
        ttk.Button(line, text="필터 해제", command=lambda: self.apply_filter(clear=True)).pack(
            side="left"
        )
        grid = ttk.Frame(inner)
        grid.pack(fill="x", pady=4)
        for j in (1, 3):
            grid.columnconfigure(j, weight=1)
        fields = [
            ("mode", "분석 질문 유형", MODES),
            ("x", "조건 X / 시간 / 가로 좌표", []),
            ("id", "독립 시료 / 대응 키", []),
            ("lot", "상위 Lot 키", []),
            ("unitcol", "측정 단위 열", []),
            ("unit", "기본 단위 · 규격 입력 단위", None),
            ("reference", "기준 그룹 (선택)", None),
            ("ycoord", "세로 좌표 열", []),
            ("correlation", "상관 방식", ["Pearson", "Spearman"]),
            ("goal", "최적화 목표", ["기술 요약", "작게", "크게", "목표 근접"]),
            ("LSL", "규격 하한 LSL", None),
            ("USL", "규격 상한 USL", None),
            ("Target", "목표 Target", None),
            ("question", "분석 질문 / 보고서 제목", None),
            ("vmin", "맵 공통 색상 최소", None),
            ("vmax", "맵 공통 색상 최대", None),
            ("grouptest", "3그룹 이상 검정", ["자동", "일원 ANOVA", "Welch ANOVA", "Kruskal–Wallis"]),
            ("delta", "실무 임계값 Δ (± 단위, 비우면 제안값)", None),
        ]
        for i, (k, title, values) in enumerate(fields):
            rr = i // 2
            cc = i % 2 * 2
            ttk.Label(grid, text=title).grid(row=rr, column=cc, sticky="w", padx=2)
            v = tk.StringVar(inner, value=(values[0] if values else NONE if values == [] else ""))
            self.var[k] = v
            wid = (
                ttk.Entry(grid, textvariable=v)
                if values is None
                else ttk.Combobox(grid, textvariable=v, values=values, state="readonly", width=14)
            )
            wid.grid(row=rr, column=cc + 1, sticky="ew", padx=3, pady=1)
            if values == []:
                self.options[k] = wid
            v.trace_add("write", lambda *_: self.invalidate_result())
        ttk.Button(grid, text="질문으로 설정 추천", command=self.recommend).grid(
            row=8, column=3, sticky="e"
        )
        ttk.Label(
            inner, text="측정값 Y · 상관 행렬 또는 동일 항목의 가로 반복 열은 Ctrl로 다중 선택"
        ).pack(anchor="w")
        self.ybox = tk.Listbox(inner, height=4, selectmode="extended", exportselection=False)
        self.ybox.pack(fill="x")
        self.ybox.bind("<<ListboxSelect>>", lambda e: self.invalidate_result())
        checks = ttk.Frame(inner)
        checks.pack(fill="x")
        for i, (k, title) in enumerate(
            [
                ("independent", "각 행이 독립 시료임을 확인"),
                ("wide", "선택 Y는 같은 항목의 반복 위치"),
                ("posthoc", "그룹 쌍별 Holm 보정"),
                ("stable", "시간 순서·공정 안정성 확인"),
                ("normal", "공정능력 분포 가정 확인"),
                ("subgroup", "같은 시각은 합리적 부분군"),
                ("invert", "맵 Y축 아래로 증가"),
            ]
        ):
            v = tk.BooleanVar(inner)
            self.var[k] = v
            ttk.Checkbutton(checks, text=title, variable=v, command=self.invalidate_result).grid(
                row=i // 3, column=i % 3, sticky="w"
            )
        self.chartvar = tk.StringVar(parent)
        self.pictures = []
        self.verdict_tab = tk.Frame(self.tabs, bg=theme.PAPER, padx=16, pady=14)
        self.tabs.add(self.verdict_tab, text="결과")
        family = theme.font_family(parent)
        self.badge = tk.Label(self.verdict_tab, text="분석 전", bg=theme.BG, fg=theme.MUTED,
                              font=(family, 11, "bold"), padx=10, pady=3)
        self.badge.pack(anchor="w")
        self.headline = tk.Label(self.verdict_tab, text="설정 탭에서 ‘분석 요청’을 누르면 결론이 여기에 표시됩니다.",
                                 bg=theme.PAPER, fg=theme.INK, font=(family, 14, "bold"),
                                 wraplength=820, justify="left", anchor="w")
        self.headline.pack(fill="x", pady=(8, 6))
        self.evidence = tk.Label(self.verdict_tab, text="", bg=theme.PAPER, fg=theme.INK, font=(family, 11),
                                 wraplength=820, justify="left", anchor="w")
        self.evidence.pack(fill="x")
        self.advice = tk.Label(self.verdict_tab, text="", bg=theme.PAPER, fg=theme.MUTED, font=(family, 10),
                               wraplength=820, justify="left", anchor="w")
        self.advice.pack(fill="x", pady=(6, 6))
        self.verdict_picture = ttk.Label(self.verdict_tab)
        self.verdict_picture.pack(anchor="w")
        tk.Label(self.verdict_tab, bg=theme.PAPER, fg=theme.MUTED, font=(family, 9), justify="left", anchor="w",
                 wraplength=820,
                 text="결론 읽는 법 · 차이와 95% 신뢰구간(CI)을 실무 임계값 Δ와 비교합니다 · 차이 있음: 차이의 90% CI가 ±Δ 밖 · "
                      "실무적으로 동등: 90% CI가 ±Δ 안 · 판단 불가: CI가 Δ에 걸침(시료를 늘리면 결론이 날 수 있음) · "
                      "판단 보류: 독립 시료·구조가 부족해 CI를 낼 수 없음 · 유의하지 않음은 ‘같음’이 아닙니다. "
                      "Δ는 설정의 ‘실무 임계값 Δ’에서 바꿉니다(비우면 기준 평균의 5% 제안값). 계산 근거는 ‘세부 근거’ 탭.").pack(fill="x", pady=(0, 6), before=self.verdict_picture)
        details = ttk.Frame(self.tabs, padding=6)
        self.tabs.add(details, text="세부 근거 (전문가용)")
        ttk.Label(details, foreground=theme.MUTED, wraplength=840, justify="left",
                  text="결과의 근거를 분석 단계별(DIDOV: Define 대상 → Identify 정리 → Design 방법 → Optimize 값 → Verify 검증)로 "
                       "보여 줍니다. 보고서를 검토하거나 숫자를 확인할 때만 보면 됩니다.").pack(fill="x", pady=(0, 4))
        self.stage_tabs = ttk.Notebook(details)
        self.stage_tabs.pack(fill="both", expand=True)
        for stage in STAGES:
            f = ttk.Frame(self.stage_tabs, padding=6)
            self.stage_tabs.add(f, text=STAGE_NAMES.get(stage, stage))
            title = ttk.Label(
                f, text="설정 탭에서 ‘분석 요청’을 누르세요.", wraplength=825, justify="left"
            )
            title.pack(fill="x")
            if stage == "Design":
                self.chartbox = ttk.Combobox(f, textvariable=self.chartvar, state="readonly", width=34)
                self.chartbox.pack(anchor="w")
                self.chartbox.bind("<<ComboboxSelected>>", lambda e: self.redraw())
            if stage in ("Design", "Optimize"):
                pic = ttk.Label(f)
                pic.pack()
            else:
                pic = tk.Canvas(f, height=110, background=theme.SUBTLE, highlightthickness=0)
                pic.pack(fill="x")
            txt = tk.Text(f, wrap="word", height=5, relief="flat")
            txt.pack(fill="both", expand=True)
            self.frames.append((title, pic, txt))
        self._build_simple()
        self.guard = False
        self.panel_shown()
        self.timer = parent.after(80, self.poll)

    # ----- how to use ------------------------------------------------------
    def _build_howto(self, parent):
        box = ttk.LabelFrame(parent, text="사용 방법 · 3단계", padding=(10, 6))
        box.pack(fill="x", pady=(0, 6))
        family = theme.font_family(parent)
        steps = [
            ("① 데이터 고르기", "위 목록에서 측정 표(CSV·XLSX)를 고르거나 ‘파일 추가’를 누르세요. 이 분석 건의 "
                              "‘측정값 자동 읽기’·‘직접 측정’·‘이미지 비교’ 결과도 목록에 있습니다."),
            ("② 무엇을 볼지 고르기", "아래에서 분석 종류, 측정값 열, 비교 기준 열을 고르세요. 모르면 ‘자동 추천’ 그대로 두세요."),
            ("③ 분석 요청", "‘분석 요청’을 누르면 결과 탭에 결론 한 줄과 근거·차트가 나옵니다. ‘결과 저장’으로 보고서를 남기세요."),
        ]
        for i, (head, text) in enumerate(steps):
            ttk.Label(box, text=head, font=(family, 10, "bold")).grid(row=i, column=0, sticky="nw", padx=(0, 8), pady=1)
            ttk.Label(box, text=text, wraplength=560, justify="left").grid(row=i, column=1, sticky="w", pady=1)
        shape = ttk.Frame(box)
        shape.grid(row=0, column=2, rowspan=3, sticky="ne", padx=(12, 0))
        ttk.Label(shape, text="표 모양 예 (한 행 = 측정값 하나)", foreground=theme.MUTED).pack(anchor="w")
        sample = ttk.Treeview(shape, columns=("a", "b", "c"), show="headings", height=4)
        for key, head, width in (("a", "Panel ID", 72), ("b", "구분", 56), ("c", "CD (nm)", 70)):
            sample.heading(key, text=head)
            sample.column(key, width=width, anchor="center")
        for row in (("001", "정상", "100"), ("001", "불량", "80"), ("002", "정상", "99"), ("002", "불량", "79")):
            sample.insert("", "end", values=row)
        sample.pack()
        ttk.Button(shape, text="예제로 해보기", command=self.try_example).pack(fill="x", pady=(4, 0))
        box.columnconfigure(1, weight=1)

    def try_example(self):
        """Load a bundled example table (not registered in the case) and analyse it."""
        path = EXAMPLES / "예제1_정상불량_CD비교.csv"
        if not path.is_file():
            self.status.set("예제 파일이 없습니다. 배포 폴더 전체를 다시 복사하세요.")
            return
        self.example = path
        self.panel_shown()
        self.source.set(EXAMPLE_PREFIX + path.stem)
        self.source_change()
        self.question.set(AUTO)
        self.question_changed()
        self.run()  # reads the table and analyses it

    # ----- simple settings -------------------------------------------------
    def _build_simple(self):
        f = self.simple
        f.columnconfigure(1, weight=1)
        f.columnconfigure(3, weight=1)
        self.question = tk.StringVar(f, value=AUTO)
        self.simple_y = tk.StringVar(f)
        self.simple_x = tk.StringVar(f, value=NONE)
        self.show_advanced = tk.BooleanVar(f, value=False)
        self.syncing = False
        ttk.Label(f, text="분석 종류").grid(row=0, column=0, sticky="w", padx=(0, 6))
        box = ttk.Combobox(f, textvariable=self.question, values=[q for q, _, _ in QUESTIONS],
                           state="readonly", width=18)
        box.grid(row=0, column=1, sticky="w")
        box.bind("<<ComboboxSelected>>", self.question_changed)
        self.question_hint = ttk.Label(f, text=QUESTIONS[0][2], foreground=theme.MUTED, wraplength=520)
        self.question_hint.grid(row=0, column=2, columnspan=2, sticky="w", padx=(10, 0))
        ttk.Label(f, text="측정값").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.ybox_simple = ttk.Combobox(f, textvariable=self.simple_y, state="readonly")
        self.ybox_simple.grid(row=1, column=1, sticky="ew", pady=(6, 0))
        self.ybox_simple.bind("<<ComboboxSelected>>", self.simple_y_changed)
        ttk.Label(f, text="비교 기준").grid(row=1, column=2, sticky="w", padx=(10, 6), pady=(6, 0))
        self.xbox_simple = ttk.Combobox(f, textvariable=self.simple_x, state="readonly")
        self.xbox_simple.grid(row=1, column=3, sticky="ew", pady=(6, 0))
        self.xbox_simple.bind("<<ComboboxSelected>>", self.simple_x_changed)
        spec = ttk.Frame(f)
        spec.grid(row=2, column=0, columnspan=4, sticky="w", pady=(6, 0))
        ttk.Label(spec, text="규격 (선택)  하한").pack(side="left")
        ttk.Entry(spec, textvariable=self.var["LSL"], width=9).pack(side="left", padx=(4, 10))
        ttk.Label(spec, text="상한").pack(side="left")
        ttk.Entry(spec, textvariable=self.var["USL"], width=9).pack(side="left", padx=(4, 14))
        ttk.Label(spec, text="실무 임계값 Δ ±").pack(side="left")
        ttk.Entry(spec, textvariable=self.var["delta"], width=7).pack(side="left", padx=(4, 4))
        self.suggest_button = ttk.Button(spec, text="제안값으로 다시 분석", command=self.run_with_suggestion)
        self.suggest_button.pack(side="left", padx=(0, 14))
        # the design checkboxes each on a line of their own: on one line with the spec they ran past the default
        # window (1320 px), and even side by side Windows fonts squeezed the second one — the only way to a paired
        # analysis must always be seen and clicked
        design = ttk.Frame(f)
        design.grid(row=3, column=0, columnspan=4, sticky="w", pady=(4, 0))
        self.design_row = design
        ttk.Checkbutton(design, text="각 행이 서로 다른 시료 (같은 시료를 반복 측정한 값이 아님)",
                        variable=self.var["independent"], command=self.invalidate_result).pack(side="top", anchor="w")
        self.var["paired"] = tk.BooleanVar(f)
        ttk.Checkbutton(design, text="같은 패널을 정상·불량으로 짝지어 측정함 (대응 분석)",
                        variable=self.var["paired"], command=self.pairing_changed).pack(side="top", anchor="w",
                                                                                        pady=(2, 0))
        self.delta_help = ttk.Label(
            f, foreground=theme.MUTED, justify="left",
            text="Δ(실무 임계값): 이만큼 이내의 차이는 실무상 같은 것으로 봅니다 (예: 공정 규격 폭, 측정 반복성). "
                 "비우면 기준 평균의 5%를 제안하지만 제안값만으로는 판정하지 않습니다 — "
                 "값을 넣거나 ‘제안값으로 다시 분석’을 누르면 그 Δ로 판정합니다.")
        self.delta_help.grid(row=4, column=0, columnspan=4, sticky="w", pady=(4, 0))
        f.bind("<Configure>", lambda e: self.delta_help.configure(wraplength=max(300, e.width - 20)), add="+")
        ttk.Checkbutton(f, text="고급 설정 보기 (시트·헤더·열 역할·필터·통계 옵션)", variable=self.show_advanced,
                        command=self.toggle_advanced).grid(row=5, column=0, columnspan=4, sticky="w", pady=(8, 0))

    def toggle_advanced(self):
        if self.show_advanced.get():
            self.advanced.pack(fill="x")
        else:
            self.advanced.pack_forget()

    def sync_simple(self):
        if self.table is None:
            return
        self.syncing = True
        try:
            cols = list(self.table.columns)
            self.ybox_simple.configure(values=cols)
            self.xbox_simple.configure(values=[NONE, *cols])
            chosen = [self.ybox.get(i) for i in self.ybox.curselection()]
            self.simple_y.set(chosen[0] if chosen else "")
            self.simple_x.set(self.var["x"].get() or NONE)
            mode = self.var["mode"].get()
            if self.question.get() != AUTO:
                self.question.set(next((q for q, m, _ in QUESTIONS if m == mode), AUTO))
        finally:
            self.syncing = False

    def question_changed(self, *_):
        q = self.question.get()
        mode, hint = next(((m, h) for name, m, h in QUESTIONS if name == q), (None, ""))
        self.question_hint.configure(text=hint)
        if self.table is None:
            return
        if mode is None:
            self.recommend()
        else:
            self.var["mode"].set(mode)
            self.var["reference"].set("정상" if mode == PAIR else "")
            self.apply_pairing()
        self.sync_simple()
        self.invalidate_result()

    def simple_y_changed(self, *_):
        if self.syncing or self.table is None:
            return
        y = self.simple_y.get()
        self.ybox.selection_clear(0, "end")
        if y in self.table.columns:
            self.ybox.selection_set(self.table.columns.index(y))
            self.var["unit"].set(heading_unit(y))
        self.invalidate_result()

    def simple_x_changed(self, *_):
        if self.syncing:
            return
        self.var["x"].set(self.simple_x.get() or NONE)
        self.invalidate_result()

    def show_verdict(self, r):
        v = verdict(r)
        fg, bg = LEVEL_COLORS.get(v["level"], (theme.BLUE_INK, theme.BLUE_SOFT))
        self.badge.configure(text=v["label"], fg=fg, bg=bg)
        # plain words first, then the technical sentence with its terms explained
        self.headline.configure(text=f"{v.get('plain', v['headline'])}\n{v.get('why', '')}\n\n자세히 · "
                                     + v.get("glossed", v["headline"]))
        self.evidence.configure(text="\n".join("•  " + e for e in v["evidence"]))
        advice = []
        if v["caution"]:
            advice.append("주의 · " + v["caution"])
        if v["next"]:
            advice.append("다음 확인 · " + v["next"])
        self.advice.configure(text="\n".join(advice))

    def panel_shown(self):
        old = self.source.get()
        files = {}
        for p in self.project.inputs():
            if p.suffix.lower() in (".xlsx", ".csv", ".json") and p.is_file():
                files[str(p)] = [p]
        for p, tool, _ in self.project.results():
            if tool == "ocr" and p.suffix.lower() == ".xlsx":
                files[str(p)] = [p]
        for key, sub, name in [
            (BUNDLE_MET, "metrology", "측정기록.json"),
            (BUNDLE_CMP, "comparison", "비교기록.json"),
        ]:
            paths = sorted(
                p
                for p in self.project.output_dir(sub).glob("*/" + name)
                if not p.parent.name.startswith(".")
            )
            if paths:
                files[key] = paths
                for p in paths:
                    files[str(p)] = [p]
        if getattr(self, "example", None):
            files[EXAMPLE_PREFIX + self.example.stem] = [self.example]
        self.files = files
        self.source.configure(values=list(files))
        if old not in files:
            self.source.set(next(iter(files), ""))
            self.source_change()

    def add(self):
        files = filedialog.askopenfilenames(
            parent=self.parent, filetypes=[("측정 파일", "*.csv *.xlsx *.json")]
        )
        if files:
            self.project.add_inputs(files)
            self.panel_shown()
            self.source.set(str(Path(files[0]).resolve()))
            self.source_change()

    def source_change(self, *_):
        self.invalidate_input()
        self.sheetbox.delete(0, "end")
        paths = self.files.get(self.source.get(), [])
        try:
            names = sheets(paths[0]) if paths else []
            if {"측정 데이터", "전체 검출 목록", "검토 필요", "설정 정보"} <= set(names):
                names = ["측정 데이터"]
            for name in names:
                self.sheetbox.insert("end", name)
            if names:
                self.sheetbox.selection_set(0)
        except Exception as exc:
            self.status.set("파일 열기 실패 · " + str(exc))

    def invalidate_result(self, *_):
        if self.guard:
            return
        if self.stop_event:
            self.stop_event.set()
        self.generation += 1
        self.busy = False
        if self.result is not None:
            self.result = self.png = None
            self.status.set("설정이 변경되었습니다. 다시 분석 요청을 누르세요.")
            self.savebutton.configure(state="disabled")
            for title, pic, txt in self.frames:
                title.configure(text="새 설정으로 다시 분석해 주세요.")
                if isinstance(pic, tk.Canvas):
                    pic.delete("all")
                else:
                    pic.configure(image="")
                self.set_text(txt, "")
            self.badge.configure(text="다시 분석 필요", fg=theme.MUTED, bg=theme.BG)
            self.headline.configure(text="설정이 바뀌었습니다. 분석 요청을 다시 누르세요.")
            self.evidence.configure(text="")
            self.advice.configure(text="")
            self.verdict_picture.configure(image="")
        self.runbutton.configure(state="normal")

    def invalidate_input(self):
        if self.guard:
            return
        self.invalidate_result()
        self.table = None
        self.tabs.select(0)
        self.cols.delete(*self.cols.get_children())
        self.ybox.delete(0, "end")

    def job(self, fn, done, msg):
        self.generation += 1
        token = self.generation
        self.busy = True
        self.runbutton.configure(state="disabled")
        self.status.set(msg)
        event = threading.Event()
        self.stop_event = event

        def check():
            if event.is_set():
                raise InterruptedError("요청 취소")

        def work():
            try:
                check()
                res = fn(check)
                check()
                self.tasks.put((token, done, res, None))
            except Exception as exc:
                self.tasks.put((token, done, None, str(exc) or type(exc).__name__))

        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        while not self.tasks.empty():
            token, done, res, err = self.tasks.get()
            if token != self.generation:
                continue
            self.busy = False
            self.runbutton.configure(state="normal")
            try:
                if err:
                    self.status.set("확인 필요 · " + err)
                else:
                    done(res)
            except Exception as exc:
                self.status.set("표시 실패 · " + str(exc))
        if not self.closed:
            self.timer = self.parent.after(80, self.poll)

    def cancel(self):
        if self.stop_event:
            self.stop_event.set()
        self.generation += 1
        self.busy = False
        self.runbutton.configure(state="normal")
        self.status.set("현재 요청을 취소했습니다.")

    def load(self, then=None):
        paths = self.files.get(self.source.get(), [])
        if not paths:
            self.status.set("측정 파일을 먼저 등록하세요.")
            return
        self.invalidate_input()
        try:
            params = [int(self.var[k].get()) for k in ("header", "depth", "start", "end")]
            if min(params) < 0 or params[1] < 1:
                raise ValueError()
        except ValueError:
            self.status.set("헤더·범위는 0 이상의 정수, 헤더 줄은 1 이상입니다.")
            return
        names = [self.sheetbox.get(i) for i in self.sheetbox.curselection()]
        if not names:
            self.status.set("원본 시트를 선택하세요.")
            return
        decimal = None if self.var["decimal"].get() == "자동" else self.var["decimal"].get()  # read here, not in the worker
        self.job(
            lambda check: (
                json_records(paths)
                if paths[0].suffix.lower() == ".json"
                else read_table(paths[0], names, *params, decimal=decimal)
            ),
            (lambda t: (self.loaded(t), then and then())) if then else self.loaded,
            "데이터 구조를 읽고 있습니다…" + (" 다 읽으면 바로 분석합니다." if then else ""),
        )

    def loaded(self, t):
        self.guard = True
        self.pair_key, self.verified_pair_key = NONE, ""
        if "paired" in self.var:
            self.var["paired"].set(False)
        self.table = t
        self.filters = {}
        self.roles = {}
        self.ybox.delete(0, "end")
        self.cols.delete(*self.cols.get_children())
        for i, k in enumerate(t.columns):
            vals = [r[k] for r in t.rows[:100]]
            kind, reason = role(k, vals)
            self.roles[k] = kind
            self.cols.insert("", "end", iid=str(i), values=(k, kind, reason, " · ".join(vals[:3]), ""))
            self.ybox.insert("end", k)
        for k, w in self.options.items():
            w.configure(values=[NONE, *t.columns])
            self.var[k].set(NONE)

        def first(kind):
            return next((k for k in t.columns if self.roles[k] == kind), NONE)

        for k in ("unit", "reference", "LSL", "USL", "Target", "question", "vmin", "vmax", "delta"):
            self.var[k].set("")
        for k in ("independent", "wide", "posthoc", "stable", "normal", "subgroup", "invert"):
            self.var[k].set(False)
        self.var["grouptest"].set("자동")
        self.var["goal"].set("기술 요약")
        self.var["mode"].set(DIST)
        self.var["correlation"].set("Pearson")
        self.var["unitcol"].set(first("단위"))
        # A panel/sample number or a record's pair ID is only a candidate pairing key: normal and defect may
        # reuse the same numbers for different panels, and a record that set two items side by side does not say
        # one panel was measured twice.  It pairs only when the user confirms the paired design (the check in
        # data_stats.paired_design, which every analysis goes through).
        self.pair_key = ("쌍 ID" if "쌍 ID" in t.columns and any(r.get("쌍 ID") for r in t.rows) else next(
            (k for k in t.columns if any(s in k.casefold() for s in ("panel", "패널", "시료번호"))), NONE))
        self.var["id"].set(NONE)
        self.var["lot"].set(next((k for k in t.columns if "lot" in k.lower()), NONE))
        self.recommend()
        self.question.set(AUTO)
        self.question_hint.configure(text=QUESTIONS[0][2])
        self.sync_simple()
        self.guard = False
        self.status.set(
            f"{len(t.rows)}행 · {len(t.columns)}열을 읽었습니다. 분석 종류·측정값·비교 기준을 확인하고 분석 요청을 누르세요."
        )

    def recommend(self):
        if self.table is None:
            return
        mode, x, ycoord, ys = suggest(self.table, self.roles, self.var["question"].get())
        self.var["mode"].set(mode)
        self.var["x"].set(x or NONE)
        self.var["ycoord"].set(ycoord or NONE)
        self.var["reference"].set("정상" if mode == PAIR else "")
        self.ybox.selection_clear(0, "end")
        for y in ys:
            self.ybox.selection_set(self.table.columns.index(y))
        self.var["unit"].set(heading_unit(ys[0]) if len(ys) == 1 else "")
        self.apply_pairing()
        self.invalidate_result()
        if not self.guard:
            self.status.set("추천을 적용했습니다. Y·X와 시료 단위를 확인한 뒤 분석을 요청하세요.")

    def apply_pairing(self):
        """A paired analysis only with a confirmed design (the box ‘같은 패널을 … 짝지어 측정함’) or pairs from this
        program's own records.  Otherwise normal/defect are compared as groups, and only as far as the design
        allows (descriptive statistics until the units are confirmed independent)."""
        if getattr(self, "table", None) is None:
            return
        mode = self.var["mode"].get()
        confirmed = bool(self.var.get("paired") and self.var["paired"].get())
        key = getattr(self, "pair_key", NONE) if confirmed else ""
        if mode != PAIR and not confirmed:
            return
        if key and key != NONE and confirmed:
            self.var["mode"].set(PAIR)
            self.var["id"].set(key)
            self.var["reference"].set("정상")
            return
        if mode == PAIR or confirmed:
            self.var["mode"].set(GROUP)
            self.var["id"].set(NONE)
            self.var["reference"].set("정상")
            if confirmed:
                self.var["paired"].set(False)
                self.status.set("대응 키(패널 번호) 열이 없어 대응 분석을 할 수 없습니다. 열 역할에서 패널 번호 열을 지정하세요.")

    def pairing_changed(self):
        if not self.var["paired"].get() and self.var["mode"].get() == PAIR:
            self.var["mode"].set(GROUP)
            self.var["id"].set(NONE)
        self.apply_pairing()
        self.sync_simple()
        self.invalidate_result()

    def column_selected(self, *_):
        if not self.cols.selection() or self.table is None:
            return
        k = self.table.columns[int(self.cols.selection()[0])]
        self.rolebox.set(self.roles[k])
        self.filterbox.configure(values=list(dict.fromkeys(r[k] for r in self.table.rows))[:1000])
        self.filterbox.set(self.filters.get(k, ""))

    def set_role(self, *_):
        if not self.cols.selection():
            return
        idx = self.cols.selection()[0]
        k = self.table.columns[int(idx)]
        self.roles[k] = self.rolebox.get()
        self.cols.set(idx, "role", self.roles[k])
        self.invalidate_result()

    def apply_filter(self, clear=False):
        if not self.cols.selection():
            return
        idx = self.cols.selection()[0]
        k = self.table.columns[int(idx)]
        if clear:
            self.filters.pop(k, None)
            self.filterbox.set("")
        else:
            self.filters[k] = self.filterbox.get()
        self.cols.set(idx, "filter", self.filters.get(k, ""))
        self.invalidate_result()

    def config(self):
        c = {k: (v.get() if v.get() != NONE else "") for k, v in self.var.items()}
        for k in ("vmin", "vmax"):
            c[k] = float(c[k]) if str(c[k]).strip() else None
        if (c["vmin"] is None) != (c["vmax"] is None) or (
            c["vmin"] is not None and not c["vmin"] < c["vmax"]
        ):
            raise ValueError("공통 색상 최솟값과 최댓값을 확인하세요.")
        c["ys"] = [self.ybox.get(i) for i in self.ybox.curselection()]
        c["filters"] = dict(self.filters)
        c["roles"] = dict(self.roles)
        return c

    def run(self):
        if self.busy:
            return
        if self.table is None:
            # one press: read the table, then analyse it (the settings read from it are used as they come)
            self.load(then=self.run)
            return
        try:
            c = self.config()
        except ValueError as exc:
            self.status.set(str(exc))
            return
        self.invalidate_result()
        t = self.table

        def work(check):
            r = analyze(t, c, check)
            check()
            r["model"] = "로컬 규칙 해석"
            kind = choices(r)[0]
            return r, kind, render(r, kind)

        self.job(work, self.show, "측정 단위에 따라 통계·차트·검증 결과를 계산합니다…")

    def run_with_suggestion(self):
        """Put the suggested Δ (5 % of the reference mean, shown with the last result) into the Δ box and analyse
        again: the user's press confirms it, so the comparison is judged with it."""
        test = (self.result or {}).get("test") or {}
        if test.get("delta") is None or test.get("delta_confirmed"):
            if self.result is None:
                self.status.set("먼저 ‘분석 요청’을 누르세요. 결과와 함께 제안값이 나옵니다.")
            else:
                self.status.set("제안할 Δ가 없습니다 (정상·불량처럼 두 조건을 비교하는 분석에서만 제안합니다)."
                                if test.get("delta") is None else "Δ가 이미 확인된 값입니다.")
            return
        try:
            from data_stats import unit as unit_of
            factor = unit_of(self.var["unit"].get())[1] if self.var["unit"].get() else 1.0
        except Exception:
            factor = 1.0
        self.var["delta"].set(f"{test['delta'] / (factor or 1.0):.6g}")
        self.run()

    @staticmethod
    def set_text(w, s):
        w.configure(state="normal")
        w.delete("1.0", "end")
        w.insert("1.0", s)
        w.configure(state="disabled")

    def show(self, package):
        r, kind, png = package
        self.result = r
        self.png = png
        self.chartbox.configure(values=choices(r))
        self.chartvar.set(kind)
        self.last_kind = kind
        lines = stage_text(r)
        metrics = "\n".join(f"{k}    {fmt(v)}" for k, v in r["metrics"])
        details = [
            readable_source(r),
            "\n".join(" · ".join(v) for v in r["log"][:1000]) or "제외·변환 내역 없음",
            WHY[r["chart"]["mode"]] + "\n표본 단위와 추론 전제\n" + "\n".join(r["notes"]),
            "\n".join("    ".join(fmt(z) for z in row) for row in list(report_rows(r))[:1000]),
            "현재 파일 내부 검증 · 독립된 확인 실험은 별도로 진행하세요.\n"
            + "\n".join(r["notes"])
            + "\n"
            + metrics
            + "\n"
            + r["model"],
        ]
        for (title, pic, w), ls, detail in zip(self.frames, lines, details):
            title.configure(text="\n".join(ls))
            self.set_text(w, detail)
        for stage, (_, view, _) in zip(STAGES, self.frames):
            if isinstance(view, tk.Canvas):
                data = [(k, v) for k, v in stage_bars(r, stage) if v is not None]
                scale = max([abs(v) for k, v in data] + [1e-12])
                view.delete("all")
                view.configure(height=max(32, len(data) * 22))
                for i, (k, v) in enumerate(data):
                    top = i * 22 + 3
                    view.create_text(8, top, anchor="nw", text=k + "   " + fmt(v), fill=theme.INK)
                    view.create_rectangle(
                        205, top + 4, 205 + abs(v) / scale * 210, top + 12, fill=theme.MUTED, outline=""
                    )
        self.show_verdict(r)
        self.picture()
        self.tabs.select(self.verdict_tab)
        self.savebutton.configure(state="normal")
        self.status.set("분석 완료 · 결과 탭에서 결론을 확인하고 ‘결과 저장’을 누르세요. 숫자의 근거는 ‘세부 근거’ 탭에 있습니다.")

    def picture(self):
        im = Image.open(io.BytesIO(self.png))
        maxw = max(350, min(760, self.body.winfo_width() - 25))
        im.thumbnail((maxw, 255))
        self.photo = ImageTk.PhotoImage(im, master=self.parent)
        self.frames[2][1].configure(image=self.photo)
        self.frames[3][1].configure(image=self.photo)
        self.verdict_picture.configure(image=self.photo)

    def redraw(self):
        if self.result:
            try:
                png = render(self.result, self.chartvar.get())
                self.png = png
                self.last_kind = self.chartvar.get()
                self.picture()
            except Exception as exc:
                self.chartvar.set(self.last_kind)
                self.status.set("차트 변환 실패 · " + str(exc))

    def save(self):
        if not self.result:
            return
        try:
            target = export(self.project, self.result, self.png, self.chartvar.get())
        except Exception as exc:
            self.status.set("저장 실패 · " + str(exc))
            return
        self.status.set("HTML·CSV·재현 기록 저장 완료 · " + target.name)

    def close_panel(self):
        if self.stop_event:
            self.stop_event.set()
        self.closed = True
        self.generation += 1
        self.parent.after_cancel(self.timer)


def readable_source(r):
    """Plain text for '1 분석 대상' instead of the raw JSON record."""
    src, cfg = r.get("source", {}), r.get("config", {})
    lines = [f"원본 파일 · {Path(str(src.get('file', ''))).name or '-'}"]
    ranges = src.get("시트범위") or {}
    for sheet, rng in ranges.items():
        try:
            head, depth, first, last = rng
            lines.append(f"시트 ‘{sheet}’ · 머리글 {head}행({depth}줄) · 데이터 {first}~{last}행")
        except (TypeError, ValueError):
            lines.append(f"시트 ‘{sheet}’")
    roles = cfg.get("roles") or {}
    if roles:
        lines.append("열 역할")
        lines += [f"  · {col} → {role}" for col, role in roles.items()]
    filters = cfg.get("filters") or {}
    lines.append("필터 · " + (", ".join(f"{k}={v}" for k, v in filters.items()) if filters else "없음 (모든 행 사용)"))
    if src.get("sha256"):
        lines.append(f"원본 식별값(SHA-256) · {src['sha256'][:16]}… (보고서의 재현 기록에 전체 값)")
    return "\n".join(lines)


def build_panel(parent, project, tool):
    return App(parent, project, tool)


if __name__ == "__main__":
    from suite.core import Project, load_context

    root = tk.Tk()
    root.title("측정 데이터 분석")
    root.geometry("1060x740")
    theme.apply(root)
    app = build_panel(root, Project(load_context()["project_dir"]), None)
    root.protocol("WM_DELETE_WINDOW", lambda: (app.close_panel(), root.destroy()))
    root.mainloop()
