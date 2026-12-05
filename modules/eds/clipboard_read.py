"""Read the Windows clipboard directly (text table or captured image).

Used when the embedded page does not receive a usable paste event: some company PCs
hand the clipboard to approved browsers only, and the embedded Chromium window can
miss Ctrl+V.  Everything stays on this PC.
"""
from __future__ import annotations

import base64
import io
import os
import time

CF_UNICODETEXT = 13
STANDARD = {1: 'TEXT', 2: 'BITMAP', 3: 'METAFILEPICT', 7: 'OEMTEXT', 8: 'DIB', 13: 'UNICODETEXT',
            14: 'ENHMETAFILE', 15: 'HDROP', 16: 'LOCALE', 17: 'DIBV5'}
BLOCKED = ('다른 프로그램이 클립보드를 쓰고 있거나 이 PC의 보안 프로그램이 클립보드 읽기를 막았습니다. '
           '캡처는 파일로 저장해 ‘이미지 파일 열기’로, Excel 표는 CSV로 저장해 ‘CSV 불러오기’로 넣을 수 있습니다.')
IMAGE_TYPES = {'.png', '.jpg', '.jpeg', '.bmp', '.gif', '.tif', '.tiff', '.webp'}


def _image_url(image):
    from PIL import Image
    image = image.convert('RGB') if image.mode not in ('RGB', 'L') else image
    scale = min(1.0, 3000 / max(image.size))
    if scale < 1:
        image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))),
                             Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')


def _windows_text():
    """(opened, text, format names) of the clipboard."""
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL('user32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    user.OpenClipboard.argtypes = [wintypes.HWND]
    user.OpenClipboard.restype = wintypes.BOOL
    user.CloseClipboard.restype = wintypes.BOOL
    user.EnumClipboardFormats.argtypes = [wintypes.UINT]
    user.EnumClipboardFormats.restype = wintypes.UINT
    user.GetClipboardFormatNameW.argtypes = [wintypes.UINT, wintypes.LPWSTR, ctypes.c_int]
    user.GetClipboardData.argtypes = [wintypes.UINT]
    user.GetClipboardData.restype = wintypes.HANDLE
    kernel.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel.GlobalLock.restype = ctypes.c_void_p
    kernel.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    for _ in range(20):  # another program may hold the clipboard for a moment
        if user.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False, '', []
    try:
        formats, current = [], 0
        while True:
            current = user.EnumClipboardFormats(current)
            if not current:
                break
            if current in STANDARD:
                formats.append(STANDARD[current])
            else:
                name = ctypes.create_unicode_buffer(128)
                formats.append(name.value if user.GetClipboardFormatNameW(current, name, 128) else str(current))
        text = ''
        if 'UNICODETEXT' in formats:
            handle = user.GetClipboardData(CF_UNICODETEXT)
            pointer = kernel.GlobalLock(handle) if handle else None
            if pointer:
                try:
                    text = ctypes.wstring_at(pointer)
                finally:
                    kernel.GlobalUnlock(handle)
        return True, text, formats
    finally:
        user.CloseClipboard()


def read_clipboard():
    """{'kind': 'text'|'image'|'empty'|'blocked', ...}.  Text first: Excel puts its
    cells on the clipboard both as text and as a picture, and the text is what we want."""
    if os.name != 'nt':
        return {'kind': 'empty', 'formats': [], 'message': '이 PC에서는 클립보드를 직접 읽을 수 없습니다. Ctrl+V를 사용하세요.'}
    opened, text, formats = _windows_text()
    if not opened:
        return {'kind': 'blocked', 'formats': [], 'message': BLOCKED}
    if text.strip():
        return {'kind': 'text', 'text': text, 'formats': formats}
    from PIL import Image, ImageGrab
    try:
        data = ImageGrab.grabclipboard()
    except OSError:
        data = None
    if isinstance(data, list):  # files copied in Explorer
        path = next((p for p in data if os.path.splitext(p)[1].lower() in IMAGE_TYPES), None)
        if path:
            with Image.open(path) as image:
                return {'kind': 'image', 'image': _image_url(image), 'formats': formats}
    if isinstance(data, Image.Image):
        return {'kind': 'image', 'image': _image_url(data), 'formats': formats}
    if not formats:
        return {'kind': 'empty', 'formats': [], 'message': '클립보드가 비어 있습니다. 표나 캡처를 먼저 복사하세요.'}
    return {'kind': 'empty', 'formats': formats,
            'message': '클립보드에 붙여넣을 표나 이미지가 없습니다 (형식: ' + ', '.join(formats[:6]) + '). ' + BLOCKED}
