"""Ghi trận: nhìn màn hình để hiểu từng thao tác của người chơi."""
import math
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from fake_game import FakeClock
from fake_tdx import LOADOUT, TdxGame, record
from tdxmacro import hud, model, storage, vision
from tdxmacro.backend import frame
from tdxmacro.recorder import InputListener

SETTINGS = storage.Settings(Path("/nonexistent/settings.json"))
SLOTS = {t[0]: str(i) for i, t in enumerate(LOADOUT, 1)}


def still_macro():
    macro = model.new_macro()
    macro["camera"].update(pitch="none", zoom="none")
    return macro


def told(steps):
    """Các bước đã hiểu, viết cùng dạng với TdxGame.history."""
    out, slots = [], {}
    names = {v: k for k, v in SLOTS.items()}
    for s in steps:
        if s["type"] == "place":
            slots[s["tower"]] = s["key"]
        if s["type"] in ("place", "upgrade", "sell"):
            extra = (("top", "bottom").index(s["path"]), s["level"]) if s["type"] == "upgrade" else ()
            out.append((s["type"], s["wave"], names[slots[s["tower"]]], *extra))
    return out


def happened(game):
    return [(h[0], h[1], *h[3:]) for h in game.history]


A, B, C = (700, 700), (900, 760), (620, 900)


def messy_match(h):
    """Chơi như người thật: đặt hụt, đổi ý, bấm thừa, trụ bị phá, đặt nhầm rồi bán."""
    h.wait(1); h.place(1, A); h.key("e"); h.key("e"); h.wait(.4)
    h.place(1, (700, 705))                                      # đè lên trụ cũ: không được
    h.key("q"); h.place(2, (1000, 700)); h.click(*h.at(B))      # trúng đường đi, bấm lại chỗ khác
    h.key("r"); h.key("v"); h.key("v"); h.wait(1)
    h.pick(A); h.key("r"); h.wait(.5); h.key("q")
    h.until(1, 15); h.click(688, 84)                            # skip
    h.until(2, 20); h.place(5, C); h.key("g"); h.click(*h.at((1000, 900))); h.wait(1); h.key("g"); h.wait(1)
    h.until(2, 5); h.pick(B); h.key("r", after=.05); h.click(*h.at((500, 1200))); h.wait(.5); h.pick(B); h.wait(.6)
    h.until(3, 20); h.down("shift"); h.key("1")                 # giữ Shift đặt hai trụ liền
    h.click(*h.at((760, 980))); h.click(*h.at((700, 1000))); h.up("shift"); h.key("q"); h.wait(.6)
    h.until(3, 5); h.place(1, A); h.wait(1)                     # trụ A bị phá, đặt lại
    h.until(4, 25); h.pick(B); h.key("backspace"); h.wait(1)
    h.place(1, (1100, 800)); h.wait(1); h.key("backspace"); h.wait(1)       # đặt nhầm rồi bán ngay
    h.until(4, 1); h.wait(6)


def check_messy(game, recording):
    before, steps = recording.result()
    assert recording.session.scene.kind == "win" and not before
    assert told(steps) == happened(game)[:-2]       # cặp đặt nhầm rồi bán được bỏ đi
    kinds = [s["type"] for s in steps]
    assert kinds.count("skip") == game.skipped == 1 and not any(s["note"] for s in steps)
    modes = [s["mode"] for s in steps if s["type"] == "target"]
    assert modes == ["STRONGEST"]                   # bấm qua nhiều chế độ: chỉ giữ chế độ cuối
    casts = [s for s in steps if s["type"] == "ability"]
    assert len(casts) == len(game.casts) == 1 and casts[0]["aim"]
    assert math.dist((casts[0]["x"], casts[0]["y"]), game.to_screen((1000, 900))) < 3
    places = [s for s in steps if s["type"] == "place"]
    assert places[0]["tower"] == places[-1]["tower"] == "Scout #1"      # xây lại đúng chỗ cũ thì vẫn là trụ đó
    assert [s["cost"] for s in places] == [LOADOUT[int(s["key"]) - 1][1] for s in places]
    return steps


def test_understands_a_messy_match():
    game = TdxGame(FakeClock(), waves=4, cash=1600, kills=[(3, 10, 0)])
    recording, said = record(game, messy_match, SETTINGS, still_macro())
    check_messy(game, recording)
    assert "Một trụ vừa bị phá" in said and any("đặt nhầm" in t for t in said)
    text = recording.summary(recording.session.learner.steps())
    assert text.startswith("Trận THẮNG") and "Scout ×" in text and "1 lần skip wave" in text


def test_understands_it_with_real_eyes():
    game = TdxGame(FakeClock(), waves=4, cash=1600, kills=[(3, 10, 0)])
    recording, _ = record(game, messy_match, SETTINGS, still_macro(), fast=False)
    check_messy(game, recording)


@pytest.mark.parametrize("seed", [2, 3])
def test_positions_survive_camera_moves(seed):
    """Xoay, nghiêng, zoom, đi lại giữa các lần đặt: toạ độ vẫn quy đúng về góc chuẩn."""
    rng, spots = np.random.default_rng(seed), []
    game = TdxGame(FakeClock(), waves=3, wave_seconds=45, cash=99999, seed=seed)
    start, macro = game.matrix(), still_macro()
    macro["camera"].update(reference=vision.encode_photo(frame(game), 88))

    def play(h):
        h.wait(.6)
        for k in range(8):
            if k:
                h.drag(int(rng.integers(-140, 140)), int(rng.integers(-90, 20)))
                h.scroll(int(rng.integers(-2, 4)))
                key = "wasd"[int(rng.integers(4))]
                h.down(key); h.wait(float(rng.uniform(.3, 1.6))); h.up(key); h.wait(.3)
            for _ in range(60):     # một chỗ trống đang thấy trên màn hình
                x, y = int(rng.uniform(300, 1100)), int(rng.uniform(140, 560))
                p = game.to_world((x, y))
                if all(40 < v < 1560 for v in p) and not game._near(p, 45) and min(math.dist(p, r) for r in game.road) > 48:
                    break
            have = len(game.field)
            h.key(str(1 + k % 5)); h.click(x, y, after=.5)
            if len(game.field) > have:
                spots.append(p)
            h.key("e"); h.key("r"); h.wait(.4)
    recording, said = record(game, play, SETTINGS, macro)
    places = [s for s in recording.result()[1] if s["type"] == "place"]
    assert len(places) == len(spots) >= 7, said
    for step, spot in zip(places, spots):
        assert math.dist((step["x"], step["y"]), game._project(start, spot)) < 5


def test_undo_last_step():
    def play(h):
        h.wait(1); h.place(1, A); h.key("e", after=1)
        recording.undo(); h.wait(.5)                # bỏ lần nâng
        h.place(2, B); h.key("e", after=1); h.key("e", after=1)
        for _ in range(3):                          # bỏ hai lần nâng, rồi bỏ luôn trụ
            recording.undo()
        h.wait(.5)
    game = TdxGame(FakeClock(), cash=9000)
    from tdxmacro import recording as module
    made, original = [], module.Recording.__init__

    def spy(self, *args, **kwargs):
        original(self, *args, **kwargs)
        made.append(self)
    recording = SimpleNamespace(undo=lambda: made[0].undo())
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(module.Recording, "__init__", spy)
        record(game, play, SETTINGS, still_macro())
    assert [(s["type"], s["tower"]) for s in made[0].result()[1]] == [("place", "Scout #1")]


def test_reads_fake_hud():
    """Mắt thật phải đọc đúng mọi thứ trên màn hình giả, cả khi có bảng trụ."""
    clock = FakeClock()
    game = TdxGame(clock, waves=9, cash=12345, drip=0)
    reader = hud.Reader(clock.now)

    def check(panel=True):
        for _ in range(3):
            clock.sleep(.3)
            img, want = frame(game), game.truth()
            got = reader.read(img, panel)
        assert (got.wave, got.timer, got.hp, got.cash, got.towers, got.selected) == (
            want.wave, want.timer, want.hp, want.cash, want.towers, want.selected)
        assert bool(got.skip) == bool(want.skip)
        if want.panel:
            a, b = got.panel, want.panel
            assert (a.levels(), a.target, a.spent) == (b.levels(), b.target, b.spent)
            assert vision.re.sub(r"\W", "", a.name) == vision.re.sub(r"\W", "", b.name)
            assert all(math.dist(a.rect[i:i + 2], b.rect[i:i + 2]) < 9 for i in (0, 2))
        else:
            assert got.panel is None
        return img, got
    img, _ = check()
    assert reader.prices(img) == [t[1] for t in LOADOUT]
    assert hud.match_open(game.truth(), 1, img)
    game._put((700, 700), 4, 0, False)
    game._raise(game.chosen, 0)
    img, got = check()
    assert reader.icons(img, got.panel) == {"g": None}
    game._cast(game.chosen)
    img, got = check()
    assert reader.icons(img, got.panel) == {"g": game.truth() and math.ceil(game.chosen["ready"] - clock.now())}
    game.chosen = None
    clock.sleep(8)
    game.holding = 3
    check()
    game.say("Invalid placement!")
    assert set(reader.messages(frame(game))) == {"invalid"}


@pytest.mark.parametrize("phase, kind", [("win", "win"), ("lose", "lose"), ("lobby", ""), ("map", "map"),
                                         ("vote", "vote")])
def test_recognises_screens(phase, kind):
    assert hud.read_scene(frame(TdxGame(FakeClock(), phase=phase))).kind == kind


# ---------------------------------------------------------------- nghe phím, chuột
class Backend:
    ref = (1280, 720)

    def __init__(self):
        self.front, self.slow = True, 0.0

    def is_foreground(self):
        return self.front

    def screen_to_ref(self, x, y):
        return (x, y) if 0 <= x < 1280 and 0 <= y < 720 else None

    def capture(self):
        time.sleep(self.slow)
        return 1280, 720, bytes(1280 * 720 * 4)


def keys(listener, *names):
    for name in names:
        key = SimpleNamespace(vk=None, name=None, char=name) if len(name) == 1 else SimpleNamespace(vk=None, name=name, char=None)
        listener._key(key, True)
        listener._key(key, False)


@pytest.fixture
def listener(monkeypatch):
    monkeypatch.setattr(InputListener, "_name", staticmethod(lambda key: key.name or key.char))
    pressed = []
    out = InputListener(Backend(), pressed.append)
    out.recording, out.pressed = True, pressed
    return out


def test_listener_ignores_chat_and_other_windows(listener):
    left = SimpleNamespace(name="left")
    keys(listener, "1", "/", "e", "r", "enter", "e", "/", "q")
    listener._click(300, 200, left, True)       # bấm ra ngoài thì khung chat đóng
    listener._click(300, 200, left, False)
    keys(listener, "r", "f9")
    listener.backend.front = False
    keys(listener, "5")
    listener._click(300, 200, left, True)
    events, shots = listener.take()
    assert [e[2] for e in events if e[1] == "key" and e[3]] == ["1", "e", "r"]
    assert [e[1:] for e in events if e[1] == "mouse"] == [("mouse", 300, 200, "left", True), ("mouse", 300, 200, "left", False)]
    assert listener.pressed == ["f9"] and len(shots) == 1 and listener.take() == ([], {})


def test_click_waits_for_its_picture(listener):
    """Nhìn trúng lúc cú bấm còn đang chụp hình: để dành cú bấm đó cho lần sau, không đưa ra thiếu ảnh."""
    import threading
    keys(listener, "1")
    listener.backend.slow = .3
    thread = threading.Thread(target=listener._click, args=(300, 200, SimpleNamespace(name="left"), True))
    thread.start()
    time.sleep(.1)
    events, shots = listener.take()
    assert [e[1] for e in events] == ["key", "key"] and not shots
    thread.join()
    events, shots = listener.take()
    assert [e[1] for e in events] == ["mouse"] and list(shots) == [events[0][0]]


def test_loading_screen_is_not_a_match():
    """Lúc đang tải, game hiện tạm dãy ô trụ với số liệu giả nhưng chưa có wave và đồng hồ."""
    blank = np.zeros((720, 1280, 3), np.uint8)
    assert not hud.match_open(hud.Hud(cash=10000, towers=2, limit=25), 0, blank)
    assert hud.match_open(hud.Hud(timer=10, towers=0, limit=140), 0, blank)


def test_stopping_reads_the_buttons_left(monkeypatch):
    """Máy chậm: báo ngay, không đọc chữ trên nút trong lúc ghi; bấm dừng thì thôi nhận thao tác rồi mới đọc nốt."""
    from tdxmacro.recording import Recording
    game, said, order = TdxGame(FakeClock(), phase="lobby"), [], []
    listener = SimpleNamespace(begin=lambda: None, end=lambda: order.append("end"), take=lambda now: ([], {}))
    recording = Recording(still_macro(), game, SETTINGS, listener, lambda kind, value: said.append((kind, value)))
    learner = recording.session.learner
    looks = []

    def look():
        looks.append(1)
        if len(looks) == 3:
            recording.stop()
        time.sleep(.03)
        return True
    monkeypatch.setattr(recording, "SLOW", .01)
    monkeypatch.setattr(recording, "EVERY", .01)
    monkeypatch.setattr(recording.session, "look", look)
    monkeypatch.setattr(learner, "read_button", lambda look=True: (order.append("read"), learner.pressed.pop(0)))
    learner.pressed = [SimpleNamespace(at=-9, later=None)] * 2
    recording.run()
    assert order[:3] == ["end", "read", "read"] and len(looks) == 3
    assert any(kind == "odd" and "CHẬM" in text for kind, text in said) and said[-1] == ("finished", "")
