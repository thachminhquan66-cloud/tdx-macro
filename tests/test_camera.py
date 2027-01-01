import math
from functools import lru_cache

import pytest

from fake_game import MONEY, FakeCamera, FakeClock
from tdxmacro import model, storage
from tdxmacro.camera import View, ui_mask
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
