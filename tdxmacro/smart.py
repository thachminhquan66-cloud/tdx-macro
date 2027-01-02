"""Thao tác có nhìn màn hình, giống cách người chơi làm: đặt xong phải thấy số trụ tăng, mở đúng bảng của trụ,
nâng tới khi bảng hiện đủ cấp, thiếu tiền thì chờ, hụt thì biết vì sao mà sửa.

Player dùng phần này khi đọc được HUD của TDX. Không đọc được thì quay về cách so tiền và so điểm ảnh.
"""
from __future__ import annotations

import math
import re

from . import hud, model, vision
from .learn import BUTTONS, SIDES, alike, bare, vote_prompt

# Chỗ vừa bị báo "Invalid placement" thì nhích dần ra xung quanh, như người chơi vẫn làm.
NUDGES = ((4, 0), (-4, 0), (0, 4), (0, -4), (6, 6), (-6, 6), (6, -6), (-6, -6), (10, 0), (-10, 0), (0, 10), (0, -10))
# Chệch nhẹ khi click vào trụ mà không mở được bảng của nó.
AIMS = ((0, 0), (0, -7), (7, 0), (-7, 0), (0, 7), (0, -14))
PROBE = 6.0         # đọc nhầm giá thì có thể chờ tiền mãi, nên cứ từng này giây lại bấm thử một lần
PICKS = {"pick_map": "map", "pick_mode": "vote"}        # bước -> giai đoạn làm được bước đó (hud.Scene.kind)
PRESSES = ("click_text", "click_image", *PICKS)
REROLLS = 20        # số lần bấm CHANGE MAPS tối đa để tìm map


class MatchOver(Exception):
    """Trận đã kết thúc; scene cho biết thắng hay thua và các nút đang hiện."""

    def __init__(self, scene):
        super().__init__(scene.kind)
        self.scene = scene


class Smart:
    """Phần của Player làm việc dựa trên HUD."""

    def _forget_match(self):
        self.track = hud.Tracker()
        self.view, self.img = hud.Hud(), None
        self._shown = self._scene_at = -math.inf
        self._have: int | None = None       # số trụ trên màn hình
        self._fewer = 0                     # số lần nhìn liên tiếp thấy ít trụ hơn
        self._lost = 0                      # số trụ đã mất mà chưa biết là trụ nào
        self._open = None                   # trụ của bảng đang mở
        self._labels: dict[str, int] = {}   # phím ô trụ -> giá ghi dưới ô
        self._warned: set[str] = set()

    # ---------------------------------------------------------------- nhìn
    def _see(self, panel=False) -> hud.Hud:
        """Nhìn màn hình một lần. Ném MatchOver nếu bảng kết quả trận đã hiện."""
        img, now = self._frame(), self.clock.now()
        view = self.eyes.read(img, panel)
        self.track.feed(now, view)
        if view.visible:
            self._shown = now
        elif self.track.wave and now - self._shown > 1.5 and now - self._scene_at > 1.5:
            self._scene_at = now
            scene = hud.read_scene(img)
            if scene.ended:
                raise MatchOver(scene)
        if view.towers is not None:
            if self._have is None or view.towers > self._have:
                self._have, self._fewer = view.towers, 0
            elif view.towers < self._have:
                self._fewer += 1
                if self._fewer >= 2:
                    self._lost += self._have - view.towers
                    self._have, self._fewer = view.towers, 0
            else:
                self._fewer = 0
        self.img, self.view = img, view
        self._notify("view", (self.track.wave, self.track.left(now), view))
        return view

    def _hud(self) -> bool:
        """Có đang đọc được HUD của TDX không."""
        return self._see().towers is not None or self._see().towers is not None

    def _until(self, check, timeout, panel=True, every=.1):
        """Nhìn tới khi check(view) cho kết quả, None nếu hết giờ."""
        end = self.clock.now() + timeout
        while True:
            value = check(self._see(panel))
            if value:
                return value
            if self.clock.now() >= end:
                return None
            self._sleep(every)

    def _wait_due(self, step):
        """Chờ tới đúng lúc trong trận để làm bước này: đúng wave, đúng giờ, rồi đủ tiền. Trễ rồi thì làm ngay."""
        def check():
            wave = self._look_wave() or 0
            if wave != step["wave"]:
                return True if wave > step["wave"] else None
            left = self.track.left(self.clock.now())
            return True if step["left"] < 0 or left is not None and left <= step["left"] else None
        if step["wave"]:
            self._wait_until(check, 0, "continue", f"wave {step['wave']}", every=.2)
        while not self._wait_cash(step["cash"], 5):
            self._see()

    def _wait_cash(self, need, limit) -> bool:
        """Chờ đủ tiền, tối đa `limit` giây; False nếu hết giờ mà vẫn thiếu. Không đọc được tiền thì coi như đủ."""
        start, blind = self.clock.now(), 0
        while need and self.clock.now() - start < limit:
            cash = self._money()
            blind = blind + 1 if cash is None else 0
            if blind >= 8 or cash is not None and cash >= need:
                return True
            self._sleep(.25, tick=True)
        return not need

    # ---------------------------------------------------------------- bảng trụ
    def _close_panel(self):
        """Đóng bảng trụ, bỏ trụ đang cầm trên tay."""
        self._open = None
        if self.view.panel or self.view.selected:
            self._press(self.settings["key_cancel"])
            self._until(lambda v: not v.panel and not v.selected, 1)

    def _steady_panel(self, timeout):
        """Bảng trụ sau khi đã trượt vào hẳn: hai lần nhìn liên tiếp phải giống nhau."""
        last = []

        def check(view):
            panel, before = view.panel, last[-1] if last else None
            last.append(panel)
            return panel if panel and before and (before.name, before.levels()) == (panel.name, panel.levels()) else None
        return self._until(check, timeout)

    def _is_it(self, panel, tower) -> bool:
        """Bảng đang mở có đúng là của trụ này không."""
        name = tower["name"] or model.kind_of(tower["step"]["tower"])
        return not name or not panel.name or alike(panel.name, name) >= .55

    def _open_panel(self, tower, aims=AIMS):
        """Mở bảng của trụ, trả về bảng đã đọc xong, None nếu click không trúng trụ."""
        view = self._see(panel=True)
        if view.panel and self._open is tower and self._is_it(view.panel, tower):
            return view.panel
        doubt = None
        for dx, dy in aims:
            spot = self._reach(tower)
            if spot is None:
                return None
            if self.view.panel or self.view.selected:
                self._close_panel()
            self._click(spot[0] + dx, spot[1] + dy)
            panel = self._steady_panel(max(.8, 2 * self.latency))
            if not panel or not self._is_it(panel, tower):
                continue
            levels = panel.levels()
            if all(0 <= a - b <= 1 for a, b in zip(levels, tower["levels"])) or not any(tower["levels"]):
                self._open = tower
                return panel
            # Đúng loại nhưng sai cấp: có thể là trụ cùng loại đứng sát bên. Thử chệch đi xem có trụ đúng hơn không.
            if doubt is not None and doubt == levels:
                self._open, tower["levels"] = tower, list(levels)
                return panel
            doubt = levels
        return None

    def _reach(self, tower):
        """Chỗ của trụ trên màn hình, đi lại gần nếu nó đang nằm ngoài khung hình. None nếu không tới được."""
        spot = self._spot(tower)
        if self.camera.pose is not None and not self.camera.visible(*spot):
            self._close_panel()
            if not self.camera.bring(lambda: self._spot(tower)):
                self.log(f"{tower['step']['tower']} nằm ngoài khung hình và không đi tới gần được.")
                return None
            spot = self._spot(tower)
        return spot

    # ---------------------------------------------------------------- đặt trụ
    def _slot(self, step) -> tuple[str, int]:
        """(phím ô trụ, giá đặt). Người chạy có thể mang cùng bộ trụ nhưng xếp khác thứ tự: nhận lại theo giá dưới ô."""
        if not self._labels and self.view.towers is not None and self.img is not None:
            self._labels = {str(i): price for i, price in enumerate(self.eyes.prices(self.img), 1) if price}
        key, cost = step["key"], step["cost"]
        label = self._labels.get(key)
        if cost and label and label != cost:
            same = [k for k, price in self._labels.items() if price == cost]
            if len(same) == 1:
                if key not in self._warned:
                    self._warned.add(key)
                    self.log(f"Ô {key} đang có giá {label:,} nhưng lúc ghi là {cost:,}: dùng ô {same[0]} thay thế.")
                key, label = same[0], cost
        # Lấy giá nhỏ hơn, phòng khi một bên đọc nhầm.
        return key, min(filter(None, (cost, label)), default=0)

    def _place_seen(self, tower, retries) -> bool:
        s, tries, shift = tower["step"], 0, (0, 0)
        counted = s["retries"] >= 0     # người soạn đã định số lần thử: mỗi cú nhích cũng tính là một lần
        nudges = list(NUDGES[:retries] if counted else NUDGES)
        while tries <= retries:
            spot = self._reach(tower)
            if spot is None:
                return False
            key, price = self._slot(s)
            slot = int(key) if key in "123456" else 0
            enough = self._wait_cash(price, PROBE)
            self._see(panel=True)       # bảng trụ đang mở có thể che mất chỗ đặt
            self._close_panel()
            if tower["empty"] is None:
                tower["empty"] = self._patch(tower)
            before, have = self.eyes.messages(self.img), self._see().towers
            self._press(key)
            self._until(lambda v: v.selected == slot, .6, panel=False, every=.05)
            for _ in range(s["rotate"]):
                self._press("r")
                self._sleep(.05)
            self._click(spot[0] + shift[0], spot[1] + shift[1])
            result = self._placed_result(have, before)
            if result == "ok":
                self._settle_in(tower)
                return True
            if result == "cash" or not result and not enough:   # chưa đủ tiền thì chưa tính là hụt
                self._sleep(1, tick=True)
            elif result == "invalid" and shift == (0, 0) and self._already(tower):
                self.log(f"{s['tower']}: đã có sẵn ở đó.")
                return True
            else:
                nudge = result == "invalid" and bool(nudges)
                if nudge:
                    shift = nudges.pop(0)
                tries += counted or not nudge
                if tries <= retries:
                    if not nudge:
                        self.log(f"{s['tower']}: chưa thấy trụ, đặt lại lần {tries}.")
                    if s["retry_delay"]:
                        self._close_panel()     # đừng cầm trụ trên tay lúc tác vụ nền click
                        self._sleep(s["retry_delay"], tick=True)
        self._close_panel()
        return False

    def _placed_result(self, have, before) -> str:
        """Kết quả cú đặt vừa rồi: ok, invalid, cash, limit hoặc "" nếu không có phản hồi."""
        start = self.clock.now()

        def check(view):
            if have is not None and view.towers is not None and view.towers > have:
                self._responded(start)
                return "ok"
            fresh = self.eyes.messages(self.img) - before if self.clock.now() - start > .15 else ()
            return next((m for m in ("cash", "invalid", "limit") if m in fresh), None)
        # Thông báo của cú trước còn nằm đó thì không biết cú này có bị báo lại không: cứ coi là chỗ này không đặt được.
        return self._until(check, self._patience) or ("invalid" if "invalid" in self.eyes.messages(self.img) else "")

    def _settle_in(self, tower):
        """Trụ vừa đặt xong: game tự mở bảng của nó, nhân đó biết tên và giá thật."""
        tower.update(alive=True, levels=[0, 0], placed=None)
        self._misses = 0
        panel = self._steady_panel(.8)
        if not panel or panel.levels() != (0, 0):
            return
        self._open = tower
        tower["name"], tower["price"] = panel.name, panel.spent or tower["price"]
        kind, key = model.kind_of(tower["step"]["tower"]), self._slot(tower["step"])[0]
        if kind and panel.name and alike(panel.name, kind) < .5 and "name" + key not in self._warned:
            self._warned.add("name" + key)
            self.log(f"CẢNH BÁO: ô {key} đang là {panel.name.title()}, lúc ghi là {kind}. "
                     "Hãy xếp lại bộ trụ mang theo cho giống lúc ghi.")

    def _already(self, tower) -> bool:
        """Chỗ này không đặt được vì trụ đó đã đứng sẵn ở đây."""
        spot = self._spot(tower)
        if any(t is not tower and t["alive"] and math.dist(self._spot(t), spot) < 30 for t in self.towers.values()):
            return False    # có trụ khác ngay cạnh, click vào không biết là trụ nào
        self._close_panel()
        panel = self._open_panel(tower, AIMS[:1])
        if panel:
            tower.update(alive=True, levels=list(panel.levels()), name=panel.name)
        return panel is not None

    # ---------------------------------------------------------------- nâng cấp, ngắm, kỹ năng, bán
    def _upgrade_seen(self, tower, item, retries) -> bool:
        side, tries, name = item["path"], 0, tower["step"]["tower"]
        i = SIDES.index(side)
        want = item["level"]
        while tries <= retries:
            panel = self._open_panel(tower)
            path = panel.paths.get(side) if panel else None
            if path is None:
                tries += 1
                if panel is None:
                    self.log(f"{name}: chưa mở được bảng nâng cấp.")
                continue
            tower["levels"] = list(panel.levels())
            want = want or min(5, path.level + 1)
            if path.locked or path.maxed or path.level >= want:
                if path.locked and not path.maxed:
                    self.log(f"{name}: {dict(model.PATHS)[side].lower()} đã khoá, không nâng thêm được.")
                self._misses = 0
                tower["upgrades"].append(item)
                return True
            enough = self._wait_cash(min(filter(None, (path.price, item["cost"])), default=0), PROBE)
            before = self.eyes.messages(self.img)
            if not self._open_panel(tower):     # lúc chờ tiền, tác vụ nền có thể đã click ra chỗ khác
                tries += 1
                continue
            self._press(self.settings["key_upgrade_" + side])
            start = self.clock.now()

            def check(view, old=path.level):
                now = view.panel.paths.get(side) if view.panel else None
                if now and now.level > old:
                    return "ok"
                fresh = self.eyes.messages(self.img) - before if self.clock.now() - start > .15 else ()
                return next((m for m in ("cash", "max", "locked") if m in fresh), None)
            result = self._until(check, self._patience)
            if result == "ok":
                self._responded(start)
                tower["levels"][i] = path.level + 1
                item["cost"] = 0        # giá ghi sẵn chỉ đúng cho cấp đầu tiên
            elif result == "cash" or not result and not enough:
                self._sleep(1, tick=True)
            elif result:
                want = path.level       # game báo hết cấp: không còn gì để nâng
            else:
                tries += 1
                if tries <= retries:
                    self.log(f"{name}: chưa nâng được, thử lại lần {tries}.")
        return False

    def _target_seen(self, tower, mode) -> bool:
        for _ in range(2 * len(model.MODES)):
            panel = self._open_panel(tower)
            if panel is None:
                return False
            if panel.target == mode:
                return True
            self._press(self.settings["key_target"])
            self._until(lambda v, old=panel.target: v.panel and v.panel.target != old, .8)
        return False

    def _ability_seen(self, tower, step) -> bool:
        key = self.settings["key_ability"] if step["which"] == "g" else step["which"]
        for _ in range(3):
            panel = self._open_panel(tower)
            if panel is None:
                return False
            wait = self.eyes.icons(self.img, panel).get(step["which"])
            if wait:        # lần trước dùng trễ hơn lúc ghi nên chưa hồi xong
                if wait > 20:
                    self.log(f"{step['tower']}: kỹ năng còn hồi {wait} giây, bỏ qua lần này.")
                    return True
                self._sleep(wait, tick=True)
                continue
            self._press(key)
            if step["aim"]:
                self._sleep(.25)
                x, y = self.camera.nearest(step["x"], step["y"])
                if panel.covers(x, y):      # bảng trụ đang che mất: lấy chỗ gần nhất còn bấm được
                    x = panel.rect[0] + panel.rect[2] + 12
                self._click(x, y)
            used = self._until(lambda v: v.panel and self.eyes.icons(self.img, v.panel).get(step["which"]), 1.2)
            if used or not self.view.panel:
                return True
        return True

    def _sell_seen(self, tower) -> bool:
        for _ in range(3):
            if self._open_panel(tower) is None:
                return False
            have = self.view.towers
            self._press(self.settings["key_sell"])
            if self._until(lambda v: have is None and not v.panel or v.towers is not None and v.towers < (have or 0),
                           self._patience):
                self._have, self._fewer = self.view.towers, 0
                self._open = None
                return True
        return False

    def _do_target(self, s):
        tower = self._get_tower(s["tower"])
        if tower["alive"] and not (self._hud() and self._target_seen(tower, s["mode"])):
            self.log(f"{s['tower']}: chưa đổi được chế độ ngắm.")

    def _do_skip(self, s):
        end = self.clock.now() + s["timeout"]
        while not s["wave"] or (self._look_wave() or 0) <= s["wave"]:   # wave đã tự qua thì thôi
            spot = self._see().skip
            if spot:
                self._click(*spot)
                if self._until(lambda v: not v.skip, 1.5, panel=False):
                    return
            elif self.clock.now() >= end:
                return
            self._sleep(.25, tick=True)

    # ---------------------------------------------------------------- từ sảnh vào trận
    def _in_match(self) -> bool:
        self._see()
        return hud.match_open(self.view, self.track.wave, self.img)

    def _read(self) -> tuple[list, hud.Scene]:
        """Mọi dòng chữ trên màn hình, và giai đoạn suy ra từ đó."""
        img = self._frame()
        lines = vision.read_lines(img)
        return lines, hud.scene_of(lines, img.shape[1])

    def _entered(self):
        """Trận vừa mở: số trụ thấy trước đó là số giả lúc game đang tải."""
        self._have, self._fewer, self._lost = self.view.towers, 0, 0

    def _join(self):
        """Đi từ chỗ đang đứng (sảnh, màn chọn map hay độ khó) tới lúc đặt trụ được. Đang trong trận rồi thì thôi."""
        for _ in range(4):
            if self._in_match():
                return
            self._sleep(.4)
        intro = self.macro["intro"]
        lines, scene = self._read()
        if scene.ended:
            self._leave_match(scene)
            lines, scene = self._read()
        # Nút của bước nào đang hiện thì làm tiếp từ bước đó, không thấy gì thì làm từ đầu.
        i = next((i for i, s in enumerate(intro) if self._offers(s, lines, scene)), len(intro) if self.view.visible else 0)
        self.log("Đang vào trận." if i < len(intro) else "Đang chờ trận bắt đầu.")
        tries = 0
        while not self._press_through(i) or self._entered():
            end = self.clock.now() + 20
            while self.clock.now() < end:
                if self._in_match():
                    self._entered()
                    return
                self._sleep(.4, tick=True)
            tries += any(s["enabled"] for s in intro)
            if tries == 15:
                self._give_up("stop", "trận bắt đầu. Hãy ghi lại phần “Vào trận” từ lúc còn ở sảnh")
            # Bấm hết rồi mà trận chưa mở: nút nào vẫn nằm đó và chưa nhận thì bấm lại từ nút đó.
            lines, scene = self._read()
            i = next((i for i, s in enumerate(intro) if s["type"] == "click_text" and s["verify"] and self._offers(
                s, lines, scene) and _votes(lines, _text_spot(lines, s))[:1] in ("", "0")), len(intro))

    def _press_through(self, i) -> bool:
        """Làm phần “Vào trận” từ bước i. True nếu trận đã mở."""
        intro = self.macro["intro"]
        while i < len(intro):
            step = intro[i]
            if step["enabled"]:
                if self._in_match():
                    return True
                self._notify("step", ("intro", i))
                self._sleep(step["delay"] / self.opt.speed + self.opt.extra_delay, tick=True)
                if step["type"] not in PRESSES:
                    getattr(self, "_do_" + step["type"])(step)
                elif (i := self._next_button(intro, i)) is None:
                    return True
            i += 1
        return False

    def _find_button(self, step, lines, scene) -> tuple[int, int] | None:
        """Chỗ cần bấm của bước này, None nếu chưa thấy trên màn hình."""
        kind = step["type"]
        if kind in PICKS and scene.kind != PICKS[kind]:
            return None
        if kind == "pick_mode":     # thẻ được chọn to và sáng hơn, thẻ đã thắng có thêm huy chương: không cần giống hệt
            w, h = self.game.ref
            return self._look(step["image"], (w * 32 // 100, h * 7 // 100, w * 36 // 100, h * 65 // 100), .65)
        return self._find_image(step) if kind == "click_image" else _text_spot(lines, step)

    def _offers(self, step, lines, scene) -> bool:
        """Màn hình lúc này có phải chỗ để làm bước này không."""
        if not step["enabled"] or step["type"] not in PRESSES:
            return False
        return scene.kind == PICKS[step["type"]] if step["type"] in PICKS else self._find_button(step, lines, scene) is not None

    def _next_button(self, steps, i) -> int | None:
        """Chờ rồi bấm nút của bước i, hoặc của bước sau nó nếu màn hình đã đi tới đó rồi, như người chơi.

        Trả về thứ tự của bước vừa làm, None nếu đã vào trận.
        """
        start, last, rolls = self.clock.now(), None, 0
        while not self._in_match():
            step, now = steps[i], self.clock.now()
            lines, scene = self._read()
            spot, here = self._find_button(step, lines, scene), scene.kind == PICKS.get(step["type"])
            if spot and last and math.dist(spot, last) <= 6:    # menu đang trượt vào mà bấm ngay thì hay trượt
                self._push(step, spot, lines)
                return i
            last, waited = spot, now - start
            if spot is None and here and waited > 4:            # đã nhìn kỹ mà không có
                if step["type"] == "pick_mode":
                    if "begin" in scene.buttons and (step["x"] or step["y"]):
                        self.log("Không nhận ra hình thẻ độ khó, bấm vào đúng chỗ lúc ghi.")
                        x, y = scene.buttons["begin"]
                        self._push(step, (x + step["x"], y + step["y"]), lines)
                        return i
                elif change := _change_maps(lines):
                    if rolls == REROLLS:
                        self._give_up("stop", f"map “{step['text']}”: đã đổi {rolls} lượt mà vẫn không có")
                    rolls, start = rolls + 1, now
                    self.log(f"Lượt này không có map “{step['text']}”, bấm CHANGE MAPS.")
                    self._click(*change)
            elif spot is None and not here and waited > 2.5:    # chờ thêm chút, lỡ nút của bước này sắp hiện ra
                later = next((j for j in range(i + 1, len(steps)) if self._offers(steps[j], lines, scene)), None)
                if later is not None:
                    i, start = later, now
                    self._notify("step", ("intro", i))
                    continue
            if step["timeout"] and waited > step["timeout"]:
                self._give_up(step["on_timeout"], model.STEP_TYPES[step["type"]].label.lower() + " " + model.describe(step))
                return i
            self._sleep(.3, tick=True)
        return None

    def _do_pick_map(self, s):
        self._next_button([s], 0)

    _do_pick_mode = _do_pick_map

    def _do_click_text(self, s):
        seen = []

        def steady():
            spot = _text_spot(self._read()[0], s)
            still = spot and seen and seen[-1] and math.dist(spot, seen[-1]) <= 6
            seen.append(spot)
            return spot if still else None
        spot = self._wait_until(steady, s["timeout"], s["on_timeout"], f"nút “{s['text']}”")
        if spot:
            self._push(s, spot, self._read()[0])

    def _push(self, step, spot, lines):
        """Bấm nút rồi xem nó đã nhận chưa: biến mất, tăng số phiếu, hoặc thẻ được chọn đổi hình. Chưa thì bấm lại."""
        kind, still = step["type"], None
        if kind == "pick_mode":
            self.game.move(self.game.ref[0] // 2, 5)    # chuột nằm trên thẻ cũng làm thẻ đổi hình
            self._sleep(.25)
            before = vision.patch(self._frame(), *spot, 80)

            def still():
                return spot if vision.difference(vision.patch(self._frame(), *spot, 80), before) < 15 else None
        elif kind == "pick_map" and step["walk"]:
            if self._vote_on_foot(step):
                return
            self.log("Không đi tới bảng map được, click thẳng vào bảng.")
        if kind in ("pick_map", "click_text"):
            board = kind == "pick_map"
            count = _votes(lines, spot, board)
            if len(count) == 3 and count[0] == count[2] != "0":
                return      # READY [1/1]: đã bấm sẵn rồi, bấm nữa là rút phiếu
            if count or not board and step["verify"] and step["text"] not in BUTTONS:
                def still():
                    now = self._read()[0]
                    here = _text_spot(now, step)
                    if here and not board and math.dist(here, spot) > 60:
                        return None     # cùng chữ nhưng ở chỗ khác, ví dụ "Easy" trên dòng báo đang chờ server
                    return here if here and _votes(now, here, board) == count else None
        elif kind == "click_image" and step["verify"]:
            def still():
                return self._find_image(step)
        self._click_button(spot, still, 4)

    def _vote_on_foot(self, step) -> bool:
        """Đi bộ tới trước bảng map, thấy lời nhắc "[E] Vote" của đúng map thì giữ E tới khi game nhận."""
        middle, off, speed, before = self.game.ref[0] / 2, 0.0, 200.0, None
        for _ in range(24):
            lines, scene = self._read()
            if scene.kind != "map":
                return False
            near = vote_prompt(lines)
            close = alike(near, step["text"])
            # Chữ trên lời nhắc rất nhỏ nên hay bị đọc sai: giống map cần tìm hơn hẳn mọi bảng khác thì vẫn là nó.
            others = [alike(near, text) for _, text, _ in lines
                      if alike(text, step["text"]) < .75 and text.strip().upper() != near]
            if close >= .75 or close >= .5 and close > max(others, default=0) + .1:
                self._ready()
                self._key("e", True)
                end = self.clock.now() + 2.5
                while self.clock.now() < end:
                    self._sleep(.25)
                    if not vote_prompt(self._read()[0]):    # lời nhắc tắt đi là đã nhận
                        break
                self._key("e", False)
                self._sleep(.5)
                return True
            board = _text_spot(lines, step)
            if board:
                off = board[0] - middle
                if before and abs(before[0] - off) > 15:    # vừa đi vừa đo nên không cần biết nhân vật chạy nhanh hay chậm
                    speed = min(max(abs(before[0] - off) / before[1], 60), 1500)
            sideways = abs(off) > 60
            hold = min(max(abs(off) / speed, .08), .8) if sideways else .3
            before = (off, hold) if sideways and board else None
            self._press(("a" if off < 0 else "d") if sideways else "w", hold)
            if not board:
                off = 0.0
            self._sleep(.3)
        return False

    # ---------------------------------------------------------------- trụ bị phá
    def _find_lost(self):
        """Số trụ giảm mà không phải do bán: nhìn xem chỗ nào trống lại, rồi click vào để chắc chắn."""
        self._see(panel=True)
        self._close_panel()

        def emptiness(tower):
            if tower["empty"] is None:
                return .5
            now = self._patch(tower)
            bare = vision.difference(now, tower["empty"])
            full = vision.difference(now, tower["placed"]) if tower["placed"] is not None else 30
            return bare / (bare + full + 1)
        lost, self._lost = self._lost, 0
        near = [t for t in self.towers.values() if t["alive"]
                and (self.camera.pose is None or self.camera.visible(*self._spot(t)))]
        for tower in sorted(near, key=emptiness)[:lost + 5]:
            if not lost:
                break
            if self._open_panel(tower, AIMS[:2]) is None:
                lost -= 1
                self.log(f"{tower['step']['tower']} đã bị phá, sẽ xây lại.")
                tower.update(alive=False, placed=None, missing=0, retry_at=0.0, backoff=5.0, levels=[0, 0],
                             todo=tower["upgrades"] + tower["todo"], upgrades=[])
        self._close_panel()


def _letters(text) -> str:
    return re.sub(r"[\W_]", "", text).upper()


def _text_spot(lines, step) -> tuple[int, int] | None:
    """Tâm của dòng chữ khớp với bước click_text: ưu tiên đúng từng chữ, rồi tới dòng gần chỗ đã ghi nhất."""
    want, best = _letters(step["text"]), None
    for box, text, _ in lines:
        have = _letters(bare(text))
        if not want or not have or re.search("[:$]", text) and not re.search("[:$]", step["text"]):
            continue        # "ELITE: $675" chỉ là bảng thưởng, không phải thẻ ELITE
        loose = 0 if have == want else 1 if alike(have, want) >= .8 else 2 if want in have and len(have) < len(want) + 6 else 3
        if loose < 3:
            spot = round((box[0] + box[2]) / 2), round((box[1] + box[3]) / 2)
            away = math.dist(spot, (step["x"], step["y"])) if step["x"] or step["y"] else 0
            best = min(best or (9,), (loose, away, spot))
    return best and best[2]


def _votes(lines, spot, board=False) -> str:
    """Số phiếu ghi trên nút ("0/1" của READY [0/1]) hoặc dưới bảng map ("2" của VOTES: 2), rỗng nếu không đọc được."""
    for (x0, y0, x1, y1), text, _ in lines:
        found = None
        if board and abs((x0 + x1) / 2 - spot[0]) < 60 and 0 < (y0 + y1) / 2 - spot[1] < 90:
            found = re.search(r"V.TES\W*([\w|]+)", text.upper())
        elif not board and x0 <= spot[0] <= x1 and y0 <= spot[1] <= y1:
            found = re.search(r"([\dOIL|])/([\dOILT|]?)", text.upper())
        if found:
            return "/".join(found.groups()).translate(str.maketrans("OILT|", "01111"))
    return ""


def _change_maps(lines) -> tuple[int, int] | None:
    """Nút CHANGE MAPS, chỉ khi các bảng map đang hiện đủ để biết chắc map cần tìm không có, và mình chưa bấm nó."""
    spot = _text_spot(lines, {"text": "CHANGE MAPS", "x": 0, "y": 0})
    boards = sum(_letters(text).startswith("VOTES") for _, text, _ in lines)
    return spot if spot and boards >= 2 and _votes(lines, spot)[:1] in ("", "0") else None
