"""Đầu cuối: người chơi thắng một trận, app nhìn và ghi lại, rồi macro tự chơi lại trận đó."""
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from fake_game import FakeClock
from fake_tdx import BOARDS, CARDS, TdxGame, record, replay
from tdxmacro import model, storage

SETTINGS = storage.Settings(Path("/nonexistent/settings.json"))


def still_macro():
    """Macro không đụng vào camera, để test nhanh phần còn lại."""
    macro = model.new_macro()
    macro["camera"].update(pitch="none", zoom="none")
    return macro


def learn(game, play, macro, fast=True, drag=0.0):
    recording, said = record(game, play, SETTINGS, macro, fast, drag)
    macro["camera"].update(recording.camera)
    macro["intro"], macro["steps"] = recording.result()
    macro["rebuild"]["enabled"] = True
    return model.clean_macro(macro), recording, said


def built(game):
    """Các trụ cuối trận, không xét vị trí."""
    return [t[:3] for t in game.towers_now()]


def drift(a, b):
    return max(math.dist(x[3], y[3]) for x, y in zip(a.towers_now(), b.towers_now()))


def five_waves(h):
    h.until(1, 28); h.place(1, (700, 700)); h.key("e"); h.key("e"); h.key("r", after=.4)
    h.place(2, (900, 760)); h.key("r"); h.key("v"); h.key("v", after=.5)
    h.until(1, 12); h.click(687, 84)        # skip
    h.until(2, 20); h.place(5, (620, 900)); h.key("e"); h.key("g"); h.click(*h.at((1000, 900)))
    h.until(2, 8); h.pick((700, 700)); h.key("e"); h.key("e")
    h.until(3, 25); h.place(3, (800, 1000)); h.key("e"); h.until(3, 10); h.place(1, (1100, 700)); h.key("e")
    h.until(4, 26); h.pick((620, 900)); h.key("g"); h.click(*h.at((1000, 800))); h.key("e")
    h.until(4, 15); h.pick((1100, 700)); h.key("backspace")
    h.until(5, 20); h.place(2, (1100, 720)); h.key("e"); h.key("e"); h.until(6, 0)


@pytest.fixture(scope="module")
def won():
    """(trận gốc, macro học được từ trận đó)"""
    game = TdxGame(FakeClock(), waves=5, cash=3000, bonus=1500)
    macro, recording, _ = learn(game, five_waves, still_macro())
    assert recording.session.scene.kind == "win" and not any(s["note"] for s in macro["steps"])
    return game, macro


@pytest.mark.parametrize("change", [
    {}, {"ping": .7}, {"cash": 30000}, {"cash": 2200},
    {"kills": [(2, 15, 0), (4, 5, 1)], "cash": 6000},       # hai trụ bị phá giữa trận
], ids=["same", "lag", "rich", "poor", "destroyed"])
def test_plays_the_same_match(won, change):
    first, macro = won
    again = TdxGame(FakeClock(), **{"waves": 5, "cash": 3000, "bonus": 1500, **{k: v for k, v in change.items() if k != "ping"}})
    again.ping = change.get("ping", .12)
    player, log = replay(again, macro, SETTINGS)
    assert again.towers_now() == first.towers_now(), "\n".join(log)
    assert (len(again.casts), again.skipped) == (len(first.casts), first.skipped)
    assert player.results["win"] == 1 and not player.error


def test_waits_for_money_without_messages(won):
    """Thiếu tiền rất lâu mà game không báo gì: vẫn chờ, và vẫn mua đúng thứ tự."""
    first, macro = won
    again = TdxGame(FakeClock(), waves=5, cash=700, bonus=1900, drip=2)
    again.say = lambda text: None
    player, log = replay(again, macro, SETTINGS)
    bought, bought_first = ([(h[0], *h[3:]) for h in game.history] for game in (again, first))
    assert bought == bought_first and player.results["win"] == 1, "\n".join(log)


def walking(h):
    h.until(1, 35); h.place(1, (700, 700)); h.key("e"); h.key("e")
    h.scroll(5); h.drag(90, -60); h.place(2, (900, 760)); h.key("r"); h.scroll(-3)
    h.until(2, 40); h.down("d"); h.wait(3); h.up("d"); h.down("s"); h.wait(3.5); h.up("s"); h.wait(.4); h.key("q")
    h.drag(-50, 40); h.scroll(-8); h.place(5, (1160, 1120)); h.key("e"); h.key("g"); h.click(*h.at((1010, 1000)))
    h.until(3, 40); h.key("q"); h.down("w"); h.wait(3.5); h.up("w"); h.down("a"); h.wait(3); h.up("a"); h.wait(.4)
    h.pick((700, 700)); h.key("r"); h.until(3, 30); h.key("q"); h.place(4, (520, 700)); h.key("e"); h.until(5, 0)


@pytest.fixture(scope="module")
def walked():
    """Người chơi vừa chơi vừa đi lại, xoay, nghiêng và zoom; góc chuẩn được chụp lúc vào trận."""
    game = TdxGame(FakeClock(), waves=4, wave_seconds=45, cash=6000, bonus=1500, yaw=30., pitch=60., dist=40.)
    macro, recording, _ = learn(game, walking, model.new_macro())
    assert recording.camera and macro["steps"][0]["type"] == "camera"
    return game, macro


@pytest.mark.parametrize("change", [
    {"stand": (840, 770), "yaw": 200., "cash": 5000},       # nhân vật đứng chỗ khác, quay hướng khác
    {"lag": .15, "fps": 20, "yaw": -60.},
], ids=["moved", "lag"])
def test_plays_from_another_view(walked, change):
    first, macro = walked
    again = TdxGame(FakeClock(), **{"waves": 4, "wave_seconds": 45, "cash": 6000, "bonus": 1500, "pitch": 50., "dist": 30.,
                                    **change})
    player, log = replay(again, macro, SETTINGS)
    assert built(again) == built(first), "\n".join(log)
    assert drift(first, again) <= 6 and not again.bad and not player.error


def from_lobby(h):
    """Đổi lượt tới khi có map VOLCANO, đổi ý một lần về độ khó, đặt trụ từ lúc còn đếm ngược trước wave 1."""
    h.wait(1); h.click(77, 300); h.wait(8)
    while "VOLCANO" not in h.game.offer:
        h.click(720, 638, after=2.5)
    h.click(BOARDS[h.game.offer.index("VOLCANO")] + 30, 150, after=1); h.click(690, 604, after=4)
    h.click(*CARDS["EASY"], after=1); h.click(695, 385, after=1); h.click(640, 487, after=4)
    h.until(0, 8); h.place(1, (700, 700)); h.wait(2); h.key("e")
    h.until(2, 12); h.place(2, (900, 760)); h.key("e"); h.until(3, 0)


SHORT = {"waves": 2, "wave_seconds": 20, "prep": 15, "cash": 3000}


@pytest.fixture(scope="module")
def entered():
    game = TdxGame(FakeClock(), phase="lobby", **SHORT)
    macro, recording, _ = learn(game, from_lobby, still_macro())
    assert game.played == ["VOLCANO", "EXPERT"] and game.rerolls
    assert [(s["type"], s.get("text")) for s in macro["intro"]] == [
        ("click_text", "PLAY"), ("pick_map", "VOLCANO"), ("click_text", "READY"), ("pick_mode", None), ("click_text", "BEGIN")]
    return game, macro


@pytest.mark.parametrize("phase, deaf", [("lobby", 0), ("lobby", 2), ("map", 1), ("vote", 1), ("play", 0), ("win", 0)])
def test_loops_from_any_screen(entered, phase, deaf):
    """Bấm chạy lúc đang ở đâu cũng được, game có bỏ sót vài cú bấm cũng được; hết trận thì về sảnh và vào trận mới."""
    first, macro = entered
    again = TdxGame(FakeClock(), phase=phase, seed=1 + deaf, **SHORT)
    again.travel, again.deaf, ends, step = 11, deaf, [], again._next_wave

    def next_wave():
        step()
        if again.phase == "win":
            ends.append(again.towers_now())
    again._next_wave = next_wave
    player, log = replay(again, macro, SETTINGS, loops=2)
    assert ends == [first.towers_now()] * 2, "\n".join(log)
    want = ["VOLCANO", "EXPERT"] * 2
    assert again.played == want[{"vote": 1, "play": 2}.get(phase, 0):], "\n".join(log)
    assert player.results["win"] == 2 and not player.error


def through_menus(h):
    """Chọn chế độ, độ khó bằng thẻ ở sảnh rồi đi bộ tới bảng map và giữ E."""
    h.wait(1); h.click(77, 300, after=1); h.click(560, 600, after=1); h.click(300, 600, after=1)
    h.click(1000, 660, after=1) if h.game.hard else h.click(340, 500, after=1)
    h.wait(7); h.down("d"); h.wait(1); h.up("d"); h.wait(.3); h.down("w"); h.wait(.8); h.up("w"); h.wait(.5)
    h.key("e", hold=1, after=1.5); h.click(690, 604, after=4)
    h.until(0, 8); h.place(1, (700, 700)); h.wait(2); h.key("e")
    h.until(2, 12); h.place(2, (900, 760)); h.key("e"); h.until(3, 0)


@pytest.mark.parametrize("hard, drag", [(False, 0), (True, 5.0)], ids=["easy", "endless-slow-pc"])
def test_enters_through_menus(hard, drag):
    """Cách vào trận bằng thẻ ở sảnh và phím E trước bảng map, kể cả khi máy lúc ghi chậm gấp nhiều lần."""
    game = TdxGame(FakeClock(), phase="lobby", menus=True, **SHORT)
    game.hard = hard
    macro, _, said = learn(game, through_menus, still_macro(), drag=drag)
    mode, board = "Endless" if hard else "Easy", game.played[0]
    assert game.chose == ["Solo", "Survival", mode] and board
    assert [(s["type"], s.get("text")) for s in macro["intro"]] == [
        ("click_text", "PLAY"), ("click_text", "Solo"), ("click_text", "Survival"), ("click_text", mode),
        ("pick_map", board), ("click_text", "READY")], said
    again = TdxGame(FakeClock(), phase="lobby", menus=True, **SHORT)
    again.offer = ["SUBWAY", "CASTLE", "HARBOR", board][::-1]      # lần này map đó nằm ở bảng khác
    player, log = replay(again, macro, SETTINGS)
    assert again.chose == game.chose and again.played == [board], "\n".join(log)
    assert again.towers_now() == game.towers_now() and player.results["win"] == 1, "\n".join(log)


def test_slow_pc_keeps_every_step():
    """Máy chậm: nhìn HUD được ưu tiên trước việc đọc chữ trên nút, nên không mất thao tác nào trong trận."""
    def match(h):
        h.wait(1); h.click(77, 300); h.wait(8); h.click(BOARDS[1], 150, after=1); h.click(690, 604, after=4)
        h.click(688, 396, after=1); h.click(640, 487, after=4); h.until(0, 8); five_waves(h)
    found = []
    for drag in (0, 5.0):
        game = TdxGame(FakeClock(), waves=5, cash=3000, bonus=1500, phase="lobby", prep=15)
        macro, _, _ = learn(game, match, still_macro(), drag=drag)
        # Nhìn thưa thì thứ tự trong cùng một giây có thể lệch nhau, điều đó không ảnh hưởng lúc chơi lại.
        found.append([sorted((s["type"], s.get("tower") or "", s.get("level") or 0, s.get("x"), s.get("y")) for s in macro[k])
                      for k in ("intro", "steps")])
    assert found[0] == found[1] and len(found[0][1]) == 23


def test_stops_when_the_map_never_comes(entered):
    _, macro = entered
    game = TdxGame(FakeClock(), phase="map", **SHORT)
    game.luck = SimpleNamespace(choice=lambda *args, **kw: ["CASTLE", "HARBOR", "SUBWAY", "JUNGLE RUINS"])
    player, log = replay(game, macro, SETTINGS)
    assert "VOLCANO" in player.error and not game.played and game.rerolls == 20, "\n".join(log)


def test_with_real_eyes(entered):
    """Như trên nhưng đọc màn hình bằng OCR thật, từ lúc ghi tới lúc chơi lại."""
    first, _ = entered
    game = TdxGame(FakeClock(), phase="lobby", **SHORT)
    macro, recording, said = learn(game, from_lobby, still_macro(), fast=False)
    assert [s["type"] for s in macro["steps"]] == ["place", "upgrade"] * 2, said
    again = TdxGame(FakeClock(), phase="vote", **SHORT)
    player, log = replay(again, macro, SETTINGS, fast=False)
    assert again.towers_now() == first.towers_now() and player.results["win"] == 1, "\n".join(log)
