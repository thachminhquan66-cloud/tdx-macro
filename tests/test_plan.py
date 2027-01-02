"""Soạn trận trên bản đồ, và file bản đồ JSON/YAML để chia sẻ và sửa tay."""
import copy
import json
import random

import numpy as np
import pytest

from tdxmacro import mapfile, model, plan, vision
from tdxmacro.compass import Camera, Compass, between
from tdxmacro.model import MacroError, new_step


def sample():
    """Kế hoạch có đủ loại điều kiện và cách xử lý."""
    macro = model.new_macro("Oil Field Easy", "Oil Field", "Easy", "me")
    plan.set_slot(macro, "1", "Scout", 250)
    plan.set_slot(macro, "3", "Cryo Mortar", 700)
    macro["steps"].append(new_step("camera"))
    plan.add_tower(macro, "1", 300, 200)
    plan.add_upgrade(macro, "Scout #1", "top")
    plan.add_tower(macro, "3", 900, 500)
    plan.add_upgrade(macro, "Scout #1", "top")
    plan.add_tower(macro, "1", -140, 800)
    first, cryo, second = (macro["steps"][i] for i in (1, 3, 4))
    first.update(height=.05, note="Góc cua: \"đồi\"", retries=0)
    cryo.update(wave=3, left=20, cash=900, dx=3, dy=-4, retries=4, retry_delay=.5, on_fail="camera", rotate=2)
    second.update(wave=4, cost=600)
    macro["steps"].insert(4, new_step("target", tower="Cryo Mortar #1", mode="STRONGEST"))
    macro["compass"].update(u=.4, v=.6, north=90)
    macro["rebuild"]["enabled"] = True
    macro["intro"] = plan.way_in("Oil Field", "Easy")
    return model.clean_macro(macro)


# ---------------------------------------------------------------- soạn kế hoạch
def names(macro):
    return [(s["type"], s["tower"]) for s in macro["steps"] if "tower" in s]


def test_add_rename_and_remove():
    macro = sample()
    assert [s["level"] for s in macro["steps"] if s["type"] == "upgrade"] == [1, 2]
    plan.set_slot(macro, "1", "Farm", 900)          # đổi trụ ở ô 1: các trụ đã chấm đổi theo, cả bước nâng cấp
    assert names(macro) == [("place", "Farm #1"), ("upgrade", "Farm #1"), ("place", "Cryo Mortar #1"),
                            ("target", "Cryo Mortar #1"), ("upgrade", "Farm #1"), ("place", "Farm #2")]
    assert [s["cost"] for s in macro["steps"] if s["type"] == "place"] == [900, 700, 900]
    plan.remove(macro["steps"], 1)                  # bỏ trụ thì bỏ luôn các bước của nó
    assert names(macro) == [("place", "Cryo Mortar #1"), ("target", "Cryo Mortar #1"), ("place", "Farm #2")]
    plan.set_slot(macro, "1", "", 0)
    assert list(macro["loadout"]) == ["3"] and model.slots(macro)["1"]["name"] == "Farm"


def test_no_sixth_level():
    macro = sample()
    for _ in range(3):
        plan.add_upgrade(macro, "Scout #1", "top")
    assert plan.add_upgrade(macro, "Scout #1", "top") is None
    assert plan.planned_level(macro["steps"], "Scout #1", "top") == 5


def test_moving_a_step_keeps_the_schedule_and_the_tower_first():
    macro = model.new_macro()
    for slot in "12":
        plan.add_tower(macro, slot, 1, 1)
    steps, (a, b) = macro["steps"], [s["tower"] for s in macro["steps"]]
    plan.add_upgrade(macro, a, "top")
    steps.insert(1, steps.pop())        # a, nâng a, b
    for i, wave in enumerate((1, 2, 3)):
        steps[i]["wave"] = wave
    assert plan.shift(steps, 1, -1) == 1                        # nâng cấp không đứng trước trụ của nó được
    assert plan.shift(steps, 0, 1) == 1                         # trụ đi xuống thì kéo theo lần nâng đứng liền sau
    assert [s["tower"] for s in steps] == [b, a, a] and [s["wave"] for s in steps] == [1, 2, 3]
    assert steps[1]["type"] == "place" and plan.shift(steps, 1, 1) == 1
    assert plan.shift(steps, 1, -1) == 0 and [s["tower"] for s in steps] == [a, b, a]


def test_rebase_moves_points_and_compass():
    """Đổi ảnh bản đồ: điểm nào ở hướng nào của bản đồ thì vẫn ở hướng đó."""
    macro = sample()
    places = [s for s in macro["steps"] if s["type"] == "place"][:2]
    before = [Compass(**macro["compass"]).polar(s["x"] / 1280, s["y"] / 720)[0] for s in places]
    plan.rebase(macro, between(Camera(yaw=50, pitch=90), reference=Camera(pitch=90)))
    after = [Compass(**macro["compass"]).polar(s["x"] / 1280, s["y"] / 720)[0] for s in places]
    assert after == pytest.approx(before, abs=.3) and macro["compass"]["north"] == pytest.approx(40, abs=.01)
    model.clean_macro(macro)


def test_arrange_by_time():
    def step(tower, wave=0, left=-1, kind="place"):
        return new_step(kind, tower=tower, wave=wave, left=left)
    steps = [step("a", 5), step("a", kind="upgrade"), step("b", 2, 10), step("c", 2, 30), step("a", 1, kind="upgrade"),
             step("d", 9)]
    out = plan.arrange(steps)
    assert [(s["tower"], s["type"][0]) for s in out] == [("c", "p"), ("b", "p"), ("a", "p"), ("a", "u"), ("a", "u"), ("d", "p")]


# ---------------------------------------------------------------- file bản đồ
@pytest.mark.parametrize("as_yaml", [False, True], ids=["json", "yaml"])
def test_round_trip(as_yaml):
    macro = sample()
    img = np.random.default_rng(0).integers(0, 255, (720, 1280, 3), np.uint8)
    macro["camera"].update(reference=vision.encode_photo(img, 30), ui_mask=vision.encode_image(img[:180, :320] * 0))
    text, lost = mapfile.dumps(macro, as_yaml)
    again, notes = mapfile.loads(text.encode())
    assert not lost and notes == ["Điểm “Scout #2”: nằm ngoài ảnh bản đồ, macro sẽ phải đi bộ tới gần"]
    for key in ("steps", "intro", "loadout", "compass", "camera", "rebuild", "meta"):
        assert again[key] == macro[key], key
    assert mapfile.dumps(again, as_yaml) == (text, [])


def test_tells_what_the_map_file_cannot_hold():
    macro = sample()
    macro["steps"] += [new_step("sell", tower="Scout #1"), new_step("skip"), new_step("skip"), new_step("wait", enabled=False)]
    macro["tasks"] = [model.new_task("spam")]
    assert mapfile.to_map(macro)[1] == ["1 × Bán trụ", "2 × Bấm Skip Wave", "1 × bước đang tắt", "1 × tác vụ nền"]


def plain(*waypoints, **top):
    return json.dumps({"waypoints": [{"tower_name": "Scout", "uv": {"u": .5, "v": .25}, **w} for w in waypoints], **top})


def test_two_slots_with_the_same_name():
    """File phân biệt các ô bằng tên trụ, nên trùng tên thì phải ghi khác đi chứ không được xuất ra file hỏng."""
    macro = model.new_macro()
    for slot in "12":
        plan.set_slot(macro, slot, "Scout", 250)
        plan.add_tower(macro, slot, 300, 100 * int(slot))
    again, _ = mapfile.loads(mapfile.dumps(macro)[0])
    assert {k: v["name"] for k, v in again["loadout"].items()} == {"1": "Scout", "2": "Scout ô 2"}
    assert [(s["key"], s["y"]) for s in again["steps"] if s["type"] == "place"] == [("1", 100), ("2", 200)]


def test_written_by_hand():
    """File tối thiểu, thứ tự lộn xộn, thiếu loadout, hai kiểu viết upgrade_target."""
    text = """
    map_name: Oil Field
    difficulty: easy
    waypoints:
      - {tower_name: Sniper, order: 2, uv: [0.25, 0.5], upgrade_target: {bottom: 2}}
      - tower_name: Scout
        order: 1
        compass_dir: N
        polar_from_origin: {bearing_deg: 0, distance_uv: 0.25}
        when: {wave: 2, time_left_s: 1:05}
        upgrade_target:
          - {path: top, level: 1}
          - {path: top, level: 3, when: {wave: 8, time_left_s: "0:30"}}
    """
    macro, notes = mapfile.loads(text)
    got = [(s["type"], s["tower"], s["wave"], s["left"], s.get("level")) for s in macro["steps"][1:]]
    assert got == [("place", "Scout #1", 2, 65, None), ("upgrade", "Scout #1", 0, -1, 1), ("place", "Sniper #1", 0, -1, None),
                   ("upgrade", "Sniper #1", 0, -1, 2), ("upgrade", "Scout #1", 8, 30, 3)]
    assert [(s["x"], s["y"], s["key"]) for s in macro["steps"] if s["type"] == "place"] == [(640, 180, "2"), (320, 360, "1")]
    assert macro["meta"]["difficulty"] == "Easy" and [s["text"] for s in macro["intro"]][-2:] == ["Oil Field", "READY"]
    assert len(notes) == 3 and "“Sniper” chưa có trong loadout" in notes[0] and "không kèm ảnh" in notes[-1]


def test_uv_wins_over_labels_that_disagree():
    _, notes = mapfile.loads(plain({"compass_dir": "S", "polar_from_origin": {"bearing_deg": 180, "distance_uv": .2}},
                                   {"compass_dir": "ne"}, {"id": "x", "foo": 1, "retry_policy": {"max_retry": 2}}))
    text = "\n".join(notes)
    assert "polar_from_origin chỉ tới chỗ khác" in text and "ghi hướng S nhưng uv nằm ở hướng N" in text
    assert "ghi hướng NE nhưng uv nằm ở hướng N" in text and "foo" in text and "max_retry" in text


@pytest.mark.parametrize("text, words", [
    (plain({"uv": {"u": 640, "v": 180}, "id": "cua"}), "cua”: u, v là tỉ lệ"),
    (plain({}, {"uv": None}), "Điểm #2: thiếu uv"), (plain({"uv": {"u": .5}}), "đủ u và v"),
    (plain({"tower_name": ""}), "thiếu tower_name"), (plain({"when": {"wave": "ba"}}), "wave phải là số"),
    (plain({"when": 3}), "when"), (plain({"compass_dir": "Bắc"}), "compass_dir phải là N, NE"),
    (plain({"retry_policy": {"fallback_action": "retry"}}), "skip, recalibrate_camera, abort"),
    (plain({"retry_policy": {"max_retries": 99}}), "từ 0 tới 20"), (plain({"upgrade_target": 3}), "{top: 3, bottom: 1}"),
    (plain({"upgrade_target": [{"level": 1}, {"level": 7}]}), "lần nâng #2: level phải từ 1 tới 5"),
    (plain(loadout=[{"slot": 1, "tower_name": "A"}, {"slot": 1, "tower_name": "B"}]), "loadout #2"),
    (plain(*({"tower_name": n} for n in "ABCDEFG")), "“G” không có trong loadout"),
    (plain(version=9), "phiên bản mới hơn"), (plain(format="other"), "không phải file bản đồ"),
    ("[1, 2]", "không phải file bản đồ"),
    ('{"waypoints": [\n  {"order": 1,}]}', "dòng 2"), ("a: [1\nb: 2", "YAML sai cú pháp ở dòng"), ("a: &x [1]\nb: *x", "alias"),
    (b"\xff\xfe\x00", "UTF-8"), ("", "không phải file bản đồ"), ("[" * 100000, "cấu trúc")])
def test_mistakes_are_pointed_out(text, words):
    with pytest.raises(MacroError) as e:
        mapfile.loads(text)
    assert words in str(e.value)


def test_any_garbage_is_refused_politely():
    """File từ người lạ: hỏng kiểu gì cũng chỉ ra MacroError, hoặc thành một macro hợp lệ."""
    good, rng = mapfile.to_map(sample())[0], random.Random(4)
    junk = (None, [], {}, "x", "", -1, 7, 1e99, float("nan"), True, [None], {"u": "a"}, "1:30", 2.5)

    def spots(node, path=()):
        yield path
        for key in (node if isinstance(node, dict) else range(len(node)) if isinstance(node, list) else ()):
            yield from spots(node[key], (*path, key))
    places, ok = list(spots(good)), 0
    for _ in range(1500):
        bad = copy.deepcopy(good)
        for path in rng.sample(places[1:], rng.choice((1, 1, 2, 5))):
            node = bad
            try:
                for key in path[:-1]:
                    node = node[key]
                node[path[-1]] = copy.deepcopy(rng.choice(junk))
            except (TypeError, KeyError, IndexError):
                pass        # chỗ này vừa bị thay bằng thứ khác ở lượt trước
        try:
            macro, _ = mapfile.from_map(bad)
        except MacroError:
            continue
        ok += 1
        assert model.clean_macro(macro) == macro
    assert ok > 100


def test_picture_of_another_size():
    """Ảnh 1920x1200: đưa về cỡ chuẩn, điểm giữa ảnh vẫn ở giữa."""
    img = np.zeros((1200, 1920, 3), np.uint8)
    img[580:620, 940:980] = 255
    macro, _ = mapfile.loads(plain({}, images={"reference": vision.encode_photo(img), "ui_mask": vision.encode_image(img)}))
    out = vision.decode_image(macro["camera"]["reference"])
    ys, xs = np.nonzero(out[:, :, 0] > 128)
    assert out.shape == (720, 1280, 3) and macro["camera"]["ui_mask"] == ""
    assert abs(xs.mean() - 639.5) < 1 and abs(ys.mean() - 359.5) < 1 and abs(np.ptp(xs) - np.ptp(ys)) <= 1


def test_macro_files_still_open():
    macro = sample()
    assert mapfile.loads(model.dumps(macro)) == (macro, [])
