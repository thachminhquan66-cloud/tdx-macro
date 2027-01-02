"""Tab Bản đồ: chấm trụ, kéo, xếp thứ tự, căn lại, đổi ảnh, nhập và xuất file."""
import json
import math
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import cv2
import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from fake_game import FakeCamera, FakeClock
from fake_tdx import TdxGame, replay
from tdxmacro import compass, mapfile, model, plan, storage, vision
from tdxmacro.backend import frame
from tdxmacro.camera import unstretch
from tdxmacro.player import Options, Player
from tdxmacro.ui import main_window, map_editor
from tdxmacro.ui.forms import Form

app = QApplication.instance() or QApplication([])


def photo(**view):
    """Ảnh chụp map khi đứng ở một chỗ, nhìn một hướng."""
    game = FakeCamera(FakeClock(), pitch=80, dist=100, **view)
    return game, {"reference": vision.encode_photo(frame(game), 90), "ui_mask": ""}


@pytest.fixture
def win(tmp_path, monkeypatch):
    monkeypatch.setenv("TDXMACRO_DATA", str(tmp_path / "data"))
    lib = storage.Library(tmp_path / "macros")
    macro = model.new_macro("Kế hoạch", "Oil Field", "Easy")
    macro["loadout"] = {"1": {"name": "Scout", "cost": 250}, "3": {"name": "Farm", "cost": 400}}
    macro["camera"].update(photo()[1])
    lib.add(model.clean_macro(macro))
    w = main_window.MainWindow(lib, storage.Settings(tmp_path / "s.json"))
    w.resize(1300, 850)
    w.show()
    w.tell = []
    monkeypatch.setattr(w, "warn", w.tell.append)
    app.processEvents()
    yield w
    w.close()


def at(win, x, y):
    return win.map.canvas.to_widget(x, y).toPoint()


def press(win, *keys):
    for key in keys:
        if isinstance(key, str):
            QTest.keyClicks(win.map.canvas, key)
        else:
            QTest.keyClick(win.map.canvas, key)


def click(win, x, y):
    QTest.mouseClick(win.map.canvas, Qt.LeftButton, pos=at(win, x, y))


def drag(win, a, b, button=Qt.LeftButton):
    start, stop = at(win, *a), at(win, *b)
    QTest.mousePress(win.map.canvas, button, pos=start)
    for i in range(1, 6):
        QTest.mouseMove(win.map.canvas, start + (stop - start) * i / 5)
    QTest.mouseRelease(win.map.canvas, button, pos=stop)


def steps(win):
    return [(s["type"], s.get("tower")) for s in win.macro["steps"]]


def spot(win, name):
    return next((s["x"], s["y"]) for s in win.macro["steps"] if s["type"] == "place" and s["tower"] == name)


def near(a, b, reach=2):
    return max(abs(a[0] - b[0]), abs(a[1] - b[1])) <= reach


def test_plan_a_match_with_game_keys(win):
    press(win, "1")
    click(win, 300, 200)
    click(win, 500, 260)
    press(win, "3")
    click(win, 900, 400)
    press(win, "e", "e", "r", "q")
    click(win, 300, 200)                                # bỏ trụ đang cầm xuống rồi thì click là chọn
    press(win, "r", Qt.Key_Right, Qt.Key_Down)
    assert steps(win) == [("camera", None), ("place", "Scout #1"), ("place", "Scout #2"), ("place", "Farm #1"),
                          ("upgrade", "Farm #1"), ("upgrade", "Farm #1"), ("upgrade", "Farm #1"), ("upgrade", "Scout #1")]
    assert win.macro["rebuild"]["enabled"] and [s["cost"] for s in win.macro["steps"] if s["type"] == "place"] == [250, 250, 400]
    # Phím mũi tên chỉ nhích chỗ đặt, mà lúc này đang chọn bước nâng cấp vừa thêm.
    assert near(spot(win, "Scout #1"), (300, 200)) and [m.levels for m in win.map.canvas.marks] == ["0-1", "", "2-1"]
    win.map.queue.selectRow(1)
    before = spot(win, "Scout #1")
    press(win, Qt.Key_Right, Qt.Key_Down)
    assert spot(win, "Scout #1") == (before[0] + 1, before[1] + 1)
    drag(win, (500, 260), (640, 300))
    assert near(spot(win, "Scout #2"), (640, 300)) and win.map.step["tower"] == "Scout #2"
    press(win, Qt.Key_Delete)
    assert ("place", "Scout #2") not in steps(win) and win.library.load(win.path) == win.macro
    win.undo()
    assert near(spot(win, "Scout #2"), (640, 300)) and len(win.map.canvas.marks) == 3
    assert win.table.rowCount() == len(win.macro["steps"]) == win.map.queue.rowCount()


def test_looking_around_does_not_edit(win):
    press(win, "1")
    click(win, 300, 200)
    before, canvas = win.macro, win.map.canvas
    drag(win, (600, 300), (500, 250))                   # kéo chỗ trống là dời bản đồ, không đặt trụ
    drag(win, (600, 300), (650, 330), Qt.RightButton)
    wheel = QPointF(at(win, 700, 400))
    canvas.wheelEvent(QWheelEvent(wheel, wheel, QPoint(), QPoint(0, 240), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
    x, y = canvas.to_map(wheel)
    assert near((x, y), (700, 400)) and win.macro is before     # chỗ dưới con trỏ đứng yên khi phóng to
    click(win, 820, 470)
    assert near(spot(win, "Scout #2"), (820, 470), 1)   # phóng to rồi thì chấm vẫn đúng chỗ
    press(win, "f")
    assert canvas.fitted
    QTest.mouseMove(canvas, at(win, 640, 72))
    assert "hướng N (0°)" in win.map.status.text() and "dưới HUD" in win.map.status.text()


def test_order_and_time(win):
    press(win, "1")
    for x in (300, 500, 700):
        click(win, x, 300)
    win.map.queue.selectRow(3)
    win.map.shift(-1)
    assert [t for _, t in steps(win)[1:]] == ["Scout #1", "Scout #3", "Scout #2"] and win.map.index == 2
    win.map.wave.setValue(4)        # bước chưa hẹn giờ đứng sau nó thì vẫn theo sau nó
    win.map.left.setValue(30)
    assert win.map.step["tower"] == "Scout #3" and (win.map.step["wave"], win.map.step["left"]) == (4, 30)
    win.map.queue.selectRow(3)
    win.map.wave.setValue(2)        # hẹn sớm hơn thì tự lên trước
    assert [t for _, t in steps(win)[1:]] == ["Scout #1", "Scout #2", "Scout #3"] and win.map.step["tower"] == "Scout #2"
    win.map.cash.setValue(900)
    assert win.map.queue.item(2, 1).text() == "W2, có 900" and win.map.queue.item(3, 1).text() == "W4  0:30"
    assert win.map.wave.isEnabled()
    win.map.queue.selectRow(0)
    assert not win.map.wave.isEnabled() and not win.map.tower_buttons[0].isEnabled()


def test_slots_are_named_when_first_used(win, monkeypatch):
    asked, answers = [], iter([{"name": "Ranger", "cost": 1200}, {"name": "ranger", "cost": 1}, {"name": "Sniper", "cost": 400},
                               None])
    monkeypatch.setattr(map_editor.FormDialog, "ask", lambda self: asked.append(self.windowTitle()) or next(answers))
    press(win, "5")
    click(win, 400, 300)
    press(win, "5", "5")
    assert asked == ["Ô trụ 5"] and steps(win)[-1] == ("place", "Ranger #1") and win.macro["steps"][-1]["cost"] == 1200
    press(win, "1")
    click(win, 300, 200)
    press(win, "e")
    win.map.edit_slot("1")                              # đổi tên thành trụ của ô 5 thì bị hỏi lại
    assert len(win.tell) == 1 and "Ranger" in win.tell[0].title() and "ô 5" in win.tell[0]
    assert steps(win)[-2:] == [("place", "Sniper #1"), ("upgrade", "Sniper #1")]
    press(win, "6")                                     # không muốn đặt tên thì vẫn dùng được
    click(win, 800, 300)
    assert steps(win)[-1] == ("place", "Trụ ô 6 #1")


def test_compass(win):
    win.map.rose.setChecked(True)
    drag(win, (640, 360), (400, 300))                   # kéo tâm
    u, v = (win.macro["compass"][k] for k in "uv")
    assert near((u * 1280, v * 720), (400, 300))
    tip = compass.Compass(**win.macro["compass"]).point(0, map_editor.MapCanvas.ROSE)
    drag(win, (tip[0] * 1280, tip[1] * 720), (700, 300))    # kéo chữ N sang phải
    assert win.macro["compass"]["north"] == pytest.approx(90, abs=1)
    QTest.mouseMove(win.map.canvas, at(win, 400, 600))
    assert "hướng E (90°)" in win.map.status.text()


def planned(win, *spots):
    press(win, "1")
    for x, y in spots:
        click(win, x, y)
    press(win, "q")


def test_align_by_dragging_two_towers(win):
    """Kế hoạch của người khác, ảnh của mình: kéo hai trụ về đúng chỗ thì các trụ còn lại tự khớp."""
    planned(win, (420, 250), (880, 300), (640, 500))
    true = compass.between(compass.Camera(yaw=12, zoom=.95, focus=(.45, .55)))
    old, goal = ([spot(win, f"Scout #{n}") for n in (1, 2, 3)] for _ in range(2))
    goal = [compass.project(true, *p) for p in old]
    win.map.start_align()
    drag(win, old[0], goal[0])
    halfway = compass.project(win.map.canvas.matrix, *old[1])
    assert win.macro["steps"][1]["x"] == old[0][0] and not near(halfway, goal[1], 15)
    drag(win, halfway, goal[1])
    press(win, Qt.Key_Escape)                           # huỷ: không có gì đổi
    assert [spot(win, f"Scout #{n}") for n in (1, 2, 3)] == old and win.map.canvas.matrix is None
    win.map.start_align()
    drag(win, old[0], goal[0])
    drag(win, compass.project(win.map.canvas.matrix, *old[1]), goal[1])
    press(win, Qt.Key_Return)
    for n, p in enumerate(goal, 1):
        assert near(spot(win, f"Scout #{n}"), p, 4)
    assert win.macro["compass"]["north"] == pytest.approx(-12 % 360, abs=2) and win.map.side.isEnabled()
    win.undo()
    assert [spot(win, f"Scout #{n}") for n in (1, 2, 3)] == old


def test_new_picture_keeps_towers_on_the_same_ground(win, monkeypatch):
    planned(win, (420, 250), (700, 400))
    first, _ = photo()
    ground = [first.to_world(spot(win, f"Scout #{n}")) for n in (1, 2)]
    game, profile = photo(yaw=40.0, stand=(840, 830))
    win._apply_camera(profile)
    for n, p in enumerate(ground, 1):
        assert near(spot(win, f"Scout #{n}"), game._project(game.matrix(), p), 4)
    assert "dời theo" in win.log_box.toPlainText()
    before = spot(win, "Scout #1")
    other = np.random.default_rng(1).integers(0, 255, (720, 1280, 3), np.uint8)
    win._apply_camera({"reference": vision.encode_photo(other), "ui_mask": ""})
    assert spot(win, "Scout #1") == before and "Căn lại" in win.log_box.toPlainText()


def test_open_a_screenshot_of_another_size(win, tmp_path, monkeypatch):
    """Ảnh toàn màn hình 16:10: giữ tâm và tỉ lệ, không bóp méo."""
    img = frame(photo()[0])
    wide = cv2.resize(unstretch(img, 1 / .9), (1728, 1080))
    path = tmp_path / "ảnh map.png"
    path.write_bytes(cv2.imencode(".png", wide)[1].tobytes())
    monkeypatch.setattr(map_editor.QFileDialog, "getOpenFileName", lambda *a: (str(path), ""))
    win.map.open_picture()
    got = vision.decode_image(win.macro["camera"]["reference"])
    assert got.shape == img.shape and cv2.absdiff(got, img)[150:600, 300:980].mean() < 12
    path.write_bytes(b"khong phai anh")
    win.map.open_picture()
    assert win.tell == ["Không đọc được ảnh này."]


@pytest.mark.parametrize("suffix", [".json", ".yaml"])
def test_share_a_map_file(win, tmp_path, monkeypatch, suffix):
    planned(win, (420, 250), (700, 400))
    win.change(lambda m: m["tasks"].append(model.new_task("spam")))
    path, old = tmp_path / f"chia sẻ.map{suffix}", win.path
    monkeypatch.setattr(main_window.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    win.export_map(suffix)
    assert "tác vụ nền" in win.log_box.toPlainText()
    monkeypatch.setattr(main_window.QFileDialog, "getOpenFileNames", lambda *a: ([str(path)], ""))
    places = [spot(win, f"Scout #{n}") for n in (1, 2)]
    win.import_macro()
    assert win.path != old and not win.tell and [spot(win, f"Scout #{n}") for n in (1, 2)] == places
    assert win.map.canvas.picture is not None and [s["type"] for s in win.macro["intro"]][-2:] == ["pick_map", "click_text"]
    # Người khác gửi file không kèm ảnh: mượn ảnh cùng map đã có, và báo để người dùng tự nhìn lại.
    data = mapfile.parse(path.read_bytes())
    del data["images"]
    path.write_text(json.dumps(data), encoding="utf-8")
    win.import_macro()
    assert win.macro["camera"]["reference"] and "mượn ảnh" in win.tell[0]
    path.write_text("{", encoding="utf-8")
    win.import_macro()
    assert "JSON sai cú pháp ở dòng 1" in win.tell[1]


def test_from_clicks_to_a_win(win, tmp_path, monkeypatch):
    """Chụp map, chấm trụ bằng chuột, gửi file cho người khác, rồi macro bên đó tự chơi từ sảnh tới lúc thắng."""
    home = TdxGame(FakeClock(), waves=9, yaw=30.0, pitch=60.0, dist=40.0)
    shot = Player(model.new_macro(), home, win.settings, Options(snapshot=True), clock=home.clock)
    shot.run()
    monkeypatch.setattr(main_window.FormDialog, "ask", lambda self: {"name": "", "map": "Oil Field", "difficulty": "Easy"})
    win.new_macro()
    win._apply_camera(shot.snapshot)
    win.change(lambda m: plan.set_prices(m, shot.prices))
    win.map.refresh()
    names = iter(("Scout", "Sniper", "EDJ"))
    monkeypatch.setattr(map_editor.FormDialog, "ask", lambda self: {"name": next(names), "cost": self.form.values()["cost"]})
    spots = {"1": (700, 700), "2": (900, 760), "5": (620, 900)}
    for slot, upgrades in (("1", "ee"), ("2", "r"), ("5", "e")):
        press(win, slot)
        click(win, *home._project(home.matrix(), spots[slot]))
        press(win, upgrades)
    path = tmp_path / "oil.map.yaml"
    monkeypatch.setattr(main_window.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    win.export_map(".yaml")
    macro, notes = mapfile.loads(path.read_bytes())
    assert not notes and not model.problems(macro)
    game = TdxGame(FakeClock(), waves=3, wave_seconds=40, cash=800, bonus=1500, prep=15, phase="lobby", menus=True,
                   yaw=110.0, pitch=40.0, dist=30.0, stand=(840, 780))
    player, log = replay(game, macro, win.settings)
    assert game.chose == ["Solo", "Survival", "Easy"] and game.played == ["OIL FIELD"], "\n".join(log)
    assert sorted((str(t["slot"]), t["levels"]) for t in game.field) == [("1", [2, 0]), ("2", [0, 1]), ("5", [1, 0])]
    assert all(math.dist(t["pos"], spots[str(t["slot"])]) < 4 for t in game.field)
    assert player.results["win"] == 1 and not player.error and not game.bad


def test_new_plan_knows_the_way_in(win, monkeypatch):
    monkeypatch.setattr(main_window.FormDialog, "ask", lambda self: {"name": "", "map": "oil field", "difficulty": "Expert"})
    win.tabs.setCurrentIndex(3)
    win.new_macro()
    assert win.tabs.currentWidget() is win.map and win.map.canvas.picture is not None
    assert win.macro["intro"] == model.clean_macro({**win.macro, "intro": plan.way_in("oil field", "Expert")})["intro"]


def test_preview_and_follow(win, monkeypatch):
    started = []
    monkeypatch.setattr(win, "game", SimpleNamespace(available=True))
    monkeypatch.setattr(win, "_start", lambda macro, options, background: started.append((options, background)))
    planned(win, (420, 250))
    win.background.setChecked(True)
    win.loops.setValue(5)
    win.map.btn_preview.click()
    options, background = started[0]
    assert options.preview and options.loops == 1 and not options.run_intro and not background
    win.map.follow(1)
    assert win.map.canvas.selected == "Scout #1"


def test_prices_read_while_taking_the_picture(win):
    planned(win, (420, 250))
    win._apply_camera({})
    win.change(lambda m: plan.set_prices(m, [999, 500, None, 0, 75, None]))
    win.map.refresh()
    assert {k: v["cost"] for k, v in win.macro["loadout"].items()} == {"1": 250, "2": 500, "3": 400, "5": 75}
    text = win.map.slots["2"].text()        # chữ dài ngắn tuỳ phông của máy nên chỉ so phần đầu
    assert text.startswith("2  Đặt") and text.endswith("\n500")


def test_rare_fields_are_folded():
    fields = model.STEP_TYPES["place"].fields + model.COMMON_FIELDS
    form = Form(fields, model.new_step("place"))
    form.show()
    button = next(b for b in form.findChildren(main_window.QPushButton) if b.text() == "Nâng cao")
    assert form.widgets["cost"].isVisible() and form.widgets["note"].isVisible() and not form.widgets["retries"].isVisible()
    button.click()
    assert form.widgets["retries"].isVisible() and form.widgets["height"].isVisible()
    changed = Form(fields, model.new_step("place", dx=4))
    changed.show()
    assert changed.widgets["dx"].isVisible() and changed.values()["dx"] == 4


def test_pick_on_the_map_picture(win, monkeypatch):
    """Sửa chỗ đặt trụ trong hộp thoại thì chọn trên ảnh bản đồ, không chụp game: camera lúc đó có thể đang ở góc khác."""
    planned(win, (420, 250))
    seen = {}

    class Dialog:
        def __init__(self, title, fields, values, pick, towers, parent):
            picker = main_window.Picker("point", win.capture, (1280, 720), win, pick.keywords.get("points", ()), **pick.keywords)
            seen.update(title=picker.windowTitle(), size=picker.img.shape, buttons=[
                b.text() for b in picker.findChildren(main_window.QPushButton)])

        def ask(self):
            return None
    monkeypatch.setattr(main_window, "FormDialog", Dialog)
    win.map.queue.selectRow(1)
    win.map.edit()
    assert seen["title"] == "Chọn trên ảnh bản đồ" and seen["size"] == (720, 1280, 3) and "Chụp lại" not in seen["buttons"]
