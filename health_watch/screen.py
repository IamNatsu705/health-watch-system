"""Giao diện đồng hồ sức khỏe dạng thẻ trên TFT ST7789V3 240x280."""

from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from config import DISPLAY_HEIGHT, DISPLAY_ROTATION, DISPLAY_WIDTH, DISPLAY_Y_OFFSET, DISPLAY_STRIP_ROWS


BACKGROUND = (3, 10, 17)
CARD = (7, 19, 28)
WHITE = (235, 244, 248)
MUTED = (137, 162, 175)
CYAN = (35, 202, 237)
RED = (255, 76, 91)
GREEN = (82, 229, 78)


def _font(size: int, bold: bool = False):
    filename = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    candidates = (
        Path("/usr/share/fonts/truetype/dejavu") / filename,
        Path("C:/Windows/Fonts") / ("arialbd.ttf" if bold else "arial.ttf"),
    )
    for path in candidates:
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


FONT_SMALL = _font(10)
FONT_LABEL = _font(12, True)
FONT_TITLE = _font(16, True)
FONT_VALUE = _font(30, True)
FONT_STATUS = _font(15, True)


def _centered(draw, y: int, text: str, font, color) -> None:
    bounds = draw.textbbox((0, 0), text, font=font)
    width = bounds[2] - bounds[0]
    draw.text(((DISPLAY_WIDTH - width) // 2, y), text, font=font, fill=color)


def _pulse_trace(draw, pulse) -> None:
    x0, x1, y0, y1 = 153, 219, 75, 98
    draw.line((x0, 87, x1, 87), fill=(35, 66, 72), width=1)
    # Không có ngón tay: chỉ hiện đường nền, tránh phóng đại nhiễu IR thành sóng tim.
    if not pulse.finger_present:
        return
    # ~2 giây gần nhất, rút còn tối đa ~60 điểm để vẽ (tần số MAX30102 có thể 25–100 Hz).
    recent = list(pulse.ir_history)[-max(45, int(pulse.sample_rate * 2)):]
    values = recent[::max(1, len(recent) // 60)]
    if len(values) < 3:
        return
    low, high = min(values), max(values)
    spread = max(1, high - low)
    points = [
        (x0 + round(i * (x1 - x0) / (len(values) - 1)),
         y1 - round((value - low) * (y1 - y0) / spread))
        for i, value in enumerate(values)
    ]
    draw.line(points, fill=RED, width=2)


def render_dashboard(steps, pulse, alert_state: str, now=None, alert_detail: str | None = None):
    """Tạo ảnh bằng Pillow; chạy được cả trên PC để kiểm tra bố cục.

    ``alert_state``: "" | "fall" (chờ người đeo hủy) | "fall_alarm" (báo động liên tục) | "sos" |
    "remote". ``alert_detail`` thay dòng chữ nhỏ dưới tiêu đề (ví dụ đếm ngược thời gian hủy).
    """
    now = now or datetime.now()
    image = Image.new("RGB", (DISPLAY_WIDTH, DISPLAY_HEIGHT), BACKGROUND)
    draw = ImageDraw.Draw(image)

    draw.rounded_rectangle((2, 2, 237, 277), radius=18, outline=(36, 64, 78), width=2)
    draw.text((13, 9), now.strftime("%H:%M:%S"), font=FONT_LABEL, fill=WHITE)
    # Huy hiệu phản ánh tình trạng thật của cảm biến chuyển động, không luôn xanh.
    badge_color = GREEN if steps.imu_ok else RED
    badge_text = "LIVE" if steps.imu_ok else "IMU!"
    draw.rounded_rectangle((174, 8, 223, 27), radius=8, outline=badge_color, width=1)
    draw.ellipse((181, 14, 187, 20), fill=badge_color)
    draw.text((191, 12), badge_text, font=FONT_SMALL, fill=badge_color)

    draw.rounded_rectangle((9, 43, 230, 114), radius=10, fill=CARD, outline=CYAN, width=2)
    draw.ellipse((20, 66, 48, 94), outline=RED, width=2)
    draw.text((27, 67), "♥", font=FONT_TITLE, fill=RED)
    draw.text((57, 51), "NHỊP TIM", font=FONT_LABEL, fill=WHITE)
    state = getattr(pulse, "state", "result" if pulse.finger_present and pulse.bpm is not None
                    else "measuring" if pulse.finger_present else "no_contact")
    if state == "result":
        draw.text((55, 69), str(pulse.bpm), font=FONT_VALUE, fill=RED)
        draw.text((113, 89), "BPM~", font=FONT_SMALL, fill=MUTED)
        _pulse_trace(draw, pulse)
        draw.text((155, 99), "Đo liên tục", font=FONT_SMALL, fill=GREEN)
    else:
        title, detail = {
            "no_contact": ("Chưa tiếp xúc", "Đặt ngón tay lên cảm biến"),
            "measuring": ("Đang đo...", f"Giữ tay yên · {getattr(pulse, 'remaining_s', 0)} s"),
            "retry": ("Tín hiệu chưa rõ", f"Đo lại · {getattr(pulse, 'remaining_s', 0)} s"),
            "sensor_error": ("Lỗi MAX30102", "Đang chờ kết nối lại"),
        }[state]
        draw.text((55, 70), title, font=FONT_STATUS, fill=RED if state == "sensor_error" else CYAN)
        draw.text((55, 94), detail, font=FONT_SMALL, fill=MUTED)

    draw.rounded_rectangle((9, 130, 230, 201), radius=10, fill=CARD, outline=CYAN, width=2)
    draw.ellipse((22, 154, 31, 161), fill=CYAN)
    draw.ellipse((31, 160, 40, 167), fill=CYAN)
    draw.rounded_rectangle((21, 162, 29, 176), radius=3, fill=CYAN)
    draw.rounded_rectangle((31, 168, 39, 182), radius=3, fill=CYAN)
    draw.text((55, 137), getattr(steps, "title", "BƯỚC HÔM NAY"), font=FONT_LABEL, fill=WHITE)
    draw.text((176, 138), steps.source_label, font=FONT_SMALL, fill=MUTED)
    if steps.imu_ok:
        draw.text((55, 156), str(steps.steps), font=FONT_VALUE, fill=CYAN)
        draw.text((160, 164), "bước", font=FONT_SMALL, fill=MUTED)
    else:
        # Không hiển thị số như thể vẫn đang đếm khi cảm biến lỗi.
        draw.text((55, 160), "LỖI CẢM BIẾN", font=FONT_STATUS, fill=RED)
    draw.line((55, 186, 218, 186), fill=(34, 70, 82), width=1)
    distance = "--" if steps.distance_km is None else f"{steps.distance_km:.2f}"
    calories = "--" if steps.calories_kcal is None else f"{steps.calories_kcal:.0f}"
    draw.text((55, 188), f"{distance} km~", font=FONT_SMALL, fill=WHITE)
    draw.text((150, 188), f"{calories} kcal~", font=FONT_SMALL, fill=GREEN)

    accent = RED if alert_state else GREEN
    draw.rounded_rectangle((9, 223, 230, 266), radius=10, fill=CARD, outline=accent, width=2)
    draw.ellipse((20, 233, 44, 257), outline=accent, width=2)
    draw.ellipse((28, 242, 32, 246), fill=accent)
    draw.ellipse((35, 242, 39, 246), fill=accent)
    draw.arc((26, 243, 40, 253), 15 if alert_state else 0, 165 if alert_state else 180, fill=accent, width=2)
    title, default_detail = {
        "fall": ("PHÁT HIỆN NGÃ", "Nhấn nút nếu bạn ổn"),
        "fall_alarm": ("BÁO ĐỘNG NGÃ", "Nhấn nút để tắt còi"),
        "sos": ("SOS ĐANG BẬT", "LED đỏ + còi"),
        "remote": ("CẢNH BÁO TỪ XA", "LED đỏ + còi"),
    }.get(alert_state, ("BÌNH THƯỜNG", "Nhấn nút để thử SOS"))
    detail = alert_detail or default_detail
    draw.text((52, 229), title, font=FONT_STATUS, fill=accent)
    draw.text((53, 249), detail, font=FONT_SMALL, fill=MUTED)
    return image


class Screen:
    def __init__(self):
        import board
        import digitalio
        from adafruit_rgb_display import st7789

        spi = board.SPI()
        dc = digitalio.DigitalInOut(board.D25)
        reset = digitalio.DigitalInOut(board.D24)
        # CE0 do /dev/spidev0.0 điều khiển, tránh giữ GPIO8 lần hai.
        self._pending_image = None
        self._next_y = 0
        self.display = st7789.ST7789(
            spi, cs=None, dc=dc, rst=reset,
            width=DISPLAY_WIDTH, height=DISPLAY_HEIGHT,
            x_offset=0, y_offset=DISPLAY_Y_OFFSET,
            rotation=0, baudrate=8_000_000,
        )

    def _send(self, image) -> None:
        self.display.image(image.rotate(DISPLAY_ROTATION))

    def status(self, title: str, detail: str = "") -> None:
        image = Image.new("RGB", (DISPLAY_WIDTH, DISPLAY_HEIGHT), BACKGROUND)
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((9, 9, 230, 270), radius=12, outline=CYAN, width=2)
        _centered(draw, 98, title, FONT_TITLE, WHITE)
        _centered(draw, 131, detail, FONT_SMALL, MUTED)
        self._send(image)

    @property
    def pending(self):
        return self._pending_image is not None

    def queue_update(self, steps, pulse, alert_state: str, alert_detail: str | None = None):
        # Xoay ảnh đầy đủ trước khi cắt, giữ offset 20 và chiều xoay 180° như cũ.
        self._pending_image = render_dashboard(steps, pulse, alert_state,
                                               alert_detail=alert_detail).rotate(DISPLAY_ROTATION)
        self._next_y = 0

    def flush_next(self) -> bool:
        """Gửi một dải ảnh; vòng lặp chính sẽ quay lại đọc FIFO trước dải sau."""
        if self._pending_image is None:
            return False
        y = self._next_y
        end = min(y + DISPLAY_STRIP_ROWS, DISPLAY_HEIGHT)
        strip = self._pending_image.crop((0, y, DISPLAY_WIDTH, end))
        self.display.image(strip, x=0, y=y)
        self._next_y = end
        if end == DISPLAY_HEIGHT:
            self._pending_image = None
        return True

    def update(self, steps, pulse, alert_state: str, alert_detail: str | None = None) -> None:
        self._send(render_dashboard(steps, pulse, alert_state, alert_detail=alert_detail))
