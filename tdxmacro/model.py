"""Định dạng file macro: khai báo các loại bước, kiểm tra dữ liệu, chuyển đổi.

Mỗi bước là một dict thuần để ghi thẳng ra JSON. STEP_TYPES / TASK_TYPES là nguồn duy nhất
mô tả các trường: trình kiểm tra, hộp thoại chỉnh sửa và bảng timeline đều đọc từ đây.
"""
from __future__ import annotations

import base64
import binascii
import json
import math
import re
from dataclasses import dataclass
from typing import Any

FORMAT = "tdx-macro"
# 2: bước có điều kiện wave/giờ, nâng tới cấp, chế độ ngắm, skip, click chữ, chọn map và độ khó
# 3: soạn trên bản đồ: bộ trụ, la bàn, điều kiện tiền, cách thử lại và phần nhích thêm của từng chỗ đặt trụ
FORMAT_VERSION = 3
MAX_STEPS = 20000
MAX_IMAGE_B64 = 3_000_000
MAX_FILE_BYTES = 50_000_000

# Chỉ những phím này được phép gửi đi. Cố ý không có phím Windows và Alt, để file macro tải
# từ người khác không thể mở hộp Run hay chuyển cửa sổ trên máy người dùng.
KEYS = tuple(
    list("abcdefghijklmnopqrstuvwxyz0123456789")
    + ["space", "enter", "esc", "tab", "backspace", "delete", "shift", "ctrl",
       "up", "down", "left", "right"]
    + [f"f{i}" for i in range(1, 9)]
)
KEY_ALIASES = {"escape": "esc", "return": "enter", "control": "ctrl", "del": "delete"}


class MacroError(ValueError):
    """File macro không hợp lệ."""


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    kind: str  # int float bool str key keys choice coord image region points tower
    default: Any = None
    lo: float = 0
    hi: float = 100000
    choices: tuple = ()  # ((giá trị, nhãn), ...)
    hint: str = ""
    more: bool = False   # ít khi cần: hộp thoại giấu trong mục “Nâng cao”


@dataclass(frozen=True)
class Spec:
    label: str
    fields: tuple


TIMEOUT_CHOICES = (("continue", "Bỏ qua, chạy tiếp"), ("next_loop", "Sang vòng lặp mới"),
                   ("stop", "Dừng macro"))
BUTTONS = (("left", "Trái"), ("right", "Phải"), ("middle", "Giữa"))
FAIL_CHOICES = (("later", "Chạy tiếp, tự thử lại khi rảnh"), ("camera", "Căn lại camera rồi thử lại"),
                ("skip", "Bỏ qua luôn"), ("next_loop", "Sang vòng lặp mới"), ("stop", "Dừng macro"))
PATHS = (("top", "Nhánh trên"), ("bottom", "Nhánh dưới"))

# Chế độ ngắm của trụ, đúng thứ tự khi bấm phím đổi trong game.
MODES = ("FIRST", "LAST", "STRONGEST", "WEAKEST", "CLOSEST", "FARTHEST", "RANDOM")
ABILITIES = ("g", "h", "j", "x")     # phím của các nút kỹ năng bên phải bảng trụ

_X = Field("x", "X", "coord")
_Y = Field("y", "Y", "coord")
# Chỗ trên bản đồ tính theo góc camera chuẩn, nên có thể nằm ngoài khung hình khi người chơi đã đi chỗ khác.
_MAP_X = Field("x", "X", "coord", lo=-20000, hi=20000)
_MAP_Y = Field("y", "Y", "coord", lo=-20000, hi=20000)


def _wait_fields(timeout: float, then="continue") -> tuple:
    return (Field("timeout", "Chờ tối đa (giây, 0 = mãi mãi)", "float", timeout, 0, 86400),
            Field("on_timeout", "Khi quá giờ", "choice", then, choices=TIMEOUT_CHOICES))


_IMAGE = (
    Field("image", "Ảnh mẫu", "image", ""),
    Field("region", "Chỉ tìm trong vùng", "region", None, hint="Để trống = toàn màn hình game"),
    Field("threshold", "Độ giống tối thiểu", "float", 0.85, 0.5, 1.0),
)
_ON_FAIL = Field("on_fail", "Nếu thử lại vẫn hụt", "choice", "later", choices=FAIL_CHOICES)
_COST = Field("cost", "Chờ đủ tiền (0 = không chờ)", "int", 0, 0, 10**9,
              hint="Macro tự đọc tiền trên màn hình")

STEP_TYPES: dict[str, Spec] = {
    "click": Spec("Click chuột", (
        _X, _Y, Field("button", "Nút", "choice", "left", choices=BUTTONS),
        Field("hold", "Giữ (giây)", "float", 0.05, 0, 60),
        Field("image", "Ảnh tại chỗ click", "image", "",
              hint="Dùng khi đổi sang “Click hình ảnh”. Bước này vẫn click theo toạ độ"))),
    "drag": Spec("Kéo chuột", (
        _X, _Y, Field("x2", "Đến X", "coord"), Field("y2", "Đến Y", "coord"),
        Field("button", "Nút", "choice", "left", choices=BUTTONS),
        Field("hold", "Thời gian kéo (giây)", "float", 0.3, 0, 60))),
    "scroll": Spec("Lăn chuột", (
        _X, _Y, Field("amount", "Số nấc (âm = xuống)", "int", 1, -100, 100))),
    "key": Spec("Nhấn phím", (
        Field("key", "Phím", "key", "e"), Field("hold", "Giữ (giây)", "float", 0.05, 0, 600))),
    "key_down": Spec("Đè phím xuống", (Field("key", "Phím", "key", "shift"),)),
    "key_up": Spec("Nhả phím", (Field("key", "Phím", "key", "shift"),)),
    "wait": Spec("Chờ thời gian", (Field("seconds", "Số giây", "float", 1.0, 0, 86400),)),
    "wait_wave": Spec("Chờ wave", (
        Field("value", "Đến wave", "int", 1, 0, 100000),) + _wait_fields(600)),
    "wait_money": Spec("Chờ tiền", (
        Field("value", "Đủ số tiền", "int", 500, 0, 10**9),) + _wait_fields(300)),
    "wait_image": Spec("Chờ hình ảnh", _IMAGE + _wait_fields(60)),
    "click_image": Spec("Click hình ảnh", _IMAGE + _wait_fields(60) + (
        Field("verify", "Click lại nếu hình chưa biến mất", "bool", True,
              hint="Tắt với nút vẫn nằm yên sau khi bấm, ví dụ thẻ chọn chế độ chơi"),)),
    "camera": Spec("Chuẩn hoá camera", (
        Field("on_fail", "Nếu không về được góc chuẩn", "choice", "stop", choices=TIMEOUT_CHOICES,
              hint="Cách căn và ảnh chuẩn nằm ở tab Camera"),)),
    "place": Spec("Đặt trụ", (
        Field("tower", "Tên trụ", "tower", "Trụ 1"), Field("key", "Phím ô trụ", "key", "1"),
        _MAP_X, _MAP_Y, Field("rotate", "Xoay trụ trước khi đặt (số lần bấm R)", "int", 0, 0, 100), _COST,
        Field("verify", "Kiểm chứng đã đặt được, thử lại nếu hụt", "bool", True), _ON_FAIL,
        Field("retries", "Số lần thử lại (-1 = theo Cài đặt)", "int", -1, -1, 20, more=True),
        Field("retry_delay", "Nghỉ trước mỗi lần thử lại (giây)", "float", 0, 0, 60, more=True),
        Field("dx", "Nhích thêm sang phải (pixel)", "int", 0, -200, 200, more=True),
        Field("dy", "Nhích thêm xuống dưới (pixel)", "int", 0, -200, 200, more=True),
        Field("height", "Độ cao chỗ đặt (0 = mặt đất)", "float", 0, 0, .5, more=True,
              hint="Chỉ cần khi trụ trên đồi hay sân thượng bị đặt lệch. 0,05 = cao bằng 5% khoảng cách từ camera "
                   "tới nhân vật"))),
    "upgrade": Spec("Nâng cấp trụ", (
        Field("tower", "Tên trụ", "tower", "Trụ 1"),
        Field("path", "Nhánh", "choice", "top", choices=PATHS),
        Field("level", "Nâng tới cấp (0 = tính theo số lần)", "int", 0, 0, 5,
              hint="Macro nhìn bảng trụ để biết đang ở cấp mấy, nên không bao giờ nâng thừa"),
        Field("times", "Số lần", "int", 1, 1, 20), _COST,
        Field("verify", "Kiểm chứng đã nâng được, thử lại nếu hụt", "bool", True), _ON_FAIL)),
    "target": Spec("Đổi chế độ ngắm", (
        Field("tower", "Tên trụ", "tower", "Trụ 1"),
        Field("mode", "Chế độ", "choice", "FIRST", choices=tuple((m, m.capitalize()) for m in MODES)))),
    "ability": Spec("Dùng kỹ năng trụ", (
        Field("tower", "Tên trụ", "tower", "Trụ 1"),
        Field("which", "Phím kỹ năng", "choice", "g", choices=tuple((k, k.upper()) for k in ABILITIES)),
        Field("aim", "Kỹ năng cần chọn chỗ", "bool", False), _MAP_X, _MAP_Y)),
    "sell": Spec("Bán trụ", (Field("tower", "Tên trụ", "tower", "Trụ 1"),)),
    "skip": Spec("Bấm Skip Wave", (
        Field("timeout", "Chờ hộp skip tối đa (giây)", "float", 20, 0, 600),)),
    "click_text": Spec("Click nút có chữ", (
        Field("text", "Chữ trên nút", "str", "", hint="Không phân biệt hoa thường. Ví dụ: PLAY, BEGIN, READY"),
        _X, _Y,
        Field("verify", "Bấm lại nếu nút chưa nhận", "bool", False,
              hint="Nút đã nhận khi nó biến mất hoặc số phiếu trên nút tăng lên")) + _wait_fields(60)),
    "pick_map": Spec("Chọn map", (
        Field("text", "Tên map", "str", "", hint="Lượt này không có map đó thì macro bấm CHANGE MAPS để đổi lượt"),
        Field("walk", "Đi tới bảng map rồi giữ E để bỏ phiếu", "bool", True, hint="Tắt thì click thẳng vào bảng map"),
        _X, _Y) + _wait_fields(120, "stop")),
    "pick_mode": Spec("Chọn độ khó", (
        Field("image", "Hình trên thẻ độ khó", "image", ""),
        Field("x", "X so với nút BEGIN", "int", 0, -2000, 2000, hint="Dùng khi không nhận ra hình trên thẻ"),
        Field("y", "Y so với nút BEGIN", "int", 0, -2000, 2000)) + _wait_fields(120, "stop")),
    "task": Spec("Bật/tắt tác vụ nền", (
        Field("name", "Tên tác vụ", "str", ""), Field("on", "Bật", "bool", True))),
}

COMMON_FIELDS = (
    Field("delay", "Chờ trước bước này (giây)", "float", 0.2, 0, 86400),
    Field("wave", "Chỉ làm từ wave (0 = không xét)", "int", 0, 0, 100000),
    Field("left", "Khi wave còn (giây, -1 = ngay đầu wave)", "int", -1, -1, 100000,
          hint="Theo đồng hồ đếm ngược trong game"),
    Field("cash", "Chỉ làm khi đã có số tiền (0 = không xét)", "int", 0, 0, 10**9),
    Field("note", "Ghi chú", "str", ""),
    Field("enabled", "Kích hoạt bước này", "bool", True),
)

_TASK_COMMON = (
    Field("name", "Tên tác vụ", "str", "Tác vụ"),
    Field("interval", "Lặp lại mỗi (giây)", "float", 2.0, 0.1, 86400),
    Field("enabled", "Bật sẵn khi chạy", "bool", True,
          hint="Tắt ở đây rồi bật bằng bước “Bật/tắt tác vụ nền” nếu chỉ cần ở cuối game"),
)
TASK_TYPES: dict[str, Spec] = {
    "spam": Spec("Spam kỹ năng / phím", _TASK_COMMON + (
        Field("points", "Các điểm click", "points", ()),
        Field("keys", "Các phím nhấn", "keys", "g",
              hint="Cách nhau bằng dấu cách. Có điểm click: click từng điểm rồi nhấn các phím"))),
    "image": Spec("Tự click khi thấy hình", _TASK_COMMON + _IMAGE),
}

TOWER_STEPS = {"place", "upgrade", "target", "ability", "sell"}
DIFFICULTIES = ("Easy", "Intermediate", "Elite", "Expert", "Nightmare", "Endless")
SLOTS = "123456"        # phím của các ô trụ mang theo


# ---------------------------------------------------------------- kiểm tra dữ liệu

def _number(field: Field, value: Any, integer: bool):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise MacroError(f"“{field.label}” phải là số")
    value = min(max(value, field.lo), field.hi)
    return int(round(value)) if integer else round(float(value), 4)


def normalize_key(value: Any) -> str:
    key = str(value).strip().lower()
    key = KEY_ALIASES.get(key, key)
    if key not in KEYS:
        raise MacroError(f"Phím không được hỗ trợ: {str(value)[:20]!r}")
    return key


def clean_region(value: Any):
    """[x, y, w, h] trong hệ toạ độ cửa sổ chuẩn, hoặc None."""
    if not value:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise MacroError("Vùng phải gồm 4 số x, y, rộng, cao")
    x, y, w, h = (_number(Field("", "Vùng", "int"), v, True) for v in value)
    if w < 2 or h < 2:
        raise MacroError("Vùng quá nhỏ")
    return [x, y, w, h]


def clean_value(field: Field, value: Any) -> Any:
    kind = field.kind
    if kind in ("int", "coord"):
        return _number(field, value, True)
    if kind == "float":
        return _number(field, value, False)
    if kind == "bool":
        return bool(value)
    if kind in ("str", "tower"):
        return str(value)[:200].strip()
    if kind == "key":
        return normalize_key(value)
    if kind == "keys":
        return " ".join(normalize_key(k) for k in re.split(r"[\s,]+", str(value)[:500]) if k)
    if kind == "choice":
        if value not in [c[0] for c in field.choices]:
            raise MacroError(f"“{field.label}” không hợp lệ: {str(value)[:20]!r}")
        return value
    if kind == "region":
        return clean_region(value)
    if kind == "points":
        if not isinstance(value, (list, tuple)) or len(value) > 200:
            raise MacroError("Danh sách điểm không hợp lệ")
        if not all(isinstance(p, (list, tuple)) and len(p) == 2 for p in value):
            raise MacroError("Mỗi điểm phải gồm 2 số x, y")
        return [[_number(_X, v, True) for v in p] for p in value]
    if kind == "image":
        if not isinstance(value, str) or len(value) > MAX_IMAGE_B64:
            raise MacroError("Ảnh mẫu không hợp lệ hoặc quá lớn")
        try:
            base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError):
            raise MacroError("Ảnh mẫu bị hỏng") from None
        return value
    raise AssertionError(kind)


def _clean(specs: dict, common: tuple, raw: Any) -> dict:
    if not isinstance(raw, dict):
        raise MacroError("phải là một object")
    kind = raw.get("type")
    if not isinstance(kind, str) or kind not in specs:
        raise MacroError(f"loại không hỗ trợ: {str(kind)[:30]!r}")
    out = {"type": kind}
    for field in common + specs[kind].fields:
        default = 0 if field.kind == "coord" else field.default
        out[field.name] = clean_value(field, raw.get(field.name, default))
    return out


def clean_step(raw: Any) -> dict:
    return _clean(STEP_TYPES, COMMON_FIELDS, raw)


def clean_task(raw: Any) -> dict:
    return _clean(TASK_TYPES, (), raw)


def new_step(kind: str, **values) -> dict:
    return clean_step({"type": kind, **values})


def new_task(kind: str, **values) -> dict:
    return clean_task({"type": kind, **values})


REBUILD_FIELDS = (
    Field("enabled", "Tự xây lại trụ bị phá", "bool", False),
    Field("interval", "Kiểm tra mỗi (giây)", "float", 3.0, 0.5, 600),
    Field("patch", "Cỡ vùng so sánh quanh trụ (px)", "int", 36, 10, 200),
    Field("confirm", "Số lần xác nhận liên tiếp", "int", 3, 1, 20),
)


CAMERA_FIELDS = (
    Field("pitch", "Góc dọc", "choice", "down", choices=(
        ("down", "Nhìn từ trên xuống"), ("up", "Nhìn từ trên xuống (camera đảo trục)"), ("none", "Giữ nguyên"))),
    Field("zoom", "Thu nhỏ hết cỡ bằng", "choice", "wheel", choices=(
        ("wheel", "Lăn chuột"), ("key", "Phím O"), ("none", "Không thu nhỏ"))),
    Field("zoom_in", "Sau đó phóng to lại (nấc)", "int", 0, 0, 50),
    Field("load_wait", "Chờ map tải xong tối đa (giây)", "float", 30, 0, 600),
    Field("guard", "Kiểm tra camera trước khi đặt và nâng trụ", "bool", True),
    Field("reset_after", "Căn lại sau mấy lần hụt liên tiếp (0 = tắt)", "int", 2, 0, 50),
    Field("max_resets", "Số lần căn lại tối đa mỗi ván", "int", 3, 0, 50),
)
CAMERA_IMAGES = ("reference", "ui_mask")


def _clean_camera(raw: dict, detect: dict) -> dict:
    out = {f.name: clean_value(f, raw.get(f.name, f.default)) for f in CAMERA_FIELDS}
    image = Field("", "", "image")
    # Bản thử trước lưu ảnh chuẩn ở detect.camera_ref.
    out["reference"] = clean_value(image, raw.get("reference") or detect.get("camera_ref") or "")
    out["ui_mask"] = clean_value(image, raw.get("ui_mask") or "")
    return out


COMPASS_FIELDS = (      # la bàn trên ảnh bản đồ, xem compass.Compass
    Field("u", "Tâm, tính từ trái (0 tới 1)", "float", .5, -5, 6),
    Field("v", "Tâm, tính từ trên (0 tới 1)", "float", .5, -5, 6),
    Field("north", "Hướng Bắc lệch so với phía trên ảnh (độ)", "float", 0, -360, 360,
          hint="Theo chiều kim đồng hồ: 90 = hướng Bắc nằm bên phải ảnh"),
)


def _clean_loadout(raw: dict) -> dict:
    """Bộ trụ mang theo: {phím ô: {name, cost}}, chỉ gồm những ô đã đặt tên."""
    out = {}
    for slot in SLOTS:
        item = raw.get(slot)
        name = str(item.get("name") or "")[:60].strip() if isinstance(item, dict) else ""
        if name:
            out[slot] = {"name": name, "cost": _number(Field("", "Giá trụ", "int", hi=10**9), item.get("cost") or 0, True)}
    return out


def new_macro(name="Macro mới", map_name="", difficulty="", author="") -> dict:
    return clean_macro({"format": FORMAT, "version": FORMAT_VERSION, "meta": {
        "name": name, "map": map_name, "difficulty": difficulty, "author": author}})


def clean_macro(raw: Any) -> dict:
    """Trả về bản macro đã chuẩn hoá; ném MacroError nếu sai."""
    if not isinstance(raw, dict) or raw.get("format") != FORMAT:
        raise MacroError("Đây không phải file macro của TDX Macro")
    version = raw.get("version")
    if not isinstance(version, int) or version < 1:
        raise MacroError("File macro thiếu số phiên bản")
    if version > FORMAT_VERSION:
        raise MacroError("File này được tạo bằng phiên bản mới hơn, hãy cập nhật ứng dụng")

    def section(name):
        value = raw.get(name) or {}
        if not isinstance(value, dict):
            raise MacroError(f"Mục “{name}” không hợp lệ")
        return value

    def items(name, label, cleaner):
        value = raw.get(name) or []
        if not isinstance(value, list) or len(value) > MAX_STEPS:
            raise MacroError(f"Danh sách “{label}” không hợp lệ")
        out = []
        for i, item in enumerate(value, 1):
            try:
                out.append(cleaner(item))
            except MacroError as e:
                raise MacroError(f"{label} #{i}: {e}") from None
        return out

    meta, window = section("meta"), section("window")
    detect, rebuild = section("detect"), section("rebuild")
    deselect = detect.get("deselect")
    return {
        "format": FORMAT, "version": FORMAT_VERSION,
        "meta": {
            **{k: str(meta.get(k) or "")[:100].strip() for k in ("name", "map", "difficulty", "author")},
            "description": str(meta.get("description") or "")[:5000]},
        "window": {
            "width": _number(Field("", "Rộng", "int", lo=800, hi=3840), window.get("width", 1280), True),
            "height": _number(Field("", "Cao", "int", lo=600, hi=2160), window.get("height", 720), True)},
        "detect": {
            "wave_region": clean_region(detect.get("wave_region")),
            "money_region": clean_region(detect.get("money_region")),
            "panel_image": clean_value(Field("", "", "image"), detect.get("panel_image") or ""),
            "deselect": clean_value(Field("", "", "points"), [deselect])[0] if deselect else None},
        "camera": _clean_camera(section("camera"), detect),
        "compass": {f.name: clean_value(f, section("compass").get(f.name, f.default)) for f in COMPASS_FIELDS},
        "loadout": _clean_loadout(section("loadout")),
        "rebuild": {f.name: clean_value(f, rebuild.get(f.name, f.default)) for f in REBUILD_FIELDS},
        "tasks": items("tasks", "Tác vụ", clean_task),
        "intro": items("intro", "Bước vào trận", clean_step),
        "steps": items("steps", "Bước", clean_step),
    }


def loads(text: str | bytes) -> dict:
    try:
        return clean_macro(json.loads(text))
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        raise MacroError("File không phải JSON hợp lệ") from None


def dumps(macro: dict) -> str:
    return json.dumps(macro, ensure_ascii=False, indent=1)


def problems(macro: dict) -> list[str]:
    """Những lỗi khiến macro không thể chạy đúng, kiểm tra trước khi chạy."""
    out, towers = [], set()
    task_names = {t["name"] for t in macro["tasks"]}
    steps = [("Vào trận", i, s) for i, s in enumerate(macro["intro"], 1)]
    steps += [("Bước", i, s) for i, s in enumerate(macro["steps"], 1)]
    for where, i, s in steps:
        if not s["enabled"]:
            continue
        at, kind = f"{where} #{i}", s["type"]
        if kind in ("click_text", "pick_map") and not s["text"]:
            out.append(f"{at}: chưa nhập {'tên map' if kind == 'pick_map' else 'chữ trên nút'}")
        if kind in ("wait_image", "click_image", "pick_mode") and not s["image"]:
            out.append(f"{at}: chưa có ảnh mẫu")
        if kind == "task" and s["name"] not in task_names:
            out.append(f"{at}: không có tác vụ tên “{s['name']}”")
        if kind == "place":
            towers.add(s["tower"])
        elif kind in TOWER_STEPS and s["tower"] not in towers:
            out.append(f"{at}: “{s['tower']}” chưa được đặt ở bước nào trước đó")
    for t in macro["tasks"]:
        if t["type"] == "image" and not t["image"]:
            out.append(f"Tác vụ “{t['name']}”: chưa có ảnh mẫu")
        if t["type"] == "spam" and not t["points"] and not t["keys"]:
            out.append(f"Tác vụ “{t['name']}”: chưa có phím hay điểm click")
    if macro["loadout"] and towers and not macro["camera"]["reference"] and macro["camera"]["pitch"] != "none":
        out.append("Chưa có ảnh bản đồ nên không biết camera đang quay hướng nào. Vào trận rồi bấm “Chụp map” ở tab Bản đồ")
    if not macro["steps"] and not any(t["enabled"] for t in macro["tasks"]):
        out.append("Chỉ có phần “Vào trận”, chưa có thao tác nào trong trận. Hãy ghi lại: đợi thấy chữ “Chơi thôi!” rồi mới "
                   "đặt trụ" if macro["intro"] else "Macro chưa có bước hay tác vụ nào đang bật")
    return out


# ---------------------------------------------------------------- hiển thị & chuyển đổi

def _choice(field_choices, value):
    return dict(field_choices).get(value, value)


def describe(s: dict) -> str:
    """Mô tả ngắn một bước/tác vụ cho bảng timeline."""
    k = s["type"]
    if k == "click":
        extra = "" if s["button"] == "left" else f", nút {_choice(BUTTONS, s['button']).lower()}"
        return f"({s['x']}, {s['y']}){extra}"
    if k == "drag":
        return f"({s['x']}, {s['y']}) → ({s['x2']}, {s['y2']}) trong {s['hold']:g}s"
    if k == "scroll":
        return f"{s['amount']:+d} nấc tại ({s['x']}, {s['y']})"
    if k == "key":
        return s["key"].upper() + (f", giữ {s['hold']:g}s" if s["hold"] > 0.3 else "")
    if k in ("key_down", "key_up"):
        return s["key"].upper()
    if k == "wait":
        return f"{s['seconds']:g}s"
    if k == "wait_wave":
        return f"wave ≥ {s['value']}"
    if k == "wait_money":
        return f"tiền ≥ {s['value']:,}"
    if k in ("wait_image", "click_image", "pick_mode", "image"):
        return ("theo hình trên thẻ" if k == "pick_mode" else "có ảnh mẫu") if s["image"] else "CHƯA CÓ ẢNH"
    cost = f", khi đủ {s['cost']:,}" if s.get("cost") else ""
    if k == "camera":
        return "về góc chuẩn rồi mới chạy tiếp"
    if k == "place":
        return f"{s['tower']}: phím {s['key'].upper()} tại ({s['x']}, {s['y']}){cost}"
    if k == "upgrade":
        how = f"→ cấp {s['level']}" if s["level"] else f"×{s['times']}"
        return f"{s['tower']}: {_choice(PATHS, s['path']).lower()} {how}{cost}"
    if k == "target":
        return f"{s['tower']}: {_choice(STEP_TYPES[k].fields[1].choices, s['mode'])}"
    if k == "ability":
        aim = f", nhắm ({s['x']}, {s['y']})" if s["aim"] else ""
        return f"{s['tower']}: {s['which'].upper()}{aim}"
    if k == "sell":
        return s["tower"]
    if k in ("click_text", "pick_map"):
        return f"“{s['text']}”"
    if k == "task":
        return f"{'Bật' if s['on'] else 'Tắt'} “{s['name']}”"
    if k == "spam":
        parts = [f"{len(s['points'])} điểm"] if s["points"] else []
        return " + ".join(parts + ([f"phím {s['keys'].upper()}"] if s["keys"] else []))
    return ""


def when(s: dict) -> str:
    """Lúc thực hiện bước: theo wave, đồng hồ và tiền trong game, hoặc theo thời gian chờ."""
    parts = []
    if s["wave"]:
        parts.append(f"W{s['wave']}" + (f"  {s['left'] // 60}:{s['left'] % 60:02}" if s["left"] >= 0 else ""))
    if s["cash"]:
        parts.append(f"có {s['cash']:,}")
    return ", ".join(parts) or f"sau {s['delay']:g}s"


def tower_names(steps: list[dict]) -> list[str]:
    return list(dict.fromkeys(s["tower"] for s in steps if s["type"] == "place"))


def kind_of(label: str) -> str:
    """Loại trụ từ tên trong macro: "Minigunner #2" -> "Minigunner"; tên tự đặt thì không suy ra được nên trả về rỗng."""
    m = re.fullmatch(r"(.+) #\d+", label)
    return m[1] if m and not m[1].startswith("Trụ") else ""


def slots(macro: dict) -> dict:
    """Bộ trụ mang theo: {phím ô: {name, cost}}. Ô chưa khai báo thì lấy theo các bước đặt trụ đã có."""
    out = dict(macro["loadout"])
    for s in macro["steps"]:
        if s["type"] == "place" and s["key"] in SLOTS and s["key"] not in out:
            out[s["key"]] = {"name": kind_of(s["tower"]), "cost": s["cost"]}
    return out


def knows_match(macro: dict) -> bool:
    """Macro có bộ trụ hoặc giờ theo wave thì tự nhìn màn hình để theo trận. Còn lại chỉ là chuỗi phím và chuột."""
    return bool(macro["loadout"]) or any(s["wave"] for s in macro["steps"])


def to_image_clicks(steps: list[dict], rows) -> tuple[list[dict], int]:
    """Đổi click theo toạ độ (có ảnh chụp lúc ghi) thành click theo hình ảnh."""
    out, found, rows = [], 0, set(rows)
    for i, s in enumerate(steps):
        if i in rows and s["type"] == "click" and s["button"] == "left" and s["image"]:
            s = new_step("click_image", image=s["image"], delay=s["delay"], note=s["note"], enabled=s["enabled"])
            found += 1
        out.append(s)
    return out, found


def smart_convert(steps: list[dict], up_keys=("e", "r"), radius=25) -> tuple[list[dict], int]:
    """Đổi thao tác thô đã ghi thành bước có nghĩa, giữ nguyên nhịp thời gian.

    "phím 1-6 rồi click" -> Đặt trụ;  "click vào trụ rồi E/R" -> Nâng cấp trụ.
    Trả về (danh sách mới, số trụ + nâng cấp nhận ra).
    """
    out, found, i = [], 0, 0
    towers = [(s["tower"], s["x"], s["y"]) for s in steps if s["type"] == "place"]
    used = {t[0] for t in towers}
    paths = {up_keys[0]: "top", up_keys[1]: "bottom"}

    def is_click(s):
        return s["type"] == "click" and s["button"] == "left" and s["enabled"]

    while i < len(steps):
        s = steps[i]
        nxt = steps[i + 1] if i + 1 < len(steps) else None
        if s["type"] == "key" and s["enabled"] and s["key"] in "123456" and nxt and is_click(nxt):
            n = len(used) + 1
            while f"Trụ {n}" in used:
                n += 1
            name = f"Trụ {n}"
            used.add(name)
            towers.append((name, nxt["x"], nxt["y"]))
            out.append(new_step("place", tower=name, key=s["key"], x=nxt["x"], y=nxt["y"],
                                delay=s["delay"] + nxt["delay"], note=s["note"]))
            found, i = found + 1, i + 2
            continue
        if is_click(s):
            near = min(towers, key=lambda t: math.hypot(t[1] - s["x"], t[2] - s["y"]), default=None)
            if near and math.hypot(near[1] - s["x"], near[2] - s["y"]) <= radius:
                j, carry = i + 1, s["delay"]
                while (j < len(steps) and steps[j]["type"] == "key" and steps[j]["enabled"]
                       and steps[j]["key"] in paths):
                    out.append(new_step("upgrade", tower=near[0], path=paths[steps[j]["key"]],
                                        delay=carry + steps[j]["delay"]))
                    found, carry, j = found + 1, 0, j + 1
                if j > i + 1:
                    i = j
                    continue
        out.append(s)
        i += 1
    return out, found
