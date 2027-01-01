import hashlib
import io
import json

import pytest

from tdxmacro import updater as u


class Resp(io.BytesIO):
    headers = {}


def release(tag, **names):
    return {"tag_name": tag, "html_url": "https://x", "body": "b",
            "assets": [{"name": n, "browser_download_url": "https://x/" + n} for n in names.values()]}


def test_check(monkeypatch):
    monkeypatch.setattr(u, "_open", lambda url: Resp(json.dumps(
        release("v1.10.0", a=u.ASSET, b=u.ASSET + ".sha256")).encode()))
    r = u.check("o/r", "1.9.0")
    assert r.version == "1.10.0" and r.sha_url.endswith(".sha256")
    assert u.check("o/r", "1.10.0") is None and u.check("", "0.0.1") is None


def test_download_verifies_hash_and_swaps(monkeypatch, tmp_path):
    good = hashlib.sha256(b"new").hexdigest()
    rel = u.Release("2.0.0", "", "", "https://x/exe", "https://x/sha")
    answers = {"https://x/exe": b"new", "https://x/sha": f"{good}  TDXMacro.exe".encode()}
    monkeypatch.setattr(u, "_open", lambda url: Resp(answers[url]))
    exe = tmp_path / "TDXMacro.exe"
    exe.write_bytes(b"old")
    u.swap(u.download(rel, tmp_path / "n"), exe)
    assert exe.read_bytes() == b"new" and (tmp_path / "TDXMacro.exe.old").read_bytes() == b"old"
    answers["https://x/exe"] = b"tampered"
    with pytest.raises(ValueError):
        u.download(rel, tmp_path / "n")
    assert not (tmp_path / "n").exists()


def test_https_only():
    with pytest.raises(ValueError):
        u._open("http://x")
