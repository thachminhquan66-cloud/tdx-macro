"""Nơi lưu cài đặt và thư viện macro: %APPDATA%\\TDXMacro. Cập nhật ứng dụng không đụng vào đây."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from . import model
from .model import Field

SETTING_FIELDS = (
    Field("author", "Tên tác giả (ghi vào macro mới)", "str", ""),
    Field("key_upgrade_top", "Phím nâng nhánh trên", "key", "e"),
    Field("key_upgrade_bottom", "Phím nâng nhánh dưới", "key", "r"),
    Field("key_ability", "Phím kỹ năng", "key", "g"),
    Field("key_sell", "Phím bán trụ", "key", "backspace"),
    Field("key_cancel", "Phím huỷ đặt / đóng bảng trụ", "key", "q"),
    Field("key_target", "Phím đổi chế độ ngắm", "key", "v"),
    Field("retries", "Số lần thử lại khi thao tác hụt", "int", 3, 0, 20),
    Field("verify_timeout", "Chờ game xác nhận tối thiểu (giây)", "float", 1.5, 0.3, 15,
          hint="Tự chờ lâu hơn khi đo thấy mạng chậm"),
    Field("window_title", "Tên cửa sổ game", "str", "Roblox"),
    Field("reconnect", "Tự vào lại khi mất kết nối", "bool", False),
    Field("place_id", "Place ID của game", "str", "9503261072"),
    Field("server_link", "Link server riêng (không bắt buộc)", "str", "",
          hint="Chỉ lưu trên máy này, không nằm trong file macro"),
    Field("load_seconds", "Chờ game tải sau khi vào lại (giây)", "float", 45, 5, 600),
    Field("check_updates", "Kiểm tra cập nhật khi mở ứng dụng", "bool", True),
)
# Cài đặt của thanh điều khiển, không hiện trong hộp thoại Cài đặt.
RUN_FIELDS = (
    Field("loops", "Số vòng", "int", 1, 0, 1000000),
    Field("speed", "Tốc độ", "float", 1.0, 0.1, 10),
    Field("extra_delay", "Trễ thêm", "float", 0, 0, 60),
    Field("background", "Chạy ngầm", "bool", False),
    Field("run_intro", "Chạy phần vào trận", "bool", False),
)


def data_dir() -> Path:
    if os.environ.get("TDXMACRO_DATA"):
        return Path(os.environ["TDXMACRO_DATA"])
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home()) / "TDXMacro"
    return Path.home() / ".local" / "share" / "TDXMacro"


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class Settings(dict):
    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "settings.json"
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        raw = raw if isinstance(raw, dict) else {}
        for f in SETTING_FIELDS + RUN_FIELDS:
            try:
                self[f.name] = model.clean_value(f, raw.get(f.name, f.default))
            except model.MacroError:
                self[f.name] = f.default

    def save(self) -> None:
        write_atomic(self.path, json.dumps(dict(self), ensure_ascii=False, indent=1))


def file_stem(macro: dict) -> str:
    """OilRig_Expert từ map "Oil Rig", độ khó "Expert"."""
    meta = macro["meta"]
    parts = [meta["map"], meta["difficulty"]] if meta["map"] else [meta["name"]]
    parts = [re.sub(r'[<>:"/\\|?*\x00-\x1f\s.]+', "", p)[:60] for p in parts]
    stem = "_".join(p for p in parts if p) or "Macro"
    reserved = re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)", stem)
    return stem + "_" if reserved else stem


def read_file(path: Path) -> bytes:
    if path.stat().st_size > model.MAX_FILE_BYTES:
        raise model.MacroError("File quá lớn")
    return path.read_bytes()


class Library:
    def __init__(self, folder: Path | None = None):
        self.folder = folder or data_dir() / "macros"
        self.folder.mkdir(parents=True, exist_ok=True)

    def paths(self) -> list[Path]:
        return sorted(self.folder.glob("*.json"), key=lambda p: p.name.lower())

    def load(self, path: Path) -> dict:
        return model.loads(read_file(path))

    def save(self, path: Path, macro: dict) -> None:
        write_atomic(path, model.dumps(macro))

    def add(self, macro: dict) -> Path:
        stem, n = file_stem(macro), 1
        path = self.folder / f"{stem}.json"
        while path.exists():
            n += 1
            path = self.folder / f"{stem}_{n}.json"
        self.save(path, macro)
        return path
