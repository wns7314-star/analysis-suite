"""Run the local EDS application in a native child of the suite's right pane."""
import json
import os
import sys
import threading
import uuid
from pathlib import Path

from suite.core import write_json


def run(parent_id, context, serve):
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

    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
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
        if data.get('refresh'):
            browser.page().runJavaScript('window.refreshProjectTables?.()')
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
            app.exit(2)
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
            browser.load(url)
            timer.stop()
    timer.timeout.connect(navigate)
    timer.start(50)
    def loaded(ok):
        if not ok:
            app.exit(3)
            return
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
    browser.hide()
    browser.close()
    return result
