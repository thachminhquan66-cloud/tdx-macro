"""Hộp đen: giữ lại nhật ký, trạng thái đọc được và ảnh của vài lần chạy gần nhất, để biết vì sao macro làm sai."""
from __future__ import annotations

import json
import platform
import shutil
import time
import zipfile
from pathlib import Path

import cv2

from . import model, storage
from .build_info import VERSION

KEEP = 8            # số lần chạy/ghi giữ lại trên máy
PACK = 3            # số lần gần nhất cho vào gói báo lỗi
SHOTS = 60          # số ảnh tối đa mỗi lần
PRIVATE = ("server_link", "author")     # không bao giờ cho vào gói báo lỗi


def folder() -> Path:
    return storage.data_dir() / "logs"


class BlackBox:
    def __init__(self, kind: str, macro: dict, root: Path | None = None):
        """kind: "chay" hoặc "ghi", dùng làm tên thư mục."""
        root = root or folder()
        self.folder = root / time.strftime(f"%Y%m%d-%H%M%S-{kind}")
        self.folder.mkdir(parents=True, exist_ok=True)
        self.usual = SHOTS // 2 if kind == "ghi" else SHOTS     # lúc ghi thì báo liên tục, chừa ảnh cho chuyện bất thường
        for old in sessions(root)[:-KEEP]:
            shutil.rmtree(old, ignore_errors=True)
        self.start, self.shots = time.monotonic(), 0
        self._shot_at = self._seen_at = -99.0
        self._seen = None
        self._log = open(self.folder / "log.txt", "a", encoding="utf-8", buffering=1)
        self._hud = open(self.folder / "hud.jsonl", "a", encoding="utf-8", buffering=1)
        self.save("macro.json", macro)
        self._log.write(f"TDX Macro {VERSION}, {platform.platform()}, {time.strftime('%d/%m/%Y %H:%M:%S')}\n")

    def event(self, kind, value, img=None):
        """Nhận mọi sự kiện của Player hoặc Recording. img: khung hình gần nhất, để biết lúc đó màn hình ra sao."""
        now = time.monotonic() - self.start
        if kind in ("log", "odd"):
            self._log.write(f"{now:8.1f}  {value}\n")
            # Chuyện bất thường thì luôn chụp lại, chuyện bình thường thì thỉnh thoảng thôi.
            if img is not None and (self.shots < SHOTS if kind == "odd" else self.shots < self.usual and now - self._shot_at > 5):
                self._shot_at, self.shots = now, self.shots + 1
                cv2.imencode(".jpg", cv2.resize(img, (960, 540), interpolation=cv2.INTER_AREA), (1, 60))[1].tofile(
                    self.folder / f"{now:07.1f}.jpg")
        elif kind == "step":
            self._log.write(f"{now:8.1f}  > {value[0]} {value[1] + 1}\n")
        elif kind == "view":
            wave, left, view = value
            panel = view.panel and (view.panel.name, view.panel.levels(), view.panel.target)
            seen = (wave, view.towers, view.selected, panel)
            if seen != self._seen or now - self._seen_at > 5:
                self._seen, self._seen_at = seen, now
                self._hud.write(json.dumps({"t": round(now, 1), "wave": wave, "left": left, "cash": view.cash,
                                            "towers": view.towers, "slot": view.selected, "panel": panel},
                                           ensure_ascii=False) + "\n")
        elif kind == "finished":
            self._log.write(f"{now:8.1f}  Kết thúc. {value or ''}\n")

    def save(self, name: str, macro: dict):
        """Lưu kèm một macro; tên tác giả không cần cho việc tìm lỗi nên bỏ đi."""
        storage.write_atomic(self.folder / name, model.dumps({**macro, "meta": {**macro["meta"], "author": ""}}))

    def close(self):
        self._log.close()
        self._hud.close()


def sessions(root: Path | None = None) -> list[Path]:
    """Thư mục của các lần chạy/ghi, cũ trước mới sau."""
    root = root or folder()
    return sorted(p for p in root.glob("*-*-*") if p.is_dir()) if root.exists() else []


def pack(target: Path, settings: dict, root: Path | None = None) -> int:
    """Gói vài lần gần nhất thành file zip để gửi đi. Trả về số lần đã gói."""
    recent = sessions(root)[-PACK:]
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
        shown = {k: v for k, v in settings.items() if k not in PRIVATE}
        out.writestr("settings.json", json.dumps({"version": VERSION, **shown}, ensure_ascii=False, indent=1))
        for session in recent:
            for path in sorted(session.iterdir()):
                out.write(path, f"{session.name}/{path.name}")
    return len(recent)
