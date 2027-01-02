"""Tài liệu, schema và file mẫu phải nói đúng những gì code đang làm."""
import copy
import json
import math
import re
from pathlib import Path

import pytest

from tdxmacro import compass, mapfile
from tdxmacro.compass import Camera, between, project
from tdxmacro.model import MacroError

DOCS = Path(__file__).resolve().parents[1] / "docs"
SCHEMA = json.loads((DOCS / "tdx-map.schema.json").read_text(encoding="utf-8"))
GUIDE = (DOCS / "waypoints.md").read_text(encoding="utf-8")
TYPES = {       # tên trong TypeScript -> tên mục trong file
    "TdxMap": "", "ReferenceCamera": "reference_camera", "CompassOrigin": "compass_origin", "LoadoutSlot": "loadout",
    "Waypoint": "waypoints", "UV": "uv", "Polar": "polar_from_origin", "Condition": "when", "Upgrade": "upgrade_target",
    "Offset": "offset_px", "RetryPolicy": "retry_policy", "Images": "images"}


def test_same_names_everywhere():
    """Bảng tên mục trong mapfile.py, schema cho trình soạn thảo và interface TypeScript."""
    parts = {"": SCHEMA, **SCHEMA["definitions"]}
    assert {name: tuple(part["properties"]) for name, part in parts.items()} == mapfile.KEYS
    script = {TYPES[name]: tuple(re.findall(r"(?:^|[{;])\s*(\$?\w+)\??:", re.sub(r"//.*|(?<=: )\{[^}]*\}", "", body), re.M))
              for name, body in re.findall(r"interface (\w+) \{(.*?)\n?\}\n", GUIDE, re.S)}
    assert script == mapfile.KEYS


def with_value(section, key, value):
    """Một file tối thiểu có giá trị này ở đúng mục của nó."""
    point = {"tower_name": "Scout", "uv": {"u": .5, "v": .5}}
    raw = {"loadout": [{"slot": 1, "tower_name": "Scout"}], "waypoints": [point]}
    if section in ("reference_camera", "compass_origin", "images"):
        raw[section] = {key: value}
    elif section == "loadout":
        raw["loadout"][0][key] = value
    elif section == "waypoints":
        point[key] = value
    elif section == "upgrade_target":
        point[section] = [{key: value}]
    else:
        point[section] = {**point.get(section, {}), key: value}
        if section == "polar_from_origin":
            del point["uv"]
            point[section] = {"bearing_deg": 0, "distance_uv": .1, **point[section]}
    return raw


def leaves():
    for section, part in SCHEMA["definitions"].items():
        for key, rule in part["properties"].items():
            if "enum" in rule or "minimum" in rule:
                yield pytest.param(section, key, rule, id=f"{section}.{key}")


@pytest.mark.parametrize("section, key, rule", list(leaves()))
def test_schema_allows_what_the_app_accepts(section, key, rule):
    good = rule.get("enum") or (rule["minimum"], rule["maximum"])
    bad = ("khong-co", 7) if "enum" in rule else (rule["minimum"] - 1, rule["maximum"] + 1, "x", True)
    for value in good:
        mapfile.from_map(with_value(section, key, value))
    for value in bad:
        with pytest.raises(MacroError):
            mapfile.from_map(with_value(section, key, value))


@pytest.mark.parametrize("name", ["example.map.json", "example.map.yaml"])
def test_examples_open(name):
    macro, notes = mapfile.loads((DOCS / name).read_bytes())
    assert len(notes) == 1 and "không kèm ảnh" in notes[0]
    again, lost = mapfile.to_map(macro)
    assert not lost and mapfile.from_map(copy.deepcopy(again))[0] == macro
    raw = mapfile.parse((DOCS / name).read_bytes())
    for old, new in zip(raw["waypoints"], again["waypoints"]):
        assert new["compass_dir"] == old.get("compass_dir", new["compass_dir"])
        assert new["polar_from_origin"] == old.get("polar_from_origin", new["polar_from_origin"])


def test_code_in_the_guide_is_the_real_code():
    source = Path(compass.__file__).read_text(encoding="utf-8")
    *quoted, example = re.findall(r"```python\n(.*?)```", GUIDE, re.S)
    assert len(quoted) == 6 and all(block in source for block in quoted)
    scope = {}
    exec(example, scope)
    told = [tuple(map(int, pair)) for pair in re.findall(r"# \((\d+), (\d+)\)", example)]
    assert told == [scope["click"].client, scope["click"].screen] and scope["click"].ok


def test_numbers_in_the_guide():
    """Bảng sai số khi xoay thẳng trên ảnh, và công thức rút gọn khi camera nhìn thẳng đứng."""
    def turned(x, y, degrees, cx, cy, ax=1, ay=1):
        a, dx, dy = math.radians(degrees), (x - cx) / ax, (y - cy) / ay
        return cx + ax * (dx * math.cos(a) - dy * math.sin(a)), cy + ay * (dx * math.sin(a) + dy * math.cos(a))
    points = [(200, 120), (1080, 120), (200, 560), (1080, 560), (640, 120), (900, 360), (400, 300)]
    ways = [lambda x, y, a: turned(x, y, a, 640, 360, 1280, 720), lambda x, y, a: turned(x, y, a, 640, 360),
            lambda x, y, a: turned(x, y, a, 500, 300)]
    rows = re.findall(r"^  \| (?:Xoay|Chiếu).*?((?:\| [\d /]+ ){4})\|$", GUIDE, re.M)
    assert len(rows) == 4
    for way, row in zip(ways, rows):
        for angle, told in zip((5, 10, 45, 90), re.findall(r"(\d+) / (\d+)", row)):
            matrix = between(Camera(yaw=-angle))
            off = [math.dist(way(*p, angle), project(matrix, *p)) for p in points]
            assert (round(sum(off) / len(off)), round(max(off))) == tuple(map(int, told))
    straight = between(Camera(yaw=30, pitch=90, zoom=1.2), reference=Camera(pitch=90))
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    for x, y in points:
        assert project(straight, x, y) == pytest.approx((640 + 1.2 * (c * (x - 640) + s * (y - 360)),
                                                         360 + 1.2 * (-s * (x - 640) + c * (y - 360))))
