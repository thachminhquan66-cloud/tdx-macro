import json

import pytest

from tdxmacro import model, storage
from tdxmacro.model import MacroError, new_step
from tdxmacro.recorder import build_steps


def test_round_trip():
    m = model.new_macro("A", "Oil Rig", "Expert")
    m["steps"] = [new_step(k) for k in model.STEP_TYPES]
    m["tasks"] = [model.new_task(k) for k in model.TASK_TYPES]
    assert model.loads(model.dumps(m)) == m
    for s in m["steps"] + m["tasks"]:
        assert isinstance(model.describe(s), str)


@pytest.mark.parametrize("text", [
    "{", "[]", "null", '{"format":"x"}', '{"format":"tdx-macro","version":99}',
    '{"format":"tdx-macro","version":1,"steps":{"a":1}}',
    '{"format":"tdx-macro","version":1,"steps":[{"type":"run_program"}]}',
    '{"format":"tdx-macro","version":1,"steps":[{"type":["click"]}]}',
    '{"format":"tdx-macro","version":1,"steps":[{"type":"key","key":"win"}]}',
    '{"format":"tdx-macro","version":1,"steps":[{"type":"wait","seconds":NaN}]}',
    '{"format":"tdx-macro","version":1,"steps":[{"type":"click","x":"a"}]}',
    '{"format":"tdx-macro","version":1,"steps":[{"type":"click_image","image":"@@"}]}',
    '{"format":"tdx-macro","version":1,"detect":{"wave_region":[1,2]}}',
    '{"format":"tdx-macro","version":1,"detect":{"deselect":5}}',
])
def test_rejects_bad_files(text):
    with pytest.raises(MacroError):
        model.loads(text)


def test_problems():
    m = model.new_macro()
    assert model.problems(m)
    m["steps"] = [new_step("upgrade", tower="X"), new_step("wait_wave"), new_step("place", cost=5),
                  new_step("click_image"), new_step("task", name="?"), new_step("click_text")]
    assert len(model.problems(m)) == 4      # chờ wave, chờ tiền thì macro tự đọc HUD, không bắt khoanh vùng nữa
    m["steps"] = [new_step("place"), new_step("upgrade")]
    assert model.problems(m) == []


def test_build_steps():
    ev = [(0.0, "key", "1", True), (0.1, "key", "1", False),
          (0.5, "mouse", 100, 200, "left", True), (0.55, "mouse", 101, 200, "left", False),
          (1.0, "key", "shift", True), (1.2, "mouse", 5, 5, "left", True),
          (1.25, "mouse", 5, 5, "left", False), (1.5, "key", "shift", False),
          (2.0, "scroll", 9, 9, 1), (2.1, "scroll", 9, 9, 1),
          (3.0, "mouse", 0, 0, "right", True), (3.5, "mouse", 90, 0, "right", False),
          (4.0, "key", "w", True)]
    steps = build_steps(ev)
    assert [s["type"] for s in steps] == ["key", "click", "key_down", "click", "key_up", "scroll",
                                          "drag", "key_down", "key_up"]
    assert steps[1]["delay"] == pytest.approx(0.4)
    assert steps[5]["amount"] == 2
    # Tổng thời gian phát lại phải khớp thời gian đã ghi.
    assert sum(s["delay"] + s.get("hold", 0) for s in steps) == pytest.approx(3.9, abs=0.01)
    assert build_steps([]) == []


def test_smart_convert():
    raw = [new_step("key", key="2", delay=1), new_step("click", x=300, y=300, delay=.5),
           new_step("click", x=305, y=298, delay=4), new_step("key", key="e", delay=.2),
           new_step("key", key="r", delay=6), new_step("click", x=900, y=600)]
    out, found = model.smart_convert(raw)
    assert [s["type"] for s in out] == ["place", "upgrade", "upgrade", "click"] and found == 3
    assert [s["delay"] for s in out[:3]] == [1.5, 4.2, 6]
    assert out[2]["path"] == "bottom" and out[0]["key"] == "2"
    assert model.smart_convert(out) == (out, 0)


def test_library_and_settings(tmp_path):
    lib = storage.Library(tmp_path / "m")
    m = model.new_macro("x", "Oil Rig", "Expert")
    a, b = lib.add(m), lib.add(m)
    assert (a.name, b.name) == ("OilRig_Expert.json", "OilRig_Expert_2.json")
    assert lib.load(a) == m
    assert storage.file_stem(model.new_macro("../../CON")) == "CON_"
    f = tmp_path / "s.json"
    f.write_text(json.dumps({"loops": "x", "speed": 2, "junk": 1}))
    s = storage.Settings(f)
    assert s["loops"] == 1 and s["speed"] == 2 and "junk" not in s
    s["author"] = "Quân"
    s.save()
    assert storage.Settings(f)["author"] == "Quân"


def test_recorded_snapshot_becomes_image_click():
    ev = [(1.0, "mouse", 5, 5, "left", True), (1.1, "mouse", 5, 5, "left", False), (2.0, "key", "e", True),
          (2.1, "key", "e", False)]
    steps = build_steps(ev, {1.0: "AAAA"})
    out, found = model.to_image_clicks(steps, range(2))
    assert found == 1 and out[0]["type"] == "click_image" and out[0]["image"] == "AAAA" and out[1] == steps[1]
