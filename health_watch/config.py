"""Cấu hình phần cứng và MQTT cho Raspberry Pi 4 của nhóm."""

import os
import re
import socket
import sys
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent / ".env"
_ENV_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def parse_env_line(line: str) -> tuple[str, str] | None:
    """Một dòng ``KEY=value`` của .env, đọc giống ``source`` của bash với file đơn giản.

    Bỏ dòng trống, dòng ``#``, tiền tố ``export``; bỏ cặp nháy bao ngoài; với giá trị không
    nháy, ``#`` đứng sau khoảng trắng là chú thích. Không mở rộng ``$VAR``. Trả ``None`` nếu
    dòng không có biến, ``ValueError`` nếu dòng sai cú pháp.
    """
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    if line.startswith("export "):
        line = line[len("export "):].lstrip()
    key, sep, value = line.partition("=")
    if not sep or not _ENV_KEY.fullmatch(key):
        raise ValueError("cần dạng KEY=value, không có khoảng trắng quanh dấu =")
    value = value.strip()
    if value[:1] in ("'", '"'):
        end = value.find(value[0], 1)
        if end < 0:
            raise ValueError("thiếu dấu nháy đóng")
        return key, value[1:end]
    return key, re.split(r"\s#", value, maxsplit=1)[0].rstrip()


def load_env_file(path: Path = ENV_FILE, environ=os.environ) -> list[str]:
    """Nạp .env vào ``environ`` nếu file có; trả danh sách biến đã nạp.

    Biến đã có trong môi trường được giữ nguyên, nên giá trị từ ``run.sh``, systemd
    ``EnvironmentFile`` hay ``KEY=... python ...`` luôn thắng. Nhờ vậy chạy thẳng
    ``python main.py`` cũng dùng đúng cấu hình MQTT/AWS như ``./run.sh``.
    """
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return []
    loaded = []
    for number, line in enumerate(text.splitlines(), start=1):
        try:
            entry = parse_env_line(line)
        except ValueError as error:
            # Không in nội dung dòng: có thể chứa mật khẩu.
            print(f"Bỏ qua dòng {number} của {path}: {error}", file=sys.stderr)
            continue
        if entry is not None and entry[0] not in environ:
            environ[entry[0]] = entry[1]
            loaded.append(entry[0])
    return loaded


ENV_FILE_LOADED = load_env_file()

I2C_BUS = 1
MPU6050_ADDRESS = 0x68
MAX30102_ADDRESS = 0x57

DISPLAY_WIDTH = 240
DISPLAY_HEIGHT = 280
DISPLAY_Y_OFFSET = 20
DISPLAY_DC_GPIO = 25
DISPLAY_RESET_GPIO = 24
DISPLAY_ROTATION = 180  # Màn hình đang lắp ngược chiều nhìn.

GREEN_LED_GPIO = 22
RED_LED_GPIO = 27
BUZZER_GPIO = 5  # MH-FMD kích mức thấp; pull-up giữ còi tắt khi boot.
SOS_BUTTON_GPIO = 23  # Nút nối GPIO23 với GND, dùng pull-up nội bộ.

# Sau khi phát hiện ngã: LED đỏ + còi bíp, người đeo có FALL_CANCEL_WINDOW_S giây để bấm nút
# báo ổn. Hết giờ mà người đeo nằm yên (không cử động trong FALL_IMMOBILE_S giây gần nhất)
# thì còi kêu liên tục và gửi sự kiện fall_alarm. Xem fall_alarm.py.
FALL_CANCEL_WINDOW_S = 30.0
FALL_IMMOBILE_S = 10.0

# Rung bước chân tối thiểu (hf_std, g) để AI tính một cửa sổ 5 s là đi bộ; xem StepEngine.
# Hiệu chỉnh cho MẠCH NÀY (MPU6050 trên breadboard buộc cẳng tay trái), dữ liệu nhóm 29/11/2026:
# hf_std khi đi bộ (phân vị 10): S01 0,079, S02 0,071; khi đứng vung tay (phân vị 90): <= 0,031.
# Chọn ngưỡng trên một người, thử trên người kia: bước khống khi vung/khua tay 566 -> 108,
# không mất bước đi nào. Lấy 0,05 (ngưỡng thấp hơn của hai người) để ưu tiên không bỏ sót bước
# đi thật. Đổi cảm biến/cách đeo thì phải đo lại; 0 = tắt.
STEP_MIN_IMPACT_G = 0.05

# Chiều cao/cân nặng không đặt cứng ở đây: người dùng nhập trên web/app, backend
# gửi qua topic MQTT `config`, Pi lưu ở state/profile.json. Chưa có hồ sơ thì
# quãng đường/kcal hiển thị "--" thay vì dùng số mẫu.

# H03: 400 Hz, trung bình 4 → 100 cặp RED/IR/s; FIFO 32 mẫu = 0,32 s.
MAX30102_SAMPLE_RATE = 400
MAX30102_SAMPLE_AVERAGING = 4
MAX30102_SAMPLES_PER_SECOND = MAX30102_SAMPLE_RATE // MAX30102_SAMPLE_AVERAGING
PULSE_CONTACT_THRESHOLD = 100_000  # IR counts, không phải ADC range (nA)
PULSE_MEASUREMENT_S = 10.0  # kết quả đầu tiên sau 10 s đặt tay, rồi cập nhật mỗi giây

# TFT gửi từng dải 40 dòng để vòng lặp đọc FIFO giữa các dải, không tăng SPI clock.
DISPLAY_STRIP_ROWS = 40
SAMPLE_INTERVAL_S = 0.04
SCREEN_INTERVAL_S = 1.0
I2C_READ_ATTEMPTS = 3

# MQTT lấy từ biến môi trường (đã nạp .env ở trên) để không ghi mật khẩu vào mã nguồn.
# Mặc định tắt để chương trình phần cứng cũ vẫn chạy an toàn trước khi cấu hình broker.
MQTT_ENABLED = os.environ.get("MQTT_ENABLED", "0").strip().lower() in {"1", "true", "yes", "on"}
MQTT_HOST = os.environ.get("MQTT_HOST", "").strip()
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_DEVICE_ID = os.environ.get("MQTT_DEVICE_ID", socket.gethostname()).strip()
# Broker cấp tài khoản riêng cho từng thiết bị, tên đăng nhập = device_id (ACL %u).
MQTT_USERNAME = os.environ.get("MQTT_USERNAME", MQTT_DEVICE_ID).strip()
MQTT_PASSWORD = os.environ.get("MQTT_PASSWORD", "")
MQTT_TLS_ENABLED = os.environ.get("MQTT_TLS_ENABLED", "0").strip().lower() in {
    "1", "true", "yes", "on",
}
MQTT_CA_CERT = os.environ.get("MQTT_CA_CERT", "").strip()
MQTT_CLIENT_CERT = os.environ.get("MQTT_CLIENT_CERT", "").strip()
MQTT_CLIENT_KEY = os.environ.get("MQTT_CLIENT_KEY", "").strip()
MQTT_PUBLISH_INTERVAL_S = float(os.environ.get("MQTT_PUBLISH_INTERVAL_S", "1.0"))
MQTT_KEEPALIVE_S = int(os.environ.get("MQTT_KEEPALIVE_S", "30"))
MQTT_OUTBOX_SIZE = int(os.environ.get("MQTT_OUTBOX_SIZE", "200"))
MQTT_LOG_ENABLED = os.environ.get("MQTT_LOG_ENABLED", "1").strip().lower() in {
    "1", "true", "yes", "on",
}
MQTT_LOG_DEDUP_S = float(os.environ.get("MQTT_LOG_DEDUP_S", "60"))
MQTT_LOG_BUFFER_SIZE = int(os.environ.get("MQTT_LOG_BUFFER_SIZE", "20"))

# Ghi PPG thô (RED/IR) của MAX30102 ra logs/ppg_*.csv trong khi hệ thống chạy (nghiên cứu
# nhịp tim, ví dụ đối chiếu nhiễu PPG với lúc đang đi bộ). Mặc định tắt vì file lớn
# (~100 dòng/giây). Thu riêng PPG khi dừng service: dùng record_ppg.py.
PPG_CSV_LOG = os.environ.get("PPG_CSV_LOG", "0").strip().lower() in {"1", "true", "yes", "on"}
