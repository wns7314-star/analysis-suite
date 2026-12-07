"""EDS surface hosted by the project frame.

The EDS page is shown by Microsoft Edge placed inside the pane (edge_view), as the
standalone EDS program used Edge and opened quickly.  When Edge is missing or cannot be
placed, the bundled browser engine is tried (embedded_view, settings that work on
company PCs); if that also fails the same page is offered in the PC's default browser,
which can be remembered.
Everything stays on 127.0.0.1; nothing is sent outside the PC.
"""
import json
import subprocess
import time
import tkinter as tk
import uuid
import webbrowser
from tkinter import ttk

from suite import core
from suite.core import start_tool, write_json

PREFERENCE = 'eds_view.json'


def load_preference():
    try:
        return json.loads((core.user_dir() / PREFERENCE).read_text('utf-8'))
    except (OSError, ValueError):
        return {}


def save_preference(value):
    try:
        write_json(core.user_dir() / PREFERENCE, value)
    except OSError:
        pass


class EDSPanel:
    def __init__(self, parent, project, tool):
        self.parent = parent
        self.project = project
        self.tool = tool
        self.timer = self.resize_timer = None
        self.process = None
        self.context = None
        self.mode = None            # 'embedded' | 'browser'
        self.attempt = 0
        self.loaded = False
        self.surface = tk.Frame(parent, width=400, height=300, background='#f1f1f1')
        self.surface.pack(fill='both', expand=True)
        self.notice = ttk.Frame(self.surface, padding=20)
        self.notice.place(relx=.5, rely=.5, anchor='center')
        self.message = ttk.Label(self.notice, text='EDS 입력 화면을 여는 중입니다.', wraplength=620, justify='center')
        self.message.pack()
        self.buttons = ttk.Frame(self.notice)
        self.retry = ttk.Button(self.buttons, text='이 화면 안에서 다시 열기', command=lambda: self.start_embedded(0))
        self.browser_button = ttk.Button(self.buttons, text='기본 브라우저로 열기', style='Primary.TButton',
                                         command=self.start_browser)
        self.reopen = ttk.Button(self.buttons, text='브라우저 창 다시 띄우기', command=self.show_browser)
        self.remember = tk.BooleanVar(self.surface, bool(load_preference().get('browser')))
        self.remember_box = ttk.Checkbutton(self.notice, text='이 PC에서는 다음부터 바로 브라우저로 열기',
                                            variable=self.remember, command=self.save_choice)
        self.detail = ttk.Label(self.notice, text='', foreground='#5e5e5e', wraplength=620, justify='center')
        self.surface.bind('<Configure>', self.schedule_resize)
        self.surface.bind('<Destroy>', self.on_destroy)
        self.timer = parent.after_idle(self.start)

    # ------------------------------------------------------------ starting
    def start(self):
        self.timer = None
        if load_preference().get('browser'):
            self.start_browser()
        else:
            self.start_embedded(0)

    def show_notice(self, text, buttons=(), detail='', remember=False):
        self.notice.place(relx=.5, rely=.5, anchor='center')
        self.message.configure(text=text)
        for b in (self.retry, self.browser_button, self.reopen):
            b.pack_forget()
        self.buttons.pack_forget()
        self.remember_box.pack_forget()
        self.detail.pack_forget()
        if buttons:
            self.buttons.pack(pady=(14, 0))
            for b in buttons:
                b.pack(side='left', padx=4)
        if remember:
            self.remember_box.pack(pady=(10, 0))
        if detail:
            self.detail.configure(text=detail)
            self.detail.pack(pady=(10, 0))

    def start_embedded(self, attempt):
        self.stop()
        self.mode, self.attempt, self.loaded = 'embedded', attempt, False
        self.show_notice('EDS 입력 화면을 여는 중입니다.' if not attempt else 'EDS 입력 화면을 한 번 더 여는 중입니다.')
        args = ['--panel', str(self.surface.winfo_id())] + (['--engine', 'qt'] if attempt else [])
        self.started = time.monotonic()
        try:
            self.process, self.context = start_tool(self.tool, self.project, args=args, pipe_input=True)
        except OSError as exc:
            self.offer_browser(str(exc))
            return
        self.deadline = time.monotonic() + 90
        self.send_size()
        self.check()

    def start_browser(self):
        self.stop()
        self.mode, self.loaded = 'browser', False
        self.show_notice('EDS를 기본 브라우저에서 여는 중입니다.')
        try:
            self.process, self.context = start_tool(self.tool, self.project, args=['--browser', '--no-browser'])
        except OSError as exc:
            self.show_notice('EDS를 시작하지 못했습니다.', (self.retry,), str(exc))
            return
        self.deadline = time.monotonic() + 60
        self.check()

    def url(self):
        try:
            return json.loads(self.context.with_suffix('.ready.json').read_text('utf-8'))['url']
        except (OSError, ValueError, KeyError, AttributeError):
            return None

    def show_browser(self):
        url = self.url()
        if url and self.process and self.process.poll() is None:
            webbrowser.open(url)
        else:
            self.start_browser()

    def save_choice(self):
        save_preference({'browser': bool(self.remember.get())})

    def offer_browser(self, why):
        self.show_notice('EDS 화면을 이 프로그램 안에서 열지 못했습니다.\n'
                         '같은 EDS 화면을 이 PC의 기본 브라우저(Edge·크롬)에서 열 수 있습니다. '
                         '주소는 이 PC 안(127.0.0.1)이라 외부로 나가는 데이터는 없습니다.',
                         (self.browser_button, self.retry),
                         f'원인 · {why}\n진단 기록 · {self.context.with_suffix(".log") if self.context else ""}',
                         remember=True)

    # ------------------------------------------------------------ watching
    def failure(self):
        try:
            data = json.loads(self.context.with_suffix('.fail.json').read_text('utf-8'))
            return data.get('detail') or data.get('reason') or '알 수 없음'
        except (OSError, ValueError):
            code = self.process.poll() if self.process else None
            return f'화면 프로그램이 종료됨 (코드 {code})'

    def failure_reason(self):
        try:
            return json.loads(self.context.with_suffix('.fail.json').read_text('utf-8')).get('reason')
        except (OSError, ValueError, AttributeError):
            return None

    def check(self):
        self.timer = None
        if self.process is None:
            return
        if self.process.poll() is not None:
            why = self.failure()
            closed = self.failure_reason() == 'closed'
            self.stop()
            if closed:
                self.show_notice('EDS 창이 닫혔습니다. 다시 열려면 아래 버튼을 누르세요.', (self.retry,))
                return
            if self.mode == 'browser':
                self.show_notice('브라우저용 EDS가 닫혔습니다. 다시 열려면 아래 버튼을 누르세요.',
                                 (self.browser_button, self.retry), remember=True)
            elif self.attempt == 0:
                self.start_embedded(1)  # one more try before offering the browser
            else:
                self.offer_browser(why)
            return
        if not self.loaded:
            if self.mode == 'embedded' and self.context.with_suffix('.view.json').exists():
                self.loaded = True
                self.notice.place_forget()
                self.send_size()
                self.send({'shown_after': round(time.monotonic() - self.started, 1)})
            elif self.mode == 'browser' and self.url():
                self.loaded = True
                webbrowser.open(self.url())
                self.show_notice('EDS를 기본 브라우저(Edge·크롬)에서 열었습니다.\n'
                                 '입력·비교·내보내기 결과는 이 분석 건에 그대로 저장됩니다. '
                                 '브라우저 탭을 닫았다면 아래 버튼으로 다시 띄우세요.',
                                 (self.reopen, self.retry), remember=True,
                                 detail='‘이 화면 안에서 다시 열기’는 내장 화면을 다시 시도합니다.')
            elif time.monotonic() > self.deadline:
                self.stop()
                if self.mode == 'embedded':
                    self.offer_browser('화면이 90초 안에 열리지 않음')
                else:
                    self.show_notice('EDS가 응답하지 않습니다.', (self.browser_button, self.retry))
                return
        self.timer = self.surface.after(600 if self.loaded else 100, self.check)

    # ------------------------------------------------------------ embedded view
    def send(self, data):
        if self.mode == 'embedded' and self.process and self.process.poll() is None and self.process.stdin:
            try:
                self.process.stdin.write((json.dumps(data) + '\n').encode('ascii'))
                self.process.stdin.flush()
            except (OSError, ValueError):
                pass

    def schedule_resize(self, event):
        if self.resize_timer is not None:
            self.surface.after_cancel(self.resize_timer)
        self.resize_timer = self.surface.after(65, self.send_size)

    def send_size(self):
        self.resize_timer = None
        self.send({'size': [self.surface.winfo_width(), self.surface.winfo_height()]})

    def panel_shown(self):
        self.send({'refresh': True})
        self.schedule_resize(None)

    def ready_to_reset(self):
        if self.process is None or self.process.poll() is not None or self.mode == 'browser':
            return True
        if not self.loaded:
            return False
        request = uuid.uuid4().hex
        marker = self.context.with_suffix('.reset.json')
        self.send({'reset_probe': request})
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            try:
                response = json.loads(marker.read_text('utf-8'))
                if response.get('id') == request:
                    return response.get('ready') is True
            except (OSError, ValueError):
                pass
            time.sleep(.02)
        return False

    def stop(self):
        if self.process:
            if self.process.stdin:
                try:
                    self.process.stdin.close()
                except OSError:
                    pass
            if self.mode == 'browser' and self.process.poll() is None:
                self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            self.process = None

    def close_panel(self):
        for token in (self.timer, self.resize_timer):
            if token is not None:
                self.surface.after_cancel(token)
        self.timer = self.resize_timer = None
        self.stop()

    def on_destroy(self, event):
        if event.widget == self.surface:
            self.close_panel()


def build_panel(parent, project, tool):
    return EDSPanel(parent, project, tool)
