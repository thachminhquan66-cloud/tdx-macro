import pytest

from fake_game import MONEY, WAVE, FakeClock, FakeGame
from tdxmacro import model, storage, vision
from tdxmacro.backend import frame
from tdxmacro.model import new_step, new_task
from tdxmacro.player import Options, Player, launch_uri


@pytest.fixture
def env(tmp_path):
    clock = FakeClock()
    settings = storage.Settings(tmp_path / "s.json")

    def play(game, steps, tasks=(), intro=(), **opt):
        macro = model.new_macro()
        macro["detect"] = {"wave_region": WAVE, "money_region": MONEY, "deselect": [1200, 650]}
        macro["steps"], macro["tasks"], macro["intro"] = list(steps), list(tasks), list(intro)
        macro["rebuild"]["enabled"] = True
        logs = []
        p = Player(model.clean_macro(macro), game, settings, Options(**opt),
                   lambda k, x: logs.append(x) if k == "log" else None, clock)
        play.player, play.logs = p, logs
        p.run()
        return p
    return clock, settings, play


PLACE = new_step("place", tower="A", key="1", x=400, y=400)


def test_waits_for_money_then_places_and_upgrades(env):
    clock, _, play = env
    game = FakeGame(clock, money=0, income=50)
    p = play(game, [new_step("place", tower="A", key="1", x=400, y=400, cost=300),
                    new_step("upgrade", tower="A", times=2, cost=200)])
    assert p.error == "" and game.towers == {(400, 400): ["e", "e"]}
    assert clock.t >= 700 / 50


def test_wait_wave(env):
    clock, _, play = env
    assert play(FakeGame(clock), [new_step("wait_wave", value=4)]).error == ""
    assert 30 <= clock.t < 34


def test_retries_failed_placement(env):
    clock, _, play = env
    game = FakeGame(clock)
    game.drop_places = 2
    play(game, [PLACE])
    assert (400, 400) in game.towers and game.presses("1") == 3


def test_rebuilds_destroyed_tower_with_upgrades(env):
    clock, _, play = env
    game = FakeGame(clock, money=5000)
    killed = []

    def boss(t):
        if t > 20 and not killed and game.towers:
            killed.append(dict(game.towers))
            game.towers.clear()
    clock.hooks.append(boss)
    play(game, [PLACE, new_step("upgrade", tower="A", path="bottom", times=3), new_step("wait", seconds=60)])
    assert killed and game.towers == {(400, 400): ["r"] * 3}


def test_no_false_rebuild_and_sold_tower_stays_sold(env):
    clock, _, play = env
    game = FakeGame(clock, money=5000)
    play(game, [PLACE, new_step("upgrade", tower="A", times=2), new_step("wait", seconds=60),
                new_step("sell", tower="A"), new_step("wait", seconds=60)])
    assert game.presses("1") == 1 and not game.towers


def test_loops_play_again_and_spam(env):
    clock, _, play = env
    game = FakeGame(clock)
    game.button = (640, 500)
    image = vision.encode_image(frame(game)[485:515, 585:695])
    game.button = None
    seen = []
    clock.hooks.append(lambda t: (not game.button and len(seen) < 3 and t > 15 * (len(seen) + 1)
                                  and (seen.append(t), setattr(game, "button", (640, 500)))))
    p = play(game, [new_step("click_image", image=image, timeout=0)],
             [new_task("spam", name="S", keys="g", interval=1)], loops=3)
    assert p.error == "" and len(seen) == 3 and game.button is None
    assert 40 <= game.presses("g") <= 47


def test_speed_and_timing_compensation(env):
    clock, _, play = env
    play(FakeGame(clock), [PLACE] + [new_step("key", delay=5, hold=0) for _ in range(4)])
    assert clock.t == pytest.approx(20.5, abs=0.6)  # thời gian kiểm tra trụ không làm lệch nhịp
    start = clock.t
    play(FakeGame(clock), [new_step("key", delay=10, hold=0)] * 2, speed=2)
    assert clock.t - start == pytest.approx(10, abs=0.3)


def test_reconnect_runs_intro_then_restarts_loop(env):
    clock, settings, play = env
    settings["reconnect"] = True
    game = FakeGame(clock)
    clock.hooks.append(lambda t: setattr(game, "disconnected", not game.launched and t > 30))
    p = play(game, [new_step("key", key="z"), new_step("wait", seconds=100)], intro=[new_step("key", key="v")])
    assert p.error == "" and game.launched == ["roblox://placeId=9503261072"]
    assert game.presses("v") == 1 and game.presses("z") == 2


def test_closed_window_without_reconnect_stops(env):
    clock, _, play = env
    game = FakeGame(clock)
    clock.hooks.append(lambda t: setattr(game, "open", t < 3))
    assert "đóng" in play(game, [new_step("key", delay=5)]).error


def test_never_types_when_not_foreground_and_releases_keys(env):
    clock, _, play = env
    game = FakeGame(clock)
    game.front = False
    clock.hooks.append(lambda t: t > 5 and play.player.stop())
    assert play(game, [new_step("key")]).error == "" and not game.log
    clock.hooks.clear()
    game.front = True
    play(game, [new_step("key_down", key="w"), new_step("upgrade", tower="none")])
    assert game.log[-1] == ("kup", "w")


def test_timeouts(env):
    clock, _, play = env
    step = new_step("wait_money", value=99999, timeout=5, on_timeout="stop")
    assert "quá giờ" in play(FakeGame(clock), [step]).error
    game = FakeGame(clock)
    play(game, [dict(step, on_timeout="next_loop"), new_step("key", key="z")], loops=2)
    assert game.presses("z") == 0


def test_launch_uri():
    assert launch_uri("1", "https://www.roblox.com/share?code=ab12&type=Server") == \
        "roblox://navigation/share_links?code=ab12&type=Server"
    assert launch_uri("1", "https://www.roblox.com/games/1/x?privateServerLinkCode=99") == \
        "roblox://placeId=1&linkCode=99"
    with pytest.raises(ValueError):
        launch_uri("1&x=2")
