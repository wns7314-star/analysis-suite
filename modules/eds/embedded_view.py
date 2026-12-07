"""Run the local EDS application in a native child of the suite's right pane."""
import json
import os
import sys
import threading
import uuid
from pathlib import Path

from suite.core import write_json


import time

START = time.monotonic()
MARKS = {}



def stop_helpers():
    """Stop the OCR helper process before this process ends (it would keep the log file open)."""
    service = sys.modules.get('ocr_service')
    if service is not None:
        try:
            service.SERVICE.close()
        except Exception:
            pass

def log(message):
    """One line in the tool's diagnostic log (stderr is redirected to it)."""
    sys.stderr.write(f"[EDS 화면 {time.strftime('%H:%M:%S')} +{time.monotonic() - START:.1f}초] {message}\n")
    sys.stderr.flush()


def mark(name):
    MARKS[name] = round(time.monotonic() - START, 2)
    log(name)
    try:
        from app_server import BRIDGE
        BRIDGE.info = {'engine': '내장 화면', 'marks': MARKS}
    except ImportError:
        pass


def chromium_flags():
    """Chromium settings for the embedded EDS page.

    The standalone EDS program showed this page in Edge.  Inside the suite it is drawn
    by the Chromium bundled with PySide6, whose sandboxed page process is blocked by
    the security programs on company PCs (the page then never appears).  So:
      - no Chromium sandbox: this view only ever shows the local EDS page served on
        127.0.0.1 by this program; outside links always open in the system browser;
      - no GPU: the page is plain tables and buttons, and some graphics drivers or
        remote displays cannot be used by the bundled Chromium.
    """
    flags = os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS', '').split()
    for flag in ('--no-sandbox', '--disable-gpu', '--disable-gpu-compositing', '--disable-gpu-rasterization',
                 '--disable-features=RendererCodeIntegrity'):
        if flag not in flags:
            flags.append(flag)
    os.environ['QTWEBENGINE_DISABLE_SANDBOX'] = '1'
    os.environ['QTWEBENGINE_CHROMIUM_FLAGS'] = ' '.join(dict.fromkeys(flags))
    return os.environ['QTWEBENGINE_CHROMIUM_FLAGS']


def run(parent_id, context, serve):
    log('Chromium 옵션: ' + chromium_flags())
    fail_file = Path(context['ready_file']).with_suffix('').with_suffix('.fail.json')
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        user32=ctypes.windll.user32
        if hasattr(user32,'GetWindowDpiAwarenessContext'):
            user32.GetWindowDpiAwarenessContext.argtypes=[wintypes.HWND]
            user32.GetWindowDpiAwarenessContext.restype=ctypes.c_void_p
            user32.SetProcessDpiAwarenessContext.argtypes=[ctypes.c_void_p]
            user32.SetProcessDpiAwarenessContext(user32.GetWindowDpiAwarenessContext(parent_id))
        from suite.core import BASE
        qt = BASE / 'runtime' / 'packages' / 'PySide6'
        os.environ['QTWEBENGINEPROCESS_PATH'] = str(qt / 'QtWebEngineProcess.exe')
        os.environ['QTWEBENGINE_RESOURCES_PATH'] = str(qt / 'resources')
        os.environ['QTWEBENGINE_LOCALES_PATH'] = str(qt / 'translations' / 'qtwebengine_locales')
        os.environ['QT_PLUGIN_PATH'] = str(qt / 'plugins')
        dll_dirs = [os.add_dll_directory(str(path)) for path in (qt, qt.parent / 'shiboken6')]
    from PySide6.QtCore import QTimer, QUrl, Qt, QObject, Signal
    from PySide6.QtGui import QWindow
    from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QPushButton
    from PySide6.QtWebEngineWidgets import QWebEngineView
    mark('내장 브라우저 구성요소 불러옴')

    from PySide6.QtCore import QCoreApplication
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_UseSoftwareOpenGL)
    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    mark('내장 브라우저 준비')
    foreign = QWindow.fromWinId(parent_id)
    if foreign is None:
        raise RuntimeError('통합 화면의 작업 영역에 연결할 수 없습니다.')
    browser = QWebEngineView()
    browser.setWindowFlags(Qt.WindowType.FramelessWindowHint)
    dimensions = [1, 1]
    reference = None
    def close_reference():
        nonlocal reference
        if reference is not None:
            reference.hide()
            reference.deleteLater()
            reference = None
            browser.setFocus()

    def open_reference(request):
        nonlocal reference
        if not request.isUserInitiated() or request.requestedUrl().scheme() not in ('https','http'):
            return
        # Outside pages never open in this sandbox-free view: hand them to the system browser.
        import webbrowser
        webbrowser.open(request.requestedUrl().toString())
        return
        close_reference()
        reference = QWidget(browser)
        layout = QVBoxLayout(reference)
        layout.setContentsMargins(0,0,0,0)
        back = QPushButton('EDS 작업으로 돌아가기', reference)
        back.setMinimumHeight(35)
        back.clicked.connect(close_reference)
        layout.addWidget(back)
        view = QWebEngineView(reference)
        layout.addWidget(view)
        reference.setGeometry(browser.rect())
        reference.show()
        reference.raise_()
        request.openIn(view.page())

    browser.page().newWindowRequested.connect(open_reference)
    def fit():
        native = browser.windowHandle()
        if native is not None:
            scale = native.devicePixelRatio()
            browser.resize(*(max(1, round(value / scale)) for value in dimensions))
            native.setPosition(0, 0)
            if reference is not None:
                reference.setGeometry(browser.rect())

    def attach():
        browser.winId()
        native = browser.windowHandle()
        native.setParent(foreign)
        fit()

    class Control(QObject):
        received = Signal(dict)
        finished = Signal()

    channel = Control()
    downloads = set()
    def message(data):
        if 'reset_probe' in data:
            def reply(idle):
                marker = Path(context['ready_file']).with_suffix('').with_suffix('.reset.json')
                write_json(marker, {'id': data['reset_probe'], 'ready': bool(idle) and not downloads})
            browser.page().runJavaScript("typeof pendingToolActions !== 'undefined' && pendingToolActions === 0", 0, reply)
        if 'size' in data:
            dimensions[:] = data['size']
            fit()
        if 'shown_after' in data:
            MARKS['도구 선택부터 표시까지'] = data['shown_after']
            log(f"도구를 누른 뒤 {data['shown_after']}초 만에 표시")
        if data.get('refresh'):
            browser.page().runJavaScript('window.refreshProjectTables?.()')
        if os.environ.get('EDS_VIEW_TEST') == '1':
            test_command(data)
    def test_command(data):
        """Checks only (EDS_VIEW_TEST=1): run page script, press keys as the user would, set the clipboard."""
        from PySide6.QtGui import QKeyEvent, QImage, QGuiApplication
        # One answer file per command: a file being read by the check cannot be replaced on Windows.
        out = Path(context['ready_file']).with_suffix('').with_suffix(f".test-{data.get('id', 'x')}.json")
        if 'test_js' in data:
            browser.page().runJavaScript(data['test_js'], 0,
                                         lambda value: write_json(out, {'id': data['id'], 'value': value}))
        if 'test_key' in data:  # Ctrl+V into the focused page element, through Qt like a real key press
            browser.activateWindow()
            browser.setFocus()
            target = browser.focusProxy() or browser
            for kind in (QKeyEvent.Type.KeyPress, QKeyEvent.Type.KeyRelease):
                QApplication.sendEvent(target, QKeyEvent(kind, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier, 'v'))
            write_json(out, {'id': data['id'], 'value': True})
        if 'test_clipboard_image' in data:
            QGuiApplication.clipboard().setImage(QImage(data['test_clipboard_image']))
            write_json(out, {'id': data['id'], 'value': True})

    channel.received.connect(message)
    channel.finished.connect(app.quit)

    def read_commands():
        try:
            for line in sys.stdin.buffer:
                channel.received.emit(json.loads(line))
        finally:
            channel.finished.emit()

    def save_input(download):
        folder = Path(context['output_dir'])
        name = Path(download.downloadFileName()).name
        name = f'{Path(name).stem}_{uuid.uuid4().hex[:8]}{Path(name).suffix}'
        download.setDownloadDirectory(str(folder))
        download.setDownloadFileName(name)
        downloads.add(download)
        download.isFinishedChanged.connect(lambda: downloads.discard(download) if download.isFinished() else None)
        download.accept()
    browser.page().profile().downloadRequested.connect(save_input)
    # Server state and the native view share this worker's lifetime.
    server = threading.Thread(target=serve, daemon=True)
    server.start()
    ready = Path(context['ready_file'])
    timer = QTimer()
    def navigate():
        if not server.is_alive():
            timer.stop()
            fail('server', 'EDS 계산 서버가 시작되지 않음')
            return
        if ready.is_file():
            try:
                url = QUrl(json.loads(ready.read_text('utf-8'))['url'])
            except (ValueError,OSError):
                return
            if url.host() != '127.0.0.1':
                app.exit(2)
                return
            url.setQuery('panel=1')
            if os.environ.get('EDS_VIEW_FAIL_TEST') == '1':  # used by the checks to rehearse a PC where the page cannot open
                url = QUrl('http://127.0.0.1:9/')
            state['url'] = url
            browser.load(url)
            timer.stop()
    timer.timeout.connect(navigate)
    timer.start(50)
    state = {'tries': 0, 'shown': False, 'url': None}

    def fail(reason, detail):
        log(f'화면을 열지 못했습니다 · {reason} · {detail}')
        write_json(fail_file, {'reason': reason, 'detail': detail})
        app.exit(3)

    def crashed(status, code):
        log(f'화면 프로세스 종료 · 상태 {status} · 코드 {code}')
        if 'Normal' in str(status):
            return  # a page that failed to load also ends its process normally; loaded() handles that
        if state['tries'] < 2:
            state['tries'] += 1
            QTimer.singleShot(800, lambda: browser.load(state['url']))
        else:
            fail('render', f'화면 프로세스가 반복해서 종료됨 (상태 {status}, 코드 {code})')
    browser.page().renderProcessTerminated.connect(crashed)

    def loaded(ok):
        if not ok:
            if state['shown']:
                log('페이지 이동 실패(무시) · ' + browser.url().toString()[:80])
                return
            state['tries'] += 1
            log(f'페이지 열기 실패 {state["tries"]}회')
            if state['tries'] <= 3:
                QTimer.singleShot(700, lambda: browser.load(state['url']))
            else:
                fail('load', '내장 브라우저가 로컬 EDS 페이지를 열지 못함')
            return
        if state['shown']:
            return
        state['shown'] = True
        mark('페이지 열림')
        attach()
        browser.show()
        attach()
        def initialized(value):
            if not value:
                QTimer.singleShot(80,check_dom)
                return
            native=browser.windowHandle()
            if native.parent() != foreign:
                attach()
            write_json(ready.with_suffix('').with_suffix('.view.json'),
                       {'loaded':True,'child':int(browser.winId())})
        def check_dom():
            browser.page().runJavaScript(
                "typeof window.refreshProjectTables==='function' && !!document.querySelector('#comparison-workspace [data-action=run]')",
                0,initialized)
        check_dom()
    browser.loadFinished.connect(loaded)
    threading.Thread(target=read_commands,daemon=True).start()
    result = app.exec()
    log(f'화면 종료 (코드 {result})')
    browser.hide()
    browser.close()
    # The stdin reader thread is still blocked on a read; a normal interpreter shutdown
    # would then abort with "could not acquire lock for <stdin>".  Results are already
    # committed by the server, so leave directly.
    sys.stdout.flush()
    sys.stderr.flush()
    stop_helpers()
    os._exit(result)
