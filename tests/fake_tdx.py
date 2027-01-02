"""Tower Defense X giả lập: HUD vẽ đúng bố cục đo từ game thật, có luật chơi, và một "người chơi" bấm phím chuột."""
import math
from collections import Counter
from functools import lru_cache
from unittest import mock

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from fake_game import FakeCamera
from tdxmacro import hud, vision

LIME, WHITE, DARK = (40, 250, 130), (255, 255, 255), (22, 30, 20)
# tên, giá đặt, giá 5 cấp nhánh trên, giá 5 cấp nhánh dưới (None = trụ một nhánh), (kỹ năng cần nhắm?, hồi chiêu)
LOADOUT = (("SCOUT", 250, (100, 250, 600, 1500, 4000), (150, 300, 700, 1800, 5000), None),
           ("SNIPER", 400, (200, 400, 900, 2000, 6000), (150, 350, 800, 2500, 7000), None),
           ("CRYO MORTAR", 700, (500, 800, 1500, 3000, 8000), None, None),
           ("MACHINE GUNNER", 1000, (600, 1100, 2500, 5000, 9000), (500, 900, 2000, 4500, 8000), (False, 20)),
           ("EDJ", 900, (400, 900, 1800, 4000, 9000), (300, 700, 1500, 3500, 8000), (True, 25)),
           ("PATROL BOAT", 1200, (700, 1300, 2600, 5200, 9900), (600, 1200, 2400, 4800, 9500), None))
MODES = ("FIRST", "LAST", "STRONGEST", "WEAKEST", "CLOSEST", "FARTHEST", "RANDOM")
TOUCH = 26          # hai trụ phải cách nhau chừng này (đơn vị bản đồ)
PANEL = (34, 110, 217, 465)
MAPS = ("OIL FIELD", "MIDNIGHT ROAD", "BASEPLATE", "APOCALYPSE", "HARBOR", "SNOWY PEAK", "JUNGLE RUINS", "SUBWAY", "CASTLE",
        "VOLCANO", "MOON BASE", "DESERT TOWN")
BOARDS = (397, 582, 757, 943)       # giữa từng bảng map, tên map ở y = 210
MENUS = (("Choose a Party Type", (("Solo", "Private Lobby"), ("Find A Team", ""))),
         ("Choose a Gamemode", (("Survival", "Our Classic Mode"), ("PVP", ""), ("Events", ""))),
         ("Choose a Difficulty", (("Easy", ""), ("Intermediate", ""), ("Elite", ""), ("Expert", ""), ("Nightmare", ""),
                                  ("Endless", ""))))
CARDS = {"EASY": (543, 306), "INTERMEDIATE": (640, 306), "ELITE": (591, 396), "EXPERT": (688, 396)}


@lru_cache(4096)
def _sprite(text, size, bold):
    font = ImageFont.load_default(size)
    x0, y0, x1, y1 = font.getbbox(text, stroke_width=bold)
    img = Image.new("L", (int(x1 - x0) + 4, int(y1 - y0) + 4))
    ImageDraw.Draw(img).text((2 - x0, 2 - y0), text, 255, font, stroke_width=bold)
    return np.asarray(img, np.float32)[:, :, None] / 255


def write(img, text, x, y, size=13, color=WHITE, bold=0, anchor="m", edge=True):
    """Viết chữ có viền tối, y là giữa dòng, anchor: m = căn giữa, l = căn trái."""
    layers = [(_sprite(text, size, bold + 1), (20, 20, 20))] if edge else []
    for alpha, paint in (*layers, (_sprite(text, size, bold), color)):
        h, w = alpha.shape[:2]
        left, top = round(x - (w / 2 if anchor == "m" else 0)), round(y - h / 2)
        area = img[top:top + h, left:left + w]
        alpha = alpha[:area.shape[0], :area.shape[1]]
        area[:] = area * (1 - alpha) + np.array(paint, np.float32) * alpha


@lru_cache
def _card(name):
    """Hình vẽ trên thẻ độ khó: mỗi thẻ một hình, tên bị méo và lẫn vào hình nên OCR khó đọc."""
    rng = np.random.default_rng(sum(map(ord, name)))
    img = cv2.resize(rng.integers(0, 255, (9, 9, 3), np.uint8), (80, 80), interpolation=cv2.INTER_CUBIC)
    write(img, name[:3], 44, 62, 20, tuple(int(c) for c in rng.integers(60, 200, 3)), bold=1)
    cv2.rectangle(img, (0, 0), (79, 79), LIME, 1)
    return img


def write_clock(img, seconds, x, y):
    glyphs = np.split(vision.decode_image(hud._GLYPHS)[:, :, 0], 11, axis=1)
    strip = np.hstack([glyphs[10 if c == ":" else int(c)] for c in f"{seconds // 60:02}:{seconds % 60:02}"])
    w, h = round(hud.CLOCK_STEP * 5), round(hud.CLOCK_STEP * 1.19)
    # Vẽ ở vị trí lẻ pixel như trong game rồi mới đặt lên ảnh.
    alpha = cv2.resize(strip, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32)[:, :, None] / 255
    left, top = round(x - w / 2), round(y - h / 2)
    img[top - 2:top + h + 2, left - 2:left + w + 2] //= 3
    area = img[top:top + h, left:left + w]
    area[:] = area * (1 - alpha) + 255 * alpha


class TdxGame(FakeCamera):
    """Trận đấu: phase là lobby, map, vote, play, win hoặc lose."""

    def __init__(self, clock, waves=5, wave_seconds=30, cash=1500, bonus=900, drip=8, phase="play", kills=(), seed=1,
                 prep=0, menus=False, **camera):
        """menus: kiểu vào trận chọn chế độ và độ khó bằng thẻ ở sảnh, rồi đi bộ tới bảng map giữ E để bỏ phiếu."""
        camera = {"pitch": 80.0, "dist": 100.0, **camera}
        super().__init__(clock, cash, seed=seed, **camera)
        self.clock, self.cash, self.bonus, self.drip, self.phase = clock, float(cash), bonus, drip, phase
        self.first_cash = self.cash
        self.waves, self.wave_seconds, self.wave = waves, wave_seconds, 0
        self.ping, self.limit, self.field, self.chosen = .12, 40, [], None
        self.travel, self.prep = 6.0, prep      # thời gian chuyển từ sảnh vào trận, thời gian chuẩn bị trước wave 1
        self.holding, self.turns, self.shift, self.ctrl, self.wasd = 0, 0, False, False, set()
        self.said, self.aiming, self.skip, self.skipped, self.casts = [], None, None, 0, []
        self.kills = sorted(kills)          # [(wave, giây còn lại, thứ tự trụ)] trụ bị quái phá
        self.before, self.ends, self.bad = clock.now(), 0.0, []
        self.history, self.lost = [], []
        self.offer, self.picked, self.agreed = list(MAPS[:4]), "", False    # các map đang đưa ra, lựa chọn, đã bấm READY/BEGIN
        self.chose, self.quiet = [], 0.0
        self.played, self.deaf, self.rerolls = [], 0, 0     # [map, độ khó, ...] đã chơi; số cú bấm sẽ bị game bỏ qua
        self.luck = np.random.default_rng(seed + 100)
        self.last_click = None
        self.menus, self.page, self.place, self.e_since = menus, 0, [0.0, 0.0], None
        rng = np.random.default_rng(seed)
        self.road = [(int(x), 560) for x in range(200, 1400, 40)] + [(1000, int(y)) for y in range(560, 1300, 40)]
        for a, b in zip(self.road, self.road[1:]):
            cv2.line(self.map, a, b, (70, 90, 120), 44)
        self.noise = rng.integers(0, 5, (720, 1280, 3), np.uint8)
        if phase == "play":
            self._begin()

    # ---------------------------------------------------------------- luật chơi
    def _begin(self):
        """Bắt đầu trận mới trên bản đồ trống."""
        self.phase, self.wave, self.cash, self.field = "play", 0, self.first_cash, []
        self.chosen, self.holding, self.said, self.skip = None, 0, [], None
        self.ends = self.before + self.prep
        if not self.prep:
            self._next_wave()

    def _next_wave(self):
        self.wave += 1
        if self.wave > 1:
            self.cash += self.bonus
            self.say(f"Wave Bonus: +${self.bonus}")
        if self.wave > self.waves:
            self.phase, self.chosen, self.holding = "win", None, 0
            return
        self.ends, self.skip = self.before + self.wave_seconds, self.before + 8

    @property
    def left(self):
        return max(0.0, self.ends - self.clock.now())

    def say(self, text):
        self.said = [m for m in self.said if m[1] > self.clock.now()][-2:] + [(text, self.clock.now() + 2.5)]

    def _sync(self):
        now = self.clock.now()
        step, self.before = now - self.before, now
        self._apply()
        if self.phase == "map" and self.menus:
            self.place[0] += 300 * step * (("d" in self.wasd) - ("a" in self.wasd))
            self.place[1] = min(100, max(0, self.place[1] + 60 * step * (("w" in self.wasd) - ("s" in self.wasd))))
            if self.e_since is not None and now - self.e_since > .5:
                self.picked, self.e_since, self.quiet = self._board_ahead(), None, now + 1
        elif self.wasd and step > 0:      # đi bộ: hướng theo camera, 60 đơn vị mỗi giây
            yaw = math.radians(self.yaw)
            dx = ("d" in self.wasd) - ("a" in self.wasd)
            dy = ("s" in self.wasd) - ("w" in self.wasd)
            move = np.array([dx * math.cos(yaw) + dy * math.sin(yaw), -dx * math.sin(yaw) + dy * math.cos(yaw)])
            self.stand = tuple(np.clip(np.array(self.stand, float) + move * 60 * step, 100, 1500))
        while self.queue and self.queue[0][0] <= now:
            self.queue.pop(0)[1]()
        if self.phase != "play":
            return
        self.cash += step * self.drip
        while self.kills and (self.wave, -self.left) >= (self.kills[0][0], -self.kills[0][1]):
            index = self.kills.pop(0)[2]
            if index < len(self.field):
                tower = self.field.pop(index)
                self.lost.append(tower)
                if self.chosen is tower:
                    self.chosen = None
        if self.left <= 0:
            self._next_wave()

    def _near(self, pos, reach=TOUCH):
        best = min(self.field, key=lambda t: math.dist(t["pos"], pos), default=None)
        return best if best and math.dist(best["pos"], pos) < reach else None

    def _put(self, pos, slot, turns, keep):
        name, price = LOADOUT[slot - 1][:2]
        if self._near(pos) or min(math.dist(pos, p) for p in self.road) < 40 or not all(0 < v < 1600 for v in pos):
            self.bad.append(pos)
            self.say("Invalid placement!")
        elif self.cash < price:
            self.say(f"You need ${round(price - self.cash)} more cash!")
        elif len(self.field) >= self.limit:
            self.say("Cannot place more towers!")
        else:
            self.cash -= price
            tower = {"pos": pos, "slot": slot, "name": name, "levels": [0, 0], "mode": "FIRST", "spent": price,
                     "ready": 0.0, "turns": turns}
            self.field.append(tower)
            self.history.append(("place", self.wave, self.left, name))
            if not keep:
                self.holding, self.chosen = 0, tower

    def _raise(self, tower, side, full=False):
        prices = LOADOUT[tower["slot"] - 1][2 + side]
        while tower in self.field and prices:
            level, other = tower["levels"][side], tower["levels"][1 - side]
            if level >= (2 if other >= 3 else 5):
                return self.say("Maximum level reached!" if level == 5 else "Path locked!")
            if self.cash < prices[level]:
                return self.say(f"You need ${round(prices[level] - self.cash)} more cash!")
            self.cash -= prices[level]
            tower["spent"] += prices[level]
            tower["levels"][side] += 1
            self.history.append(("upgrade", self.wave, self.left, tower["name"], side, level + 1))
            if not full:
                return None
        return None

    def _sell(self, tower):
        if tower in self.field:
            self.field.remove(tower)
            self.cash += tower["spent"] / 2
            self.history.append(("sell", self.wave, self.left, tower["name"]))
            if self.chosen is tower:
                self.chosen = None

    def _cast(self, tower, which="g"):
        ability = LOADOUT[tower["slot"] - 1][4]
        if which != "g" or not ability:
            return
        if self.clock.now() < tower["ready"]:
            self.say("Ability cooling down!")
        elif ability[0]:
            self.aiming = tower
            self.say("Select location on ground!")
        else:
            self._fire(tower, None)

    def _fire(self, tower, pos):
        tower["ready"] = self.clock.now() + LOADOUT[tower["slot"] - 1][4][1]
        self.casts.append((self.wave, self.left, tower["name"], pos))

    def _later_do(self, action):
        self.queue.append((self.clock.now() + self.ping, action))

    # ---------------------------------------------------------------- phím và chuột
    def key(self, name, down):
        self.log.append(("kdown" if down else "kup", name))
        self._sync()
        if name in ("shift", "ctrl"):
            setattr(self, name, down)
        if name == "e" and self.phase == "map" and self.menus:
            self.e_since = self.clock.now() if down and self._board_ahead() else None
        if name in "wasd":
            (self.wasd.add if down else self.wasd.discard)(name)
        if not down or self.phase != "play":
            return
        if name in "123456":
            self.holding, self.turns = (0 if self.holding == int(name) else int(name)), 0
            self.aiming = None
        elif name == "q":
            self.holding, self.chosen, self.aiming = 0, None, None
        elif name == "r" and self.holding:
            self.turns += 1
        elif self.chosen:
            tower = self.chosen
            if name in "er":
                self._later_do(lambda t=tower, s="er".index(name), f=self.ctrl: self._raise(t, s, f))
            elif name == "backspace":
                self._later_do(lambda t=tower: self._sell(t))
            elif name in "vc":
                step = 1 if name == "v" else -1
                tower["mode"] = MODES[(MODES.index(tower["mode"]) + step) % len(MODES)]
            elif name in "ghjx":
                self._cast(tower, name)

    def mouse(self, button, down):
        if button == "right":
            self._later(lambda: setattr(self, "held", down))
            return
        self.log.append(("down" if down else "up", button, self.pos))
        if not down:
            return
        self._sync()
        x, y = self.pos
        if self.phase == "play":
            self._click_match(x, y)
        elif self.deaf:
            self.deaf -= 1
        elif self.phase == "lobby" and self.page:
            for (name, _), (x0, y0, x1, y1) in zip(MENUS[self.page - 1][1], self._cards()):
                if x0 < x < x1 and y0 < y < y1:
                    self.chose.append(name)
                    self.page += 1
                    break
            if self.page > len(MENUS):
                self.page, self.phase = 0, "loading"
                self.queue.append((self.clock.now() + self.travel, lambda: self._vote("map")))
        elif self.phase == "lobby" and self.menus and math.dist((x, y), (77, 300)) < 30:
            self.page = 1
        elif self.phase == "lobby" and math.dist((x, y), (77, 300)) < 30:
            self.phase = "loading"
            self.queue.append((self.clock.now() + self.travel, lambda: self._vote("map")))
        elif self.phase == "map":
            for name, cx in zip(self.offer, BOARDS):
                if abs(x - cx) < 80 and 80 < y < 245 and not self.menus:
                    self.picked = "" if self.picked == name else name       # bấm lần nữa là rút phiếu
            if abs(x - 640) < 75 and abs(y - 599) < 18:
                self._agree(self._begin if self.menus else lambda: self._vote("vote"))
            elif abs(x - 720) < 70 and abs(y - 638) < 13 and not self.agreed:
                self.offer, self.picked = list(self.luck.choice(MAPS, 4, replace=False)), ""
                self.rerolls += 1
        elif self.phase == "vote":
            for name, (cx, cy) in CARDS.items():
                if max(abs(x - cx), abs(y - cy)) < 40:
                    self.picked = name
            if abs(x - 640) < 75 and abs(y - 487) < 18:
                self._agree(self._begin)
        elif self.phase in ("win", "lose") and abs(x - 640) < 110 and abs(y - 525) < 20:
            self.phase = "lobby"

    def _cards(self):
        """Khung các thẻ của trang đang mở."""
        rows = MENUS[self.page - 1][1]
        if len(rows) < 6:
            return [(640 - 133 * len(rows) + 266 * k, 250, 640 - 133 * len(rows) + 266 * k + 242, 640) for k in range(len(rows))]
        return [(172 + 238 * k, 254, 392 + 238 * k, 522) for k in range(4)] + [(172, 540, 630, 690), (648, 540, 1106, 690)]

    def _board_ahead(self):
        """Bảng map đang đứng sát, rỗng nếu còn xa."""
        near = [name for name, x in zip(self.offer, BOARDS) if abs(x - 640 - self.place[0]) < 75 and self.place[1] > 25]
        return near[0] if near and self.clock.now() > self.quiet else ""

    def _vote(self, phase):
        self.place, self.quiet = [0.0, 0.0], 0.0
        self.phase, self.picked, self.agreed = phase, "", False

    def _agree(self, then):
        """Bấm READY hoặc BEGIN: bấm lần nữa là đổi ý, giữ yên một lúc thì mới qua bước tiếp."""
        self.agreed = not self.agreed

        def go():
            if self.agreed:
                self.played.append(self.picked)
                then()
        if self.agreed:
            self.queue.append((self.clock.now() + 2.5, go))

    def _click_match(self, x, y):
        for k in range(6):
            if max(abs(x - 500 - 56 * k), abs(y - 662)) < 23:
                self.holding = 0 if self.holding == k + 1 else k + 1
                return
        if self.skip and self.clock.now() >= self.skip and abs(y - 84) < 15:
            if abs(x - 687.5) < 15:
                self.skip, self.skipped = None, self.skipped + 1
                self._later_do(self._next_wave)
                return
            if abs(x - 592.5) < 15:
                self.skip = None
                return
        px, py, pw, ph = PANEL
        if self.chosen and px <= x <= px + pw and py <= y <= py + self._panel_height():
            self._click_panel((x - px) / pw, (y - py) / ph)
            return
        if self.chosen and px + pw + 12 <= x <= px + pw + 74 and py + 8 <= y <= py + 70:
            self._cast(self.chosen)
            return
        pos = self.to_world((x, y))
        if self.holding:
            self._later_do(lambda p=pos, s=self.holding, t=self.turns, k=self.shift: self._put(p, s, t, k))
        elif self.aiming:
            self._fire(self.aiming, pos)
            self.aiming = None
        else:
            self.chosen = self._near(pos, 20)

    def _panel_height(self):
        return 465 if LOADOUT[self.chosen["slot"] - 1][3] else 420

    def _click_panel(self, fx, fy):
        tower, one = self.chosen, LOADOUT[self.chosen["slot"] - 1][3] is None
        rows = ((.686, "er"[0]),) if one else ((.656, "e"), (.819, "r"))
        for at, key in rows:
            if abs(fy - at) < .05:
                self._later_do(lambda: self._raise(tower, "er".index(key)))
        if abs(fy - ((420 - 44) / 465 if one else .918)) < .03 and fx > .5:
            self._later_do(lambda: self._sell(tower))
        elif abs(fy - .527) < .03 and abs(abs(fx - .5) - .23) < .07:
            tower["mode"] = MODES[(MODES.index(tower["mode"]) + (1 if fx > .5 else -1)) % len(MODES)]

    # ---------------------------------------------------------------- vẽ
    def capture(self):
        self._sync()
        img = cv2.warpPerspective(self.map, self.matrix(), (1280, 720), borderValue=(200, 170, 120))
        img = cv2.add(img, self.noise)
        scale = 900.0 / (self.dist * 9.0)
        for t in self.field:
            x, y = self.to_screen(t["pos"])
            if -50 < x < 1330 and -50 < y < 770:
                level = sum(t["levels"])
                cv2.circle(img, (x, y), max(5, round(12 * scale)), (40 * t["slot"], 90 + 20 * level, 240 - 30 * t["slot"]), -1)
                cv2.circle(img, (x, y), max(2, round(5 * scale)), (250 - 30 * level, 60, 30 * t["slot"]), -1)
        getattr(self, "_draw_" + self.phase)(img)
        return 1280, 720, cv2.cvtColor(img, cv2.COLOR_BGR2BGRA).tobytes()

    def _draw_lobby(self, img):
        if self.page:
            title, cards = MENUS[self.page - 1]
            write(img, title, 640, 206, 30, bold=1)
            write(img, "BACK", 270, 206, 22, bold=1)
            for (name, sub), (x0, y0, x1, y1) in zip(cards, self._cards()):
                img[y0:y1, x0:x1] = cv2.resize(_card(name)[:40], (x1 - x0, y1 - y0)) // 3
                cv2.rectangle(img, (x0, y0), (x1 - 1, y1 - 1), (200, 200, 200), 2)
                wide = x1 - x0 > 300
                write(img, name, x0 + 24 if wide else (x0 + x1) / 2, y0 + 34, 22, anchor="l" if wide else "m")
                if sub:
                    write(img, sub, (x0 + x1) / 2, y0 + 66, 14)
            return
        write(img, "PLAY", 77, 300, 22, bold=1)
        write(img, "SHOP", 64, 350, 20, bold=1)
        write(img, "BATTLEPASS", 100, 400, 18, bold=1)

    def _draw_loading(self, img):
        img[:] = 15

    def _draw_button(self, img, text, x, y, wide, tall, size):
        cv2.rectangle(img, (x - wide // 2, y - tall // 2), (x + wide // 2, y + tall // 2), (40, 170, 80), -1)
        write(img, text, x, y, size, bold=1)

    def _draw_map(self, img):
        write(img, "MAP VOTING", 640, 34, 14, bold=1)
        for name, x in zip(self.offer, BOARDS):
            x = round(x - self.place[0])
            if not 90 < x < 1190:
                continue
            cv2.rectangle(img, (x - 80, 80), (x + 80, 245), (70, 50, 40), -1)
            write(img, "CREATOR: SOMEONE", x, 95, 11)
            write(img, name, x, 210, 17, bold=1)
            write(img, "HARD", x, 230, 13, (60, 120, 250))
            write(img, f"VOTES: {int(name == self.picked)}", x, 259, 13)
        self._draw_button(img, f"READY [{int(self.agreed)}/1]", 640, 599, 150, 36, 18)
        if self.menus and self._board_ahead():
            write(img, self._board_ahead().title(), 681, 446, 13, anchor="l")
            write(img, "Vote", 681, 469, 16, anchor="l")
        self._draw_button(img, "OVERRIDE MAP", 565, 638, 140, 26, 13)
        self._draw_button(img, "CHANGE MAPS [0/1]", 720, 638, 142, 26, 13)

    def _draw_vote(self, img):
        write(img, "150 HP", 640, 13.5, 11, bold=0)
        write(img, "WAVE 0", 640, 28.5, 12, bold=0)
        write_clock(img, 20, 640, 45.8)
        cv2.rectangle(img, (478, 210), (802, 455), (30, 30, 30), -1)
        write(img, "DIFFICULTY VOTE", 640, 241, 22, bold=1)
        for name, (x, y) in CARDS.items():
            card = _card(name)
            if name == self.picked:     # thẻ được chọn to và sáng hơn
                card = cv2.resize(cv2.convertScaleAbs(card, alpha=1.3, beta=15), (86, 86))
            half = len(card) // 2
            img[y - half:y + half, x - half:x + half] = card
            write(img, str(int(name == self.picked)), x - 29, y - 27, 15, bold=1)
        write(img, "GOLD REWARDS", 920, 285, 14, bold=1)
        for i, name in enumerate(CARDS):
            write(img, f"{name}: ${225 * (i + 1)}", 920, 310 + 22 * i, 12)
        self._draw_button(img, f"BEGIN [{int(self.agreed)}/1]", 640, 487, 126, 28, 16)

    def _draw_win(self, img):
        cv2.rectangle(img, (380, 300), (900, 570), (30, 30, 30), -1)
        write(img, "VICTORIOUS", 640, 360, 34, bold=1)
        cv2.rectangle(img, (530, 505), (750, 545), (50, 120, 40), -1)
        write(img, "RETURN TO LOBBY", 640, 525, 19, bold=1)

    def _draw_lose(self, img):
        self._draw_win(img)
        cv2.rectangle(img, (500, 335), (780, 385), (30, 30, 30), -1)
        write(img, "DEFEATED", 640, 360, 34, bold=1)

    def _draw_play(self, img):
        write(img, "150 HP", 640, 13.5, 11, bold=0)
        write(img, f"WAVE {self.wave}", 640, 28.5, 12, bold=0)
        write_clock(img, math.ceil(self.left), 640, 45.8)
        if self.skip and self.clock.now() >= self.skip:
            for x, color in ((592.5, (50, 50, 210)), (687.5, (40, 230, 200))):
                cv2.rectangle(img, (round(x - 14), 70), (round(x + 14), 98), color, -1)
            write(img, "SKIP WAVE", 640, 78, 11)
            write(img, "0/1", 640, 90.6, 11)
        for i, text in enumerate(text for text, until in self.said if until > self.clock.now()):
            write(img, text, 640, 118 + 25 * i, 15)
        for k, (_, price, *_) in enumerate(LOADOUT):
            x = 500 + 56 * k
            held = self.holding == k + 1
            cv2.rectangle(img, (x - 22, 640), (x + 22, 684), (60, 210, 70) if held else DARK, -1)
            cv2.rectangle(img, (x - 22, 640), (x + 22, 684), (45, 235, 120), 2)
            cv2.circle(img, (x, 660), 9, (90, 90 + 20 * k, 160), -1)
            write(img, f"${price}", x, 697, 12)
        write(img, f"${int(self.cash):,}", 845.5, 651, 14, (150, 255, 170), anchor="l")
        write(img, f"{len(self.field)}/{self.limit}", 845.5, 673, 14, anchor="l")
        if self.chosen:
            self._draw_panel(img)

    def _draw_panel(self, img):
        t, (x, y, w, h) = self.chosen, PANEL
        tall, prices = self._panel_height(), LOADOUT[self.chosen["slot"] - 1][2:4]
        img[y:y + tall, x:x + w] = (img[y:y + tall, x:x + w] * .12 + np.array(DARK) * .88).astype(np.uint8)
        cv2.rectangle(img, (x + 1, y + 1), (x + w - 2, y + tall - 2), LIME, 3)

        def at(fx, fy):
            return x + fx * w, y + fy * h
        write(img, t["name"], *at(.5, .072), 18, bold=1, edge=False)
        write(img, "PLAYER", *at(.5, .11), 10, edge=False)
        write(img, "0", *at(.28, .16), 12, edge=False)
        write(img, f"${t['spent']}", *at(.63, .16), 13, anchor="l", edge=False)
        cv2.rectangle(img, tuple(map(round, at(.12, .2))), tuple(map(round, at(.88, .484))), (60, 70, 55), -1)
        write(img, t["mode"], *at(.5, .527), 13, edge=False)
        for side in (-1, 1):
            tip = np.array([at(.5 + side * .27, .527), at(.5 + side * .2, .512), at(.5 + side * .2, .542)], np.int32)
            cv2.fillPoly(img, [tip], LIME)
        single = prices[1] is None
        for i, fy in enumerate((.686,) if single else (.656, .819)):
            level, other = t["levels"][i], t["levels"][1 - i]
            if other >= 3 and level >= 2:
                write(img, "PATH LOCKED", *at(.63, fy), 14, bold=1, edge=False)
                continue
            for k in range(5):
                px, py = at(.43 + .095 * k, fy)
                color = (170, 255, 200) if k < level else (35, 45, 30)
                cv2.rectangle(img, (round(px - 7), round(py - 13)), (round(px + 7), round(py + 13)), color, -1)
            write(img, "MAX" if level == 5 else f"${prices[i][level]}", *at(.235, fy + .022), 12, edge=False)
        sell = (tall - 44) / h if single else .918
        write(img, f"${t['spent'] // 2}", *at(.33, sell), 13, edge=False)
        cv2.rectangle(img, tuple(map(round, at(.52, sell - .024))), tuple(map(round, at(.85, sell + .024))), (150, 255, 190), -1)
        write(img, "SELL", *at(.685, sell), 15, (20, 30, 20), bold=1, edge=False)
        if LOADOUT[t["slot"] - 1][4]:
            left, top, wait = x + w + 12, y + 8, math.ceil(t["ready"] - self.clock.now())
            cv2.rectangle(img, (left, top), (left + 62, top + 62), DARK, -1)
            cv2.rectangle(img, (left, top), (left + 62, top + 62), LIME, 2)
            write(img, "G", left + 9, top + 11, 11, edge=False)
            if wait > 0:
                write(img, str(wait), left + 31, top + 31, 24, bold=1, edge=False)
            else:
                cv2.circle(img, (left + 31, top + 31), 13, (80, 140, 220), -1)

    # ---------------------------------------------------------------- dùng trong test
    def towers_now(self):
        """[(tên, cấp, chế độ ngắm, vị trí)] để so hai trận."""
        return sorted((t["name"], tuple(t["levels"]), t["mode"], tuple(round(v) for v in t["pos"])) for t in self.field)

    def truth(self) -> hud.Hud:
        """Đúng những gì hud.Reader phải đọc ra từ khung hình hiện tại."""
        self._sync()
        out = hud.Hud()
        if self.phase == "vote":
            out.wave, out.timer, out.hp = 0, 20, 150
        if self.phase != "play":
            return out
        out.wave, out.timer, out.hp = self.wave, math.ceil(self.left), 150
        out.cash, out.towers, out.limit, out.selected = int(self.cash), len(self.field), self.limit, self.holding
        out.skip = (688, 84) if self.skip and self.clock.now() >= self.skip else None
        if self.chosen:
            t, prices = self.chosen, LOADOUT[self.chosen["slot"] - 1][2:4]
            panel = out.panel = hud.Panel((PANEL[0], PANEL[1], PANEL[2], self._panel_height()), t["name"], t["spent"],
                                          t["spent"] // 2, t["mode"])
            for i, side in enumerate(("top", "bottom") if prices[1] else ("top",)):
                level, locked = t["levels"][i], t["levels"][1 - i] >= 3 and t["levels"][i] >= 2
                panel.paths[side] = hud.Path(0 if locked else level, None if locked or level == 5 else prices[i][level],
                                             level == 5, locked)
        return out


_read_lines, _known = vision.read_lines, {}


def read_once(img, zoom=1.0):
    """OCR thật, nhưng khung hình giống hệt lần trước thì dùng lại kết quả: các màn chờ trong game giả đứng yên."""
    key = zoom, img.shape, img.tobytes()
    if key not in _known:
        if len(_known) > 60:
            _known.clear()
        _known[key] = _read_lines(img, zoom)
    return _known[key]


class FastReader(hud.Reader):
    """Mắt hoàn hảo: lấy thẳng trạng thái game, để test nhanh phần suy luận mà không phải OCR."""
    game = None

    def read(self, img, panel=True):
        view = self.game.truth()
        self.top = (640.0, 13.5, 1.0) if view.wave is not None else None
        self.bar = (500.0, 662.0, 1.0, 44.0) if view.towers is not None else None
        if not panel:
            view.panel = None
        elif view.panel:
            view.panel.seen = self._ready_in()      # nút kỹ năng ở đúng khung hình này, không phải lúc được hỏi
        return view

    def prices(self, img):
        return [t[1] for t in LOADOUT]

    def messages(self, img):
        now, words = self.game.clock.now(), {"Invalid": "invalid", "You need": "cash", "Maximum": "max",
                                             "Path locked": "locked", "Ability cool": "cooldown", "Select": "aim"}
        return Counter(m for text, until in self.game.said if until > now for w, m in words.items() if text.startswith(w))

    def icons(self, img, panel):
        return panel.seen

    def _ready_in(self):
        tower = self.game.chosen
        if not tower or not LOADOUT[tower["slot"] - 1][4]:
            return {}
        wait = math.ceil(tower["ready"] - self.game.clock.now())
        return {"g": wait if wait > 0 else None}


class Human:
    """Người chơi: mỗi thao tác vừa tác động vào game vừa được ghi lại đúng như InputListener ghi."""

    def __init__(self, game):
        self.game, self.clock = game, game.clock
        self.events, self.shots, self.on = [], {}, True

    def wait(self, seconds):
        end = self.clock.now() + seconds
        while (left := end - self.clock.now()) > 1e-9:
            self.clock.sleep(min(left, .05))

    def until(self, wave, left):
        """Chờ tới lúc wave này còn chừng ấy giây."""
        while self.game.phase == "play" and (self.game.wave, -self.game.left) < (wave, -left):
            self.wait(.05)

    # ---- phần giống InputListener
    def begin(self):
        self.events, self.shots, self.on = [], {}, True

    def end(self):
        self.on = False

    def take(self, before):
        events = [e for e in self.events if e[0] <= before]
        self.events = self.events[len(events):]
        shots, self.shots = self.shots, {}
        return events, shots

    def note(self, *event):
        if self.on:
            self.events.append((self.clock.now(), *event))

    # ---- thao tác
    def down(self, name):
        if name == "e" and self.game.phase == "map":
            from tdxmacro.backend import frame
            self.shots[self.clock.now()] = frame(self.game)
        self.note("key", name, True)
        self.game.key(name, True)

    def up(self, name):
        self.note("key", name, False)
        self.game.key(name, False)

    def key(self, name, after=.25, hold=.06):
        self.down(name)
        self.wait(hold)
        self.up(name)
        self.wait(after)

    def click(self, x, y, after=.3):
        from tdxmacro.backend import frame
        x, y = round(x), round(y)
        self.shots[self.clock.now()] = frame(self.game)
        self.note("mouse", x, y, "left", True)
        self.game.move(x, y)
        self.game.mouse("left", True)
        self.wait(.06)
        self.note("mouse", x, y, "left", False)
        self.game.mouse("left", False)
        self.wait(after)

    def drag(self, dx, dy, after=.3):
        """Giữ chuột phải xoay camera."""
        self.note("mouse", 640, 360, "right", True)
        self.game.mouse("right", True)
        for _ in range(10):
            self.wait(.04)
            self.game.nudge(dx / 10, dy / 10)
        self.game.mouse("right", False)
        self.note("mouse", 640, 360, "right", False)
        self.wait(after)

    def scroll(self, notches, after=.2):
        for _ in range(abs(notches)):
            self.note("scroll", 640, 360, 1 if notches > 0 else -1)
            self.game.scroll(1 if notches > 0 else -1)
            self.wait(.08)
        self.wait(after)

    def at(self, pos):
        """Chỗ trên màn hình của một điểm trên bản đồ."""
        self.game._sync()
        return self.game.to_screen(pos)

    def place(self, slot, pos, after=.5):
        self.key(str(slot))
        self.click(*self.at(pos), after=after)

    def pick(self, pos, after=.5):
        self.click(*self.at(pos), after=after)


def record(game, play, settings, macro, fast=True, drag=0.0):
    """Cho “người chơi” chơi trận `play(human)` và ghi lại. Trả về (Recording, những gì đã báo ra).

    drag: máy chậm, mỗi lần đọc chữ cả vùng lớn mất chừng này giây và trong lúc đó không nhìn được gì mới.
    """
    from tdxmacro.recording import Recording
    human, said, clock = Human(game), [], game.clock
    recording = Recording(macro, game, settings, human, clock=clock,
                          on_event=lambda kind, value: said.append(value) if kind in ("log", "odd") else None)
    if fast:
        session = recording.session
        session.reader = session.learner.reader = FastReader(clock.now)
        session.reader.game = game
    state, reads = {"next": clock.now(), "on": True, "busy": False}, [0]

    def read(*args):
        reads[0] += 1
        return read_once(*args)

    def look(t):
        if state["on"] and not state["busy"] and t >= state["next"]:
            state["busy"] = True        # lúc căn camera thời gian vẫn trôi, đừng nhìn chồng lên nhau
            state["on"] = recording.look()
            if reads[0] and drag > recording.SLOW:
                recording._postpone = True
            state.update(busy=False, next=clock.now() + recording.EVERY + (drag and .5) + drag * reads[0])
            reads[0] = 0
    clock.hooks.append(look)
    with mock.patch.object(vision, "read_lines", read):
        play(human)
        human.wait(1)
        clock.hooks.remove(look)
    return recording, said


def replay(game, macro, settings, fast=True, **options):
    """Cho macro tự chơi trận của `game`. Trả về (Player, nhật ký)."""
    from tdxmacro.player import Options, Player
    log = []
    player = Player(macro, game, settings, Options(**options),
                    lambda kind, value: log.append(f"{game.clock.now():.1f} {value}") if kind == "log" else None, game.clock)
    if fast:
        player.eyes = FastReader(game.clock.now)
        player.eyes.game = game
    with mock.patch.object(vision, "read_lines", read_once):
        player.run()
    return player, log
