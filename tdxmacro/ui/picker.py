"""Chọn điểm / vùng / ảnh mẫu trên ảnh chụp cửa sổ game."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel,
                               QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .. import vision


def to_pixmap(img: np.ndarray) -> QPixmap:
    img = np.ascontiguousarray(img)
    h, w = img.shape[:2]
    return QPixmap.fromImage(QImage(img.data, w, h, w * 3, QImage.Format_BGR888).copy())


class Canvas(QWidget):
    changed = Signal()

    def __init__(self, mode, parent=None):
        super().__init__(parent)
        self.mode = mode
        self.pixmap = None
        self.points: list[QPoint] = []
        self.rect_ = QRect()
        self._start = None
        self._cursor = QPoint(-1, -1)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)

    def set_image(self, img):
        self.pixmap = to_pixmap(img)
        self.setFixedSize(self.pixmap.size())
        self.update()

    def _inside(self, pos):
        p = pos.toPoint()
        return QPoint(min(max(p.x(), 0), self.width() - 1), min(max(p.y(), 0), self.height() - 1))

    def mousePressEvent(self, e):
        if self.pixmap is None:
            return
        p = self._inside(e.position())
        if self.mode == "points":
            if e.button() == Qt.RightButton:
                self.points = self.points[:-1]
            else:
                self.points.append(p)
        elif self.mode == "point":
            self.points = [p]
        else:
            self._start, self.rect_ = p, QRect()
        self.changed.emit()
        self.update()

    def mouseMoveEvent(self, e):
        self._cursor = self._inside(e.position())
        if self._start is not None:
            self.rect_ = QRect(self._start, self._cursor).normalized()
            self.changed.emit()
        self.update()

    def mouseReleaseEvent(self, _):
        self._start = None

    def paintEvent(self, _):
        if self.pixmap is None:
            return
        q = QPainter(self)
        q.drawPixmap(0, 0, self.pixmap)
        q.setPen(QPen(QColor(255, 255, 255, 90)))
        q.drawLine(self._cursor.x(), 0, self._cursor.x(), self.height())
        q.drawLine(0, self._cursor.y(), self.width(), self._cursor.y())
        q.setPen(QPen(QColor("#f0a63a"), 2))
        if not self.rect_.isNull():
            q.setBrush(QColor(240, 166, 58, 50))
            q.drawRect(self.rect_)
        for i, p in enumerate(self.points, 1):
            q.setBrush(QColor(240, 166, 58, 120))
            q.drawEllipse(p, 7, 7)
            if self.mode == "points":
                q.drawText(p + QPoint(11, 5), str(i))


HELP = {
    "point": "Click vào vị trí cần chọn.",
    "points": "Click lần lượt từng điểm. Chuột phải để bỏ điểm cuối.",
    "region": "Kéo chuột để khoanh vùng. Nên khoanh sát con số, không lấy ký hiệu $ hay icon.",
    "image": "Kéo chuột khoanh phần đặc trưng của nút, ví dụ dòng chữ trên nút.",
}


class Picker(QDialog):
    """capture() trả về ảnh BGR cỡ chuẩn hoặc ném lỗi kèm lời giải thích. Có picture thì chọn trên ảnh đó, không chụp game."""

    def __init__(self, mode, capture, size, parent=None, points=(), picture=None):
        super().__init__(parent)
        self.mode, self.capture, self.size_ = mode, capture, size
        self.img = None
        self.setWindowTitle("Chọn trên ảnh chụp game" if picture is None else "Chọn trên ảnh bản đồ")
        self.canvas = Canvas(mode)
        self.canvas.points = [QPoint(*p) for p in points]
        area = QScrollArea()
        area.setWidget(self.canvas)
        area.setAlignment(Qt.AlignCenter)
        self.status = QLabel()
        again, load = QPushButton("Chụp lại"), QPushButton("Mở ảnh có sẵn…")
        again.clicked.connect(self.shoot)
        load.clicked.connect(self.load)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Ok).setText("Dùng lựa chọn này")
        box.button(QDialogButtonBox.Cancel).setText("Huỷ")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        self.ok = box.button(QDialogButtonBox.Ok)
        row = QHBoxLayout()
        for widget in (again, load) if picture is None else ():
            row.addWidget(widget)
        row.addWidget(self.status)
        row.addStretch()
        row.addWidget(box)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(HELP[mode]))
        lay.addWidget(area)
        lay.addLayout(row)
        self.resize(1330, 840)
        self.canvas.changed.connect(self._refresh)
        if picture is None:
            self.shoot()
        else:
            self._set(picture)
            self._refresh()

    def shoot(self):
        try:
            self._set(self.capture())
        except Exception as e:
            self.status.setText(f"Chưa chụp được: {e}")
        self._refresh(keep_status=self.img is None)

    def load(self):
        path, _ = QFileDialog.getOpenFileName(self, "Mở ảnh chụp game", "", "Ảnh (*.png *.jpg *.jpeg *.bmp)")
        if not path:
            return
        import cv2
        img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            QMessageBox.warning(self, "TDX Macro", "Không đọc được ảnh này.")
            return
        self._set(cv2.resize(img, self.size_) if (img.shape[1], img.shape[0]) != self.size_ else img)
        self._refresh()

    def _set(self, img):
        self.img = img
        self.canvas.set_image(img)

    def region(self):
        r = self.canvas.rect_
        return [r.x(), r.y(), r.width(), r.height()]

    def points(self):
        return [[p.x(), p.y()] for p in self.canvas.points]

    def image(self):
        return vision.encode_image(vision.crop(self.img, self.region()))

    def _refresh(self, keep_status=False):
        if self.mode in ("point", "points"):
            ready = bool(self.canvas.points)
            text = ", ".join(f"({x}, {y})" for x, y in self.points()[-4:])
        else:
            x, y, w, h = self.region()
            ready = w >= 6 and h >= 6
            text = f"({x}, {y}) cỡ {w}×{h}" if ready else ""
            if ready and self.mode == "image" and self.img is not None \
                    and vision.is_flat(vision.crop(self.img, self.region())):
                ready, text = False, "Vùng này chỉ có một màu, hãy chọn phần có chữ hoặc hình"
        self.ok.setEnabled(ready and self.img is not None)
        if not keep_status:
            self.status.setText(text)
