# TDX Macro

Macro cho Tower Defense X (Roblox) trên Windows 10/11. Chấm chỗ đặt trụ lên ảnh bản đồ, hoặc ghi lại một trận thắng, rồi để macro nhìn màn hình và tự chơi trận đó.

![Giao diện](docs/screenshot.png)

*Bản đồ trong hình là hình vẽ minh hoạ.*

## Tải về

Vào mục **Releases** của trang này, tải `TDXMacro.exe` và mở lên, không cần cài đặt. Ứng dụng tự báo khi có bản mới.

Windows SmartScreen có thể cảnh báo vì file chưa có chữ ký số. File được GitHub Actions build công khai từ mã nguồn ở đây, kèm mã SHA-256 để đối chiếu.

## Rủi ro tài khoản

Ứng dụng chỉ chụp màn hình và gửi chuột/phím qua Windows. Nó không đọc/ghi bộ nhớ Roblox, không inject. Dù vậy, **không macro nào bảo đảm tài khoản an toàn tuyệt đối**: việc tự động chơi có thể trái quy định của Roblox hoặc của nhà phát triển TDX, và quy định có thể đổi. Hãy xem quy định hiện hành của game và tự cân nhắc.

## Dùng nhanh

Mở TDX ở chế độ cửa sổ. Ứng dụng tự đưa vùng game về 1280×720 ở góc trên trái.

### Cách 1: chấm trên bản đồ

1. Bấm **Tạo mới**, ghi tên map đúng như trên bảng bỏ phiếu và chọn độ khó.
2. Vào một trận của map đó, quay lại ứng dụng và bấm **Chụp map**. Macro kéo camera nhìn từ trên xuống rồi chụp, mất vài giây.
3. Nhấn phím **1-6** để cầm trụ và click lên bản đồ để đặt. Lần đầu dùng ô nào thì ứng dụng hỏi tên trụ ở ô đó.
4. Chọn một trụ rồi nhấn **E** (nhánh trên) hoặc **R** (nhánh dưới) để thêm một lần nâng cấp.
5. Muốn bước nào chờ tới wave nào thì chọn bước đó và điền ô **Wave** ở dưới cùng. Để trống thì macro làm lần lượt, đủ tiền tới đâu làm tới đó.
6. Bấm **Rê thử** để xem chuột chỉ tới từng chỗ trong game mà không đặt gì. Đúng hết rồi thì nhấn **F10** để chạy.

Nhìn số trên mỗi trụ để biết thứ tự đặt, và số bên dưới để biết cấp sau khi làm hết kế hoạch. Kéo trụ để dời chỗ. Ctrl+Z để hoàn tác.

### Cách 2: ghi một trận

1. Bấm **Tạo mới**, đứng ở sảnh rồi nhấn **F9** để ghi.
2. Vào trận như bình thường: chọn map, chọn độ khó, bấm BEGIN.
3. Lúc trận vừa mở, macro tự căn camera trong vài giây. Chưa đặt trụ vội, đợi tiếng bíp và chữ "Chơi thôi!" trên thanh tiêu đề của game.
4. Chơi thắng trận đó. Đi lại, xoay, zoom camera đều được. Trận kết thúc thì macro tự dừng ghi.
5. Các trụ vừa đặt hiện lên tab **Bản đồ** theo đúng giờ trong trận. Sửa lại nếu muốn, rồi nhấn **F10** để macro chơi.

Lúc ghi mà lỡ tay, nhấn **F10** để bỏ thao tác vừa rồi khỏi macro. Đặt nhầm trụ rồi bán ngay thì macro tự bỏ cả hai.

### Khi chạy

Đang đứng ở sảnh, ở màn chọn map, màn chọn độ khó hay đã vào trận đều được, macro tự biết. Nhấn **F10** lần nữa để dừng ngay.

Muốn chơi nhiều trận thì tăng **Số vòng** (0 = không giới hạn). Hết trận, macro tự về sảnh và vào trận mới.

Macro cần:

- Đúng bộ trụ của kế hoạch. Xếp khác ô thì macro nhận lại theo giá tiền, thiếu trụ thì macro cảnh báo.
- Đúng map và độ khó. Lượt bỏ phiếu không có map đó thì nó bấm CHANGE MAPS để đổi lượt.
- Cửa sổ Roblox ở phía trước trong lúc chạy.

## Macro hiểu và chơi trận thế nào

Lúc ghi, mỗi phím và cú click được đối chiếu với những gì hiện ra trên màn hình: số trụ, bảng trụ, tiền, wave, đồng hồ. Nhờ vậy bảng thao tác ghi "Nâng Scout #1 nhánh trên lên cấp 3" chứ không phải "nhấn phím E". Thao tác hụt thì không được ghi.

| Việc | Lúc chơi |
|---|---|
| Canh giờ | Theo wave và đồng hồ của game, không theo giây trên máy. Máy lag hay wave qua sớm vẫn đúng lúc |
| Tìm chỗ trên bản đồ | So hình đang thấy với ảnh bản đồ để biết camera xoay, zoom, đứng lệch bao nhiêu rồi tính ra chỗ click |
| Đặt trụ | Chờ đủ tiền, đặt, rồi xem số trụ có tăng không. Bị báo vướng chỗ thì nhích ra một chút |
| Nâng cấp | Mở đúng bảng của trụ, xem đang cấp mấy, chờ đủ tiền rồi mới bấm, xem cấp đã lên chưa. Không nâng thừa, không nâng nhầm trụ |
| Ngắm, kỹ năng, bán, skip | Nhìn bảng trụ và hộp skip để biết đã xong chưa. Kỹ năng đang hồi thì chờ |
| Trụ bị phá | Thấy số trụ giảm thì tìm trụ bị mất, đặt lại và nâng lại đúng cấp |
| Camera | Đưa góc nhìn về đúng như ảnh bản đồ trước khi đặt trụ, đo lại trong trận và tự căn khi lệch. Trụ ở xa thì macro đi bộ tới gần |
| Vào trận | Tìm nút theo chữ, thẻ độ khó theo hình. Tự đi bộ tới đúng bảng map rồi giữ E để bỏ phiếu. Nhìn số phiếu để biết game đã nhận cú bấm chưa |

Công thức, sơ đồ và code của phần bản đồ: [docs/waypoints.md](docs/waypoints.md).

## Khi macro làm sai

- Trụ bị đặt lệch thì bấm **Rê thử** để xem lệch thế nào. Lệch đều cùng một phía thì dùng **Căn lại**, lệch một trụ thì kéo trụ đó. Trụ trên đồi hay sân thượng thì chỉnh **Độ cao chỗ đặt** trong mục **Nâng cao** của bước đó.
- Thấy báo **MÁY QUÁ CHẬM** lúc đang ghi thì tắt bớt ứng dụng (quay màn hình, trình duyệt) hoặc giảm đồ hoạ Roblox rồi ghi lại, vì trận đó dễ bị ghi sót.
- Bước nào macro chưa chắc thì cột **Ghi chú** có chữ "Xem lại". Nhấp đúp vào dòng đó để sửa.
- Dòng chữ trên thanh tiêu đề của game và dòng trạng thái trong ứng dụng cho biết macro đang đọc được gì. Nếu wave, tiền hay số trụ sai so với trong game thì đó là chỗ hỏng.
- Bấm **Gói báo lỗi** để lưu nhật ký, ảnh chụp và macro của 3 lần ghi/chạy gần nhất thành một file zip, rồi gửi kèm một câu mô tả. Ảnh có thể thấy tên người chơi và khung chat, nên chỉ gửi cho người tin được. Link server riêng và tên tác giả không nằm trong gói.

TDX cập nhật làm đổi giao diện thì macro có thể đọc sai cho tới khi ứng dụng có bản mới.

## Chia sẻ

| Nút | File | Dùng khi |
|---|---|---|
| **Xuất file** | `.json`, chứa đủ mọi thứ của macro | Gửi cho người khác dùng giống hệt mình |
| **Xuất bản đồ** ở tab Bản đồ | `.map.json` hoặc `.map.yaml`, gọn và dễ đọc | Muốn mở ra sửa tay, hoặc viết kế hoạch từ đầu |

Người nhận bấm **Nhập file** để mở cả hai loại. Cách viết file bản đồ: [docs/waypoints.md](docs/waypoints.md), file mẫu: [JSON](docs/example.map.json), [YAML](docs/example.map.yaml).

File từ người khác không chạy được lệnh trên máy: chỉ gồm các loại bước có sẵn, không gửi được phím Windows hay Alt, và chỉ click trong cửa sổ Roblox.

Macro và cài đặt nằm ở `%APPDATA%\TDXMacro`, cập nhật ứng dụng không làm mất.

## Tuỳ chỉnh thêm

**Sửa bước bằng tay.** Tab **Thao tác** có đủ mọi bước của macro, kể cả phần vào trận. Nút **Thêm bước** có đủ các loại bước, từ đặt trụ tới chờ wave, chờ tiền, click hình ảnh. Bước có wave thì chờ tới đúng wave và giờ đó, bước không có wave thì làm sau bước trước nó, cách đúng khoảng chờ đã đặt.

**Tác vụ nền.** Tự lặp lại trong lúc các bước đang chờ: spam kỹ năng, hoặc tự click khi thấy một hình.

**Camera.** Cách kéo camera về góc chuẩn nằm ở tab **Camera**, đổi xong thì chụp lại map:

| Mục | Ý nghĩa |
|---|---|
| Góc dọc | Từ trên xuống, từ trên xuống với camera đảo trục, hoặc giữ nguyên |
| Thu nhỏ hết cỡ bằng | Lăn chuột, phím O, hoặc không thu nhỏ |
| Kiểm tra trước khi đặt và nâng trụ | Đo lại góc nhìn trong trận |
| Căn lại sau mấy lần hụt | Đặt trụ hụt liên tiếp thì căn lại, có giới hạn số lần mỗi ván |

Cách căn không dựa vào số giây hay số pixel cố định, nên độ nhạy chuột, FPS và độ trễ không làm sai kết quả.

**Nhận diện.** Bình thường không cần chọn gì. Chỉ khoanh tay vùng số wave, số tiền khi dòng trạng thái báo sai.

**Tự vào lại khi mất kết nối.** Bật trong **Cài đặt**. Macro cần có phần **Vào trận**: có sẵn khi tạo macro với tên map và độ khó, hoặc khi ghi từ sảnh.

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
| `tdxmacro/compass.py` | Phép tính: 8 hướng, xoay và chiếu, đổi (u, v) thành chỗ click |
| `tdxmacro/plan.py` | Soạn trận trên bản đồ: thêm trụ, nâng cấp, xếp thứ tự |
| `tdxmacro/mapfile.py` | Đọc và ghi file bản đồ JSON, YAML |
| `tdxmacro/ui/map_editor.py` | Tab Bản đồ |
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
