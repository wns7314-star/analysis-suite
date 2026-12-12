"""Read the Windows clipboard directly (a text table only; a captured picture is not read).

Used when the embedded page does not receive a usable paste event: some company PCs
hand the clipboard to approved browsers only, and the embedded Chromium window can
miss Ctrl+V.  Everything stays on this PC.
"""
from __future__ import annotations

import os
import time

CF_UNICODETEXT = 13
STANDARD = {1: 'TEXT', 2: 'BITMAP', 3: 'METAFILEPICT', 7: 'OEMTEXT', 8: 'DIB', 13: 'UNICODETEXT',
            14: 'ENHMETAFILE', 15: 'HDROP', 16: 'LOCALE', 17: 'DIBV5'}
BLOCKED = ('다른 프로그램이 클립보드를 쓰고 있거나 이 PC의 보안 프로그램이 클립보드 읽기를 막았습니다. '
           'Excel 표는 CSV로 저장해 ‘CSV 불러오기’로 넣을 수 있습니다.')
IMAGE_FORMATS = {'BITMAP', 'DIB', 'DIBV5', 'METAFILEPICT', 'ENHMETAFILE', 'HDROP', 'PNG'}
IMAGE_REFUSED = ('이미지(캡처)는 붙여넣을 수 없습니다. 원소·함유량 표를 Excel이나 결과 프로그램에서 '
                 '표(텍스트)로 복사해 붙여넣거나 CSV를 불러오세요.')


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
    """{'kind': 'text'|'image'|'empty'|'blocked', ...}.

    Only text is taken (Excel puts its cells on the clipboard both as text and as a picture, and the text is
    what we want).  'image' means a picture with no text — a capture — which the page refuses (and the table
    it held is no longer applied); 'empty' and 'blocked' leave the page as it is."""
    if os.name != 'nt':
        return {'kind': 'empty', 'formats': [], 'message': '이 PC에서는 클립보드를 직접 읽을 수 없습니다. Ctrl+V를 사용하세요.'}
    opened, text, formats = _windows_text()
    if not opened:
        return {'kind': 'blocked', 'formats': [], 'message': BLOCKED}
    if text.strip():
        return {'kind': 'text', 'text': text, 'formats': formats}
    if not formats:
        return {'kind': 'empty', 'formats': [], 'message': '클립보드가 비어 있습니다. 원소·함유량 표를 먼저 복사하세요.'}
    if any(f in IMAGE_FORMATS for f in formats):
        return {'kind': 'image', 'formats': formats, 'message': IMAGE_REFUSED}
    return {'kind': 'empty', 'formats': formats,
            'message': '클립보드에 붙여넣을 표가 없습니다 (형식: ' + ', '.join(formats[:6]) + '). ' + BLOCKED}
