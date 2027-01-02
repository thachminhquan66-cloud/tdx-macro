"""Chạy trên Windows: mở một cửa sổ thật rồi kiểm tra căn chỉnh, chụp hình, chuột, phím."""
import ctypes
import sys
import threading
import time

import pytest

if sys.platform != "win32":
    pytest.skip("chỉ chạy trên Windows", allow_module_level=True)

from ctypes import wintypes as w

from tdxmacro import updater, win32
from tdxmacro.win32 import Win32Backend, gdi32, user32

TITLE = "TDX Macro Test Window"
WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", w.HINSTANCE), ("hIcon", w.HANDLE),
                ("hCursor", w.HANDLE), ("hbrBackground", w.HANDLE), ("lpszMenuName", w.LPCWSTR),
                ("lpszClassName", w.LPCWSTR)]


messages = []


@pytest.fixture(scope="module")
def window():
    ready = threading.Event()
    user32.DefWindowProcW.restype = ctypes.c_ssize_t
    user32.DefWindowProcW.argtypes = (w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    user32.CreateWindowExW.restype = w.HWND
    user32.CreateWindowExW.argtypes = (w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD) + (ctypes.c_int,) * 4 + (
        w.HWND, w.HANDLE, w.HINSTANCE, w.LPVOID)
    user32.DispatchMessageW.argtypes = (ctypes.POINTER(w.MSG),)
    gdi32.CreateSolidBrush.restype = w.HANDLE

    @WNDPROC
    def proc(hwnd, msg, wp, lp):
        if msg in (0x200, 0x201, 0x202, 0x204, 0x205, 0x20A, 0x100, 0x101):
            messages.append((msg, wp, lp))
        if msg == 0x02:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    def loop():
        cls = WNDCLASS(0, proc, 0, 0, None, None, None, gdi32.CreateSolidBrush(0x0000FF), None, "TdxTest")
        user32.RegisterClassW(ctypes.byref(cls))
        user32.CreateWindowExW(0, "TdxTest", TITLE, 0x10CF0000, 120, 90, 900, 650, None, None, None, None)
        ready.set()
        msg = w.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    threading.Thread(target=loop, daemon=True).start()
    assert ready.wait(10)
    time.sleep(0.5)
    game = Win32Backend(TITLE)
    assert game.find()
    return game


def settle(action):
    messages.clear()
    action()
    time.sleep(0.4)
    return list(messages)


def point(lp):
    return lp & 0xFFFF, lp >> 16 & 0xFFFF


def test_exe_name_and_missing_window(window):
    assert win32._exe_name(window.hwnd).startswith("python")
    assert not Win32Backend("Không có cửa sổ này").find()


def test_align(window):
    window.ref = (1000, 600)
    assert window.align() and window.size_ok()
    assert window.client()[0] == 0


def test_capture(window):
    window.activate()
    time.sleep(0.3)
    width, height, data = window.capture()
    assert (width, height) == (1000, 600) and len(data) == width * height * 4
    middle = (height // 2 * width + width // 2) * 4
    assert tuple(data[middle:middle + 3]) == (0, 0, 255)  # nền đỏ, thứ tự BGR


def test_mouse(window):
    assert window.activate()
    got = settle(lambda: (window.move(300, 200), time.sleep(.1), window.mouse("left", True),
                          window.mouse("left", False), window.scroll(-2)))
    down = [m for m in got if m[0] == 0x201]
    assert len(down) == 1 and point(down[0][2]) == (300, 200)
    assert sum(m[0] == 0x202 for m in got) == 1
    wheel = [ctypes.c_short(m[1] >> 16).value for m in got if m[0] == 0x20A]
    assert sum(wheel) == -240


def test_nudge_is_relative(window):
    assert window.activate()
    window.move(300, 200)
    time.sleep(0.1)
    before, after = w.POINT(), w.POINT()
    user32.GetCursorPos(ctypes.byref(before))
    window.nudge(0, 40)
    time.sleep(0.2)
    user32.GetCursorPos(ctypes.byref(after))
    assert after.x == before.x and after.y > before.y


def test_keyboard(window):
    assert window.activate()
    got = settle(lambda: [window.key(k, d) for k in ("1", "e", "left") for d in (True, False)])
    assert [m[1] for m in got if m[0] == 0x100] == [0x31, 0x45, 0x25]
    assert [m[1] for m in got if m[0] == 0x101] == [0x31, 0x45, 0x25]


def test_coordinates_scale_and_clamp(window):
    window.ref = (500, 300)
    try:
        assert window._to_client(250, 150) == (500, 300)
        assert window._to_client(99999, -5) == (999, 0)
        x, y, _, _ = window.client()
        assert window.screen_to_ref(x + 500, y + 300) == (250, 150)
        assert window.screen_to_ref(x - 1, y) is None
    finally:
        window.ref = (1000, 600)


def test_background_messages(window):
    bg = Win32Backend(TITLE, background=True)
    bg.ref = window.ref
    assert bg.find()
    cursor, after = w.POINT(), w.POINT()
    user32.GetCursorPos(ctypes.byref(cursor))
    got = settle(lambda: (bg.move(40, 50), bg.mouse("left", True), bg.mouse("left", False),
                          bg.key("g", True), bg.key("g", False)))
    user32.GetCursorPos(ctypes.byref(after))
    assert (cursor.x, cursor.y) == (after.x, after.y)  # không chiếm chuột của người dùng
    assert any(m[0] == 0x201 and point(m[2]) == (40, 50) for m in got)
    assert [m[1] for m in got if m[0] in (0x100, 0x101)] == [0x47, 0x47]


def test_listener_records(window):
    from tdxmacro.recorder import InputListener, build_steps
    hotkeys = []
    listener = InputListener(window, hotkeys.append)
    listener.start()
    time.sleep(0.5)
    assert window.activate()
    listener.begin()
    time.sleep(0.5)
    for action in (lambda: window.key("2", True), lambda: window.key("2", False),
                   lambda: window.move(310, 220), lambda: window.mouse("left", True),
                   lambda: window.mouse("left", False)):
        action()
        time.sleep(0.05)
    window._send_key(win32.VK["f9"], 0, 0)
    window._send_key(win32.VK["f9"], 0, 2)
    time.sleep(0.3)
    listener.end()
    events, shots = listener.take()
    steps = build_steps(events)
    listener.stop()
    assert [img.shape[1::-1] for img in shots.values()] == [tuple(window.ref)]     # mỗi cú bấm chuột trái kèm một khung hình
    assert [s["type"] for s in steps] == ["key", "click"]
    assert steps[0]["key"] == "2" and (steps[1]["x"], steps[1]["y"]) == (310, 220)
    assert hotkeys == ["f9"]


def test_strip_stays_out_of_the_picture(window):
    """Dải chữ nằm trên thanh tiêu đề của game: người chơi thấy, còn ảnh chụp để macro nhìn thì không dính."""
    from PySide6.QtWidgets import QApplication

    from tdxmacro.ui.strip import Strip
    app = QApplication.instance() or QApplication([])
    if app.platformName() != "windows":
        pytest.skip("Qt đang chạy không có màn hình")
    assert window.activate() and window.align()
    time.sleep(0.3)
    before, strip = window.capture(), Strip()
    strip.follow(window)
    strip.state("Wave 12   0:45")
    strip.say("Đặt Minigunner #2")
    for _ in range(10):
        app.processEvents()
        time.sleep(0.03)
    spot, ratio = strip.geometry(), strip.devicePixelRatioF()
    assert strip.isVisible() and spot.top() >= 0 and (spot.top() + spot.height()) * ratio <= window.client()[1]
    assert window.capture() == before and window.is_foreground()
    strip.close()


def test_swap_running_exe(tmp_path):
    """Thay được file exe trong khi nó đang chạy."""
    import shutil
    import subprocess
    exe = tmp_path / "app.exe"
    shutil.copy(r"C:\Windows\System32\ping.exe", exe)
    process = subprocess.Popen([str(exe), "-n", "20", "127.0.0.1"], stdout=subprocess.DEVNULL)
    try:
        new = tmp_path / "new"
        new.write_bytes(b"new")
        updater.swap(new, exe)
        assert exe.read_bytes() == b"new"
    finally:
        process.kill()
        process.wait()


def test_stays_awake():
    """Windows chấp nhận nâng mức ưu tiên và tắt chế độ tiết kiệm CPU cho ứng dụng."""
    assert win32.stay_awake()
    assert win32.kernel32.GetPriorityClass(win32.w.HANDLE(win32.kernel32.GetCurrentProcess())) == 0x8000


def test_close_game(window):
    window.close_game()
    assert not Win32Backend(TITLE).find()


def test_launch_only_roblox(window):
    with pytest.raises(ValueError):
        window.launch("https://example.com")
