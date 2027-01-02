"""Hệ quy chiếu và phép đổi (u, v) thành chỗ click, kể cả các ca biên."""
import math

import numpy as np
import pytest

from fake_game import FakeCamera, FakeClock
from tdxmacro import compass
from tdxmacro.compass import Camera, ClientRect, Compass, between, direction, lifted, project, to_click

GRID = [(u / 10, v / 10) for u in range(1, 10) for v in range(1, 10)]
VIEWS = [Camera(), Camera(yaw=10), Camera(yaw=-135, zoom=1.6), Camera(yaw=70, zoom=.7, focus=(.35, .62)),
         Camera(pitch=60, focus=(.7, .3))]


def test_eight_directions():
    assert [direction(a) for a in range(0, 360, 45)] == list(compass.DIRECTIONS)
    around = (22.4, 22.5, 337.4, 337.5, -45, 360, 810, -1e-15)
    assert [direction(a) for a in around] == ["N", "NE", "NW", "N", "NW", "N", "E", "N"]


def test_polar():
    c = Compass()
    assert c.polar(.5, .2) == pytest.approx((0, .3)) and c.polar(.5, .5) == (0, 0)
    # 100 pixel sang phải và 100 pixel lên trên là đúng hướng NE, dù du và dv khác nhau.
    bearing, far = c.polar(.5 + 100 / 1280, .5 - 100 / 720)
    assert bearing == pytest.approx(45) and far == pytest.approx(math.sqrt(2) * 100 / 720)
    for origin in (c, Compass(.3, .7, 90), Compass(.9, .1, -200)):
        for u, v in GRID:
            assert origin.point(*origin.polar(u, v)) == pytest.approx((u, v))
    assert direction(Compass(north=90).polar(.9, .5)[0]) == "N"     # hướng Bắc nằm bên phải ảnh


def test_turning_right_brings_the_east_to_the_top():
    x, y = project(between(Camera(yaw=90)), 900, 360)
    assert x == pytest.approx(640) and y < 360
    assert project(between(Camera()), 300, 200) == pytest.approx((300, 200))


@pytest.mark.parametrize("yaw, dist, stand", [(0, 100, (800, 800)), (25, 60, (800, 800)), (-160, 100, (900, 730))])
def test_agrees_with_an_independent_camera(yaw, dist, stand):
    """FakeCamera tự tính phép chiếu theo cách riêng, với ống kính hẹp hơn Roblox."""
    fov = math.degrees(2 * math.atan(360 / 900))
    first = FakeCamera(FakeClock(), pitch=80, dist=100)
    now = FakeCamera(FakeClock(), pitch=80, dist=dist, yaw=yaw, stand=stand)
    focus = first._project(first.matrix(), stand)
    camera = Camera(yaw=-yaw, zoom=100 / dist, fov=fov, focus=(focus[0] / 1280, focus[1] / 720))
    matrix = between(camera, reference=Camera(fov=fov))
    for u, v in GRID:
        spot = first.to_world((u * 1280, v * 720))
        assert project(matrix, u * 1280, v * 720) == pytest.approx(now._project(now.matrix(), spot), abs=1e-6)


@pytest.mark.parametrize("view", VIEWS)
@pytest.mark.parametrize("height", [0, .03, .1])
def test_height_is_recovered_from_the_measured_matrix(view, height):
    """Chỉ từ ma trận của mặt đất (camera.py đo được) phải suy ra đúng chỗ hiện ra của điểm nằm trên cao."""
    measured = between(view) * 3.7      # phép đo chỉ cho biết ma trận tới một hệ số
    for u, v in GRID:
        x, y = u * 1280, v * 720
        assert project(lifted(measured, height), x, y) == pytest.approx(project(between(view, height), x, y), abs=1e-6)


def test_align_from_two_dragged_points():
    """Ảnh mới chụp ở hướng khác, chỗ khác, zoom khác: kéo đúng hai điểm thì mọi điểm còn lại tự khớp."""
    true = between(Camera(yaw=35, zoom=.9, focus=(.45, .6)))
    a, b = (300, 200), (900, 500)
    pairs = [(a, project(true, *a)), (b, project(true, *b))]
    found = compass.align(pairs)
    for u, v in GRID:
        assert project(found, u * 1280, v * 720) == pytest.approx(project(true, u * 1280, v * 720), abs=1e-6)
    only = compass.align(pairs[:1])
    assert project(only, *a) == pytest.approx(pairs[0][1]) and only[0, 0] == pytest.approx(1, abs=.1)
    assert np.isfinite(compass.align([pairs[0], pairs[0]])).all()


def test_why_not_rotate_uv_directly():
    """Xoay thẳng (u, v) quanh tâm la bàn thì sai hàng chục pixel chỉ với 10 độ, nên phải chiếu xuống mặt đất."""
    matrix, a, worst = between(Camera(yaw=-10)), math.radians(10), 0
    for u, v in GRID:
        du, dv = u - .5, v - .5
        naive = (.5 + du * math.cos(a) - dv * math.sin(a)) * 1280, (.5 + du * math.sin(a) + dv * math.cos(a)) * 720
        worst = max(worst, math.dist(naive, project(matrix, u * 1280, v * 720)))
    assert worst > 40


# ---------------------------------------------------------------- cửa sổ
def test_same_shape_window_only_scales():
    assert to_click(.25, .5, ClientRect(0, 30, 1280, 720)).client == (320, 360)
    click = to_click(.25, .5, ClientRect(100, 50, 1920, 1080))
    assert click.client == (480, 540) and click.screen == (580, 590) and click.ok


def test_dpi():
    """Số đo từ chương trình không hiểu DPI, nhân với tỉ lệ, phải ra đúng như số đo pixel thật."""
    real, logical = ClientRect(150, 75, 1920, 1080), ClientRect(120, 60, 1536, 864, 1.25)
    assert to_click(.3, .4, logical) == to_click(.3, .4, real)
    for broken in (0, -1, math.nan, math.inf):
        assert to_click(.3, .4, ClientRect(150, 75, 1920, 1080, broken)) == to_click(.3, .4, real)


def test_other_window_shapes():
    """Roblox giữ góc nhìn dọc: cửa sổ rộng thấy thêm hai bên, cửa sổ hẹp bị cắt hai bên, giữa màn hình không đổi."""
    for width, height in ((2560, 1080), (1920, 1200), (1024, 768)):
        rect, scale = ClientRect(0, 0, width, height), height / 720
        assert to_click(.5, .5, rect).client == (width // 2, height // 2)
        assert to_click(.6, .5, rect).client[0] == pytest.approx(width / 2 + 128 * scale, abs=.5)
    cut = to_click(.03, .5, ClientRect(0, 0, 1024, 768))        # 38 pixel tính từ mép ảnh, cửa sổ 4:3 mất 160 pixel mỗi bên
    assert not cut.ok and cut.slip > 120
    # Ảnh nằm gọn trong khung có dải đen: góc ảnh trùng mép dải đen.
    assert compass.fit(1024, 768, bars=True) == pytest.approx((.8, 0, 96))
    assert compass.fit(1920, 720, bars=True) == pytest.approx((1, 320, 0))
    assert to_click(.5, .8, ClientRect(0, 0, 1024, 1200), bars=True).client == (512, 312 + 461)


@pytest.mark.parametrize("rect", [ClientRect(0, 0, 0, 720), ClientRect(0, 0, 1280, 0), ClientRect(0, 0, -5, 10)])
def test_minimized_window(rect):
    with pytest.raises(ValueError, match="thu nhỏ"):
        to_click(.5, .5, rect)


def test_bad_numbers():
    for u, v, now in ((math.nan, .5, Camera()), (.5, math.inf, Camera()), (.5, .5, Camera(zoom=0))):
        with pytest.raises(ValueError):
            to_click(u, v, ClientRect(0, 0, 1280, 720), now)


def test_points_that_cannot_be_clicked():
    rect = ClientRect(0, 0, 1280, 720)
    for u, v in ((-.2, .5), (1.4, .5), (.5, .02), (.5, .95), (.5, .99), (0, 0)):
        click = to_click(u, v, rect)
        x, y = click.client
        near = compass.nearest_safe(x / 1280, y / 720)      # làm tròn thành pixel nguyên nên có thể lệch chưa tới 1
        assert not click.ok and math.dist((x, y), (near[0] * 1280, near[1] * 720)) < 1, (u, v)
    # Điểm nằm sau lưng camera: không chia cho 0, không lộn sang phía đối diện.
    far = to_click(.5, 9, rect, Camera(pitch=45))
    assert not far.ok and far.client[1] > 360
    assert all(map(math.isfinite, project(np.array([[1, 0, 0], [0, 1, 0], [0, 0, 0.]]), 3, 4)))
    # Lệch vài pixel thì kẹp lại rồi click luôn, không cần đi bộ.
    assert to_click(.989, .969, rect).ok and to_click(.992, .5, rect).ok


def test_nearest_safe_is_safe():
    for i in range(-5, 46):
        for j in range(-5, 46):
            u, v = i / 40, j / 40
            spot = compass.nearest_safe(u, v)
            assert compass.is_safe(*spot) and (spot == (u, v)) == compass.is_safe(u, v)


def test_offset_follows_the_window_not_the_camera():
    rect = ClientRect(0, 0, 2560, 1440)
    for view in (Camera(), Camera(yaw=180)):
        a, b = to_click(.4, .4, rect, view).client, to_click(.4, .4, rect, view, offset=(3, -5)).client
        assert (b[0] - a[0], b[1] - a[1]) == (6, -10)


def test_measured_matrix_or_camera():
    rect = ClientRect(0, 0, 1280, 720)
    for view in VIEWS[:3]:
        a, b = to_click(.45, .45, rect, view, height=.05), to_click(.45, .45, rect, between(view), height=.05)
        assert a.client == b.client and a.ok and b.ok
