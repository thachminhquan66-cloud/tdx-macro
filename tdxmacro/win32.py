"""Lớp giao tiếp Windows: tìm/căn cửa sổ, chụp màn hình, gửi chuột và phím.

Chỉ dùng API cửa sổ và input công khai của user32/gdi32. Không mở tiến trình game để đọc/ghi bộ
nhớ, không inject: handle duy nhất được mở là PROCESS_QUERY_LIMITED_INFORMATION để lấy tên file exe.
Mọi toạ độ nhận vào là toạ độ trong cửa sổ chuẩn (self.ref), được quy đổi ra kích thước thật.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import time
from ctypes import wintypes as w

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t
EnumProc = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("mouseData", w.DWORD), ("dwFlags", w.DWORD),
                ("time", w.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD), ("time", w.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", w.DWORD), ("u", _INPUTUNION)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", w.DWORD), ("biWidth", w.LONG), ("biHeight", w.LONG),
                ("biPlanes", w.WORD), ("biBitCount", w.WORD), ("biCompression", w.DWORD),
                ("biSizeImage", w.DWORD), ("biXPelsPerMeter", w.LONG), ("biYPelsPerMeter", w.LONG),
                ("biClrUsed", w.DWORD), ("biClrImportant", w.DWORD)]


def _sig(dll, name, res, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = res, args


for _name, _res, *_args in (
    ("EnumWindows", w.BOOL, EnumProc, w.LPARAM),
    ("IsWindow", w.BOOL, w.HWND),
    ("IsWindowVisible", w.BOOL, w.HWND),
    ("IsIconic", w.BOOL, w.HWND),
    ("IsZoomed", w.BOOL, w.HWND),
    ("GetWindowTextW", ctypes.c_int, w.HWND, w.LPWSTR, ctypes.c_int),
    ("GetWindowThreadProcessId", w.DWORD, w.HWND, ctypes.POINTER(w.DWORD)),
    ("GetClientRect", w.BOOL, w.HWND, ctypes.POINTER(w.RECT)),
    ("GetWindowRect", w.BOOL, w.HWND, ctypes.POINTER(w.RECT)),
    ("ClientToScreen", w.BOOL, w.HWND, ctypes.POINTER(w.POINT)),
    ("SetWindowPos", w.BOOL, w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
     ctypes.c_int, w.UINT),
    ("ShowWindow", w.BOOL, w.HWND, ctypes.c_int),
    ("GetForegroundWindow", w.HWND),
    ("SetForegroundWindow", w.BOOL, w.HWND),
    ("SetCursorPos", w.BOOL, ctypes.c_int, ctypes.c_int),
    ("SendInput", w.UINT, w.UINT, ctypes.POINTER(INPUT), ctypes.c_int),
    ("PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM),
    ("MapVirtualKeyW", w.UINT, w.UINT, w.UINT),
    ("GetSystemMetrics", ctypes.c_int, ctypes.c_int),
    ("GetDC", w.HDC, w.HWND),
    ("ReleaseDC", ctypes.c_int, w.HWND, w.HDC),
    ("PrintWindow", w.BOOL, w.HWND, w.HDC, w.UINT),
):
    _sig(user32, _name, _res, *_args)
for _name, _res, *_args in (
    ("CreateCompatibleDC", w.HDC, w.HDC),
    ("CreateCompatibleBitmap", w.HBITMAP, w.HDC, ctypes.c_int, ctypes.c_int),
    ("SelectObject", w.HGDIOBJ, w.HDC, w.HGDIOBJ),
    ("BitBlt", w.BOOL, w.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HDC,
     ctypes.c_int, ctypes.c_int, w.DWORD),
    ("GetDIBits", ctypes.c_int, w.HDC, w.HBITMAP, w.UINT, w.UINT, ctypes.c_void_p,
     ctypes.c_void_p, w.UINT),
    ("DeleteObject", w.BOOL, w.HGDIOBJ),
    ("DeleteDC", w.BOOL, w.HDC),
):
    _sig(gdi32, _name, _res, *_args)
_sig(kernel32, "GetCurrentProcess", w.HANDLE)
_sig(kernel32, "SetPriorityClass", w.BOOL, w.HANDLE, w.DWORD)
_sig(kernel32, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
_sig(kernel32, "CloseHandle", w.BOOL, w.HANDLE)
_sig(kernel32, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR,
     ctypes.POINTER(w.DWORD))

VK = {"space": 0x20, "enter": 0x0D, "esc": 0x1B, "tab": 0x09, "backspace": 0x08, "delete": 0x2E,
      "shift": 0x10, "ctrl": 0x11, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28}
VK.update({c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"})
VK.update({f"f{i}": 0x6F + i for i in range(1, 13)})
VK_NAMES = {v: k for k, v in VK.items()}
VK_NAMES.update({0xA0: "shift", 0xA1: "shift", 0xA2: "ctrl", 0xA3: "ctrl"})
EXTENDED = {"left", "right", "up", "down", "delete"}

_MOUSE_FLAGS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
# (thông điệp nhấn, thông điệp nhả, cờ MK_*)
_MOUSE_MSGS = {"left": (0x0201, 0x0202, 1), "right": (0x0204, 0x0205, 2), "middle": (0x0207, 0x0208, 16)}
WM_MOUSEMOVE, WM_MOUSEWHEEL, WM_KEYDOWN, WM_KEYUP, WM_CLOSE = 0x0200, 0x020A, 0x0100, 0x0101, 0x0010


def _exe_name(hwnd) -> str:
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
        ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        return os.path.basename(buf.value).lower() if ok else ""
    finally:
        kernel32.CloseHandle(handle)


class _Throttling(ctypes.Structure):
    _fields_ = [("version", w.ULONG), ("control", w.ULONG), ("state", w.ULONG)]


def stay_awake() -> bool:
    """Xin Windows đừng bóp CPU khi ứng dụng nằm sau Roblox. True nếu được.

    Mức ưu tiên chỉ hơn thường một bậc, và phần đọc chữ chỉ dùng một nhân nên game không bị giành hết CPU.
    """
    me = kernel32.GetCurrentProcess()
    raised = kernel32.SetPriorityClass(me, 0x8000)      # ABOVE_NORMAL_PRIORITY_CLASS
    off = _Throttling(1, 1, 0)      # tắt chế độ tiết kiệm (EcoQoS) mà Windows 11 áp lên cửa sổ nằm sau
    try:
        kernel32.SetProcessInformation(w.HANDLE(me), 4, ctypes.byref(off), ctypes.sizeof(off))
    except AttributeError:          # Windows quá cũ thì không có chế độ này
        pass
    return bool(raised)


class Win32Backend:
    available = True

    def __init__(self, title="Roblox", background=False):
        self.title, self.background = title, background
        self.stay_awake = stay_awake
        self.ref = (1280, 720)
        self.stretch = 1.0      # xem backend.frame
        self.hwnd = None
        self._pos = (0, 0)      # vị trí chuột ảo khi chạy ngầm
        self._buttons = 0

    # ---------------------------------------------------------------- cửa sổ
    def find(self) -> bool:
        if self.hwnd and user32.IsWindow(self.hwnd):
            return True
        found = []

        def each(hwnd, _):
            if user32.IsWindowVisible(hwnd):
                buf = ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(hwnd, buf, 256)
                if buf.value.strip().lower() == self.title.lower():
                    found.append(hwnd)
            return True

        user32.EnumWindows(EnumProc(each), 0)
        # Thư mục Explorer tên "Roblox" cũng trùng tiêu đề, nên với tên mặc định phải đúng exe.
        if self.title.lower() == "roblox":
            found = [h for h in found if _exe_name(h).startswith("roblox")]
        self.hwnd = found[0] if found else None
        return self.hwnd is not None

    def client(self) -> tuple[int, int, int, int]:
        """(x, y, rộng, cao) của vùng vẽ game trên màn hình."""
        rect, point = w.RECT(), w.POINT()
        user32.GetClientRect(self.hwnd, ctypes.byref(rect))
        user32.ClientToScreen(self.hwnd, ctypes.byref(point))
        return point.x, point.y, rect.right, rect.bottom

    def align(self) -> bool:
        """Đưa cửa sổ về góc trên trái với vùng vẽ đúng kích thước chuẩn."""
        if user32.IsIconic(self.hwnd) or user32.IsZoomed(self.hwnd):
            user32.ShowWindow(self.hwnd, 9)  # SW_RESTORE
            time.sleep(0.3)
        for _ in range(3):
            outer = w.RECT()
            user32.GetWindowRect(self.hwnd, ctypes.byref(outer))
            cx, cy, cw, ch = self.client()
            width = self.ref[0] + (outer.right - outer.left) - cw
            height = self.ref[1] + (outer.bottom - outer.top) - ch
            # Lùi trái phần viền trong suốt để vùng vẽ bắt đầu đúng x = 0.
            user32.SetWindowPos(self.hwnd, None, outer.left - cx, 0, width, height, 0x0004 | 0x0010)
            time.sleep(0.15)
            if self.size_ok():
                return True
        return False

    def size_ok(self) -> bool:
        return self.client()[2:] == self.ref

    def is_foreground(self) -> bool:
        return bool(self.hwnd) and user32.GetForegroundWindow() == self.hwnd

    def activate(self) -> bool:
        if self.is_foreground():
            return True
        if user32.IsIconic(self.hwnd):
            user32.ShowWindow(self.hwnd, 9)
        if not user32.SetForegroundWindow(self.hwnd):
            # Windows chỉ cho đổi cửa sổ sau khi tiến trình này vừa có input. F15 không có tác dụng gì.
            self._send_key(0x7E, 0, 0)
            self._send_key(0x7E, 0, 0x0002)
            user32.SetForegroundWindow(self.hwnd)
        time.sleep(0.1)
        return self.is_foreground()

    def screen_to_ref(self, x: int, y: int):
        cx, cy, cw, ch = self.client()
        if not (cw and ch and cx <= x < cx + cw and cy <= y < cy + ch):
            return None
        return (x - cx) * self.ref[0] // cw, (y - cy) * self.ref[1] // ch

    def _to_client(self, x, y):
        _, _, cw, ch = self.client()
        # Luôn kẹp trong vùng game, macro không thể click ra ngoài cửa sổ.
        return (min(max(x * cw // self.ref[0], 0), max(cw - 1, 0)),
                min(max(y * ch // self.ref[1], 0), max(ch - 1, 0)))

    # ---------------------------------------------------------------- chụp màn hình
    def capture(self):
        """(rộng, cao, bytes BGRA) của vùng vẽ, hoặc None."""
        x, y, width, height = self.client()
        if width <= 0 or height <= 0 or user32.IsIconic(self.hwnd):
            return None
        screen = user32.GetDC(None)
        mem = gdi32.CreateCompatibleDC(screen)
        bmp = gdi32.CreateCompatibleBitmap(screen, width, height)
        old = gdi32.SelectObject(mem, bmp)
        try:
            if self.background:  # lấy được cả khi cửa sổ bị che; 3 = CLIENTONLY | RENDERFULLCONTENT
                ok = user32.PrintWindow(self.hwnd, mem, 3)
            else:
                ok = gdi32.BitBlt(mem, 0, 0, width, height, screen, x, y, 0x00CC0020)
            gdi32.SelectObject(mem, old)
            if not ok:
                return None
            head = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32)
            buf = ctypes.create_string_buffer(width * height * 4)
            lines = gdi32.GetDIBits(mem, bmp, 0, height, buf, ctypes.byref(head), 0)
            return (width, height, buf.raw) if lines == height else None
        finally:
            gdi32.DeleteObject(bmp)
            gdi32.DeleteDC(mem)
            user32.ReleaseDC(None, screen)

    # ---------------------------------------------------------------- chuột & phím
    def _send(self, item: INPUT) -> None:
        if user32.SendInput(1, ctypes.byref(item), ctypes.sizeof(INPUT)) != 1:
            raise OSError("Windows từ chối thao tác giả lập. Nếu Roblox đang chạy bằng quyền "
                          "Administrator, hãy mở lại Roblox ở quyền thường.")

    def _send_mouse(self, flags, dx=0, dy=0, data=0):
        item = INPUT(0)
        item.u.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)
        self._send(item)

    def _move_absolute(self, x, y):
        left, top, width, height = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
        # Giữa pixel cần tới, trên thang 0-65535 của toàn bộ màn hình ảo.
        self._send_mouse(0x0001 | 0x8000 | 0x4000, ((x - left) * 2 + 1) * 32768 // width,
                         ((y - top) * 2 + 1) * 32768 // height)

    def _send_key(self, vk, scan, flags):
        item = INPUT(1)
        item.u.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
        self._send(item)

    def _post(self, msg, wparam, lparam):
        if not user32.PostMessageW(self.hwnd, msg, wparam, lparam):
            raise OSError("Không gửi được thao tác tới cửa sổ Roblox")

    @staticmethod
    def _pack(x, y):
        return ((y & 0xFFFF) << 16) | (x & 0xFFFF)

    def move(self, x, y):
        cx, cy = self._to_client(x, y)
        self._pos = (cx, cy)
        if self.background:
            self._post(WM_MOUSEMOVE, self._buttons, self._pack(cx, cy))
            return
        ox, oy, _, _ = self.client()
        # Game cần sự kiện di chuyển thật mới cập nhật vị trí, nên nhích qua 1px rồi về đúng chỗ.
        # Dùng toạ độ tuyệt đối vì di chuyển tương đối bị gia tốc chuột của Windows làm lệch.
        self._move_absolute(ox + cx + (1 if cx == 0 else -1), oy + cy)
        self._move_absolute(ox + cx, oy + cy)
        user32.SetCursorPos(ox + cx, oy + cy)

    def nudge(self, dx, dy):
        """Di chuyển tương đối, dùng khi game khoá con trỏ để xoay camera."""
        self._send_mouse(0x0001, dx, dy)

    def mouse(self, button: str, down: bool):
        if self.background:
            msg_down, msg_up, flag = _MOUSE_MSGS[button]
            self._buttons = self._buttons | flag if down else self._buttons & ~flag
            self._post(msg_down if down else msg_up, self._buttons, self._pack(*self._pos))
        else:
            self._send_mouse(_MOUSE_FLAGS[button][0 if down else 1])

    def scroll(self, notches: int):
        if self.background:
            ox, oy, _, _ = self.client()
            self._post(WM_MOUSEWHEEL, ((notches * 120) & 0xFFFF) << 16,
                       self._pack(ox + self._pos[0], oy + self._pos[1]))
        else:
            self._send_mouse(0x0800, data=notches * 120)

    def key(self, name: str, down: bool):
        vk = VK[name]
        scan = user32.MapVirtualKeyW(vk, 0)
        ext = name in EXTENDED
        if self.background:
            lparam = 1 | (scan << 16) | (int(ext) << 24) | (0 if down else 0xC0000000)
            self._post(WM_KEYDOWN if down else WM_KEYUP, vk,
                       ctypes.c_ssize_t(lparam).value)
        else:  # gửi scancode vì game đọc scancode chứ không đọc mã phím ảo
            self._send_key(vk, scan, 0x0008 | (0x0001 if ext else 0) | (0 if down else 0x0002))

    # ---------------------------------------------------------------- đóng / mở lại game
    def close_game(self) -> None:
        if not self.find():
            return
        pid = w.DWORD()
        user32.GetWindowThreadProcessId(self.hwnd, ctypes.byref(pid))
        user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
        for _ in range(50):
            if not user32.IsWindow(self.hwnd):
                break
            time.sleep(0.2)
        else:
            subprocess.run(["taskkill", "/PID", str(pid.value), "/F"], capture_output=True,
                           creationflags=0x08000000)
        self.hwnd = None

    def launch(self, uri: str) -> None:
        if not uri.startswith("roblox://"):
            raise ValueError("Chỉ được mở liên kết roblox://")
        os.startfile(uri)
