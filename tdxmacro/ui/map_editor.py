"""Tab Bản đồ: chấm chỗ đặt trụ lên ảnh chụp map, xếp thứ tự và hẹn giờ cho từng bước.

MapCanvas chỉ vẽ và nhận chuột. MapEditor giữ phần đang chọn và sửa macro qua cửa sổ chính, nên mọi thay đổi đều được lưu
ngay và hoàn tác được bằng Ctrl+Z.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QMenu,
                               QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import compass, model, plan, vision
from ..camera import to_standard
from ..compass import DIRECTIONS, REF, Compass
from .forms import FormDialog, hint_label
from .picker import to_pixmap

COLORS = ("#f0a63a", "#5aa9ff", "#5fd08a", "#ff7d7a", "#b79bff", "#45d0dc")     # màu của từng ô trụ
START = "Bấm “Tạo mới” ở góc dưới bên trái, ghi tên map và độ khó, rồi chấm trụ lên ảnh của map đó"
EMPTY = ("Chưa có ảnh bản đồ\n\n1.  Mở game, vào một trận của map này\n2.  Bấm “Chụp map”, macro tự kéo camera nhìn từ trên "
         "xuống rồi chụp\n3.  Chọn một ô trụ ở bên phải rồi click lên bản đồ\n\nHoặc nhấn F9 và chơi thắng một trận, macro tự "
         "chấm các trụ lên đây")
HELP = ("Phím 1-6 cầm trụ, click để đặt, kéo để dời. E / R nâng trụ đang chọn, Delete bỏ. Lăn chuột phóng to, F xem cả map.")


@dataclass
class Mark:
    """Một trụ trên bản đồ."""
    name: str
    x: float
    y: float
    slot: str
    number: int         # thứ tự đặt
    levels: str = ""    # cấp sau khi làm hết kế hoạch, ví dụ "3-1"
    enabled: bool = True

    @property
    def color(self) -> QColor:
        color = QColor(COLORS[int(self.slot) - 1] if self.slot in model.SLOTS else "#c8ced8")
        color.setAlpha(255 if self.enabled else 110)
        return color


def draw_mark(q: QPainter, at: QPointF, mark: Mark, radius: float, chosen=False):
    q.setPen(QPen(QColor("#ffffff" if chosen else "#14171c"), 2.5 if chosen else 1.5))
    q.setBrush(mark.color)
    q.drawEllipse(at, radius, radius)
    font = q.font()
    font.setPixelSize(round(radius * (1.15 if mark.number < 100 else .9)))
    font.setBold(True)
    q.setFont(font)
    q.setPen(QColor("#14171c"))
    q.drawText(QRectF(at.x() - 2 * radius, at.y() - radius, 4 * radius, 2 * radius), Qt.AlignCenter, str(mark.number or ""))


def _icon(mark: Mark, size=18) -> QIcon:
    """Chấm tròn giống trên bản đồ, để nhìn hàng đợi biết ngay là trụ nào."""
    picture = QPixmap(2 * size, 2 * size)
    picture.setDevicePixelRatio(2)
    picture.fill(Qt.transparent)
    q = QPainter(picture)
    q.setRenderHint(QPainter.Antialiasing)
    draw_mark(q, QPointF(size / 2, size / 2), mark, size / 2 - 1 if mark.number else size / 5)
    q.end()
    icon = QIcon(picture)
    icon.addPixmap(picture, QIcon.Selected)     # không thì dòng đang chọn bị Qt phủ màu lên chấm
    return icon


class MapCanvas(QWidget):
    """Ảnh bản đồ và các trụ. Toạ độ phát ra là pixel của ảnh chuẩn."""
    tapped = Signal(float, float)               # click vào chỗ trống
    chosen = Signal(str)                        # bấm vào một trụ
    opened = Signal(str)                        # nhấp đúp vào một trụ
    dragged = Signal(str, float, float, bool)   # kéo một trụ tới (x, y), True khi đã thả
    turned = Signal(object)                     # la bàn sau khi kéo tâm hoặc mũi Bắc
    hovered = Signal(object)                    # (x, y) dưới con trỏ, None khi ra ngoài

    RADIUS = 11
    ROSE = .42          # bán kính la bàn, tính theo chiều cao ảnh

    def __init__(self, parent=None):
        super().__init__(parent)
        self.picture: QPixmap | None = None
        self.marks: list[Mark] = []
        self.selected, self.held = "", ""       # tên trụ đang chọn, ô trụ đang cầm
        self.hint = START                       # chữ hiện khi chưa có ảnh và chưa có trụ nào
        self.compass, self.rose = Compass(), False
        self.matrix = None                      # phép dời đang xem thử lúc căn lại
        self.on_key = lambda event: False
        self.zoom, self.shift, self.fitted = 1.0, QPointF(), True
        self._from = self._grab = self._cursor = None
        self._moved = False
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(320, 200)

    # ---------------------------------------------------------------- toạ độ
    def to_widget(self, x, y) -> QPointF:
        return QPointF(x * self.zoom + self.shift.x(), y * self.zoom + self.shift.y())

    def to_map(self, pos) -> tuple[float, float]:
        return (pos.x() - self.shift.x()) / self.zoom, (pos.y() - self.shift.y()) / self.zoom

    def place_of(self, mark) -> QPointF:
        x, y = (mark.x, mark.y) if self.matrix is None else compass.project(self.matrix, mark.x, mark.y)
        return self.to_widget(x, y)

    def fit(self):
        """Thu phóng vừa khung, gồm cả những trụ nằm ngoài ảnh."""
        xs, ys = [0, REF[0]] + [m.x for m in self.marks], [0, REF[1]] + [m.y for m in self.marks]
        wide, tall, edge = max(xs) - min(xs), max(ys) - min(ys), 2 if wide_enough(self.marks) else 24
        self.zoom = max(.02, min((self.width() - 2 * edge) / wide, (self.height() - 2 * edge) / tall))
        self.shift = QPointF(self.width() / 2 - (min(xs) + max(xs)) / 2 * self.zoom,
                             self.height() / 2 - (min(ys) + max(ys)) / 2 * self.zoom)
        self.fitted = True
        self.update()

    def resizeEvent(self, _):
        if self.fitted:
            self.fit()

    # ---------------------------------------------------------------- chuột và phím
    def _mark_at(self, pos) -> Mark | None:
        near = [(math.dist((pos.x(), pos.y()), (p.x(), p.y())), i) for i, p in enumerate(map(self.place_of, self.marks))]
        away, i = min(near, default=(99, 0))
        return self.marks[i] if away <= self.RADIUS + 3 else None

    def _handle_at(self, pos) -> str:
        """Phần của la bàn nằm dưới con trỏ: tâm hay mũi Bắc."""
        if self.rose and self.matrix is None:
            for name, distance in (("north", self.ROSE), ("origin", 0)):
                u, v = self.compass.point(0, distance)
                spot = self.to_widget(u * REF[0], v * REF[1])
                if math.dist((pos.x(), pos.y()), (spot.x(), spot.y())) <= 12:
                    return name
        return ""

    def mousePressEvent(self, e):
        self.setFocus()
        pos = e.position()
        self._from, self._moved, self._grab = pos, False, None
        if e.button() in (Qt.RightButton, Qt.MiddleButton):
            self._grab = ("pan", QPointF(self.shift))
        elif e.button() == Qt.LeftButton and (self.picture is not None or self.marks):
            mark, handle = self._mark_at(pos), self._handle_at(pos)
            if mark:
                spot = self.place_of(mark)
                self._grab = ("mark", mark.name, spot - pos)
                self.chosen.emit(mark.name)
            else:
                self._grab = ("compass", handle) if handle else ("map", QPointF(self.shift))

    def mouseMoveEvent(self, e):
        pos = self._cursor = e.position()
        x, y = self.to_map(pos)
        if self._grab and (self._moved or (pos - self._from).manhattanLength() >= 5):
            self._moved, kind = True, self._grab[0]
            if kind == "mark":
                self.dragged.emit(self._grab[1], *self.to_map(pos + self._grab[2]), False)
            elif kind == "compass":
                u, v = x / REF[0], y / REF[1]
                self.compass = (replace(self.compass, u=u, v=v) if self._grab[1] == "origin" else
                                replace(self.compass, north=replace(self.compass, north=0.0).polar(u, v)[0]))
            else:
                self.shift, self.fitted = self._grab[1] + pos - self._from, False
        over = self._mark_at(pos) or self._handle_at(pos)
        self.setCursor(Qt.ClosedHandCursor if self._moved and self._grab and self._grab[0] in ("pan", "map") else
                       Qt.PointingHandCursor if over else Qt.CrossCursor if self.held else Qt.ArrowCursor)
        self.hovered.emit((x, y) if 0 <= x < REF[0] and 0 <= y < REF[1] else None)
        self.update()

    def mouseReleaseEvent(self, e):
        grab, moved, self._grab, self._moved = self._grab, self._moved, None, False
        if not grab:
            return
        if grab[0] == "mark" and moved:
            self.dragged.emit(grab[1], *self.to_map(e.position() + grab[2]), True)
        elif grab[0] == "compass" and moved:
            self.turned.emit(self.compass)
        elif grab[0] == "map" and not moved:
            x, y = self.to_map(e.position())
            if 0 <= x < REF[0] and 0 <= y < REF[1]:
                self.tapped.emit(x, y)
        self.update()

    def mouseDoubleClickEvent(self, e):
        mark = self._mark_at(e.position())
        if mark and e.button() == Qt.LeftButton:
            self.opened.emit(mark.name)
        else:       # bấm nhanh hai lần để đặt hai trụ thì vẫn tính là hai cú click
            self.mousePressEvent(e)

    def leaveEvent(self, _):
        self._cursor = None
        self.hovered.emit(None)
        self.update()

    def wheelEvent(self, e):
        pos, old = e.position(), self.zoom
        self.zoom = min(max(old * 1.15 ** (e.angleDelta().y() / 120), .1), 8)
        self.shift = pos - (pos - self.shift) * (self.zoom / old)       # chỗ dưới con trỏ đứng yên
        self.fitted = False
        self.update()

    def keyPressEvent(self, e):
        if not self.on_key(e):
            super().keyPressEvent(e)

    # ---------------------------------------------------------------- vẽ
    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        q.fillRect(self.rect(), QColor("#0f1216"))
        board = QRectF(self.to_widget(0, 0), QSize(*REF) * self.zoom)
        if self.picture is not None:
            q.drawPixmap(board, self.picture, QRectF(self.picture.rect()))
        elif not self.marks:
            q.setPen(QColor("#8d97a5"))
            q.drawText(self.rect().adjusted(20, 10, -20, -10), Qt.AlignCenter | Qt.TextWordWrap, self.hint)
            return
        q.setPen(QPen(QColor("#343c49"), 1))
        q.setBrush(Qt.NoBrush)
        q.drawRect(board)
        if self.held:
            self._draw_hud(q)
        if self.rose:
            self._draw_rose(q)
        for mark in sorted(self.marks, key=lambda m: m.name == self.selected):
            self._draw_mark(q, mark)
        if self.held and self._cursor and not self._grab and not self._mark_at(self._cursor):
            q.setOpacity(.6)
            draw_mark(q, self._cursor, Mark("", 0, 0, self.held, 0), self.RADIUS)
            q.setOpacity(1)
        if self.hasFocus():
            q.setBrush(Qt.NoBrush)
            q.setPen(QPen(QColor("#f0a63a"), 1))
            q.drawRect(self.rect().adjusted(0, 0, -1, -1))

    def _draw_mark(self, q, mark):
        at, chosen = self.place_of(mark), mark.name == self.selected
        draw_mark(q, at, mark, self.RADIUS + 2 * chosen, chosen)
        where = compass.direction(self.compass.polar(mark.x / REF[0], mark.y / REF[1])[0]) if chosen or self.rose else ""
        text = "  ".join(filter(None, (mark.name if chosen else "", where, mark.levels)))
        if text:
            font = q.font()
            font.setPixelSize(12)
            font.setBold(False)
            q.setFont(font)
            box = QRectF(q.fontMetrics().boundingRect(text)).adjusted(-5, -2, 5, 2)
            box.moveCenter(QPointF(at.x(), at.y() + self.RADIUS + 12))
            q.setPen(Qt.NoPen)
            q.setBrush(QColor(20, 23, 28, 215))
            q.drawRoundedRect(box, 4, 4)
            q.setPen(QColor("#e3e7ec"))
            q.drawText(box, Qt.AlignCenter, text)

    def _draw_hud(self, q):
        """Những chỗ bị HUD che khi camera đứng đúng góc này: trụ đặt ở đó thì macro phải đi bộ cho nó hiện ra."""
        left, top, right, bottom = compass.SAFE
        edges = ((0, 0, 1, top), (0, bottom, 1, 1), (0, top, left, bottom), (right, top, 1, bottom))
        q.setPen(Qt.NoPen)
        q.setBrush(QColor(15, 18, 22, 130))
        for x0, y0, x1, y1 in (*edges, *((a, max(b, top), c, min(d, bottom)) for a, b, c, d in compass.HUD)):
            q.drawRect(QRectF(self.to_widget(x0 * REF[0], y0 * REF[1]), self.to_widget(x1 * REF[0], y1 * REF[1])))

    def _draw_rose(self, q):
        def spot(bearing, distance):
            u, v = self.compass.point(bearing, distance)
            return self.to_widget(u * REF[0], v * REF[1])
        center = spot(0, 0)
        font = q.font()
        font.setPixelSize(13)
        font.setBold(True)
        q.setFont(font)
        for i, name in enumerate(DIRECTIONS):
            tip, main = spot(45 * i, self.ROSE), i % 2 == 0
            for color, width in (("#14171c", 4 if main else 3), ("#f0a63a" if i == 0 else "#ffffff", 1.6 if main else 1)):
                q.setPen(QPen(QColor(color), width))
                q.drawLine(center, tip)
            q.setPen(QPen(QColor("#14171c"), 1))
            q.setBrush(QColor("#f0a63a" if i == 0 else "#e3e7ec"))
            q.drawEllipse(tip, 12, 12)
            q.drawText(QRectF(tip.x() - 15, tip.y() - 12, 30, 24), Qt.AlignCenter, name)
        q.setBrush(QColor("#f0a63a"))
        q.drawEllipse(center, 5, 5)


def wide_enough(marks) -> bool:
    """Mọi trụ đều nằm trong ảnh, không cần chừa lề."""
    return all(0 <= m.x <= REF[0] and 0 <= m.y <= REF[1] for m in marks)


def _spin(top, prefix="", low=0, step=1) -> QSpinBox:
    """Ô số mà giá trị thấp nhất nghĩa là không đặt điều kiện."""
    box = QSpinBox(minimum=low, maximum=top, singleStep=step, prefix=prefix, specialValueText=prefix + "–")
    box.setGroupSeparatorShown(True)
    box.setKeyboardTracking(False)
    return box


class MapEditor(QWidget):
    def __init__(self, app):
        """app: cửa sổ chính, nơi giữ macro và cho hoàn tác."""
        super().__init__()
        self.app, self.slot, self.index = app, "", -1
        self.pairs: dict | None = None      # đang căn lại: {tên trụ: (chỗ cũ, chỗ đúng)}
        self._shown = None                  # ảnh đang hiện, để khỏi giải mã lại
        self._busy = False
        self.canvas = canvas = MapCanvas()
        canvas.on_key = self._key
        for signal, slot in ((canvas.tapped, self._tap), (canvas.chosen, self._choose), (canvas.opened, self._open),
                             (canvas.dragged, self._drag), (canvas.turned, self._turn), (canvas.hovered, self._hover)):
            signal.connect(slot)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.addLayout(self._build_top())
        lay.addWidget(self._build_align())
        body = QHBoxLayout()
        body.setSpacing(12)
        left = QVBoxLayout()
        left.addWidget(self.canvas, 1)
        self.status = hint_label(HELP)
        self.status.setFixedHeight(2 * self.status.fontMetrics().lineSpacing())     # chữ đổi dài ngắn thì bản đồ không bị giật
        self.status.setAlignment(Qt.AlignTop)
        left.addWidget(self.status)
        body.addLayout(left, 1)
        self.side = self._build_side()
        body.addWidget(self.side)
        lay.addLayout(body, 1)

    # ---------------------------------------------------------------- dựng giao diện
    def _button(self, text, slot, tip="") -> QPushButton:
        b = QPushButton(text)
        b.clicked.connect(lambda: slot())
        b.setToolTip(tip)
        return b

    def _menu(self, text, actions) -> QPushButton:
        b, menu = QPushButton(text), QMenu(self)
        for label, slot in actions:
            menu.addAction(label, slot)
        b.setMenu(menu)
        return b

    def _build_top(self):
        row = QHBoxLayout()
        row.addWidget(self._button("Chụp map", self.app.calibrate_camera,
                                   "Vào trận trước. Macro kéo camera nhìn từ trên xuống, chụp lại và đọc giá 6 ô trụ"))
        row.addWidget(self._menu("Ảnh khác", (("Mở file ảnh…", self.open_picture),
                                              ("Lấy từ macro cùng map", self.app.reuse_camera))))
        self.btn_align = self._button("Căn lại", self.start_align, "Các trụ bị lệch so với ảnh: kéo một, hai trụ về đúng chỗ, "
                                      "những trụ còn lại dời theo")
        self.btn_preview = self._button("Rê thử", lambda: self.app.run_macro(preview=True),
                                        "Căn camera rồi đưa chuột tới từng chỗ đặt trụ trong game, không bấm gì")
        self.btn_export = self._menu("Xuất bản đồ", (("JSON…", lambda: self.app.export_map(".json")),
                                                     ("YAML…", lambda: self.app.export_map(".yaml"))))
        self.btn_export.setToolTip("Lưu ra file chữ để chia sẻ và sửa tay")
        for b in (self.btn_align, self.btn_preview, self.btn_export):
            row.addWidget(b)
        row.addStretch()
        self.rose = QCheckBox("La bàn")
        self.rose.setToolTip("Hiện 8 hướng và hướng của từng trụ. Kéo tâm để dời mốc, kéo chữ N để xoay hướng Bắc")
        self.rose.toggled.connect(self._show_rose)
        row.addWidget(self.rose)
        return row

    def _build_align(self):
        self.align_bar = QWidget()
        row = QHBoxLayout(self.align_bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(hint_label("Kéo một trụ về đúng chỗ, mọi trụ dời theo. Kéo tiếp trụ thứ hai để xoay và phóng cho khớp."), 1)
        row.addWidget(self._button("Xong", self.finish_align))
        row.addWidget(self._button("Huỷ", lambda: self.finish_align(False)))
        self.align_bar.hide()
        return self.align_bar

    def _build_side(self):
        side = QWidget()
        side.setFixedWidth(300)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        grid = QGridLayout()
        grid.setSpacing(5)
        self.slots = {}
        for i, slot in enumerate(model.SLOTS):
            b = QPushButton(checkable=True, objectName="slot")
            b.clicked.connect(lambda _=False, s=slot: self.hold(s))
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda _, s=slot: self.edit_slot(s))
            self.slots[slot] = b
            grid.addWidget(b, i // 3, i % 3)
        lay.addLayout(grid)
        self.queue = QTableWidget(0, 2)
        self.queue.setHorizontalHeaderLabels(["Thứ tự làm", "Khi nào"])
        self.queue.verticalHeader().hide()
        self.queue.verticalHeader().setDefaultSectionSize(26)
        self.queue.setIconSize(QSize(18, 18))
        self.queue.setShowGrid(False)
        self.queue.setAlternatingRowColors(True)
        self.queue.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.queue.setSelectionMode(QAbstractItemView.SingleSelection)
        self.queue.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.queue.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        head = self.queue.horizontalHeader()
        head.setHighlightSections(False)
        head.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        self.queue.setColumnWidth(1, 98)
        self.queue.itemSelectionChanged.connect(self._row_changed)
        self.queue.doubleClicked.connect(lambda _: self.edit())
        for keys, slot in (("Delete", self.remove), ("Alt+Up", lambda: self.shift(-1)), ("Alt+Down", lambda: self.shift(1)),
                           ("Return", self.edit)):
            QShortcut(QKeySequence(keys), self.queue, slot, context=Qt.WidgetShortcut)
        lay.addWidget(self.queue, 1)
        ups, moves = QHBoxLayout(), QHBoxLayout()
        self.step_buttons, self.tower_buttons = [], []
        for text, side_, tip in (("Nâng nhánh trên", "top", "E"), ("Nâng nhánh dưới", "bottom", "R")):
            b = self._button(text, lambda s=side_: self.upgrade(s), f"Thêm một lần nâng vào cuối hàng đợi ({tip})")
            self.tower_buttons.append(b)
            ups.addWidget(b)
        for text, slot, tip in (("Lên", lambda: self.shift(-1), "Alt+Lên"), ("Xuống", lambda: self.shift(1), "Alt+Xuống"),
                                ("Sửa", self.edit, "Hoặc nhấp đúp"), ("Bỏ", self.remove, "Delete")):
            b = self._button(text, slot, tip)
            self.step_buttons.append(b)
            moves.addWidget(b)
        lay.addLayout(ups)
        lay.addLayout(moves)
        lay.addWidget(hint_label("Bước đang chọn chỉ làm khi đã tới:"))
        when = QHBoxLayout()
        when.setSpacing(5)
        self.wave, self.left, self.cash = _spin(100000, "Wave "), _spin(100000, "Còn ", -1), _spin(10**9, "Có $", 0, 50)
        for box, wide, tip in (
                (self.wave, 3, "Chỉ làm từ wave này"), (self.left, 3, "Khi wave còn chừng này giây, theo đồng hồ trong game"),
                (self.cash, 4, "Chỉ làm khi đã có chừng này tiền. Giá trụ và giá nâng cấp thì macro tự chờ sẵn")):
            box.setToolTip(tip)
            box.valueChanged.connect(self._when_changed)
            when.addWidget(box, wide)
        lay.addLayout(when)
        return side

    # ---------------------------------------------------------------- hiện macro
    @property
    def steps(self) -> list[dict]:
        return self.app.macro["steps"] if self.app.macro else []

    @property
    def step(self) -> dict | None:
        return self.steps[self.index] if 0 <= self.index < len(self.steps) else None

    def refresh(self, select=None, fresh=False):
        """Hiện lại theo macro. select: dòng cần chọn. fresh: vừa chuyển sang macro khác."""
        macro = self.app.macro
        if fresh:
            self.slot, self.index, self.canvas.fitted = "", -1, True
            self.finish_align(False)
        data = macro["camera"]["reference"] if macro else ""
        if data != self._shown:
            picture = vision.decode_image(data) if data else None
            self._shown, self.canvas.picture = data, None if picture is None else to_pixmap(picture)
        if select is not None:
            self.index = select
        self.index = min(self.index, len(self.steps) - 1)
        slots, marks = model.slots(macro) if macro else {}, {}
        for s in self.steps:
            if s["type"] == "place" and s["tower"] not in marks:
                levels = [plan.planned_level(self.steps, s["tower"], side) for side, _ in model.PATHS]
                marks[s["tower"]] = Mark(s["tower"], s["x"], s["y"], s["key"], len(marks) + 1,
                                         "-".join(map(str, levels)) if any(levels) else "", s["enabled"])
        self.canvas.marks, self.canvas.hint = list(marks.values()), EMPTY if macro else START
        self.canvas.compass = Compass(**macro["compass"]) if macro else Compass()
        for slot, b in self.slots.items():
            info = slots.get(slot) or {"name": "", "cost": 0}
            name = self.fontMetrics().elidedText(info["name"].replace(plan.unnamed(slot), "") or "Đặt tên…", Qt.ElideRight, 66)
            b.setText(f"{slot}  {name}\n" + (f"{info['cost']:,}" if info["cost"] else "–"))
            b.setChecked(slot == self.slot)
            b.setStyleSheet(f"border-left: 4px solid {COLORS[int(slot) - 1]};")
            b.setToolTip(f"{info['name'] or 'Ô này chưa có tên'}. Bấm để cầm trụ này, chuột phải để đổi tên và giá")
        self._busy = True
        self.queue.setRowCount(len(self.steps))
        firsts = set()
        for r, s in enumerate(self.steps):
            mark = marks.get(s.get("tower"))
            first = s["type"] == "place" and s["tower"] not in firsts
            firsts |= {s["tower"]} if first else set()
            cells = (_title(s), model.when(s) if s["wave"] or s["cash"] else "")
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setForeground(QColor("#626c7a" if not s["enabled"] else "#8d97a5" if c else "#e3e7ec"))
                if c == 0 and mark:
                    item.setIcon(_icon(mark if first else replace(mark, number=0)))
                self.queue.setItem(r, c, item)
        if self.index >= 0:
            self.queue.selectRow(self.index)
        else:
            self.queue.clearSelection()
        self._busy = False
        self._show_step()
        if self.canvas.fitted:
            self.canvas.fit()

    def _show_step(self):
        """Phần phụ thuộc vào dòng đang chọn."""
        step = self.step
        if step:
            self.queue.scrollToItem(self.queue.item(self.index, 0))
        tower = step.get("tower", "") if step else ""
        self.canvas.selected, self.canvas.held = tower, self.slot
        self._busy = True
        for box, value in ((self.wave, "wave"), (self.left, "left"), (self.cash, "cash")):
            box.setValue(step[value] if step else box.minimum())
            box.setEnabled(step is not None and step["type"] != "camera")
        self.left.setEnabled(bool(step and step["wave"]))
        self._busy = False
        for b in self.step_buttons:
            b.setEnabled(step is not None)
        for b, (side, _) in zip(self.tower_buttons, model.PATHS):
            b.setEnabled(bool(tower) and plan.planned_level(self.steps, tower, side) < 5)
        points = bool(self.canvas.marks)
        self.btn_align.setEnabled(points)
        self.btn_preview.setEnabled(points)
        self.btn_export.setEnabled(points)
        self.canvas.update()

    def follow(self, index):
        """Macro đang chạy tới bước này."""
        self.index = index
        self._busy = True
        self.queue.selectRow(index)
        self._busy = False
        self._show_step()

    # ---------------------------------------------------------------- sửa macro
    def _edit(self, edit, select=None):
        """edit(macro) trả về dòng cần chọn sau khi sửa, hoặc None để giữ nguyên."""
        out = []
        try:
            self.app.change(lambda m: out.append(edit(m)))
        except model.MacroError as e:
            self.app.warn(str(e))
            return
        self.refresh(out[0] if out[0] is not None else select)
        self.app.refresh_steps()

    def hold(self, slot):
        """Cầm trụ của một ô, bấm lần nữa thì bỏ xuống. Ô chưa biết là trụ gì thì hỏi trước."""
        name = (model.slots(self.app.macro).get(slot) or {"name": ""})["name"]
        used = any(s["type"] == "place" and s["key"] == slot for s in self.steps)
        if slot and not used and name in ("", plan.unnamed(slot)):
            self.edit_slot(slot)
        self.slot = "" if self.slot == slot else slot
        for s, b in self.slots.items():
            b.setChecked(s == self.slot)
        self.canvas.setFocus()
        self._show_step()

    def edit_slot(self, slot):
        info = dict(model.slots(self.app.macro).get(slot) or {"name": "", "cost": 0})
        info["name"] = info["name"].replace(plan.unnamed(slot), "")
        fields = (model.Field("name", "Tên trụ", "str", "", hint="Trụ đang để ở ô này trong game, ví dụ Scout"),
                  model.Field("cost", "Giá đặt", "int", 0, 0, 10**9, hint="Để 0 thì lúc chơi macro tự đọc giá dưới ô trụ"))
        while (v := FormDialog(f"Ô trụ {slot}", fields, info, parent=self).ask()) is not None:
            same = next((s for s, other in model.slots(self.app.macro).items()
                         if s != slot and v["name"] and v["name"].lower() == other["name"].lower()), None)
            if not same:
                self._edit(lambda m: plan.set_slot(m, slot, v["name"] or plan.unnamed(slot), v["cost"]), self.index)
                break
            self.app.warn(f"{v['name']} đã ở ô {same}. Trong TDX mỗi ô là một loại trụ khác nhau.")
            info = v

    def _tap(self, x, y):
        if self.slot and self.pairs is None:
            self._edit(lambda m: plan.add_tower(m, self.slot, x, y))
            if not compass.is_safe(x / REF[0], y / REF[1]):
                self.app.log("Chỗ này nằm sát mép hoặc dưới HUD, lúc chạy macro sẽ đi bộ cho nó hiện ra rồi mới đặt.")
        else:
            self.queue.clearSelection()

    def _choose(self, name):
        """Chọn trụ trên bản đồ thì nhảy tới bước đặt nó, trừ khi đang chọn sẵn một bước khác của chính trụ đó."""
        if not self.step or self.step.get("tower") != name:
            self.queue.selectRow(next(i for i, s in enumerate(self.steps) if s["type"] == "place" and s["tower"] == name))

    def _row_changed(self):
        if not self._busy:
            rows = self.queue.selectionModel().selectedRows()
            self.index = rows[0].row() if rows else -1
            self._show_step()

    def _open(self, name):
        if self.pairs is None:
            self._choose(name)
            self.edit()

    def _drag(self, name, x, y, dropped):
        mark = next(m for m in self.canvas.marks if m.name == name)
        if self.pairs is not None:
            # Trụ đã kéo trước đó làm mốc. Chỉ giữ mốc gần nhất, vì hai cặp điểm là đủ để tính xoay và phóng.
            old = self.pairs.pop(name, None)
            self.pairs = {**dict(list(self.pairs.items())[-1:]), name: (old[0] if old else (mark.x, mark.y), (x, y))}
            self.canvas.matrix = compass.align(list(self.pairs.values()))
        elif dropped:
            def edit(m):
                for s in m["steps"]:
                    if s["type"] == "place" and s["tower"] == name:
                        s["x"], s["y"] = x, y
            self._edit(edit, self.index)
        else:
            mark.x, mark.y = x, y
        self.canvas.update()

    def nudge(self, dx, dy):
        step = self.step
        if step and step["type"] == "place":
            self._edit(lambda m: m["steps"][self.index].update(x=step["x"] + dx, y=step["y"] + dy), self.index)

    def upgrade(self, side):
        tower = self.step.get("tower") if self.step else None
        if tower:
            self._edit(lambda m: plan.add_upgrade(m, tower, side), self.index)

    def shift(self, by):
        if self.step:
            self._edit(lambda m: plan.shift(m["steps"], self.index, by))

    def remove(self):
        if self.step:
            self._edit(lambda m: plan.remove(m["steps"], self.index), self.index)

    def edit(self):
        old = self.step
        new = self.app._ask_step(old) if old else None
        if new is None:
            return

        def edit(m):
            m["steps"][self.index] = new
            if old["type"] == "place" and new["tower"] != old["tower"]:
                for s in m["steps"]:        # đổi tên trụ thì các bước của nó đổi theo
                    if s.get("tower") == old["tower"]:
                        s["tower"] = new["tower"]
        self._edit(edit, self.index)

    def _when_changed(self):
        if self._busy or not self.step:
            return

        def edit(m):
            step, wave = m["steps"][self.index], self.wave.value()
            step.update(wave=wave, left=self.left.value() if wave else -1, cash=self.cash.value())
            m["steps"] = plan.arrange(m["steps"])       # bước hẹn sớm hơn phải đứng trước, không thì nó bị chặn lại
            return next(i for i, s in enumerate(m["steps"]) if s is step)
        self._edit(edit)

    # ---------------------------------------------------------------- ảnh bản đồ, la bàn, căn lại
    def open_picture(self):
        path, _ = QFileDialog.getOpenFileName(self, "Mở ảnh bản đồ nhìn từ trên xuống", "",
                                              "Ảnh (*.png *.jpg *.jpeg *.bmp *.webp)")
        if not path:
            return
        try:
            img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        except (OSError, cv2.error):
            img = None
        if img is None:
            self.app.warn("Không đọc được ảnh này.")
            return
        self.app._apply_camera({"reference": vision.encode_photo(to_standard(img), 90), "ui_mask": ""})

    def _show_rose(self, on):
        self.canvas.rose = on
        self.canvas.update()

    def _turn(self, rose):
        self._edit(lambda m: m["compass"].update(u=rose.u, v=rose.v, north=rose.north), self.index)

    def start_align(self):
        self.pairs, self.slot = {}, ""
        self.align_bar.show()
        self.side.setEnabled(False)
        self.refresh()

    def finish_align(self, keep=True):
        matrix, self.pairs, self.canvas.matrix = self.canvas.matrix, None, None
        self.align_bar.hide()
        self.side.setEnabled(True)
        if keep and matrix is not None:
            self._edit(lambda m: plan.rebase(m, matrix), self.index)
        self.canvas.update()

    def _hover(self, spot):
        if spot is None or self.canvas.picture is None:
            self.status.setText(HELP)
            return
        u, v = spot[0] / REF[0], spot[1] / REF[1]
        bearing, far = self.canvas.compass.polar(u, v)
        self.status.setText(f"u {u:.3f}   v {v:.3f}   hướng {compass.direction(bearing)} ({bearing:.0f}°), cách tâm {far:.2f}"
                            + ("" if compass.is_safe(u, v) else "   ·   dưới HUD hoặc sát mép"))

    def _key(self, e) -> bool:
        """Phím giống trong game: số để cầm trụ, E/R nâng cấp, Q bỏ xuống."""
        name, settings = e.text().lower(), self.app.settings
        arrows = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}
        if e.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
            return False
        if name == "f":
            self.canvas.fit()
        elif self.pairs is not None:        # đang căn lại thì chỉ có chốt hoặc huỷ
            if e.key() not in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape):
                return False
            self.finish_align(e.key() != Qt.Key_Escape)
        elif name and name in model.SLOTS:
            self.hold(name)
        elif name == settings["key_upgrade_top"]:
            self.upgrade("top")
        elif name == settings["key_upgrade_bottom"]:
            self.upgrade("bottom")
        elif e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.remove()
        elif e.key() == Qt.Key_Escape or name == settings["key_cancel"]:
            self.hold("")
        elif e.key() in arrows:
            far = 5 if e.modifiers() & Qt.ShiftModifier else 1
            self.nudge(*(far * v for v in arrows[e.key()]))
        else:
            return False
        return True


def _title(s) -> str:
    """Một bước viết gọn cho hàng đợi."""
    kind = s["type"]
    if kind == "place":
        return f"Đặt {s['tower']}"
    if kind == "upgrade":
        side = dict(model.PATHS)[s["path"]].split()[-1]
        return f"{s['tower']} nâng {side}" + (f" {s['level']}" if s["level"] else f" ×{s['times']}")
    if kind in model.TOWER_STEPS:
        return f"{s['tower']}: {model.STEP_TYPES[kind].label.lower()}"
    return model.STEP_TYPES[kind].label
