import os
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtWidgets import QApplication

from fake_game import FakeClock, FakeGame
from fake_tdx import Human, TdxGame
from tdxmacro import model, report, storage
from tdxmacro.model import new_step, new_task
from tdxmacro.ui.forms import Form
from tdxmacro.ui.main_window import MainWindow
from tdxmacro.ui.theme import STYLE

app = QApplication.instance() or QApplication([])


@pytest.fixture
def win(tmp_path, monkeypatch):
    monkeypatch.setenv("TDXMACRO_DATA", str(tmp_path / "data"))
    app.setStyleSheet(STYLE)
    lib = storage.Library(tmp_path / "macros")
    m = model.new_macro("Demo", "Oil Rig", "Expert")
    m["steps"] = [new_step("key", key=k) for k in "abcd"]
    m["tasks"] = [new_task("spam", name="S")]
    lib.add(m)
    w = MainWindow(lib, storage.Settings(tmp_path / "s.json"))
    yield w
    w.close()


def keys(w):
    return "".join(s["key"] for s in w.macro["steps"])


def test_edit_undo_and_autosave(win):
    win.refresh_steps([1, 2])
    win.move_steps(-1)
    assert keys(win) == "bcad" and win.selected() == [0, 1]
    win.duplicate_steps()
    assert keys(win) == "bcbcad"
    win.delete_steps()
    assert keys(win) == "bcad"
    win.toggle_steps()
    for _ in range(4):
        win.undo()
    assert keys(win) == "abcd"
    win.redo()
    assert keys(win) == "bcad" and win.library.load(win.path) == win.macro


def test_forms_round_trip_every_type():
    for specs, make, common in ((model.STEP_TYPES, new_step, model.COMMON_FIELDS), (model.TASK_TYPES, new_task, ())):
        for kind, spec in specs.items():
            item = make(kind)
            assert {"type": kind, **Form(spec.fields + common, item).values()} == item
    assert Form(storage.SETTING_FIELDS, {}).values()["place_id"] == "9503261072"


def test_rebuild_and_task_toggle(win):
    win.rebuild_form.widgets["enabled"].setChecked(True)
    win.tasks.item(0).setCheckState(win.tasks.item(0).checkState().Unchecked)
    saved = win.library.load(win.path)
    assert saved["rebuild"]["enabled"] and not saved["tasks"][0]["enabled"]


def test_run_updates_ui(win, monkeypatch):
    from tdxmacro import backend
    game = FakeGame(FakeClock())
    monkeypatch.setattr(backend, "create", lambda *a: game)
    win.game = game
    win.run_macro()
    assert win.player and not win.tabs.isEnabled()
    win.player.join(20)
    for _ in range(20):
        app.processEvents()
    assert win.player is None and win.tabs.isEnabled()
    assert [e[1] for e in game.log if e[0] == "kdown"] == list("abcd")


def test_calibrate_saves_profile_and_same_map_reuses_it(win, monkeypatch):
    from fake_game import FakeCamera
    from tdxmacro import backend
    from tdxmacro.ui import main_window
    game = FakeCamera(SimpleNamespace(now=time.monotonic))  # player ở đây chạy theo giờ thật
    monkeypatch.setattr(backend, "create", lambda *a: game)
    win.game = game
    win.calibrate_camera()
    win.player.join(30)
    for _ in range(50):
        app.processEvents()
    assert win.player is None and game.pitch == 80, win.log_box.toPlainText()
    assert [s["type"] for s in win.macro["steps"]] == ["camera"] + ["key"] * 4
    profile = win.macro["camera"]
    assert profile["reference"] and profile["ui_mask"] and not win.camera_label.pixmap().isNull()
    monkeypatch.setattr(main_window.FormDialog, "ask", lambda self: {"name": "", "map": "oil rig", "difficulty": "Elite"})
    win.new_macro()
    assert win.macro["meta"]["difficulty"] == "Elite" and win.macro["camera"] == profile
    assert [s["type"] for s in win.macro["steps"]] == ["camera"]
    win.camera_form.widgets["max_resets"].setValue(7)
    assert win.library.load(win.path)["camera"]["max_resets"] == 7


def test_convert_recorded_clicks(win):
    win.change(lambda m: m.update(steps=[new_step("click", image="AAAA"), new_step("click")]))
    win.refresh_steps([0, 1])
    win.convert_clicks()
    assert [s["type"] for s in win.macro["steps"]] == ["click_image", "click"]


def test_broken_file_does_not_crash(win):
    (win.library.folder / "AAA.json").write_text("{")
    win.reload_library()
    assert win.macro is None
    win.list.setCurrentRow(1)
    assert win.macro["meta"]["name"] == "Demo"


# ---------------------------------------------------------------- ghi trận
def finish(win, seconds=5):
    end = time.monotonic() + seconds
    while win.recording and time.monotonic() < end:
        app.processEvents()
        time.sleep(.02)
    assert win.recording is None, win.log_box.toPlainText()


class LiveGame(TdxGame):
    """Trận chạy theo giờ thật, luồng ghi và người chơi cùng đụng vào."""

    def __init__(self, **options):
        import threading
        self.lock = threading.RLock()

        def sleep(seconds):
            app.processEvents()
            time.sleep(seconds)
        super().__init__(SimpleNamespace(now=time.perf_counter, sleep=sleep), **options)

    def capture(self):
        with self.lock:
            return super().capture()

    def key(self, name, down):
        with self.lock:
            super().key(name, down)

    def mouse(self, button, down):
        with self.lock:
            super().mouse(button, down)


def test_record_a_whole_match(win, tmp_path, monkeypatch):
    """F9, chơi một trận, app tự dừng khi thắng và macro đã có đủ các bước."""
    win.change(lambda m: (m["camera"].update(pitch="none", zoom="none"), m.update(steps=[])))
    win.game = LiveGame(waves=1, wave_seconds=14, cash=3000)
    win.listener = human = Human(win.game)
    human.stop = lambda: None
    win._on_hotkey("f9")
    assert win.recording and not win.tabs.isEnabled()
    human.wait(2)
    human.place(1, (700, 700), after=.8)
    human.key("e", after=.8)
    human.place(2, (900, 760), after=.8)
    human.key("r", after=1.4)
    assert win.table.rowCount() == 4, win.log_box.toPlainText()
    win._on_hotkey("f10")           # bỏ lần nâng vừa rồi
    finish(win, 15)
    assert [(s["type"], s["tower"]) for s in win.macro["steps"]] == [
        ("place", "Scout #1"), ("upgrade", "Scout #1"), ("place", "Sniper #1")]
    assert win.macro["rebuild"]["enabled"] and win.library.load(win.path) == win.macro
    assert "Trận THẮNG: 2 lần đặt trụ, 1 lần nâng cấp" in win.log_box.toPlainText()
    assert win.table.item(0, 1).text().startswith("W1") and win.btn_record.text() == "Ghi (F9)"
    # Ghi lần nữa vào macro đã có bước: hỏi trước, chọn “lưu macro mới” thì macro cũ còn nguyên.
    old, asked = win.path, []
    monkeypatch.setattr(win, "confirm", lambda text, *a: asked.append(text) or False)
    win.game = LiveGame(waves=1, wave_seconds=5, cash=3000)
    win.listener = human = Human(win.game)
    human.stop = lambda: None
    win.toggle_record()
    human.wait(1.5)
    human.place(3, (700, 700), after=.8)
    finish(win, 8)
    assert len(asked) == 1 and win.path != old and len(win.library.load(old)["steps"]) == 3
    assert [s["tower"] for s in win.macro["steps"]] == ["Cryo Mortar #1"]
    # Gói báo lỗi có đủ nhật ký, macro và ảnh, không có thông tin riêng.
    import zipfile
    win.settings.update(server_link="https://www.roblox.com/share?code=BIMAT", author="TenThat")
    assert report.pack(tmp_path / "loi.zip", win.settings) == 2
    with zipfile.ZipFile(tmp_path / "loi.zip") as z:
        names = [n.split("/")[-1] for n in z.namelist()]
        everything = b"".join(z.read(n) for n in z.namelist())
    assert {"settings.json", "log.txt", "hud.jsonl", "macro.json", "recorded.json"} <= set(names)
    assert any(n.endswith(".jpg") for n in names) and b"BIMAT" not in everything and b"TenThat" not in everything


def test_record_without_a_match(win):
    """Ngoài trận TDX thì vẫn ghi được phím chuột như trước."""
    class Hands:
        recording, sent = False, False

        def begin(self):
            pass

        def end(self):
            pass

        def stop(self):
            pass

        def take(self, before):
            now, done, self.sent = time.perf_counter() - 1, self.sent, True
            return ([], {}) if done else ([(now, "key", "h", True), (now + .05, "key", "h", False)], {})
    win.game, win.listener = FakeGame(FakeClock()), Hands()
    win.refresh_steps([0])
    win.toggle_record()
    for _ in range(60):
        app.processEvents()
        time.sleep(.02)
    win.toggle_record()
    finish(win)
    assert keys(win) == "ahbcd" and "chỉ ghi được phím và chuột" in win.log_box.toPlainText()


def test_run_from_selected_step(win, monkeypatch):
    """Chạy thử từ bước đang chọn: bỏ qua các bước phía trên, không biến thành chụp góc camera."""
    from tdxmacro import backend
    game = FakeGame(FakeClock())
    monkeypatch.setattr(backend, "create", lambda *a: game)
    win.game = game
    win.refresh_steps([2])
    win.run_macro(from_selected=True)
    win.player.join(20)
    for _ in range(20):
        app.processEvents()
    assert [e[1] for e in game.log if e[0] == "kdown"] == list("cd")
