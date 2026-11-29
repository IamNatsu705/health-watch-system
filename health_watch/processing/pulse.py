"""Ước tính BPM từ IR cho nguyên mẫu nghiên cứu, không dùng để chẩn đoán.

Beat detection độc lập với nhận diện tiếp xúc và phiên đo một lần.
"""
from collections import deque
from math import ceil
from statistics import median, pstdev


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
    """Giữ các quy tắc phát hiện đỉnh, IBI và làm tròn của PulseMonitor gốc."""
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
    bpm = round(60 / median(intervals[-5:]))
    return bpm if 40 <= bpm <= 180 else None


class PulseMonitor:
    def __init__(self, sample_rate: int = 100, *, contact_threshold: int = 100_000,
                 measurement_s: float = 18.0):
        if sample_rate <= 0 or measurement_s < 5 or not 0 <= contact_threshold <= 262143:
            raise ValueError("Cấu hình PulseMonitor không hợp lệ")
        self.sample_rate = sample_rate
        self.contact_threshold = contact_threshold
        self.measurement_s = measurement_s
        self.required_samples = ceil(sample_rate * measurement_s)
        self.ir_history = deque(maxlen=self.required_samples)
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
        self.bpm = None
        self.ir_history.clear()
        self._last_analysis = float('-inf')
        self._attempted = False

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
        # Sau kết quả đầu tiên, giữ nguyên BPM và đoạn sóng của phép đo đã hoàn tất.
        if self.bpm is None:
            self.ir_history.append(ir)

    def analyze(self, now: float) -> None:
        if not self.finger_present or self.bpm is not None or len(self.ir_history) < self.required_samples:
            return
        if now - self._last_analysis < 1.0:
            return
        self._last_analysis = now
        self._attempted = True
        self.bpm = estimate_bpm(list(self.ir_history), self.sample_rate)
        if self.bpm is None:
            # Không trộn phần tín hiệu chưa rõ với lần đo kế tiếp.
            self.ir_history.clear()
