"""Real mouse clicks and key presses on Windows (SendInput), for checks that must not set values by script.

Coordinates are physical screen pixels (the Edge helper reports its rectangles in physical pixels)."""
import ctypes
import time
from ctypes import wintypes

user = ctypes.WinDLL('user32', use_last_error=True)

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0002, 0x0004
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [('dx', wintypes.LONG), ('dy', wintypes.LONG), ('mouseData', wintypes.DWORD),
                ('dwFlags', wintypes.DWORD), ('time', wintypes.DWORD), ('dwExtraInfo', ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [('wVk', wintypes.WORD), ('wScan', wintypes.WORD), ('dwFlags', wintypes.DWORD),
                ('time', wintypes.DWORD), ('dwExtraInfo', ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [('uMsg', wintypes.DWORD), ('wParamL', wintypes.WORD), ('wParamH', wintypes.WORD)]


class _U(ctypes.Union):
    _fields_ = [('mi', MOUSEINPUT), ('ki', KEYBDINPUT), ('hi', HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [('type', wintypes.DWORD), ('u', _U)]


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('flags', wintypes.DWORD), ('hwndActive', wintypes.HWND),
                ('hwndFocus', wintypes.HWND), ('hwndCapture', wintypes.HWND), ('hwndMenuOwner', wintypes.HWND),
                ('hwndMoveSize', wintypes.HWND), ('hwndCaret', wintypes.HWND), ('rcCaret', wintypes.RECT)]


user.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(GUITHREADINFO)]
user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user.GetForegroundWindow.restype = wintypes.HWND
try:
    user.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    user.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
except AttributeError:
    pass

VK = {'Backspace': 0x08, 'Tab': 0x09, 'Enter': 0x0D, 'Shift': 0x10, 'Control': 0x11, 'Escape': 0x1B,
      'End': 0x23, 'Home': 0x24, 'Left': 0x25, 'Up': 0x26, 'Right': 0x27, 'Down': 0x28, 'Delete': 0x2E, 'A': 0x41, 'V': 0x56,
      'C': 0x43, 'X': 0x58, 'P': 0x50}


class physical:
    """Inside: this thread uses physical pixels (per-monitor DPI aware)."""
    def __enter__(self):
        try:
            self.old = user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            self.old = None
        return self

    def __exit__(self, *exc):
        if self.old:
            user.SetThreadDpiAwarenessContext(ctypes.c_void_p(self.old))


def _send(*items):
    array = (INPUT * len(items))(*items)
    sent = user.SendInput(len(items), array, ctypes.sizeof(INPUT))
    if sent != len(items):
        raise OSError(f'SendInput sent {sent}/{len(items)} (error {ctypes.get_last_error()})')


def click(x, y, pause=0.25):
    with physical():
        user.SetCursorPos(int(x), int(y))
        time.sleep(0.05)
        _send(INPUT(INPUT_MOUSE, _U(mi=MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTDOWN, 0, 0))),
              INPUT(INPUT_MOUSE, _U(mi=MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTUP, 0, 0))))
    time.sleep(pause)


def right_click(x, y, pause=0.25):
    with physical():
        user.SetCursorPos(int(x), int(y))
        time.sleep(0.05)
        _send(INPUT(INPUT_MOUSE, _U(mi=MOUSEINPUT(0, 0, 0, 0x0008, 0, 0))),     # MOUSEEVENTF_RIGHTDOWN
              INPUT(INPUT_MOUSE, _U(mi=MOUSEINPUT(0, 0, 0, 0x0010, 0, 0))))     # MOUSEEVENTF_RIGHTUP
    time.sleep(pause)


EXTENDED = {'End', 'Home', 'Left', 'Up', 'Right', 'Down', 'Delete'}


def key(name, times=1, pause=0.06, ctrl=False, shift=False):
    vk = VK[name]
    ext = 0x0001 if name in EXTENDED else 0      # KEYEVENTF_EXTENDEDKEY: arrows etc. stay arrows with Shift
    mods = ([VK['Control']] if ctrl else []) + ([VK['Shift']] if shift else [])
    for _ in range(times):
        seq = [INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(m, 0, 0, 0, 0))) for m in mods]
        seq += [INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(vk, 0, ext, 0, 0))),
                INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(vk, 0, ext | KEYEVENTF_KEYUP, 0, 0)))]
        seq += [INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(m, 0, KEYEVENTF_KEYUP, 0, 0))) for m in reversed(mods)]
        _send(*seq)
        time.sleep(pause)


def type_text(text, pause=0.06):
    """Characters as the keyboard would send them (digits, '.', '0', letters, Korean)."""
    for ch in text:
        _send(INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(0, ord(ch), KEYEVENTF_UNICODE, 0, 0))),
              INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(0, ord(ch), KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0))))
        time.sleep(pause)


def class_name(hwnd):
    if not hwnd:
        return None
    buf = ctypes.create_unicode_buffer(256)
    user.GetClassNameW(hwnd, buf, 256)
    return buf.value


def focus_info():
    """Where the system sends key presses now: the foreground window and its thread's focus window."""
    fg = user.GetForegroundWindow()
    info = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
    tid = user.GetWindowThreadProcessId(fg, None) if fg else 0
    user.GetGUIThreadInfo(tid, ctypes.byref(info))
    return {'foreground': class_name(fg), 'focus': class_name(info.hwndFocus), 'active': class_name(info.hwndActive),
            'focus_hwnd': int(info.hwndFocus or 0)}


def set_clipboard_image(path):
    """Put a picture on the clipboard as a capture tool does (device-independent bitmap)."""
    import io
    from PIL import Image
    k = ctypes.WinDLL('kernel32')
    k.GlobalAlloc.restype = wintypes.HGLOBAL
    k.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    user.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user.SetClipboardData.restype = wintypes.HANDLE
    user.OpenClipboard.argtypes = [wintypes.HWND]
    b = io.BytesIO()
    Image.open(path).convert('RGB').save(b, 'BMP')
    data = b.getvalue()[14:]
    for _ in range(50):
        if user.OpenClipboard(None):
            break
        time.sleep(0.1)
    else:
        raise OSError('clipboard busy')
    try:
        user.EmptyClipboard()
        h = k.GlobalAlloc(0x2, len(data))
        ctypes.memmove(k.GlobalLock(h), data, len(data))
        k.GlobalUnlock(h)
        if not user.SetClipboardData(8, h):
            raise OSError('SetClipboardData failed')
    finally:
        user.CloseClipboard()


def clear_clipboard():
    for _ in range(50):
        if user.OpenClipboard(None):
            break
        time.sleep(0.1)
    try:
        user.EmptyClipboard()
    finally:
        user.CloseClipboard()


def set_clipboard_text(text):
    k = ctypes.WinDLL('kernel32')
    k.GlobalAlloc.restype = wintypes.HGLOBAL
    k.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    user.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user.SetClipboardData.restype = wintypes.HANDLE
    data = (text + '\0').encode('utf-16-le')
    for _ in range(50):
        if user.OpenClipboard(None):
            break
        time.sleep(0.1)
    try:
        user.EmptyClipboard()
        h = k.GlobalAlloc(0x2, len(data))
        ctypes.memmove(k.GlobalLock(h), data, len(data))
        k.GlobalUnlock(h)
        user.SetClipboardData(13, h)
    finally:
        user.CloseClipboard()
