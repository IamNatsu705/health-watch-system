# Cập nhật PulseMonitor – H03 / one-shot

Cơ sở: ZIP người dùng gửi `health-watch-system-main_1.zip`, commit ghi trong ZIP `ad700d198934e4ba596a55b0d54d48206f621646`.

## Thay đổi

- `health_watch/config.py`: H03 400 Hz / Avg 4 / FIFO 100 Hz; ngưỡng **IR counts** 100000 (ADC range vật lý vẫn 4096 nA), 18 s, TFT 40 dòng/dải.
- `health_watch/sensors/max30102.py`: cùng cấu hình mặc định H03, giữ LED 0x24, ADC 18-bit, pulse width 411 µs, cơ chế FIFO và rollover off.
- `health_watch/processing/pulse.py`: prefix sum, contact rolling sum 1 s O(1)/mẫu. Chỉ thu vào lịch sử sau xác nhận tiếp xúc; 1800 mẫu mới, bao gồm mẫu xác nhận tiếp xúc. Dùng toàn bộ 18 s cho phát hiện đỉnh, giữ công thức gốc (ngưỡng 80/0.45σ, gap floor 0.35 s, IBI 0.35–1.5 s, >=3 IBI, median 5 IBI hợp lệ cuối, BPM nguyên 40–180). Đây là thay đổi cửa sổ so với 8 s gốc, không khẳng định đã được kiểm chứng PTT với cửa sổ 18 s. Không áp trần 80 BPM. Thời gian hiển thị có thể khoảng 18–19 s từ lúc đặt tay ổn định, cộng thời gian polling/vẽ màn hình. Thời gian đếm theo số mẫu nhận thực tế ở tần số danh định, không dựa chỉ vào đồng hồ. Không đo lại khi đã có kết quả; giữ đồ thị cuối của lần đo. Nếu thất bại thu lại đủ 18 s, không nối dữ liệu cũ vào lần mới. Mất tiếp xúc theo mean IR 1 s; có thể chậm tới khoảng 1 s, không nhận diện được mọi nhấc tay cực ngắn hoặc tín hiệu xấu. Ngưỡng không phải SQI.
- `health_watch/pulse_sensor.py`: xóa cả trạng thái phép đo khi FIFO đầy/tràn, I2C lỗi hoặc không có mẫu mới 0,5 s; tự thử kết nối lại sau 5 s như trước. Không sửa format log. Watchdog thiếu mẫu được ghi vào log ứng dụng, không thêm trạng thái vào CSV.
- `health_watch/screen.py`, `main.py`: màn hình báo chưa tiếp xúc / đo + đếm ngược / hoàn thành / đo lại / lỗi; gửi ảnh đã xoay 180° theo 7 dải qua `display.image(strip, x=0, y=y)` (API Adafruit RGB Display). Vòng lặp chính vẫn poll IMU/PPG, đọc PPG thêm sau mỗi dải; không thêm luồng hay dùng đồng thời bus I2C. `tft_slice_ms_max` là thời gian render + gửi dải nếu có render, hoặc thời gian gửi dải, không phải thời gian toàn ảnh. Frame hoàn tất sau nhiều vòng, có thể xé ảnh ngắn. Không bảo đảm chống tràn FIFO trên phần cứng.
- `health_watch/record_ppg.py`: dùng cùng thông số PulseMonitor khi bật phân tích, mặc định phân tích vẫn tắt.
- MQTT contract/backend/web, step/fall/SOS, CSV schema không thay đổi. MQTT vẫn gửi định kỳ `heart_rate_bpm` (null trước khi đo xong; giữ cùng kết quả tới lúc mất tiếp xúc/lỗi). Không có timestamp riêng của phép đo trong schema cũ; web chưa sửa để phân biệt kết quả giữ nguyên với BPM live. Không sử dụng như giám sát y tế hay thiết bị báo động đáng tin cậy.

## Kiểm thử

`pulse_update_reports/test_available.txt`: 89 kiểm thử Python chạy qua, 0 lỗi. Toàn bộ discovery còn 1 lỗi import test_mqtt_publisher vì môi trường thiếu paho-mqtt; xem test_report.txt. Không chạy phần cứng, backend/web hoặc benchmark PTT mới. `benchmark.csv`: median 21 lượt trên tín hiệu giả lập 75 BPM, so detector gốc với prefix sum trên cùng N, fs=100. Không bao gồm I2C, TFT, nhận diện tiếp xúc; không đại diện runtime Pi. `tft_preview.png` là ảnh Pillow với số liệu giả lập.

## Cài trên Pi

Dừng service, sao lưu các file trước khi thay, chép các file tương ứng theo cấu trúc thư mục trong ZIP patch. Không ghi đè `.env`, `state/`, `logs/`, certs. Không đổi cấu hình MQTT.

```sh
cd /home/pi/projects/health_watch
sudo systemctl stop health-watch
# Sao lưu (nếu chạy lại lệnh, chọn tên thư mục sao lưu mới)
backup="$HOME/health-watch-pulse-backup-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$backup"
cp --parents config.py main.py processing/pulse.py sensors/max30102.py pulse_sensor.py screen.py record_ppg.py README.md tests/test_pulse_sensor.py tests/test_screen.py "$backup"
# Dùng WinSCP để chép các file patch bên trong health_watch/ vào thư mục trên.
.venv/bin/python -m unittest discover -s tests -v
sudo systemctl start health-watch
sudo journalctl -u health-watch -f
```

Kiểm tra lúc chưa tiếp xúc, đặt tay yên 18–19 s, giữ tay (BPM cố định), nhấc tay rồi đặt lại. Bật `PPG_CSV_LOG=1` nếu cần kiểm tra FIFO trong hệ thống đầy đủ. Theo dõi `ppg_reinit`, `tft_slice_ms_max`, trạng thái FIFO và khoảng cách đọc; nếu mất mẫu không có kết quả hợp lệ, cần tiếp tục đo tải trên Pi. Không dùng kết quả để chẩn đoán hoặc làm quyết định điều trị.
