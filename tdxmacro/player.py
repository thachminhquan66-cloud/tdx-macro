"""Bộ máy chạy macro.

Một luồng duy nhất thực hiện cả các bước lẫn tác vụ nền (spam, click ảnh, xây lại trụ, kết nối
lại): tác vụ nền chỉ chạy trong lúc các bước đang chờ, nên hai bên không bao giờ giành chuột.
"""
from __future__ import annotations

import math
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

from . import hud, model, vision
from .backend import frame
from .camera import Calibrator
from .compass import Compass, direction
from .smart import MatchOver, Smart


class Stop(Exception):
    """Dừng macro; message rỗng nghĩa là người dùng bấm dừng."""


class NextLoop(Exception):
    pass


class Disconnected(Exception):
    pass


class MoneyWatch:
    """Theo dõi số tiền để biết game đã trừ tiền chưa.

    Lấy trung vị 3 lần đọc gần nhất nên một lần OCR sai không gây kết luận sai. So với mức cao
    nhất từng thấy, nên tiền thưởng cộng vào giữa chừng không che mất khoản bị trừ.
    """

    def __init__(self, cost=0):
        self.cost, self.peak = cost, None
        self.sent_at = None  # lúc gửi lệnh, để đo độ trễ
        self._last = deque(maxlen=3)

    @property
    def ready(self):
        return self.peak is not None

    def feed(self, value) -> int:
        """Số tiền đã bị trừ, 0 nếu chưa thấy."""
        if value is not None:
            self._last.append(value)
        if value is None or len(self._last) < 3:
            return 0
        now = sorted(self._last)[1]
        self.peak = max(self.peak or 0, now)
        drop = self.peak - now
        if self.cost:
            return drop if 0.5 * self.cost <= drop <= 2 * self.cost else 0
        return drop if drop >= 10 else 0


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
    snapshot: bool = False  # chỉ căn camera và chụp góc chuẩn, kết quả ở Player.snapshot
    preview: bool = False   # chỉ rê chuột qua các chỗ đặt trụ, không bấm gì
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


def _on_map(step) -> tuple:
    """Chỗ đặt trụ trên bản đồ, đúng thứ tự tham số của Calibrator.spot."""
    return step["x"], step["y"], step["height"], (step["dx"], step["dy"])


class Player(threading.Thread, Smart):
    RECONNECT_CHECK = 20.0
    MAX_RECONNECTS = 5
    SCALE_SWEEP = 3.0

    def __init__(self, macro, backend, settings, options=None, on_event=None, clock=None):
        super().__init__(daemon=True, name="macro-player")
        self.macro, self.game, self.settings = macro, backend, settings
        self.opt = options or Options()
        self._notify = on_event or (lambda kind, value: None)
        self._stop_event = threading.Event()
        self.clock = clock or Clock(self._stop_event)
        self.error = ""
        self.last_img = None    # khung hình gần nhất, để chép vào hộp đen
        self.snapshot: dict = {}
        self.prices: list = []  # giá ghi dưới 6 ô trụ, đọc lúc chụp góc chuẩn
        self.towers: dict[str, dict] = {}
        self._held_keys: list = []
        self._held_buttons: list = []
        self._templates: dict[str, object] = {}
        self._swept: dict[str, float] = {}   # lần cuối dò các cỡ khác của từng ảnh mẫu
        self._tasks: list[dict] = []
        self._due: dict = {}
        self._debt = 0.0         # thời gian thao tác nhiều hơn lúc ghi, trừ vào các lần chờ sau
        self._repairing = False
        self._reconnecting = False
        self.latency = 0.0       # thời gian game phản hồi, đo từ các lần kiểm chứng
        self.camera = Calibrator(self)
        self.eyes = hud.Reader(self.clock.now)
        self._misses = 0         # số thao tác trụ hụt liên tiếp
        # Macro đi theo trận: tự vào trận, canh theo wave và tiền, ở lại tới lúc trận kết thúc.
        self.timed = model.knows_match(macro)
        self.results = {"win": 0, "lose": 0, "end": 0}
        self._forget_match()

    # ---------------------------------------------------------------- điều khiển
    def stop(self):
        self._stop_event.set()

    def log(self, text):
        self._notify("log", text)

    def run(self):
        try:
            self._prepare()
            if self.opt.snapshot:
                try:
                    self.snapshot = self.camera.snapshot()
                except RuntimeError as e:
                    raise Stop(f"không lưu được góc chuẩn: {e}") from None
                if self.eyes.read(img := self._frame(), False).towers is not None:
                    self.prices = self.eyes.prices(img)
            elif self.opt.preview:
                self._preview()
            else:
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
                if self.timed:
                    self._join()
                elif need_intro:
                    self._run_steps("intro", 0)
                need_intro = False
                self._run_steps("steps", first)
                if self.timed:
                    self.log("Đã làm xong các bước, đang canh trận tới lúc kết thúc.")
                if self.timed or not self.macro["steps"]:
                    if not self.timed:
                        self.log("Macro chỉ có tác vụ nền: chạy tới khi bấm dừng.")
                    while True:
                        if self.timed:
                            self._see()
                        self._sleep(.5, tick=True)
                failures = 0
            except NextLoop:
                self.log("Chuyển sang vòng mới.")
            except MatchOver as e:
                self._release_all()
                failures = 0
                self._finish_match(e.scene)
                if self.opt.loops == 0 or loop < self.opt.loops:
                    self._leave_match(e.scene)
                    need_intro = True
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

    def _finish_match(self, scene):
        self.results[scene.kind] += 1
        text = {"win": "THẮNG", "lose": "THUA"}.get(scene.kind, "đã kết thúc")
        self.log(f"Trận {text}, tới wave {self.track.wave}. Tổng: {self.results['win']} thắng, "
                 f"{self.results['lose']} thua.")
        self._notify("result", scene.kind)

    def _leave_match(self, scene):
        """Hết trận mà còn vòng: về sảnh để phần “Vào trận” mở trận mới."""
        if not any(s["enabled"] for s in self.macro["intro"]):
            raise Stop("hết trận. Muốn tự chơi trận tiếp theo thì hãy ghi thêm phần “Vào trận” (từ sảnh tới lúc "
                       "trận bắt đầu)")
        end = self.clock.now() + 60
        while self.clock.now() < end:       # nút về sảnh hiện ra sau dòng chữ thắng/thua vài giây
            if "lobby" in scene.buttons:
                self._click(*scene.buttons["lobby"])
                self._sleep(3)
            self._sleep(1)
            scene = hud.read_scene(self._frame())
            if not scene.ended:
                self._sleep(5)
                return
        self.log("Không thấy nút về sảnh, vẫn thử làm tiếp phần “Vào trận”.")

    def _prepare(self):
        if not self.game.find():
            raise Stop("không tìm thấy cửa sổ Roblox, hãy mở game trước")
        self.game.ref = (self.macro["window"]["width"], self.macro["window"]["height"])
        if not self.game.align():
            self.log("Cảnh báo: không đưa được cửa sổ về đúng kích thước (có thể đang toàn màn "
                     "hình F11). Toạ độ sẽ được co giãn theo tỉ lệ.")

    def _preview(self):
        """Căn camera rồi đưa chuột tới từng chỗ đặt trụ, không bấm gì, để người soạn tự nhìn xem đã đúng chỗ chưa."""
        if not self.camera.run():
            raise Stop("camera không về được góc chuẩn, có thể đang ở map khác")
        compass = Compass(**self.macro["compass"])
        for index, s in enumerate(self.macro["steps"]):
            if s["type"] != "place" or not s["enabled"]:
                continue
            self._notify("step", ("steps", index))
            spot = self._reach(self._tower(s))
            if spot is None:
                continue
            self._ready()
            self.game.move(*spot)
            w, h = self.game.ref
            self.log(f"{s['tower']}: hướng {direction(compass.polar(s['x'] / w, s['y'] / h)[0])}, chuột đang ở {spot}.")
            self._sleep(1.2)

    def _reset_match(self):
        self.towers, self._debt, self._misses = {}, 0.0, 0
        self._forget_match()
        self.camera.forget()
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
        if self._repairing:
            return
        cfg = self.macro["rebuild"]
        if cfg["enabled"] and self._lost:
            self._repairing = True
            try:
                self._find_lost()
            finally:
                self._repairing = False
        elif cfg["enabled"] and self._have is None and self._is_due("rebuild", cfg["interval"]):
            self._check_towers(cfg)
        self._repair_next()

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
        self.last_img = img
        return img

    # ---------------------------------------------------------------- nhận diện
    def _find_image(self, item):
        return self._look(item["image"], item["region"], item["threshold"])

    def _look(self, data, region=None, threshold=0.85):
        if data not in self._templates:
            self._templates[data] = vision.decode_image(data)
        template = self._templates[data]
        if template is None:
            raise Stop("ảnh mẫu bị hỏng, hãy chụp lại")
        img = self._frame()
        spot = vision.find(img, template, region, threshold)
        now = self.clock.now()
        if spot is None and now - self._swept.get(data, -math.inf) >= self.SCALE_SWEEP:
            self._swept[data] = now
            fitted = vision.find_scale(img, template, region, threshold)
            if fitted is not None:  # từ đây dùng luôn cỡ vừa tìm ra
                self._templates[data] = fitted
                spot = vision.find(img, fitted, region, threshold)
        return spot

    def _wait_until(self, check, timeout, on_timeout, what, every=0.4, confirm=1):
        """Chờ check() trả về giá trị khác None `confirm` lần liên tiếp."""
        start, hits = self.clock.now(), 0
        while True:
            value = check()
            hits = hits + 1 if value is not None else 0
            if hits >= confirm:
                return value
            if timeout and self.clock.now() - start >= timeout:
                self._give_up(on_timeout, what)
                return None
            self._sleep(every, tick=True)

    def _give_up(self, on_timeout, what):
        self.log(f"Quá giờ khi chờ {what}.")
        if on_timeout == "stop":
            raise Stop(f"quá giờ khi chờ {what}")
        if on_timeout == "next_loop":
            raise NextLoop()

    def _wait_number(self, kind, target, timeout, on_timeout):
        label = f"wave {target}" if kind == "wave" else f"đủ {target:,} tiền"

        def check():
            value = self._money() if kind == "money" else self._look_wave()
            return value if value is not None and value >= target else None

        # Cần hai lần đọc liên tiếp để một lần OCR sai không làm macro chạy sớm.
        self._wait_until(check, timeout, on_timeout, label, confirm=2)

    def _read_number(self, kind, parse):
        value = parse(vision.read_line(vision.crop(self._frame(), self.macro["detect"][f"{kind}_region"])))
        self._notify(kind, value)
        return value

    def _money(self):
        if self.macro["detect"]["money_region"]:
            return self._read_number("money", vision.parse_money)
        return self._see().cash

    def _look_wave(self):
        """Wave hiện tại: theo vùng người dùng tự khoanh nếu có, không thì đọc HUD."""
        if self.macro["detect"]["wave_region"]:
            return self._read_number("wave", vision.parse_wave)
        self._see()
        return self.track.wave or None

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
            if (step["wave"] or step["cash"]) and section == "steps":
                self._wait_due(step)
                self._debt = 0.0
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
        seen = []

        def steady():
            """Chờ nút đứng yên: menu đang trượt vào mà click ngay thì hay trượt."""
            spot = self._find_image(s)
            still = bool(spot and seen and seen[-1] and math.dist(spot, seen[-1]) <= 6)
            seen.append(spot)
            return spot if still else None

        spot = self._wait_until(steady, s["timeout"], s["on_timeout"], "hình ảnh", every=0.3)
        if spot:
            self._click_button(spot, s["verify"] and (lambda: self._find_image(s)), self._patience)

    def _click_button(self, spot, still, patience):
        """Bấm nút. still(): chỗ của nút nếu nó vẫn y như chưa được bấm, None nếu đã nhận; bỏ trống = bấm đúng một lần."""
        for attempt in range(1 + self.settings["retries"]):
            if attempt:
                self.log(f"Nút chưa nhận click, bấm lại lần {attempt}.")
            self._click(*spot)
            if not still:
                return
            self._sleep(0.1)
            self.game.move(self.game.ref[0] // 2, 5)  # tránh hiệu ứng hover làm nút đổi hình
            end, gone = self.clock.now() + max(patience, self._patience), 0
            while self.clock.now() < end:
                self._sleep(0.15)
                now = still()
                gone = 0 if now else gone + 1
                if gone == 2:       # một lần không thấy có thể chỉ là đọc hụt
                    return
                spot = now or spot
        self.log("Đã bấm nhiều lần nhưng nút vẫn còn, chạy tiếp.")

    def _do_camera(self, s):
        if self.game.background:
            self.log("Chạy ngầm không xoay được camera, bỏ qua bước chuẩn hoá.")
            return
        if self.camera.reference is None:
            self.log("Chưa lưu góc chuẩn (tab Camera) nên không kiểm tra lại được góc nhìn.")
        if self.camera.run():
            return
        if s["on_fail"] == "stop":
            raise Stop("camera không về được góc chuẩn" + (", có thể đang ở map khác" if self.timed else ""))
        if s["on_fail"] == "next_loop":
            raise NextLoop()

    def _do_task(self, s):
        for i, task in enumerate(self._tasks):
            if task["name"] == s["name"]:
                task["enabled"] = s["on"]
                self._due[i] = self.clock.now()

    # ---------------------------------------------------------------- kiểm chứng
    @property
    def _patience(self):
        """Thời gian chờ game phản hồi: tự giãn ra khi mạng chậm."""
        return min(max(self.settings["verify_timeout"], 3 * self.latency), 15)

    def _responded(self, start):
        took = self.clock.now() - start
        self.latency = took if not self.latency else 0.7 * self.latency + 0.3 * took
        self._notify("latency", self.latency)

    def _watch_money(self, cost):
        """MoneyWatch đã có mốc ban đầu, hoặc None nếu không đọc được tiền."""
        watch = MoneyWatch(cost)
        for _ in range(8):
            watch.feed(self._money())
            if watch.ready:
                return watch
            self._sleep(0.05)
        return None

    def _wait_spent(self, watch, timeout) -> int:
        start = self.clock.now()
        while True:
            spent = watch.feed(self._money())
            if spent:
                self._responded(watch.sent_at)
                return spent
            if self.clock.now() - start >= timeout:
                return 0
            self._sleep(0.07)

    def _panel_open(self, timeout) -> bool:
        start, data = self.clock.now(), self.macro["detect"]["panel_image"]
        while not self._look(data):
            if self.clock.now() - start >= timeout:
                return False
            self._sleep(0.1)
        return True

    # ---------------------------------------------------------------- trụ
    # alive: đã có trên bản đồ. upgrades: cấp đã nâng. todo: cấp còn nợ, làm khi rảnh, giữ đúng thứ tự.
    def _tower(self, step):
        return {"step": step, "empty": None, "placed": None, "alive": True, "price": step["cost"], "name": "",
                "levels": [0, 0], "upgrades": [], "todo": [], "missing": 0, "retry_at": 0.0, "backoff": 5.0}

    def _spot(self, tower):
        """Vị trí trụ trên màn hình lúc này, đã bù phần camera lệch so với góc chuẩn."""
        return self.camera.spot(*_on_map(tower["step"]))

    def _again(self, step, placing) -> bool:
        """Đã hết lượt mà vẫn hụt: True nếu vừa căn lại camera xong và nên làm thêm một lượt ngay."""
        if step["on_fail"] == "camera" and self.camera.reference is not None:
            return self.camera.reset(f"{step['tower']} vẫn hụt")
        return self._missed(placing)

    def _missed(self, placing) -> bool:
        """Đếm thao tác hụt liên tiếp. True nếu vừa căn lại camera xong và nên thử lại ngay."""
        self._misses += 1
        limit = self.macro["camera"]["reset_after"]
        if not limit or self._misses < limit or not self.camera.ran:
            return False
        misses, self._misses = self._misses, 0
        if placing:
            return self.camera.reset(f"Hụt {misses} lần liên tiếp")
        before = self.camera.resets
        # Nâng hụt thường do thiếu tiền hay hết cấp: chỉ căn lại khi đo thấy camera lệch thật.
        return self.camera.guard(force=True) and self.camera.resets > before

    def _get_tower(self, name):
        if name not in self.towers:
            raise Stop(f"chưa đặt trụ “{name}”")
        return self.towers[name]

    def _clear_view(self):
        """Bỏ chọn trụ và đưa chuột ra chỗ khác để vùng trụ không bị UI che khi so sánh."""
        spot = self.macro["detect"]["deselect"]
        if spot:
            self._click(*spot)
        else:
            self._ready()
            self.game.move(self.game.ref[0] // 2, 5)
        self._sleep(0.25)

    def _patch(self, tower):
        return vision.patch(self._frame(), *self._spot(tower), self.macro["rebuild"]["patch"])

    def _changed(self, tower):
        """Ảnh vùng trụ nếu khác hẳn đất trống, ngược lại None."""
        now = self._patch(tower)
        return now if vision.difference(now, tower["empty"]) >= vision.CHANGED else None

    def _failed(self, step, tower, text) -> None:
        """Hết lượt thử lại: xử lý theo lựa chọn của bước."""
        if step["on_fail"] == "stop":
            raise Stop(text)
        self.log(f"{text[0].upper()}{text[1:]}.")
        if step["on_fail"] == "next_loop":
            raise NextLoop()
        self._postpone(tower)

    def _postpone(self, tower):
        tower["retry_at"] = self.clock.now() + tower["backoff"]
        tower["backoff"] = min(tower["backoff"] * 2, 60)

    def _do_place(self, s):
        if s["tower"] in self.towers and self.towers[s["tower"]]["alive"]:
            self.log(f"{s['tower']} vẫn còn, khỏi đặt lại.")    # lúc ghi nó bị phá, lần này thì không
            return
        if not self._hud():
            self._wait_cost(s["cost"])
        start = self.clock.now()
        tower = self.towers[s["tower"]] = self._tower(s)
        retries = self.settings["retries"] if s["retries"] < 0 else s["retries"]
        done = self._place(tower, retries)
        if not done and self._again(s, placing=True):
            done = self._place(tower, retries)
        self._debt += max(0.0, self.clock.now() - start - 0.1)
        if not done:
            self._failed(s, tower, f"chưa đặt được {s['tower']}")
            if s["on_fail"] == "skip":
                tower["retry_at"] = math.inf

    def _place(self, tower, retries) -> bool:
        s = tower["step"]
        tower["alive"] = True
        self.camera.guard()
        if s["verify"] and self._hud():
            tower["alive"] = self._place_seen(tower, retries)
            return tower["alive"]
        if self._reach(tower) is None:
            tower["alive"] = False
            return False
        if not s["verify"] and not self.macro["rebuild"]["enabled"]:
            self._press(s["key"])
            self._sleep(0.15)
            self._click(*self._spot(tower))
            return True
        self._clear_view()
        tower["empty"] = self._patch(tower)
        watch = self._watch_money(tower["price"])
        for attempt in range(1 + (retries if s["verify"] else 0)):
            late = 0
            if attempt:
                self.log(f"{s['tower']}: chưa thấy trụ, đặt lại lần {attempt}.")
                self._press(self.settings["key_cancel"])
                self._sleep(max(0.3, s["retry_delay"]))
                late = self._wait_spent(watch, self._patience / 2) if watch else 0  # lệnh trước tới muộn
            if not late:
                self._press(s["key"])
                self._sleep(0.15)
                self._click(*self._spot(tower))
                if watch:
                    watch.sent_at = self.clock.now()
            if late or self._place_confirmed(tower, watch):
                tower["price"] = tower["price"] or late or tower.pop("spent", 0)
                self._clear_view()
                tower["placed"] = self._changed(tower)
                if tower["placed"] is None:  # hiệu ứng rơi/dựng trụ chưa xong
                    self._sleep(0.5)
                    tower["placed"] = self._changed(tower)
                self._misses = 0
                return True
        self._press(self.settings["key_cancel"])
        tower["alive"] = not s["verify"]
        return tower["alive"]

    def _place_confirmed(self, tower, watch) -> bool:
        """Tiền bị trừ -> chắc chắn. Không thì xem đất có đổi hình ổn định và có mở được bảng trụ không."""
        start = self.clock.now()
        if watch:
            tower["spent"] = self._wait_spent(watch, self._patience)
            if tower["spent"]:
                return True
        else:
            self._sleep(0.3)
        self._clear_view()
        while self._changed(tower) is None:
            if self.clock.now() - start >= self._patience:
                return False
            self._sleep(0.1)
        if not watch:
            self._responded(start)
        self._sleep(0.4)
        if self._changed(tower) is None:  # chỉ là quái đi ngang qua
            return False
        if not self.macro["detect"]["panel_image"]:
            return True
        self._click(*self._spot(tower))
        return self._panel_open(self._patience)

    def _do_upgrade(self, s):
        for _ in range(1 if s["level"] else s["times"]):
            item = {"path": s["path"], "level": s["level"], "cost": s["cost"], "verify": s["verify"]}
            tower = self._get_tower(s["tower"])
            if tower["alive"] and not tower["todo"] and not self._hud():
                self._wait_cost(s["cost"])
            # Xét lại sau khi chờ tiền: trụ có thể vừa bị phá.
            if not tower["alive"] or tower["todo"]:
                tower["todo"].append(item)
                continue
            start = self.clock.now()
            done = self._upgrade(tower, item, self.settings["retries"])
            if not done and self._again(s, placing=False):
                done = self._upgrade(tower, item, self.settings["retries"])
            self._debt += max(0.0, self.clock.now() - start - 0.1)
            if not done:
                if s["on_fail"] in ("later", "camera"):
                    tower["todo"].append(item)
                self._failed(s, tower, f"chưa nâng được {s['tower']}")

    def _upgrade(self, tower, item, retries) -> bool:
        name = tower["step"]["tower"]
        self.camera.guard()
        if item["verify"] and self._hud():
            return self._upgrade_seen(tower, item, retries)
        if self._reach(tower) is None:
            return False
        watch = self._watch_money(item["cost"]) if item["verify"] else None
        for attempt in range(1 + (retries if item["verify"] else 0)):
            spent = 0
            if attempt:
                self._clear_view()
                spent = self._wait_spent(watch, self._patience / 2) if watch else 0  # tránh nâng hai lần
                if not spent:
                    self.log(f"{name}: chưa nâng được, thử lại lần {attempt}.")
            if not spent:
                self._click(*self._spot(tower))
                if item["verify"] and self.macro["detect"]["panel_image"]:
                    if not self._panel_open(self._patience):
                        continue  # chưa chọn trúng trụ, đừng bấm phím nâng cấp
                else:
                    self._sleep(0.15)
                self._press(self.settings["key_upgrade_" + item["path"]])
                if watch:
                    watch.sent_at = self.clock.now()
                spent = self._wait_spent(watch, self._patience) if watch else 0
            if spent or not watch:  # không đọc được tiền thì không có gì để kiểm chứng
                item["cost"] = item["cost"] or spent
                tower["upgrades"].append(item)
                self._sleep(0.1)
                self._refresh(tower)
                self._misses = 0
                return True
        self._clear_view()
        return False

    def _refresh(self, tower):
        """Trụ đổi hình sau khi nâng cấp: chụp lại mẫu, trừ khi trụ vừa bị phá."""
        self._clear_view()
        if tower["placed"] is not None:
            now = self._patch(tower)
            if not vision.looks_empty(now, tower["empty"], tower["placed"]):
                tower["placed"] = now

    def _tower_key(self, tower, setting):
        self._click(*self._spot(tower))
        self._sleep(0.15)
        self._press(self.settings[setting])
        self._sleep(0.1)

    def _do_ability(self, s):
        tower = self._get_tower(s["tower"])
        if tower["alive"] and self._hud():
            if not self._ability_seen(tower, s):
                self.log(f"{s['tower']}: chưa dùng được kỹ năng.")
        elif tower["alive"]:
            self._tower_key(tower, "key_ability")
            self._clear_view()

    def _do_sell(self, s):
        tower = self._get_tower(s["tower"])
        if tower["alive"] and self._hud():
            if not self._sell_seen(tower):
                self.log(f"{s['tower']}: chưa bán được.")
        elif tower["alive"]:
            self._tower_key(tower, "key_sell")
        del self.towers[s["tower"]]  # đã bán thì không xây lại nữa

    def _check_towers(self, cfg):
        watched = [t for t in self.towers.values() if t["alive"] and t["placed"] is not None]
        if not watched:
            return
        img = self._frame()
        for tower in watched:
            now = vision.patch(img, *self._spot(tower), cfg["patch"])
            gone = vision.looks_empty(now, tower["empty"], tower["placed"])
            tower["missing"] = tower["missing"] + 1 if gone else 0
            if tower["missing"] >= cfg["confirm"]:
                resets = self.camera.resets
                # Camera lệch cũng làm mọi trụ "biến mất": phải chắc góc nhìn đúng rồi mới kết luận.
                if not self.camera.guard(force=True) or self.camera.resets != resets:
                    for t in watched:
                        t["missing"] = 0
                    return
                self.log(f"{tower['step']['tower']} đã bị phá, sẽ xây lại.")
                tower.update(alive=False, placed=None, missing=0, retry_at=0.0, backoff=5.0,
                             todo=tower["upgrades"] + tower["todo"], upgrades=[])

    def _repair_next(self):
        """Làm bù một trụ đang thiếu hoặc còn nợ nâng cấp, không chặn các bước chính."""
        now = self.clock.now()
        for tower in self.towers.values():
            if (not tower["alive"] or tower["todo"]) and now >= tower["retry_at"]:
                self._repairing = True
                debt = self._debt
                try:
                    self._repair(tower)
                finally:
                    self._repairing, self._debt = False, debt
                return

    def _affordable(self, tower, cost) -> bool:
        if cost and (self._money() or 0) < cost and (self._have is not None or self.macro["detect"]["money_region"]):
            tower["retry_at"] = self.clock.now() + 2
            return False
        return True

    def _repair(self, tower):
        name = tower["step"]["tower"]
        if not tower["alive"]:
            if not self._affordable(tower, tower["price"]):
                return
            if not self._place(tower, max(0, tower["step"]["retries"])):
                self._missed(placing=True)
                self._postpone(tower)
                return
            self.log(f"{name}: đã đặt lại được.")
        while tower["todo"]:
            item = tower["todo"][0]
            if not self._affordable(tower, item["cost"]):
                return
            if not self._upgrade(tower, item, 0):
                self._missed(placing=False)
                self._postpone(tower)
                return
            tower["todo"].pop(0)
        tower["backoff"] = 5.0
        self.log(f"{name}: đã nâng bù đủ cấp.")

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
