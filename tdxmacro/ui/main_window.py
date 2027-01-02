from __future__ import annotations

import copy
import time
from functools import partial
from pathlib import Path

import cv2
from PySide6.QtCore import QObject, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
                               QDoubleSpinBox, QFileDialog, QFrame, QGridLayout, QGroupBox,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
                               QPlainTextEdit, QProgressDialog, QPushButton, QSpinBox,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from .. import backend, mapfile, model, plan, report, storage, updater, vision
from ..build_info import REPO, VERSION
from ..learn import REVIEW
from ..player import Options, Player
from ..recorder import InputListener
from ..recording import Recording
from .forms import Form, FormDialog, hint_label
from .map_editor import MapEditor
from .picker import Picker
from .strip import Strip

APP = "TDX Macro"
SECTIONS = (("steps", "Vòng lặp chính"), ("intro", "Vào trận"))


class Bridge(QObject):
    """Chuyển sự kiện từ luồng khác về luồng giao diện."""
    player = Signal(str, object)
    recording = Signal(str, object)
    hotkey = Signal(str)


class Job(QThread):
    """Chạy một hàm ở luồng nền rồi trả kết quả hoặc lỗi."""
    done = Signal(object, object)
    progress = Signal(int)

    def __init__(self, fn, parent):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(self), None)
        except Exception as e:
            self.done.emit(None, e)


def view_text(wave, left, view) -> str:
    """Những gì macro đang đọc được từ màn hình, viết gọn."""
    if not view.visible:
        return "chưa thấy trận"
    parts = [f"wave {wave}" + ("" if left is None else f" còn {left // 60}:{left % 60:02}")]
    if view.cash is not None:
        parts.append(f"{view.cash:,} tiền")
    if view.towers is not None:
        parts.append(f"{view.towers} trụ")
    if view.panel:
        parts.append(f"{view.panel.name.title()} cấp {'-'.join(map(str, view.panel.levels()))}")
    return ", ".join(parts)


def button(text, slot, tip="", name=""):
    b = QPushButton(text)
    b.clicked.connect(lambda: slot())
    b.setToolTip(tip)
    if name:
        b.setObjectName(name)
    return b


class MainWindow(QMainWindow):
    def __init__(self, library=None, settings=None):
        super().__init__()
        self.settings = settings or storage.Settings()
        self.library = library or storage.Library()
        self.path: Path | None = None
        self.macro: dict | None = None
        self._then = None
        self.undo_stack: list[str] = []
        self.redo_stack: list[str] = []
        self.player: Player | None = None
        self.recording: Recording | None = None
        self.live: list | None = None       # các bước đang hiện dần trong lúc ghi
        self.box: report.BlackBox | None = None
        self.strip = Strip()
        self.info_form = None
        self.rebuild_form = None
        self.camera_form = None
        self.recording_since = 0.0
        self.bridge = Bridge()
        self.bridge.player.connect(self._on_player)
        self.bridge.recording.connect(self._on_recording)
        self.bridge.hotkey.connect(self._on_hotkey)
        self.game = backend.create(self.settings["window_title"])
        self.listener = None
        self.setWindowTitle(f"{APP} {VERSION}")
        room = QGuiApplication.primaryScreen().availableGeometry()
        self.resize(min(1360, room.width() - 20), min(880, room.height() - 50))
        self._build()
        self.reload_library()

    # ================================================================ dựng giao diện
    def _build(self):
        root = QWidget()
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_side())
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(18, 14, 18, 8)
        self.title = QLabel()
        self.title.setProperty("role", "title")
        lay.addWidget(self.title)
        self.tabs = QTabWidget()
        self.map, self.steps_page = MapEditor(self), self._build_steps()
        self.tabs.addTab(self.map, "Bản đồ")
        self.tabs.addTab(self.steps_page, "Thao tác")
        self.tabs.addTab(self._build_tasks(), "Tác vụ nền")
        self.tabs.addTab(self._build_detect(), "Nhận diện")
        self.tabs.addTab(self._build_camera(), "Camera")
        self.tabs.addTab(self._build_info(), "Thông tin")
        lay.addWidget(self.tabs, 1)
        right.addWidget(body, 1)
        right.addWidget(self._build_bar())
        outer.addLayout(right, 1)
        self.setCentralWidget(root)
        for keys, slot in (("Ctrl+Z", self.undo), ("Ctrl+Y", self.redo)):
            QShortcut(QKeySequence(keys), self, slot)

    def _build_side(self):
        side = QFrame(objectName="side")
        side.setFixedWidth(230)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(12, 14, 12, 12)
        self.search = QLineEdit(placeholderText="Tìm macro")
        self.search.textChanged.connect(self._filter)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._select)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._library_menu)
        lay.addWidget(self.search)
        lay.addWidget(self.list, 1)
        grid = QGridLayout()
        self.btn_new = button("Tạo mới", self.new_macro)
        self.btn_import = button("Nhập file", self.import_macro, "Mở file macro hoặc file bản đồ người khác chia sẻ")
        self.btn_export = button("Xuất file", self.export_macro, "Lưu trọn macro ra file để chia sẻ")
        self.btn_delete = button("Xoá", self.delete_macro)
        for i, b in enumerate((self.btn_new, self.btn_import, self.btn_export, self.btn_delete)):
            grid.addWidget(b, i // 2, i % 2)
        lay.addLayout(grid)
        lay.addSpacing(8)
        self.btn_settings = button("Cài đặt", self.edit_settings)
        lay.addWidget(self.btn_settings)
        self.btn_report = button("Gói báo lỗi", self.pack_report,
                                 "Gom nhật ký và ảnh của mấy lần chạy gần nhất thành một file để gửi người hỗ trợ")
        lay.addWidget(self.btn_report)
        self.btn_update = button("Kiểm tra cập nhật", lambda: self.check_update(True))
        lay.addWidget(self.btn_update)
        return side

    def _build_steps(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 10, 0, 0)
        top = QHBoxLayout()
        self.section = QComboBox()
        for key, label in SECTIONS:
            self.section.addItem(label, key)
        self.section.setToolTip("“Vào trận” chạy một lần khi bắt đầu (nếu bật) và sau mỗi lần kết nối lại")
        self.section.currentIndexChanged.connect(lambda: self.refresh_steps())
        top.addWidget(self.section)
        menu = QMenu(self)
        for kind, spec in model.STEP_TYPES.items():
            menu.addAction(spec.label, lambda k=kind: self.add_step(k))
        self.btn_add = QPushButton("Thêm bước")
        self.btn_add.setMenu(menu)
        top.addWidget(self.btn_add)
        for text, slot, tip in (
                ("Sửa", self.edit_step, "Hoặc nhấp đúp vào dòng"),
                ("Nhân đôi", self.duplicate_steps, "Ctrl+D"),
                ("Lên", lambda: self.move_steps(-1), "Alt+Lên"),
                ("Xuống", lambda: self.move_steps(1), "Alt+Xuống"),
                ("Xoá", self.delete_steps, "Delete")):
            top.addWidget(button(text, slot, tip))
        more = QMenu(self)
        more.addAction("Bật / tắt bước đã chọn", self.toggle_steps)
        more.addAction("Đặt thời gian chờ cho bước đã chọn…", self.set_delays)
        more.addAction("Chạy thử từ bước đang chọn", lambda: self.run_macro(from_selected=True))
        more.addSeparator()
        more.addAction("Gộp thao tác ghi thành Đặt trụ / Nâng cấp", self.smart_convert)
        more.addAction("Đổi click đã chọn thành Click hình ảnh", self.convert_clicks)
        more.addSeparator()
        more.addAction("Hoàn tác (Ctrl+Z)", self.undo)
        more.addAction("Làm lại (Ctrl+Y)", self.redo)
        self.btn_more = QPushButton("Khác")
        self.btn_more.setMenu(more)
        top.addWidget(self.btn_more)
        top.addStretch()
        lay.addLayout(top)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["#", "Khi nào", "Hành động", "Chi tiết", "Ghi chú"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        head = self.table.horizontalHeader()
        head.setHighlightSections(False)
        head.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        for col, width in ((0, 50), (1, 110), (2, 160), (4, 180)):
            self.table.setColumnWidth(col, width)
        head.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.doubleClicked.connect(lambda _: self.edit_step())
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(
            lambda p: more.exec(self.table.viewport().mapToGlobal(p)))
        for keys, slot in (("Delete", self.delete_steps), ("Ctrl+D", self.duplicate_steps),
                           ("Alt+Up", lambda: self.move_steps(-1)), ("Alt+Down", lambda: self.move_steps(1)),
                           ("Return", self.edit_step)):
            QShortcut(QKeySequence(keys), self.table, slot, context=Qt.WidgetShortcut)
        lay.addWidget(self.table, 1)
        self.empty = hint_label("Chưa có bước nào. Chấm trụ ở tab Bản đồ, hoặc vào game, nhấn F9 rồi chơi một trận thắng: macro "
                                "tự nhìn màn hình để hiểu từng thao tác, tự dừng ghi khi trận kết thúc.")
        lay.addWidget(self.empty)
        return page

    def _build_tasks(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.addWidget(hint_label("Tác vụ nền tự lặp lại trong lúc các bước đang chờ: spam kỹ năng, "
                                 "tự bấm Skip Wave, Play Again, Vote Map."))
        row = QHBoxLayout()
        for kind, spec in model.TASK_TYPES.items():
            row.addWidget(button("Thêm: " + spec.label, lambda k=kind: self.edit_task(k)))
        row.addWidget(button("Sửa", lambda: self.edit_task()))
        row.addWidget(button("Xoá", self.delete_task))
        row.addStretch()
        lay.addLayout(row)
        self.tasks = QListWidget()
        self.tasks.itemDoubleClicked.connect(lambda _: self.edit_task())
        self.tasks.itemChanged.connect(self._task_checked)
        lay.addWidget(self.tasks, 1)
        self.rebuild_box = QGroupBox("Xây lại trụ")
        QVBoxLayout(self.rebuild_box).addWidget(hint_label(
            "Thấy số trụ trên màn hình giảm mà không phải do bán thì tìm trụ bị mất, đặt lại và nâng lại đúng cấp cũ. "
            "Chỉ áp dụng cho trụ đặt bằng bước “Đặt trụ”."))
        lay.addWidget(self.rebuild_box)
        return page

    def _build_detect(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.addWidget(hint_label("Bình thường không cần chọn gì ở đây: macro tự đọc wave, đồng hồ, tiền, số trụ và bảng trụ "
                                 "của TDX. Chỉ khoanh tay khi dòng trạng thái báo sai số trong lúc chạy."))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        self.detect_labels = {}
        rows = (("wave_region", "Vùng số wave"), ("money_region", "Vùng số tiền"),
                ("deselect", "Điểm trống để bỏ chọn trụ"),
                ("panel_image", "Ảnh nhận ra bảng trụ"))
        for r, (key, label) in enumerate(rows):
            value = QLabel()
            self.detect_labels[key] = value
            grid.addWidget(QLabel(label), r, 0)
            grid.addWidget(value, r, 1)
            grid.addWidget(button("Chọn…", lambda k=key: self.pick_detect(k)), r, 2)
            if key.endswith("region"):
                grid.addWidget(button("Đọc thử", lambda k=key: self.test_ocr(k)), r, 3)
        grid.setColumnStretch(4, 1)
        lay.addLayout(grid)
        lay.addWidget(hint_label("Điểm trống: chỗ đất không có trụ, không có nút. Macro click vào đó để đóng "
                                 "bảng nâng cấp, tránh che mất trụ khi kiểm tra."))
        lay.addWidget(hint_label("Ảnh bảng trụ: click vào một trụ trong game rồi cắt phần không đổi của bảng "
                                 "hiện ra, ví dụ nút bán. Macro chỉ bấm nâng cấp khi đã thấy bảng này."))
        lay.addStretch()
        return page

    def _build_camera(self):
        page = QWidget()
        self.camera_lay = lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.addWidget(hint_label("Góc chuẩn là ảnh ở tab Bản đồ. Mỗi ván, bước Chuẩn hoá camera ép góc dọc, thu nhỏ hết cỡ rồi "
                                 "xoay ngang cho tới khi màn hình khớp với ảnh đó, xong mới đặt trụ. Trụ nằm ngoài khung hình "
                                 "thì macro tự đi bộ tới gần."))
        lay.addWidget(hint_label("Ảnh chụp map mà thấy bầu trời hoặc camera nằm ngang thì đổi Góc dọc sang “camera đảo trục” rồi "
                                 "chụp lại."))
        lay.addStretch()
        return page

    def _build_info(self):
        page = QWidget()
        self.info_lay = QVBoxLayout(page)
        self.info_lay.setContentsMargins(0, 14, 0, 0)
        self.description = QPlainTextEdit(placeholderText="Mô tả: cần trụ gì, cấp bao nhiêu, đặt vào ô nào…")
        self.info_lay.addWidget(self.description, 1)
        row = QHBoxLayout()
        row.addWidget(button("Lưu thông tin", self.save_info))
        row.addStretch()
        self.info_lay.addLayout(row)
        return page

    def _build_bar(self):
        bar = QFrame(objectName="bar")
        lay = QVBoxLayout(bar)
        lay.setContentsMargins(18, 10, 18, 12)
        row = QHBoxLayout()
        self.btn_record = button("Ghi (F9)", self.toggle_record)
        self.btn_run = button("Chạy (F10)", self.toggle_run, name="run")
        for b in (self.btn_record, self.btn_run):
            b.setMinimumWidth(110)
            row.addWidget(b)
        row.addSpacing(10)
        self.loops = QSpinBox(specialValueText="Vô hạn", maximum=1000000)
        self.speed = QDoubleSpinBox(minimum=0.1, maximum=10, singleStep=0.1, decimals=2, prefix="×")
        self.speed.setToolTip("Chỉ đổi thời gian chờ giữa các bước, không đổi các bước chờ wave/tiền")
        self.extra = QDoubleSpinBox(maximum=60, singleStep=0.05, decimals=2, suffix=" s")
        for label, widget, key in (("Số vòng", self.loops, "loops"), ("Tốc độ", self.speed, "speed"),
                                   ("Trễ thêm", self.extra, "extra_delay")):
            widget.setValue(self.settings[key])
            widget.valueChanged.connect(lambda v, k=key: self._set_option(k, v))
            row.addWidget(QLabel(label))
            row.addWidget(widget)
        self.intro = QCheckBox("Chạy phần vào trận")
        self.intro.setToolTip("Macro này chỉ có phím và chuột nên không tự biết đang ở sảnh hay đã vào trận")
        self.background = QCheckBox("Chạy ngầm (thử nghiệm)")
        self.background.setToolTip("Gửi thao tác thẳng vào cửa sổ, không chiếm chuột.\n"
                                   "Roblox thường bỏ qua kiểu thao tác này, hãy thử với macro ngắn trước.")
        for widget, key in ((self.intro, "run_intro"), (self.background, "background")):
            widget.setChecked(self.settings[key])
            widget.toggled.connect(lambda v, k=key: self._set_option(k, v))
            row.addWidget(widget)
        row.addStretch()
        lay.addLayout(row)
        self.status = QLabel("Sẵn sàng")
        lay.addWidget(self.status)
        self.log_box = QPlainTextEdit(readOnly=True, maximumBlockCount=500)
        self.log_box.setFixedHeight(92)
        lay.addWidget(self.log_box)
        return bar

    # ================================================================ tiện ích
    def log(self, text):
        self.log_box.appendPlainText(time.strftime("%H:%M:%S  ") + text)

    def warn(self, text):
        QMessageBox.warning(self, APP, text)

    def confirm(self, text, yes, no="Huỷ"):
        box = QMessageBox(QMessageBox.Question, APP, text, parent=self)
        ok = box.addButton(yes, QMessageBox.AcceptRole)
        box.addButton(no, QMessageBox.RejectRole)
        box.exec()
        return box.clickedButton() is ok

    def _set_option(self, key, value):
        self.settings[key] = value
        self.settings.save()

    @property
    def busy(self):
        return self.player is not None or self.recording is not None

    # ================================================================ thư viện
    def reload_library(self, select: Path | None = None):
        self.list.blockSignals(True)
        self.list.clear()
        current = None
        for path in self.library.paths():
            item = QListWidgetItem(path.stem)
            item.setData(Qt.UserRole, str(path))
            self.list.addItem(item)
            if path == select:
                current = item
        self.list.blockSignals(False)
        self._filter(self.search.text())
        self.list.setCurrentItem(current or self.list.item(0))
        if not self.list.count():
            self._show(None, None)

    def _filter(self, text):
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(text.lower() not in item.text().lower())

    def _select(self, item, _previous=None):
        if item is None:
            return
        path = Path(item.data(Qt.UserRole))
        try:
            self._show(path, self.library.load(path))
        except (OSError, model.MacroError) as e:
            self._show(None, None)
            self.title.setText(path.stem)
            self.log(f"Không mở được {path.name}: {e}")

    def _show(self, path, macro):
        self.path, self.macro = path, macro
        self.undo_stack, self.redo_stack = [], []
        self._refresh_all(fresh=True)

    def _refresh_all(self, fresh=False):
        """fresh: vừa mở một macro khác."""
        m = self.macro
        self.title.setText(m["meta"]["name"] or self.path.stem if m else "Chưa chọn macro")
        self._update_enabled()
        self.map.refresh(fresh=fresh)
        self.refresh_steps()
        self.refresh_tasks()
        for old in (self.info_form, self.rebuild_form, self.camera_form):
            if old:
                old.setParent(None)
                old.deleteLater()
        self.info_form = self.rebuild_form = self.camera_form = None
        if not m:
            self.description.clear()
            return
        fields = [model.Field(k, label, "str", "") for k, label in (
            ("name", "Tên"), ("map", "Map"), ("difficulty", "Độ khó"), ("author", "Tác giả"))]
        self.info_form = Form(fields, m["meta"])
        self.info_lay.insertWidget(0, self.info_form)
        self.description.setPlainText(m["meta"]["description"])
        self.rebuild_form = Form(model.REBUILD_FIELDS, m["rebuild"])
        for f in model.REBUILD_FIELDS:
            w = self.rebuild_form.widgets[f.name]
            (w.toggled if f.kind == "bool" else w.valueChanged).connect(self._rebuild_changed)
        self.rebuild_box.layout().addWidget(self.rebuild_form)
        for key, label in self.detect_labels.items():
            v = m["detect"][key]
            label.setText("Chưa chọn" if not v else "Đã có ảnh" if key == "panel_image" else f"({v[0]}, {v[1]})"
                          + (f" cỡ {v[2]}×{v[3]}" if len(v) == 4 else ""))
        self.camera_form = Form(model.CAMERA_FIELDS, m["camera"])
        for f in model.CAMERA_FIELDS:
            w = self.camera_form.widgets[f.name]
            signal = {"bool": "toggled", "choice": "currentIndexChanged"}.get(f.kind, "valueChanged")
            getattr(w, signal).connect(self._camera_changed)
        self.camera_lay.insertWidget(2, self.camera_form)

    def _update_enabled(self):
        busy, has, recording = self.busy, self.macro is not None, self.recording is not None
        self.tabs.setEnabled(has and not busy)
        self.list.setEnabled(not busy)
        for b in (self.btn_new, self.btn_import, self.btn_settings, self.btn_report, self.btn_update):
            b.setEnabled(not busy)
        self.btn_export.setEnabled(has and not busy)
        self.btn_delete.setEnabled(self.list.count() > 0 and not busy)
        for w in (self.loops, self.speed, self.extra, self.intro, self.background):
            w.setEnabled(not busy)
        self.btn_record.setEnabled(self.player is None)
        self.btn_run.setEnabled(has and not recording)
        for b, active, on, off in ((self.btn_record, recording, "Dừng ghi (F9)", "Ghi (F9)"),
                                   (self.btn_run, self.player is not None, "Dừng (F10)", "Chạy (F10)")):
            b.setText(on if active else off)
            b.setProperty("active", active)
            b.style().unpolish(b)
            b.style().polish(b)

    def change(self, edit):
        """Áp dụng một thay đổi lên macro: kiểm tra, lưu file, cho phép hoàn tác."""
        before = model.dumps(self.macro)
        candidate = copy.deepcopy(self.macro)
        edit(candidate)
        candidate = model.clean_macro(candidate)
        if model.dumps(candidate) == before:
            return
        self.library.save(self.path, candidate)
        self.macro = candidate
        self.undo_stack = (self.undo_stack + [before])[-50:]
        self.redo_stack = []

    def _time_travel(self, source, target):
        if not source or self.busy:
            return
        self.map.finish_align(False)
        target.append(model.dumps(self.macro))
        self.macro = model.loads(source.pop())
        self.library.save(self.path, self.macro)
        self._refresh_all()

    def undo(self):
        self._time_travel(self.undo_stack, self.redo_stack)

    def redo(self):
        self._time_travel(self.redo_stack, self.undo_stack)

    def _library_menu(self, pos):
        menu = QMenu(self)
        if self.macro:
            menu.addAction("Nhân bản", lambda: self.reload_library(self.library.add(self.macro)))
        menu.addAction("Mở thư mục macro", lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self.library.folder))))
        menu.exec(self.list.viewport().mapToGlobal(pos))

    def new_macro(self):
        fields = (model.Field("name", "Tên", "str", ""), model.Field("map", "Map", "str", ""),
                  model.Field("difficulty", "Độ khó", "tower", ""))
        dialog = FormDialog("Tạo macro", fields, {}, towers=("",) + model.DIFFICULTIES, parent=self,
                            intro="File được đặt tên theo map và độ khó, ví dụ OilRig_Expert.json.")
        v = dialog.ask()
        if v is None:
            return
        name = v["name"] or " ".join(filter(None, (v["map"], v["difficulty"]))) or "Macro mới"
        macro = model.new_macro(name, v["map"], v["difficulty"], self.settings["author"])
        if self.macro:  # vị trí UI game giống nhau giữa các map nên dùng lại vùng đã chọn
            macro["detect"] = copy.deepcopy(self.macro["detect"])
            macro["detect"]["deselect"] = None
        camera = self._camera_for_map(v["map"])
        if camera:
            macro["camera"] = camera[1]
            macro["steps"].append(model.new_step("camera", delay=1))
        if v["map"] and v["difficulty"] in model.DIFFICULTIES:
            macro["intro"] = plan.way_in(v["map"], v["difficulty"])
        self.reload_library(self.library.add(macro))
        self.tabs.setCurrentWidget(self.map)
        if camera:
            self.log(f"Dùng lại ảnh bản đồ của map này từ {camera[0]}.")

    def import_macro(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Nhập macro hoặc bản đồ", "", "Macro, bản đồ (*.json *.yaml *.yml)")
        last = None
        for path in map(Path, paths):
            try:
                macro, notes = mapfile.loads(storage.read_file(path))
            except (OSError, model.MacroError) as e:
                self.warn(f"Không nhập được {path.name}.\n{e}")
                continue
            camera = None if macro["camera"]["reference"] else self._camera_for_map(macro["meta"]["map"])
            if camera and plan.has_points(macro):
                macro["camera"].update({k: camera[1][k] for k in model.CAMERA_IMAGES})
                notes.append(f"Đang mượn ảnh bản đồ của {camera[0]}, hãy xem các trụ đã nằm đúng chỗ chưa")
            last = self.library.add(macro)
            self.log(f"Đã nhập “{macro['meta']['name']}” ({len(macro['steps'])} bước, "
                     f"{len(macro['tasks'])} tác vụ nền).")
            if notes:
                self.warn(f"Đã nhập {path.name}, có vài chỗ cần xem lại:\n\n• " + "\n• ".join(notes[:12])
                          + (f"\n… và {len(notes) - 12} chỗ khác" if len(notes) > 12 else ""))
        if last:
            self.reload_library(last)

    def export_map(self, suffix):
        """Xuất kế hoạch đặt trụ ra file dễ đọc, dễ sửa tay. suffix: .json hoặc .yaml"""
        path, _ = QFileDialog.getSaveFileName(self, "Xuất bản đồ", f"{storage.file_stem(self.macro)}.map{suffix}",
                                              f"Bản đồ (*{suffix})")
        if not path:
            return
        text, lost = mapfile.dumps(self.macro, suffix == ".yaml")
        try:
            storage.write_atomic(Path(path), text)
        except OSError as e:
            self.warn(f"Không lưu được file.\n{e}")
            return
        self.log(f"Đã xuất bản đồ ra {path}")
        if lost:
            self.log(f"File bản đồ không chứa được: {', '.join(lost)}. Cần đủ mọi thứ thì bấm “Xuất file”.")

    def export_macro(self):
        path, _ = QFileDialog.getSaveFileName(self, "Xuất macro", storage.file_stem(self.macro) + ".json",
                                              "Macro (*.json)")
        if path:
            try:
                self.library.save(Path(path), self.macro)
                self.log(f"Đã xuất ra {path}")
            except OSError as e:
                self.warn(f"Không lưu được file.\n{e}")

    def delete_macro(self):
        item = self.list.currentItem()
        if item and self.confirm(f"Xoá hẳn macro “{item.text()}”?", "Xoá"):
            Path(item.data(Qt.UserRole)).unlink(missing_ok=True)
            self.reload_library()

    # ================================================================ timeline
    @property
    def section_key(self):
        return self.section.currentData()

    def refresh_steps(self, select=None):
        steps = self.live if self.live is not None else self.macro[self.section_key] if self.macro else []
        self.intro.setVisible(bool(self.macro and self.macro["intro"]) and not model.knows_match(self.macro))
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(steps))
        for r, s in enumerate(steps):
            cells = (str(r + 1), model.when(s), model.STEP_TYPES[s["type"]].label, model.describe(s), s["note"])
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if not s["enabled"]:
                    item.setForeground(QColor("#626c7a"))
                    font = item.font()
                    font.setStrikeOut(True)
                    item.setFont(font)
                elif c == 4 and text.startswith(REVIEW):
                    item.setForeground(QColor("#f0a63a"))
                elif c in (0, 4):
                    item.setForeground(QColor("#8d97a5"))
                self.table.setItem(r, c, item)
        self.table.setUpdatesEnabled(True)
        self.empty.setVisible(not steps)
        if select is not None:
            self.table.clearSelection()
            self.table.setSelectionMode(QAbstractItemView.MultiSelection)
            for r in select:
                self.table.selectRow(r)
            self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
            if select:
                self.table.scrollToItem(self.table.item(select[0], 0))

    def selected(self):
        return sorted({i.row() for i in self.table.selectionModel().selectedRows()})

    def change_steps(self, edit, select=None):
        """edit(list) sửa danh sách bước của phần đang xem."""
        key = self.section_key
        try:
            self.change(lambda m: edit(m[key]))
        except model.MacroError as e:
            self.warn(str(e))
            return
        self.refresh_steps(select)
        self.map.refresh()

    def capture(self):
        if not self.game.available:
            raise RuntimeError("chỉ chụp được trên Windows, hãy dùng “Mở ảnh có sẵn”")
        if not self.game.find():
            raise RuntimeError("không tìm thấy cửa sổ Roblox")
        self.game.ref = (self.macro["window"]["width"], self.macro["window"]["height"])
        self.game.align()
        # Cửa sổ app có thể đang che game: đưa game lên trước, chụp, rồi quay lại.
        self.game.activate()
        time.sleep(0.3)
        img = backend.frame(self.game)
        if img is None:
            raise RuntimeError("không đọc được hình từ cửa sổ Roblox")
        return img

    def pick(self, mode, points=(), picture=None):
        """picture: chọn trên ảnh này thay vì ảnh chụp cửa sổ game."""
        size = (self.macro["window"]["width"], self.macro["window"]["height"])
        picker = Picker(mode, self.capture, size, QApplication.activeModalWidget() or self, points, picture)
        QTimer.singleShot(0, lambda: (picker.raise_(), picker.activateWindow()))
        return picker if picker.exec() == QDialog.Accepted else None

    def _ask_step(self, step):
        spec = model.STEP_TYPES[step["type"]]
        towers, pick = model.tower_names(self.macro["intro"] + self.macro["steps"]), self.pick
        if step["type"] in ("place", "ability"):        # chỗ trên bản đồ: chọn trên ảnh bản đồ, vì camera lúc này có thể khác
            picture = vision.decode_image(self.macro["camera"]["reference"])
            pick = partial(self.pick, picture=picture)
        v = FormDialog(spec.label, spec.fields + model.COMMON_FIELDS, step, pick, towers, self).ask()
        return None if v is None else {"type": step["type"], **v}

    def add_step(self, kind):
        values = {}
        if kind == "place":
            names = model.tower_names(self.macro["steps"])
            n = len(names) + 1
            while f"Trụ {n}" in names:
                n += 1
            values["tower"] = f"Trụ {n}"
        step = self._ask_step(model.new_step(kind, **values))
        if step:
            rows = self.selected()
            at = rows[-1] + 1 if rows else self.table.rowCount()
            self.change_steps(lambda s: s.insert(at, step), [at])

    def edit_step(self):
        rows = self.selected()
        if rows:
            step = self._ask_step(self.macro[self.section_key][rows[0]])
            if step:
                self.change_steps(lambda s: s.__setitem__(rows[0], step), [rows[0]])

    def duplicate_steps(self):
        rows = self.selected()
        if rows:
            at = rows[-1] + 1
            self.change_steps(lambda s: s.__setitem__(slice(at, at), [dict(s[r]) for r in rows]),
                              list(range(at, at + len(rows))))

    def delete_steps(self):
        rows = self.selected()
        if rows:
            left = self.table.rowCount() - len(rows)
            self.change_steps(lambda s: s.__setitem__(slice(None), [x for i, x in enumerate(s) if i not in rows]),
                              [min(rows[0], left - 1)] if left else [])

    def move_steps(self, by):
        rows = self.selected()
        if not rows or rows[0] + by < 0 or rows[-1] + by >= self.table.rowCount():
            return

        def edit(s):
            for r in rows if by < 0 else reversed(rows):
                s[r], s[r + by] = s[r + by], s[r]
        self.change_steps(edit, [r + by for r in rows])

    def toggle_steps(self):
        rows = self.selected()
        if rows:
            on = not self.macro[self.section_key][rows[0]]["enabled"]
            self.change_steps(lambda s: [s[r].update(enabled=on) for r in rows], rows)

    def set_delays(self):
        rows = self.selected()
        if not rows:
            return
        value, ok = QInputDialog.getDouble(self, APP, f"Chờ trước mỗi bước, áp dụng cho {len(rows)} bước (giây):",
                                           self.macro[self.section_key][rows[0]]["delay"], 0, 86400, 3)
        if ok:
            self.change_steps(lambda s: [s[r].update(delay=value) for r in rows], rows)

    def smart_convert(self):
        keys = (self.settings["key_upgrade_top"], self.settings["key_upgrade_bottom"])
        steps, found = model.smart_convert(self.macro[self.section_key], keys)
        if not found:
            self.log("Không có cặp “phím 1-6 + click” hay “click trụ + phím nâng cấp” nào để gộp.")
            return
        self.change_steps(lambda s: s.__setitem__(slice(None), steps), [])
        self.log(f"Đã gộp thành {found} bước Đặt trụ / Nâng cấp. Ctrl+Z để hoàn tác.")

    def convert_clicks(self):
        steps, found = model.to_image_clicks(self.macro[self.section_key], self.selected())
        if not found:
            self.log("Hãy chọn các bước Click chuột trái được ghi bằng F9 (bước thêm tay không có ảnh kèm theo).")
            return
        self.change_steps(lambda s: s.__setitem__(slice(None), steps), self.selected())
        self.log(f"Đã đổi {found} bước thành Click hình ảnh. Nhấp đúp để xem hoặc cắt lại ảnh mẫu.")

    # ================================================================ tác vụ nền, nhận diện, thông tin
    def refresh_tasks(self):
        self.tasks.blockSignals(True)
        self.tasks.clear()
        for t in self.macro["tasks"] if self.macro else []:
            item = QListWidgetItem(f"{t['name']}  ·  {model.TASK_TYPES[t['type']].label}  ·  "
                                   f"{model.describe(t)}  ·  mỗi {t['interval']:g}s")
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if t["enabled"] else Qt.Unchecked)
            self.tasks.addItem(item)
        self.tasks.blockSignals(False)

    def _task_checked(self, item):
        row = self.tasks.row(item)
        self.change(lambda m: m["tasks"][row].update(enabled=item.checkState() == Qt.Checked))

    def edit_task(self, kind=None):
        row = self.tasks.currentRow()
        if kind is None and row < 0:
            return
        task = model.new_task(kind) if kind else self.macro["tasks"][row]
        spec = model.TASK_TYPES[task["type"]]
        v = FormDialog(spec.label, spec.fields, task, self.pick, parent=self).ask()
        if v is None:
            return
        new = {"type": task["type"], **v}
        self.change(lambda m: m["tasks"].append(new) if kind else m["tasks"].__setitem__(row, new))
        self.refresh_tasks()

    def delete_task(self):
        row = self.tasks.currentRow()
        if row >= 0:
            self.change(lambda m: m["tasks"].pop(row))
            self.refresh_tasks()

    def _rebuild_changed(self, *_):
        values = self.rebuild_form.values()
        self.change(lambda m: m.__setitem__("rebuild", values))

    def _camera_changed(self, *_):
        values = self.camera_form.values()
        self.change(lambda m: m["camera"].update(values))

    def _camera_for_map(self, map_name, other_than=None):
        """(tên file, hồ sơ camera) của macro đầu tiên cùng map đã có ảnh bản đồ, hoặc None."""
        wanted = map_name.strip().lower()
        for path in self.library.paths() if wanted else ():
            if path == other_than:
                continue
            try:
                other = self.library.load(path)
            except (OSError, model.MacroError):
                continue
            if other["meta"]["map"].lower() == wanted and other["camera"]["reference"]:
                return path.stem, other["camera"]
        return None

    def reuse_camera(self):
        found = self._camera_for_map(self.macro["meta"]["map"], self.path)
        if not found:
            self.log("Không có macro nào khác cùng tên map (tab Thông tin) đã có ảnh bản đồ.")
            return
        self._apply_camera(found[1])
        self.log(f"Đã dùng ảnh bản đồ của {found[0]}.")

    def _apply_camera(self, profile):
        """Đổi ảnh bản đồ, các trụ đã chấm dời theo."""
        known = []

        def edit(m):
            known.append(plan.change_picture(m, profile))
            if not any(s["type"] == "camera" for s in m["intro"] + m["steps"]):
                m["steps"].insert(0, model.new_step("camera", delay=1))
        self.change(edit)
        self._refresh_all()
        if plan.has_points(self.macro):
            self.log("Các trụ đã chấm được dời theo sang ảnh mới." if known[0] else
                     "Không so được ảnh mới với ảnh cũ nên các trụ giữ nguyên chỗ trên ảnh. Nếu bị lệch, bấm “Căn lại”.")

    def pick_detect(self, key):
        mode = {"deselect": "point", "panel_image": "image"}.get(key, "region")
        picker = self.pick(mode)
        if picker:
            value = {"point": lambda: picker.points()[0], "image": picker.image, "region": picker.region}[mode]()
            self.change(lambda m: m["detect"].__setitem__(key, value))
            self._refresh_all()

    def test_ocr(self, key):
        region = self.macro["detect"][key]
        if not region:
            self.log("Hãy chọn vùng trước khi đọc thử.")
            return
        try:
            text = vision.read_line(vision.crop(self.capture(), region))
        except Exception as e:
            self.log(f"Không đọc được: {e}")
            return
        value = (vision.parse_wave if key == "wave_region" else vision.parse_money)(text)
        self.log(f"Chữ nhìn thấy: “{text}” → " + (f"{value:,}" if value is not None else "không ra số, "
                 "hãy khoanh lại vùng sát con số hơn"))
        self.activateWindow()

    def save_info(self):
        meta = {**self.info_form.values(), "description": self.description.toPlainText()}
        self.change(lambda m: m.__setitem__("meta", meta))
        self.title.setText(self.macro["meta"]["name"] or self.path.stem)
        self.log("Đã lưu thông tin macro.")

    def edit_settings(self):
        v = FormDialog("Cài đặt", storage.SETTING_FIELDS, self.settings, parent=self).ask()
        if v is not None:
            self.settings.update(v)
            self.settings.save()
            self.game = backend.create(self.settings["window_title"])
            if self.listener:
                self.listener.backend = self.game

    def pack_report(self):
        if not report.sessions():
            self.log("Chưa có lần chạy hay ghi nào để gói.")
            return
        if not self.confirm("Gói này gồm nhật ký, macro và ảnh chụp cửa sổ Roblox của 3 lần chạy/ghi gần nhất. Ảnh có thể "
                            "thấy tên người chơi và khung chat, nên chỉ gửi cho người tin được.\n\nLink server riêng và "
                            "tên tác giả không nằm trong gói.", "Chọn chỗ lưu"):
            return
        path, _ = QFileDialog.getSaveFileName(self, "Lưu gói báo lỗi", time.strftime("TDXMacro-loi-%Y%m%d-%H%M.zip"),
                                              "Zip (*.zip)")
        if path:
            try:
                count = report.pack(Path(path), self.settings)
                self.log(f"Đã gói {count} lần gần nhất vào {path}")
            except OSError as e:
                self.warn(f"Không lưu được file.\n{e}")

    # ================================================================ ghi
    def start_listener(self):
        if self.game.available:
            self.listener = InputListener(self.game, self.bridge.hotkey.emit)
            self.listener.start()
            self.game.stay_awake()
            Job(lambda _: vision.warm_up(), self).start()
        else:
            self.log("Máy này không phải Windows: chỉ soạn được macro, không ghi hay chạy được.")

    def _on_hotkey(self, name):
        if QApplication.activeModalWidget():
            return
        if name == "f10" and self.recording:
            self.recording.undo()
        elif name == "f9" and self.btn_record.isEnabled():
            self.toggle_record()
        elif name == "f10" and self.btn_run.isEnabled():
            self.toggle_run()

    def _watch(self, kind, emit, look):
        """Hàm nhận sự kiện từ luồng chạy/ghi: chép vào hộp đen rồi chuyển về giao diện."""
        try:
            box = report.BlackBox(kind, self.macro)
        except OSError as e:
            self.log(f"Không ghi được nhật ký: {e}")
            box = None
        self.box = box

        def on_event(what, value):
            if box:
                try:
                    box.event(what, value, look())
                except (OSError, ValueError, cv2.error):    # hỏng nhật ký thì vẫn phải chơi tiếp
                    pass
            emit(what, value)
        return on_event

    def toggle_record(self):
        if not self.listener:
            self.warn("Chỉ ghi được trên Windows.")
            return
        if self.recording:
            self.recording.stop()
            self.status.setText("Đang dừng ghi…")
            return
        if not self.game.find():
            self.warn("Không tìm thấy cửa sổ Roblox. Hãy mở game trước.")
            return
        if not self.macro:
            self.reload_library(self.library.add(model.new_macro(author=self.settings["author"])))
        self.game.ref = (self.macro["window"]["width"], self.macro["window"]["height"])
        if not self.game.align():
            self.log("Không đưa được cửa sổ về kích thước chuẩn. Nếu đang toàn màn hình, nhấn F11 để thoát.")
        self.game.activate()
        recording = Recording(copy.deepcopy(self.macro), self.game, dict(self.settings), self.listener)
        recording.notify = self._watch("ghi", self.bridge.recording.emit, lambda: recording.img)
        rows = self.selected()
        self._insert_at = rows[-1] + 1 if rows else None
        self.recording, self.live, self.recording_since = recording, [], time.monotonic()
        self.tabs.setCurrentWidget(self.steps_page)
        self.refresh_steps()
        self._update_enabled()
        self.status.setText("Đang ghi")
        self.strip.follow(self.game)
        self.strip.say("F9 dừng ghi, F10 bỏ thao tác vừa rồi")
        recording.start()

    def _on_recording(self, kind, value):
        if not self.recording:
            return
        if kind in ("log", "odd"):
            self.log(value)
            self.strip.say(value)
        elif kind == "steps":
            self.live = value
            self.refresh_steps()
            self.table.scrollToBottom()
        elif kind == "ready":
            QApplication.beep()
            self.log("Camera xong, chơi thôi! Cứ chơi như bình thường: đi lại, zoom, xoay camera đều được.")
            self.strip.say("Chơi thôi!")
        elif kind == "view":
            seconds = int(time.monotonic() - self.recording_since)
            text = f"Đang ghi {seconds // 60:02}:{seconds % 60:02}  |  {view_text(*value)}"
            self.status.setText(f"{text}  |  {len(self.live)} bước. F9 để dừng, F10 để bỏ bước vừa rồi.")
            self.strip.follow(self.game)
            self.strip.state(text)
        elif kind == "finished":
            self._finish_record(value)

    def _finish_record(self, error):
        recording, self.recording, self.live = self.recording, None, None
        self.strip.hide()
        QApplication.alert(self)
        self.status.setText("Sẵn sàng")
        self._update_enabled()
        if error:
            self.log(f"Lỗi khi ghi: {error}")
        before, during = recording.result()
        if recording.matched:
            self._keep_match(recording, before, during)
        else:
            self._keep_plain(before if self.section_key == "intro" else recording.session.learner.plain())
        if self.box:
            self.box.save("recorded.json", self.macro)
            self.box.close()

    def _keep_match(self, recording, before, during):
        """Đưa trận vừa ghi vào macro."""
        if not during and not before:
            self.refresh_steps()
            self.log("Chưa thấy thao tác nào trong trận.")
            return

        def edit(m):
            if recording.camera and during:
                plan.change_picture(m, recording.camera)
            if before:
                m["intro"] = before
                m["meta"]["map"] = m["meta"]["map"] or next((s["text"].title() for s in before if s["type"] == "pick_map"), "")
            if during:
                m["steps"] = during
                m["rebuild"]["enabled"] = True
        old = [s for s in self.macro["steps"] if s["type"] != "camera"]
        if during and old and not self.confirm(
                f"{recording.summary(during)}\n\nMacro “{self.macro['meta']['name']}” đang có sẵn {len(old)} bước. "
                "Thay bằng trận vừa ghi, hay lưu trận vừa ghi thành một macro mới?", "Thay bước cũ", "Lưu macro mới"):
            fresh = copy.deepcopy(self.macro)
            edit(fresh)
            self.reload_library(self.library.add(model.clean_macro(fresh)))
        else:
            self.change(edit)
        self.section.setCurrentIndex(0 if during else 1)
        self._refresh_all()
        if during and self.macro["camera"]["reference"]:
            self.tabs.setCurrentWidget(self.map)
        if before:
            self.log(f"Phần vào trận: {len(before)} bước.")
        if during:
            self.log(recording.summary(during))
            self.log("Nhấn F10 để macro chơi lại. Đứng ở sảnh, ở màn bỏ phiếu hay đã vào trận đều được, macro tự biết.")

    def _keep_plain(self, steps):
        """Không thấy trận TDX nào: chèn thao tác thô vào phần đang xem."""
        self.refresh_steps()
        if not steps:
            self.log("Không ghi được thao tác nào trong cửa sổ Roblox.")
            return
        at = self.table.rowCount() if self._insert_at is None else self._insert_at
        self.change_steps(lambda s: s.__setitem__(slice(at, at), steps), list(range(at, at + len(steps))))
        self.log(f"Đã ghi {len(steps)} bước.")
        if self.section_key == "steps":
            self.log("Không nhận ra trận TDX nào trên màn hình nên chỉ ghi được phím và chuột. Nếu lúc đó đang trong trận, "
                     "hãy bấm “Gói báo lỗi” để tìm nguyên nhân.")
            if any(s["type"] == "drag" and s["button"] == "right" for s in steps):
                self.log("Có thao tác xoay camera bằng chuột phải, phát lại thường bị lệch.")

    # ================================================================ chạy
    def toggle_run(self):
        if self.player:
            self.player.stop()
            self.status.setText("Đang dừng…")
        else:
            self.run_macro()

    def run_macro(self, from_selected=False, preview=False):
        """preview: chỉ căn camera rồi rê chuột qua các chỗ đặt trụ."""
        if self.player or not self.macro:
            return
        if not self.game.available:
            self.warn("Chỉ chạy được macro trên Windows.")
            return
        found = model.problems(self.macro)
        if found:
            self.warn("Cần sửa trước khi chạy:\n\n• " + "\n• ".join(found[:10])
                      + (f"\n… và {len(found) - 10} lỗi khác" if len(found) > 10 else ""))
            return
        start = 0
        if from_selected:
            self.section.setCurrentIndex(0)
            start = (self.selected() or [0])[0]
        part = from_selected or preview
        options = Options(1 if part else self.loops.value(), self.speed.value(), self.extra.value(),
                          self.intro.isChecked() and not part, preview=preview, start_index=start)
        self._start(copy.deepcopy(self.macro), options, self.background.isChecked() and not preview)
        if preview:
            self.status.setText("Đang rê thử, đừng chạm chuột…")

    def _start(self, macro, options, background, then=None):
        """then: hàm gọi khi chạy xong không lỗi."""
        game = backend.create(self.settings["window_title"], background)
        self.player = player = Player(macro, game, dict(self.settings), options)
        player._notify = self._watch("chay", self.bridge.player.emit, lambda: player.last_img)
        self._then = then
        self._run_state = {"loop": 1, "step": "", "wave": None, "money": None, "latency": None, "view": None}
        self.log("Bắt đầu chạy.")
        self.status.setText("Đang chạy")
        self._update_enabled()
        self.player.start()

    def calibrate_camera(self):
        if not self.game.available:
            self.warn("Chỉ căn được camera trên Windows.")
            return
        macro = copy.deepcopy(self.macro)
        macro.update(steps=[], intro=[], tasks=[])
        self._start(macro, Options(snapshot=True), False, self._save_camera)
        self.status.setText("Đang căn camera, đừng chạm chuột…")

    def _save_camera(self, player):
        self._apply_camera(player.snapshot)
        self.change(lambda m: plan.set_prices(m, player.prices))
        self.map.refresh()
        self.tabs.setCurrentWidget(self.map)
        self.log("Đã chụp map. Ảnh phải nhìn từ trên xuống; thấy bầu trời thì xem tab Camera.")
        self.activateWindow()

    def _on_player(self, kind, value):
        if kind == "log":
            self.log(value)
            self.strip.say(value)
            return
        if kind == "finished":
            self.strip.hide()
            if self.box:
                self.box.close()
            stopped = self.player._stop_event.is_set()
            then, player = self._then, self.player
            self._then = self.player = None
            self.status.setText(f"Đã dừng: {value}" if value else "Sẵn sàng")
            self._update_enabled()
            if then and not value and not stopped:
                then(player)
            return
        if kind == "step":
            section, index = value
            if not self._then and self.section_key == section:
                self.table.clearSelection()
                self.table.selectRow(index)
            if not self._then and section == "steps":
                self.map.follow(index)
            step = self.player.macro[section][index]
            value = f"{'vào trận ' if section == 'intro' else ''}bước {index + 1}: {model.STEP_TYPES[step['type']].label}"
        self._run_state[kind] = value
        if self.player and self.player._stop_event.is_set():
            return
        s, total = self._run_state, self.loops.value()
        text = f"Vòng {s['loop']}/{total or '∞'}, {s['step']}"
        if s["view"]:
            text += f"  |  {view_text(*s['view'])}"
        if s["wave"] is not None:
            text += f"  |  wave {s['wave']}"
        if s["money"] is not None:
            text += f"  |  tiền {s['money']:,}"
        if s["latency"]:
            text += f"  |  phản hồi {s['latency']:.1f}s"
        won, lost = self.player.results["win"], self.player.results["lose"]
        if won or lost:
            text += f"  |  {won} thắng, {lost} thua"
        self.status.setText(text)
        self.strip.follow(self.player.game)
        self.strip.state(text)

    # ================================================================ cập nhật
    def check_update(self, manual=False):
        if not REPO:
            if manual:
                self.log("Bản chạy từ mã nguồn không có kênh cập nhật. Hãy dùng bản tải từ GitHub Releases.")
            return
        self.btn_update.setEnabled(False)
        job = Job(lambda _: updater.check(), self)

        def done(release, error):
            self.btn_update.setEnabled(not self.busy)
            if error:
                if manual:
                    self.log(f"Không kiểm tra được cập nhật: {error}")
            elif release is None:
                if manual:
                    self.log(f"Bạn đang dùng bản mới nhất ({VERSION}).")
            elif manual:
                self._offer(release)
            else:
                self.log(f"Có bản mới {release.version}. Bấm “Cập nhật” để cài.")
            if release:
                self.btn_update.setText(f"Cập nhật lên {release.version}")
        job.done.connect(done)
        job.finished.connect(job.deleteLater)
        job.start()

    def _offer(self, release):
        install = updater.can_install(release)
        if not self.confirm(f"Có bản mới {release.version} (đang dùng {VERSION}).\n\n{release.notes[:1200]}",
                            "Cập nhật và mở lại" if install else "Mở trang tải"):
            return
        if not install:
            QDesktopServices.openUrl(QUrl(release.page))
            return
        import sys
        exe = Path(sys.executable)
        box = QProgressDialog("Đang tải bản mới…", None, 0, 100, self)
        box.setWindowModality(Qt.ApplicationModal)
        box.setMinimumDuration(0)
        box.setAutoClose(False)
        box.setValue(0)
        job = Job(lambda j: updater.download(release, exe.with_name(exe.name + ".new"), j.progress.emit), self)
        job.progress.connect(box.setValue)

        def done(new, error):
            box.close()
            try:
                if error:
                    raise error
                updater.swap(new, exe)
                updater.restart(exe)
            except Exception as e:
                self.warn(f"Cập nhật thất bại, bản hiện tại vẫn dùng được.\n{e}\n\n"
                          "Nếu ứng dụng nằm trong Program Files, hãy chuyển nó sang thư mục khác.")
                return
            self.close()
        job.done.connect(done)
        job.finished.connect(job.deleteLater)
        job.start()

    def closeEvent(self, event):
        for thread in filter(None, (self.player, self.recording)):
            thread.stop()
            thread.join(3)
        self.strip.close()
        if self.listener:
            self.listener.stop()
        for job in self.findChildren(Job):
            job.wait(3000)
        event.accept()
