"""Chuẩn hoá camera: đưa về góc nhìn từ trên xuống, đo lại bằng hình ảnh, sửa tới khi khớp.

Nguyên tắc: không tin vào "kéo N pixel thì xoay bao nhiêu độ", vì con số đó phụ thuộc độ nhạy chuột,
FPS và độ trễ. Góc dọc và zoom được đẩy tới giới hạn của game (không đi quá được nữa); hướng ngang
không có giới hạn nên được đo bằng hình rồi chỉnh dần; phần lệch còn lại được bù vào toạ độ trụ.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from . import vision

STILL = 3.0          # chênh lệch trung bình giữa hai khung hình (0-255) được coi là đứng yên
MIN_INLIERS = 20     # số điểm khớp tối thiểu để tin kết quả đo
MIN_FEATURES = 80    # ảnh chuẩn ít chi tiết hơn mức này thì không đủ để nhận lại góc nhìn


def small(img: np.ndarray) -> np.ndarray:
    return cv2.GaussianBlur(cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (160, 90),
                                       interpolation=cv2.INTER_AREA), (3, 3), 0)


def motion(a: np.ndarray, b: np.ndarray) -> float:
    return float(cv2.absdiff(small(a), small(b)).mean())


@dataclass
class Pose:
    """Góc nhìn hiện tại so với ảnh chuẩn. matrix đưa toạ độ trên ảnh chuẩn sang ảnh hiện tại."""
    matrix: np.ndarray
    inliers: int
    size: tuple

    @property
    def angle(self) -> float:
        return math.degrees(math.atan2(self.matrix[1, 0], self.matrix[0, 0]))

    @property
    def scale(self) -> float:
        return math.hypot(self.matrix[0, 0], self.matrix[1, 0])

    @property
    def shift(self) -> tuple[float, float]:
        """Tâm màn hình của ảnh chuẩn giờ nằm lệch bao nhiêu pixel."""
        cx, cy = self.size[0] / 2, self.size[1] / 2
        x, y = self.map(cx, cy)
        return x - cx, y - cy

    def map(self, x, y) -> tuple[float, float]:
        m = self.matrix
        return m[0, 0] * x + m[0, 1] * y + m[0, 2], m[1, 0] * x + m[1, 1] * y + m[1, 2]

    def good(self) -> bool:
        """Đủ gần góc chuẩn để bù bằng phép tính; xa hơn thì phải chỉnh lại camera."""
        return (abs(self.angle) <= 2 and abs(self.scale - 1) <= 0.04
                and math.hypot(*self.shift) <= 0.15 * self.size[0])

    def __str__(self):
        return (f"xoay {self.angle:+.1f}°, zoom {self.scale:.0%}, lệch ({self.shift[0]:+.0f}, "
                f"{self.shift[1]:+.0f}) px")


def ui_mask(before: np.ndarray, after: np.ndarray) -> np.ndarray:
    """Phần không đổi khi camera xoay và zoom chính là UI (255 = UI), phải bỏ ra khỏi phép đo.

    Nếu không, UI luôn nằm yên sẽ "chứng minh" rằng camera chưa hề lệch.
    """
    same = cv2.absdiff(before, after).max(axis=2) < 25
    # Chỉ tính nét vẽ (chữ, viền nút) có ở cả hai ảnh; mảng đất một màu trùng nhau là ngẫu nhiên.
    edges = [cv2.dilate(cv2.Canny(cv2.cvtColor(i, cv2.COLOR_BGR2GRAY), 60, 150), np.ones((3, 3), np.uint8)) > 0
             for i in (before, after)]
    strokes = (same & edges[0] & edges[1]).astype(np.uint8) * 255
    strokes = cv2.morphologyEx(strokes, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    return cv2.resize(cv2.dilate(strokes, np.ones((17, 17), np.uint8)), (320, 180), interpolation=cv2.INTER_NEAREST)


class View:
    """Ảnh một góc nhìn kèm các điểm đặc trưng để so với ảnh khác."""
    _orb = None

    def __init__(self, img: np.ndarray, mask: np.ndarray | None = None):
        if View._orb is None:
            View._orb = cv2.ORB_create(1500, fastThreshold=8)
        h, w = img.shape[:2]
        allowed = np.zeros((h, w), np.uint8)
        allowed[int(h * .1):int(h * .86), int(w * .04):int(w * .96)] = 255  # mép màn hình luôn nhiều UI
        if mask is not None:
            allowed[cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST) > 0] = 0
        self.size = (w, h)
        self.points, self.codes = View._orb.detectAndCompute(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), allowed)

    def locate(self, other: View) -> Pose | None:
        """Góc nhìn của `other` so với ảnh này, None nếu không nhận ra."""
        if self.codes is None or other.codes is None or len(other.codes) < 2 or len(self.codes) < 2:
            return None
        pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(self.codes, other.codes, k=2)
        good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < 0.8 * p[1].distance]
        if len(good) < MIN_INLIERS:
            return None
        src = np.float32([self.points[m.queryIdx].pt for m in good])
        dst = np.float32([other.points[m.trainIdx].pt for m in good])
        cv2.setRNGSeed(7)
        matrix, used = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=5,
                                                   maxIters=3000, confidence=0.995)
        inliers = int(used.sum()) if matrix is not None else 0
        if inliers < MIN_INLIERS or inliers < 0.2 * len(good):
            return None
        # Bản đồ thật khớp ở nhiều nơi; một cụm chữ UI sót lại chỉ khớp ở một góc.
        for side in (src, dst):
            cells = {(int(x * 6 / self.size[0]), int(y * 4 / self.size[1])) for x, y in side[used.ravel() > 0]}
            if len(cells) < 6:
                return None
        pose = Pose(matrix, inliers, self.size)
        return pose if 0.3 < pose.scale < 3 else None


def _wrap(angle: float) -> float:
    return (angle + 180) % 360 - 180


class Calibrator:
    """Điều khiển và theo dõi camera trong một ván. `player` lo việc chụp hình, gửi input, chờ và ghi log."""

    BURST = 400            # số pixel kéo mỗi nhịp khi đẩy góc dọc tới giới hạn
    GUARD_EVERY = 1.5      # không đo lại camera dày hơn mức này (giây)

    def __init__(self, player):
        self.p, self.cfg = player, player.macro["camera"]
        picture, mask = (vision.decode_image(self.cfg[k]) for k in ("reference", "ui_mask"))
        self.mask = None if mask is None else mask[:, :, 0]
        self.reference = None if picture is None else View(picture, self.mask)
        self.pose: Pose | None = None     # góc nhìn hiện tại, None = dùng nguyên toạ độ đã ghi
        self.live = None                  # (View, Pose) lần khớp gần nhất, dùng khi bản đồ đã kín trụ
        self.gain = None                  # độ xoay ngang trên mỗi pixel, đo tại chỗ
        self.flip = 1                     # -1 nếu phát hiện game đang đảo trục dọc
        self.lag = 0.1                    # thời gian từ lúc gửi input tới khi hình đổi
        self.ran, self.resets, self.next_guard = False, 0, 0.0

    # ---------------------------------------------------------------- toạ độ
    def spot(self, x, y) -> tuple[int, int]:
        if self.pose is None:
            return x, y
        x, y = self.pose.map(x, y)
        return round(x), round(y)

    def measure(self) -> Pose | None:
        view = View(self.p._frame(), self.mask)
        pose = self.reference.locate(view)
        if pose is None and self.live:
            step = self.live[0].locate(view)
            if step:  # ghép hai phép biến đổi: ảnh chuẩn -> lần khớp gần nhất -> hiện tại
                full = np.vstack([step.matrix, [0, 0, 1]]) @ np.vstack([self.live[1].matrix, [0, 0, 1]])
                pose = Pose(full[:2], step.inliers, step.size)
        if pose and pose.good() and pose.inliers >= 2 * MIN_INLIERS:
            self.live = (view, pose)
        return pose

    # ---------------------------------------------------------------- chờ theo hình, không chờ theo giây
    def settle(self, hold=0.3, timeout=3.0) -> np.ndarray:
        """Chờ hình đứng yên liên tục `hold` giây, trả về khung hình cuối."""
        now = self.p.clock.now
        last, start, calm = self.p._frame(), now(), now()
        while now() - calm < hold and now() - start < timeout:
            self.p._sleep(0.06)
            img = self.p._frame()
            if motion(last, img) >= STILL:
                calm = now()
            last = img
        return last

    def _act(self, action, probe=False) -> bool:
        """Gửi input rồi chờ game phản ứng xong. Trả về hình có đổi hay không."""
        now = self.p.clock.now
        before = self.p._frame()
        action()
        start, limit = now(), 1.0 if probe else max(0.15, 2 * self.lag)
        while now() - start < limit:
            self.p._sleep(0.03)
            if motion(before, self.p._frame()) >= 2:
                self.lag = max(0.05, min(1.0, 0.5 * self.lag + 0.5 * (now() - start)))
                self.settle(hold=max(0.12, 1.5 * self.lag), timeout=1.5)
                return True
        return False

    def _saturate(self, action, most=30):
        """Lặp tới khi input không còn làm hình đổi: đã chạm giới hạn của game."""
        idle = 0
        for i in range(most):
            idle = 0 if self._act(action, probe=i == 0) else idle + 1
            if idle >= 2:
                return

    def _drag(self, dx, dy):
        """Giữ chuột phải và kéo tương đối, chia nhỏ để không mất input khi FPS thấp."""
        game, p = self.p.game, self.p
        p._ready()
        game.move(game.ref[0] // 2, game.ref[1] // 2)
        p._sleep(0.03)
        p._button("right", True)
        p._sleep(0.05)
        parts = max(1, math.ceil(max(abs(dx), abs(dy)) / 40))
        for i in range(parts):
            game.nudge(round(dx * (i + 1) / parts) - round(dx * i / parts),
                       round(dy * (i + 1) / parts) - round(dy * i / parts))
            p._sleep(0.01)
        p._sleep(0.03 + self.lag)  # nhả sớm hơn độ trễ thì game có thể bỏ mất đoạn cuối
        p._button("right", False)

    def _zoom(self, notches):
        game, p = self.p.game, self.p
        p._ready()
        game.move(game.ref[0] // 2, game.ref[1] // 2)
        for _ in range(abs(notches)):
            game.scroll(1 if notches > 0 else -1)
            p._sleep(0.04)

    # ---------------------------------------------------------------- chuỗi chuẩn hoá
    def _sequence(self):
        """Góc dọc trước, zoom sau: camera thấp mà thu nhỏ thì hay vướng vật cản trên bản đồ."""
        cfg = self.cfg
        down = {"down": 1, "up": -1, "none": 0}[cfg["pitch"]] * self.flip
        if down:
            self._saturate(lambda: self._drag(0, self.BURST * down))
        if cfg["zoom"] == "wheel":
            self._saturate(lambda: self._zoom(-5))
        elif cfg["zoom"] == "key":
            self._saturate(lambda: self.p._press("o", 0.4))
        if cfg["zoom_in"]:  # đi từ giới hạn nên số nấc luôn cho cùng một độ cao
            self._act(lambda: self._zoom(cfg["zoom_in"]))
        self.settle()

    def _turn(self, pose: Pose, dx: int) -> Pose | None:
        """Xoay ngang dx pixel rồi cập nhật độ nhạy đo được."""
        self._act(lambda: self._drag(dx, 0), probe=True)
        self.settle()
        after = self.measure()
        if after:
            turned = _wrap(after.angle - pose.angle)
            if self.gain:  # vòng xoay lớn: chọn số vòng gần với dự đoán nhất
                turned += 360 * round((self.gain * dx - turned) / 360)
            if abs(turned) > 1:
                self.gain = turned / dx
        return after

    def _align_yaw(self) -> Pose | None:
        pose = self.measure()
        for _ in range(10):  # xoay lệch quá nhiều có thể chưa nhận ra bản đồ: xoay dần để tìm
            if pose:
                break
            self._act(lambda: self._drag(120, 0))
            self.settle()
            pose = self.measure()
        for _ in range(8):
            if pose is None or abs(pose.angle) <= 0.6:
                break
            if self.gain is None:
                for dx in (20, 120):  # độ nhạy rất thấp thì 20 px chưa đủ để đo
                    pose = self._turn(pose, dx)
                    if pose is None or self.gain:
                        break
                if self.gain is None:
                    break  # game không cho xoay ngang
                continue
            dx = round(-pose.angle / self.gain)
            if dx == 0:
                break  # lệch ít hơn một pixel chuột, phần này bù bằng phép tính
            pose = self._turn(pose, max(-4000, min(4000, dx)))
        return pose

    def _confirm(self) -> Pose | None:
        """Hai lần đo cách nhau phải cùng kết quả thì mới tin là camera đã yên."""
        first = self.measure()
        self.p._sleep(0.25)
        second = self.measure()
        if not (first and second and first.good() and second.good()):
            return None
        return second if math.dist(first.shift, second.shift) <= 3 else None

    def run(self, patience=None) -> bool:
        """Đưa camera về góc chuẩn. True nếu đã xác nhận (hoặc không có ảnh chuẩn để so)."""
        now = self.p.clock.now
        patience = self.cfg["load_wait"] if patience is None else patience
        start, attempt, self.ran = now(), 0, True
        while True:
            self.settle(hold=1.0, timeout=max(3.0, patience - (now() - start)))  # map đang tải, nhân vật đang rơi
            self._sequence()
            if self.reference is None:
                return True
            pose = self._align_yaw() and self._confirm()
            if pose:
                self.pose = pose
                self.next_guard = now() + self.GUARD_EVERY
                self.p.log(f"Camera đã đúng góc chuẩn: {pose}.")
                return True
            attempt += 1
            if attempt > self.p.settings["retries"] and now() - start >= patience:
                return False
            seen = self.measure()
            self.p.log(f"Camera chưa đúng góc chuẩn ({seen or 'không nhận ra bản đồ'}), làm lại lần {attempt}.")
            if seen is None:
                self.flip = -self.flip  # có thể cài đặt game đang đảo trục dọc
            self.p._sleep(1.0)

    # ---------------------------------------------------------------- canh chừng trong ván
    def guard(self, force=False) -> bool:
        """Gọi trước khi đặt/nâng trụ. Trả về False nếu không chắc camera đang đúng."""
        now = self.p.clock.now
        if not self.ran or self.reference is None or not self.cfg["guard"] and not force:
            return True
        if not force and now() < self.next_guard:
            return True
        self.next_guard = now() + self.GUARD_EVERY
        for wait in (0.5, 0.5, 0):  # hiệu ứng nổ hay bảng UI che tạm thời thì đo lại sẽ qua
            pose = self.measure()
            if pose and pose.good():
                self.pose = pose
                return True
            self.p._sleep(wait)
        return self.reset(f"Camera bị lệch ({pose or 'không nhận ra bản đồ'})")

    def reset(self, why: str) -> bool:
        now = self.p.clock.now
        if self.resets >= self.cfg["max_resets"]:
            if self.resets == self.cfg["max_resets"]:
                self.p.log(f"{why}. Đã hết {self.resets} lượt căn lại của ván này, chạy tiếp theo góc cũ.")
                self.resets += 1
            self.next_guard = now() + 30
            return False
        self.resets += 1
        self.p.log(f"{why}, đang căn lại ({self.resets}/{self.cfg['max_resets']}).")
        if self.run(patience=0):
            return True
        self.p.log("Căn lại chưa được, sẽ thử lại sau.")
        self.next_guard = now() + 10
        return False

    def snapshot(self) -> dict:
        """Chạy chuỗi chuẩn hoá và trả về ảnh chuẩn + mặt nạ UI để lưu vào macro."""
        self.settle(hold=1.0, timeout=10)
        # Hất camera lên trước: cần một góc nhìn khác hẳn để tách UI ra khỏi bản đồ.
        down = -1 if self.cfg["pitch"] == "up" else 1
        self._act(lambda: self._drag(0, -500 * down), probe=True)
        self._act(lambda: self._zoom(4), probe=True)
        before = self.settle()
        self._sequence()
        after = self.p._frame()
        if motion(before, after) < 2 * STILL:
            raise RuntimeError("camera không phản hồi khi kéo chuột phải và lăn chuột")
        mask = ui_mask(before, after)
        if len(View(after, mask).points) < MIN_FEATURES:
            raise RuntimeError("góc nhìn có quá ít chi tiết để nhận lại, hãy phóng to bớt")
        return {"reference": vision.encode_photo(after, 88), "ui_mask": vision.encode_image(mask)}
