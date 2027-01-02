"""File bản đồ: kế hoạch đặt trụ của một map, dạng JSON hoặc YAML, để chia sẻ và sửa tay.

File macro giữ nguyên mọi thứ để máy đọc. File bản đồ chỉ gồm những gì người soạn quan tâm: bộ trụ, các điểm đặt theo
(u, v), thứ tự, cấp cần nâng, điều kiện, và cách xử lý khi đặt hụt. Ý nghĩa từng mục: docs/waypoints.md.
Người ta sẽ sửa tay, nên đọc vào phải chỉ rõ sai ở điểm nào, còn chỗ nào đoán được thì vẫn đọc và báo lại.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter

import yaml

from . import model, plan, vision
from .build_info import REPO
from .camera import to_standard
from .compass import DIRECTIONS, Camera, Compass, direction
from .model import Field, MacroError

FORMAT, VERSION = "tdx-map", 1
MAX_BYTES = 8_000_000
# Ghi vào đầu file để VS Code gợi ý tên mục và báo lỗi ngay lúc sửa tay.
SCHEMA = f"https://raw.githubusercontent.com/{REPO}/main/docs/tdx-map.schema.json" if REPO else ""
# Cách ghi trong file -> lựa chọn on_fail của bước đặt trụ.
FALLBACK = {"skip": "skip", "recalibrate_camera": "camera", "abort": "stop", "later": "later", "next_loop": "next_loop"}
PITCH = round(Camera.pitch)     # góc dọc sau khi kéo camera xuống hết cỡ, Roblox không cho nhìn thẳng đứng
# Các mục có trong từng phần của file. docs/tdx-map.schema.json phải khớp với bảng này, test sẽ kiểm tra.
KEYS = {
    "": ("$schema", "format", "version", "map_id", "map_name", "difficulty", "author", "reference_camera", "compass_origin",
         "loadout", "waypoints", "images"),
    "reference_camera": ("yaw_deg", "pitch_deg", "zoom_level", "top_down_locked"),
    "compass_origin": ("u", "v", "north_offset_deg"),
    "loadout": ("slot", "tower_name", "cost"),
    "waypoints": ("id", "order", "tower_name", "compass_dir", "uv", "polar_from_origin", "when", "upgrade_target", "target_mode",
                  "rotate", "offset_px", "height", "retry_policy", "note"),
    "uv": ("u", "v"),
    "polar_from_origin": ("bearing_deg", "distance_uv"),
    "when": ("wave", "time_left_s", "cash"),
    "upgrade_target": ("order", "path", "level", "when", "cost"),
    "offset_px": ("dx", "dy"),
    "retry_policy": ("max_retries", "retry_delay_ms", "fallback_action"),
    "images": ("reference", "ui_mask"),
}
_SIDES = tuple(side for side, _ in model.PATHS)


# ---------------------------------------------------------------- macro -> file bản đồ
def _when(step) -> dict:
    out = {}
    if step["wave"]:
        out["wave"] = step["wave"]
        if step["left"] >= 0:
            out["time_left_s"] = step["left"]
    if step["cash"]:
        out["cash"] = step["cash"]
    return {"when": out} if out else {}


def to_map(macro) -> tuple[dict, list[str]]:
    """(nội dung file bản đồ, những thứ trong macro mà file bản đồ không chứa được)."""
    meta, camera, slots = macro["meta"], macro["camera"], model.slots(macro)
    w, h = macro["window"]["width"], macro["window"]["height"]
    origin = Compass(**macro["compass"])
    names, points, levels, lost, order = {}, {}, {}, Counter(), 0
    for slot, info in slots.items():    # file phân biệt các ô bằng tên trụ
        name = info["name"] or plan.unnamed(slot)
        names[slot] = f"{name} ô {slot}" if name.lower() in map(str.lower, names.values()) else name
    for s in macro["steps"]:
        kind, point = s["type"], points.get(s.get("tower"))
        if kind == "camera":        # luôn có ở đầu, không cần ghi ra
            continue
        if not s["enabled"]:
            lost["bước đang tắt"] += 1
        elif kind == "place" and point is None and s["key"] in names:
            u, v, order = s["x"] / w, s["y"] / h, order + 1
            bearing, far = origin.polar(u, v)
            points[s["tower"]] = {
                "id": s["tower"], "order": order, "tower_name": names[s["key"]], "compass_dir": direction(bearing),
                "uv": {"u": round(u, 5), "v": round(v, 5)},
                "polar_from_origin": {"bearing_deg": round(bearing, 2), "distance_uv": round(far, 5)},
                **_when(s),
                "upgrade_target": [],
                **({"rotate": s["rotate"]} if s["rotate"] else {}),
                **({"offset_px": {"dx": s["dx"], "dy": s["dy"]}} if s["dx"] or s["dy"] else {}),
                **({"height": s["height"]} if s["height"] else {}),
                "retry_policy": {"max_retries": s["retries"] if s["retries"] >= 0 else None,
                                 "retry_delay_ms": round(s["retry_delay"] * 1000),
                                 "fallback_action": next(k for k, v in FALLBACK.items() if v == s["on_fail"])},
                **({"note": s["note"]} if s["note"] else {})}
        elif kind == "upgrade" and point:
            key, order = (s["tower"], s["path"]), order + 1
            levels[key] = max(levels.get(key, 0), s["level"] or min(5, levels.get(key, 0) + s["times"]))
            point["upgrade_target"].append({"order": order, "path": s["path"], "level": levels[key], **_when(s),
                                            **({"cost": s["cost"]} if s["cost"] else {})})
        elif kind == "target" and point and "target_mode" not in point:
            point["target_mode"] = s["mode"]
        else:
            lost[model.STEP_TYPES[kind].label] += 1
    lost["tác vụ nền"] += len(macro["tasks"])
    return {
        **({"$schema": SCHEMA} if SCHEMA else {}), "format": FORMAT, "version": VERSION,
        "map_id": re.sub(r"\W+", "_", f"{meta['map'] or meta['name']} {meta['difficulty']}".strip().lower()),
        "map_name": meta["map"], "difficulty": meta["difficulty"], "author": meta["author"],
        "reference_camera": {"yaw_deg": 0, "pitch_deg": PITCH, "zoom_level": camera["zoom_in"],
                             "top_down_locked": "none" not in (camera["pitch"], camera["zoom"])},
        "compass_origin": {"u": origin.u, "v": origin.v, "north_offset_deg": origin.north},
        "loadout": [{"slot": int(slot), "tower_name": names[slot], "cost": slots[slot]["cost"]} for slot in sorted(slots)],
        "waypoints": list(points.values()),
        **({"images": {"reference": camera["reference"], "ui_mask": camera["ui_mask"]}} if camera["reference"] else {}),
    }, [f"{n} × {what}" for what, n in lost.items() if n]


def _pretty(value, pad="") -> str:
    """JSON dễ sửa tay: mục nào ngắn, hoặc chỉ gồm các giá trị đơn, thì nằm gọn trên một dòng."""
    inner = list(value.values() if isinstance(value, dict) else value) if isinstance(value, (dict, list)) else []
    line = json.dumps(value, ensure_ascii=False)
    if len(pad + line) < 100 or not any(isinstance(v, (dict, list)) for v in inner):
        return line
    more = pad + "  "
    names = [json.dumps(k, ensure_ascii=False) + ": " for k in value] if isinstance(value, dict) else [""] * len(inner)
    rows = ",\n".join(more + name + _pretty(v, more) for name, v in zip(names, inner))
    return f"{'{' if isinstance(value, dict) else '['}\n{rows}\n{pad}{'}' if isinstance(value, dict) else ']'}"


def dumps(macro, as_yaml=False) -> tuple[str, list[str]]:
    """(văn bản của file bản đồ, những thứ không chứa được)."""
    data, lost = to_map(macro)
    if not as_yaml:
        return _pretty(data) + "\n", lost
    head = f"# yaml-language-server: $schema={data.pop('$schema')}\n" if SCHEMA else ""
    return head + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=None, width=10**9), lost


# ---------------------------------------------------------------- file bản đồ -> macro
class _Loader(yaml.SafeLoader):
    """YAML không có alias: file từ người khác không thể phình to ra khi đọc."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise MacroError("YAML có dấu * (alias), không dùng được ở đây")
        return super().compose_node(parent, index)


def parse(text: str | bytes):
    """Đọc JSON hoặc YAML. Lỗi cú pháp thì chỉ ra dòng để sửa tay."""
    if len(text) > model.MAX_FILE_BYTES:
        raise MacroError("File quá lớn")
    try:
        text = text.decode("utf-8-sig") if isinstance(text, bytes) else text
        if text.lstrip()[:1] in ("{", "["):
            return json.loads(text)
        if len(text) > MAX_BYTES:
            raise MacroError("File quá lớn")
        return yaml.load(text, _Loader)
    except UnicodeDecodeError:
        raise MacroError("File không phải văn bản UTF-8") from None
    except json.JSONDecodeError as e:
        raise MacroError(f"JSON sai cú pháp ở dòng {e.lineno}, cột {e.colno}: {e.msg}") from None
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        raise MacroError(f"YAML sai cú pháp{f' ở dòng {mark.line + 1}' if mark else ''}") from None
    except (RecursionError, ValueError) as e:
        raise e if isinstance(e, MacroError) else MacroError("File có cấu trúc không hợp lệ") from None


class _Part:
    """Một mục của file: lấy từng giá trị ra, lỗi thì báo đúng chỗ, tên mục lạ thì ghi vào notes."""

    def __init__(self, raw, section, where, notes):
        if raw is None:
            raw = {}
        if not isinstance(raw, dict):
            raise MacroError(f"{where}: “{section}” phải là một nhóm có tên mục, ví dụ {{{', '.join(KEYS[section][:2])}}}")
        self.raw, self.section, self.where, self.notes = raw, section, where, notes
        strange = [str(k)[:30] for k in raw if k not in KEYS[section]]
        if strange:
            notes.append(f"{where}: không có mục tên {', '.join(strange)}, đã bỏ qua")

    def part(self, key) -> _Part:
        return _Part(self.raw.get(key), key, self.where, self.notes)

    def has(self, key) -> bool:
        return self.raw.get(key) is not None

    def text(self, key, limit=100) -> str:
        value = self.raw.get(key)
        if isinstance(value, (dict, list)):
            raise MacroError(f"{self.where}: {key} phải là chữ")
        return "" if value is None else str(value)[:limit].strip()

    def number(self, key, default, lo, hi, whole=False):
        value = self.raw.get(key)
        if value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise MacroError(f"{self.where}: {key} phải là số, trong file là {str(value)[:30]!r}")
        if not lo <= value <= hi:
            raise MacroError(f"{self.where}: {key} phải từ {lo:g} tới {hi:g}, trong file là {value:g}")
        return round(value) if whole else float(value)

    def choice(self, key, default, allowed):
        value = self.text(key) or default
        found = next((a for a in allowed if a.lower() == value.lower()), None)
        if found is None:
            raise MacroError(f"{self.where}: {key} phải là {', '.join(allowed)}, trong file là {value!r}")
        return found


def _condition(part) -> dict:
    """Mục when -> các trường wave, left, cash của một bước."""
    when = part.part("when")
    left = when.raw.get("time_left_s")
    if isinstance(left, str) and re.fullmatch(r"\d+:\d\d", left.strip()):       # viết kiểu đồng hồ trong game: "1:05"
        when.raw = {**when.raw, "time_left_s": int(left.split(":")[0]) * 60 + int(left.split(":")[1])}
    out = {"wave": when.number("wave", 0, 0, 100000, True), "left": when.number("time_left_s", -1, -1, 100000, True),
           "cash": when.number("cash", 0, 0, 10**9, True)}
    if out["left"] >= 0 and not out["wave"]:
        part.notes.append(f"{part.where}: time_left_s chỉ có nghĩa khi có wave đi kèm, đã bỏ qua")
        out["left"] = -1
    return out


def _spot(point, origin) -> tuple[float, float]:
    """(u, v) của một điểm. Có uv thì theo uv; compass_dir và polar_from_origin chỉ để người đọc dễ hình dung."""
    if isinstance(point.raw.get("uv"), list) and len(point.raw["uv"]) == 2:
        point.raw = {**point.raw, "uv": dict(zip("uv", point.raw["uv"]))}
    polar = point.part("polar_from_origin")
    told = None
    if polar.has("bearing_deg") and polar.has("distance_uv"):
        told = origin.point(polar.number("bearing_deg", 0, -360, 360), polar.number("distance_uv", 0, 0, 10))
    if point.has("uv"):
        uv = point.part("uv")
        if not (uv.has("u") and uv.has("v")):
            raise MacroError(f"{point.where}: uv phải có đủ u và v")
        u, v = (uv.number(k, 0, -10**6, 10**6) for k in "uv")
        if max(abs(u), abs(v)) > 15:
            raise MacroError(f"{point.where}: u, v là tỉ lệ của ảnh bản đồ (0 tới 1), không phải pixel")
        if told and max(abs(told[0] - u), abs(told[1] - v)) > .02:
            point.notes.append(f"{point.where}: polar_from_origin chỉ tới chỗ khác với uv, đã lấy theo uv")
    elif told:
        u, v = told
    else:
        raise MacroError(f"{point.where}: thiếu uv (hoặc polar_from_origin gồm bearing_deg và distance_uv)")
    if point.has("compass_dir"):
        label = point.choice("compass_dir", "", DIRECTIONS)
        bearing, far = origin.polar(u, v)
        if far > .02 and abs((bearing - 45 * DIRECTIONS.index(label) + 180) % 360 - 180) > 30:
            point.notes.append(f"{point.where}: ghi hướng {label} nhưng uv nằm ở hướng {direction(bearing)}, đã lấy theo uv")
    return u, v


def _upgrades(point) -> list[tuple]:
    """Mục upgrade_target -> [(order hoặc None, các trường của bước nâng cấp)]."""
    raw, out = point.raw.get("upgrade_target"), []
    if isinstance(raw, dict) and raw and set(raw) <= set(_SIDES):       # viết gọn: {top: 3, bottom: 1}
        raw = [{"path": side, "level": level} for side, level in raw.items() if level]
    if raw and not isinstance(raw, list):
        raise MacroError(f"{point.where}: upgrade_target phải là {{top: 3, bottom: 1}} hoặc danh sách các lần nâng")
    for n, item in enumerate(raw or [], 1):
        part = _Part(item, "upgrade_target", f"{point.where}, lần nâng #{n}", point.notes)
        out.append((part.number("order", None, -10**6, 10**6), {
            "path": part.choice("path", "top", _SIDES), "level": part.number("level", 1, 1, 5, True),
            "cost": part.number("cost", 0, 0, 10**9, True), **_condition(part)}))
    return out


def _loadout(top) -> dict:
    """{tên trụ viết thường: (ô, tên, giá)}"""
    raw = top.raw.get("loadout") or []
    if not isinstance(raw, list):
        raise MacroError("loadout phải là danh sách các ô trụ")
    out = {}
    for n, item in enumerate(raw, 1):
        part = _Part(item, "loadout", f"loadout #{n}", top.notes)
        slot, name = part.number("slot", n, 1, 6, True), part.text("tower_name", 60)
        if name:
            if slot > 6 or name.lower() in out or slot in [s for s, *_ in out.values()]:
                raise MacroError(f"loadout #{n}: có 6 ô, mỗi ô một loại trụ khác nhau")
            out[name.lower()] = slot, name, part.number("cost", 0, 0, 10**9, True)
    return out


def from_map(raw) -> tuple[dict, list[str]]:
    """Nội dung file bản đồ -> (macro chạy được, những điều nên báo cho người dùng)."""
    notes: list[str] = []
    top = _Part(raw, "", "File", notes)
    if top.text("format") not in ("", FORMAT) or not isinstance(raw.get("waypoints"), list):
        raise MacroError("Đây không phải file bản đồ của TDX Macro")
    if top.number("version", VERSION, 1, 10**6) > VERSION:
        raise MacroError("File này được tạo bằng phiên bản mới hơn, hãy cập nhật ứng dụng")
    name, rank = top.text("map_name"), top.text("difficulty")
    rank = next((d for d in model.DIFFICULTIES if d.lower() == rank.lower()), rank)
    title = " ".join(filter(None, (name or top.text("map_id"), rank))) or "Kế hoạch"
    macro = model.new_macro(title, name, rank, top.text("author"))
    macro["rebuild"]["enabled"] = True

    camera = top.part("reference_camera")
    if camera.raw.get("top_down_locked") is False:
        macro["camera"].update(pitch="none", zoom="none")
    elif abs(camera.number("pitch_deg", PITCH, -90, 90) - PITCH) > 1:
        notes.append(f"Macro luôn kéo camera xuống hết cỡ ({PITCH}°) nên pitch_deg trong file không có tác dụng")
    macro["camera"]["zoom_in"] = camera.number("zoom_level", 0, 0, 50, True)
    if camera.number("yaw_deg", 0, -360, 360):
        notes.append("yaw_deg chỉ để tham khảo: macro đo hướng camera bằng cách so với ảnh bản đồ")
    spot = top.part("compass_origin")
    macro["compass"] = {"u": spot.number("u", .5, -5, 6), "v": spot.number("v", .5, -5, 6),
                        "north": spot.number("north_offset_deg", 0, -360, 360)}
    origin, slots = Compass(**macro["compass"]), _loadout(top)

    w, h, queue = macro["window"]["width"], macro["window"]["height"], []
    for n, item in enumerate(raw["waypoints"], 1):
        where = f"Điểm “{str(item['id'])[:40]}”" if isinstance(item, dict) and item.get("id") else f"Điểm #{n}"
        point = _Part(item, "waypoints", where, notes)
        kind, order = point.text("tower_name", 60), point.number("order", n, -10**6, 10**6)
        if not kind:
            raise MacroError(f"{where}: thiếu tower_name")
        if kind.lower() not in slots:
            free = [s for s in range(1, 7) if s not in [used for used, *_ in slots.values()]]
            if not free:
                raise MacroError(f"{where}: trụ “{kind}” không có trong loadout, mà loadout đã đủ 6 ô")
            slots[kind.lower()] = free[0], kind, 0
            notes.append(f"“{kind}” chưa có trong loadout nên tạm xếp vào ô {free[0]}, hãy kiểm tra lại")
        u, v = _spot(point, origin)
        if not (0 <= u <= 1 and 0 <= v <= 1):
            notes.append(f"{where}: nằm ngoài ảnh bản đồ, macro sẽ phải đi bộ tới gần")
        policy, offset = point.part("retry_policy"), point.part("offset_px")
        place = {"x": u * w, "y": v * h, "rotate": point.number("rotate", 0, 0, 100, True),
                 "dx": offset.number("dx", 0, -200, 200, True), "dy": offset.number("dy", 0, -200, 200, True),
                 "height": point.number("height", 0, 0, .5), "note": point.text("note", 200),
                 "retries": policy.number("max_retries", -1, 0, 20, True),
                 "retry_delay": policy.number("retry_delay_ms", 0, 0, 60000) / 1000,
                 "on_fail": FALLBACK[policy.choice("fallback_action", "later", FALLBACK)], **_condition(point)}
        # (order, điểm thứ mấy, việc thứ mấy của điểm đó, loại trụ, có giữ chỗ trong hàng đợi chung không, loại bước, các trường)
        queue.append((order, n, 0, kind, True, "place", place))
        if point.has("target_mode"):
            queue.append((order, n, 1, kind, False, "target", {"mode": point.choice("target_mode", "", model.MODES)}))
        for i, (at, fields) in enumerate(_upgrades(point), 2):
            order = max(order, order if at is None else at)
            queue.append((order, n, i, kind, at is not None, "upgrade", fields))

    steps, labels, after, last = [], {}, [], {}
    ids = [str(p.get("id") or "") for p in raw["waypoints"]]
    for _, n, _, kind, queued, what, fields in sorted(queue, key=lambda q: q[:3]):
        slot, tower, cost = slots[kind.lower()]
        # Không ghi wave thì theo giờ của việc đứng trước trong hàng đợi chung. Cấp không ghi order thì đi theo trụ của nó.
        after.append(last.get(0 if queued else n))
        last.update({n: len(steps), **({0: len(steps)} if queued else {})})
        if what == "place":
            own = ids[n - 1]
            labels[n] = own if model.kind_of(own) == tower and own not in labels.values() and ids.count(own) == 1 else None
            if labels[n] is None:       # tên tự đặt không cho biết loại trụ, nên đặt lại theo kiểu “Scout #1”
                taken = [{"type": "place", "tower": t} for t in (*ids, *labels.values()) if t]
                labels[n] = plan.new_label(taken, tower)
            fields = {**fields, "key": str(slot), "cost": cost}
        steps.append(model.new_step(what, tower=labels[n], **fields))
    macro["loadout"] = {str(slot): {"name": tower, "cost": cost} for slot, tower, cost in sorted(slots.values())}
    macro["steps"] = [model.new_step("camera"), *plan.arrange(steps, after)]
    if name and rank in model.DIFFICULTIES:
        macro["intro"] = plan.way_in(name, rank)

    images = top.part("images")
    data = {k: model.clean_value(Field("", "", "image"), images.raw.get(k) or "") for k in model.CAMERA_IMAGES}
    picture, mask = (vision.decode_image(v) for v in data.values())
    if picture is None:
        notes.append("File không kèm ảnh bản đồ. Các điểm chỉ đúng với ảnh mà người soạn đã dùng: hãy chụp map rồi bấm “Căn lại” "
                     "ở tab Bản đồ cho khớp")
    else:
        same = picture.shape[:2] == (h, w)      # ảnh cỡ khác thì đưa về cỡ chuẩn, giữ nguyên tâm
        macro["camera"]["reference"] = data["reference"] if same else vision.encode_photo(to_standard(picture, (w, h)), 88)
        if mask is not None and same:
            macro["camera"]["ui_mask"] = data["ui_mask"]
    return model.clean_macro(macro), notes


def loads(text: str | bytes) -> tuple[dict, list[str]]:
    """Đọc file người dùng chọn: file macro hoặc file bản đồ, JSON hoặc YAML. Trả về (macro, những điều nên báo)."""
    raw = parse(text)
    if isinstance(raw, dict) and raw.get("format") == model.FORMAT:
        return model.clean_macro(raw), []
    return from_map(raw if isinstance(raw, dict) else {})
