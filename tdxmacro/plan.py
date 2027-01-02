"""Soạn trận đấu trên bản đồ: thêm trụ, thêm cấp, đổi thứ tự, đổi bộ trụ.

Mỗi chấm trên bản đồ chính là một bước “Đặt trụ” của macro, không có bản sao nào khác. Vì vậy trận ghi bằng F9 cũng hiện
trên bản đồ, và kéo một chấm đi chỗ khác là sửa luôn macro. Các hàm ở đây sửa thẳng vào macro được đưa vào.
"""
from __future__ import annotations

import math

from . import model, vision
from .camera import between_pictures
from .compass import REF, Compass, project


def new_label(steps, name) -> str:
    """Tên còn trống cho một trụ nữa cùng loại: Scout #1, Scout #2..."""
    used, n = set(model.tower_names(steps)), 1
    while f"{name} #{n}" in used:
        n += 1
    return f"{name} #{n}"


def unnamed(slot) -> str:
    """Tên tạm của trụ ở một ô khi người dùng chưa cho biết là trụ gì."""
    return f"Trụ ô {slot}"


def add_tower(macro, slot, x, y) -> int:
    """Thêm một chỗ đặt trụ vào cuối hàng đợi. Trả về vị trí của bước vừa thêm."""
    steps, info = macro["steps"], model.slots(macro).get(slot) or {"name": "", "cost": 0}
    if not model.tower_names(steps):        # bắt đầu một kế hoạch mới
        macro["rebuild"]["enabled"] = True
    if macro["camera"]["reference"] and not any(s["type"] == "camera" for s in macro["intro"] + steps):
        steps.insert(0, model.new_step("camera"))       # các điểm chỉ có nghĩa khi camera khớp với ảnh bản đồ
    name = info["name"] or unnamed(slot)
    macro["loadout"][slot] = {"name": name, "cost": info["cost"]}
    steps.append(model.new_step("place", tower=new_label(steps, name), key=slot, x=x, y=y, cost=info["cost"]))
    return len(steps) - 1


def planned_level(steps, label, path) -> int:
    """Cấp của một nhánh sau khi làm hết các bước."""
    level = 0
    for s in steps:
        if s["type"] == "upgrade" and s["tower"] == label and s["path"] == path and s["enabled"]:
            level = max(level, s["level"]) if s["level"] else min(5, level + s["times"])
    return level


def add_upgrade(macro, label, path) -> int | None:
    """Nâng thêm một cấp ở cuối hàng đợi. None nếu nhánh đó đã hết cấp."""
    level = planned_level(macro["steps"], label, path) + 1
    if level > 5:
        return None
    macro["steps"].append(model.new_step("upgrade", tower=label, path=path, level=level))
    return len(macro["steps"]) - 1


def remove(steps, index):
    """Bỏ một bước. Bỏ bước đặt trụ thì bỏ luôn mọi bước làm với trụ đó."""
    gone = steps[index]
    if gone["type"] == "place":
        steps[:] = [s for s in steps if s.get("tower") != gone["tower"]]
    else:
        del steps[index]


def shift(steps, index, by) -> int:
    """Dời một bước lên (-1) hoặc xuống (1) một chỗ, trả về chỗ mới. Giờ làm thì ở nguyên: bước đổi chỗ nhận giờ của chỗ mới.

    Trụ luôn đứng trước các bước nâng cấp của nó: dời trụ xuống thì kéo theo những bước nâng cấp đứng ngay sau.
    """
    def same(i):
        return steps[i].get("tower") and steps[i].get("tower") == steps[index].get("tower")
    first = last = index
    if by > 0:
        while last + 1 < len(steps) and steps[index]["type"] == "place" and same(last + 1):
            last += 1
        if last + 1 == len(steps):
            return index
        order = [last + 1, *range(first, last + 1)]
    else:
        if not index or steps[index - 1]["type"] == "place" and same(index - 1):
            return index
        first, order = index - 1, [index, index - 1]
    times = [(s["wave"], s["left"]) for s in steps[first:first + len(order)]]
    steps[first:first + len(order)] = [{**steps[i], "wave": wave, "left": left} for i, (wave, left) in zip(order, times)]
    return index + by


def arrange(steps, after=None) -> list[dict]:
    """Xếp lại theo đúng giờ trong trận.

    Bước không ghi wave thì đi liền sau bước after[i] (None = từ đầu trận), mặc định là bước đứng ngay trước nó.
    """
    born, keys = {}, []
    for i, s in enumerate(steps):
        before = after[i] if after else i - 1 if i else None
        now = (0, 0.0) if before is None else keys[before]
        if s["wave"]:
            now = s["wave"], -s["left"] if s["left"] >= 0 else -math.inf
        if s["type"] == "place":
            born.setdefault(s["tower"], now)
        keys.append(max(now, born.get(s.get("tower"), now)))    # chưa có trụ thì chưa nâng cấp được
    return [steps[i] for i in sorted(range(len(steps)), key=keys.__getitem__)]


def set_slot(macro, slot, name, cost):
    """Khai báo ô trụ. Đổi sang trụ khác thì đổi tên các trụ đã chấm bằng ô đó."""
    macro["loadout"][slot] = {"name": name, "cost": cost}
    if not name:
        del macro["loadout"][slot]
        return
    steps, renamed = macro["steps"], {}
    for s in steps:
        if s["type"] == "place" and s["key"] == slot:
            s["cost"] = cost
            if model.kind_of(s["tower"]) != name and s["tower"] not in renamed:
                renamed[s["tower"]] = new_label([*steps, *({"type": "place", "tower": t} for t in renamed.values())], name)
    for s in steps:
        if s.get("tower") in renamed:
            s["tower"] = renamed[s["tower"]]


def set_prices(macro, prices):
    """Giá đọc được dưới 6 ô trụ lúc chụp map. Giá đã khai báo thì giữ nguyên."""
    slots = model.slots(macro)
    for slot, price in zip(model.SLOTS, prices):
        info = slots.get(slot) or {"name": "", "cost": 0}
        if price and not info["cost"]:
            macro["loadout"][slot] = {"name": info["name"] or unnamed(slot), "cost": price}
            for s in macro["steps"]:
                if s["type"] == "place" and s["key"] == slot:
                    s["cost"] = price


def has_points(macro) -> bool:
    return any(s["type"] == "place" for s in macro["steps"])


def rebase(macro, matrix):
    """Dời mọi điểm và la bàn theo ma trận 3x3: dùng khi đổi sang ảnh bản đồ chụp ở góc khác, hoặc khi các điểm bị lệch."""
    for s in macro["steps"]:
        if s["type"] == "place" or s["type"] == "ability" and s["aim"]:
            s["x"], s["y"] = map(round, project(matrix, s["x"], s["y"]))
    w, h = REF
    old = Compass(**macro["compass"])
    tip = old.point(0, .05)         # một điểm ở hướng Bắc, để biết hướng Bắc xoay đi bao nhiêu
    (x, y), (tip_x, tip_y) = (project(matrix, u * w, v * h) for u, v in ((old.u, old.v), tip))
    new = Compass(x / w, y / h)
    macro["compass"] = {"u": new.u, "v": new.v, "north": new.polar(tip_x / w, tip_y / h)[0]}


def change_picture(macro, profile) -> bool:
    """Thay ảnh bản đồ. Các điểm và la bàn dời theo sang ảnh mới; False nếu không nhận ra hai ảnh là cùng một chỗ."""
    old, new = macro["camera"], {**macro["camera"], **profile}
    macro["camera"] = new
    if old["reference"] == new["reference"]:
        return True
    pictures = [vision.decode_image(c[k]) for c in (old, new) for k in model.CAMERA_IMAGES]
    matrix = None if pictures[0] is None or pictures[2] is None else between_pictures(*pictures)
    if matrix is not None:
        rebase(macro, matrix)
    return matrix is not None


def way_in(map_name, difficulty) -> list[dict]:
    """Đường từ sảnh vào trận khi chơi một mình, không cần ghi: PLAY, Solo, Survival, độ khó, bỏ phiếu map, READY."""
    def press(text):
        return model.new_step("click_text", text=text, timeout=120, verify=True)
    return [press("PLAY"), press("Solo"), press("Survival"), press(difficulty), model.new_step("pick_map", text=map_name),
            press("READY")]
