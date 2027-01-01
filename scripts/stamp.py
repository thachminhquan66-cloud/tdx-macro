"""Ghi phiên bản và repo vào build_info.py trước khi đóng gói.

python scripts/stamp.py 1.2.0 owner/repo
"""
import re
import sys
from pathlib import Path

version, repo = sys.argv[1].removeprefix("v"), sys.argv[2]
if not re.fullmatch(r"\d+\.\d+\.\d+", version):
    sys.exit(f"Phiên bản phải có dạng 1.2.3, nhận được: {version!r}")
if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
    sys.exit(f"Repo phải có dạng owner/repo, nhận được: {repo!r}")
target = Path(__file__).resolve().parents[1] / "tdxmacro" / "build_info.py"
target.write_text(f'"""Tự sinh bởi scripts/stamp.py."""\nVERSION = "{version}"\nREPO = "{repo}"\n', encoding="utf-8")
print(f"build_info: {version} ({repo})")
