"""Đọc màn hình Tower Defense X: wave, giờ, tiền, số trụ, ô trụ, nút skip, bảng trụ, kết quả trận.

Người chơi không phải khoanh vùng gì. Lần đầu, bộ đọc tìm chữ ở mép trên và mép dưới để biết HUD đang
co giãn bao nhiêu; từ đó mọi vị trí suy ra từ bố cục cố định của game và chỉ cần đọc các ô nhỏ.
Ưu tiên số, màu và vị trí thay vì câu chữ, để vẫn chạy khi giao diện Roblox bị dịch sang tiếng khác.
"""
from __future__ import annotations

import bisect
import difflib
import re
import time
from collections import Counter
from dataclasses import dataclass, field

import cv2
import numpy as np

from . import vision

# Bố cục đo trên khung hình 1280 px với HUD cỡ nhỏ nhất; nhân với hệ số co giãn để ra vị trí thật.
HP_Y, WAVE_Y, TIMER_Y = 13.5, 28.5, 45.8
SLOT_STEP = 56.0        # khoảng cách hai ô trụ liền nhau; sáu ô nằm cân giữa màn hình
CASH_X = 205.5          # mép trái của số tiền và số trụ, tính từ giữa màn hình
CASH_GAP = 22.0         # số trụ nằm dưới số tiền chừng này, ô trụ nằm giữa hai dòng đó
# Vị trí trong bảng trụ, theo tỉ lệ chiều cao của bảng hai nhánh.
PANEL_NAME, PANEL_SPENT, PANEL_TARGET, PANEL_SELL = 0.072, 0.160, 0.527, 0.918
PANEL_PATHS = {"top": 0.656, "bottom": 0.819}
SINGLE_PATH = 0.686     # bảng của trụ chỉ có một nhánh thấp hơn một chút
MODES = ("FIRST", "LAST", "STRONGEST", "WEAKEST", "CLOSEST", "FARTHEST", "RANDOM", "NONE")

CLOCK_STEP = 5.3        # bề rộng một ký tự của đồng hồ
# Hình 0-9 và dấu hai chấm của font Roboto Mono mà đồng hồ dùng. Số 0 của font này có gạch chéo nên OCR
# thông thường đọc nhầm thành 8; font cố định thì so từng chữ số với hình mẫu vừa chắc vừa nhanh hơn.
_GLYPHS = (
    "iVBORw0KGgoAAAANSUhEUgAAANwAAAAYCAAAAAC0SMz/AAAFDklEQVRYw5VYjZGlKBDmqi4BUiAFNgQ2BCYENgQ3BF8IvBA0BA1BQ8AQMAQPEO"
    "hu1DdzVM3UE6Hpr3++bvyHpSGNFGxb3ytrhjB/0VNcxvdtfO94hRJsD3u3dq/ljL3n/GAEevNC+5USgn2dm7WgEvZ3/qG15EG/cUYvjT51Yd8M"
    "e+QR9YHBzXIcMMOHssyb69ajb4T2cbIuXA40AINxeGI46Fiy/ermpe6ULk85+RkbkjkBFH1OV3Ac66fz5ITmLBEqDwLO34HjE524B8cdzLisjg"
    "R5/hHdv8nnLMbPrgxnypxuVlrz1r1ByP5amezCGzunyOpU+De/d6HDD0OihkLlUdreSOSnI7Z1z282JCAEKxtPSSLpF3QLs/2f0ww8KSM6wbj9"
    "9cFxS7GwiqY5jwVbceQJn5QRvrrE1XCMRh+Q0O4gnhMXzxa3W/GoledVlxQppupjijLJq+YZm4TgjqfJKnDpMDgLadUXTaPKHmFHdvcUXLRb1x"
    "ycNFQPWqlqDTB5sqUi/mCa5FLQY/GLpmf0YO7uBOf6gBKDW4pgJJAbY7KkZA7iFDcgcAblaRnuZo54VbTqT2UHUswfhPSSUWXNufgr03gM/VPi"
    "77k97RUk5EpR82cHHqY5ZYIZvrCnblIuVBA2j0/hFASMW1WKUylRx5Kna1gpaglTaaVaCziArfoiZ79gY0iN6MC2Ihq8hAdBL7IiqrOpcPQ2ln"
    "qYaIxpJfftijEa5nX+nHfOpIi7hLzRLIGtZ4E9gH9NLUwkgEkpoCRPaYB3lW6yyMDZOCxjQOU0HATEuVza+nXhgTNZYjVLpa2rOcAb9eFx4S04"
    "MR0/A5cICjGfWpZUiIAb1Jme+FhcI52own1bvxB7aVqHfVo7QKLphuvL4Z1uSrhhKqyfzE/ADY0uuu0UInrb2DRq4yc7+Gq/XG2Grl8uHYAAgo"
    "Rm50CEC/7pjo+1IOnQp536B+Bs2xTotg+yGTwGp/ol1t1QcQubCdgztOdYWjiMb/s+lWJZCWlJv3QPLux2iv0EXHcRJkI96B1AlmXBcGvTJVce"
    "AZzNPZUZnz0nR3prjEVOsqRNk990lsmu34MzT1FgKwW4khn34Ero49CztO/uyaOodksNpaBNvHO3pEfAdTXChk/g9HHTaYD1ZdZsSSPOuGVRVy"
    "J0DThDzuWesHFPW6OCWscQcH1c7D7fdzo4xH4Apx6xQfewNJ19mxAFHEf9GgXXUROj1kjhChHsw3GbdnsrWKEDENCs3LYN8cjXC4HV0GTsny5V"
    "naxVvXQZ+xYaerHdnIsK+Oex5cXjZ3DZMvKm9UDYpni1/ku4JPyNsDcq/a6u1mFqXE/j6Xizoe3NHDbne77G54aLF5tX2oLImZyB0jOIW0nTIi"
    "W+OEEDq5ryQsNSuPsLqQZK49caA/F0koKozCjrHN3rIAxrojm4a3XE3BeutA0nJgbslerbvQRcakx8X4eGG5mW5629Z0/gUuL4cEbnIW1SxeyU"
    "siSTdWvhBCmuS3trj2fs5I4Ld8tLmt9+ZmjB6YYnhurN+lGAP4MT6DNDaQHwd4vpenWmxi/DNEp7ulYfF86rJXHg/w9c7UgvH5faOgcfeVCfNl"
    "zPVdfwZho6FN2WZ3FTkdB9Low/o1bp0978eM0JdxX67kz57bfSivN4a7kw0Yo5cPul4ufDfR3HSgn7V5rbZvRJUQUVxoZ5x1lrEdZtaG/88rKt"
    "c8vt+5cVW7lt/Qd5GS4w8E1n9wAAAABJRU5ErkJggg==")


def _mean(total, x0, y0, x1, y1) -> float:
    """Trung bình một hình chữ nhật, tính từ ảnh tích phân."""
    h, w = total.shape[0] - 1, total.shape[1] - 1
    x0, x1 = (min(max(round(v), 0), w) for v in (x0, x1))
    y0, y1 = (min(max(round(v), 0), h) for v in (y0, y1))
    return float(total[y1, x1] - total[y0, x1] - total[y1, x0] + total[y0, x0]) / max(1, (x1 - x0) * (y1 - y0))


def _runs(mask) -> list[tuple[int, int]]:
    """Các đoạn True liền nhau: [(đầu, cuối)]."""
    spots = np.flatnonzero(mask)
    if not len(spots):
        return []
    return [(int(g[0]), int(g[-1])) for g in np.split(spots, np.flatnonzero(np.diff(spots) > 1) + 1)]


@dataclass
class Path:
    """Một nhánh nâng cấp trên bảng trụ."""
    level: int = 0
    price: int | None = None    # giá cấp kế tiếp
    maxed: bool = False
    locked: bool = False


@dataclass
class Panel:
    """Bảng của trụ đang được chọn."""
    rect: tuple                 # x, y, rộng, cao
    name: str = ""
    spent: int | None = None
    sell: int | None = None
    target: str = ""
    paths: dict = field(default_factory=dict)   # "top"/"bottom" -> Path

    def levels(self) -> tuple[int, int]:
        return tuple(self.paths[k].level if k in self.paths else 0 for k in ("top", "bottom"))

    def covers(self, x, y) -> bool:
        left, top, w, h = self.rect
        return left - 4 <= x <= left + w + 4 and top - 4 <= y <= top + h + 4

    def part(self, x, y) -> str:
        """Nút nằm dưới điểm (x, y): top, bottom (hai nhánh), sell, target, 0-3 (nút kỹ năng thứ mấy) hoặc ""."""
        left, top, w, h = self.rect
        u, single = w / 217, len(self.paths) == 1
        if x > left + w + 4 * u:
            index = (x - left - w - 12 * u) / (76 * u)
            return str(int(index)) if 0 <= index < 4 and -4 * u <= y - top <= 80 * u else ""
        full = h * 465 / 420 if single else h
        rows = {"target": PANEL_TARGET, "sell": h / full - (1 - PANEL_SELL) * (1.15 if single else 1),
                **({"top": SINGLE_PATH} if single else PANEL_PATHS)}
        name, off = min(((n, abs((y - top) / full - at)) for n, at in rows.items()), key=lambda r: r[1])
        return name if off < (.08 if name in PANEL_PATHS else .04) else ""


@dataclass
class Hud:
    """Những gì đọc được từ một khung hình; None nghĩa là không thấy hoặc không chắc."""
    wave: int | None = None
    timer: int | None = None    # số giây còn lại của wave
    hp: int | None = None
    cash: int | None = None
    towers: int | None = None
    limit: int | None = None
    selected: int = 0           # ô trụ đang cầm trên tay, 0 = không
    skip: tuple | None = None   # tâm nút ✓ của hộp SKIP WAVE
    panel: Panel | None = None

    @property
    def visible(self) -> bool:
        return self.wave is not None or self.towers is not None


# Chữ trên các bảng ở giữa màn hình -> (giai đoạn, tên nút). Chỉ so chữ cái nên "BEGIN [0/1]" vẫn khớp.
SCENES = (("VICTORIOUS", "win", ""), ("DEFEATED", "lose", ""), ("RETURNTOLOBBY", "end", "lobby"),
          ("REWINDTOWAVE", "end", "rewind"), ("DIFFICULTYVOTE", "vote", ""), ("NIGHTMAREMODE", "vote", ""),
          ("BEGIN", "vote", "begin"), ("MAPVOTING", "map", ""), ("CHANGEMAPS", "map", ""), ("OVERRIDEMAP", "map", ""),
          ("READY", "map", "ready"))


@dataclass
class Scene:
    """Bảng đang hiện giữa màn hình: vote (chọn độ khó), map (chọn map), win, lose, end (hết trận), "" = không có."""
    kind: str = ""
    buttons: dict = field(default_factory=dict)     # tên nút -> tâm nút

    @property
    def ended(self) -> bool:
        return self.kind in ("win", "lose", "end")


def read_scene(img: np.ndarray) -> Scene:
    h, w = img.shape[:2]
    x0, y0 = round(w * .3), round(h * .02)
    lines = vision.read_lines(img[y0:round(h * .93), x0:round(w * .7)], 1280 / w)
    return scene_of([((a + x0, b + y0, c + x0, d + y0), text, sure) for (a, b, c, d), text, sure in lines], w)


def scene_of(lines: list[tuple], width: int) -> Scene:
    """Giai đoạn suy ra từ các dòng chữ của vision.read_lines. Chỉ xét phần giữa màn hình, hai bên là chat và menu."""
    scene = Scene()
    for (x0, y0, x1, y1), text, _ in lines:
        x, text = (x0 + x1) / 2, re.sub(r"[^A-Z]", "", text.upper())
        if not .3 * width < x < .7 * width:
            continue
        for word, kind, button in SCENES:
            if text.startswith(word) or len(text) > 6 and difflib.SequenceMatcher(None, text, word).ratio() > .85:
                if button:
                    scene.buttons[button] = (round(x), round((y0 + y1) / 2))
                if not scene.kind or scene.kind == "end":
                    scene.kind = kind
                break
    return scene


def match_open(view: Hud, wave: int, img: np.ndarray) -> bool:
    """Đã vào trận và đặt trụ được chưa, kể cả lúc còn đếm ngược trước wave 1."""
    # Lúc đang tải, game hiện tạm một dãy ô trụ với số liệu giả, nhưng chưa có wave và đồng hồ.
    begun = view.towers is not None and (view.wave is not None or view.timer is not None)
    return bool(wave) or begun and read_scene(img).kind not in ("vote", "map")


# Dòng thông báo của game dưới đồng hồ -> ý nghĩa.
MESSAGES = (("INVALIDPLACEMENT", "invalid"), ("YOUNEEDMORECASH", "cash"), ("MAXIMUMLEVELREACHED", "max"),
            ("CANNOTPLACEMORETHAN", "limit"), ("ABILITYCOOLINGDOWN", "cooldown"), ("PATHLOCKED", "locked"),
            ("SELECTLOCATIONONGROUND", "aim"), ("SELECTLOCATIONONPATH", "aim"), ("SELECTTARGETTOWER", "aim"),
            ("TOWERISREBUILDING", "rebuilding"))


def dominance(img: np.ndarray) -> np.ndarray:
    """Mức "xanh lá hơn hẳn các màu khác" của từng điểm: viền và nút của TDX đều rất cao."""
    b, g, r = cv2.split(img)
    return cv2.subtract(g, cv2.max(b, r))


def _clip(img, x0, y0, x1, y1):
    return vision.crop_box(img, (x0, y0, x1, y1))


def _number(text: str) -> int | None:
    digits = re.sub(r"\D", "", text)
    return int(digits) if digits and len(digits) <= 12 else None


def _find_frame(lime, green, h, w):
    """Khung chữ nhật đứng có viền xanh và lòng tối.

    Cỏ trên bản đồ cũng xanh và có thể dính liền vào viền, nên chỉ xét mép phía trong của từng dải xanh.
    """
    columns = _runs(green[int(h * .36):int(h * .7)].mean(axis=0) > .5)
    best, rect = 0, None
    for _, left in columns:
        for right, _ in columns:
            wide = right - left
            if left > .1 * w or not .13 * w < wide < .36 * w:
                continue
            # Phần vai của cạnh trên và dưới, tránh đoạn giữa bị vát.
            rows = _runs(np.concatenate([lime[:, int(left + a * wide):int(left + b * wide)]
                                         for a, b in ((.07, .25), (.75, .93))], axis=1).mean(axis=1) > .6)
            sides = (green[:, max(0, left - 2):left + 1].any(axis=1).astype(int) + green[:, right:right + 3].any(axis=1))
            inside = lime[:, int(left + .03 * wide):int(left + .08 * wide)].mean(axis=1)
            for top in (end for _, end in rows if end < .45 * h):
                for bottom in (start for start, _ in rows if start > .6 * h):
                    tall = bottom - top
                    if tall > best and 1.5 <= tall / wide <= 2.4:
                        ends = (sides[top + tall // 50:top + tall // 12], sides[bottom - tall // 12:bottom - tall // 50])
                        if (sides[top + tall // 10:bottom - tall // 10].mean() > 1.3 and min(e.mean() for e in ends) > 1
                                and inside[top + 3:bottom - 3].mean() < .15):
                            best, rect = tall, (left - 2, top - 1, wide + 4, tall + 2)
    return rect


def read_clock(img, box) -> int | None:
    """Đọc đồng hồ mm:ss trong khung chữ đã tìm được, trả về số giây."""
    cx, cy, wide = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, box[2] - box[0]
    s, up = (wide - 3.5) / 5 / CLOCK_STEP, 4
    if s < .5:
        return None
    area = _clip(img, cx - 21 * s, cy - 9 * s, cx + 21 * s, cy + 9 * s)
    if min(area.shape[:2]) < 8:
        return None
    area = cv2.resize(area.max(axis=2), None, fx=up / s, fy=up / s, interpolation=cv2.INTER_CUBIC)
    glyphs = np.split(vision.decode_image(_GLYPHS)[:, :, 0], 11, axis=1)
    best, value = 2.8, None
    for zoom in np.arange(.92, 1.09, .02):
        step = CLOCK_STEP * zoom * up
        size = (round(step * .92), round(step * 1.19))
        spots = [round(i * step) for i in range(5)]
        across, down = area.shape[1] - size[0] + 1 - spots[4], area.shape[0] - size[1] + 1
        if across < 1 or down < 1:
            continue
        scores = np.array([cv2.matchTemplate(area, cv2.GaussianBlur(cv2.resize(g, size, interpolation=cv2.INTER_AREA),
                                                                    (0, 0), up * .45), cv2.TM_CCOEFF_NORMED)
                           for g in glyphs])
        digits = scores[:10].max(axis=0)
        total = scores[10][:, spots[2]:spots[2] + across] * .5 + sum(digits[:, x:x + across] for x in
                                                                     (spots[0], spots[1], spots[3], spots[4]))
        y, x = divmod(int(total.argmax()), across)
        if total[y, x] > best:
            picks = [int(scores[:10, y, x + spots[i]].argmax()) for i in (0, 1, 3, 4)]
            if picks[2] < 6:
                best, value = total[y, x], (picks[0] * 10 + picks[1]) * 60 + picks[2] * 10 + picks[3]
    if best < 3.4:      # chữ mờ, hoặc người chơi đã đổi font của Roblox: hỏi thêm OCR
        text, sure = vision.read_chars(_clip(img, *box), "0123456789:")
        m = re.fullmatch(r"([0-28])(\d).?([0-58])(\d)", text)
        if m and sure > .9:
            value = (int(m[1]) % 8 * 10 + int(m[2])) * 60 + int(m[3]) % 8 * 10 + int(m[4])
    return value


class Reader:
    """Giữ vị trí HUD đã tìm được để các lần đọc sau chỉ phải dò trong vài ô ảnh nhỏ."""

    RETRY = 1.0         # dò lại cả vùng lớn không dày hơn mức này (giây)
    PATIENCE = 5        # số lần không đọc được liên tiếp trước khi coi như HUD đã đổi chỗ

    def __init__(self, now=time.monotonic):
        self.now = now
        self._forget(None)

    def _forget(self, size):
        self.size = size
        self.top = None         # (giữa x, y của dòng HP, hệ số) của cụm HP / wave / giờ
        self.bar = None         # (tâm x ô 1, tâm y, hệ số, cỡ ô) của dãy ô trụ
        self._next = {"top": 0.0, "bar": 0.0}
        self._lost = {"top": 0, "bar": 0}
        self._seen = {}         # chữ vừa đọc của từng ô, hình chưa đổi thì khỏi đọc lại

    # ---------------------------------------------------------------- đọc
    def read(self, img: np.ndarray, panel=True) -> Hud:
        if img.shape[:2] != self.size:
            self._forget(img.shape[:2])
        hud = Hud()
        for name, part in (("top", self._read_top), ("bar", self._read_bar)):
            if getattr(self, name) is None:
                if self.now() < self._next[name]:
                    continue
                self._next[name] = self.now() + self.RETRY
            if part(img, hud):
                self._lost[name] = 0
            elif getattr(self, name) is not None:
                self._lost[name] += 1
                if self._lost[name] >= self.PATIENCE:
                    setattr(self, name, None)
        if self.top:
            hud.skip = self.find_skip(img)
        if panel:
            hud.panel = self.read_panel(img)
        return hud

    def _cached(self, img, name, box, read):
        """Hình trong khung chưa đổi so với lần trước thì dùng lại kết quả cũ."""
        image = _clip(img, *box)
        old = self._seen.get(name)
        # Xét chỗ khác nhau nhiều nhất chứ không lấy trung bình: 0:29 và 0:20 chỉ khác nhau vài điểm ảnh.
        if (old is not None and old[0].shape == image.shape and image.size
                and cv2.blur(cv2.absdiff(old[0], image), (3, 3)).max() < 16):
            return old[1]
        result = read()
        self._seen[name] = (image.copy(), result)
        return result

    def _text(self, img, name, box, allowed="") -> tuple[str, float]:
        return self._cached(img, name, box, lambda: vision.read_chars(_clip(img, *box), allowed))

    def _lines(self, img, area, zoom):
        x0, y0 = max(0, round(area[0])), max(0, round(area[1]))
        for a, b, c, d in vision.find_lines(_clip(img, *area), zoom):
            yield x0 + a, y0 + b, x0 + c, y0 + d

    def _find_top(self, img) -> bool:
        """Đọc các dòng chữ căn giữa ở mép trên để biết HUD nằm đâu và đang co giãn bao nhiêu."""
        h, w = img.shape[:2]
        at, rows = {"hp": HP_Y, "wave": WAVE_Y, "timer": TIMER_Y}, {}
        for box in sorted(self._lines(img, (w * .4, 0, w * .6, h * .18), 2.5 * 1280 / w), key=lambda b: b[1]):
            if abs((box[0] + box[2]) / 2 - w / 2) < .03 * w:
                text = re.sub(r"\s", "", vision.read_chars(_clip(img, *box))[0]).upper()
                for name, pattern in (("wave", r"W.VE\W?\w{0,3}"), ("timer", r"\d\d\W?\d\d|[IL1]NF"),
                                      ("hp", r"[\d,.OQ]+\W?[A-Z]{1,3}")):
                    if re.fullmatch(pattern, text):
                        rows.setdefault(name, (box[1] + box[3]) / 2)
                        break
        names = [n for n in at if n in rows]
        if len(names) < 2:
            return False
        first, last = names[0], names[-1]   # hai dòng xa nhau nhất cho hệ số chính xác nhất
        s = (rows[last] - rows[first]) / (at[last] - at[first])
        if not .5 < s * 1280 / w < 3:
            return False
        self.top = (w / 2, rows[first] - (at[first] - HP_Y) * s, s)
        return True

    def _read_top(self, img, hud) -> bool:
        """HP, wave và giờ: ba dòng căn giữa ở mép trên."""
        if self.top is None and not self._find_top(img):
            return False
        cx, y, s = self.top
        rows = {}
        for box in self._lines(img, (cx - 70 * s, y - 12 * s, cx + 70 * s, y + 44 * s), 2 / s):
            off = (box[1] + box[3]) / 2 - y + HP_Y * s
            for name, at in (("hp", HP_Y), ("wave", WAVE_Y), ("timer", TIMER_Y)):
                if abs(off - at * s) < 6 * s and abs((box[0] + box[2]) / 2 - cx) < 12 * s:
                    rows.setdefault(name, box)
        if "hp" in rows:
            text, sure = self._text(img, "hp", rows["hp"], "0123456789,.HP ")
            if re.match(r"\d", text) and sure > .6:
                hud.hp = _number(text)
        if "wave" in rows:
            text, sure = self._text(img, "wave", rows["wave"], "WAVE 0123456789")
            m = re.search(r"VE ?(\d{1,3})$", text)
            if not m:   # giao diện bị dịch sang tiếng khác: chỉ lấy con số ở cuối dòng
                text, sure = self._text(img, "wave*", rows["wave"])
                m = re.search(r"(?<!\d)(\d{1,3})$", text.strip())
            if m and sure > .6:
                hud.wave = int(m[1])
        if "timer" in rows:
            hud.timer = self._cached(img, "timer", rows["timer"], lambda: read_clock(img, rows["timer"]))
        return hud.wave is not None or hud.timer is not None

    def _find_bar(self, img) -> bool:
        """Tìm dòng số trụ "15/140" ở góc dưới, từ đó suy ra hệ số co giãn và vị trí 6 ô."""
        h, w = img.shape[:2]
        boxes = self._lines(img, (w * .58, h * .84, w * .85, h), 2 * 1280 / w)
        for box in sorted(boxes, key=lambda b: -b[1]):
            if self._count(img, box):
                s = (box[0] - w / 2) / CASH_X
                if .5 < s * 1280 / w < 3:
                    self.bar = self._fit_slots(img, (box[1] + box[3]) / 2 - CASH_GAP / 2 * s, s)
                    return True
        return False

    @staticmethod
    def _count(img, box) -> tuple[int, int] | None:
        """"15/140" -> (15, 140). Dấu gạch chéo mảnh nên đôi khi bị bỏ sót, cắt ảnh lệch đi một chút là đọc ra."""
        for pad in (0, 1, 2, 3, -1):
            text, sure = vision.read_chars(_clip(img, box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad), "0123456789/")
            m = re.fullmatch(r"/?(\d{1,3})/(\d{2,3})", text)
            if m and sure > .6 and int(m[1]) <= int(m[2]):
                return int(m[1]), int(m[2])
        return None

    def _read_bar(self, img, hud) -> bool:
        """Số tiền và số trụ bên phải dãy ô."""
        if self.bar is None and not self._find_bar(img):
            return False
        _, y, s, _ = self.bar
        left, rows = img.shape[1] / 2 + CASH_X * s, {}
        for box in self._lines(img, (left - 8 * s, y - 24 * s, left + 125 * s, y + 24 * s), 2 / s):
            for name, at in (("cash", -CASH_GAP / 2), ("towers", CASH_GAP / 2)):
                if abs((box[1] + box[3]) / 2 - y - at * s) < 7 * s and box[0] < left + 8 * s < box[2]:
                    rows[name] = (max(box[0], left - 2 * s), *box[1:])    # bỏ phần biểu tượng dính vào chữ
        if "towers" in rows:
            count = self._cached(img, "towers", rows["towers"], lambda: self._count(img, rows["towers"]))
            hud.towers, hud.limit = count or (None, None)
        if "cash" in rows:
            text, sure = self._text(img, "cash", rows["cash"], "$0123456789,.")
            if re.fullmatch(r"[$5]\d[\d,.]*", text) and sure > .6:    # ký tự đầu luôn là $, có khi bị đọc thành 5
                hud.cash = _number(text[1:])
        hud.selected = self._selected(img)
        return hud.towers is not None or hud.cash is not None

    @staticmethod
    def _fit_slots(img, y, s):
        """(tâm x ô 1, tâm y, hệ số, cỡ ô): chỉnh cho khớp viền xanh vì tỉ lệ ô khác nhau giữa các máy."""
        x = img.shape[1] / 2 - 2.5 * SLOT_STEP * s
        total = cv2.integral(cv2.dilate((dominance(img) > 40).astype(np.uint8), np.ones((2, 2), np.uint8)))
        best = (-1.0, None)
        for size in np.arange(.72, .84, .01) * SLOT_STEP * s:
            for cy in np.arange(y - 5 * s, y + 3.1 * s, 1.0):
                score, r = 0.0, size / 2
                for k in range(6):
                    cx = x + k * SLOT_STEP * s
                    for box in ((cx - .7 * r, cy - r, cx + .7 * r, cy - r + 1), (cx - .7 * r, cy + r - 1, cx + .7 * r, cy + r),
                                (cx - r, cy - .7 * r, cx - r + 1, cy + .7 * r), (cx + r - 1, cy - .7 * r, cx + r, cy + .7 * r)):
                        score += _mean(total, *box)
                if score > best[0]:
                    best = (score, (float(x), float(cy), float(s), float(size)))
        return best[1]

    def slot(self, number) -> tuple[int, int]:
        """Tâm của ô trụ 1-6 trên màn hình."""
        x, y, s, _ = self.bar
        return round(x + SLOT_STEP * (number - 1) * s), round(y)

    def slot_at(self, x, y) -> int:
        """Ô trụ nằm dưới điểm (x, y), kể cả nhãn giá bên dưới; 0 nếu không phải."""
        if self.bar is None:
            return 0
        x0, y0, s, size = self.bar
        k = round((x - x0) / (SLOT_STEP * s))
        inside = abs(x - x0 - k * SLOT_STEP * s) <= size / 2 + 2 and -size / 2 - 2 <= y - y0 <= size / 2 + 20 * s
        return k + 1 if 0 <= k < 6 and inside else 0

    def _selected(self, img) -> int:
        """Ô đang cầm trên tay được tô xanh sáng thay vì đen; chỉ xét sát góc vì hình trụ che phần giữa."""
        x, y, s, size = self.bar
        a, b, fills = size * .28, size * .41, []
        for k in range(6):
            cx = x + SLOT_STEP * s * k
            cells = (_clip(img, cx - b, y + a, cx - a, y + b), _clip(img, cx + a, y + a, cx + b, y + b),
                     _clip(img, cx + a, y - b, cx + b, y - a))
            fills.append(sorted(float(np.median(dominance(c))) if c.size else 0 for c in cells)[1])
        top = max(fills)
        return fills.index(top) + 1 if top > 45 and top > sorted(fills)[-2] + 25 else 0

    def prices(self, img) -> list[int | None]:
        """Giá ghi dưới từng ô trụ."""
        if self.bar is None:
            return [None] * 6
        x, y, s, size = self.bar
        out = []
        for k in range(6):
            cx, price = x + SLOT_STEP * k * s, None
            for box in self._lines(img, (cx - 25 * s, y + size / 2 - 3 * s, cx + 25 * s, y + size / 2 + 22 * s), 2 / s):
                text, sure = vision.read_chars(_clip(img, *box), "$0123456789,.")
                if text[:1] == "$" and sure > .6:
                    price = _number(text)
            out.append(price)
        return out

    # ---------------------------------------------------------------- hộp skip wave
    def find_skip(self, img):
        """Tâm nút ✓: cặp ô vuông đỏ - vàng chanh cùng hàng ở dưới đồng hồ (thanh máu boss đẩy nó xuống)."""
        cx, y, s = self.top
        x0, y0 = max(0, round(cx - 80 * s)), max(0, round(y + 38 * s))
        area = _clip(img, x0, y0, cx + 80 * s, y0 + 190 * s)
        if area.size == 0:
            return None
        hue, sat, val = cv2.split(cv2.cvtColor(area, cv2.COLOR_BGR2HSV))
        lime = ((hue >= 27) & (hue <= 42) & (sat > 150) & (val > 170)).astype(np.uint8)
        red = (((hue <= 6) | (hue >= 172)) & (sat > 130) & (val > 110)).astype(np.uint8)
        for box in self._squares(lime, s):
            for other in self._squares(red, s):
                if abs(box[1] - other[1]) <= 4 * s and 80 * s <= box[0] - other[0] <= 110 * s:
                    return x0 + round(box[0]), y0 + round(box[1])
        return None

    @staticmethod
    def _squares(mask, s):
        """Tâm các ô vuông khoảng 28 px trong mặt nạ."""
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        for x, y, w, h, area in stats[1:count]:
            if 20 * s <= w <= 38 * s and 20 * s <= h <= 38 * s and area >= .4 * w * h:
                yield x + w / 2, y + h / 2

    def messages(self, img) -> Counter:
        """Các thông báo đang hiện dưới đồng hồ và số dòng của từng loại, ví dụ {"invalid": 1} sau khi đặt trụ hỏng."""
        rows, found = [], Counter()
        if self.top is None:
            return found
        cx, y, s = self.top
        for x0, y0, x1, y1 in self._lines(img, (cx - 150 * s, y + 52 * s, cx + 150 * s, y + 200 * s), 2 / s):
            row = next((r for r in rows if abs((r[1] + r[3] - y0 - y1) / 2) < 6 * s), None)
            if row:     # chữ đang mờ dần hay bị tách làm nhiều khung trên cùng một dòng
                row[:] = min(row[0], x0), min(row[1], y0), max(row[2], x1), max(row[3], y1)
            else:
                rows.append([x0, y0, x1, y1])
        for box in rows:
            if abs((box[0] + box[2]) / 2 - cx) < 25 * s and box[2] - box[0] > 75 * s:
                text = re.sub(r"[^A-Z]", "", vision.read_chars(_clip(img, *box))[0].upper())
                for words, meaning in MESSAGES:
                    if difflib.SequenceMatcher(None, text[:len(words) + 3], words).ratio() > .72:
                        found[meaning] += 1
                        break
        return found

    # ---------------------------------------------------------------- bảng trụ
    @staticmethod
    def find_panel(img):
        """Khung viền vàng chanh của bảng trụ bên trái màn hình: (x, y, rộng, cao) hoặc None."""
        h, w = img.shape[:2]
        img = img[:, :int(w * .45)]
        hue, sat, val = cv2.split(cv2.cvtColor(img, cv2.COLOR_BGR2HSV))
        lime = (hue >= 30) & (hue <= 56) & (sat > 90) & (val > 95)
        # Giữa hai cạnh bên, viền chuyển dần sang xanh lá sẫm nên thử cả hai cách lọc màu.
        for mask in (lime, dominance(img) > 28):
            rect = _find_frame(lime, cv2.dilate(mask.astype(np.uint8), np.ones((1, 3), np.uint8)) > 0, h, w)
            if rect:
                return rect
        return None

    @staticmethod
    def icons(img, panel: Panel) -> dict[str, int | None]:
        """Các nút kỹ năng xếp ngang bên phải bảng trụ: phím -> số giây còn phải hồi chiêu (None = dùng được)."""
        x, y, w, _ = panel.rect
        u, out = w / 217, {}
        for k in range(4):
            left, top = x + w + (12 + 76 * k) * u, y + 8 * u
            box = _clip(img, left - 6 * u, top, left + 72 * u, top + 72 * u)
            if min(box.shape[:2]) < 60 * u:
                break
            # Ô vuông viền xanh, nền gần như đen.
            lime = dominance(box) > 22
            sides = (lime[round(54 * u):, round(12 * u):round(62 * u)].mean(axis=1).max(),
                     lime[round(10 * u):round(54 * u), :round(14 * u)].mean(axis=0).max(),
                     lime[round(14 * u):round(54 * u), round(60 * u):].mean(axis=0).max())
            if min(sides) < .45 or np.median(box[round(18 * u):round(50 * u), round(12 * u):round(20 * u)]) > 65:
                break
            letter, _ = vision.read_chars(_clip(img, left + 2 * u, top + u, left + 19 * u, top + 18 * u), "GHJX")
            text, sure = vision.read_chars(_clip(img, left + 12 * u, top + 14 * u, left + 51 * u, top + 48 * u), "0123456789")
            out[(letter[:1] or "GHJX"[k]).lower()] = int(text) if text and len(text) <= 3 and sure > .8 else None
        return out

    def read_panel(self, img) -> Panel | None:
        rect = self.find_panel(img)
        if rect is None:
            return None
        x, y, w, h = rect
        full, single = h, False
        # Dòng chế độ ngắm nằm ở chỗ cố định: so với chiều cao để biết bảng có một hay hai nhánh nâng cấp.
        area = _clip(img, x + .2 * w, y + .495 * h, x + .8 * w, y + .625 * h)
        mark = ((area.min(axis=2) > 150) | (dominance(area) > 60)).sum(axis=1) >= 3
        row = next(((a + b) / 2 for a, b in _runs(mark) if b - a >= 4 * w / 217), None)
        if row is not None and (.495 * h + row) / PANEL_TARGET > 1.05 * h:
            full, single = h * 465 / 420, True

        def line(at, a, b, half=.018, allowed=""):
            cy = y + at * full
            return self._text(img, f"panel {at:.3f} {a} {allowed[:1]}",
                              (x + a * w, cy - half * full, x + b * w, cy + half * full), allowed)

        def money(text, sure) -> int | None:
            # Ký tự đầu luôn là $, chữ nhỏ nên có khi bị đọc thành 5.
            return _number(re.sub(r"^[$5]", "", text)) if sure > .5 else None

        panel = Panel(rect)
        bottom = h / full - (1 - PANEL_SELL) * (1.15 if single else 1)
        panel.sell = money(*line(bottom, .17, .5, allowed="$0123456789,."))
        panel.spent = money(*line(PANEL_SPENT, .6, .97, allowed="$0123456789,."))
        text, sure = line(PANEL_NAME, .08, .92, .026)
        if sure > .5:
            panel.name = re.sub(r"[^\w -]", "", text).strip().upper()
        text, sure = line(PANEL_TARGET, .3, .7)
        if sure > .5:
            text = re.sub(r"[^A-Z]", "", text.upper())
            panel.target = next(iter(difflib.get_close_matches(text, MODES, 1, .6)), text)
        for side, at in ((("top", SINGLE_PATH),) if single else PANEL_PATHS.items()):
            panel.paths[side] = self._read_path(img, x, y + at * full, w, line, at, money)
        if panel.spent is None and panel.sell is None:
            return None     # chỉ là thứ gì đó màu xanh trên bản đồ
        return panel

    @staticmethod
    def _read_path(img, x, cy, w, line, at, money) -> Path:
        out, u = Path(), w / 217
        pips = []
        for k in range(5):
            px = x + (.43 + .095 * k) * w
            pips.append(float(np.median(_clip(img, px - 4 * u, cy - 8 * u, px + 4 * u, cy + 8 * u)[:, :, 1])))
        out.level = next((i for i, v in enumerate(pips) if v < 140), 5)
        text, sure = line(at + .022, .1, .37, .015)
        text = text.upper().replace(" ", "")
        if sure > .4 and "MAX" in text:
            out.maxed, out.level = True, 5
        elif sure > .4 and re.search(r"[$S5]?[\dOI,.]{2,}$", text):
            out.price = money(*line(at + .022, .1, .37, .015, "$0123456789,."))
        elif re.search("PATH|LOCK", line(at, .38, .88, .025)[0].upper()):
            out.locked = True
        elif out.level == 5:
            out.maxed = True
        return out


class Tracker:
    """Gom các lần đọc thành trạng thái trận đáng tin: bỏ số đọc nhầm, tự đếm tiếp khi đồng hồ bị che."""

    def __init__(self):
        self.wave = 0           # 0 = trận chưa bắt đầu
        self.log = []           # [(thời điểm, wave, số giây còn lại hoặc None)]
        self._new = None        # (wave lạ vừa thấy, lúc thấy lần đầu, số lần thấy)
        self._ends = []         # [(lúc đọc, thời điểm đồng hồ về 0)] trong vài giây gần nhất
        self._end = None

    def feed(self, now: float, hud: Hud) -> None:
        if hud.wave is not None and hud.wave != self.wave:
            value, since, times = self._new if self._new and self._new[0] == hud.wave else (hud.wave, now, 0)
            self._new = (value, since, times + 1)
            # Lần đầu phải thấy cả đồng hồ chạy: lúc bỏ phiếu game có thể hiện một số wave không có thật.
            # Wave chỉ tăng từng nấc; nhảy xa hay lùi lại (chơi trận mới, tua lại) phải thấy liên tục mới tin.
            near = self.wave and 0 < value - self.wave <= 2
            if value > 0 and times >= 1 and (near or now - since >= 1) and (self.wave or hud.timer is not None):
                self.wave, self._new, self._end = value, None, None
                self._ends = [e for e in self._ends if e[0] >= since]
                self.log = [e for e in self.log if e[0] < since]
        elif hud.wave is not None:
            self._new = None
        if hud.timer is not None:
            self._ends.append((now, now + hud.timer))
        self._ends = [e for e in self._ends if now - e[0] < 4]
        if self._ends:      # số đúng thì mọi lần đọc đều chỉ về cùng một thời điểm hết giờ
            best = max(reversed(self._ends), key=lambda e: sum(abs(e[1] - o[1]) <= 1.2 for o in self._ends))
            same = [o[1] for o in self._ends if abs(best[1] - o[1]) <= 1.2]
            if len(same) >= 2:
                self._end = sum(same) / len(same)
        if self.wave:
            self.log.append((now, self.wave, self.left(now)))

    def left(self, now: float) -> int | None:
        """Số giây còn lại của wave."""
        return None if self._end is None else max(0, round(self._end - now))

    def at(self, when: float) -> tuple[int, int | None]:
        """(wave, số giây còn lại) ở một thời điểm đã qua."""
        i = bisect.bisect_right(self.log, when, key=lambda e: e[0])
        if not i:
            return (0, None) if not self.log or self.log[0][0] - when > 1.5 else self.log[0][1:]
        return self.log[i - 1][1:]
