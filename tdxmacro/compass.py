"""Hệ quy chiếu của bản đồ: 8 hướng, toạ độ (u, v), và cách đổi (u, v) thành chỗ click trên màn hình.

Ba hệ toạ độ:
  (u, v)      0..1 trên ảnh bản đồ, gốc ở góc trên trái, không phụ thuộc độ phân giải
  ảnh chuẩn   pixel trên ảnh bản đồ cỡ REF; các bước trong macro lưu toạ độ này
  cửa sổ      pixel thật trong vùng vẽ của cửa sổ game

Ở đây chỉ có phép tính, không đụng gì tới game: góc camera lúc chơi do camera.py đo bằng hình ảnh.
Công thức và lý do nằm ở docs/waypoints.md.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

REF = (1280, 720)
ASPECT = REF[0] / REF[1]
DIRECTIONS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")

# Vùng an toàn theo tỉ lệ cửa sổ (trái, trên, phải, dưới). Ngoài SAFE là nút của Roblox và mép cửa sổ.
SAFE = (.01, .08, .99, .97)
HUD = ((.41, 0, .59, .17), (.17, .85, .83, 1))      # wave và nút skip; dãy ô trụ
SLIP = 4.0          # kẹp vào vùng an toàn mà dời quá chừng này pixel thì đã là chỗ khác, không được đặt trụ ở đó
NEAR = .05          # độ sâu nhỏ nhất khi chia, để không chia cho 0 với điểm nằm ngang hoặc sau lưng camera


# ---------------------------------------------------------------- 8 hướng
def direction(bearing: float) -> str:
    """Hướng gần nhất trong 8 hướng. Mỗi hướng rộng 45 độ: N là từ -22,5 tới 22,5."""
    return DIRECTIONS[math.floor((bearing % 360 + 22.5) / 45) % 8]


@dataclass(frozen=True)
class Compass:
    """La bàn đặt trên ảnh chuẩn. north: hướng Bắc lệch bao nhiêu độ, theo chiều kim đồng hồ, so với phía trên ảnh."""
    u: float = .5
    v: float = .5
    north: float = 0.0

    def polar(self, u, v) -> tuple[float, float]:
        """(góc phương vị từ hướng Bắc theo chiều kim đồng hồ, khoảng cách tính theo chiều cao ảnh) của một điểm.

        u và v có tỉ lệ khác nhau (1280 và 720 pixel) nên phải đưa về cùng đơn vị rồi mới tính góc.
        """
        dx, dy = (u - self.u) * ASPECT, v - self.v
        far = math.hypot(dx, dy)
        if far < 1e-9:      # ngay tại tâm thì không có hướng nào cả
            return 0.0, 0.0
        return (math.degrees(math.atan2(dx, -dy)) - self.north) % 360, far

    def point(self, bearing, distance) -> tuple[float, float]:
        """Ngược lại với polar."""
        angle = math.radians(bearing + self.north)
        return self.u + distance * math.sin(angle) / ASPECT, self.v - distance * math.cos(angle)


# ---------------------------------------------------------------- phép chiếu
@dataclass(frozen=True)
class Camera:
    """Camera kiểu Roblox: luôn nhìn vào một chỗ trên mặt đất và xoay quanh chỗ đó. Camera() là camera đã chụp ảnh chuẩn."""
    yaw: float = 0.0            # phía trên màn hình chỉ về hướng nào: độ, theo chiều kim đồng hồ từ hướng Bắc
    pitch: float = 80.0         # 90 là nhìn thẳng đứng xuống, Roblox chỉ cho tới 80
    zoom: float = 1.0           # so với ảnh chuẩn, 2 = nhìn gần gấp đôi
    fov: float = 70.0           # góc nhìn dọc, giá trị mặc định của Roblox
    focus: tuple = (.5, .5)     # (u, v) trên ảnh chuẩn của chỗ đang nhìn vào, tức là chỗ nhân vật đứng


def _lens(camera) -> np.ndarray:
    f = REF[1] / 2 / math.tan(math.radians(min(max(camera.fov, 1), 170)) / 2)
    return np.array([[f, 0, REF[0] / 2], [0, f, REF[1] / 2], [0, 0, 1.0]])


def _ground(camera, height=0.0) -> np.ndarray:
    """Ma trận đưa (Đông, Nam, 1) của mặt phẳng nằm ngang ở độ cao `height` lên ảnh.

    Gốc là chỗ camera nhìn vào. Đơn vị dài là khoảng cách từ camera của ảnh chuẩn tới chỗ đó.
    """
    if camera.zoom <= 0:
        raise ValueError("zoom phải lớn hơn 0")
    yaw, pitch = math.radians(camera.yaw), math.radians(min(max(camera.pitch, 1), 90))
    c, s, sp, cp = math.cos(yaw), math.sin(yaw), math.sin(pitch), math.cos(pitch)
    return _lens(camera) @ np.array([       # ba hàng: sang phải, xuống dưới và độ sâu, nhìn từ camera
        [c, s, 0],
        [-s * sp, c * sp, -height * cp],
        [s * cp, -c * cp, 1 / camera.zoom - height * sp]])


def between(now: Camera, height=0.0, reference=Camera()) -> np.ndarray:
    """Ma trận 3x3 đưa điểm trên ảnh chuẩn tới chỗ nó hiện ra ở camera `now`, khi biết góc của cả hai camera."""
    east, south, w = np.linalg.inv(_ground(reference)) @ (now.focus[0] * REF[0], now.focus[1] * REF[1], 1)
    walk = np.array([[1, 0, -east / w], [0, 1, -south / w], [0, 0, 1]])
    m = _ground(now, height) @ walk @ np.linalg.inv(_ground(reference, height))
    return m / m[2, 2]


def lifted(matrix: np.ndarray, height: float, reference=Camera()) -> np.ndarray:
    """Từ ma trận đo được cho mặt đất suy ra ma trận cho những chỗ cao hơn mặt đất (đồi, sân thượng).

    height tính theo khoảng cách camera: 0.05 = cao bằng 5% khoảng cách từ camera tới nhân vật.
    """
    if not height:
        return matrix
    lens = _lens(reference)
    now = np.linalg.inv(lens) @ matrix @ _ground(reference)     # mặt đất nhìn từ camera lúc này, chỉ sai một hệ số
    now /= np.linalg.norm(now[:, 0]) * (1 if now[2, 2] > 0 else -1)
    now[:, 2] += height * np.cross(now[:, 1], now[:, 0])        # tích có hướng của hai trục nằm ngang là trục thẳng đứng
    m = lens @ now @ np.linalg.inv(_ground(reference, height))
    return m / m[2, 2]


def align(pairs) -> np.ndarray:
    """Ma trận dời các điểm sao cho mỗi cặp (chỗ cũ, chỗ đúng) trên ảnh khớp nhau: một cặp thì chỉ dời, hai cặp thì cả xoay
    và phóng. Tính trên mặt đất rồi mới chiếu lại lên ảnh, vì ảnh chụp nghiêng nên xoay thẳng trên ảnh sẽ lệch.
    """
    ground = _ground(Camera())

    def spot(p):
        east, south, w = np.linalg.inv(ground) @ (p[0], p[1], 1)
        return complex(east / w, south / w)
    (a, to), *more = [(spot(old), spot(new)) for old, new in pairs]
    turn = (more[0][1] - to) / (more[0][0] - a) if more and abs(more[0][0] - a) > 1e-3 else 1
    move = to - turn * a
    step = np.array([[turn.real, -turn.imag, move.real], [turn.imag, turn.real, move.imag], [0, 0, 1]])
    m = ground @ step @ np.linalg.inv(ground)
    return m / m[2, 2]


def project(matrix: np.ndarray, x: float, y: float) -> tuple[float, float]:
    """Điểm (x, y) của ảnh chuẩn hiện ra ở đâu. Điểm nằm sau lưng camera vẫn cho đúng phía, để biết đường đi tới nó."""
    u, v, w = matrix @ (x, y, 1.0)
    cx, cy, depth = REF[0] / 2, REF[1] / 2, max(w, NEAR)
    return float(cx + (u - cx * w) / depth), float(cy + (v - cy * w) / depth)


# ---------------------------------------------------------------- cửa sổ game
def fit(width: float, height: float, bars=False) -> tuple[float, float, float]:
    """(tỉ lệ, lề trái, lề trên): điểm (x, y) của ảnh chuẩn nằm ở (trái + x * tỉ lệ, trên + y * tỉ lệ) trong cửa sổ.

    Roblox giữ nguyên góc nhìn dọc khi cửa sổ đổi tỉ lệ: rộng hơn thì thấy thêm hai bên, hẹp hơn thì bị cắt hai bên, không
    bao giờ có dải đen. Vì vậy chỉ tính theo chiều cao. bars=True: cả ảnh nằm gọn trong khung, phần thừa là dải đen
    (letterbox, pillarbox), như khi xem ảnh bản đồ trong ứng dụng.
    """
    if not (width > 0 and height > 0):
        raise ValueError("cửa sổ không có kích thước, có thể đang bị thu nhỏ")
    scale = min(width / REF[0], height / REF[1]) if bars else height / REF[1]
    return scale, (width - REF[0] * scale) / 2, (height - REF[1] * scale) / 2


def is_safe(u: float, v: float) -> bool:
    """Chỗ này của cửa sổ (theo tỉ lệ 0..1) có click lên bản đồ được không: trong khung hình và không nằm dưới HUD."""
    return (SAFE[0] <= u <= SAFE[2] and SAFE[1] <= v <= SAFE[3]
            and not any(left < u < right and top < v < bottom for left, top, right, bottom in HUD))


def nearest_safe(u: float, v: float) -> tuple[float, float]:
    """Chỗ click được gần nhất."""
    u, v = min(max(u, SAFE[0]), SAFE[2]), min(max(v, SAFE[1]), SAFE[3])
    for left, top, right, bottom in HUD:
        if left < u < right and top < v < bottom:       # đẩy ra phía cạnh gần nhất còn nằm trong khung
            ways = [(left, v), (right, v), (u, top), (u, bottom)]
            return min((w for w in ways if is_safe(*w)), key=lambda w: math.hypot((w[0] - u) * ASPECT, w[1] - v))
    return u, v


@dataclass(frozen=True)
class ClientRect:
    """Vùng vẽ của cửa sổ game trên màn hình.

    dpi_scale: số pixel thật trên một đơn vị của bốn số kia. Ứng dụng tự khai báo hiểu DPI từng màn hình nên Windows
    trả về thẳng pixel thật, tức là 1. Chỉ là 1.25, 1.5... khi số đo lấy từ một chương trình không hiểu DPI. Nhân hai
    lần là lỗi hay gặp nhất khiến click lệch trên laptop.
    """
    x: float
    y: float
    width: float
    height: float
    dpi_scale: float = 1.0


@dataclass(frozen=True)
class Click:
    client: tuple[int, int]     # pixel thật trong cửa sổ: dùng khi gửi window message (chạy ngầm)
    screen: tuple[int, int]     # pixel thật trên màn hình: dùng khi điều khiển con trỏ chuột
    slip: float                 # việc kẹp vào vùng an toàn đã dời đi bao nhiêu pixel của ảnh chuẩn

    @property
    def ok(self) -> bool:
        """False: điểm nằm ngoài khung hình hoặc dưới HUD. Phải đi bộ lại gần hay căn lại camera, đừng đặt trụ ở đây."""
        return self.slip <= SLIP


def to_click(u, v, rect: ClientRect, now=Camera(), offset=(0, 0), height=0.0, reference=Camera(), bars=False) -> Click:
    """Điểm (u, v) trên ảnh chuẩn -> chỗ cần click trên màn hình.

    now: Camera lúc này, hoặc ma trận 3x3 đo bằng hình ảnh (camera.Pose.matrix). Ma trận đo được thì đúng hơn, vì nó tính
    cả việc nhân vật đang đứng chỗ khác. offset: nhích thêm vài pixel của ảnh chuẩn, không xoay theo camera.
    """
    if not all(map(math.isfinite, (u, v, *offset, height, rect.x, rect.y, rect.width, rect.height))):
        raise ValueError("toạ độ phải là số")
    # Bước 1: pixel thật và tỉ lệ khung hình. Windows trả DPI bằng 0 khi cửa sổ vừa đóng: coi như 100%.
    dpi = rect.dpi_scale if math.isfinite(rect.dpi_scale) and rect.dpi_scale > 0 else 1.0
    width, high = rect.width * dpi, rect.height * dpi
    scale, left, top = fit(width, high, bars)
    # Bước 2: camera đang xoay, zoom hay đứng lệch so với lúc chụp ảnh. Bước 3: bù độ cao rồi mới nhích thêm.
    matrix = between(now, height, reference) if isinstance(now, Camera) else lifted(np.asarray(now, float), height, reference)
    x, y = project(matrix, u * REF[0], v * REF[1])
    x, y = left + (x + offset[0]) * scale, top + (y + offset[1]) * scale
    # Bước 4: kẹp vào vùng an toàn, và nhớ đã phải dời bao xa.
    safe_u, safe_v = nearest_safe(x / width, y / high)
    slip = math.hypot(safe_u * width - x, safe_v * high - y) / scale
    client = min(round(safe_u * width), round(width) - 1), min(round(safe_v * high), round(high) - 1)
    return Click(client, (round(rect.x * dpi) + client[0], round(rect.y * dpi) + client[1]), slip)
