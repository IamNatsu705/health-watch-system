# Kế hoạch chuyển Health Watch lên cloud

Thư mục này hiện **chưa có Terraform, Kubernetes, VM setup hoặc cloud
deployment chạy thật**. README là checklist thiết kế để tránh đưa cấu hình
local thiếu bảo mật lên Internet.

## 1. Kiến trúc mục tiêu

```text
Raspberry Pi ── MQTT TLS ──► Cloud MQTT broker ──► ingest ──► PostgreSQL
       ▲                            ▲                              │
       └──── commands/alert-state ──┘                              ▼
Web HTTPS / Android HTTPS ─────────────────────────────────────► API
```

Pi vẫn xử lý cảm biến/cảnh báo tại chỗ. Cloud chạy broker, ingest, database,
API và host web. APK gọi API bằng domain HTTPS, không dùng IP LAN.

## 2. Điều kiện bắt buộc trước khi triển khai

### MQTT

- TLS server certificate và kiểm tra hostname.
- Credential riêng cho từng Pi; không dùng tài khoản chung local.
- ACL theo topic. Pi chỉ publish telemetry/event/status/alert-state của chính
  nó và chỉ subscribe commands của chính nó.
- Giới hạn payload, connection rate, publish rate và session timeout.
- Theo dõi connect/disconnect, auth failure và retained message.

### API và người dùng

- HTTPS bắt buộc; không cho HTTP cleartext.
- Đăng nhập, access token ngắn hạn và refresh token an toàn.
- Phân quyền user ↔ device ở mọi endpoint, kể cả remote command.
- Rate limit command, audit ai bật/tắt còi và chống replay.
- CORS chỉ cho domain chính thức.
- Không tin `session_id` ẩn danh hiện tại như danh tính người dùng.

### PostgreSQL

- Không public port database ra Internet.
- Managed DB hoặc private network.
- Migration trước deploy, backup tự động, point-in-time recovery nếu cần.
- Kiểm tra phục hồi backup định kỳ; mã hóa ổ đĩa và secret rotation.
- Chính sách retention cho telemetry/event/user activity.

### Vận hành

- Healthcheck, log tập trung, metric, dashboard và alert.
- Theo dõi lag ingest, lỗi schema, Pi offline và command không ACK.
- Rolling/blue-green deploy và phương án rollback.
- Đồng bộ UTC/NTP ở Pi và server.
- Tách dev/staging/production và tách credential.

## 3. Secret cần đưa ra khỏi source

| Secret | Nơi lưu cloud đề xuất |
| --- | --- |
| PostgreSQL password/URL | Secret manager của cloud |
| MQTT credential thiết bị | Provisioning service/secret manager |
| TLS private key | Certificate/secret manager |
| JWT signing key | KMS/secret manager |
| Android signing key | CI secret + kho lưu ngoại tuyến |

Không commit `.env`, keystore, certificate private key hoặc database dump.

## 4. Thay đổi cấu hình khi chuyển môi trường

- Pi: `MQTT_HOST`, `MQTT_PORT`, credential và cấu hình TLS.
- API/ingest: `DATABASE_URL`, MQTT TLS URL/credential, auth config.
- Web/Android: API base URL HTTPS.
- Mosquitto local không dùng nguyên trạng cho production.

MQTT topic/schema v1 có thể giữ nguyên. Thay đổi không tương thích cần version
mới, không sửa âm thầm payload đang dùng.

## 5. Lộ trình đề xuất

1. Tạo staging cloud với dữ liệu giả.
2. Thêm TLS/ACL MQTT và credential riêng cho một Pi thử nghiệm.
3. Thêm bảng user/device assignment và auth API.
4. Chạy migration, backup/restore drill và kiểm tra đầu-cuối bằng Pi thật.
5. Build web production và APK/AAB release ký chính thức.
6. Thử mất mạng, reconnect, duplicate QoS 1, clock lệch và command timeout.
7. Chỉ sau đó mới đưa thiết bị thật lên production.

## 6. Tiêu chí hoàn thành

- Không service dữ liệu nào public ngoài HTTPS và MQTT TLS cần thiết.
- Người dùng chỉ đọc/điều khiển thiết bị được cấp quyền.
- Một Pi không thể publish/subscribe topic của Pi khác.
- Backup khôi phục được, migration rollback có kế hoạch.
- Command có audit, ACK/timeout rõ ràng và không bật lặp.
- Có cảnh báo khi Pi, ingest, API hoặc DB bất thường.

## 7. Bản AWS đang chạy: hồ sơ người đeo (quãng đường, kcal)

`lambda_function.py` lưu hồ sơ người đeo như bản local: một tin **retained** trên topic
`health/v1/devices/<id>/config` (contract `config.v1`). Pi đã subscribe topic này, nhận hồ sơ
mỗi lần kết nối và tự tính quãng đường/kcal. Không cần bảng DynamoDB mới. Khi chưa có hồ sơ,
`/steps/daily` trả `distance_m`/`calories_kcal` = `null` (web hiện `--`), không phải `0`.

Sau khi cập nhật code Lambda, người quản lý AWS cần:

1. **API Gateway**: thêm route `PUT` và `DELETE` `/api/v1/devices/{device_id}/profile` trỏ
   vào Lambda; CORS cho phép method `PUT`, `DELETE` và header `Content-Type`.
2. **IAM role của Lambda**: `iot:Publish`, `iot:RetainPublish`, `iot:GetRetainedMessage`
   trên `arn:aws:iot:<region>:<account>:topic/health/v1/devices/*/config`.
3. **IoT policy của Pi**: `iot:Subscribe` trên
   `topicfilter/health/v1/devices/<device_id>/config` và `iot:Receive` trên
   `topic/health/v1/devices/<device_id>/config`.

Kiểm tra: nhập chiều cao/cân nặng trên web → log Pi không còn `Bỏ cấu hình`/lỗi, màn hình
TFT hiện km/kcal thay cho `--` sau vài bước. Thiếu quyền ở bước 2 thì web báo lỗi rõ khi
lưu, còn dashboard vẫn chạy (đọc hồ sơ lỗi chỉ được ghi log CloudWatch).

Test (không gọi AWS thật): `python -m pytest infra/cloud/tests`.

### Tổng bước theo ngày

Pi lưu tổng bước/quãng đường/kcal trong `state/daily_steps.json` để hiện trên màn hình và
gửi cùng mỗi bản tin telemetry dưới trường `daily_totals`. Với ngày đã có trường này,
Lambda trả đúng số Pi đang hiển thị bằng một truy vấn DynamoDB cho ngày đó. `sessions=1`
trong nhánh này nghĩa là đã có dữ liệu, không phải số lần Pi khởi động chính xác.
Ngày cũ chưa có `daily_totals` dùng khóa `device_id` + `timestamp` để lấy mẫu cuối từng
phiên `boot_id`, rồi cộng các phiên; không tải toàn bộ telemetry. Nếu thiếu mốc trước
nửa đêm, API không cộng toàn bộ phiên vào ngày mới và trả `complete: false`.
Web/app lấy lại tổng ngày tối đa khoảng 15 giây một lần; telemetry/cảnh báo mới khoảng
2 giây một lần khi trang đang mở. MQTT mất kết nối thì `daily_totals` trên Pi vẫn được
lưu; web nhận tổng mới khi Pi kết nối và gửi lại.

Khi cập nhật thủ công, triển khai **Lambda trước, Pi sau**, rồi đưa ZIP web/APK mới
lên thiết bị. Sau khi Pi gửi bản tin đầu tiên có `daily_totals`, gọi
`/api/v1/devices/pi-watch-001/steps/daily?days=1` và kiểm tra `complete: true`.
Không xóa bảng hoặc trạng thái `state/daily_steps.json` trên Pi khi triển khai.

