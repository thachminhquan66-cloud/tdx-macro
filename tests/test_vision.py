import cv2
import numpy as np
import pytest

from tdxmacro import vision as v


@pytest.mark.parametrize("text,value", [
    ("$1,234", 1234), ("1.234", 1234), ("12 500", 12500), ("1.2K", 1200), ("$3,5M", 3500000),
    ("Cash: 950", 950), ("", None), ("abc", None), ("700.", 700)])
def test_money(text, value):
    assert v.parse_money(text) == value


def test_wave():
    assert v.parse_wave("Wave 12/40") == 12 and v.parse_wave("WAVE") is None


@pytest.mark.parametrize("text", ["1,234", "98,765", "450", "12"])
def test_ocr_reads_numbers(text):
    img = np.full((40, 170, 3), 40, np.uint8)
    cv2.putText(img, text, (8, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (90, 230, 250), 2, cv2.LINE_AA)
    assert v.parse_money(v.read_line(img)) == int(text.replace(",", ""))


def test_find():
    rng = np.random.default_rng(0)
    img = cv2.GaussianBlur(rng.integers(0, 255, (300, 400, 3), np.uint8), (5, 5), 0)
    t = v.decode_image(v.encode_image(img[100:130, 200:260]))
    assert v.find(img, t) == (230, 115)
    assert v.find(img, t, [180, 90, 100, 60]) == (230, 115)
    assert v.find(img, t, [0, 0, 100, 60]) is None
    assert v.find(img, np.zeros((10, 10, 3), np.uint8)) is None
    assert v.decode_image("") is None and v.decode_image("AAAA") is None
    assert v.patch(img, 2, 299, 36).shape == (36, 36, 3)


@pytest.mark.parametrize("scale", [0.8, 0.92, 1.0, 1.12, 1.25])
def test_find_other_ui_scales(scale):
    rng = np.random.default_rng(3)
    img = cv2.GaussianBlur(rng.integers(0, 255, (720, 1280, 3), np.uint8), (7, 7), 0)
    button = np.full((40, 120, 3), (40, 180, 40), np.uint8)
    cv2.putText(button, "Play", (22, 29), cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2, cv2.LINE_AA)
    assert v.find(img, button) is None and v.find_scale(img, button) is None
    other = cv2.resize(button, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    h, w = other.shape[:2]
    img[400:400 + h, 700:700 + w] = other
    x, y = v.find(img, v.find_scale(img, button))
    assert abs(x - (700 + w / 2)) <= 3 and abs(y - (400 + h / 2)) <= 3


def test_small_text_button_at_every_pixel_offset():
    """Dò thô ở nửa độ phân giải không được bỏ sót nút nằm ở toạ độ lẻ."""
    rng = np.random.default_rng(5)
    ground = cv2.GaussianBlur(rng.integers(0, 255, (300, 500, 3), np.uint8), (9, 9), 0)
    button = np.full((22, 70, 3), (60, 60, 60), np.uint8)
    cv2.putText(button, "Skip", (14, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
    for dx in range(4):
        for dy in range(4):
            img = ground.copy()
            img[100 + dy:122 + dy, 200 + dx:270 + dx] = button
            assert v.find(img, button) == (235 + dx, 111 + dy)
