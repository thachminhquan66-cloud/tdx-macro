"""Dải chữ nằm trên thanh tiêu đề của Roblox: cho thấy macro đang nhìn thấy gì mà không che game."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

TALL = 20       # thanh tiêu đề thấp hơn mức này (pixel) thì coi như không có


class Strip(QLabel):
    def __init__(self):
        # Không nhận chuột, không cướp focus: người chơi vẫn kéo được cửa sổ game bên dưới.
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setObjectName("strip")
        self._state = self._last = ""

    def follow(self, game):
        """Hiện lên đúng thanh tiêu đề. Không có thanh tiêu đề thì thôi, vì nằm trong vùng game sẽ lọt vào ảnh chụp."""
        try:
            x, y, width, _ = game.client()
        except (AttributeError, OSError):
            return
        ratio = self.devicePixelRatioF()
        if y < TALL or width < 600:
            self.hide()
            return
        height = min(y - 2, 30)
        self.setGeometry(round((x + 110) / ratio), round((y - height - 1) / ratio), round((width - 270) / ratio),
                         round(height / ratio))
        self.show()

    def state(self, text):
        self._state = text
        self._draw()

    def say(self, text):
        self._last = text
        self._draw()

    def _draw(self):
        text = "   ·   ".join(filter(None, (self._state, self._last)))
        self.setText(self.fontMetrics().elidedText(text, Qt.ElideRight, max(50, self.width() - 16)))
