import math
from functools import lru_cache

import cv2
import numpy as np
import pytest

from fake_game import MONEY, FakeCamera, FakeClock
from tdxmacro import compass, model, storage
from tdxmacro.camera import Locator, View, ui_mask
from tdxmacro.backend import frame
from tdxmacro.model import new_step
from tdxmacro.player import Player

SPOT = (420, 250)
PLACE = new_step("place", tower="A", key="1", x=SPOT[0], y=SPOT[1])
CAMERA = new_step("camera")


def player(game, steps, tmp_path, camera=None, **extra):
    macro = model.new_macro()
    macro["steps"], macro["camera"] = list(steps), {**macro["camera"], **(camera or {})}
    macro["detect"]["money_region"], macro["detect"]["deselect"] = MONEY, [1200, 650]
    macro.update(extra)
    logs = []
    p = Player(model.clean_macro(macro), game, storage.Settings(tmp_path / "s.json"),
               on_event=lambda k, v: logs.append(v) if k == "log" else None, clock=game.clock)
    p.logs = logs
    return p


@lru_cache
def saved():
    """(ảnh chuẩn, vị trí thật trên bản đồ của điểm SPOT) do người tạo macro lưu."""
    from pathlib import Path
    game = FakeCamera(FakeClock())
    p = player(game, [], Path("/nonexistent"))
    p._prepare()
    shot = p.camera.snapshot()
    assert game.pitch == 80 and game.dist == 100
    return shot, game.to_world(SPOT)


def off(game, index=0):
    """Trụ nằm lệch bao nhiêu pixel màn hình so với chỗ người tạo macro đã đặt."""
    return math.dist(game.to_screen(list(game.towers)[index]), game.to_screen(saved()[1]))


@pytest.mark.parametrize("setup", [
    {},
    {"yaw": 170.0, "sens": 0.07},                       # độ nhạy chuột rất thấp
    {"yaw": -90.0, "sens": 2.5},                        # độ nhạy rất cao
    {"yaw": 40.0, "lag": 0.3, "fps": 8},                # input trễ, FPS tụt
    {"yaw": 15.0, "stand": (840, 775)},                 # nhân vật đứng lệch chỗ
    {"yaw": 200.0, "invert": -1},                       # cài đặt game đảo trục dọc
    {"yaw": 5.0, "load": 12.0},                         # map tải chậm
], ids=["same", "low-sens", "high-sens", "lag-fps", "shifted", "inverted", "loading"])
def test_tower_lands_on_same_map_spot(tmp_path, setup):
    game = FakeCamera(FakeClock(), **setup)
    p = player(game, [CAMERA, PLACE], tmp_path, saved()[0])
    p.run()
    assert p.error == "" and len(game.towers) == 1, p.logs
    assert off(game) <= 6, p.logs


class OddWindow(FakeCamera):
    """Cửa sổ không phải 16:9: game thấy thêm hoặc mất bớt hai bên, rồi frame() ép hình về cỡ chuẩn."""
    client = (1280, 720)

    def matrix(self):
        squeeze = 1280 / 720 / (self.client[0] / self.client[1])
        return np.array([[squeeze, 0, 640 * (1 - squeeze)], [0, 1, 0], [0, 0, 1]]) @ super().matrix()

    def capture(self):
        w, h, data = super().capture()
        return *self.client, cv2.resize(np.frombuffer(data, np.uint8).reshape(h, w, 4), self.client).tobytes()


@pytest.mark.parametrize("client", [(1280, 800), (1720, 720)], ids=["16:10", "21:9"])
def test_other_window_shapes(tmp_path, client):
    """Ảnh chuẩn 16:9 vẫn dùng được khi người chơi để toàn màn hình trên laptop 16:10 hay màn hình siêu rộng."""
    game = OddWindow(FakeClock(), yaw=25.0, stand=(830, 780))
    game.client = client
    p = player(game, [CAMERA, PLACE], tmp_path, saved()[0])
    p.run()
    assert p.error == "" and len(game.towers) == 1 and off(game) <= 6, p.logs


def test_picture_from_an_odd_window_is_saved_in_the_right_shape(tmp_path):
    game = OddWindow(FakeClock())
    game.client = (1280, 800)
    p = player(game, [], tmp_path)
    p._prepare()
    shot = p.camera.snapshot()
    again = FakeCamera(FakeClock(), yaw=-30.0)
    p = player(again, [CAMERA, PLACE], tmp_path, shot)
    p.run()
    assert p.error == "" and off(again) <= 6, p.logs


def test_picture_of_an_angle_the_user_chose(tmp_path):
    """Góc dọc và zoom để “Giữ nguyên”: tách HUD xong phải trả camera về đúng chỗ cũ."""
    game = FakeCamera(FakeClock(), yaw=20.0, pitch=50, dist=70)
    p = player(game, [], tmp_path, {"pitch": "none", "zoom": "none"})
    p._prepare()
    shot = p.camera.snapshot()
    assert (round(game.yaw), game.pitch, game.dist) == (20, 50, 70) and shot["reference"] and shot["ui_mask"]


@pytest.mark.parametrize("yaw, stand", [(0.0, (830, 820)), (40.0, (800, 800)), (-120.0, (840, 830))])
def test_picture_without_a_ui_mask(tmp_path, yaw, stand):
    """Ảnh bản đồ mở từ file không cho biết đâu là HUD. HUD luôn nằm yên nên nếu không tự tách ra, phép đo sẽ tin là camera
    chưa hề lệch."""
    game = FakeCamera(FakeClock(), yaw=yaw, stand=stand)
    p = player(game, [CAMERA, PLACE], tmp_path, {**saved()[0], "ui_mask": ""})
    p.run()
    assert p.error == "" and off(game) <= 6, p.logs


@pytest.mark.parametrize("client", [(1280, 720), (1920, 1200), (1720, 720)], ids=["16:9", "16:10", "21:9"])
def test_the_documented_formula_is_what_the_app_does(tmp_path, client):
    """compass.to_click (4 bước trong docs/waypoints.md) cho đúng chỗ mà ứng dụng click, kể cả khi có bù độ cao và nhích thêm."""
    game = OddWindow(FakeClock(), yaw=-35.0, stand=(840, 770))
    game.client = client
    p = player(game, [CAMERA], tmp_path, saved()[0])
    p.run()
    pose, rect, same = p.camera.pose, compass.ClientRect(300, 40, *client), 0
    for u, v in [(i / 8, j / 8) for i in range(-1, 10) for j in range(-1, 10)]:
        click = compass.to_click(u, v, rect, pose.matrix, (3, -5), .04, pose.reference)
        x, y = p.camera.spot(u * 1280, v * 720, .04, (3, -5))
        if click.slip == 0:
            same += 1
            assert p.camera.visible(x, y)
            assert math.dist(click.client, (x * client[0] / 1280, y * client[1] / 720)) <= 1.5
        assert click.ok or not p.camera.visible(x, y)
    assert p.error == "" and same > 30


@pytest.mark.parametrize("height", [.04, .1])
def test_tower_on_a_hill(tmp_path, height):
    """Chỗ đặt nằm trên cao mà nhân vật đứng lệch: bù độ cao thì trúng, không bù thì lệch. Ống kính tự đo ra."""
    def hill(game):     # chỗ hiện ra trên màn hình của điểm cao hơn mặt đất
        up = np.array([0, -math.cos(math.radians(game.pitch)), -math.sin(math.radians(game.pitch))]) * height * 900
        v = game.matrix() @ (600, 700, 1) + np.array([[900.0, 0, 640], [0, 900, 360], [0, 0, 1]]) @ up
        return v[0] / v[2], v[1] / v[2]
    x, y = map(round, hill(FakeCamera(FakeClock(), pitch=80, dist=100)))
    game = FakeCamera(FakeClock(), yaw=20.0, stand=(900, 850))
    p = player(game, [CAMERA], tmp_path, saved()[0])
    p.run()
    plain, fixed = (math.dist(p.camera.spot(x, y, h), hill(game)) for h in (0, height))
    assert p.error == "" and plain > 100 * height and fixed < 2, p.logs


class Lamps(FakeCamera):
    """Map TDX mở ra còn tối, vài giây sau mới bật đèn: hiện ra hàng loạt vạch sáng, chỗ tối chỗ sáng khác hẳn lúc đầu."""

    def __init__(self, clock, on, **view):
        super().__init__(clock, **view)
        rng = np.random.default_rng(4)
        light = cv2.resize(rng.uniform(.05, .2, (14, 14)).astype(np.float32), (1600, 1600), interpolation=cv2.INTER_CUBIC)
        self.on, self.dark, self.lit = on, (self.map * light[..., None]).astype(np.uint8), self.map
        for x, y, dx, dy in rng.integers((0, 0, -9, -9), (1600, 1600, 10, 10), (1500, 4)).tolist():
            cv2.line(self.lit, (x, y), (x + dx, y + dy), (255, 255, 255), 2)

    def background_image(self):
        self.map = self.dark if self.clock.now() < self.on else self.lit
        return super().background_image()


@pytest.mark.parametrize("on", [1e9, 30], ids=["dark", "lights-on"])
def test_map_is_still_dark_when_it_opens(tmp_path, on):
    made = Lamps(FakeClock(), on=0)
    p = player(made, [], tmp_path)
    p._prepare()
    shot, spots = p.camera.snapshot(), (SPOT, (700, 430))
    towers = [new_step("place", tower=n, key="1", x=x, y=y) for n, (x, y) in zip("AB", spots)]
    game = Lamps(FakeClock(), on, yaw=40)
    p = player(game, [CAMERA, towers[0], new_step("wait", seconds=40), towers[1]], tmp_path, shot)
    p.run()
    assert len(game.towers) == 2 and not any("chưa đúng" in line for line in p.logs), p.logs
    for tower, spot in zip(game.towers, spots):
        assert math.dist(made.to_screen(tower), spot) <= 5


def test_closer_look_when_the_quick_one_fails(monkeypatch):
    here, elsewhere = (frame(FakeCamera(FakeClock(), pitch=80, dist=100, seed=s)) for s in (1, 5))
    mask = ui_mask(frame(FakeCamera(FakeClock(), pitch=45, dist=30)), here)
    locator, real, looks = Locator(View(here, mask), mask), View.locate, []

    def locate(self, other, tilt=False, fine=False):
        looks.append(fine)
        return real(self, other, tilt, fine) if fine else None
    monkeypatch.setattr(View, "locate", locate)
    assert locator.measure(here).good() and looks == [False, True]
    looks.clear()
    assert all(locator.measure(elsewhere) is None for _ in range(8))
    assert looks.count(True) == 2       # lạc hẳn thì đừng lần nào cũng dò kỹ, máy yếu không kham nổi


def test_wrong_map_stops_before_any_click(tmp_path):
    game = FakeCamera(FakeClock(), seed=9)
    p = player(game, [CAMERA, PLACE], tmp_path, {**saved()[0], "load_wait": 1})
    p.run()
    assert "góc chuẩn" in p.error and not game.towers and not game.presses("1")


def test_camera_bumped_mid_match_is_fixed_before_next_tower(tmp_path):
    game = FakeCamera(FakeClock())
    bumped = []

    def bump(t):
        if game.presses("z") and not bumped:
            bumped.append(t)
            game.yaw, game.pitch, game.dist = 35.0, 55.0, 60.0
    game.clock.hooks.append(bump)
    p = player(game, [CAMERA, new_step("key", key="z"), new_step("wait", seconds=3), PLACE], tmp_path, saved()[0])
    p.run()
    assert bumped and p.camera.resets == 1 and off(game) <= 6, p.logs


def test_moved_camera_is_not_mistaken_for_destroyed_towers(tmp_path):
    game = FakeCamera(FakeClock())
    bumped = []

    def bump(t):
        if game.presses("z") and not bumped:
            bumped.append(t)
            game.yaw = 50.0
    game.clock.hooks.append(bump)
    p = player(game, [CAMERA, PLACE, new_step("key", key="z"), new_step("wait", seconds=30)], tmp_path, saved()[0],
               rebuild={"enabled": True, "interval": 1, "confirm": 2})
    p.run()
    assert bumped and len(game.towers) == 1 and game.presses("1") == 1, p.logs


def test_repeated_failures_trigger_reset_then_retry(tmp_path):
    game = FakeCamera(FakeClock())
    game.drop_places = 4  # đúng một lượt đặt + 3 lần thử lại
    p = player(game, [CAMERA, PLACE], tmp_path, {**saved()[0], "reset_after": 1})
    p.run()
    assert p.camera.resets == 1 and len(game.towers) == 1 and off(game) <= 6, p.logs


def test_reset_budget(tmp_path):
    game = FakeCamera(FakeClock())
    game.drop_places = 999
    step = dict(PLACE, on_fail="skip")
    p = player(game, [CAMERA] + [step] * 5, tmp_path, {**saved()[0], "reset_after": 1, "max_resets": 2})
    p.settings["retries"] = 0
    p.run()
    assert p.error == "" and sum("đang căn lại" in m for m in p.logs) == 2


def test_without_reference_still_reaches_limits(tmp_path):
    game = FakeCamera(FakeClock(), yaw=30.0)
    p = player(game, [CAMERA, PLACE], tmp_path)
    p.run()
    assert p.error == "" and game.pitch == 80 and game.dist == 100 and game.yaw == 30


def test_stop_releases_right_button(tmp_path):
    game = FakeCamera(FakeClock())
    p = player(game, [CAMERA], tmp_path, saved()[0])
    game.clock.hooks.append(lambda t: t > 3 and p.stop())
    p.run()
    assert not p._held_buttons


def test_static_ui_cannot_fake_a_match():
    a = FakeCamera(FakeClock(), pitch=80, dist=100)
    b = FakeCamera(FakeClock(), pitch=45, dist=30)
    c = FakeCamera(FakeClock(), pitch=80, dist=100, seed=5)
    shots = [frame(g) for g in (a, b, c)]
    mask = ui_mask(shots[1], shots[0])
    assert 0.02 < (mask > 0).mean() < 0.3
    reference = View(shots[0], mask)
    assert reference.locate(View(shots[2])) is None
    pose = reference.locate(View(shots[0]))
    assert pose.good() and abs(pose.angle) < 0.1


def test_old_reference_is_migrated():
    raw = model.new_macro()
    del raw["camera"]
    raw["detect"]["camera_ref"] = "AAAA"
    raw["steps"] = [{"type": "camera", "zoom": 2, "pitch": "down", "on_fail": "continue"}]
    m = model.clean_macro(raw)
    assert m["camera"]["reference"] == "AAAA" and m["steps"][0]["on_fail"] == "continue"
