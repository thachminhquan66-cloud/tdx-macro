"""Ghi thao tác: phím tắt toàn cục và chuyển sự kiện thô thành các bước macro."""
from __future__ import annotations

import math
import threading
import time

from .backend import frame
from .model import KEYS, new_step

DRAG_DISTANCE = 8


def build_steps(events: list[tuple], snaps: dict | None = None, times=False) -> list:
    """Ghép cặp nhấn/nhả thành bước. times=True: trả về [(lúc bắt đầu, lúc kết thúc, bước)].

    snaps: ảnh quanh chỗ click theo thời điểm nhấn.
    Sự kiện: (t, "key", tên, nhấn?) | (t, "mouse", x, y, nút, nhấn?) | (t, "scroll", x, y, nấc)
    """
    steps, spans, prev_end = [], [], events[0][0] if events else 0
    held: dict = {}    # phím đang đè được ghi dạng key_down
    consumed = set()   # chỉ số sự kiện nhả đã gộp vào bước nhấn

    def emit(kind, start, end, **values):
        nonlocal prev_end
        steps.append(new_step(kind, delay=round(max(0.0, start - prev_end), 3), **values))
        spans.append((start, end))
        prev_end = max(prev_end, end)

    def release_of(i):
        what = events[i][1]
        ident = events[i][2] if what == "key" else events[i][4]
        for j in range(i + 1, len(events)):
            e = events[j]
            if e[1] == what and not e[-1] and (e[2] if what == "key" else e[4]) == ident:
                return j
        return None

    for i, e in enumerate(events):
        if i in consumed:
            continue
        t, what = e[0], e[1]
        if what == "scroll":
            _, _, x, y, amount = e
            last = steps[-1] if steps else None
            if (last and last["type"] == "scroll" and t - prev_end < 0.25
                    and (last["amount"] > 0) == (amount > 0) and abs(last["amount"] + amount) <= 100):
                last["amount"] += amount
                prev_end = t
            else:
                emit("scroll", t, t, x=x, y=y, amount=amount)
        elif what == "mouse" and e[-1]:
            j = release_of(i)
            end = events[j] if j is not None else e
            consumed.add(j)
            _, _, x, y, button, _ = e
            x2, y2, hold = end[2], end[3], round(end[0] - t, 3)
            if math.hypot(x2 - x, y2 - y) > DRAG_DISTANCE:
                emit("drag", t, end[0], x=x, y=y, x2=x2, y2=y2, button=button, hold=hold)
            else:
                emit("click", t, end[0], x=x, y=y, button=button, hold=hold,
                     image=(snaps or {}).get(t, ""))
        elif what == "key":
            name, down = e[2], e[3]
            if down and name not in held:
                j = release_of(i)
                between = [k for k in range(i + 1, j if j is not None else len(events))
                           if events[k][1:3] != ("key", name)]
                if j is not None and not between:
                    consumed.update(range(i + 1, j + 1))
                    emit("key", t, events[j][0], key=name, hold=round(events[j][0] - t, 3))
                else:  # phím khác/chuột xen giữa: giữ đúng thứ tự bằng cặp đè - nhả
                    held[name] = True
                    emit("key_down", t, t, key=name)
            elif not down and held.pop(name, None):
                emit("key_up", t, t, key=name)
    for name in held:  # dừng ghi khi phím còn đang đè
        emit("key_up", prev_end, prev_end, key=name)
    return [(*span, step) for span, step in zip(spans, steps)] if times else steps


class InputListener:
    """Nghe phím tắt suốt thời gian mở app; chỉ nghe chuột và lưu sự kiện trong lúc ghi."""

    def __init__(self, backend, on_hotkey):
        self.backend, self.on_hotkey = backend, on_hotkey
        self.recording = False
        self.entering = False           # chưa vào trận: phím E có thể là bỏ phiếu map nên cũng chụp hình lại
        self._events: list[tuple] = []
        self._shots: dict = {}          # lúc bấm chuột trái -> khung hình ngay trước cú bấm
        self._busy = math.inf           # lúc của cú bấm đang chụp hình dở
        self._lock = threading.Lock()
        self._down: set = set()
        self._typing = False            # đang gõ chat
        self._keyboard = self._mouse = None

    def start(self):
        from pynput import keyboard
        self._keyboard = keyboard.Listener(on_press=lambda k: self._key(k, True),
                                           on_release=lambda k: self._key(k, False))
        self._keyboard.daemon = True
        self._keyboard.start()

    def stop(self):
        for listener in (self._keyboard, self._mouse):
            if listener:
                listener.stop()

    def begin(self):
        from pynput import mouse
        with self._lock:
            self._events, self._down, self._shots, self._busy = [], set(), {}, math.inf
        self._typing, self.recording = False, True
        self._mouse = mouse.Listener(on_click=self._click, on_scroll=self._scroll)
        self._mouse.daemon = True
        self._mouse.start()

    def end(self):
        self.recording = False
        if self._mouse:
            self._mouse.stop()
            self._mouse = None

    def take(self, before=math.inf) -> tuple[list, dict]:
        """Lấy ra (sự kiện, khung hình lúc bấm chuột trái) đã xảy ra tới thời điểm `before`."""
        with self._lock:
            before = min(before, self._busy - 1e-6)     # cú bấm chưa kịp có hình thì để lần sau
            events = [e for e in self._events if e[0] <= before]
            self._events = self._events[len(events):]
            shots = {t: img for t, img in self._shots.items() if t <= before}
            self._shots = {t: img for t, img in self._shots.items() if t > before}
        return events, shots

    @staticmethod
    def _name(key):
        vk = getattr(key, "vk", None) or getattr(getattr(key, "value", None), "vk", None)
        try:
            from .win32 import VK_NAMES
        except (ImportError, AttributeError):
            return getattr(key, "name", None) or getattr(key, "char", None)
        return VK_NAMES.get(vk)

    def _add(self, *event, shoot=False):
        with self._lock:
            now = time.perf_counter()
            self._events.append((now, *event))
            if shoot:
                self._busy = now
        if shoot:
            img = None
            try:
                img = frame(self.backend)
            finally:
                with self._lock:
                    self._busy = math.inf
                    if img is not None:
                        self._shots[now] = img

    def _key(self, key, down):
        name = self._name(key)
        if name in ("f9", "f10"):
            if down and name not in self._down:
                self.on_hotkey(name)
            (self._down.add if down else self._down.discard)(name)
            return
        if not self.recording:
            return
        if down and getattr(key, "char", None) == "/" and self.backend.is_foreground():
            self._typing = True     # "/" mở khung chat của Roblox: chữ gõ sau đó không phải thao tác chơi
        if down and self._typing:
            self._typing = name not in ("enter", "esc")
            return
        if name not in KEYS:
            return
        if down:
            if name in self._down or not self.backend.is_foreground():
                return  # bỏ phím tự lặp và phím gõ ở cửa sổ khác
            self._down.add(name)
        elif name in self._down:
            self._down.discard(name)
        else:
            return
        self._add("key", name, down, shoot=down and self.entering and name == "e")

    def _point(self, x, y):
        return self.backend.screen_to_ref(x, y) if self.backend.is_foreground() else None

    def _click(self, x, y, button, pressed):
        if not self.recording or button.name not in ("left", "right", "middle"):
            return
        ident = ("mouse", button.name)
        if pressed:
            point = self._point(x, y)
            if not point:
                return
            self._typing = False
            self._down.add(ident)
            self._last = point
        elif ident in self._down:
            self._down.discard(ident)
            point = self._point(x, y) or self._last
        else:
            return
        self._add("mouse", *point, button.name, pressed, shoot=pressed and button.name == "left")

    def _scroll(self, x, y, dx, dy):
        point = self._point(x, y) if self.recording else None
        if point and dy:
            self._add("scroll", *point, int(dy))
