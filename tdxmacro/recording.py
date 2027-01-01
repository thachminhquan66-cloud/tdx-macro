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
            self.listener.begin()
            going = True
            while going and not self._halt.is_set():
                start = time.perf_counter()
                going = self.look()
                self._halt.wait(max(.02, self.EVERY - (time.perf_counter() - start)))
            if going:       # bấm dừng ngay sau thao tác cuối: nhìn thêm một lần để biết kết quả của nó
                self.session.look()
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
        ready = learner.ready
        going = self.session.look()
        while self._undo:
            self._undo -= 1
            learner.undo()
        if learner.ready and not ready:
            self._calibrate()
        self.notify("view", (learner.track.wave, learner.track.left(self.now()), learner.view))
        if self.now() - self._shown_at > .5:
            steps, self._shown_at = learner.steps(), self.now()
            if steps != self._shown:
                self._shown = steps
                self.notify("steps", steps)
        return going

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
