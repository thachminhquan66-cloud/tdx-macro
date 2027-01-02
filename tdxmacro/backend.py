"""Chọn lớp hệ điều hành và đổi ảnh chụp sang numpy."""
from __future__ import annotations

import sys

import cv2
import numpy as np


class NullBackend:
    """Dùng khi không phải Windows: vẫn mở và soạn được macro, không chạy được."""
    available = False
    hwnd = None
    ref = (1280, 720)
    stretch = 1.0

    def __init__(self, *_, **__):
        pass

    def find(self):
        return False

    def is_foreground(self):
        return False

    def screen_to_ref(self, x, y):
        return None


def create(title="Roblox", background=False):
    if sys.platform != "win32":
        return NullBackend()
    from .win32 import Win32Backend
    return Win32Backend(title, background)


def frame(backend) -> np.ndarray | None:
    """Ảnh BGR của cửa sổ game, luôn ở kích thước chuẩn.

    Cửa sổ không cùng tỉ lệ thì ảnh bị bóp ngang; backend.stretch cho biết bóp bao nhiêu để camera.py tính lại cho đúng.
    """
    shot = backend.capture()
    if shot is None:
        return None
    width, height, data = shot
    backend.stretch = width / height / (backend.ref[0] / backend.ref[1])
    img = np.frombuffer(data, np.uint8).reshape(height, width, 4)[:, :, :3]
    if (width, height) != tuple(backend.ref):
        return cv2.resize(img, tuple(backend.ref), interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(img)
