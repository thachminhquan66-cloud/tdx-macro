"""Chơi theo kế hoạch soạn trên bản đồ, không ghi trận nào cả: chấm điểm trên ảnh rồi chạy ở góc nhìn khác."""
import math
from pathlib import Path

import pytest

from fake_game import FakeClock
from fake_tdx import LOADOUT, TdxGame, replay
from tdxmacro import model, plan, storage
from tdxmacro.player import Options, Player

SETTINGS = storage.Settings(Path("/nonexistent/settings.json"))
A, B, C, ROAD = (700, 700), (900, 760), (620, 900), (800, 560)
MATCH = {"waves": 3, "wave_seconds": 40, "cash": 3000, "bonus": 1500, "pitch": 50.0, "dist": 30.0}


@pytest.fixture(scope="module")
def sheet():
    """(ảnh bản đồ do nút “Chụp map” tạo ra, hàm đổi chỗ trên bản đồ của game giả thành toạ độ trên ảnh đó)"""
    game = TdxGame(FakeClock(), waves=9, yaw=30.0, pitch=60.0, dist=40.0)
    player = Player(model.new_macro(), game, SETTINGS, Options(snapshot=True), clock=game.clock)
    player.run()
    assert player.snapshot, player.error
    matrix = game.matrix()
    return player.snapshot, lambda pos: [round(v) for v in game._project(matrix, pos)]


def planned(sheet, *towers, **fields):
    """Kế hoạch: bộ trụ của game giả, rồi các trụ (ô, chỗ đặt) theo thứ tự."""
    macro = model.new_macro("Kế hoạch")
    macro["camera"].update(sheet[0])
    for slot, tower in enumerate(LOADOUT, 1):
        plan.set_slot(macro, str(slot), tower[0].title(), tower[1])
    macro["steps"].append(model.new_step("camera"))
    for slot, pos in towers:
        macro["steps"][plan.add_tower(macro, str(slot), *sheet[1](pos))].update(fields)
    return macro


def spots(game):
    return {t["name"]: t["pos"] for t in game.field}


@pytest.mark.parametrize("view", [{}, {"yaw": -140.0, "stand": (850, 760)}, {"lag": .15, "fps": 20, "yaw": 75.0}],
                         ids=["same", "moved", "lag"])
def test_plays_a_plan(sheet, view):
    """Không có wave nào trong kế hoạch: làm lần lượt khi đủ tiền, rồi ở lại tới lúc trận kết thúc."""
    macro = planned(sheet, (1, A), (2, B), (5, C))
    for label, path in (("Scout #1", "top"), ("Scout #1", "top"), ("Sniper #1", "bottom"), ("Edj #1", "top")):
        plan.add_upgrade(macro, label, path)
    assert not model.problems(macro)
    game = TdxGame(FakeClock(), **{**MATCH, "cash": 800, **view})
    player, log = replay(game, model.clean_macro(macro), SETTINGS)
    assert [t[:2] for t in game.towers_now()] == [("EDJ", (1, 0)), ("SCOUT", (2, 0)), ("SNIPER", (0, 1))], "\n".join(log)
    for name, pos in (("SCOUT", A), ("SNIPER", B), ("EDJ", C)):
        assert math.dist(spots(game)[name], pos) <= 6, name
    assert player.results["win"] == 1 and not player.error and not game.bad


@pytest.mark.parametrize("action, clicks", [("skip", 3), ("camera", 6), ("stop", 3)])
def test_what_to_do_when_a_tower_cannot_be_placed(sheet, action, clicks):
    """Trụ đầu nằm trên đường đi: thử đúng số lần đã định, rồi bỏ qua, căn lại camera hoặc dừng hẳn."""
    macro = planned(sheet, (1, ROAD), (2, B))
    macro["steps"][1].update(retries=2, retry_delay=1.5, on_fail=action)
    game = TdxGame(FakeClock(), **MATCH)
    tries, put = [], game._put

    def count(pos, slot, *rest):
        tries.append((game.clock.now(), slot))
        put(pos, slot, *rest)
    game._put = count
    player, log = replay(game, macro, SETTINGS)
    text = "\n".join(log)
    first = [t for t, slot in tries if slot == 1]
    before = [slot for _, slot in tries].index(2) if action != "stop" else len(tries)
    assert before == clicks, text
    assert all(b - a >= 1.5 for a, b in zip(first[:3], first[1:3]))
    assert bool(player.camera.resets) == (action == "camera"), text
    if action == "stop":
        assert "chưa đặt được Scout #1" in player.error and not game.field
    else:
        assert list(spots(game)) == ["SNIPER"] and player.results["win"] == 1, text
        assert (len(first) > clicks) == (action == "camera"), text      # không bỏ hẳn thì lúc rảnh vẫn thử lại


def test_default_policy_looks_for_a_free_spot_nearby(sheet):
    """Không định số lần thử: chấm lệch vài pixel thì tự nhích ra chỗ đặt được."""
    game = TdxGame(FakeClock(), **MATCH)
    player, log = replay(game, planned(sheet, (1, (700, 594))), SETTINGS)
    assert game.bad and math.dist(spots(game)["SCOUT"], (700, 594)) < 12, "\n".join(log)


def test_waits_for_the_cash_written_in_the_plan(sheet):
    macro = planned(sheet, (1, A), (2, B))
    macro["steps"][2]["cash"] = 4000
    game = TdxGame(FakeClock(), **MATCH)
    bought, put = [], game._put

    def note(*args):
        bought.append(game.cash)
        put(*args)
    game._put = note
    player, log = replay(game, macro, SETTINGS)
    assert len(bought) == 2 and bought[0] < 3200 and bought[1] >= 4000, "\n".join(log)


def test_offset_moves_the_click(sheet):
    """Phần nhích thêm tính bằng pixel trên màn hình, không xoay theo bản đồ."""
    game = TdxGame(FakeClock(), **MATCH)
    player, log = replay(game, planned(sheet, (1, A), dx=20, dy=-10), SETTINGS)
    plain, moved = game.to_screen(A), game.to_screen(spots(game)["SCOUT"])
    assert math.dist((plain[0] + 20, plain[1] - 10), moved) <= 4, "\n".join(log)


def test_preview_only_hovers(sheet):
    """“Rê thử”: chuột tới từng chỗ đặt trụ, kể cả chỗ nằm ngoài khung hình, và không bấm nút nào."""
    far = (1180, 1120)
    macro = planned(sheet, (1, A), (2, B), (5, far))
    game = TdxGame(FakeClock(), **MATCH)
    seen, nudge = [], game.move

    def move(x, y):
        nudge(x, y)
        seen.append(game.to_world((x, y)))
    game.move = move
    player, log = replay(game, macro, SETTINGS, preview=True)
    for pos in (A, B, far):
        assert min(math.dist(pos, p) for p in seen) <= 6, (pos, log)
    assert not player.error and not game.field and not [e for e in game.log if e[:2] == ("down", "left")]
    assert sum("hướng" in line for line in log) == 3


def test_enters_the_match_without_any_recording(sheet):
    """Chỉ cần tên map và độ khó: tự đi từ sảnh vào trận."""
    macro = planned(sheet, (1, A))
    macro["intro"] = plan.way_in("Oil Field", "Easy")
    game = TdxGame(FakeClock(), **{**MATCH, "waves": 2, "prep": 15}, phase="lobby", menus=True)
    player, log = replay(game, macro, SETTINGS)
    assert game.chose == ["Solo", "Survival", "Easy"] and game.played == ["OIL FIELD"], "\n".join(log)
    assert list(spots(game)) == ["SCOUT"] and player.results["win"] == 1, "\n".join(log)
