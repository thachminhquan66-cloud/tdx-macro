"""Nhận diện hình ảnh: OCR số wave/tiền, tìm ảnh mẫu, so sánh vùng trụ. Ảnh là numpy BGR."""
from __future__ import annotations

import base64
import re
import unicodedata

import cv2
import numpy as np

_ocr = None


def _engine():
    global _ocr
    if _ocr is None:  # nạp model mất khoảng một giây nên chỉ nạp khi cần
        from rapidocr_onnxruntime import RapidOCR
        _ocr = RapidOCR(intra_op_num_threads=2)
    return _ocr


def crop(img: np.ndarray, region) -> np.ndarray:
    if not region:
        return img
    x, y, w, h = region
    return img[max(0, y):max(0, y + h), max(0, x):max(0, x + w)]


def read_line(img: np.ndarray) -> str:
    """Đọc một dòng chữ trong vùng ảnh nhỏ."""
    if img.size == 0:
        return ""
    scale = 48 / img.shape[0]
    img = cv2.resize(img, None, fx=scale, fy=scale,
                     interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA)
    result, _ = _engine()(img, use_det=False, use_cls=False, use_rec=True)
    return " ".join(r[0] for r in result or [])


def read_all(img: np.ndarray) -> str:
    """Đọc mọi dòng chữ trong ảnh, dùng để nhận ra hộp thoại mất kết nối."""
    if img.size == 0:
        return ""
    result, _ = _engine()(img, use_cls=False)
    return " ".join(r[1] for r in result or [])


def parse_money(text: str) -> int | None:
    m = re.search(r"(\d[\d., ]*)([KMB])?(?![A-Z])", text.upper())
    if not m:
        return None
    digits, suffix = re.sub(r"\s", "", m[1]).rstrip(".,"), m[2]
    if suffix:
        try:
            value = float(digits.replace(",", "."))
        except ValueError:
            return None
        return round(value * {"K": 1e3, "M": 1e6, "B": 1e9}[suffix])
    # Không có K/M: dấu phẩy và chấm đều là dấu phân cách hàng nghìn (OCR hay lẫn hai dấu này).
    return int(re.sub(r"[.,]", "", digits))


def parse_wave(text: str) -> int | None:
    m = re.search(r"\d+", text)
    return int(m[0]) if m else None


_DISCONNECT = ("disconnected", "error code", "reconnect", "connection lost", "lost connection",
               "mat ket noi", "ma loi", "ngat ket noi", "ket noi lai")


def looks_disconnected(img: np.ndarray) -> bool:
    h, w = img.shape[:2]
    text = read_all(img[h // 5:h * 4 // 5, w // 5:w * 4 // 5]).lower().replace("đ", "d")
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    compact = re.sub(r"\s+", "", text)  # OCR đôi khi nuốt dấu cách
    return any(k.replace(" ", "") in compact for k in _DISCONNECT)


def encode_image(img: np.ndarray) -> str:
    return base64.b64encode(cv2.imencode(".png", img)[1].tobytes()).decode()


def decode_image(data: str) -> np.ndarray | None:
    try:
        raw = np.frombuffer(base64.b64decode(data), np.uint8)
        return cv2.imdecode(raw, cv2.IMREAD_COLOR) if raw.size else None
    except (ValueError, cv2.error):
        return None


def is_flat(img: np.ndarray) -> bool:
    """Ảnh gần như một màu thì không thể dùng làm mẫu để tìm."""
    return img.size == 0 or float(img.std()) < 4


def find(img: np.ndarray, template: np.ndarray, region=None, threshold=0.85):
    """Tâm (x, y) của chỗ giống mẫu nhất, hoặc None."""
    area = crop(img, region)
    th, tw = template.shape[:2]
    if is_flat(template) or area.shape[0] < th or area.shape[1] < tw:
        return None
    _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
    if score < threshold:
        return None
    ox, oy = (region[0], region[1]) if region else (0, 0)
    return ox + loc[0] + tw // 2, oy + loc[1] + th // 2


def patch(img: np.ndarray, x: int, y: int, size: int) -> np.ndarray:
    half = size // 2
    x = min(max(x, half), img.shape[1] - half)
    y = min(max(y, half), img.shape[0] - half)
    return img[y - half:y + half, x - half:x + half].copy()


def difference(a: np.ndarray, b: np.ndarray) -> float:
    return float(cv2.absdiff(a, b).mean())


CHANGED = 10.0  # chênh lệch trung bình (0-255) đủ để coi là "có trụ" so với "đất trống"


def looks_empty(now, empty, placed) -> bool:
    """Giống đất trống rõ hơn hẳn giống trụ. Bị UI hay quái che thì không giống bên nào -> False."""
    to_empty = difference(now, empty)
    return to_empty < CHANGED and to_empty < 0.5 * difference(now, placed)
