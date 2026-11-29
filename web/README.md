# Web dashboard và ứng dụng Android

Thư mục này chứa một giao diện Vue 3 dùng chung cho:

- dashboard web chạy bằng Vite tại `http://localhost:5173`;
- ứng dụng Android được đóng gói bằng Capacitor 8;
- màn hình tổng quan, hoạt động, cảnh báo, nhật ký, hồ sơ và điều khiển cảnh báo từ xa.

Bản giao diện mới dùng chung cho web và APK, có thanh điều hướng dưới cùng trên điện thoại. Thử bản web local tại `http://127.0.0.1:4173/` sau khi chạy `npm.cmd run build` và `npm.cmd run preview -- --host 127.0.0.1 --port 4173`. Bản này chưa được đưa lên Amplify.

Giao diện gọi API HTTP đã cấu hình (FastAPI local hoặc API Gateway/Lambda). Nó không kết nối trực tiếp tới MQTT hay cơ sở dữ liệu.

## 1. Cấu trúc

| Đường dẫn | Chức năng |
| --- | --- |
| `src/` | Mã Vue, CSS và logic gọi API |
| `android/` | Dự án Android do Capacitor tạo |
| `vite.config.js` | Cấu hình Vite và proxy API khi chạy web local |
| `capacitor.config.json` | Cấu hình đóng gói ứng dụng Android |
| `package.json` | Lệnh cài, chạy, build và đồng bộ Android |

## 2. Chạy web bằng Docker Compose

Từ thư mục gốc dự án:

```powershell
docker compose --env-file infra/local/.env -f infra/local/compose.yaml up --build -d
```

Mở <http://localhost:5173>. Mã nguồn `web/` được mount vào container nên phần lớn thay đổi giao diện sẽ được Vite cập nhật tự động.

Nếu trình duyệt vẫn giữ bản cũ, dùng `Ctrl+F5` hoặc chạy:

```powershell
docker compose --env-file infra/local/.env -f infra/local/compose.yaml restart web
```

## 3. Chạy web trực tiếp bằng Node.js

Yêu cầu Node.js 20 trở lên. Từ `web/`:

```powershell
npm.cmd install
npm.cmd run dev
```

Khi không đặt `VITE_API_BASE_URL`, proxy mặc định chuyển `/api` tới `http://localhost:8000`, vì vậy backend phải đang chạy. File `.env.production` của bản build hiện trỏ tới API Gateway đã có. Muốn thử trên điện thoại cùng LAN, mở:

```text
http://<IP-LAN-của-máy-tính>:5173
```

Ví dụ trong mạng đã dùng khi triển khai: `http://172.20.10.11:5173`. Không dùng địa chỉ ví dụ nếu IP hiện tại đã thay đổi; kiểm tra bằng `ipconfig`.

## 4. Cách dùng dashboard

1. Chọn thiết bị trong danh sách. Danh sách chỉ có Pi đã đăng ký (`MQTT_DEVICES`);
   thiết bị đang gửi dữ liệu được xếp lên đầu, và lựa chọn được nhớ lại.
2. Kiểm tra trạng thái online và thời điểm server nhận dữ liệu cuối.
3. **Bước chân**: tổng hôm nay (theo `/steps/daily`), nguồn đếm (AI + phiên bản mô hình,
   hoặc thuật toán khi Pi chưa nạp mô hình), trạng thái đang đi bộ/nhịp bước, số đếm
   của phiên hiện tại. Biểu đồ 7 ngày ở bên dưới.
4. **Quãng đường/kcal**: nhập chiều cao, cân nặng thật (và có thể nhập chiều dài bước tự
   đo) ở mục **Hồ sơ người đeo**. Chưa có hồ sơ thì hiển thị `--`.
5. `--` nghĩa là chưa có phép đo/ước tính hợp lệ, không phải 0.
6. Dữ liệu làm mới khoảng 4 giây. Khi Pi ngừng gửi, nhịp tim trực tiếp hiện `--`, còn tổng hoạt động hôm nay được giữ với nhãn thiết bị offline. Khi API lỗi, giao diện báo mất kết nối và ghi rõ số liệu đang hiển thị là lần gần nhất.
7. Lỗi cảm biến chuyển động (MPU6050) hiện thành cảnh báo đỏ; khi đó bước chân không
   được đếm.
8. Mục **"Có AI và không AI"** (bấm "Ẩn so sánh" để ẩn; trình duyệt nhớ lựa chọn): số bước
   hôm nay có AI và không AI, đường cộng dồn của phiên đang chạy và cột 7 ngày, lấy trực
   tiếp từ Pi (Pi luôn gửi cả hai bộ đếm). Biểu đồ kiểm định trên dữ liệu có video nằm ở
   `docs/figures/` (xem `ml/README.md`), không hiển thị trên dashboard.

### Công tắc cảnh báo ON/OFF

Công tắc điều khiển LED đỏ và còi trên đúng Raspberry Pi đang chọn:

- **OFF → ON**: API gửi lệnh MQTT; giao diện hiển thị trạng thái đang chờ cho tới khi Pi xác nhận.
- **ON**: Pi đã báo trạng thái còi đang bật. Giao diện không gửi thêm lệnh bật trùng.
- **ON → OFF**: gửi lệnh tắt sớm.
- Pi tự tắt sau 10 giây mặc định nếu không có lệnh khác; thời lượng tối đa API chấp nhận là 60 giây.
- Công tắc bị vô hiệu hóa khi thiết bị offline, chưa xác định được trạng thái cảnh báo hoặc đang chờ phản hồi.

Trạng thái trên giao diện là trạng thái Pi xác nhận qua topic `alert-state`, không phải phỏng đoán từ lần bấm gần nhất. Nếu giao diện kẹt ở “đang chờ”, xem mục xử lý lỗi phía dưới.

## 5. Build APK debug

Yêu cầu:

- Node.js 20 trở lên;
- JDK 21;
- Android SDK, Android platform API 36 và build-tools 35;
- biến môi trường Android SDK được cấu hình nếu Gradle không tự tìm thấy.

Từ thư mục `web/`:

```powershell
npm.cmd install
npm.cmd run android:apk
```

Lệnh này build Vue, đồng bộ tài nguyên sang Capacitor và build APK tại:

```text
web/android/app/build/outputs/apk/debug/app-debug.apk
```

Bản để duyệt nằm ở `release/HealthWatch-android-debug.apk`, cùng thư mục với `release/HealthWatch-web.zip`. Sau khi sửa giao diện, build lại và chép APK mới vào `release/`. Đây là APK debug để thử nghiệm, chưa phải gói phát hành qua Play Store.

Chỉ đồng bộ mã web sang dự án Android mà chưa build APK:

```powershell
npm.cmd run android:sync
```

## 6. Cài và cấu hình app Android

Cài qua ADB khi đã bật USB debugging:

```powershell
adb install -r ..\release\HealthWatch-android-debug.apk
```

Điện thoại và máy chạy backend phải ở cùng mạng. Trong app, nhập API theo dạng:

```text
http://<IP-LAN-của-máy-tính>:8000
```

Sau đó nhấn **Lưu và kết nối**. Không nhập `localhost`, vì trên điện thoại địa chỉ đó trỏ về chính điện thoại. Windows Firewall phải cho phép TCP 8000 trên mạng Private.

APK hiện đóng gói địa chỉ API cloud đã cấu hình trong `.env.production`. Nếu muốn đổi nguồn dữ liệu, vào **Hồ sơ → Địa chỉ API**. Với API cloud hiện tại, mục lịch sử ngã/SOS chưa có dữ liệu vì endpoint `/events` vẫn trả danh sách rỗng.

Trong **Cảnh báo**, app Android có thể xin quyền thông báo và hiện thông báo native ưu tiên cao khi app đang mở, Pi online và API trả về trạng thái ngã. Cảnh báo khi app chạy nền hoặc đã đóng cần thêm dịch vụ push phía server (ví dụ FCM) và lưu sự kiện ngã trên cloud; bản local này chưa cung cấp hai phần đó.

## 7. Kiểm tra sau khi sửa giao diện

```powershell
Set-Location C:\Project\health_watch_system\web
npm.cmd run build
npm.cmd run android:apk
```

Kiểm tra thủ công cả web và app:

- danh sách thiết bị và số đo tải được;
- trạng thái offline/dữ liệu cũ hiển thị đúng;
- công tắc chuyển qua trạng thái chờ, ON rồi tự về OFF sau khi Pi xác nhận;
- bấm ON khi đã ON không tạo lệnh trùng;
- APK truy cập được API bằng IP LAN.

## 8. Xử lý lỗi

| Hiện tượng | Cách kiểm tra |
| --- | --- |
| Web báo không gọi được API | `Invoke-RestMethod http://localhost:8000/health`; xem log container `api` |
| Điện thoại không kết nối | Dùng IP LAN thay vì `localhost`; kiểm tra cùng Wi-Fi và firewall TCP 8000 |
| Không thấy giao diện mới | `Ctrl+F5`, restart container web; APK phải được build và cài lại |
| Công tắc bị khóa | Kiểm tra thiết bị online và trạng thái `alert-state` |
| Bước chân/quãng đường hiện `--` | Chưa có dữ liệu v2 hôm nay, hoặc chưa nhập hồ sơ người đeo (quãng đường/kcal) |
| Thẻ số đo bị mờ, ghi "Dữ liệu cũ" | Pi ngừng gửi; số hiển thị là lần đo cuối, không phải hiện tại |
| Công tắc chờ quá lâu | Xem log API, Mosquitto và `journalctl -u health-watch`; kiểm tra credential MQTT |
| Pi đã tắt nhưng web vẫn ON | Kiểm tra Pi có publish retained `alert-state` và API có kết nối MQTT hay không |

## 9. Giới hạn bảo mật

APK debug đang cho phép HTTP cleartext để thử trong LAN. Cấu hình local chưa có đăng nhập người dùng và CORS còn mở. Trước khi phát hành thật cần HTTPS, xác thực/phân quyền, giới hạn CORS, API domain cố định, APK/AAB release được ký và cất keystore ngoài Git.

## 10. Đóng gói web để deploy thủ công lên Amplify

Từ thư mục gốc dự án:

```powershell
Set-Location web
npm.cmd run build
Set-Location ..
python scripts/package_amplify.py
```

File tạo ra là `release/HealthWatch-web.zip`. Chỉ upload lên Amplify sau khi bạn duyệt bản local.
ZIP phải có `index.html` và thư mục `assets/` ngay ở gốc, với tên entry
`assets/index-....js` và `assets/index-....css` dùng dấu `/`.
Sau deploy, kiểm tra cả `/` và hai URL `/assets/...` trong `index.html` đều trả 200.
