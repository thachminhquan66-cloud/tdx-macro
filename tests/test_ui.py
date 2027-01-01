import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtWidgets import QApplication

from fake_game import FakeClock, FakeGame
from tdxmacro import model, storage
from tdxmacro.model import new_step, new_task
from tdxmacro.ui.forms import Form
from tdxmacro.ui.main_window import MainWindow
from tdxmacro.ui.theme import STYLE

app = QApplication.instance() or QApplication([])


@pytest.fixture
def win(tmp_path):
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


def test_calibrate_saves_reference_and_adds_step(win, monkeypatch):
    from tdxmacro import backend, vision
    game = FakeGame(FakeClock())
    game.pitch = 200
    monkeypatch.setattr(backend, "create", lambda *a: game)
    monkeypatch.setattr("tdxmacro.ui.main_window.time.sleep", lambda s: None)
    win.game = game
    win.calibrate_camera()
    win.player.join(20)
    for _ in range(50):
        app.processEvents()
    assert win.player is None and game.pitch == 0
    assert [s["type"] for s in win.macro["steps"]] == ["camera"] + ["key"] * 4
    reference = vision.decode_image(win.macro["detect"]["camera_ref"])
    assert vision.view_shift(reference, backend.frame(game))[0] > 0.9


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
