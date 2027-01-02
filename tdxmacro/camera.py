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

from . import compass, vision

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
    """Góc nhìn hiện tại so với ảnh chuẩn. matrix (3x3) đưa toạ độ trên ảnh chuẩn sang ảnh hiện tại."""
    matrix: np.ndarray
    inliers: int
    size: tuple
    lean: float = 0.0       # độ nghiêng của camera, xem _flatten
    stretch: float = 1.0    # khung hình đang bị bóp ngang bao nhiêu lần, xem unstretch

    def _local(self) -> np.ndarray:
        """Phép xoay + co giãn ngay giữa màn hình, đã bỏ phần méo do camera nghiêng."""
        cx, cy = self.size[0] / 2, self.size[1] / 2
        flat = _flatten(self.lean, self.size)
        m = flat @ self.matrix @ np.linalg.inv(flat)
        (x0, y0), (x1, y1), (x2, y2) = (_project(m, x, y) for x, y in ((cx, cy), (cx + 1, cy), (cx, cy + 1)))
        return np.array([[x1 - x0, x2 - x0], [y1 - y0, y2 - y0]])

    @property
    def angle(self) -> float:
        m = self._local()
        return math.degrees(math.atan2(m[1, 0], m[0, 0]))

    @property
    def scale(self) -> float:
        return math.sqrt(abs(np.linalg.det(self._local())))

    @property
    def shift(self) -> tuple[float, float]:
        """Tâm màn hình của ảnh chuẩn giờ nằm lệch bao nhiêu pixel."""
        cx, cy = self.size[0] / 2, self.size[1] / 2
        x, y = self.map(cx, cy)
        return x - cx, y - cy

    def map(self, x, y, height=0.0, offset=(0, 0)) -> tuple[float, float]:
        """Điểm (x, y) của ảnh chuẩn đang hiện ở đâu. height: độ cao của chỗ đó, offset: nhích thêm vài pixel."""
        x, y = compass.project(compass.lifted(self.matrix, height, self.reference), x, y)
        middle = self.size[0] / 2
        return middle + (x + offset[0] - middle) / self.stretch, y + offset[1]

    @property
    def reference(self) -> compass.Camera:
        """Camera đã chụp ảnh chuẩn. Ống kính rộng hay hẹp suy ra từ độ nghiêng đo được, không đo được thì là 70 độ."""
        if not 1e-4 < self.lean < 7e-4:
            return compass.Camera()
        pitch = math.radians(compass.Camera.pitch)
        return compass.Camera(fov=math.degrees(2 * math.atan(self.size[1] / 2 * self.lean * math.tan(pitch))))

    def unmap(self, x, y) -> tuple[float, float]:
        """Ngược lại: điểm trên màn hình hiện tại nằm ở đâu trên ảnh chuẩn."""
        middle = self.size[0] / 2
        return _project(np.linalg.inv(self.matrix), middle + (x - middle) * self.stretch, y)

    def good(self) -> bool:
        """Đúng hướng và độ cao của góc chuẩn. Lệch ngang dọc do nhân vật đứng chỗ khác thì bù được hết bằng phép tính."""
        return abs(self.angle) <= 2 and abs(self.scale - 1) <= 0.04

    def __str__(self):
        return (f"xoay {self.angle:+.1f}°, zoom {self.scale:.0%}, lệch ({self.shift[0]:+.0f}, "
                f"{self.shift[1]:+.0f}) px")


def _project(m, x, y) -> tuple[float, float]:
    u, v, w = m @ (x, y, 1.0)
    return float(u / w), float(v / w)


def unstretch(img: np.ndarray, stretch: float) -> np.ndarray:
    """Khung hình luôn bị ép về cỡ chuẩn, nên cửa sổ không phải 16:9 (toàn màn hình trên laptop 16:10, màn hình siêu rộng)
    thì hình bị bóp ngang. Trả lại đúng tỉ lệ, giữ nguyên giữa màn hình, cắt bớt hoặc kéo dài hai mép cho đủ bề rộng.
    """
    if abs(stretch - 1) < .002:
        return img
    h, w = img.shape[:2]
    return cv2.warpAffine(img, np.float32([[stretch, 0, w / 2 * (1 - stretch)], [0, 1, 0]]), (w, h),
                          borderMode=cv2.BORDER_REPLICATE)


def to_standard(img: np.ndarray, size=compass.REF) -> np.ndarray:
    """Đưa ảnh chụp game cỡ bất kỳ về cỡ chuẩn theo đúng cách Roblox co giãn: giữ tâm và chiều cao, dư hay thiếu ở hai bên."""
    h, w = img.shape[:2]
    return unstretch(cv2.resize(img, size, interpolation=cv2.INTER_AREA), w / h / (size[0] / size[1]))


def _flatten(lean: float, size) -> np.ndarray:
    """Phép chiếu nắn ảnh về như nhìn thẳng đứng xuống đất.

    Roblox chỉ cho cúi camera tới 80 độ nên phần dưới màn hình luôn gần hơn phần trên một chút. Nắn xong thì
    đi lại, xoay ngang và zoom chỉ còn là tịnh tiến, xoay và co giãn.
    """
    cx, cy = size[0] / 2, size[1] / 2
    move = np.array([[1, 0, -cx], [0, 1, -cy], [0, 0, 1.0]])
    return np.linalg.inv(move) @ np.array([[1, 0, 0], [0, 1, 0], [0, lean, 1.0]]) @ move


def _fit_level(src, dst, size):
    """Ma trận src -> dst khi camera giữ nguyên góc dọc: (ma trận, mặt nạ điểm khớp, độ nghiêng), None nếu không có."""
    def flat(points, lean):
        return cv2.perspectiveTransform(points[:, None], _flatten(lean, size))[:, 0]

    def fit(lean, reach):
        m, used = cv2.estimateAffinePartial2D(flat(src, lean), flat(dst, lean), method=cv2.RANSAC,
                                              ransacReprojThreshold=reach, maxIters=3000, confidence=0.995)
        return (0, None, None, lean) if m is None else (int(used.sum()), m, used, lean)
    count, m, used, lean = max((fit(v, 5) for v in (0, 2e-4, 4e-4)), key=lambda r: r[0])
    if not count:
        return None
    # Độ nghiêng phụ thuộc góc nhìn rộng hay hẹp của game: lấy giá trị làm các điểm khớp sát nhất.
    keep, errors = used.ravel() > 0, []
    for lean in np.arange(0, 7e-4, 2e-5):
        a, b = (flat(p[keep], lean) @ (1, 1j) for p in (src, dst))
        a, b = a - a.mean(), b - b.mean()
        errors.append((float(np.abs(b - (np.vdot(a, b) / max(np.vdot(a, a).real, 1e-9)) * a).mean()), lean))
    better = fit(min(errors)[1], 4)
    if better[0] >= .8 * count:
        count, m, used, lean = better
    bend = _flatten(lean, size)
    m = np.linalg.inv(bend) @ np.vstack([m, [0, 0, 1]]) @ bend
    return m / m[2, 2], used, lean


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


def _even(gray: np.ndarray, reach: int) -> np.ndarray:
    """San đều sáng tối theo từng vùng: map của TDX lúc mới mở thì tối rồi đèn mới bật, có sương và đèn chớp, nhưng nét của
    nhà cửa, thùng hàng thì vẫn vậy.
    """
    gray = gray.astype(np.float32)
    mean = cv2.blur(gray, (reach, reach))
    spread = np.sqrt(np.maximum(cv2.blur(gray * gray, (reach, reach)) - mean * mean, 0))
    return np.clip(128 + 48 * (gray - mean) / (spread + 4), 0, 255).astype(np.uint8)


class View:
    """Ảnh một góc nhìn kèm các điểm đặc trưng để so với ảnh khác.

    Dò bằng hai cách rồi gộp lại, vì mỗi cách hỏng ở một chỗ: ORB chịu được camera nghiêng, zoom, đi xa nhưng map đổi ánh
    sáng là mất dấu; AKAZE trên ảnh đã san sáng thì ngược lại.
    """
    # AKAZE: (cỡ ảnh để dò, độ nhạy, bề rộng vùng san sáng). Dò kỹ chậm gấp ba, để dành cho lúc dò nhanh không ra.
    QUICK, FINE = (.5, 4e-4, 33), (1, 1e-3, 61)
    MOST = 3000         # số điểm giữ lại của mỗi cách

    def __init__(self, img: np.ndarray, mask: np.ndarray | None = None, hide=None):
        """mask: phần UI cố định. hide: (x, y, rộng, cao) của bảng trụ đang mở."""
        h, w = img.shape[:2]
        allowed = np.zeros((h, w), np.uint8)
        allowed[int(h * .1):int(h * .86), int(w * .04):int(w * .96)] = 255  # mép màn hình luôn nhiều UI
        if mask is not None:
            allowed[cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST) > 0] = 0
        if hide:
            x, y, wide, tall = hide
            allowed[max(0, y - 8):y + tall + 8, max(0, x - 8):x + wide + 8] = 0
        self.size, self._gray, self._allowed = (w, h), cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), allowed
        self._found = {}

    def _look(self, detector, scale=1.0, reach=0) -> tuple[np.ndarray, np.ndarray]:
        size = tuple(round(n * scale) for n in self.size)
        gray = cv2.resize(self._gray, size, interpolation=cv2.INTER_AREA)
        points, codes = detector.detectAndCompute(_even(gray, reach) if reach else gray,
                                                  cv2.resize(self._allowed, size, interpolation=cv2.INTER_NEAREST))
        best = np.argsort([-p.response for p in points])[:self.MOST]
        spots = np.float32([points[i].pt for i in best]).reshape(-1, 2)
        return (spots + .5) / scale - .5, codes if codes is None else codes[best]

    def features(self, fine=False) -> tuple:
        """Mỗi cách dò cho một cặp (toạ độ các điểm đặc trưng, mã của chúng)."""
        if fine not in self._found:
            orb = self._found[not fine][0] if self._found else self._look(cv2.ORB_create(1500, fastThreshold=8))
            scale, threshold, reach = self.FINE if fine else self.QUICK
            self._found[fine] = orb, self._look(cv2.AKAZE_create(threshold=threshold), scale, reach)
        return self._found[fine]

    @property
    def detail(self) -> int:
        """Ảnh có bao nhiêu điểm để bám vào."""
        return sum(len(spots) for spots, _ in self.features())

    def locate(self, other: View, tilt=False, fine=False) -> Pose | None:
        """Góc nhìn của `other` so với ảnh này, None nếu không nhận ra. tilt: chấp nhận cả khi góc dọc khác nhau."""
        src, dst = [], []
        for (mine, codes), (theirs, others) in zip(self.features(fine), other.features(fine)):
            if min(len(mine), len(theirs)) < 2:
                continue
            for near in cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(codes, others, k=2):
                if len(near) == 2 and near[0].distance < 0.8 * near[1].distance:
                    src.append(mine[near[0].queryIdx])
                    dst.append(theirs[near[0].trainIdx])
        if len(src) < MIN_INLIERS:
            return None
        src, dst = np.float32(src), np.float32(dst)
        cv2.setRNGSeed(7)
        found = _fit_level(src, dst, self.size)
        matrix, used, lean = found or (None, None, 0.0)
        inliers = int(used.sum()) if found else 0
        if tilt:
            full, kept = cv2.findHomography(src, dst, cv2.RANSAC, 4, maxIters=3000, confidence=0.995)
            # Góc dọc khác nhau thì cần phép chiếu đầy đủ; chỉ dùng khi nó giải thích được thêm hẳn nhiều điểm.
            if full is not None and kept.sum() > 1.25 * inliers + 10:
                matrix, used, inliers, lean = full / full[2, 2], kept, int(kept.sum()), 0.0
        if inliers < MIN_INLIERS or inliers < 0.2 * len(src):
            return None
        # Bản đồ thật khớp ở nhiều nơi; một cụm chữ UI sót lại chỉ khớp ở một góc.
        for side in (src, dst):
            cells = {(int(x * 6 / self.size[0]), int(y * 4 / self.size[1])) for x, y in side[used.ravel() > 0]}
            if len(cells) < 6:
                return None
        pose = Pose(matrix, inliers, self.size, lean)
        return pose if 0.3 < pose.scale < 3 else None


class Locator:
    """Biết góc nhìn hiện tại so với ảnh chuẩn, kể cả khi đã đi xa tới mức hai ảnh không còn điểm chung.

    Trên đường đi, nó ghi nhớ vài góc nhìn làm mốc. Ảnh mới chỉ cần khớp với một mốc bất kỳ, và quay lại
    chỗ cũ thì khớp lại mốc cũ nên sai số không cộng dồn mãi.
    """
    MOST = 40       # số mốc giữ lại

    def __init__(self, reference: View, mask=None, tilt=False):
        self.mask, self.tilt = mask, tilt
        self.marks = [(reference, np.eye(3), MIN_FEATURES)]     # (góc nhìn, ma trận từ ảnh chuẩn, độ khớp ban đầu)
        self.last = 0       # mốc khớp lần trước
        self.lost = 0       # số lần liên tiếp không khớp mốc nào
        self.pose: Pose | None = None

    def measure(self, img: np.ndarray, hide=None, stretch=1.0) -> Pose | None:
        """hide: (x, y, rộng, cao) của bảng trụ đang mở. stretch: backend.stretch lúc chụp khung hình này."""
        if hide:
            middle = img.shape[1] / 2
            hide = (round(middle + (hide[0] - middle) * stretch), hide[1], round(hide[2] * stretch), hide[3])
        view = View(unstretch(img, stretch), self.mask, hide)
        recent = list(range(len(self.marks) - 1, 0, -1))
        skip = 4 * self.lost % max(1, len(recent))      # đang lạc thì mỗi lần thử sang một nhóm mốc khác
        tries = [(i, False) for i in list(dict.fromkeys((0, self.last, *recent[skip:], *recent[:skip])))[:6]]
        if self.lost % 4 == 0:      # map vừa bật đèn hay đổi trời thì phải dò kỹ mới ra; lạc hẳn thì lâu lâu mới dò một lần
            tries += [(i, True) for i, _ in tries[:2]]
        for i, fine in tries:
            mark, base, usual = self.marks[i]
            step = mark.locate(view, self.tilt, fine)
            if step is None:
                continue
            matrix, self.lost = step.matrix @ base, 0
            self.pose = Pose(matrix / matrix[2, 2], step.inliers, step.size, step.lean, stretch)
            self.last = i
            # Khớp còn ít: bản đồ đã nhiều trụ hơn, hoặc camera đã đi khá xa mốc này. Đặt mốc mới tại đây.
            if 2 * MIN_INLIERS <= step.inliers < 0.5 * usual:
                self.last = len(self.marks)
                self.marks.append((view, self.pose.matrix, min(view.detail * .6, 2 * step.inliers)))
                if len(self.marks) > self.MOST:
                    del self.marks[1]
                    self.last -= 1
            elif step.inliers > usual:
                self.marks[i] = (mark, base, step.inliers)
            return self.pose
        self.lost += 1
        return None


def between_pictures(old, old_mask, new, new_mask) -> np.ndarray | None:
    """Ma trận đưa điểm trên ảnh chuẩn cũ sang ảnh chuẩn mới, None nếu hai ảnh không phải cùng một bản đồ.

    Nhờ vậy chụp lại map ở góc khác, hay lấy ảnh của người khác, thì các điểm đã chấm vẫn nằm đúng chỗ trên bản đồ.
    """
    if old.shape != new.shape:
        return None
    masks = [None if mask is None else mask[:, :, 0] for mask in (old_mask, new_mask)]
    tries = [masks]
    if any(mask is None for mask in masks):     # ảnh mở từ file: nét nào nằm yên ở cả hai ảnh thì coi là HUD
        still = ui_mask(old, new)
        tries.insert(0, [still if mask is None else mask for mask in masks])
    for a, b in tries:
        before, after = View(old, a), View(new, b)
        pose = before.locate(after, tilt=True) or before.locate(after, tilt=True, fine=True)
        if pose is not None:
            return pose.matrix
    return None


def _wrap(angle: float) -> float:
    return (angle + 180) % 360 - 180


class Calibrator:
    """Điều khiển và theo dõi camera trong một ván. `player` lo việc chụp hình, gửi input, chờ và ghi log."""

    BURST = 400            # số pixel kéo mỗi nhịp khi đẩy góc dọc tới giới hạn
    GUARD_EVERY = 1.5      # không đo lại camera dày hơn mức này (giây)

    def __init__(self, player):
        self.p, self.cfg = player, player.macro["camera"]
        picture, mask = (vision.decode_image(self.cfg[k]) for k in ("reference", "ui_mask"))
        # Có phần để "Giữ nguyên" thì chuỗi chuẩn hoá không đưa camera về góc cũ được, nên đừng hất nó đi.
        self.fixed = "none" in (self.cfg["pitch"], self.cfg["zoom"])
        self.picture, self.mask = picture, None if mask is None else mask[:, :, 0]
        self.reference = None if picture is None else View(picture, self.mask)
        self.pose: Pose | None = None     # góc nhìn hiện tại, None = dùng nguyên toạ độ đã ghi
        self.locator = None
        self.gain = None                  # độ xoay ngang trên mỗi pixel, đo tại chỗ
        self.flip = 1                     # -1 nếu phát hiện game đang đảo trục dọc
        self.lag = 0.1                    # thời gian từ lúc gửi input tới khi hình đổi
        self.ran, self.resets, self.next_guard = False, 0, 0.0

    # ---------------------------------------------------------------- toạ độ
    def spot(self, x, y, height=0.0, offset=(0, 0)) -> tuple[int, int]:
        """Điểm (x, y) của ảnh chuẩn đang hiện ở đâu trên màn hình."""
        x, y = (x + offset[0], y + offset[1]) if self.pose is None else self.pose.map(x, y, height, offset)
        return round(x), round(y)

    def visible(self, x, y) -> bool:
        """Điểm này trên màn hình có click được không: trong khung hình và không nằm dưới HUD."""
        w, h = self.p.game.ref
        return compass.is_safe(x / w, y / h)

    def nearest(self, x, y) -> tuple[int, int]:
        """Chỗ click được gần điểm (x, y) của ảnh chuẩn nhất: dùng để ngắm kỹ năng, không dùng để đặt trụ."""
        x, y = self.spot(x, y)
        if self.pose is None:
            return x, y
        w, h = self.p.game.ref
        u, v = compass.nearest_safe(x / w, y / h)
        return round(u * w), round(v * h)

    def measure(self) -> Pose | None:
        if self.locator is None:
            self.locator = Locator(self.reference, self.mask)
        panel, img = self.p.view.panel, self.p._frame()
        return self.locator.measure(img, panel and panel.rect, self.p.game.stretch)

    def forget(self):
        """Ván mới: bản đồ trống trở lại, mọi mốc cũ đều bỏ."""
        self.pose = self.locator = None
        self.ran, self.resets = False, 0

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

    def _split_ui(self) -> tuple[np.ndarray, np.ndarray]:
        """Nhìn từ một góc khác hẳn rồi quay về góc chuẩn: phần đứng yên giữa hai ảnh là UI. (ảnh ở góc chuẩn, mặt nạ UI)"""
        if self.fixed:
            self._act(lambda: self._drag(300, 0), probe=True)
        else:
            down = -1 if self.cfg["pitch"] == "up" else 1
            self._act(lambda: self._drag(0, -500 * down), probe=True)
            self._act(lambda: self._zoom(4), probe=True)
        before = unstretch(self.settle(), self.p.game.stretch)
        if self.fixed:
            self._act(lambda: self._drag(-300, 0), probe=True)
        self._sequence()
        after = unstretch(self.p._frame(), self.p.game.stretch)
        if motion(before, after) < 2 * STILL:
            raise RuntimeError("camera không phản hồi khi kéo chuột phải và lăn chuột")
        return after, ui_mask(before, after)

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
            if self.reference is not None and self.mask is None and not self.fixed:
                try:        # ảnh bản đồ mở từ file, chưa biết đâu là UI
                    self.mask = self._split_ui()[1]
                    self.reference, self.locator = View(self.picture, self.mask), None
                except RuntimeError as e:
                    self.p.log(f"Chưa tách được HUD khỏi bản đồ: {e}.")
            else:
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

    def bring(self, where) -> bool:
        """Đi bộ tới khi một điểm vào hẳn trong khung hình. where() cho biết điểm đó đang hiện ở đâu.

        Vừa đi vừa đo nên không cần biết nhân vật chạy nhanh hay chậm.
        """
        w, h = self.p.game.ref
        speed, stuck = None, 0
        for _ in range(16):
            sx, sy = where()
            if self.visible(sx, sy) and (speed is None or .1 * w < sx < .9 * w and .2 * h < sy < .78 * h):
                return True
            # Cần kéo bản đồ bao nhiêu để điểm đó nằm gọn ở phần giữa màn hình.
            away = (sx - min(max(sx, .2 * w), .8 * w), sy - min(max(sy, .28 * h), .7 * h))
            axis = int(abs(away[1]) > abs(away[0]))
            if stuck and abs(away[1 - axis]) > 20:
                axis = 1 - axis     # vướng vật cản hướng này thì đi hướng kia trước
            key = ("ad", "ws")[axis][away[axis] > 0]
            hold = .3 if speed is None else min(max(abs(away[axis]) / speed, .08), 1.5)
            before = self.pose.shift
            self.p._ready()
            self.p._key(key, True)
            if stuck:
                self.p._press("space")
            self.p._sleep(hold)
            self.p._key(key, False)
            self.settle(hold=.15, timeout=1.5)
            pose = self.measure()
            if pose is None or not pose.good():
                return False
            self.pose, moved = pose, math.dist(before, pose.shift)
            stuck = stuck + 1 if moved < 40 * hold else 0
            if stuck > 3:
                return False
            if not stuck:
                speed = moved / hold
        return False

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
        after, mask = self._split_ui()
        if View(after, mask).detail < MIN_FEATURES:
            raise RuntimeError("góc nhìn có quá ít chi tiết để nhận lại, hãy phóng to bớt")
        return {"reference": vision.encode_photo(after, 88), "ui_mask": vision.encode_image(mask)}
