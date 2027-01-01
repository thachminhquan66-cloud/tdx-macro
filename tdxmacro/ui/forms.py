"""Hộp thoại nhập liệu sinh ra từ danh sách model.Field."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QSpinBox, QVBoxLayout, QWidget)

from .. import model, vision
from .picker import Picker, to_pixmap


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

    def __init__(self, fields, values, pick=None, towers=(), parent=None):
        super().__init__(parent)
        self.fields, self.pick = fields, pick
        self.readers, self.widgets = {}, {}
        self.lay = QFormLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setLabelAlignment(Qt.AlignLeft)
        names = {f.name for f in fields}
        for f in fields:
            value = values.get(f.name, f.default)
            widget, read = self._make(f, value, towers)
            self.readers[f.name], self.widgets[f.name] = read, widget
            if f.name == "y" and "x" in names:
                self._pair("x", "y", "Vị trí")
            elif f.name == "y2":
                self._pair("x2", "y2", "Kéo đến")
            elif f.kind != "coord":
                self.lay.addRow("" if f.kind == "bool" else f.label, widget)
            if f.hint:
                self.lay.addRow("", hint_label(f.hint))

    def _pair(self, a, b, label):
        button = QPushButton("Chọn trên ảnh game…")

        def choose():
            picker = self.pick("point")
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


class FormDialog(QDialog):
    def __init__(self, title, fields, values, pick=None, towers=(), parent=None, intro=""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(520)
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
        lay.addWidget(self.form)
        lay.addSpacing(8)
        lay.addWidget(box)

    def _save(self):
        try:
            self.result_values = self.form.values()
        except model.MacroError as e:
            QMessageBox.warning(self, "TDX Macro", str(e))
            return
        self.accept()

    def ask(self):
        return self.result_values if self.exec() == QDialog.Accepted else None
