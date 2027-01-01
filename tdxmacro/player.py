"""Bộ máy chạy macro.

Một luồng duy nhất thực hiện cả các bước lẫn tác vụ nền (spam, click ảnh, xây lại trụ, kết nối
lại): tác vụ nền chỉ chạy trong lúc các bước đang chờ, nên hai bên không bao giờ giành chuột.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

from . import vision
from .backend import frame


class Stop(Exception):
    """Dừng macro; message rỗng nghĩa là người dùng bấm dừng."""


class NextLoop(Exception):
    pass


class Disconnected(Exception):
    pass


class Clock:
    now = staticmethod(time.monotonic)

    def __init__(self, stop: threading.Event):
        self.sleep = stop.wait


@dataclass
class Options:
    loops: int = 1          # 0 = vô hạn
    speed: float = 1.0
    extra_delay: float = 0.0
    run_intro: bool = False
    start_index: int = 0    # chạy thử từ một bước, chỉ áp dụng vòng đầu


def launch_uri(place_id: str, server_link: str = "") -> str:
    """Liên kết mở game; nhận cả hai dạng link server riêng của Roblox."""
    query = parse_qs(urlparse(server_link.strip()).query)
    share = query.get("code", [""])[0]
    if share and re.fullmatch(r"[\w-]+", share):
        return f"roblox://navigation/share_links?code={share}&type=Server"
    if not re.fullmatch(r"\d+", place_id):
        raise ValueError("Place ID phải là số")
    code = query.get("privateServerLinkCode", [""])[0]
    suffix = f"&linkCode={code}" if re.fullmatch(r"[\w-]+", code) else ""
    return f"roblox://placeId={place_id}{suffix}"


class Player(threading.Thread):
    RECONNECT_CHECK = 20.0
    MAX_RECONNECTS = 5

    def __init__(self, macro, backend, settings, options=None, on_event=None, clock=None):
        super().__init__(daemon=True, name="macro-player")
        self.macro, self.game, self.settings = macro, backend, settings
        self.opt = options or Options()
        self._notify = on_event or (lambda kind, value: None)
        self._stop_event = threading.Event()
        self.clock = clock or Clock(self._stop_event)
        self.error = ""
        self.towers: dict[str, dict] = {}
        self._held_keys: list = []
        self._held_buttons: list = []
        self._templates: dict[str, object] = {}
        self._tasks: list[dict] = []
        self._due: dict = {}
        self._debt = 0.0         # thời gian thao tác nhiều hơn lúc ghi, trừ vào các lần chờ sau
        self._rebuilding = False
        self._reconnecting = False

    # ---------------------------------------------------------------- điều khiển
    def stop(self):
        self._stop_event.set()

    def log(self, text):
        self._notify("log", text)

    def run(self):
        try:
            self._prepare()
            self._main()
            self.log("Đã chạy xong.")
        except Stop as e:
            self.error = str(e)
            self.log(f"Đã dừng: {e}" if str(e) else "Đã dừng theo yêu cầu.")
        except Exception as e:  # luồng nền: phải báo lên giao diện thay vì chết im lặng
            self.error = f"{type(e).__name__}: {e}"
            self.log(f"Lỗi: {self.error}")
        finally:
            self._release_all()
            self._notify("finished", self.error)

    def _main(self):
        loop, failures, need_intro, first = 1, 0, self.opt.run_intro, self.opt.start_index
        while self.opt.loops == 0 or loop <= self.opt.loops:
            self._notify("loop", loop)
            self._reset_match()
            started = self.clock.now()
            try:
                if need_intro:
                    self._run_steps("intro", 0)
                    need_intro = False
                self._run_steps("steps", first)
                if not self.macro["steps"]:
                    self.log("Macro chỉ có tác vụ nền: chạy tới khi bấm dừng.")
                    while True:
                        self._sleep(3600, tick=True)
                failures = 0
            except NextLoop:
                self.log("Chuyển sang vòng mới.")
            except Disconnected as e:
                # Chơi được lâu rồi mới rớt mạng thì không tính là lỗi liên tiếp.
                failures = 1 if self.clock.now() - started > 600 else failures + 1
                self._release_all()
                if not self.settings["reconnect"]:
                    raise Stop(str(e)) from None
                if failures > self.MAX_RECONNECTS:
                    raise Stop(f"vào lại game {self.MAX_RECONNECTS} lần đều thất bại") from None
                self.log(f"{e} - đang vào lại game (lần {failures}).")
                self._reconnect()
                need_intro, first = True, 0
                continue  # làm lại vòng đang dở
            loop, first = loop + 1, 0

    def _prepare(self):
        if not self.game.find():
            raise Stop("không tìm thấy cửa sổ Roblox, hãy mở game trước")
        self.game.ref = (self.macro["window"]["width"], self.macro["window"]["height"])
        if not self.game.align():
            self.log("Cảnh báo: không đưa được cửa sổ về đúng kích thước (có thể đang toàn màn "
                     "hình F11). Toạ độ sẽ được co giãn theo tỉ lệ.")

    def _reset_match(self):
        self.towers, self._debt = {}, 0.0
        now = self.clock.now()
        self._tasks = [dict(t) for t in self.macro["tasks"]]
        self._due = {i: now + t["interval"] for i, t in enumerate(self._tasks)}
        self._due["rebuild"] = now + self.macro["rebuild"]["interval"]
        self._due["connection"] = now + self.RECONNECT_CHECK

    # ---------------------------------------------------------------- thời gian & tác vụ nền
    def _sleep(self, seconds, tick=False):
        """tick=True: lúc rảnh, cho phép tác vụ nền chen vào."""
        end = self.clock.now() + seconds
        while True:
            if self._stop_event.is_set():
                raise Stop()
            if tick:
                self._tick()
            left = end - self.clock.now()
            if left <= 0:
                return
            self.clock.sleep(min(left, 0.05))

    def _is_due(self, key, interval):
        now = self.clock.now()
        if now < self._due[key]:
            return False
        self._due[key] = now + interval
        return True

    def _tick(self):
        if self._reconnecting or self._held_keys or self._held_buttons:
            return
        if self.settings["reconnect"] and self._is_due("connection", self.RECONNECT_CHECK):
            if not self.game.find():
                raise Disconnected("Cửa sổ Roblox đã đóng")
            if vision.looks_disconnected(self._frame()):
                raise Disconnected("Mất kết nối")
        for i, task in enumerate(self._tasks):
            if task["enabled"] and self._is_due(i, task["interval"]):
                self._run_task(task)
        cfg = self.macro["rebuild"]
        if cfg["enabled"] and not self._rebuilding and self._is_due("rebuild", cfg["interval"]):
            self._check_towers(cfg)

    def _run_task(self, task):
        if task["type"] == "image":
            spot = self._find_image(task)
            if spot:
                self.log(f"Tác vụ “{task['name']}”: đã click.")
                self._click(*spot)
            return
        keys = task["keys"].split()
        for point in task["points"] or [None]:
            if point:
                self._click(*point)
                self._sleep(0.06)
            for key in keys:
                self._press(key)
                self._sleep(0.04)

    # ---------------------------------------------------------------- thao tác cơ bản
    def _ready(self):
        """Gọi trước mọi thao tác: không bao giờ click/gõ vào cửa sổ khác ngoài Roblox."""
        if not self.game.find():
            raise Disconnected("Cửa sổ Roblox đã đóng")
        if self.game.background:
            return
        warned = False
        while not self.game.activate():
            if not warned:
                self.log("Roblox không ở phía trước, tạm chờ...")
                warned = True
            self._sleep(1)
            if not self.game.find():
                raise Disconnected("Cửa sổ Roblox đã đóng")

    def _button(self, button, down):
        self.game.mouse(button, down)
        (self._held_buttons.append if down else self._held_buttons.remove)(button)

    def _key(self, key, down):
        self.game.key(key, down)
        if down:
            self._held_keys.append(key)
        elif key in self._held_keys:
            self._held_keys.remove(key)

    def _release_all(self):
        for button in self._held_buttons[:]:
            try:
                self._button(button, False)
            except OSError:
                pass
        for key in self._held_keys[:]:
            try:
                self._key(key, False)
            except OSError:
                pass
        self._held_buttons, self._held_keys = [], []

    def _click(self, x, y, button="left", hold=0.05):
        self._ready()
        self.game.move(x, y)
        self._sleep(0.03)
        self._button(button, True)
        self._sleep(hold)
        self._button(button, False)

    def _press(self, key, hold=0.05):
        self._ready()
        self._key(key, True)
        self._sleep(hold)
        self._key(key, False)

    def _frame(self):
        if not self.game.find():
            raise Disconnected("Cửa sổ Roblox đã đóng")
        img = frame(self.game)
        if img is None:  # đang bị thu nhỏ
            self._ready()
            self._sleep(0.5)
            img = frame(self.game)
        if img is None:
            raise Stop("không chụp được cửa sổ Roblox")
        return img

    # ---------------------------------------------------------------- nhận diện
    def _find_image(self, item):
        data = item["image"]
        if data not in self._templates:
            self._templates[data] = vision.decode_image(data)
        template = self._templates[data]
        if template is None:
            raise Stop("ảnh mẫu bị hỏng, hãy chụp lại")
        return vision.find(self._frame(), template, item["region"], item["threshold"])

    def _wait_until(self, check, timeout, on_timeout, what, every=0.4, confirm=1):
        """Chờ check() trả về giá trị khác None `confirm` lần liên tiếp."""
        start, hits = self.clock.now(), 0
        while True:
            value = check()
            hits = hits + 1 if value is not None else 0
            if hits >= confirm:
                return value
            if timeout and self.clock.now() - start >= timeout:
                self.log(f"Quá giờ khi chờ {what}.")
                if on_timeout == "stop":
                    raise Stop(f"quá giờ khi chờ {what}")
                if on_timeout == "next_loop":
                    raise NextLoop()
                return None
            self._sleep(every, tick=True)

    def _wait_number(self, kind, target, timeout, on_timeout):
        region = self.macro["detect"][f"{kind}_region"]
        parse = vision.parse_wave if kind == "wave" else vision.parse_money
        label = f"wave {target}" if kind == "wave" else f"đủ {target:,} tiền"
        if not region:
            raise Stop(f"chưa chọn vùng đọc {'wave' if kind == 'wave' else 'tiền'}")

        def check():
            value = parse(vision.read_line(vision.crop(self._frame(), region)))
            self._notify(kind, value)
            return value if value is not None and value >= target else None

        # Cần hai lần đọc liên tiếp để một lần OCR sai không làm macro chạy sớm.
        self._wait_until(check, timeout, on_timeout, label, confirm=2)

    def _wait_cost(self, cost):
        if cost:
            self._wait_number("money", cost, 300, "continue")

    # ---------------------------------------------------------------- các bước
    def _run_steps(self, section, first):
        for index, step in enumerate(self.macro[section]):
            if index < first:
                if step["type"] == "place":  # chạy thử giữa chừng: trụ coi như đã có sẵn
                    self.towers[step["tower"]] = self._tower(step)
                continue
            if not step["enabled"]:
                continue
            self._notify("step", (section, index))
            delay = step["delay"] / self.opt.speed + self.opt.extra_delay
            used = min(delay, self._debt)
            self._debt -= used
            self._sleep(delay - used, tick=True)
            getattr(self, "_do_" + step["type"])(step)

    def _do_click(self, s):
        self._click(s["x"], s["y"], s["button"], s["hold"])

    def _do_drag(self, s):
        self._ready()
        self.game.move(s["x"], s["y"])
        self._sleep(0.03)
        self._button(s["button"], True)
        count = max(2, int(s["hold"] / 0.02))
        for i in range(1, count + 1):
            self._sleep(s["hold"] / count)
            self.game.move(round(s["x"] + (s["x2"] - s["x"]) * i / count),
                           round(s["y"] + (s["y2"] - s["y"]) * i / count))
        self._button(s["button"], False)

    def _do_scroll(self, s):
        self._ready()
        self.game.move(s["x"], s["y"])
        for _ in range(abs(s["amount"])):
            self._sleep(0.03)
            self.game.scroll(1 if s["amount"] > 0 else -1)

    def _do_key(self, s):
        self._press(s["key"], s["hold"])

    def _do_key_down(self, s):
        self._ready()
        if s["key"] not in self._held_keys:
            self._key(s["key"], True)

    def _do_key_up(self, s):
        self._ready()
        self._key(s["key"], False)

    def _do_wait(self, s):
        self._sleep(s["seconds"], tick=True)

    def _do_wait_wave(self, s):
        self._wait_number("wave", s["value"], s["timeout"], s["on_timeout"])

    def _do_wait_money(self, s):
        self._wait_number("money", s["value"], s["timeout"], s["on_timeout"])

    def _do_wait_image(self, s):
        return self._wait_until(lambda: self._find_image(s), s["timeout"], s["on_timeout"], "hình ảnh")

    def _do_click_image(self, s):
        spot = self._do_wait_image(s)
        if spot:
            self._click(*spot)

    def _do_task(self, s):
        for i, task in enumerate(self._tasks):
            if task["name"] == s["name"]:
                task["enabled"] = s["on"]
                self._due[i] = self.clock.now()

    # ---------------------------------------------------------------- trụ
    @staticmethod
    def _tower(step):
        return {"step": step, "empty": None, "placed": None, "upgrades": [], "missing": 0}

    def _clear_view(self):
        """Bỏ chọn trụ và đưa chuột ra chỗ khác để vùng trụ không bị UI che khi so sánh."""
        spot = self.macro["detect"]["deselect"]
        if spot:
            self._click(*spot)
        else:
            self._ready()
            self.game.move(self.game.ref[0] // 2, 5)
        self._sleep(0.25)

    def _patch(self, step):
        return vision.patch(self._frame(), step["x"], step["y"], self.macro["rebuild"]["patch"])

    def _do_place(self, s):
        self._wait_cost(s["cost"])
        start = self.clock.now()
        self.towers[s["tower"]] = self._place(s)
        self._debt += max(0.0, self.clock.now() - start - 0.1)

    def _place(self, s) -> dict:
        tower = self._tower(s)
        check = s["verify"] or self.macro["rebuild"]["enabled"]
        if check:
            self._clear_view()
            tower["empty"] = self._patch(s)
        for attempt in range(1 + (self.settings["place_retries"] if s["verify"] else 0)):
            if attempt:
                self.log(f"{s['tower']}: chưa đặt được, thử lại lần {attempt}.")
                self._press(self.settings["key_cancel"])
                self._sleep(1.0, tick=True)
            self._press(s["key"])
            self._sleep(0.15)
            self._click(s["x"], s["y"])
            self._sleep(0.35)
            if not check:
                return tower
            self._clear_view()
            now = self._patch(s)
            if vision.difference(now, tower["empty"]) >= vision.CHANGED:
                tower["placed"] = now
                return tower
        self._press(self.settings["key_cancel"])
        self.log(f"{s['tower']}: không xác nhận được trụ đã đặt, vẫn chạy tiếp.")
        return tower

    def _get_tower(self, name):
        if name not in self.towers:
            raise Stop(f"chưa đặt trụ “{name}”")
        return self.towers[name]

    def _upgrade(self, name, path, cost):
        self._get_tower(name)
        self._wait_cost(cost)
        start = self.clock.now()
        tower = self._get_tower(name)  # tra sau khi chờ tiền: trụ có thể vừa được xây lại
        s = tower["step"]
        self._click(s["x"], s["y"])
        self._sleep(0.15)
        self._press(self.settings["key_upgrade_" + path])
        self._sleep(0.15)
        self._refresh(tower)
        tower["upgrades"].append((path, cost))
        self._debt += max(0.0, self.clock.now() - start - 0.1)

    def _refresh(self, tower):
        """Trụ đổi hình sau khi nâng cấp: chụp lại mẫu, trừ khi trụ vừa bị phá."""
        if self.macro["detect"]["deselect"] or tower["placed"] is not None:
            self._clear_view()
        if tower["placed"] is not None:
            now = self._patch(tower["step"])
            if not vision.looks_empty(now, tower["empty"], tower["placed"]):
                tower["placed"] = now

    def _do_upgrade(self, s):
        for _ in range(s["times"]):
            self._upgrade(s["tower"], s["path"], s["cost"])

    def _tower_key(self, s, setting):
        step = self._get_tower(s["tower"])["step"]
        self._click(step["x"], step["y"])
        self._sleep(0.15)
        self._press(self.settings[setting])
        self._sleep(0.1)

    def _do_ability(self, s):
        self._tower_key(s, "key_ability")
        self._clear_view()

    def _do_sell(self, s):
        self._tower_key(s, "key_sell")
        del self.towers[s["tower"]]  # đã bán thì không xây lại nữa

    def _check_towers(self, cfg):
        watched = [t for t in self.towers.values() if t["placed"] is not None]
        if not watched:
            return
        img = self._frame()
        for tower in watched:
            s = tower["step"]
            now = vision.patch(img, s["x"], s["y"], cfg["patch"])
            gone = vision.looks_empty(now, tower["empty"], tower["placed"])
            tower["missing"] = tower["missing"] + 1 if gone else 0
            if tower["missing"] >= cfg["confirm"]:
                self._rebuilding = True
                try:
                    self._rebuild(tower)
                finally:
                    self._rebuilding = False
                return  # mỗi lượt một trụ, các trụ khác xét ở lượt sau với ảnh mới

    def _rebuild(self, old):
        s, debt = old["step"], self._debt
        self.log(f"{s['tower']} đã bị phá, đang xây lại.")
        self._wait_cost(s["cost"])
        new = self._place(s)
        if new["placed"] is None:  # chưa đủ tiền chẳng hạn: giữ trụ cũ trong danh sách để thử lại sau
            old["missing"] = 0
            return
        self.towers[s["tower"]] = new
        for path, cost in old["upgrades"]:
            self._upgrade(s["tower"], path, cost)
        self._debt = debt
        self.log(f"{s['tower']} đã xây lại xong.")

    # ---------------------------------------------------------------- kết nối lại
    def _reconnect(self):
        self._reconnecting = True
        try:
            uri = launch_uri(self.settings["place_id"], self.settings["server_link"])
            self.game.close_game()
            self._sleep(5)
            self.game.launch(uri)
            end = self.clock.now() + 120
            while not self.game.find():
                if self.clock.now() > end:
                    self.log("Roblox chưa mở sau 2 phút.")
                    return  # vòng ngoài sẽ thấy cửa sổ thiếu và thử lại
                self._sleep(1)
            self._sleep(self.settings["load_seconds"])
            if self.game.find():
                self._prepare()
        finally:
            self._reconnecting = False
