"""Nhận diện hình ảnh: OCR số wave/tiền, tìm ảnh mẫu, so sánh vùng trụ. Ảnh là numpy BGR."""
from __future__ import annotations

import base64
import math
import re
import threading
import unicodedata

import cv2
import numpy as np

_ocr = None
_lock = threading.Lock()    # lúc ghi, luồng theo dõi và giao diện có thể cùng đọc chữ


def _engine():
    global _ocr
    if _ocr is None:  # nạp model mất khoảng một giây nên chỉ nạp khi cần
        from rapidocr_onnxruntime import RapidOCR
        _ocr = RapidOCR(intra_op_num_threads=1)     # nhường CPU cho game; thêm luồng chỉ nhanh hơn 10 ms
    return _ocr


def warm_up():
    """Nạp sẵn model đọc chữ, để lần nhìn đầu tiên không bị khựng."""
    read_lines(np.zeros((64, 320, 3), np.uint8))
    read_chars(np.zeros((24, 80, 3), np.uint8))


def find_lines(img: np.ndarray, zoom=1.0) -> list[tuple]:
    """Khung (trái, trên, phải, dưới) của từng dòng chữ. Phóng to giúp thấy chữ nhỏ."""
    if img.size == 0:
        return []
    if zoom != 1:
        img = cv2.resize(img, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC if zoom > 1 else cv2.INTER_AREA)
    with _lock:
        det = _engine().text_det
        det.limit_type = "max"  # ảnh đã đúng cỡ, đừng để thư viện tự phóng to dải ảnh dẹt
        try:
            boxes, _ = det(img)
        finally:
            det.limit_type = "min"
    return [tuple(float(v) / zoom for v in (*box.min(axis=0), *box.max(axis=0)))
            for box in ([] if boxes is None else boxes)]


def read_lines(img: np.ndarray, zoom=1.0) -> list[tuple]:
    """Tìm và đọc mọi dòng chữ: [(khung, chữ, độ chắc)]."""
    return [(box, *read_chars(crop_box(img, box))) for box in find_lines(img, zoom)]


def crop_box(img: np.ndarray, box) -> np.ndarray:
    h, w = img.shape[:2]
    x0, y0, x1, y1 = box
    return img[max(0, round(y0)):min(h, max(0, round(y1))), max(0, round(x0)):min(w, max(0, round(x1)))]


def read_chars(img: np.ndarray, allowed="") -> tuple[str, float]:
    """Đọc một dòng chữ nhỏ, trả về (chữ, độ chắc 0-1).

    allowed giới hạn bảng ký tự: ô chỉ có số thì không thể bị đọc nhầm thành chữ cái hay chữ Hán.
    """
    if img.size == 0 or min(img.shape[:2]) < 4:
        return "", 0.0
    h, w = img.shape[:2]
    width = max(16, math.ceil(48 * w / h))
    img = cv2.resize(img, (width, 48), interpolation=cv2.INTER_CUBIC if h < 48 else cv2.INTER_AREA)
    batch = np.zeros((1, 3, 48, max(320, width)), np.float32)   # model học trên ảnh rộng 320, hẹp hơn đọc kém hẳn
    batch[0, :, :, :width] = img.transpose(2, 0, 1) / 127.5 - 1
    with _lock:
        rec = _engine().text_rec
        probs = rec.session(batch)[0][0]
    chars = rec.postprocess_op.character
    if allowed:
        keep = [0] + [chars.index(c) for c in allowed]
        picks = [keep[i] for i in probs[:, keep].argmax(axis=1)]
    else:
        picks = probs.argmax(axis=1)
    text, sure, last = "", [], 0
    for t, pick in enumerate(picks):    # quy tắc CTC: bỏ ký tự lặp liền nhau và ký tự trống (0)
        if pick != last and pick:
            text += chars[pick]
            sure.append(float(probs[t, pick]))
        last = pick
    return text, sum(sure) / len(sure) if sure else 0.0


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
    with _lock:
        result, _ = _engine()(img, use_det=False, use_cls=False, use_rec=True)
    return " ".join(r[0] for r in result or [])


def read_all(img: np.ndarray) -> str:
    """Đọc mọi dòng chữ trong ảnh, dùng để nhận ra hộp thoại mất kết nối."""
    if img.size == 0:
        return ""
    with _lock:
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


def _match(area, template):
    """(điểm giống, x góc trái, y góc trên) của chỗ giống nhất; điểm -1 nếu mẫu lớn hơn vùng tìm."""
    if area.shape[0] < template.shape[0] or area.shape[1] < template.shape[1]:
        return -1.0, 0, 0
    _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
    return score, loc[0], loc[1]


def _resize(img, scale):
    return cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)


SCALES = (0.75, 0.8, 0.85, 0.9, 0.95, 1.05, 1.1, 1.17, 1.25, 1.33)
LOOSE = 0.25  # dò thô bị mờ nên chấp nhận điểm thấp hơn ngưỡng chừng này


class _Coarse:
    """Dò thô trên ảnh xám thu nhỏ một nửa: nhanh hơn dò ảnh màu đủ cỡ khoảng chục lần."""

    def __init__(self, area, template):
        self.area, self.template = area, cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
        self.shrink = 0.5 if min(template.shape[:2]) >= 20 else 1.0
        gray = cv2.cvtColor(area, cv2.COLOR_BGR2GRAY)
        self.small = _resize(gray, self.shrink) if self.shrink < 1 else gray

    def spots(self, scale=1.0, count=1):
        """Các chỗ giống nhất: [(điểm, x, y theo ảnh gốc)]."""
        template = _resize(self.template, scale * self.shrink)
        h, w = template.shape
        if self.small.shape[0] < h or self.small.shape[1] < w:
            return []
        scores = cv2.matchTemplate(self.small, template, cv2.TM_CCOEFF_NORMED)
        out = []
        for _ in range(count):
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            out.append((score, int(x / self.shrink), int(y / self.shrink)))
            scores[max(0, y - h // 2):y + h // 2 + 1, max(0, x - w // 2):x + w // 2 + 1] = -1
        return out

    def refine(self, template, x, y):
        """Kiểm lại quanh (x, y) bằng ảnh màu đủ nét."""
        h, w = template.shape[:2]
        left, top = max(0, x - 8), max(0, y - 8)
        score, px, py = _match(self.area[top:y + h + 8, left:x + w + 8], template)
        return score, left + px, top + py


def find(img: np.ndarray, template: np.ndarray, region=None, threshold=0.85):
    """Tâm (x, y) của chỗ giống mẫu nhất ở đúng cỡ mẫu, hoặc None."""
    area = crop(img, region)
    if is_flat(template) or area.size == 0:
        return None
    coarse, best = _Coarse(area, template), (-1.0, 0, 0)
    for score, x, y in coarse.spots(count=3):
        if score >= threshold - LOOSE:
            best = max(best, coarse.refine(template, x, y))
    if best[0] < threshold:
        return None
    ox, oy = (region[0], region[1]) if region else (0, 0)
    return ox + best[1] + template.shape[1] // 2, oy + best[2] + template.shape[0] // 2


def find_scale(img: np.ndarray, template: np.ndarray, region=None, threshold=0.85) -> np.ndarray | None:
    """Mẫu đã co giãn cho khớp với ảnh, khi máy có tỉ lệ UI khác người tạo macro.

    Phải dò nhiều cỡ nên chậm hơn find(), chỉ gọi thưa.
    """
    area = crop(img, region)
    if is_flat(template) or area.size == 0:
        return None
    coarse = _Coarse(area, template)
    found = [(*spot, scale) for scale in SCALES for spot in coarse.spots(scale)]
    score, x, y, scale = max(found, default=(-1.0, 0, 0, 1))
    if score < threshold - LOOSE:
        return None
    best = (-1.0, None)
    for s in (scale - 0.05, scale - 0.025, scale, scale + 0.025, scale + 0.05):
        scaled = _resize(template, s)
        score = coarse.refine(scaled, x, y)[0]
        if score > best[0]:
            best = (score, scaled)
    return best[1] if best[0] >= threshold else None


def encode_photo(img: np.ndarray, quality=85) -> str:
    """Ảnh JPEG nhỏ gọn, dùng cho ảnh chụp lúc ghi và góc nhìn chuẩn."""
    return base64.b64encode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])[1].tobytes()).decode()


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
