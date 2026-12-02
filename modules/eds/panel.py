"""EDS browser surface hosted by the project frame. No desktop browser launch."""
import json
import time
import uuid
import subprocess
import tkinter as tk
from tkinter import ttk
from suite.core import start_tool


class EDSPanel:
    def __init__(self, parent, project, tool):
        self.parent = parent
        self.project = project
        self.tool = tool
        self.timer = self.resize_timer = None
        self.process = None
        self.surface = tk.Frame(parent, width=400, height=300, background='#f0f5f8')
        self.surface.pack(fill='both', expand=True)
        self.notice = ttk.Frame(self.surface, padding=20)
        self.notice.place(relx=.5, rely=.5, anchor='center')
        self.message = ttk.Label(self.notice, text='EDS 입력 화면을 여는 중입니다.', wraplength=600)
        self.message.pack()
        self.retry = ttk.Button(self.notice, text='다시 열기', command=self.start)
        self.surface.bind('<Configure>', self.schedule_resize)
        self.surface.bind('<Destroy>', self.on_destroy)
        self.timer = parent.after_idle(self.start)

    def start(self):
        self.timer = None
        self.retry.pack_forget()
        self.message.configure(text='EDS 입력 화면을 여는 중입니다.')
        self.notice.place(relx=.5, rely=.5, anchor='center')
        try:
            self.process, self.context = start_tool(
                self.tool, self.project, args=['--panel', str(self.surface.winfo_id())], pipe_input=True)
        except OSError as exc:
            self.failed(str(exc))
            return
        self.deadline = time.monotonic() + 90
        self.loaded = False
        self.send_size()
        self.check()

    def failed(self, message):
        self.notice.place(relx=.5, rely=.5, anchor='center')
        self.message.configure(text=message)
        self.retry.pack(pady=(12, 0))

    def check(self):
        self.timer = None
        if self.process.poll() is not None:
            self.stop()
            self.failed('EDS 화면이 종료되었습니다. 진단 기록 · ' + str(self.context.with_suffix('.log')))
            return
        if not self.loaded:
            if self.context.with_suffix('.view.json').exists():
                self.loaded = True
                self.notice.place_forget()
                self.send_size()
            elif time.monotonic() > self.deadline:
                self.stop()
                self.failed('EDS 화면이 응답하지 않습니다. 진단 기록 · ' + str(self.context.with_suffix('.log')))
                return
        self.timer = self.surface.after(600 if self.loaded else 100, self.check)

    def send(self, data):
        if self.process and self.process.poll() is None:
            try:
                self.process.stdin.write((json.dumps(data)+'\n').encode('ascii'))
                self.process.stdin.flush()
            except (OSError, ValueError):
                pass

    def schedule_resize(self, event):
        if self.resize_timer is not None:
            self.surface.after_cancel(self.resize_timer)
        self.resize_timer = self.surface.after(65,self.send_size)

    def send_size(self):
        self.resize_timer = None
        self.send({'size':[self.surface.winfo_width(),self.surface.winfo_height()]})

    def panel_shown(self):
        self.send({'refresh':True})
        self.schedule_resize(None)

    def ready_to_reset(self):
        if self.process is None or self.process.poll() is not None:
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
