"""Show the local EDS page in Microsoft Edge, placed inside the suite's right pane.

Why Edge: the standalone EDS program opened this page in Edge and was quick.  Inside
the suite the page was drawn by the browser engine bundled with the program (Qt's
Chromium, about 200 MB of DLLs plus its own helper process), which every start has to
read from disk and which company security programs scan and restrict.  Edge is already
installed, signed by Microsoft and kept warm by Windows, so it opens like the standalone.

Edge runs in app mode (no address bar) with its own profile folder, and its window is
made a child of the pane.  Edge has no script channel to this program, so the page asks
the local server for commands (app_server.BRIDGE).  Everything stays on 127.0.0.1.
"""
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from suite import core
from suite.core import write_json

START = time.monotonic()



def stop_helpers():
    """Stop the OCR helper process before this process ends (it would keep the log file open)."""
    service = sys.modules.get('ocr_service')
    if service is not None:
        try:
            service.SERVICE.close()
        except Exception:
            pass

def log(message):
    sys.stderr.write(f"[EDS 화면(Edge) {time.strftime('%H:%M:%S')} +{time.monotonic() - START:.1f}초] {message}\n")
    sys.stderr.flush()


def find_edge():
    """Path of msedge.exe, or None."""
    override = os.environ.get('EDS_EDGE_PATH')
    if override:
        return override if Path(override).is_file() else None
    if os.name != 'nt':
        return None
    try:
        import winreg
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(root, r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe') as key:
                    path = winreg.QueryValue(key, None)
                    if path and Path(path).is_file():
                        return path
            except OSError:
                pass
    except ImportError:
        pass
    for base in (os.environ.get('ProgramFiles(x86)'), os.environ.get('ProgramFiles'), os.environ.get('LOCALAPPDATA')):
        if base:
            path = Path(base) / 'Microsoft' / 'Edge' / 'Application' / 'msedge.exe'
            if path.is_file():
                return str(path)
    return None


class Win32:
    """The few window calls needed to place Edge's window in the pane."""
    GWL_STYLE, GWL_EXSTYLE = -16, -20
    WS_CHILD, WS_VISIBLE, WS_POPUP = 0x40000000, 0x10000000, 0x80000000
    WS_CAPTION, WS_THICKFRAME, WS_SYSMENU, WS_MINMAX = 0x00C00000, 0x00040000, 0x00080000, 0x00030000
    WS_EX_APPWINDOW, WS_EX_WINDOWEDGE = 0x00040000, 0x00000100
    SWP_NOZORDER, SWP_FRAMECHANGED, SWP_SHOWWINDOW, SWP_NOACTIVATE = 0x4, 0x20, 0x40, 0x10
    WM_CLOSE = 0x0010

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ctypes = ctypes
        u = self.user = ctypes.WinDLL('user32', use_last_error=True)
        self.EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        u.EnumWindows.argtypes = [self.EnumProc, wintypes.LPARAM]
        u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
        u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
        u.SetParent.restype = wintypes.HWND
        u.GetParent.argtypes = [wintypes.HWND]
        u.GetParent.restype = wintypes.HWND
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, wintypes.UINT]
        u.IsWindow.argtypes = [wintypes.HWND]
        u.IsChild.argtypes = [wintypes.HWND, wintypes.HWND]
        u.IsWindowVisible.argtypes = [wintypes.HWND]
        u.EnumChildWindows.argtypes = [wintypes.HWND, self.EnumProc, wintypes.LPARAM]
        u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        self.RECT, self.POINT = wintypes.RECT, wintypes.POINT
        u.GetForegroundWindow.restype = wintypes.HWND
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u.GetWindowThreadProcessId.restype = wintypes.DWORD
        u.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        u.SetFocus.argtypes = [wintypes.HWND]
        u.SetFocus.restype = wintypes.HWND
        u.GetFocus.restype = wintypes.HWND
        u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        u.GetAncestor.restype = wintypes.HWND
        self.kernel = ctypes.WinDLL('kernel32')
        # Physical pixels everywhere: Edge works in them, so the pane must be measured in them too
        # (otherwise a scaled display leaves gaps beside the page).
        try:
            u.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))   # per-monitor aware v2
        except (AttributeError, OSError):
            try:
                ctypes.WinDLL('shcore').SetProcessDpiAwareness(2)
            except (AttributeError, OSError):
                pass

    def window_rect(self, hwnd):
        r = self.RECT()
        self.user.GetWindowRect(hwnd, self.ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def client_rect(self, hwnd):
        """Client area of `hwnd` in screen pixels."""
        r, origin = self.RECT(), self.POINT(0, 0)
        self.user.GetClientRect(hwnd, self.ctypes.byref(r))
        self.user.ClientToScreen(hwnd, self.ctypes.byref(origin))
        return origin.x, origin.y, origin.x + r.right, origin.y + r.bottom

    def children(self, hwnd):
        out = []
        buffer = self.ctypes.create_unicode_buffer(256)

        def visit(child, _):
            self.user.GetClassNameW(child, buffer, 256)
            out.append((buffer.value, bool(self.user.IsWindowVisible(child)), self.window_rect(child)))
            return True
        self.user.EnumChildWindows(hwnd, self.EnumProc(visit), 0)
        return out[:8]

    def page_window(self, hwnd):
        """Edge's page window (the one that takes the keys)."""
        found = []
        buffer = self.ctypes.create_unicode_buffer(256)

        def visit(child, _):
            self.user.GetClassNameW(child, buffer, 256)
            if buffer.value == 'Chrome_RenderWidgetHostHWND' and self.user.IsWindowVisible(child):
                found.append((self.window_rect(child), child))
            return True
        self.user.EnumChildWindows(hwnd, self.EnumProc(visit), 0)
        if not found:
            return None
        return max(found, key=lambda f: (f[0][2] - f[0][0]) * (f[0][3] - f[0][1]))[1]

    def give_keyboard(self, hwnd, parent):
        """After a click in the page: send the keys to the page, not to the program around it.
        Windows leaves the keyboard with the program's own window when a window of another
        program sits inside it; the page then sees the click but none of the typing."""
        page = self.page_window(hwnd)
        if not page:
            return {'ok': False, 'why': 'no page window'}
        top = self.user.GetAncestor(parent, 2)          # GA_ROOT: the program's main window
        fg = self.user.GetForegroundWindow()
        if fg != top:
            return {'ok': False, 'why': 'program not in front'}
        me = self.kernel.GetCurrentThreadId()
        threads = {self.user.GetWindowThreadProcessId(fg, None), self.user.GetWindowThreadProcessId(page, None)}
        threads.discard(me)
        attached = [t for t in threads if self.user.AttachThreadInput(me, t, True)]
        try:
            self.user.SetFocus(page)
            now = self.user.GetFocus()
        finally:
            for t in attached:
                self.user.AttachThreadInput(me, t, False)
        return {'ok': now == page}

    def content(self, hwnd):
        """Edge's page area inside its window (the window also draws its own title bar)."""
        found = []
        buffer = self.ctypes.create_unicode_buffer(256)

        def visit(child, _):
            self.user.GetClassNameW(child, buffer, 256)
            if buffer.value == 'Chrome_RenderWidgetHostHWND' and self.user.IsWindowVisible(child):
                found.append(self.window_rect(child))
            return True
        self.user.EnumChildWindows(hwnd, self.EnumProc(visit), 0)
        return max(found, key=lambda r: (r[2] - r[0]) * (r[3] - r[1])) if found else None
        u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]

    def titles(self):
        """Titles of the visible-or-not Chromium windows (for the diagnostic log)."""
        out = []
        buffer = self.ctypes.create_unicode_buffer(512)

        def visit(hwnd, _):
            self.user.GetClassNameW(hwnd, buffer, 512)
            if buffer.value.startswith('Chrome_WidgetWin'):
                cls = buffer.value
                self.user.GetWindowTextW(hwnd, buffer, 512)
                if buffer.value:
                    out.append(f'{cls}:{buffer.value[:60]}')
            return True
        self.user.EnumWindows(self.EnumProc(visit), 0)
        return out

    def find(self, token):
        found = []
        buffer = self.ctypes.create_unicode_buffer(512)

        def visit(hwnd, _):
            self.user.GetWindowTextW(hwnd, buffer, 512)
            if token in buffer.value:
                self.user.GetClassNameW(hwnd, buffer, 512)
                if buffer.value.startswith('Chrome_WidgetWin'):
                    found.append(hwnd)
            return True
        self.user.EnumWindows(self.EnumProc(visit), 0)
        return found[0] if found else None

    def adopt(self, hwnd, parent, width, height):
        style = self.user.GetWindowLongPtrW(hwnd, self.GWL_STYLE)
        style &= ~(self.WS_POPUP | self.WS_CAPTION | self.WS_THICKFRAME | self.WS_SYSMENU | self.WS_MINMAX)
        self.user.SetWindowLongPtrW(hwnd, self.GWL_STYLE, style | self.WS_CHILD | self.WS_VISIBLE)
        ex = self.user.GetWindowLongPtrW(hwnd, self.GWL_EXSTYLE)
        self.user.SetWindowLongPtrW(hwnd, self.GWL_EXSTYLE, ex & ~(self.WS_EX_APPWINDOW | self.WS_EX_WINDOWEDGE))
        self.user.SetParent(hwnd, parent)
        self.place(hwnd, width, height, self.SWP_FRAMECHANGED | self.SWP_SHOWWINDOW)

    def place(self, hwnd, width, height, extra=0, x=0, y=0):
        self.user.SetWindowPos(hwnd, None, x, y, max(1, width), max(1, height),
                               self.SWP_NOZORDER | self.SWP_NOACTIVATE | extra)

    def fit(self, hwnd, parent):
        """Place Edge's window so that its page area covers the pane exactly; its title bar and
        frame lie outside the pane and are cut off (so they can be neither seen nor dragged).
        Returns True when page area == pane (±1 px)."""
        target = self.client_rect(parent)
        if target[2] - target[0] < 60 or target[3] - target[1] < 60:
            return True  # pane not laid out yet (tool prepared in the background): fitted when it is shown
        for _ in range(6):
            page = self.content(hwnd)
            frame = self.window_rect(hwnd)
            if page is None:
                return False
            if all(abs(a - b) <= 1 for a, b in zip(page, target)):
                return True
            left, top = page[0] - frame[0], page[1] - frame[1]
            right, bottom = frame[2] - page[2], frame[3] - page[3]
            width, height = target[2] - target[0], target[3] - target[1]
            self.place(hwnd, width + left + right, height + top + bottom, x=-left, y=-top)
            time.sleep(0.05)
        page = self.content(hwnd)
        return page is not None and all(abs(a - b) <= 1 for a, b in zip(page, target))

    def alive(self, hwnd):
        return bool(self.user.IsWindow(hwnd))

    def is_child(self, parent, hwnd):
        return bool(self.user.IsChild(parent, hwnd))

    def close(self, hwnd):
        self.user.PostMessageW(hwnd, self.WM_CLOSE, 0, 0)


def edge_arguments(edge, profile, url):
    return [edge, f'--user-data-dir={profile}', f'--app={url}', '--new-window',
            '--no-first-run', '--no-default-browser-check', '--disable-sync', '--disable-extensions',
            '--disable-background-networking', '--disable-component-update', '--disable-default-apps',
            '--window-position=-32000,-32000', '--window-size=1200,800',
            # Inside another program's window Edge may think it is covered and slow the page down.
            '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
            '--disable-backgrounding-occluded-windows',
            '--disable-features=CalculateNativeWinOcclusion,msEdgeSidebarV2,msHubApps,EdgeCollections,msImplicitSignin,'
            'msShowSignInPromo,msEdgeShoppingAssistant,Translate,msUndersideButton']


def run(parent_id, context, serve):
    from app_server import BRIDGE
    fail_file = Path(context['ready_file']).with_suffix('').with_suffix('.fail.json')
    ready = Path(context['ready_file'])
    marks = {}

    def mark(name):
        marks[name] = round(time.monotonic() - START, 2)
        log(name)

    def fail(reason, detail, code=3):
        log(f'열지 못했습니다 · {reason} · {detail}')
        write_json(fail_file, {'reason': reason, 'detail': detail, 'engine': 'edge'})
        stop_helpers()
        sys.stderr.flush()
        os._exit(code)

    if os.environ.get('EDS_VIEW_FAIL_TEST') == '1':  # checks: rehearse a PC where no view can open
        fail('edge', '점검용으로 열지 않음')
    edge = find_edge()
    if not edge:
        fail('edge', '이 PC에서 Microsoft Edge를 찾지 못함')
    win = Win32()
    server = threading.Thread(target=serve, daemon=True)
    server.start()
    deadline = time.monotonic() + 60
    url = None
    while url is None:
        if not server.is_alive():
            fail('server', 'EDS 계산 서버가 시작되지 않음')
        if time.monotonic() > deadline:
            fail('server', 'EDS 계산 서버가 60초 안에 준비되지 않음')
        try:
            url = json.loads(ready.read_text('utf-8'))['url']
        except (OSError, ValueError, KeyError):
            time.sleep(0.03)
    if not url.startswith('http://127.0.0.1:'):
        fail('server', '로컬 주소가 아님')
    mark('계산 서버 준비')
    token = uuid.uuid4().hex[:12]
    page = f'{url}?panel=1&edge=1&win={token}' + ('&test=1' if os.environ.get('EDS_VIEW_TEST') == '1' else '')
    profile = core.user_dir() / 'eds_edge'
    profile.mkdir(parents=True, exist_ok=True)
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        launcher = subprocess.Popen(edge_arguments(edge, profile, page), stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
    except OSError as exc:
        fail('edge', f'Edge를 시작하지 못함 · {exc}')
    mark('Edge 시작 요청')
    log('Edge: ' + edge)
    size = [1, 1]
    hwnd = None
    deadline = time.monotonic() + 45
    while hwnd is None:  # the window shows the page title (with our token) once the page has loaded
        if time.monotonic() > deadline:
            try:
                launcher.kill()
            except OSError:
                pass
            log('Edge 실행 상태: ' + str(launcher.poll()) + ' · 창 목록: ' + '; '.join(win.titles()[:12]))
            fail('edge', 'Edge 창이 45초 안에 나타나지 않음')
        hwnd = win.find(token)
        if hwnd is None:
            time.sleep(0.05)
    pane = win.client_rect(parent_id)
    win.adopt(hwnd, parent_id, max(200, pane[2] - pane[0]), max(200, pane[3] - pane[1]))
    # Edge relays its page after a size change: keep fitting until the page area is exactly the pane.
    deadline = time.monotonic() + 8
    while not win.fit(hwnd, parent_id):
        if time.monotonic() > deadline:
            log(f'맞춤 실패 · 창 {win.window_rect(hwnd)} · 페이지 {win.content(hwnd)} · 작업 영역 {win.client_rect(parent_id)} · '
                f'자식 창 {win.children(hwnd)}')
            win.close(hwnd)
            fail('fit', 'Edge 화면을 작업 영역에 정확히 맞추지 못함')
        time.sleep(0.1)
    mark('Edge 창 연결')
    BRIDGE.info = {'engine': 'Edge', 'marks': marks}
    BRIDGE.on_focus = lambda: win.give_keyboard(hwnd, parent_id)
    write_json(ready.with_suffix('').with_suffix('.view.json'), {'loaded': True, 'child': int(hwnd), 'engine': 'edge',
                                                                  'marks': marks})
    commands = []
    lock = threading.Lock()

    def read_commands():
        try:
            for line in sys.stdin.buffer:
                with lock:
                    commands.append(json.loads(line))
        finally:
            with lock:
                commands.append({'stop': True})
    threading.Thread(target=read_commands, daemon=True).start()

    def probe(ident):
        BRIDGE.push({'probe': ident})
        end = time.monotonic() + 1.3
        reply = None
        while reply is None and time.monotonic() < end:
            reply = BRIDGE.reply(ident)
            time.sleep(0.02)
        write_json(ready.with_suffix('').with_suffix('.reset.json'),
                   {'id': ident, 'ready': bool(reply) and int(reply.get('pending', 1)) == 0})

    test = os.environ.get('EDS_VIEW_TEST') == '1'
    next_check = 0.0
    while True:
        with lock:
            batch, commands[:] = list(commands), []
        for data in batch:
            if data.get('stop'):
                log('닫는 중')
                if win.alive(hwnd):
                    win.close(hwnd)
                end = time.monotonic() + 1.5
                while win.alive(hwnd) and time.monotonic() < end:
                    time.sleep(0.05)
                stop_helpers()
                sys.stderr.flush()
                os._exit(0)
            if 'size' in data:
                size[:] = data['size']
                win.fit(hwnd, parent_id)
            if data.get('refresh'):
                BRIDGE.push({'refresh': True})
            if 'shown_after' in data:
                marks['도구 선택부터 표시까지'] = data['shown_after']
                log(f"도구를 누른 뒤 {data['shown_after']}초 만에 표시")
            if 'reset_probe' in data:
                threading.Thread(target=probe, args=(data['reset_probe'],), daemon=True).start()
            if test and 'test_page' in data:  # checks: run one of the page's test actions through the bridge
                def page_test(data=data):
                    ident = data.get('id', 'x')
                    BRIDGE.push({'test': data['test_page'], 'id': ident, 'args': data.get('args') or {}})
                    end = time.monotonic() + float(data.get('timeout', 60))
                    reply = None
                    while reply is None and time.monotonic() < end:
                        reply = BRIDGE.reply(ident)
                        time.sleep(0.05)
                    write_json(ready.with_suffix('').with_suffix(f'.test-{ident}.json'),
                               {'id': ident, 'value': reply.get('value') if reply else {'timeout': True}})
                threading.Thread(target=page_test, daemon=True).start()
            if test and 'test_state' in data:
                out = ready.with_suffix('').with_suffix(f".test-{data.get('id', 'x')}.json")
                write_json(out, {'id': data.get('id'), 'value': {
                    'page_rect': win.content(hwnd), 'pane_rect': win.client_rect(parent_id),
                    'window_rect': win.window_rect(hwnd), 'parent_ok': win.user.GetParent(hwnd) == parent_id,
                    'child': win.is_child(parent_id, hwnd), 'alive': win.alive(hwnd), 'page_seen': BRIDGE.seen > 0,
                    'seen_ago': round(time.monotonic() - BRIDGE.seen, 2) if BRIDGE.seen else None, 'marks': marks,
                    'pending': BRIDGE.pending, 'queued': list(BRIDGE.commands), 'replies': list(BRIDGE.replies),
                    'focus_log': list(BRIDGE.focus_log)}})
        if not win.alive(hwnd):
            fail('closed', 'Edge 창이 닫혔습니다', code=4)
        now = time.monotonic()
        if now >= next_check:  # the pane may change size (window resized, DPI change) or Edge may move itself
            next_check = now + 0.25
            if win.user.GetParent(hwnd) != parent_id:
                win.adopt(hwnd, parent_id, *size)
            win.fit(hwnd, parent_id)
        time.sleep(0.03)
