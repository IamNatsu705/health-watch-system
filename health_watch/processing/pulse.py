"""Ước tính BPM từ IR cho nguyên mẫu nghiên cứu, không dùng để chẩn đoán.

Beat detection độc lập với nhận diện tiếp xúc. Kết quả đầu tiên sau ``measurement_s`` giây
đặt tay; sau đó cập nhật mỗi giây từ ``measurement_s`` giây gần nhất cho đến khi nhấc tay.

Đối chiếu trên 14 đoạn PPG thật thu bằng Pi (ngồi yên, 45–330 s mỗi đoạn), so với nhịp của cả
đoạn: chỉ lấy 5 nhịp cuối thì 28% số lần cập nhật lệch >10 BPM và 21% lần nhảy >10 BPM sau
1 giây; lấy mọi nhịp trong cửa sổ và trung vị ``SMOOTHING_UPDATES`` lần gần nhất còn 17% và 3%.
"""
from collections import deque
from math import ceil
from statistics import median, pstdev

# Số lần cập nhật (mỗi lần 1 s) lấy trung vị để hiển thị: một nhịp đếm đôi không làm số nhảy.
SMOOTHING_UPDATES = 5


def remove_baseline(values, half_window):
    """Trung bình trượt tâm, giữ biên như bản gốc; O(N) thời gian/bộ nhớ."""
    prefix = [0]
    for value in values:
        prefix.append(prefix[-1] + value)
    n = len(values)
    centered = []
    for i, value in enumerate(values):
        left = max(0, i - half_window)
        right = min(n, i + half_window + 1)
        centered.append(value - (prefix[right] - prefix[left]) / (right - left))
    return centered


def estimate_bpm(values, sample_rate):
    """Quy tắc đỉnh và IBI của PulseMonitor gốc; BPM từ trung vị mọi IBI hợp lệ trong cửa sổ."""
    if len(values) < sample_rate * 5:
        return None
    centered = remove_baseline(values, max(2, sample_rate // 4))
    threshold = max(80.0, pstdev(centered) * 0.45)
    peaks = []
    min_gap = int(0.35 * sample_rate)
    for i in range(1, len(centered) - 1):
        if centered[i] > threshold and centered[i] > centered[i - 1] and centered[i] >= centered[i + 1]:
            if not peaks or i - peaks[-1] >= min_gap:
                peaks.append(i)
            elif centered[i] > centered[peaks[-1]]:
                peaks[-1] = i
    intervals = [(b - a) / sample_rate for a, b in zip(peaks, peaks[1:])
                 if 0.35 <= (b - a) / sample_rate <= 1.5]
    if len(intervals) < 3:
        return None
    bpm = round(60 / median(intervals))
    return bpm if 40 <= bpm <= 180 else None


class PulseMonitor:
    def __init__(self, sample_rate: int = 100, *, contact_threshold: int = 100_000,
                 measurement_s: float = 10.0):
        if sample_rate <= 0 or measurement_s < 5 or not 0 <= contact_threshold <= 262143:
            raise ValueError("Cấu hình PulseMonitor không hợp lệ")
        self.sample_rate = sample_rate
        self.contact_threshold = contact_threshold
        self.measurement_s = measurement_s
        self.required_samples = ceil(sample_rate * measurement_s)
        self.ir_history = deque(maxlen=self.required_samples)
        self._recent_bpm = deque(maxlen=SMOOTHING_UPDATES)
        self._contact = deque(maxlen=sample_rate)
        self.reset()

    def reset(self, *, sensor_error=False):
        """Hủy toàn bộ phiên và kết quả sau khi mất dữ liệu/lỗi cảm biến."""
        self.red = self.ir = 0
        self._contact.clear()
        self._contact_sum = 0
        self.sensor_error = sensor_error
        self._clear_measurement()

    def _clear_measurement(self):
        self.finger_present = False
        self._restart_window()
        self._attempted = False

    def _restart_window(self):
        """Bỏ BPM và cửa sổ hiện tại; phép đo kế tiếp cần đủ ``measurement_s`` giây mẫu mới."""
        self.bpm = None
        self.ir_history.clear()
        self._recent_bpm.clear()
        self._new_samples = 0
        self._failed_updates = 0

    @property
    def state(self):
        if self.sensor_error:
            return 'sensor_error'
        if not self.finger_present:
            return 'no_contact'
        if self.bpm is not None:
            return 'result'
        return 'retry' if self._attempted else 'measuring'

    @property
    def remaining_s(self):
        return max(0, ceil((self.required_samples - len(self.ir_history)) / self.sample_rate))

    def add(self, red: int, ir: int) -> None:
        self.red, self.ir = red, ir
        self.sensor_error = False
        # Tổng trượt 1 s: mỗi mẫu O(1), không trộn lịch sử của hai phiên đo.
        if len(self._contact) == self.sample_rate:
            self._contact_sum -= self._contact[0]
        self._contact.append(ir)
        self._contact_sum += ir
        present = (len(self._contact) == self.sample_rate and
                   self._contact_sum >= self.contact_threshold * self.sample_rate)
        if not present:
            if self.finger_present:
                self._clear_measurement()
                self._contact.clear()
                self._contact_sum = 0
            return
        self.finger_present = True
        # Cửa sổ trượt: luôn giữ measurement_s giây IR gần nhất (cũng là đoạn sóng trên màn hình).
        self.ir_history.append(ir)
        self._new_samples += 1

    def analyze(self, now: float | None = None) -> None:
        """Tính lại BPM khi có thêm 1 giây mẫu mới. ``now`` không dùng: nhịp tính theo số mẫu,
        nên đồng hồ hệ thống nhảy hay vòng lặp chậm không thay được mẫu thật."""
        if not self.finger_present or len(self.ir_history) < self.required_samples:
            return
        if self.bpm is not None and self._new_samples < self.sample_rate:
            return
        self._new_samples = 0
        self._attempted = True
        bpm = estimate_bpm(list(self.ir_history), self.sample_rate)
        if bpm is not None:
            self._failed_updates = 0
            self._recent_bpm.append(bpm)
            self.bpm = round(median(self._recent_bpm))
            return
        if self.bpm is None:
            # Lần đo đầu chưa ra: thu lại cửa sổ mới, không trộn phần tín hiệu chưa rõ.
            self._restart_window()
            return
        # Đang hiển thị: giữ số cũ qua vài giây nhiễu ngắn; nhiễu cả một cửa sổ thì bỏ số, đo lại.
        self._failed_updates += 1
        if self._failed_updates * self.sample_rate >= self.required_samples:
            self._restart_window()
