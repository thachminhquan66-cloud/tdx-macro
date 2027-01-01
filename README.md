# TDX Macro

Macro cho Tower Defense X (Roblox) trên Windows 10/11. Ghi và phát lại thao tác, đọc số wave và tiền trên màn hình, tự xây lại trụ bị phá, tự vào ván mới.

![Giao diện](docs/screenshot.png)

## Tải về

Vào mục **Releases** của trang này, tải `TDXMacro.exe` và mở lên, không cần cài đặt. Ứng dụng tự báo khi có bản mới.

Windows SmartScreen có thể cảnh báo vì file chưa có chữ ký số. File được GitHub Actions build công khai từ mã nguồn ở đây, kèm mã SHA-256 để đối chiếu.

## Rủi ro tài khoản

Ứng dụng chỉ chụp màn hình và gửi chuột/phím qua Windows. Nó không đọc/ghi bộ nhớ Roblox, không inject. Dù vậy, **không macro nào bảo đảm tài khoản an toàn tuyệt đối**: việc tự động chơi có thể trái quy định của Roblox hoặc của nhà phát triển TDX, và quy định có thể đổi. Hãy xem quy định hiện hành của game và tự cân nhắc.

## Dùng nhanh

1. Mở TDX ở chế độ cửa sổ. Ứng dụng tự đưa vùng game về 1280×720 ở góc trên trái.
2. Bấm **Tạo mới**, nhập map và độ khó.
3. Vào đầu ván, mở tab **Camera** và bấm **Căn camera và lưu góc chuẩn**.
4. Nhấn **F9**, chơi như bình thường, nhấn **F9** lần nữa để dừng ghi.
5. Chọn **Khác → Gộp thao tác ghi thành Đặt trụ / Nâng cấp**.
6. Vào tab **Nhận diện**, khoanh vùng số wave, số tiền, chọn một điểm đất trống và cắt ảnh nhận ra bảng trụ. Bấm **Đọc thử** để kiểm tra.
7. Nhấn **F10** để chạy, **F10** lần nữa để dừng ngay.

Để macro không bị lệch khi lag, hãy đặt **Chờ đủ tiền** cho bước Đặt trụ và Nâng cấp, và chèn bước **Chờ wave** thay cho chờ theo giây.

### Macro tự kiểm chứng thế nào

| Thao tác | Cách làm |
|---|---|
| Bấm nút, chọn thẻ | **Click hình ảnh** tìm nút theo hình, chịu được UI to nhỏ khác nhau (75–133%). Chờ nút đứng yên mới bấm, bấm lại nếu nút chưa biến mất |
| Góc nhìn | **Chuẩn hoá camera** đưa về đúng ảnh góc chuẩn rồi mới cho đặt trụ (xem bên dưới) |
| Đặt trụ | Tiền bị trừ; nếu không thấy thì xem đất có đổi hình và có mở được bảng trụ không |
| Nâng cấp | Thấy bảng trụ mới bấm phím, rồi chờ tiền bị trừ. Chưa chọn vùng đọc tiền thì không kiểm chứng được |
| Vẫn hụt | Thử lại tại chỗ, sau đó theo lựa chọn **Nếu thử lại vẫn hụt** của bước. Mặc định là chạy tiếp và tự làm bù khi rảnh; các cấp nâng sau của trụ đó xếp hàng đúng thứ tự |

Thời gian chờ xác nhận tự giãn theo độ trễ đo được, hiện ở dòng trạng thái ("phản hồi 0.4s").

### Camera

Bước **Chuẩn hoá camera** chạy ở đầu mỗi ván:

1. Chờ map tải xong và hình đứng yên.
2. Kéo góc dọc tới khi hình không đổi nữa, tức là đã chạm giới hạn của game. Sau đó thu nhỏ theo cách tương tự.
3. So với ảnh góc chuẩn để biết đang xoay lệch bao nhiêu độ. Kéo thử một đoạn ngắn để đo độ nhạy chuột trên máy đang chạy, rồi xoay cho khớp.
4. Đo hai lần cách nhau, cùng kết quả mới cho chạy tiếp. Phần lệch nhỏ còn lại được bù vào vị trí trụ.

Không có bước nào dựa vào số giây hay số pixel cố định, nên độ nhạy chuột, FPS và độ trễ input không làm sai kết quả.

Trong ván, camera được đo lại trước khi đặt, nâng và xây lại trụ. Nếu lệch, hoặc đặt trụ hụt nhiều lần liên tiếp, macro tự căn lại (có giới hạn số lần mỗi ván).

Thông số nằm trong mục `camera` của file macro, nên đi theo file khi chia sẻ:

```json
"camera": {
  "pitch": "down",        // down | up (đảo trục) | none
  "zoom": "wheel",        // wheel | key (phím O) | none
  "zoom_in": 0,           // số nấc phóng to lại sau khi đã thu nhỏ hết cỡ
  "load_wait": 30,        // giây chờ map tải tối đa
  "guard": true,          // đo lại camera trước khi đặt/nâng trụ
  "reset_after": 2,       // căn lại sau mấy lần hụt liên tiếp, 0 = tắt
  "max_resets": 3,        // số lần căn lại tối đa mỗi ván
  "reference": "…",       // ảnh góc chuẩn (JPEG base64)
  "ui_mask": "…"          // vùng UI cần bỏ qua khi so sánh (PNG base64)
}
```

Tạo macro mới cho map đã có góc chuẩn thì ứng dụng tự dùng lại. Với macro cũ, bấm **Lấy từ macro cùng map**. Độ nhạy chuột không được lưu vì mỗi máy mỗi khác, macro tự đo lại.

### Chạy liên tục nhiều ván

- Cuối vòng lặp, thêm bước **Click hình ảnh** với ảnh nút Play Again, thời gian chờ tối đa là 0.
- Skip Wave hoặc Vote Map: thêm tác vụ nền **Tự click khi thấy hình**.
- Đặt **Số vòng** về 0 để chạy vô hạn.

### Tự vào lại khi mất kết nối

Bật trong **Cài đặt**. Sau khi vào lại, nhân vật đứng ở sảnh, nên cần ghi các thao tác từ sảnh vào trận ở phần **Vào trận** (ô chọn phía trên bảng thao tác). Các click ghi ở phần này tự đổi thành Click hình ảnh.

### Mẹo

- Đừng xoay camera trong lúc ghi, hãy để bước Chuẩn hoá camera lo.
- Với nút vẫn nằm yên sau khi bấm (thẻ chọn chế độ), tắt **Click lại nếu hình chưa biến mất**.
- Nếu đổi phím tắt trong TDX, sửa lại trong **Cài đặt**. Mặc định: E/R nâng cấp, G kỹ năng, Q huỷ, Backspace bán.

### Chạy ngầm

Chế độ này gửi thao tác thẳng vào cửa sổ bằng Windows Message, không chiếm chuột. Roblox thường đọc chuột thật và bỏ qua kiểu thao tác này, nên đây là tính năng thử nghiệm. Hãy thử với macro ngắn trước.

## Chia sẻ macro

Bấm **Xuất file** để có một file `.json` chứa đủ các bước, ảnh mẫu và vùng nhận diện. Người nhận bấm **Nhập file** là dùng được. File macro không chạy được lệnh trên máy: chỉ gồm các loại bước có sẵn, không gửi được phím Windows hay Alt, và chỉ click trong cửa sổ Roblox.

Macro và cài đặt nằm ở `%APPDATA%\TDXMacro`, cập nhật ứng dụng không làm mất.

## Phát hành bản mới (dành cho chủ repo)

Vào **Actions → Release → Run workflow**, nhập số phiên bản (ví dụ `1.0.1`). GitHub chạy test, build file exe, chạy thử và tạo release. Muốn thử trước thì bỏ chọn **Phát hành**: file exe nằm ở mục Artifacts của lần chạy, chưa ai khác nhận được. Repo phải để công khai thì ứng dụng của người khác mới kiểm tra cập nhật được.

## Chạy từ mã nguồn

Cần Python 3.12.

```
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m tdxmacro
.venv\Scripts\python -m pytest
```

| File | Việc |
|---|---|
| `tdxmacro/model.py` | Định dạng macro, các loại bước, kiểm tra dữ liệu |
| `tdxmacro/player.py` | Chạy macro, tác vụ nền, xây lại trụ, kết nối lại |
| `tdxmacro/camera.py` | Căn camera, đo góc nhìn bằng hình, canh lệch trong ván |
| `tdxmacro/recorder.py` | Ghi thao tác |
| `tdxmacro/vision.py` | OCR, tìm ảnh, so sánh vùng trụ |
| `tdxmacro/win32.py` | Cửa sổ, chụp hình, chuột, phím |
| `tdxmacro/updater.py` | Cập nhật qua GitHub Releases |

Thêm loại bước mới: khai báo trong `STEP_TYPES` (model.py) và viết hàm `_do_<tên>` trong player.py. Hộp thoại chỉnh sửa tự sinh ra.

## Giấy phép

MIT
