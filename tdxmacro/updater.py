"""Cập nhật qua GitHub Releases.

Release phải có TDXMacro.exe và TDXMacro.exe.sha256 (workflow release.yml tạo cả hai).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .build_info import REPO, VERSION

ASSET = "TDXMacro.exe"
MAX_SIZE = 500_000_000


@dataclass
class Release:
    version: str
    notes: str
    page: str
    exe_url: str
    sha_url: str


def parse_version(text: str) -> tuple:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text.strip())
    if not m:
        raise ValueError(f"Số phiên bản không hợp lệ: {text[:30]!r}")
    return tuple(map(int, m.groups()))


def _open(url: str):
    if not url.startswith("https://"):
        raise ValueError("Chỉ tải qua HTTPS")
    request = urllib.request.Request(url, headers={"User-Agent": "TDXMacro-updater"})
    return urllib.request.urlopen(request, timeout=20)


def check(repo: str = REPO, current: str = VERSION) -> Release | None:
    """Bản mới hơn bản đang chạy, hoặc None."""
    if not repo:
        return None
    with _open(f"https://api.github.com/repos/{repo}/releases/latest") as r:
        data = json.load(r)
    if parse_version(data["tag_name"]) <= parse_version(current):
        return None
    assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}
    return Release(data["tag_name"].lstrip("v"), data.get("body") or "", data["html_url"],
                   assets.get(ASSET, ""), assets.get(ASSET + ".sha256", ""))


def can_install(release: Release) -> bool:
    return bool(getattr(sys, "frozen", False) and sys.platform == "win32"
                and release.exe_url and release.sha_url)


def download(release: Release, target: Path, progress=lambda percent: None) -> Path:
    """Tải exe mới và đối chiếu SHA-256; sai thì xoá và báo lỗi."""
    with _open(release.sha_url) as r:
        expected = r.read(1000).decode("ascii", "replace").split()[0].lower()
    digest, done = hashlib.sha256(), 0
    try:
        with _open(release.exe_url) as r, open(target, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            while chunk := r.read(1 << 18):
                done += len(chunk)
                if done > MAX_SIZE:
                    raise ValueError("File cập nhật lớn bất thường")
                digest.update(chunk)
                f.write(chunk)
                if total:
                    progress(done * 100 // total)
        if digest.hexdigest() != expected:
            raise ValueError("File tải về sai mã SHA-256, đã huỷ cập nhật")
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target


def swap(new: Path, exe: Path) -> None:
    """Windows cho đổi tên exe đang chạy nhưng không cho ghi đè; lỗi thì khôi phục bản cũ."""
    old = exe.with_name(exe.name + ".old")
    old.unlink(missing_ok=True)
    os.replace(exe, old)
    try:
        os.replace(new, exe)
    except OSError:
        os.replace(old, exe)
        raise


def restart(exe: Path) -> None:
    # Báo cho bootloader PyInstaller giải nén lại từ đầu thay vì dùng thư mục tạm của bản cũ.
    subprocess.Popen([str(exe)], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
                     close_fds=True)


def cleanup() -> None:
    """Xoá bản cũ còn lại sau lần cập nhật trước."""
    if getattr(sys, "frozen", False):
        for suffix in (".old", ".new"):
            try:
                Path(sys.executable + suffix).unlink(missing_ok=True)
            except OSError:
                pass  # bản cũ chưa thoát hẳn, lần mở sau sẽ xoá
