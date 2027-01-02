# TDX Macro

Macro cho Tower Defense X (Roblox) trên Windows 10/11. Bấm ghi rồi chơi thắng một trận: macro nhìn màn hình để hiểu trận đó và tự chơi lại.

![Giao diện](docs/screenshot.png)

## Tải về

Vào mục **Releases** của trang này, tải `TDXMacro.exe` và mở lên, không cần cài đặt. Ứng dụng tự báo khi có bản mới.

Windows SmartScreen có thể cảnh báo vì file chưa có chữ ký số. File được GitHub Actions build công khai từ mã nguồn ở đây, kèm mã SHA-256 để đối chiếu.

## Rủi ro tài khoản

Ứng dụng chỉ chụp màn hình và gửi chuột/phím qua Windows. Nó không đọc/ghi bộ nhớ Roblox, không inject. Dù vậy, **không macro nào bảo đảm tài khoản an toàn tuyệt đối**: việc tự động chơi có thể trái quy định của Roblox hoặc của nhà phát triển TDX, và quy định có thể đổi. Hãy xem quy định hiện hành của game và tự cân nhắc.

## Dùng nhanh

1. Mở TDX ở chế độ cửa sổ, đứng ở sảnh. Ứng dụng tự đưa vùng game về 1280×720 ở góc trên trái.
2. Bấm **Tạo mới**, rồi nhấn **F9** để ghi.
3. Vào trận như bình thường: chọn map, chọn độ khó, bấm BEGIN.
4. Lúc trận vừa mở, macro tự căn camera trong vài giây. Chưa đặt trụ vội, đợi tiếng bíp và chữ "Chơi thôi!" trên thanh tiêu đề của game.
5. Chơi thắng trận đó. Đi lại, xoay, zoom camera đều được. Trận kết thúc thì macro tự dừng ghi.
6. Nhấn **F10** để macro chơi lại, **F10** lần nữa để dừng ngay. Đang đứng ở sảnh, ở màn chọn map, màn chọn độ khó hay đã vào trận đều được.

Muốn chơi nhiều trận thì tăng **Số vòng** (0 = không giới hạn). Hết trận, macro tự về sảnh và vào trận mới.

Lúc ghi mà lỡ tay, nhấn **F10** để bỏ thao tác vừa rồi khỏi macro. Đặt nhầm trụ rồi bán ngay thì macro tự bỏ cả hai.

### Cần giống lúc ghi

- Cùng bộ trụ mang theo. Xếp khác ô thì macro nhận lại theo giá tiền, thiếu trụ thì macro cảnh báo.
- Cùng map và độ khó. Ghi từ sảnh thì macro tự chọn lại đúng như vậy. Lượt bỏ phiếu không có map đó thì nó bấm CHANGE MAPS để đổi lượt.
- Giữ cửa sổ Roblox ở phía trước khi macro đang chạy.

## Macro hiểu và chơi lại thế nào

Lúc ghi, mỗi phím và cú click được đối chiếu với những gì hiện ra trên màn hình: số trụ, bảng trụ, tiền, wave, đồng hồ. Nhờ vậy bảng thao tác ghi "Nâng Scout #1 nhánh trên lên cấp 3" chứ không phải "nhấn phím E". Thao tác hụt thì không được ghi.

| Việc | Lúc chơi lại |
|---|---|
| Canh giờ | Theo wave và đồng hồ của game, không theo giây trên máy. Máy lag hay wave qua sớm vẫn đúng lúc |
| Đặt trụ | Chờ đủ tiền, đặt, rồi xem số trụ có tăng không. Bị báo vướng chỗ thì nhích ra một chút |
| Nâng cấp | Mở đúng bảng của trụ, xem đang cấp mấy, chờ đủ tiền rồi mới bấm, xem cấp đã lên chưa. Không nâng thừa, không nâng nhầm trụ |
| Ngắm, kỹ năng, bán, skip | Nhìn bảng trụ và hộp skip để biết đã xong chưa. Kỹ năng đang hồi thì chờ |
| Trụ bị phá | Thấy số trụ giảm thì tìm trụ bị mất, đặt lại và nâng lại đúng cấp |
| Camera | Đưa góc nhìn về đúng lúc ghi trước khi đặt trụ, đo lại trong trận và tự căn khi lệch. Trụ ở xa thì macro đi bộ tới gần |
| Vào trận | Tìm nút theo chữ, thẻ độ khó theo hình. Tự đi bộ tới đúng bảng map rồi giữ E để bỏ phiếu. Nhìn số phiếu để biết game đã nhận cú bấm chưa |

## Khi macro làm sai

- Thấy báo **MÁY QUÁ CHẬM** lúc đang ghi thì tắt bớt ứng dụng (quay màn hình, trình duyệt) hoặc giảm đồ hoạ Roblox rồi ghi lại, vì trận đó dễ bị ghi sót.
- Bước nào macro chưa chắc thì cột **Ghi chú** có chữ "Xem lại". Nhấp đúp vào dòng đó để sửa.
- Dòng chữ trên thanh tiêu đề của game và dòng trạng thái trong ứng dụng cho biết macro đang đọc được gì. Nếu wave, tiền hay số trụ sai so với trong game thì đó là chỗ hỏng.
- Bấm **Gói báo lỗi** để lưu nhật ký, ảnh chụp và macro của 3 lần ghi/chạy gần nhất thành một file zip, rồi gửi kèm một câu mô tả. Ảnh có thể thấy tên người chơi và khung chat, nên chỉ gửi cho người tin được. Link server riêng và tên tác giả không nằm trong gói.

TDX cập nhật làm đổi giao diện thì macro có thể đọc sai cho tới khi ứng dụng có bản mới.

## Chia sẻ macro

Bấm **Xuất file** để có một file `.json` chứa đủ các bước, góc camera và ảnh mẫu. Người nhận bấm **Nhập file** là dùng được. File macro không chạy được lệnh trên máy: chỉ gồm các loại bước có sẵn, không gửi được phím Windows hay Alt, và chỉ click trong cửa sổ Roblox.

Macro và cài đặt nằm ở `%APPDATA%\TDXMacro`, cập nhật ứng dụng không làm mất.

## Tuỳ chỉnh thêm

**Sửa bước bằng tay.** Nút **Thêm bước** có đủ các loại bước, từ đặt trụ tới chờ wave, chờ tiền, click hình ảnh. Bước có wave thì chờ tới đúng wave và giờ đó, bước không có wave thì chạy theo thời gian chờ.

**Tác vụ nền.** Tự lặp lại trong lúc các bước đang chờ: spam kỹ năng, hoặc tự click khi thấy một hình.

**Camera.** Góc chuẩn được chụp tự động lúc ghi. Các lựa chọn nằm ở tab **Camera**:

| Mục | Ý nghĩa |
|---|---|
| Góc dọc | Từ trên xuống, từ trên xuống với camera đảo trục, hoặc giữ nguyên |
| Thu nhỏ hết cỡ bằng | Lăn chuột, phím O, hoặc không thu nhỏ |
| Kiểm tra trước khi đặt và nâng trụ | Đo lại góc nhìn trong trận |
| Căn lại sau mấy lần hụt | Đặt trụ hụt liên tiếp thì căn lại, có giới hạn số lần mỗi ván |

Cách căn không dựa vào số giây hay số pixel cố định, nên độ nhạy chuột, FPS và độ trễ không làm sai kết quả.

**Nhận diện.** Bình thường không cần chọn gì. Chỉ khoanh tay vùng số wave, số tiền khi dòng trạng thái báo sai.

**Tự vào lại khi mất kết nối.** Bật trong **Cài đặt**. Macro cần có phần **Vào trận**, tức là trận đó được ghi từ sảnh.

**Phím tắt của TDX.** Nếu đã đổi phím trong game, sửa lại trong **Cài đặt**. Mặc định: E/R nâng cấp, G kỹ năng, Q huỷ, Backspace bán.

**Chạy ngầm.** Gửi thao tác thẳng vào cửa sổ, không chiếm chuột. Roblox thường đọc chuột thật và bỏ qua kiểu này, nên đây là tính năng thử nghiệm và không xoay được camera.

## Phát hành bản mới (dành cho chủ repo)

Vào **Actions → Release → Run workflow**, nhập số phiên bản (ví dụ `1.0.1`). GitHub chạy test, build file exe, chạy thử và tạo release. Muốn thử trước thì bỏ chọn **Phát hành**: file exe nằm ở mục Artifacts của lần chạy, chưa ai khác nhận được. Repo phải để công khai thì ứng dụng của người khác mới kiểm tra cập nhật được.

## Chạy từ mã nguồn

Cần Python 3.12.

```
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m tdxmacro
.venv\Scripts\python -m pytest -n auto --ignore=tests/test_win32.py
```

| File | Việc |
|---|---|
| `tdxmacro/model.py` | Định dạng macro, các loại bước, kiểm tra dữ liệu |
| `tdxmacro/hud.py` | Đọc màn hình TDX: wave, đồng hồ, tiền, trụ, bảng trụ, thông báo, các màn chờ |
| `tdxmacro/recorder.py` | Nghe phím và chuột |
| `tdxmacro/learn.py` | Hiểu thao tác của người chơi từ những gì màn hình cho thấy |
| `tdxmacro/recording.py` | Ghi một trận từ sảnh tới lúc kết thúc |
| `tdxmacro/player.py` | Chạy macro, tác vụ nền, xây lại trụ, kết nối lại |
| `tdxmacro/smart.py` | Thao tác có nhìn màn hình: vào trận, đặt, nâng, ngắm, kỹ năng, bán |
| `tdxmacro/camera.py` | Căn camera, đo góc nhìn bằng hình, đi lại |
| `tdxmacro/vision.py` | OCR, tìm ảnh, so sánh vùng trụ |
| `tdxmacro/report.py` | Nhật ký và gói báo lỗi |
| `tdxmacro/win32.py` | Cửa sổ, chụp hình, chuột, phím |
| `tdxmacro/updater.py` | Cập nhật qua GitHub Releases |

`tests/fake_tdx.py` là một game giả có HUD và luật chơi của TDX, để test cả quá trình ghi rồi chơi lại mà không cần Roblox.

Thêm loại bước mới: khai báo trong `STEP_TYPES` (model.py) và viết hàm `_do_<tên>` trong player.py. Hộp thoại chỉnh sửa tự sinh ra.

## Giấy phép

MIT
