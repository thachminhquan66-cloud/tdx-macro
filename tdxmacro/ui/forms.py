"""Hộp thoại nhập liệu sinh ra từ danh sách model.Field."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import (QAbstractSpinBox, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from .. import model, vision
from .picker import to_pixmap


def hint_label(text):
    label = QLabel(text)
    label.setProperty("role", "hint")
    label.setWordWrap(True)
    return label


def _row(*widgets):
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    for w in widgets:
        lay.addWidget(w)
    lay.addStretch()
    return box


class Form(QWidget):
    """pick(mode, points=()) mở Picker và trả về nó nếu người dùng chấp nhận, ngược lại None."""
    folded = Signal()       # vừa mở hay đóng mục “Nâng cao”

    def __init__(self, fields, values, pick=None, towers=(), parent=None):
        super().__init__(parent)
        self.fields, self.pick = fields, pick
        self.readers, self.widgets = {}, {}
        self.lay = QFormLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setLabelAlignment(Qt.AlignLeft)
        names, extra = {f.name for f in fields}, []
        for f in sorted(fields, key=lambda f: f.more):      # mục ít dùng nằm cuối, giấu sau nút “Nâng cao”
            value = values.get(f.name, f.default)
            widget, read = self._make(f, value, towers)
            self.readers[f.name], self.widgets[f.name] = read, widget
            widget.installEventFilter(self)
            if f.name == "y" and "x" in names:
                self._pair("x", "y", "Vị trí")
            elif f.name == "y2":
                self._pair("x2", "y2", "Kéo đến")
            elif f.kind != "coord":
                self.lay.addRow("" if f.kind == "bool" else f.label, widget)
            if f.hint:
                self.lay.addRow("", hint_label(f.hint))
            if f.more:
                extra.append((f, value, self.lay.rowCount() - (2 if f.hint else 1)))
        if extra:
            self._hide_extra(extra)

    def eventFilter(self, widget, event):
        """Lăn chuột để cuộn hộp thoại thì không được đổi nhầm số của ô đang nằm dưới con trỏ."""
        if event.type() == QEvent.Wheel and isinstance(widget, (QAbstractSpinBox, QComboBox)) and not widget.hasFocus():
            event.ignore()
            return True
        return super().eventFilter(widget, event)

    def _hide_extra(self, extra):
        first, last = extra[0][2], self.lay.rowCount()
        button = QPushButton("Nâng cao", checkable=True)

        def show(on):
            for row in range(first + 1, last + 1):
                self.lay.setRowVisible(row, on)
            self.folded.emit()
        self.lay.insertRow(first, "", _row(button))
        button.toggled.connect(show)
        changed = any(value != f.default for f, value, _ in extra)
        button.setChecked(changed)
        show(changed)

    def _pair(self, a, b, label):
        button = QPushButton("Chọn trên ảnh…")

        def choose():
            picker = self.pick("point", [[self.widgets[name].value() for name in (a, b)]])
            if picker:
                for name, v in zip((a, b), picker.points()[0]):
                    self.widgets[name].setValue(v)
        button.clicked.connect(choose)
        self.lay.addRow(label, _row(self.widgets[a], self.widgets[b], button))

    def _make(self, f, value, towers):
        if f.kind in ("int", "coord"):
            w = QSpinBox()
            w.setRange(int(f.lo), int(min(f.hi, 2**31 - 1)))
            w.setGroupSeparatorShown(f.kind == "int")
            w.setValue(int(value or 0))
            return w, w.value
        if f.kind == "float":
            w = QDoubleSpinBox()
            w.setDecimals(2 if f.name == "threshold" else 3)
            w.setSingleStep(0.01 if f.name == "threshold" else 0.1)
            w.setRange(f.lo, f.hi)
            w.setValue(value)
            return w, w.value
        if f.kind == "bool":
            w = QCheckBox(f.label)
            w.setChecked(value)
            return w, w.isChecked
        if f.kind == "choice":
            w = QComboBox()
            for data, label in f.choices:
                w.addItem(label, data)
            w.setCurrentIndex(max(0, w.findData(value)))
            return w, w.currentData
        if f.kind in ("key", "tower"):
            w = QComboBox()
            w.setEditable(True)
            w.addItems(model.KEYS if f.kind == "key" else towers)
            w.setCurrentText(str(value))
            return w, w.currentText
        if f.kind == "region":
            return self._region(value)
        if f.kind == "image":
            return self._image(value)
        if f.kind == "points":
            return self._points(value)
        w = QLineEdit(str(value))
        return w, w.text

    def _region(self, value):
        state = {"v": value}
        label, choose, clear = QLabel(), QPushButton("Khoanh vùng…"), QPushButton("Bỏ vùng")

        def show():
            v = state["v"]
            label.setText(f"({v[0]}, {v[1]}) cỡ {v[2]}×{v[3]}" if v else "Chưa chọn")
            clear.setEnabled(bool(v))

        def do_pick():
            picker = self.pick("region")
            if picker:
                state["v"] = picker.region()
                show()

        def do_clear():
            state["v"] = None
            show()
        choose.clicked.connect(do_pick)
        clear.clicked.connect(do_clear)
        show()
        return _row(label, choose, clear), lambda: state["v"]

    def _image(self, value):
        state = {"v": value}
        label, choose = QLabel(), QPushButton("Cắt từ ảnh game…")

        def show():
            img = vision.decode_image(state["v"]) if state["v"] else None
            if img is None:
                label.setText("Chưa có ảnh")
            else:
                pix = to_pixmap(img)
                if pix.width() > 220 or pix.height() > 90:
                    pix = pix.scaled(220, 90, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                label.setPixmap(pix)

        def do_pick():
            picker = self.pick("image")
            if picker:
                state["v"] = picker.image()
                show()
        choose.clicked.connect(do_pick)
        show()
        return _row(label, choose), lambda: state["v"]

    def _points(self, value):
        state = {"v": [list(p) for p in value or ()]}
        label, choose = QLabel(), QPushButton("Chọn các điểm…")

        def show():
            label.setText(f"{len(state['v'])} điểm" if state["v"] else "Không click, chỉ nhấn phím")

        def do_pick():
            picker = self.pick("points", state["v"])
            if picker:
                state["v"] = picker.points()
                show()
        clear = QPushButton("Xoá hết")
        clear.clicked.connect(lambda: (state["v"].clear(), show()))
        choose.clicked.connect(do_pick)
        show()
        return _row(label, choose, clear), lambda: state["v"]

    def values(self) -> dict:
        """Giá trị đã kiểm tra; ném MacroError nếu sai."""
        return {f.name: model.clean_value(f, self.readers[f.name]()) for f in self.fields}


class _Fit(QScrollArea):
    """Vừa khít nội dung, chỉ phải cuộn khi nội dung cao hơn màn hình."""

    def sizeHint(self):
        need, room = self.widget().sizeHint(), self.screen().availableGeometry().height() - 160
        return QSize(need.width() + (20 if need.height() > room else 2), min(need.height(), room) + 2)


class FormDialog(QDialog):
    def __init__(self, title, fields, values, pick=None, towers=(), parent=None, intro=""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(620)
        self.form = Form(fields, values, pick, towers)
        self.result_values = None
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Ok).setText("Lưu")
        box.button(QDialogButtonBox.Cancel).setText("Huỷ")
        box.accepted.connect(self._save)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        if intro:
            lay.addWidget(hint_label(intro))
        self.area = _Fit(widgetResizable=True, frameShape=QFrame.NoFrame, horizontalScrollBarPolicy=Qt.ScrollBarAlwaysOff)
        self.area.setWidget(self.form)
        lay.addWidget(self.area)
        lay.addSpacing(8)
        lay.addWidget(box)
        self.form.folded.connect(self._resize)

    def showEvent(self, event):
        super().showEvent(event)
        self._resize()

    def _resize(self):
        self.area.updateGeometry()
        self.resize(self.sizeHint().expandedTo(self.minimumSize()))
        room = self.screen().availableGeometry()        # dài ra thì đừng để hai nút cuối lọt khỏi màn hình
        self.move(self.x(), max(room.top(), min(self.y(), room.bottom() - self.height() - 40)))

    def _save(self):
        try:
            self.result_values = self.form.values()
        except model.MacroError as e:
            QMessageBox.warning(self, "TDX Macro", str(e))
            return
        self.accept()

    def ask(self):
        return self.result_values if self.exec() == QDialog.Accepted else None
