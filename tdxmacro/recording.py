"""Ghi một trận từ đầu tới cuối: đoạn vào trận, căn camera, rồi theo dõi người chơi tới khi thắng hay thua."""
from __future__ import annotations

import copy
import math
import threading
import time
from collections import Counter

from . import model
from .learn import REVIEW, Session
from .player import Options, Player


class Recording(threading.Thread):
    EVERY = .2          # nhìn màn hình mỗi chừng này giây
    SLOW = 2.0          # một lần nhìn lâu hơn mức này (trong trận thì một nửa) là máy quá tải, dễ bỏ sót thao tác
    FINISH = 20.0       # dừng ghi rồi thì đọc nốt các nút đã bấm tối đa chừng này giây

    def __init__(self, macro, backend, settings, listener, on_event=None, clock=None):
        """on_event(loại, giá trị), gọi từ luồng này:
        log (câu báo), odd (câu báo về chuyện bất thường), view (wave, giây còn lại, Hud), steps (các bước đã hiểu),
        ready (bắt đầu chơi được), finished (lỗi hoặc rỗng).
        """
        super().__init__(daemon=True, name="recording")
        self.macro, self.backend, self.settings, self.listener = macro, backend, settings, listener
        self.notify = on_event or (lambda kind, value: None)
        self.clock, self.now = clock, clock.now if clock else time.perf_counter
        self.session = Session(backend, settings, macro, listener.take, self.now,
                               lambda text, odd=False: self.notify("odd" if odd else "log", text))
        self.camera: dict = {}      # góc camera chuẩn vừa chụp
        self.error = ""
        self._halt = threading.Event()
        self._player: Player | None = None      # đang căn camera
        self._undo, self._shown, self._shown_at = 0, None, -math.inf
        self._hwnd = backend.hwnd
        self._slow, self._warned = 0, -math.inf
        self._postpone = False      # đọc chữ trên nút quá chậm: để dành tới lúc dừng ghi

    def stop(self):
        self._halt.set()
        if self._player:
            self._player.stop()

    def undo(self):
        """Bỏ bước vừa hiểu; làm ở luồng ghi để không đụng với lần nhìn đang dở."""
        self._undo += 1

    @property
    def matched(self) -> bool:
        """Đã thấy một trận TDX, chứ không chỉ là vài cú click ở nơi khác."""
        return self.session.learner.ready

    @property
    def img(self):
        """Khung hình nhìn thấy gần nhất."""
        return self.session.learner.img

    def run(self):
        try:
            self.listener.entering = True
            self.listener.begin()
            going = True
            while going and not self._halt.is_set():
                start = time.perf_counter()
                going = self.look()
                self._halt.wait(max(.02, self.EVERY - (time.perf_counter() - start)))
            if going and not self._slow:    # bấm dừng ngay sau thao tác cuối: nhìn thêm một lần để biết kết quả của nó
                self.session.look()
            self.listener.end()
            left = len(self.session.learner.pressed)
            if left:
                self.notify("log", f"Đã dừng ghi. Đang đọc nốt {left} nút cậu đã bấm lúc vào trận…")
                self.session.learner.read_buttons(self.FINISH)
        except Exception as e:  # luồng nền: phải báo lên giao diện thay vì chết im lặng
            self.error = f"{type(e).__name__}: {e}"
        finally:
            self.listener.end()
            self.notify("finished", self.error)

    def look(self) -> bool:
        """Một lần nhìn. False khi trận đã kết thúc."""
        learner = self.session.learner
        if self.backend.find() and self.backend.hwnd != self._hwnd:     # từ sảnh vào trận có thể mở cửa sổ mới
            self._hwnd = self.backend.hwnd
            self.backend.align()
        ready, start = learner.ready, time.perf_counter()
        going = self.session.look()
        self._watch_speed(time.perf_counter() - start)
        while self._undo:
            self._undo -= 1
            learner.undo()
        if learner.ready and not ready:
            self.listener.entering = False
            self._calibrate()
        elif (not learner.ready and learner.pressed and not (self._slow or self._postpone)
              and self.now() - learner.pressed[0].at > 1.6):
            # Đọc chữ trên nút tốn sức hơn nhìn HUD nhiều: chỉ làm khi máy theo kịp, không thì để dành tới lúc dừng ghi.
            start = time.perf_counter()
            learner.read_button()
            self._postpone = time.perf_counter() - start > self.SLOW
        self.notify("view", (learner.track.wave, learner.track.left(self.now()), learner.view))
        if self.now() - self._shown_at > .5:
            steps, self._shown_at = learner.steps(), self.now()
            if steps != self._shown:
                self._shown = steps
                self.notify("steps", steps)
        return going

    def _watch_speed(self, took):
        """Máy chậm tới mức dễ ghi sót thì báo ngay, đừng để người chơi chơi hết trận mới biết."""
        limit = self.SLOW / 2 if self.session.learner.ready else self.SLOW
        self._slow = self._slow + 1 if took > limit else 0
        if (self._slow >= 2 or took > 3 * limit) and self.now() - self._warned > 30:
            self._warned = self.now()
            self.notify("odd", f"MÁY QUÁ CHẬM: mỗi lần nhìn màn hình mất {took:.1f} giây nên dễ ghi sót. Hãy tắt bớt ứng "
                               "dụng (quay màn hình, trình duyệt) hoặc giảm đồ hoạ Roblox rồi ghi lại.")

    # ---------------------------------------------------------------- camera
    def _calibrate(self):
        """Đưa camera về góc chuẩn trước khi người chơi bắt đầu, để mọi chỗ click đều quy về cùng một góc nhìn."""
        cfg, learner = self.macro["camera"], self.session.learner
        if cfg["pitch"] == cfg["zoom"] == "none" and not cfg["reference"]:
            return      # người dùng không muốn macro đụng vào camera
        self.notify("log", "Đã vào trận. Đang căn camera, đừng chạm chuột và phím trong vài giây…")
        self.listener.end()     # thao tác của chính ứng dụng thì không ghi
        known = bool(cfg["reference"])
        if known and self._play().error and not self._halt.is_set():
            self.notify("log", "Góc chuẩn đã lưu không khớp bản đồ này, chụp góc chuẩn mới.")
            known = False
        if not known and not self._halt.is_set():
            player = self._play(snapshot=True)
            self.camera = player.snapshot
            if self.camera:
                self.session.use_camera({**cfg, **self.camera})
            elif not self._halt.is_set():
                learner.locator = None
                self.notify("odd", f"Chưa căn được camera ({player.error}). Vẫn ghi tiếp, nhưng đừng xoay hay zoom "
                                   "camera trong trận này.")
        if self._halt.is_set():
            return
        self.listener.begin()
        learner.opened = self.now()
        self.notify("ready", None)

    def _play(self, **options) -> Player:
        macro = copy.deepcopy(self.macro)
        macro.update(intro=[], tasks=[], steps=[model.new_step("camera", on_fail="stop", delay=0)])
        macro["camera"]["load_wait"] = 0    # không khớp thì chụp góc mới luôn, đừng bắt người chơi đợi
        self._player = Player(macro, self.backend, {**self.settings, "retries": 0}, Options(**options), clock=self.clock)
        if self._halt.is_set():
            self._player.stop()
        self._player.run()
        player, self._player = self._player, None
        return player

    # ---------------------------------------------------------------- kết quả
    def result(self) -> tuple[list, list]:
        """(các bước vào trận, các bước trong trận). Gọi một lần, sau khi đã dừng."""
        before, during = self.session.learner.finish()
        if during and (self.camera or self.macro["camera"]["reference"]):
            during.insert(0, model.new_step("camera", delay=0))
        return before, during

    def summary(self, steps) -> str:
        """Tóm tắt những gì đã hiểu được từ trận vừa ghi."""
        kinds = Counter(s["type"] for s in steps)
        towers = Counter(s["tower"].split(" #")[0] for s in steps if s["type"] == "place")
        parts = [f"{kinds[k]} {label}" for k, label in (
            ("place", "lần đặt trụ"), ("upgrade", "lần nâng cấp"), ("target", "lần đổi chế độ ngắm"),
            ("ability", "lần dùng kỹ năng"), ("sell", "lần bán"), ("skip", "lần skip wave")) if kinds[k]]
        text = ", ".join(parts) or "không có thao tác nào với trụ"
        if towers:
            text += f". Trụ đã dùng: {', '.join(f'{k} ×{n}' for k, n in towers.items())}"
        unsure = sum(s["note"].startswith(REVIEW) for s in steps)
        if unsure:
            text += f". Có {unsure} bước chưa chắc, tìm chữ “Xem lại” ở cột Ghi chú"
        result = {"win": "Trận THẮNG", "lose": "Trận này THUA, nên ghi lại một trận thắng"}
        return f"{result.get(self.session.scene.kind, 'Đã ghi')}: {text}."
