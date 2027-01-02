"""Hiểu một trận đấu ngay trong lúc người chơi đang chơi.

Chỉ ghi phím và chuột thì mới biết tay đã làm gì. Ở đây mỗi thao tác được đối chiếu với những gì hiện ra sau
đó trên màn hình (số trụ, bảng trụ, tiền, wave, đồng hồ) để biết nó có nghĩa gì và có thành công không: đặt
trụ nào, nâng nhánh nào lên cấp mấy, bán, đổi chế độ ngắm, dùng kỹ năng, bấm skip. Thao tác hụt thì bỏ.
"""
from __future__ import annotations

import difflib
import math
import re
import time
from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from . import hud, model, vision
from .backend import frame
from .camera import STILL, Locator, View, motion
from .hud import Hud, Panel, Tracker
from .recorder import build_steps

SIDES = ("top", "bottom")
MOVE_KEYS = {"w", "a", "s", "d", "space", "up", "down", "left", "right", "i", "o"}
REVIEW = "Xem lại: "        # mở đầu ghi chú của những bước chưa chắc


def alike(a: str, b: str) -> float:
    """Hai tên trụ giống nhau bao nhiêu (0-1); OCR thỉnh thoảng sai hoặc thừa một chữ."""
    return difflib.SequenceMatcher(None, re.sub(r"\W", "", a.upper()), re.sub(r"\W", "", b.upper())).ratio()


# Nút ở màn chọn map và chọn độ khó. OCR hay đọc sai một chữ nên đưa về đúng tên.
BUTTONS = ("READY", "BEGIN", "CHANGE MAPS", "OVERRIDE MAP")
RANKS = {"EASY", "NORMAL", "MEDIUM", "INTERMEDIATE", "HARD", "INSANE", "EXPERT", "EXTREME", "IMPOSSIBLE", "NIGHTMARE"}


def bare(text) -> str:
    """Bỏ phần đếm phiếu ở cuối, vì "READY [0/1]" đổi số liên tục."""
    return re.sub(r"\s*(\[|\W*\d+/\d+).*$", "", text).strip()


def text_at(img, x, y, board=False) -> str:
    """Chữ trên nút vừa được bấm, rỗng nếu chỗ đó không có chữ. board: tên map trên bảng map vừa được bấm."""
    ox, oy = max(0, x - 200), max(0, y - 150)
    best = (math.inf, "")
    for (x0, y0, x1, y1), text, sure in vision.read_lines(img[oy:y + 150, ox:x + 200]):
        side, above, below = max(x0 + ox - x, 0, x - x1 - ox), max(y - y1 - oy, 0), max(y0 + oy - y, 0)
        text = bare(text)
        letters = re.sub(r"[\W\d_]", "", text).upper()
        if sure <= .7 or len(letters) < 3:
            continue
        off = math.hypot(side, above, below)
        if board:   # tên map nằm ở nửa dưới bảng, rồi tới độ khó của map và số phiếu
            mine = (side <= 60 and above <= 70 and below <= 130
                    and letters not in RANKS and not letters.startswith(("VOTE", "CREATOR")))
        else:       # bấm vào mép nút thì từ đó tới chữ vẫn cùng một màu nền
            mine = off <= 28 or side <= 60 and off == side and _one_color(img, y, x, x0 + ox if x < x0 + ox else x1 + ox)
        if mine:
            best = min(best, (off, text))
    return next((name for name in BUTTONS if alike(name, best[1]) >= .75), best[1])


def card_at(lines, img, x, y) -> str:
    """Tên thẻ vừa bấm ở các màn "Choose a ..." của sảnh (Solo, Survival, Easy...), rỗng nếu không phải màn đó.

    Tên nằm ở đầu thẻ, cách chỗ bấm khá xa, và có thẻ rộng thẻ hẹp nên phải tìm đường viền ngăn giữa hai thẻ.
    """
    title = next((box for box, text, _ in lines if re.match(r"CHOOSE ?A", text.upper())), None)
    if title is None:
        return ""
    names = sorted((line for line in lines if line[0][1] > title[3] and len(re.sub(r"[\W\d_]", "", line[1])) >= 3
                    and title[0] - 350 < line[0][0] < title[2] + 350), key=lambda line: line[0][1])
    rows = []
    for line in names:      # dòng phụ ngay dưới tên ("Private Lobby") nằm gần, hàng thẻ kế tiếp thì nằm xa
        if not rows or line[0][1] - rows[-1][0][0][1] > 90:
            rows.append([])
        if line[0][1] - (rows[-1] or [line])[0][0][1] < 18:
            rows[-1].append(line)
    row = next((sorted(r) for r in reversed(rows) if r[0][0][1] - 30 < y), None)
    if not row:
        return ""
    top = round(row[0][0][1])
    gray = img[top:top + 120].mean(axis=2)
    edge = np.percentile(np.abs(gray[:, 2:] - gray[:, :-2]), 30, axis=0)
    for line, after in zip(row, row[1:]):
        a, b = round(line[0][2]) + 3, round(after[0][0]) - 3
        if b - a > 4 and x < a + int(edge[a:b].argmax()):
            return line[1].strip()
    return row[-1][1].strip()


def vote_prompt(lines) -> str:
    """Tên map trên lời nhắc "[E] Vote" khi đứng gần bảng map, rỗng nếu không thấy."""
    for (x0, y0, _, _), text, _ in lines:
        if re.sub(r"\W", "", text).upper() == "VOTE":
            above = [(y0 - b[1], name) for b, name, _ in lines if 8 < y0 - b[1] < 45 and abs(b[0] - x0) < 25]
            if above:
                return min(above)[1].strip().upper()
    return ""


def _one_color(img, y, a, b) -> bool:
    a, b = sorted((round(a), round(b)))
    strip = img[max(0, y - 2):y + 3, a:b + 1].reshape(-1, b - a + 1, 3).mean(axis=0)
    return float((strip.max(axis=0) - strip.min(axis=0)).max()) < 30


@dataclass(eq=False)
class Tower:
    slot: int
    x: float                # theo góc camera chuẩn
    y: float
    at: float
    levels: list = field(default_factory=lambda: [0, 0])
    prices: list = field(default_factory=lambda: [0, 0])    # giá cấp kế tiếp đọc được lần cuối
    mode: str = ""
    alive: bool = True
    ghost: bool = False     # người ghi đã bỏ trụ này ra khỏi macro


@dataclass(eq=False)
class Move:
    """Một bước đã hiểu."""
    at: float
    kind: str
    wave: int
    left: int | None
    tower: Tower | None = None
    values: dict = field(default_factory=dict)
    note: str = ""


@dataclass(eq=False)
class Click:
    """Một cú click lên bản đồ, chưa biết là đặt trụ, chọn trụ hay không có gì."""
    at: float
    x: float
    y: float
    sure: bool          # đo được góc camera lúc click
    slot: int           # ô trụ đang cầm
    turns: int
    shift: bool


def _around(img, x, y):
    return img[max(0, y - 20):y + 20, max(0, x - 48):x + 48].copy()


@dataclass(eq=False)
class Pressed:
    """Một nút bấm ngoài trận (hoặc phím E trước bảng map) đã chụp hình, chờ lúc rảnh mới đọc chữ."""
    at: float
    x: int
    y: int
    img: np.ndarray
    vote: bool = False
    later: np.ndarray | None = None     # vùng quanh nút một lúc sau khi bấm


class Learner:
    MOST = 60           # số khung hình chờ đọc tối đa, mỗi khung gần 3 MB
    WAIT = 2.5          # chờ màn hình xác nhận một thao tác tối đa (giây)

    def __init__(self, settings, reader, locator=None, say=None):
        """locator: biết góc camera (camera.Locator), None thì giữ nguyên toạ độ màn hình.
        say(text, odd=False): báo cho người chơi biết vừa hiểu được gì, odd = chuyện bất thường.
        """
        self.reader, self.locator = reader, locator
        self.say = say or (lambda text, odd=False: None)
        self.track = Tracker()
        self.stretch = 1.0                      # khung hình đang bị bóp ngang bao nhiêu lần (backend.stretch)
        self.ready = False                      # đã vào trận; trước đó mọi cú click đều là bấm nút
        self.opened = -math.inf                 # lúc bắt đầu đặt trụ được
        self.paths = {settings["key_upgrade_top"]: "top", settings["key_upgrade_bottom"]: "bottom"}
        self.sell_key, self.cancel_key = settings["key_sell"], settings["key_cancel"]
        self.target_keys = {settings["key_target"], "c", "v"}
        self.abilities = {settings["key_ability"]: "g", "h": "h", "j": "j", "x": "x"}
        self.moves: list[Move] = []
        self.towers: list[Tower] = []
        self.names: dict[int, Counter] = {}     # ô trụ -> các tên đọc được trên bảng
        self.costs: dict[int, int] = {}         # ô trụ -> giá đặt
        self.raw: list[tuple] = []              # thao tác không hiểu được, giữ nguyên
        self.buttons: dict[float, dict] = {}    # lúc click -> bước bấm nút đã hiểu
        self.pressed: list[Pressed] = []        # nút đã bấm mà chưa đọc chữ
        self.shots: dict[float, object] = {}    # lúc click -> khung hình, chỉ giữ vài giây
        self.snaps: dict[float, object] = {}    # lúc click -> ảnh nhỏ quanh chỗ click không hiểu được
        self.view, self.img, self.said = Hud(), None, set()
        self.seen_bar = self.seen_panel = -math.inf
        self.count: int | None = None
        self.cash: list[tuple] = []             # [(thời điểm, tiền)] vài giây gần nhất
        self.held, self.mine = set(), set()     # phím bổ trợ đang giữ; phím, nút đã hiểu và chưa nhả
        self.slot, self.last_slot, self.slot_at, self.turns = 0, 0, -math.inf, 0
        self.clicks: list[Click] = []
        self.picking: Click | None = None       # cú click có thể vừa chọn trụ khác
        self.current: Tower | None = None       # trụ của bảng đang mở
        self.presses: list[tuple] = []          # [(lúc bấm, nhánh, nâng hết cỡ?)] chờ bảng trụ xác nhận
        self.late: list[tuple] = []             # như trên kèm trụ, bảng đã đóng trước khi kịp thấy kết quả
        self.selling: list[tuple] = []          # [(lúc bấm, trụ)]
        self.aimed = -math.inf                  # lần cuối đổi chế độ ngắm
        self.casting: list | None = None        # [lúc bấm, bước, cú click sau đó]
        self.early: list[tuple] = []            # [(lúc bấm, kỹ năng)] bấm khi chưa kịp thấy bảng của trụ vừa chọn
        self.unsaid: list[Move] = []            # bước đã hiểu nhưng chưa báo
        self._panel: Panel | None = None        # bảng ở lần nhìn trước
        self._priced = (-math.inf, 0)
        self._judged = -math.inf                # đã xét tiền cho các phím nâng cấp muộn tới lúc này

    # ---------------------------------------------------------------- kết quả
    def name_of(self, slot) -> str:
        names = self.names.get(slot)
        text = names.most_common(1)[0][0] if names else f"Trụ ô {slot}"
        return text if len(text) <= 3 or not names else text.title()

    def labels(self) -> dict[Tower, str]:
        """Tên từng trụ trong macro: Minigunner #1, Minigunner #2..."""
        out, count = {}, Counter()
        for tower in self.towers:
            if not tower.ghost:
                name = self.name_of(tower.slot)
                count[name] += 1
                out[tower] = f"{name} #{count[name]}"
        return out

    def steps(self) -> list[dict]:
        """Các bước đã hiểu tới lúc này."""
        return [step for _, _, step in self._steps()]

    def _steps(self) -> list[tuple]:
        """[(lúc bắt đầu, lúc kết thúc, bước)]"""
        labels, out = self.labels(), []
        for m in self.moves:
            values = dict(m.values)
            if m.tower:
                values["tower"] = labels[m.tower]
            if m.kind == "place":
                values.update(key=str(m.tower.slot), x=round(m.tower.x), y=round(m.tower.y),
                              cost=self.costs.get(m.tower.slot, 0))
            out.append((m.at, m.at, model.new_step(m.kind, note=m.note, wave=m.wave, delay=0,
                                                   left=-1 if m.left is None else m.left, **values)))
        return out

    def finish(self) -> tuple[list[dict], list[dict]]:
        """(các bước trước khi vào trận, các bước trong trận)."""
        self.read_buttons()
        self._judge_late(math.inf)
        moves, snaps = self._steps(), self._pictures()
        start = min([m[0] for m in moves[:1]] + [e[0] for e in self.track.log[:1]], default=math.inf)
        for begin, end, step in build_steps(self.raw, snaps, times=True):
            step = dict(self.buttons.get(begin, step))
            if begin >= start:
                wave, left = self.track.at(begin)
                step.update(wave=wave, left=-1 if left is None else left)
            moves.append((begin, end, step))
        moves.sort(key=lambda m: m[0])
        last, before, during = None, [], []
        for begin, end, step in moves:
            if begin >= start and not during:
                last = max(last or self.opened, self.opened)
            gap = 0 if last is None else max(0.0, begin - last)
            # Đã có wave và đồng hồ thì chỉ cần giữ nhịp của những thao tác sát nhau.
            if not step["wave"] or step["left"] < 0 or gap < 2:
                # Nút thì thấy là bấm được, không cần chờ lâu như lúc ghi.
                step["delay"] = round(min(gap, 1.5) if begin in self.buttons else gap, 3)
            last = end if last is None else max(last, end)
            (before if begin < start else during).append(step)
            step["_raw"] = begin not in self.buttons
        before = self._without_walk(before)
        for step in before + during:
            del step["_raw"]
        return self._last_choices(before), during

    @staticmethod
    def _without_walk(steps) -> list[dict]:
        """Đã hiểu là bỏ phiếu map thì bỏ mấy thao tác đi lại và xoay camera quanh đó: lúc chơi lại macro tự đi tới bảng."""
        vote = next((i for i, s in enumerate(steps) if s["type"] == "pick_map" and s["walk"]), None)
        if vote is None:
            return steps
        start = max((i for i in range(vote) if not steps[i]["_raw"]), default=-1)
        return [s for i, s in enumerate(steps) if i <= start or not s["_raw"] or s["type"] == "click"]

    @staticmethod
    def _last_choices(steps) -> list[dict]:
        """Đổi ý mấy lần thì chỉ lựa chọn cuối có nghĩa. CHANGE MAPS cũng bỏ: lúc chơi lại, cần đổi lượt thì macro tự đổi."""
        out, seen = [], set()
        for step in reversed(steps):
            what = step["type"] if step["type"] in ("pick_map", "pick_mode") else step.get("text")
            if what in seen or what == "CHANGE MAPS" and "pick_map" in seen:
                continue
            if what in ("pick_map", "pick_mode", *BUTTONS):
                seen.add(what)
            out.append(step)
        return out[::-1]

    def _pictures(self) -> dict[float, str]:
        return {t: vision.encode_photo(snap, 90) for t, snap in self.snaps.items() if not vision.is_flat(snap)}

    def plain(self) -> list[dict]:
        """Nguyên các thao tác phím chuột chưa diễn giải, khi không thấy trận TDX nào."""
        return build_steps(self.raw, self._pictures())

    def undo(self) -> str:
        """Bỏ bước vừa hiểu, khi người chơi biết mình làm nhầm."""
        if not self.moves:
            return ""
        move = self.moves[-1]
        text = self._title(move)
        if move.kind == "place":    # bỏ trụ thì bỏ luôn mọi thứ làm với trụ đó
            self._ghost(move.tower)
        else:
            self.moves.pop()
        self.say(f"Đã bỏ: {text}")
        return text

    def _ghost(self, tower):
        self.moves = [m for m in self.moves if m.tower is not tower]
        tower.ghost = True

    def _title(self, move) -> str:
        who = self.labels().get(move.tower, "") if move.tower else ""
        v = move.values
        return {"place": f"đặt {who}", "sell": f"bán {who}", "skip": "skip wave",
                "upgrade": f"nâng {who} {dict(model.PATHS).get(v.get('path'), '').lower()} lên cấp {v.get('level')}",
                "target": f"{who} ngắm {v.get('mode', '').lower()}",
                "ability": f"{who} dùng kỹ năng {v.get('which', '').upper()}"}[move.kind]

    def _emit(self, at, kind, tower=None, note="", **values) -> Move:
        move = Move(at, kind, *self.track.at(at), tower, values, note)
        i = len(self.moves)
        while i and self.moves[i - 1].at > at:
            i -= 1
        if not (tower and tower.ghost):
            self.moves.insert(i, move)
            self.unsaid.append(move)
        return move

    def open(self, now):
        """Trận vừa mở: từ giờ đặt trụ được."""
        self.ready, self.opened = True, now
        if self.view.towers is not None:
            self._count(now, self.view.towers)

    def _announce(self, now):
        """Báo những bước vừa hiểu. Trụ mới đặt thì đợi bảng trụ hiện ra để gọi đúng tên."""
        while self.unsaid:
            move = self.unsaid[0]
            if move.tower and move.tower.slot not in self.names and now - move.at < 2:
                return
            self.unsaid.pop(0)
            if move in self.moves:
                text = self._title(move)
                self.say(text[:1].upper() + text[1:] + (f" ({move.note})" if move.note else ""), bool(move.note))

    # ---------------------------------------------------------------- thao tác của người chơi
    @property
    def playing(self) -> bool:
        """Đang ở trong trận và dãy ô trụ đang hiện."""
        return self.ready and self.reader.bar is not None and self.view.towers is not None

    @property
    def tracking(self) -> bool:
        """Đang theo dõi được góc camera, nên mọi cú click đều quy được về góc chuẩn."""
        return self.ready and self.locator is not None

    def update(self, now, view: Hud, messages: set, events: list, img=None):
        """Một lần nhìn màn hình. events: những thao tác xảy ra trước lần nhìn này, đúng thứ tự."""
        for event in events:
            self._input(event)
        self._see(now, view, messages, img)
        for p in self.pressed:
            if p.later is None and img is not None and now - p.at > 1.5:
                p.later = img[max(0, p.y - 150):p.y + 150, max(0, p.x - 200):p.x + 200].copy()
        self.shots = {t: shot for t, shot in self.shots.items() if t > now - 10}

    def _input(self, event):
        at, what = event[0], event[1]
        if what == "scroll":
            mine = self.tracking
        else:
            name, down = (event[2], event[3]) if what == "key" else (event[4], event[5])
            if down:
                mine = self._key(at, name) if what == "key" else self._press(at, name, event[2], event[3])
                (self.mine.add if mine else self.mine.discard)((what, name))
            else:
                mine = (what, name) in self.mine
                self.mine.discard((what, name))
                self.held.discard(name)
        if not mine:
            self.raw.append(event)
            if at in self.shots and what == "mouse":
                x, y = event[2:4]
                self.snaps[at] = _around(self.shots[at], x, y)

    def _key(self, at, name) -> bool:
        """True nếu đã hiểu phím này, không cần giữ lại thao tác thô."""
        if name in ("shift", "ctrl"):
            self.held.add(name)
            return True
        if name in MOVE_KEYS:
            return self.tracking    # đi lại, xoay camera: đã tính vào toạ độ
        if not self.ready and name == "e" and at in self.shots:
            self._keep(Pressed(at, 640, 360, self.shots[at], vote=True))
        if not self.playing:
            return False
        placing = any(c.slot and not c.shift for c in self.clicks)     # vừa click đặt, có thể trụ đã lên mà chưa kịp thấy
        if placing and self.slot and (name in self.abilities or self.paths.get(name) == "top"):
            self.slot, self.slot_at = 0, at     # phím chỉ có tác dụng với trụ đã đặt, nên tay không còn cầm trụ
        if name in "123456":
            self._take(at, int(name))
        elif name == self.cancel_key:
            self.slot, self.slot_at = 0, at
        elif name == "r" and self.slot:
            self.turns += 1
            if placing and name in self.paths:
                self.presses.append((at, self.paths[name], "ctrl" in self.held))
        elif name in self.paths:
            self.presses.append((at, self.paths[name], "ctrl" in self.held))
        elif name == self.sell_key:
            self._sell(at)
        elif name in self.abilities:
            self._cast(at, self.abilities[name])
        elif name in self.target_keys:
            self.aimed = at
        else:
            return False
        return True

    def _take(self, at, slot):
        self.slot = 0 if self.slot == slot else slot
        self.last_slot, self.slot_at, self.turns = slot, at, 0

    def _sell(self, at):
        if self.current and not (self.selling and self.selling[-1][1] is self.current):
            self.selling.append((at, self.current))

    def _press(self, at, button, x, y) -> bool:
        if button != "left":
            return self.tracking    # chuột phải chỉ để xoay camera
        if not self.playing:
            if at in self.shots:
                self._keep(Pressed(at, x, y, self.shots[at]))
            return False
        slot = self.reader.slot_at(x, y)
        if slot:
            self._take(at, slot)
            return True
        skip, panel = self.view.skip, self.view.panel
        if skip and abs(y - skip[1]) < 24 and -130 < x - skip[0] < 24:
            if x > skip[0] - 24 and not any(m.kind == "skip" and at - m.at < 3 for m in self.moves[-3:]):
                self._emit(at, "skip")
            return True
        part = panel.part(x, y) if panel and not (self.slot and not panel.covers(x, y)) else ""
        if part in SIDES:
            self.presses.append((at, part, "ctrl" in self.held or x > panel.rect[0] + .76 * panel.rect[2]
                                 and y < panel.rect[1] + .6 * panel.rect[3]))
        elif part == "sell":
            self._sell(at)
        elif part == "target":
            self.aimed = at
        elif part and len(icons := list(self._icons())) > int(part):
            self._cast(at, icons[int(part)])
        elif not (panel and panel.covers(x, y)):
            click = Click(at, *self._spot(at, x, y), self.slot, self.turns, "shift" in self.held)
            self.clicks.append(click)
            if self.casting and at - self.casting[0] < 8 and self.casting[2] is None:
                self.casting[2] = click
            if not self.slot and not (self.early and at - self.early[-1][0] < 1.5):     # không phải chọn chỗ cho kỹ năng
                self.picking = click
        return True

    def _keep(self, pressed):
        if len(self.pressed) < self.MOST:
            self.pressed.append(pressed)

    def read_buttons(self, limit=math.inf):
        """Đọc hết các nút còn chờ, tối đa `limit` giây; quá giờ thì số còn lại chỉ nhớ hình."""
        end = time.perf_counter() + limit
        while self.pressed:
            self.read_button(look=time.perf_counter() < end)

    def read_button(self, look=True):
        """Xem nút bấm lâu nhất là nút gì, để lần sau tìm lại được dù nó nằm chỗ khác. look=False: chỉ nhớ hình."""
        p = self.pressed.pop(0)
        at, x, y, img = p.at, p.x, p.y, p.img
        if p.vote:
            area = img[int(img.shape[0] * .35):int(img.shape[0] * .85), int(img.shape[1] * .3):int(img.shape[1] * .75)]
            if look and (name := vote_prompt(vision.read_lines(area))):
                self.buttons[at] = model.new_step("pick_map", text=name, walk=True)
                self.say(f"Bỏ phiếu map “{name}”")
            return
        scene, text, card = hud.Scene(), "", ""
        if look:
            h, w = img.shape[:2]
            lines = vision.read_lines(img)
            scene, card = hud.scene_of(lines, w), card_at(lines, img, x, y)
            text = text_at(img, x, y)
        begin = scene.buttons.get("begin")
        if card:
            step = model.new_step("click_text", text=card, x=x, y=y, timeout=120, verify=True)
            self.say(f"Chọn “{card}”")
        elif scene.kind == "map" and text not in BUTTONS and (name := text_at(img, x, y, board=True)):
            step = model.new_step("pick_map", text=name, walk=False, x=x, y=y)
            self.say(f"Chọn map “{name}”")
        elif begin and text not in BUTTONS and abs(x - begin[0]) < 230 and y < begin[1]:
            # Tên độ khó vẽ đè lên hình nên OCR đọc không chắc, nhưng hình trên thẻ thì luôn giống nhau.
            step = model.new_step("pick_mode", image=vision.encode_photo(vision.patch(img, x, y, 64), 90),
                                  x=x - begin[0], y=y - begin[1])
            self.say("Chọn độ khó, đã nhớ hình trên thẻ")
        elif text:
            step = model.new_step("click_text", text=text, x=x, y=y, timeout=120, verify=True)
            self.say(f"Bấm nút “{text}”")
        elif not vision.is_flat(snap := _around(img, x, y)):
            step = model.new_step("click_image", image=vision.encode_photo(snap, 90), timeout=120)
            self.say("Bấm một nút không có chữ, đã nhớ hình")
        else:
            return
        self.buttons[at] = step
        if look and "verify" in step and not card and text not in BUTTONS and p.later is not None:
            # Một lúc sau khi bấm mà nút vẫn nằm yên đó thì lúc chơi lại chỉ bấm một lần.
            lx, ly = min(x, 200), min(y, 150)
            if step["type"] == "click_text":
                stays = alike(text_at(p.later, lx, ly), step["text"]) > .8
            else:
                area = (max(0, lx - 60), max(0, ly - 32), 120, 64)
                stays = vision.find(p.later, vision.decode_image(step["image"]), area) is not None
            if stays:
                step["verify"] = False

    def _spot(self, at, x, y) -> tuple[float, float, bool]:
        """Chỗ vừa click theo góc camera chuẩn, kèm có đo được góc camera hay không."""
        if self.locator is None:
            return x, y, True
        img = self.shots.get(at)
        if img is None:
            img = self.img
        pose = None if img is None else self.locator.measure(img, self.view.panel and self.view.panel.rect, self.stretch)
        return (x, y, False) if pose is None else (*pose.unmap(x, y), True)

    def _icons(self) -> dict:
        """Các nút kỹ năng của trụ đang chọn ở lần nhìn vừa rồi."""
        return self.reader.icons(self.img, self.view.panel) if self.view.panel and self.img is not None else {}

    def _choosing(self, at) -> bool:
        """Vừa click đặt hay chọn trụ mà chưa thấy kết quả: chưa biết phím bấm sau đó là cho trụ nào."""
        return self.picking is not None or any(c.slot and c.at < at for c in self.clicks)

    def _cast(self, at, which):
        if self.current is None or self._choosing(at):
            self.early.append((at, which))
            return
        icons = self._icons()
        if self.view.panel and icons.get(which, 1) is not None:
            return      # trụ không có kỹ năng này, hoặc đang hồi chiêu: bấm không có tác dụng
        move = self._emit(at, "ability", self.current, which=which)
        self.casting = [at, move, None]

    def _cast_early(self, now, messages):
        """Giờ đã biết đang chọn trụ nào: xét lại các phím kỹ năng bấm trước đó."""
        for cast in self.early[:]:
            at, which = cast
            if self.current and self.view.panel and (not self._choosing(at) or now - at > 2):
                self.early.remove(cast)
                if which in self._icons() and "cooldown" not in messages | self.said:
                    move = self._emit(at, "ability", self.current, which=which)
                    self.casting = [at, move, next((c for c in self.clicks if c.at > at), None)]
            elif now - at > self.WAIT:
                self.early.remove(cast)

    # ---------------------------------------------------------------- những gì màn hình cho thấy
    def _see(self, now, view, messages, img):
        self.track.feed(now, view)
        if view.cash is not None:
            self.cash = [c for c in self.cash if now - c[0] < 12] + [(now, view.cash)]
        if view.towers is not None:
            self.seen_bar = now
            if now - self.slot_at > .35 and view.selected != self.slot:
                self.slot, self.turns = view.selected, 0
                self.last_slot = view.selected or self.last_slot
            if self.ready:      # số trụ lúc game còn đang tải là số giả
                self._prices(now, img)
                self._count(now, view.towers)
        self.clicks = [c for c in self.clicks if now - c.at < self.WAIT]
        self.presses = [p for p in self.presses if now - p[0] < self.WAIT]
        self._judge_late(now - 2)
        self.selling = [s for s in self.selling if now - s[0] < self.WAIT]
        self._look_panel(now, view.panel)
        self._watch_cast(now, messages)
        self._announce(now)
        said, self.view, self.img = self.said, view, img
        if self.early:
            self._cast_early(now, messages | said)
        self.said = messages

    def _prices(self, now, img):
        at, tries = self._priced
        if img is not None and tries < 4 and now - at > 6 and len(self.costs) < 6:
            self._priced = (now, tries + 1)
            for slot, price in enumerate(self.reader.prices(img), 1):
                if price:
                    self.costs.setdefault(slot, price)

    def _count(self, now, count):
        """Số trụ trên màn hình đổi: có trụ vừa đặt được, vừa bán, hoặc vừa bị phá."""
        if self.count is None:
            self.count = count
            if count:
                self.say(f"Đã có {count} trụ đặt trước khi ghi, macro sẽ không biết vị trí của chúng", True)
            return
        changed, self.count = count - self.count, count
        for _ in range(max(0, changed)):
            self._placed(now)
        for _ in range(max(0, -changed)):
            if self.selling:
                self._sold(*self.selling.pop(0))
            else:
                self.say("Một trụ vừa bị phá", True)

    def _placed(self, now):
        ready = [c for c in self.clicks if c.at <= now - .03 and (c.slot or self.last_slot)]
        # Game cần một chút thời gian để trả lời, nên cú click vừa xong thường chưa phải cú vừa có kết quả.
        ready.sort(key=lambda c: (bool(c.slot), c.at <= now - .12, c.at))
        if not ready:
            self.say("Có thêm một trụ nhưng không thấy cú click đặt nó", True)
            return
        click = ready[-1]
        self.clicks.remove(click)
        slot, tower = click.slot or self.last_slot, None
        for old in self.towers:     # đặt được vào đúng chỗ cũ nghĩa là trụ cũ đã bị phá
            if old.alive and math.dist((old.x, old.y), (click.x, click.y)) < 10:
                old.alive = False
                if old.slot == slot and not old.ghost:
                    tower = old     # xây lại đúng trụ đó: vẫn là nó, chỉ về cấp 0
                    tower.alive, tower.levels, tower.prices, tower.mode = True, [0, 0], [0, 0], ""
        if tower is None:
            tower = Tower(slot, click.x, click.y, click.at)
            self.towers.append(tower)
        self._emit(click.at, "place", tower, "" if click.sure else REVIEW + "không đo được góc camera lúc đặt",
                   **({"rotate": click.turns} if click.turns else {}))
        if not click.shift:
            self._switch(tower, click.at)   # game tự mở bảng của trụ vừa đặt
            if self.picking is click:
                self.picking = None

    def _sold(self, at, tower):
        tower.alive = False
        if self.current is tower:
            self._switch(None)
        if at - tower.at < 12 and sum(m.tower is tower for m in self.moves) == 1:
            self._ghost(tower)
            self.say("Đặt rồi bán ngay: coi như đặt nhầm, bỏ cả hai")
        else:
            self._emit(at, "sell", tower)

    def _look_panel(self, now, panel):
        before, self._panel = self._panel, panel
        if panel is None:
            if before and self.current:
                self._confirm(now, before, False)       # lần nhìn cuối trước khi bảng đóng
            if now - self.seen_panel > .5:
                self._switch(None)
            return
        self.seen_panel = now
        if self.picking and now - self.picking.at > .1:
            click, found = self.picking, self._identify(panel, self.picking)
            same = before and before.name == panel.name and all(
                0 <= new - old <= len(self.presses) for old, new in zip(before.levels(), panel.levels()))
            if found or not same or now - click.at > .6:
                self.picking = None
                # Click ra chỗ trống (ví dụ nhắm kỹ năng) mà bảng vẫn y nguyên thì vẫn là trụ cũ.
                self._switch(found or (self.current if same else None), click.at)
        elif self.current is None or self.current.slot in self.names and panel.name and before and (
                alike(panel.name, self.name_of(self.current.slot)) < .5 and before.name == panel.name):
            last = self.clicks[-1] if self.clicks else None
            self._switch(self._identify(panel, last) if last else None, last.at if last else now)
        if self.current is None:
            return
        steady = before is not None and before.levels() == panel.levels()
        if steady and panel.name and (before.name == panel.name):
            self.names.setdefault(self.current.slot, Counter())[panel.name] += 1
        if steady and panel.levels() == (0, 0) and panel.spent and before.spent == panel.spent:
            self.costs[self.current.slot] = panel.spent
        self._confirm(now, panel, steady)
        if steady and before.target == panel.target and panel.target in model.MODES:
            self._aim(now, panel.target)

    def _switch(self, tower, since=math.inf):
        """Bảng trụ giờ là của trụ khác, None = đã đóng. Phím bấm từ lúc `since` là dành cho trụ mới."""
        if tower is self.current:
            return
        if self.current and not self.current.ghost:
            # Bảng còn mở khá lâu sau khi bấm mà cấp không đổi thì cú bấm đó không có tác dụng.
            self.late += [(*p, self.current) for p in self.presses if p[0] < since and self.seen_panel - p[0] < 1]
        self.presses = [p for p in self.presses if p[0] >= since] if tower else []
        self.current = tower

    def _identify(self, panel, click) -> Tower | None:
        """Bảng vừa mở là của trụ nào: gần chỗ click nhất, ưu tiên đúng tên và đúng cấp."""
        def cost(t):
            known = t.slot in self.names
            wrong = known and panel.name and alike(panel.name, self.name_of(t.slot)) < .6
            away = math.dist((t.x, t.y), (click.x, click.y)) if click.sure else 50
            return away + 60 * bool(wrong) + 12 * sum(abs(a - b) for a, b in zip(panel.levels(), t.levels))
        best = sorted((t for t in self.towers if t.alive), key=cost)[:2]
        if not best or cost(best[0]) >= 90 or not click.sure and len(best) > 1 and cost(best[1]) == cost(best[0]):
            return None
        return best[0]

    def _confirm(self, now, panel, steady):
        """Cấp trên bảng cao hơn cấp đã biết: đã nâng cấp thành công."""
        tower = self.current
        for i, side in enumerate(SIDES):
            path = panel.paths.get(side)
            if path is None or path.locked:
                continue
            mine = [p for p in self.presses if p[1] == side]
            gain = path.level - tower.levels[i]
            if gain > 0 and (steady or len(mine) >= gain or any(p[2] for p in mine)):
                self._raised(now, tower, i, path.level, mine)
            elif gain < 0 and steady and not mine:      # từng tin nhầm là đã nâng
                for move in [m for m in self.moves if m.tower is tower and m.values.get("path") == side
                             and m.values["level"] > path.level]:
                    self.moves.remove(move)
                tower.levels[i] = path.level
            if steady and path.level == tower.levels[i]:
                tower.prices[i] = path.price or 0
                for move in self.moves:     # giờ thì đã thấy tận mắt
                    if move.tower is tower and move.kind == "upgrade" and move.values["path"] == side:
                        move.note = ""

    def _raised(self, now, tower, i, level, presses):
        side = SIDES[i]
        presses = presses or [p[:3] for p in self.late if p[3] is tower and p[1] == side]
        full = next((p for p in presses if p[2]), None)
        for step in range(tower.levels[i] + 1, level + 1):
            if full:
                at, step = full[0], level
            else:
                at = presses.pop(0)[0] if presses else now
            self._emit(at, "upgrade", tower, path=side, level=step,
                       cost=tower.prices[i] if step == tower.levels[i] + 1 else 0)
            self.presses = [p for p in self.presses if p[0] != at]
            self.late = [p for p in self.late if p[0] != at]
            if full:
                break
        tower.levels[i], tower.prices[i] = level, 0

    def _judge_late(self, until):
        """Bảng đóng quá nhanh nên không thấy cấp mới: xem tiền có bị trừ đúng giá không."""
        for at, side, full, tower in [p for p in self.late if self._judged < p[0] <= until]:
            i = SIDES.index(side)
            price, level = tower.prices[i], min(5, tower.levels[i] + 1)
            before = [c for t, c in self.cash if at - 1.5 < t <= at]
            after = [c for t, c in self.cash if at < t < at + 2]
            if not price or full or not before or not after:
                continue
            known = sum(m.values.get("cost") or self.costs.get(m.tower.slot, 0) * (m.kind == "place")
                        for m in self.moves if m.tower and at - .5 < m.at < at + 2)
            if .8 * price <= before[-1] - min(after) - known <= 1.3 * price:
                self._emit(at, "upgrade", tower, REVIEW + "không kịp thấy bảng trụ sau khi nâng", path=side, level=level,
                           cost=price)
                tower.levels[i], tower.prices[i] = level, 0
                self.late = [p for p in self.late if p[0] != at]
        self._judged = max(self._judged, until)

    def _aim(self, now, mode):
        tower = self.current
        if tower.mode == mode:
            return
        if now - self.aimed < 6 and (tower.mode or mode != "FIRST"):
            last = self.moves[-1] if self.moves else None
            if last and last.kind == "target" and last.tower is tower and self.aimed - last.at < 8:
                self.moves.remove(last)     # đang bấm lần lượt qua các chế độ: chỉ lấy chế độ cuối cùng
            self._emit(self.aimed, "target", tower, mode=mode)
        tower.mode = mode

    def _watch_cast(self, now, messages):
        """Kỹ năng vừa bấm có cần chọn chỗ trên bản đồ không, có bị báo đang hồi chiêu không."""
        if not self.casting:
            return
        at, move, click = self.casting
        if now - at > 8 or move not in self.moves:
            self.casting = None
        elif "cooldown" in messages - self.said and now - at < 1.5 and not click:
            self.moves.remove(move)
            self.casting = None
        elif click and ("aim" in messages | self.said or move.values.get("aim")):
            move.values.update(aim=True, x=round(click.x), y=round(click.y))
            self.casting = None
        elif "aim" in messages:
            move.values["aim"] = True       # đang chờ người chơi chọn chỗ


class Session:
    """Một lần ghi: nhìn màn hình đều đặn, gom thao tác và đưa cho Learner. Gọi look() vài lần mỗi giây."""

    def __init__(self, backend, settings, macro, take, now=time.perf_counter, say=None):
        """take(before) -> (sự kiện, khung hình lúc click) xảy ra trước thời điểm before."""
        self.backend, self.take, self.now = backend, take, now
        self.reader = hud.Reader(now)
        self.learner = Learner(settings, self.reader, say=say)
        self.use_camera(macro["camera"])
        self.scene = hud.Scene()
        self._acted = self._shown = self._looked = self._located = self._moving = -math.inf
        self._last = None       # khung hình lần cuối đo camera

    def use_camera(self, camera):
        """Từ giờ quy mọi chỗ click về góc camera chuẩn này."""
        picture, mask = (vision.decode_image(camera[k]) if camera[k] else None for k in ("reference", "ui_mask"))
        if picture is not None:
            mask = None if mask is None else mask[:, :, 0]
            self.learner.locator = Locator(View(picture, mask), mask, tilt=True)

    def look(self) -> bool:
        """False khi trận đã kết thúc."""
        now, learner = self.now(), self.learner
        img = frame(self.backend) if self.backend.find() and self.backend.is_foreground() else None
        events, shots = self.take(now)
        learner.shots.update(shots)
        if events:
            self._acted = now
        if img is None:     # đang ở cửa sổ khác: không có gì để nhìn
            learner.raw += events
            return True
        learner.stretch = self.backend.stretch
        view = self.reader.read(img)
        if view.visible:
            self._shown, self.scene = now, hud.Scene()
        elif learner.ready and now - self._shown > 1 and now - self._looked > 1.5:
            self._looked, self.scene = now, hud.read_scene(img)
        if learner.tracking:
            for e in events:    # đang xoay, zoom hay đi lại thì theo sát từng khung hình
                if e[1] == "scroll" or e[1] == "mouse" and e[4] == "right" or e[1] == "key" and e[2] in MOVE_KEYS:
                    self._moving = now + 1
            still = now > self._moving and self._last is not None and motion(self._last, img) < STILL
            if now - self._located > (3 if still else .15):
                self._located, self._last = now, img
                learner.locator.measure(img, view.panel and view.panel.rect, learner.stretch)
        messages = set(self.reader.messages(img)) if now - self._acted < 1.5 and view.visible else set()
        learner.update(now, view, messages, events, img)
        if not learner.ready and hud.match_open(view, learner.track.wave, img):
            learner.open(now)
        return not self.scene.ended
