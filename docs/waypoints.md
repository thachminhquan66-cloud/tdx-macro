# Đặt trụ theo bản đồ

Macro không phát lại từng cú click. Nó giữ một danh sách điểm trên ảnh bản đồ, lúc chơi thì đo xem camera đang nhìn bản đồ đó từ góc nào, rồi tính ra chỗ cần click.

Các điểm được chấm ở tab **Bản đồ**, hoặc lấy từ một trận ghi bằng F9. Hai cách ra cùng một kiểu dữ liệu.

```mermaid
flowchart LR
  A[Ảnh bản đồ] --> B["Chấm điểm (u, v)"] --> C[File JSON / YAML]
  B --> D[Hàng đợi]
  C --> D
  E[Màn hình game] --> F[Đo góc nhìn]
  D --> G["Đổi (u, v) ra chỗ click"]
  F --> G --> H[Click rồi nhìn kết quả] --> D
```

| Phần | File |
|---|---|
| Phép tính: 8 hướng, xoay, chiếu, kẹp vùng an toàn | `tdxmacro/compass.py` |
| Đo góc nhìn bằng hình, căn camera, đi bộ | `tdxmacro/camera.py` |
| Soạn hàng đợi | `tdxmacro/plan.py`, `tdxmacro/ui/map_editor.py` |
| Đọc và ghi file bản đồ | `tdxmacro/mapfile.py` |
| Thực thi từng điểm | `tdxmacro/smart.py`, `tdxmacro/player.py` |

## 1. Tổng quan và hệ quy chiếu

### Các hệ toạ độ

| Hệ | Đơn vị | Dùng ở đâu |
|---|---|---|
| (u, v) | 0 tới 1, gốc ở góc trên trái của ảnh bản đồ | File chia sẻ |
| Ảnh chuẩn | pixel trên khung 1280×720 | Các bước trong macro, phép chiếu |
| Client | pixel thật trong vùng vẽ của cửa sổ game | Gửi window message (chạy ngầm) |
| Screen | pixel thật trên màn hình | Điều khiển con trỏ chuột |

### Góc camera chuẩn

Kéo camera xuống hết cỡ, thu nhỏ hết cỡ, giữ hướng như lúc chụp ảnh bản đồ.

Roblox chỉ cho cúi tới 80°, không nhìn thẳng đứng được. Vì vậy ảnh bản đồ là ảnh phối cảnh: phần dưới ảnh gần camera hơn phần trên. Xoay thẳng các điểm trên ảnh sẽ lệch, phải tính trên mặt đất (xem [mục 4](#4-thuật-toán-đổi-u-v-thành-chỗ-click)).

### 8 hướng

Hướng tính từ tâm la bàn (`compass_origin`) tới điểm đó, theo chiều kim đồng hồ:

```
dx      = (u - u0) * 16/9          dy = v - v0          đưa u và v về cùng đơn vị
bearing = atan2(dx, -dy) - north_offset_deg             0° = N, 90° = E
hướng   = ["N","NE","E","SE","S","SW","W","NW"][ floor((bearing + 22.5) / 45) mod 8 ]
```

Hướng Bắc mặc định là phía trên ảnh. TDX không có la bàn trong game nên đây là quy ước của người soạn. Bật **La bàn** để thấy hướng của từng trụ, kéo tâm để dời mốc, kéo chữ N để xoay hướng Bắc.

Hướng chỉ là nhãn cho người đọc. Vị trí luôn lấy theo (u, v), vì một hướng rộng 45° không đủ chính xác để đặt trụ.

### Khi map bị xoay lệch

**Lúc chơi, macro tự làm:**

1. Chờ hình đứng yên, kéo camera xuống và thu nhỏ cho tới khi hình không đổi nữa.
2. So hình với ảnh bản đồ để biết đang xoay bao nhiêu độ, zoom bao nhiêu, nhân vật đứng lệch bao xa. Map lúc mới mở còn tối, vài giây sau mới bật đèn: vẫn nhận ra được.
3. Xoay ngang, tự đo độ nhạy chuột, tới khi lệch không quá 0,6°.
4. Đo hai lần cách nhau 0,25 giây. Hai lần ra cùng kết quả thì mới tin.
5. Phần lệch còn lại thì bù bằng phép tính. Trong trận, macro đo lại trước khi đặt và nâng trụ.

**Lúc soạn:** chụp lại map ở góc khác thì các điểm đã chấm tự dời theo sang ảnh mới. Nếu không so được hai ảnh, bấm **Căn lại**: kéo một trụ về đúng chỗ để dời tất cả, kéo thêm trụ thứ hai để xoay và phóng cho khớp.

## 2. Editor và luồng thực thi

### Tab Bản đồ

| Việc | Cách làm |
|---|---|
| Lấy ảnh bản đồ | Vào trận rồi bấm **Chụp map**. Hoặc mở ảnh chụp game có sẵn, lấy từ macro cùng map |
| Chấm điểm | Phím 1-6 hoặc ô bên phải để cầm trụ, click để đặt |
| Dời | Kéo trụ, hoặc phím mũi tên để nhích 1 pixel (giữ Shift: 5 pixel) |
| Nâng cấp | Chọn trụ rồi nhấn E (nhánh trên) hoặc R (nhánh dưới). Số dưới trụ là cấp sau khi làm hết kế hoạch |
| Đổi thứ tự | Alt+Lên, Alt+Xuống. Nâng cấp không bao giờ đứng trước bước đặt của chính trụ đó |
| Hẹn giờ | Ba ô dưới cùng: từ wave, khi còn mấy giây, khi có bao nhiêu tiền |
| Kiểm tra | **Rê thử**: căn camera rồi đưa chuột tới từng điểm trong game, không bấm gì |

Mỗi chấm trên bản đồ chính là một bước của macro, không có bản sao thứ hai. Sửa ở tab nào cũng như nhau, Ctrl+Z hoàn tác được.

### Chạy từng điểm

```mermaid
flowchart TD
  A[Lấy bước kế tiếp] --> B{Tới wave, giờ, mức tiền đã hẹn?}
  B -- chưa --> B
  B -- rồi --> C[Đo lại camera, tính chỗ click]
  C --> D{Nằm trong vùng an toàn?}
  D -- không --> E[Đi bộ lại gần] --> C
  D -- có --> F{Đủ tiền đặt trụ?}
  F -- chưa --> F
  F -- đủ --> G[Cầm trụ, click]
  G --> H{Số trụ trên màn hình tăng?}
  H -- có --> A
  H -- "báo không đặt được" --> I[Nhích ra xung quanh] --> J
  H -- "không phản hồi" --> J{Còn lượt thử?}
  J -- còn --> C
  J -- hết --> K[fallback_action]
```

| `fallback_action` | Khi hết lượt thử |
|---|---|
| `later` (mặc định) | Làm việc khác trước, lúc rảnh quay lại thử |
| `skip` | Bỏ trụ này, làm bước kế tiếp |
| `recalibrate_camera` | Căn lại camera rồi thử thêm một lượt. Số lần căn mỗi ván có giới hạn, chỉnh ở tab Camera |
| `next_loop` | Bỏ trận này, sang vòng mới |
| `abort` | Dừng macro |

Đặt trụ trong TDX không có thời gian hồi, chỉ cần đủ tiền. Thời gian hồi chỉ có ở kỹ năng của trụ: bước **Dùng kỹ năng trụ** nhìn nút kỹ năng trên bảng trụ và chờ tới khi dùng được.

### File

Bấm **Xuất bản đồ** để có file JSON hoặc YAML, **Nhập file** để mở cả hai. Gõ sai thì app báo đúng điểm nào, mục nào sai. Mở file bằng VS Code thì có gợi ý tên mục nhờ [`tdx-map.schema.json`](tdx-map.schema.json) (YAML cần thêm extension YAML của Red Hat).

Ví dụ đầy đủ: [`example.map.json`](example.map.json). Ví dụ viết tay, chỉ ghi những gì cần: [`example.map.yaml`](example.map.yaml).

## 3. Schema

```ts
type Direction = "N" | "NE" | "E" | "SE" | "S" | "SW" | "W" | "NW";
type Fallback = "later" | "skip" | "recalibrate_camera" | "next_loop" | "abort";
type TargetMode = "FIRST" | "LAST" | "STRONGEST" | "WEAKEST" | "CLOSEST" | "FARTHEST" | "RANDOM";

interface TdxMap {
  $schema?: string;
  format?: "tdx-map";
  version?: 1;
  map_id?: string;                      // chỉ để phân biệt các file
  map_name?: string;                    // đúng như trên bảng bỏ phiếu, macro dùng để tự chọn map
  difficulty?: string;                  // "Easy" | "Intermediate" | "Elite" | "Expert" | "Nightmare" | "Endless"
  author?: string;
  reference_camera?: ReferenceCamera;
  compass_origin?: CompassOrigin;
  loadout?: LoadoutSlot[];              // tối đa 6
  waypoints: Waypoint[];
  images?: Images;
}

interface ReferenceCamera {
  yaw_deg?: number;                     // chỉ để ghi chú, macro tự đo hướng camera bằng hình
  pitch_deg?: number;                   // luôn là 80, giới hạn của Roblox
  zoom_level?: number;                  // số nấc phóng to lại, tính từ lúc đã thu nhỏ hết cỡ
  top_down_locked?: boolean;            // false: giữ nguyên góc dọc và zoom
}

interface CompassOrigin {
  u?: number;                           // tâm la bàn, mặc định 0.5
  v?: number;
  north_offset_deg?: number;            // hướng Bắc so với phía trên ảnh, theo chiều kim đồng hồ
}

interface LoadoutSlot {
  slot: 1 | 2 | 3 | 4 | 5 | 6;
  tower_name: string;
  cost?: number;                        // bỏ trống thì macro đọc giá dưới ô trụ
}

interface Waypoint {                    // phải có uv hoặc polar_from_origin
  id?: string;                          // "Scout #1"
  order?: number;                       // chung một hàng đợi với order của các lần nâng
  tower_name: string;
  compass_dir?: Direction;              // nhãn cho người đọc
  uv?: UV | [number, number];
  polar_from_origin?: Polar;
  when?: Condition;
  upgrade_target?: { top?: number; bottom?: number } | Upgrade[];
  target_mode?: TargetMode;
  rotate?: number;                      // số lần bấm R trước khi đặt
  offset_px?: Offset;
  height?: number;                      // 0.05 = cao bằng 5% khoảng cách từ camera tới nhân vật
  retry_policy?: RetryPolicy;
  note?: string;
}

interface UV { u: number; v: number }

interface Polar {
  bearing_deg: number;
  distance_uv: number;                  // 1 = chiều cao ảnh
}

interface Condition {                   // có nhiều điều kiện thì chờ đủ cả
  wave?: number;
  time_left_s?: number | string;        // khi wave còn chừng này: 45 hoặc "0:45"
  cash?: number;
}

interface Upgrade {
  order?: number;                       // bỏ trống thì nâng ngay sau khi đặt
  path?: "top" | "bottom";
  level?: number;                       // nâng tới cấp 1..5
  when?: Condition;
  cost?: number;
}

interface Offset { dx?: number; dy?: number }

interface RetryPolicy {
  max_retries?: number | null;          // null: theo Cài đặt
  retry_delay_ms?: number;
  fallback_action?: Fallback;
}

interface Images {                      // app tự ghi, base64
  reference?: string;
  ui_mask?: string;
}
```

Mấy điểm cần biết khi sửa tay:

- **Thứ tự.** Hàng đợi xếp theo `order`, sau đó theo giờ hẹn. Bước không ghi `wave` thì đi liền sau bước đứng trước nó.
- **(u, v) và hướng không khớp nhau** thì app lấy theo (u, v) và báo lại. Không có `uv` thì lấy `polar_from_origin`.
- **(u, v) ngoài khoảng 0 tới 1** là điểm nằm ngoài ảnh. Vẫn dùng được, macro sẽ đi bộ tới gần.
- **File không kèm `images`** thì người nhận phải tự chụp map rồi bấm **Căn lại**, vì các điểm chỉ đúng với ảnh mà người soạn đã dùng.
- **Viết `height` khi** trụ trên đồi hay sân thượng bị đặt lệch. Chỗ bằng phẳng không cần.

## 4. Thuật toán đổi (u, v) thành chỗ click

### Đầu vào

| Giá trị | Ý nghĩa |
|---|---|
| `u, v, offset_px, height` | Từ file bản đồ |
| `rect` | `ClientRect(x, y, width, height, dpi_scale)` của cửa sổ game |
| `now` | `Camera(yaw, pitch, zoom, fov, focus)`, hoặc ma trận 3×3 đo bằng hình |
| Chế độ click | Con trỏ thật dùng `click.screen`, window message dùng `click.client` |

App không đọc bộ nhớ game nên không có sẵn số yaw, pitch. Nó đo thẳng ma trận `M` ở bước 2 bằng cách so hình. Ma trận này đã gồm cả xoay, zoom và việc nhân vật đứng chỗ khác, nên cũng đúng hơn là tính từ riêng `delta_yaw`.

### Bước 1. DPI và tỉ lệ khung hình

```
W = rect.width * dpi                 H = rect.height * dpi
s = H / 720                          trong game
s = min(W / 1280, H / 720)           khung có dải đen (letterbox, pillarbox)
left = (W - 1280 s) / 2              top = (H - 720 s) / 2
```

Roblox giữ nguyên góc nhìn dọc khi cửa sổ đổi tỉ lệ: rộng hơn 16:9 thì thấy thêm hai bên, hẹp hơn thì bị cắt hai bên, không có dải đen. Vì vậy trong game chỉ tính theo chiều cao. Công thức có dải đen chỉ dùng khi xem ảnh trong một khung khác tỉ lệ (`bars=True`).

### Bước 2. Camera đang xoay, zoom hay đứng lệch

Chiếu điểm từ ảnh chuẩn xuống mặt đất, rồi chiếu lại lên camera hiện tại:

```
x = 1280 u        y = 720 v          F = 360 / tan(fov / 2)

            | F  0  640 |   |  cosψ       sinψ       0   |
G(ψ,φ,z) =  | 0  F  360 | · | -sinψ sinφ  cosψ sinφ  0   |      ψ = yaw, φ = pitch, z = zoom
            | 0  0   1  |   |  sinψ cosφ -cosψ cosφ  1/z |

M = G(now) · T(-focus) · G(reference)⁻¹              focus: chỗ nhân vật đứng, tính trên mặt đất

(a, b, w) = M · (x, y, 1)            x₁ = a / w      y₁ = b / w
```

Nếu camera nhìn thẳng đứng (φ = 90°) và nhân vật đứng đúng chỗ cũ, công thức rút gọn thành phép xoay quen thuộc quanh tâm màn hình, với Δ = `delta_yaw`:

```
x₁ = 640 + z ( cosΔ (x - 640) + sinΔ (y - 360))
y₁ = 360 + z (-sinΔ (x - 640) + cosΔ (y - 360))
```

Hai chỗ khác với cách xoay (u, v) quanh `compass_origin`:

- **Xoay trên mặt đất, không xoay thẳng (u, v).** u và v có đơn vị khác nhau (1280 và 720 pixel) và ảnh chụp nghiêng, nên xoay thẳng sẽ lệch:

  | Sai số trung bình / lớn nhất (pixel) | 5° | 10° | 45° | 90° |
  |---|---|---|---|---|
  | Xoay thẳng (u, v) quanh giữa ảnh | 17 / 27 | 35 / 54 | 143 / 212 | 209 / 334 |
  | Xoay theo pixel quanh giữa ảnh | 4 / 7 | 9 / 15 | 36 / 76 | 53 / 145 |
  | Xoay theo pixel quanh mốc đặt ở (500, 300) | 15 / 20 | 30 / 39 | 126 / 171 | 221 / 280 |
  | Chiếu qua mặt đất (cách đang dùng) | 0 | 0 | 0 | 0 |

  Bảng này tính bằng công thức camera của Roblox với góc dọc 80° và góc nhìn 70°, trên 7 điểm rải khắp ảnh. Kết quả đo trên hình TDX thật nằm ở [mục 5](#5-đã-kiểm-chứng-tới-đâu).

- **Tâm xoay là chỗ nhân vật đứng, không phải `compass_origin`.** Camera Roblox luôn xoay quanh nhân vật. Mốc la bàn chỉ dùng để gắn nhãn hướng và tính `polar_from_origin`. Để mặc định (0.5, 0.5) thì hai tâm trùng nhau.

### Bước 3. Độ cao và phần nhích thêm

Chỗ đặt cao hơn mặt đất một khoảng `h` thì cột thứ ba của ma trận trong `G` có thêm một phần, ở cả hai camera:

```
( 0, -h cosφ, 1/z - h sinφ )
```

Với ma trận đo bằng hình thì suy ngược ra hai trục nằm ngang của mặt đất, lấy tích có hướng để có trục thẳng đứng, rồi cộng `h` lần trục đó (`lifted`).

Sau đó mới nhích thêm, theo pixel màn hình nên không xoay theo camera:

```
x₂ = x₁ + dx         y₂ = y₁ + dy
```

### Bước 4. Kẹp vào vùng an toàn

```
X = left + s x₂      Y = top + s y₂
(a, b) = điểm an toàn gần (X / W, Y / H) nhất
slip   = khoảng cách đã phải dời, tính theo pixel của ảnh chuẩn
client = (a W, b H)                  screen = (rect.x, rect.y) * dpi + client
```

Vùng an toàn bỏ ra mép cửa sổ, nút của Roblox ở trên cùng, phần wave và skip ở giữa phía trên, dãy ô trụ ở dưới.

**Điểm đã bị kẹp không được dùng để đặt trụ** (`slip` quá 4 pixel), vì chỗ mới là một chỗ khác trên bản đồ. Macro đi bộ cho điểm đó hiện ra, không tới được thì căn lại camera hoặc theo `fallback_action`. Chỉ kỹ năng cần nhắm mới dùng điểm đã kẹp.

### Code

Trích nguyên văn từ `tdxmacro/compass.py`, chạy được độc lập với phần còn lại của app.

```python
def fit(width: float, height: float, bars=False) -> tuple[float, float, float]:
    """(tỉ lệ, lề trái, lề trên): điểm (x, y) của ảnh chuẩn nằm ở (trái + x * tỉ lệ, trên + y * tỉ lệ) trong cửa sổ.

    Roblox giữ nguyên góc nhìn dọc khi cửa sổ đổi tỉ lệ: rộng hơn thì thấy thêm hai bên, hẹp hơn thì bị cắt hai bên, không
    bao giờ có dải đen. Vì vậy chỉ tính theo chiều cao. bars=True: cả ảnh nằm gọn trong khung, phần thừa là dải đen
    (letterbox, pillarbox), như khi xem ảnh bản đồ trong ứng dụng.
    """
    if not (width > 0 and height > 0):
        raise ValueError("cửa sổ không có kích thước, có thể đang bị thu nhỏ")
    scale = min(width / REF[0], height / REF[1]) if bars else height / REF[1]
    return scale, (width - REF[0] * scale) / 2, (height - REF[1] * scale) / 2
```

```python
def _ground(camera, height=0.0) -> np.ndarray:
    """Ma trận đưa (Đông, Nam, 1) của mặt phẳng nằm ngang ở độ cao `height` lên ảnh.

    Gốc là chỗ camera nhìn vào. Đơn vị dài là khoảng cách từ camera của ảnh chuẩn tới chỗ đó.
    """
    if camera.zoom <= 0:
        raise ValueError("zoom phải lớn hơn 0")
    yaw, pitch = math.radians(camera.yaw), math.radians(min(max(camera.pitch, 1), 90))
    c, s, sp, cp = math.cos(yaw), math.sin(yaw), math.sin(pitch), math.cos(pitch)
    return _lens(camera) @ np.array([       # ba hàng: sang phải, xuống dưới và độ sâu, nhìn từ camera
        [c, s, 0],
        [-s * sp, c * sp, -height * cp],
        [s * cp, -c * cp, 1 / camera.zoom - height * sp]])
```

```python
def between(now: Camera, height=0.0, reference=Camera()) -> np.ndarray:
    """Ma trận 3x3 đưa điểm trên ảnh chuẩn tới chỗ nó hiện ra ở camera `now`, khi biết góc của cả hai camera."""
    east, south, w = np.linalg.inv(_ground(reference)) @ (now.focus[0] * REF[0], now.focus[1] * REF[1], 1)
    walk = np.array([[1, 0, -east / w], [0, 1, -south / w], [0, 0, 1]])
    m = _ground(now, height) @ walk @ np.linalg.inv(_ground(reference, height))
    return m / m[2, 2]
```

```python
def project(matrix: np.ndarray, x: float, y: float) -> tuple[float, float]:
    """Điểm (x, y) của ảnh chuẩn hiện ra ở đâu. Điểm nằm sau lưng camera vẫn cho đúng phía, để biết đường đi tới nó."""
    u, v, w = matrix @ (x, y, 1.0)
    cx, cy, depth = REF[0] / 2, REF[1] / 2, max(w, NEAR)
    return float(cx + (u - cx * w) / depth), float(cy + (v - cy * w) / depth)
```

```python
def nearest_safe(u: float, v: float) -> tuple[float, float]:
    """Chỗ click được gần nhất."""
    u, v = min(max(u, SAFE[0]), SAFE[2]), min(max(v, SAFE[1]), SAFE[3])
    for left, top, right, bottom in HUD:
        if left < u < right and top < v < bottom:       # đẩy ra phía cạnh gần nhất còn nằm trong khung
            ways = [(left, v), (right, v), (u, top), (u, bottom)]
            return min((w for w in ways if is_safe(*w)), key=lambda w: math.hypot((w[0] - u) * ASPECT, w[1] - v))
    return u, v
```

```python
def to_click(u, v, rect: ClientRect, now=Camera(), offset=(0, 0), height=0.0, reference=Camera(), bars=False) -> Click:
    """Điểm (u, v) trên ảnh chuẩn -> chỗ cần click trên màn hình.

    now: Camera lúc này, hoặc ma trận 3x3 đo bằng hình ảnh (camera.Pose.matrix). Ma trận đo được thì đúng hơn, vì nó tính
    cả việc nhân vật đang đứng chỗ khác. offset: nhích thêm vài pixel của ảnh chuẩn, không xoay theo camera.
    """
    if not all(map(math.isfinite, (u, v, *offset, height, rect.x, rect.y, rect.width, rect.height))):
        raise ValueError("toạ độ phải là số")
    # Bước 1: pixel thật và tỉ lệ khung hình. Windows trả DPI bằng 0 khi cửa sổ vừa đóng: coi như 100%.
    dpi = rect.dpi_scale if math.isfinite(rect.dpi_scale) and rect.dpi_scale > 0 else 1.0
    width, high = rect.width * dpi, rect.height * dpi
    scale, left, top = fit(width, high, bars)
    # Bước 2: camera đang xoay, zoom hay đứng lệch so với lúc chụp ảnh. Bước 3: bù độ cao rồi mới nhích thêm.
    matrix = between(now, height, reference) if isinstance(now, Camera) else lifted(np.asarray(now, float), height, reference)
    x, y = project(matrix, u * REF[0], v * REF[1])
    x, y = left + (x + offset[0]) * scale, top + (y + offset[1]) * scale
    # Bước 4: kẹp vào vùng an toàn, và nhớ đã phải dời bao xa.
    safe_u, safe_v = nearest_safe(x / width, y / high)
    slip = math.hypot(safe_u * width - x, safe_v * high - y) / scale
    client = min(round(safe_u * width), round(width) - 1), min(round(safe_v * high), round(high) - 1)
    return Click(client, (round(rect.x * dpi) + client[0], round(rect.y * dpi) + client[1]), slip)
```

Dùng thử:

```python
from tdxmacro.compass import Camera, ClientRect, to_click

game = ClientRect(x=120, y=60, width=1536, height=864, dpi_scale=1.25)
click = to_click(0.328, 0.347, game, now=Camera(yaw=12, zoom=0.95), offset=(4, 0))
click.client    # (620, 449)   PostMessage: lParam = y << 16 | x
click.screen    # (770, 524)   SetCursorPos / SendInput
click.ok        # True; False thì đừng đặt trụ ở đây
```

### Các ca biên

| Ca | Khi nào gặp | Xử lý |
|---|---|---|
| Chia cho 0: cửa sổ 0×0 | Game bị thu nhỏ xuống taskbar | Báo lỗi, không click |
| Chia cho 0: `w` ≤ 0 | Điểm nằm ngang hoặc sau lưng camera | Lấy `max(w, 0.05)`, điểm văng ra xa nên bị coi là ngoài khung |
| Chia cho 0: zoom = 0 | File sửa tay sai | Báo lỗi |
| Điểm trùng tâm la bàn | `atan2(0, 0)` không có nghĩa | Hướng N, khoảng cách 0 |
| DPI bằng 0 hoặc NaN | Cửa sổ vừa đóng | Coi như 100% |
| Nhân DPI hai lần | Số đo đã là pixel thật mà còn nhân tiếp | App khai báo hiểu DPI từng màn hình nên Windows trả pixel thật, `dpi_scale` để 1 |
| Cửa sổ không phải 16:9 | Laptop 16:10, màn hình siêu rộng | Tính theo chiều cao, giữ nguyên tâm |
| Ngoài khung, dưới HUD | Nhân vật đứng xa, trụ sát mép | `ok = False`: đi bộ, căn lại, hoặc theo `fallback_action` |
| Toạ độ là NaN, vô cực | File hỏng | Báo lỗi lúc đọc file |

## 5. Đã kiểm chứng tới đâu

### Trên hình TDX thật

Lấy từ video một trận thật, đoạn người chơi xoay camera ở góc từ trên xuống. Vị trí đúng suy ra từ vài trăm điểm khớp giữa hai khung hình, còn mỗi cách tính chỉ được biết góc xoay. Mỗi ô là độ lệch trung bình / lớn nhất của 20 điểm rải khắp ảnh, tính bằng pixel trên khung 1280×720.

| Camera xoay | Xoay thẳng (u, v) | Xoay theo pixel quanh giữa ảnh | Xoay theo pixel quanh mốc (500, 300) | Chiếu qua mặt đất |
|---|---|---|---|---|
| 8,4° | 25 / 46 | 5 / 11 | 25 / 31 | 0,8 / 1,4 |
| 14,8° | 44 / 81 | 9 / 21 | 43 / 55 | 1,3 / 2,3 |
| 30,6° | 89 / 163 | 20 / 49 | 87 / 115 | 2,8 / 6,9 |

Trong đoạn đó zoom đo được luôn là 100%, tâm xoay không rời giữa màn hình quá 1,5 pixel. Như vậy góc dọc 80°, góc nhìn 70° và tâm xoay ở chỗ nhân vật là đúng với game.

- **Map còn tối.** Map mở ra khoảng 5 giây mới bật đèn. Lúc còn tối, macro vẫn nhận ra map dựa vào ảnh chụp lúc sáng, góc đo được lệch vài pixel ở rìa. Đèn bật rồi thì sai số dưới 1 pixel.
- **Nhận nhầm map.** So với 771 ảnh của những trận khác, không ảnh nào bị nhận nhầm.

### Bằng test tự động

`tests/test_compass.py` so công thức với một camera giả lập viết theo cách khác. `tests/test_camera.py` cho macro tự căn từ nhiều hướng, độ nhạy chuột, FPS, tỉ lệ cửa sổ rồi kiểm tra trụ rơi đúng chỗ, và kiểm tra rằng `to_click` với đường đi thật trong app ra cùng một điểm. `tests/test_plan_run.py` chơi trọn kế hoạch trên một TDX giả.

### Còn phải thử trong game

- Cả trận từ đầu tới cuối: app mới chạy trọn trận trên TDX giả, chưa chạy trong TDX thật.
- Các map khác. Số đo ở trên chỉ lấy từ một map; map ít chi tiết hoặc có nhiều vật cao có thể kém hơn.
- Ảnh bản đồ chỉ rộng bằng một màn hình lúc thu nhỏ hết cỡ. Muốn đặt trụ ngoài vùng đó thì ghi bằng F9, hoặc sửa (u, v) trong file.
- Chạy ngầm bằng window message: Roblox thường bỏ qua, nên đây vẫn là tính năng thử nghiệm.
