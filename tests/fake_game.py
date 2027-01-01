"""Game giả lập: có tiền, wave, trụ và boss phá trụ; vẽ ra ảnh để OCR đọc thật."""
import cv2
import numpy as np

MONEY = [40, 20, 160, 40]
WAVE = [600, 20, 200, 40]
PANEL = [1000, 300, 100, 40]
SIZE = 22


class FakeClock:
    def __init__(self):
        self.t = 0.0
        self.hooks = []

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds
        for hook in self.hooks:
            hook(self.t)


class FakeGame:
    available, background, hwnd = True, False, 1

    def __init__(self, clock, money=1000, income=0):
        self.clock, self.money, self.income = clock, money, income
        self.ref = (1280, 720)
        self.open, self.front, self.disconnected = True, True, False
        self.pos, self.slot, self.selected = (0, 0), None, None
        self.towers, self.log, self.launched = {}, [], []
        self.wave_seconds, self.button, self.last = 10, None, 0.0
        self.drop_places = self.drop_upgrades = 0
        self.ping, self.queue = 0.0, []      # máy chủ xử lý lệnh trễ bao lâu
        self.sticky = 0                      # số lần click nút bị nuốt mất
        rng = np.random.default_rng(1)
        self.ground = cv2.GaussianBlur(rng.integers(60, 120, (720, 1280, 3), np.uint8), (9, 9), 0)

    def _sync(self):
        now = self.clock.now()
        self.money += (now - self.last) * self.income
        self.last = now
        while self.queue and self.queue[0][0] <= now:
            self.queue.pop(0)[1]()

    # FakeCamera ghi đè ba hàm này để mô phỏng bản đồ 3D
    def background_image(self):
        return self.ground.copy()

    def to_screen(self, spot):
        return spot

    def to_world(self, pos):
        return pos

    def _server(self, action):
        self.queue.append((self.clock.now() + self.ping, action))

    def _place(self, pos):
        if self.drop_places:
            self.drop_places -= 1
        elif self.money >= 300 and pos not in self.towers:
            self.money -= 300
            self.towers[pos] = []

    def _upgrade(self, pos, name):
        if self.drop_upgrades:
            self.drop_upgrades -= 1
        elif pos in self.towers and self.money >= 200:
            self.money -= 200
            self.towers[pos].append(name)

    def find(self):
        return self.open

    def align(self):
        return True

    def activate(self):
        return self.front

    is_foreground = activate

    def capture(self):
        self._sync()
        img = self.background_image()
        for spot, t in self.towers.items():
            x, y = self.to_screen(spot)
            cv2.circle(img, (x, y), SIZE, (40, 60 + 30 * len(t), 220), -1)
        if self.selected in self.towers:
            x, y, w, h = PANEL
            img[y:y + h, x:x + w] = (70, 40, 40)
            cv2.putText(img, "SELL", (x + 10, y + 28), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
        for region, text in ((MONEY, f"{int(self.money):,}"),
                             (WAVE, f"Wave {int(self.clock.now() // self.wave_seconds) + 1}/40")):
            x, y, w, h = region
            img[y:y + h, x:x + w] = (30, 30, 30)
            cv2.putText(img, text, (x + 6, y + 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
        if self.button:
            x, y = self.button
            cv2.rectangle(img, (x - 60, y - 20), (x + 60, y + 20), (40, 180, 40), -1)
            cv2.putText(img, "Play Again", (x - 52, y + 7), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        if self.disconnected:
            cv2.rectangle(img, (440, 230), (840, 490), (60, 60, 60), -1)
            cv2.putText(img, "Disconnected", (540, 280), cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2, cv2.LINE_AA)
            cv2.putText(img, "(Error Code: 277)", (540, 380), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)
        return 1280, 720, cv2.cvtColor(img, cv2.COLOR_BGR2BGRA).tobytes()

    def move(self, x, y):
        self.pos = (x, y)

    def mouse(self, button, down):
        self.log.append(("down" if down else "up", button, self.pos))
        if not down:
            return
        self._sync()
        x, y = self.pos
        if self.button and abs(x - self.button[0]) < 60 and abs(y - self.button[1]) < 20:
            if self.sticky:
                self.sticky -= 1
            else:
                self.button = None
            return
        if self.slot:
            self._server(lambda pos=self.to_world(self.pos): self._place(pos))
            self.slot = None
            return
        self.selected = next((p for p in self.towers if max(abs(a - b) for a, b in zip(self.to_screen(p), (x, y))) < SIZE), None)

    def key(self, name, down):
        self.log.append(("kdown" if down else "kup", name))
        if not down:
            return
        self._sync()
        if name in "123456":
            self.slot = name
        elif name == "q":
            self.slot = None
        elif name in "er" and self.selected:
            self._server(lambda pos=self.selected: self._upgrade(pos, name))
        elif name == "backspace":
            self.towers.pop(self.selected, None)

    def nudge(self, dx, dy):
        pass

    def scroll(self, n):
        self.log.append(("scroll", n))

    def close_game(self):
        self.open = False

    def launch(self, uri):
        self.launched.append(uri)
        self.open, self.disconnected = True, False

    def presses(self, name):
        return self.log.count(("kdown", name))


def world_map(seed=1):
    """Bản đồ nhìn từ trên: ô đất, đường đi, cây, vật trang trí."""
    rng = np.random.default_rng(seed)
    img = np.full((1600, 1600, 3), (90, 190, 90), np.uint8)
    for _ in range(260):
        x, y = rng.integers(0, 1600, 2)
        w, h = rng.integers(20, 160, 2)
        cv2.rectangle(img, (int(x), int(y)), (int(x + w), int(y + h)), [int(c) for c in rng.integers(40, 230, 3)], -1)
    for _ in range(500):
        x, y = rng.integers(0, 1600, 2)
        cv2.circle(img, (int(x), int(y)), int(rng.integers(4, 16)), [int(c) for c in rng.integers(0, 255, 3)], -1)
    return img


class FakeCamera(FakeGame):
    """Camera kiểu Roblox: quay quanh nhân vật, góc dọc và zoom có giới hạn, chuột phải để xoay."""

    def __init__(self, clock, money=5000, sens=0.36, lag=0.0, fps=60, yaw=0.0, pitch=45.0, dist=30.0,
                 stand=(800, 800), invert=1, seed=1, load=0.0):
        super().__init__(clock, money)
        self.map, self.sens, self.lag, self.fps = world_map(seed), sens, lag, fps
        self.yaw, self.pitch, self.dist, self.stand, self.invert = yaw, pitch, dist, stand, invert
        self.load, self.held, self.events, self.shot = load, False, [], (-1, None)

    def _later(self, action):
        self.events.append((self.clock.now() + self.lag, action))

    def _apply(self):
        while self.events and self.events[0][0] <= self.clock.now():
            self.events.pop(0)[1]()

    def nudge(self, dx, dy):
        def turn():
            if self.held:
                self.yaw = (self.yaw + dx * self.sens) % 360
                self.pitch = min(max(self.pitch + dy * self.sens * self.invert, 40), 80)
        self._later(turn)

    def mouse(self, button, down):
        if button == "right":
            self._later(lambda: setattr(self, "held", down))
        else:
            super().mouse(button, down)

    def scroll(self, n):
        self._later(lambda: setattr(self, "dist", min(max(self.dist * 1.12 ** -n, 10), 100)))

    def matrix(self):
        """Ma trận đưa toạ độ bản đồ sang màn hình."""
        yaw, pitch, f = np.radians(self.yaw), np.radians(self.pitch), 900.0
        scale = self.dist * 9.0
        c, s, sp, cp = np.cos(yaw), np.sin(yaw), np.sin(pitch), np.cos(pitch)
        sx, sy = self.stand
        move = np.array([[1, 0, -sx], [0, 1, -sy], [0, 0, 1.0]])
        # trục ngang, trục dọc và độ sâu của camera nhìn xuống mặt đất
        view = np.array([[c, -s, 0], [s * sp, c * sp, 0], [-s * cp, -c * cp, scale]])
        return np.array([[f, 0, 640], [0, f, 360], [0, 0, 1.0]]) @ view @ move

    @staticmethod
    def _project(m, pos):
        v = m @ np.array([pos[0], pos[1], 1.0])
        return v[0] / v[2], v[1] / v[2]

    def to_screen(self, spot):
        return tuple(int(round(v)) for v in self._project(self.matrix(), spot))

    def to_world(self, pos):
        self._apply()
        return self._project(np.linalg.inv(self.matrix()), pos)

    def background_image(self):
        self._apply()
        index = int(self.clock.now() * self.fps)  # FPS thấp: hình chỉ đổi theo từng khung
        if self.shot[0] != index:
            if self.clock.now() < self.load:
                img = np.full((720, 1280, 3), (160, 110, 60), np.uint8)
            else:
                img = cv2.warpPerspective(self.map, self.matrix(), (1280, 720), borderValue=(200, 170, 120))
            for i, text in enumerate(("Base Health 100/100", "Quests", "Deal 500 damage", "Ready?")):
                cv2.putText(img, text, (900, 150 + 45 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
            self.shot = (index, img)
        return self.shot[1].copy()
