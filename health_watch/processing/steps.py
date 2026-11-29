"""Đếm bước v2 trên luồng gia tốc đều 100 Hz lấy từ FIFO của MPU6050.

Hai bộ đếm chạy song song trên cùng tín hiệu cảm biến thật:

* ``steps_algorithm`` (``peak-bout-v2``): lọc độ lớn gia tốc 0,5–3 Hz, tìm đỉnh
  với ngưỡng thích nghi theo RMS, và chỉ cộng khi có ít nhất 6 đỉnh liên tiếp
  đều nhịp (loại cú vung tay, gõ, rung lẻ).
* ``steps_ai``: các đỉnh ứng viên (ngưỡng nhạy hơn) chỉ được cộng trong cửa sổ
  5 s mà mô hình AI ``WalkGate`` xác định là đang đi bộ. Có mặt khi nạp được
  mô hình; nếu không thì là ``None`` (không bịa số).

Tham số được chọn bằng dữ liệu thật OxWalk (cổ tay, 100 Hz, bước gán nhãn
bằng video). Quy trình và kết quả đánh giá nằm ở ``ml/README.md``.
"""

import math
from collections import deque

from processing.filters import butter_highpass, butter_lowpass
from processing.step_features import FEATURE_NAMES, window_features

# Vị trí hf_std (độ lệch chuẩn thành phần >5 Hz, g) trong vector đặc trưng của cửa sổ.
HF_STD_INDEX = FEATURE_NAMES.index("hf_std")


ALGORITHM_NAME = "peak-bout-v2"
SAMPLE_RATE_HZ = 100.0
WINDOW_S = 5.0
# Ngưỡng nhịp đi → chạy khi ước tính năng lượng: người lớn chuyển từ đi sang chạy ở khoảng 135–140
# bước/phút (đánh giá trên máy chạy bộ, 2023: PubMed 37336086). Lấy cận trên 140 để bước đi nhanh
# (~120–135 bước/phút) không bị tính gấp đôi năng lượng.
RUNNING_CADENCE_HZ = 140 / 60.0
# Nhịp = số bước / thời gian (trung bình), không phải khoảng của một bước hay trung vị: cảm biến đeo
# một tay nên khoảng bước trái/phải thường xen kẽ dài–ngắn; trung vị (hoặc khoảng lẻ) rơi vào giá trị
# ngắn và biến đi nhanh thành "chạy". Trên 39 người OxWalk (chỉ đi bộ, nhịp thật >= 140 ở 0,57% bước),
# tỉ lệ bước bị tính là chạy: thuật toán từng bước 9,5% → trung bình 4 khoảng (2 sải chân) 1,1%;
# AI trung vị cửa sổ 1,8% → trung bình cửa sổ 0,2%.
CADENCE_INTERVALS = 4

BANDPASS_LOW_HZ = 0.5
BANDPASS_HIGH_HZ = 3.0
HIGH_FREQ_HZ = 5.0
LOW_FREQ_HZ = 0.5
MIN_STEP_INTERVAL_S = 0.3

ALGORITHM_FLOOR_G = 0.08
ALGORITHM_RMS_FACTOR = 0.7
CANDIDATE_FLOOR_G = 0.05
CANDIDATE_RMS_FACTOR = 0.5

BOUT_REQUIRED_STEPS = 6
BOUT_MAX_GAP_S = 1.5
BOUT_MAX_CV = 0.2


class PeakPicker:
    """Tìm cực đại cục bộ vượt ngưỡng max(sàn, k·RMS 2 s), giữ đỉnh lớn hơn trong khoảng trơ."""

    def __init__(self, sample_rate_hz: float, floor_g: float, rms_factor: float,
                 min_interval_s: float, rms_window_s: float = 2.0):
        self.floor_g = floor_g
        self.rms_factor = rms_factor
        self.min_gap = max(1, int(round(min_interval_s * sample_rate_hz)))
        self.window = max(1, int(round(rms_window_s * sample_rate_hz)))
        self.reset()

    def reset(self) -> None:
        self._squares = deque()
        self._square_sum = 0.0
        self._y1 = None
        self._y2 = None
        self._threshold1 = 0.0
        self._pending = None

    def push(self, index: int, y: float) -> list[int]:
        square = y * y
        self._squares.append(square)
        self._square_sum += square
        if len(self._squares) > self.window:
            self._square_sum -= self._squares.popleft()
        rms = math.sqrt(max(self._square_sum, 0.0) / len(self._squares))
        threshold = max(self.floor_g, self.rms_factor * rms)

        emitted = []
        if (self._y2 is not None and self._y1 > self._y2 and self._y1 >= y
                and self._y1 > self._threshold1):
            candidate = (index - 1, self._y1)
            if self._pending is None:
                self._pending = candidate
            elif candidate[0] - self._pending[0] < self.min_gap:
                if candidate[1] > self._pending[1]:
                    self._pending = candidate
            else:
                emitted.append(self._pending[0])
                self._pending = candidate
        if self._pending is not None and index - self._pending[0] >= self.min_gap:
            emitted.append(self._pending[0])
            self._pending = None
        self._y2, self._y1, self._threshold1 = self._y1, y, threshold
        return emitted

    def flush(self) -> list[int]:
        if self._pending is None:
            return []
        index = self._pending[0]
        self._pending = None
        return [index]


class BoutCounter:
    """Chỉ xác nhận bước khi đã thấy chuỗi đỉnh đều nhịp; trả về (số bước, nhịp Hz)."""

    def __init__(self, required_steps: int = BOUT_REQUIRED_STEPS, max_gap_s: float = BOUT_MAX_GAP_S,
                 max_cv: float = BOUT_MAX_CV, min_interval_s: float = MIN_STEP_INTERVAL_S):
        self.required_steps = required_steps
        self.max_gap_s = max_gap_s
        self.max_cv = max_cv
        self.min_interval_s = min_interval_s
        self.reset()

    def reset(self) -> None:
        self._buffer = []
        self._in_bout = False
        self._last = None
        # Nhịp báo ra = trung bình các khoảng gần nhất (xem CADENCE_INTERVALS), không phải khoảng của
        # riêng một bước: khoảng từng bước dao động 10–20% nên bước đi nhanh lẻ tẻ bị tính là chạy.
        self._intervals = deque(maxlen=CADENCE_INTERVALS)

    def _cadence(self) -> float:
        span = sum(self._intervals)
        return len(self._intervals) / span if span > 0 else 0.0

    def add(self, t: float) -> list[tuple[int, float]]:
        committed = []
        if self._last is not None and t - self._last > self.max_gap_s:
            self._buffer = []
            self._in_bout = False
            self._intervals.clear()
        if self._in_bout:
            self._intervals.append(t - self._last)
            committed.append((1, self._cadence()))
        else:
            self._buffer.append(t)
            if len(self._buffer) >= self.required_steps:
                recent = self._buffer[-self.required_steps:]
                intervals = [b - a for a, b in zip(recent, recent[1:])]
                mean = sum(intervals) / len(intervals)
                std = math.sqrt(sum((v - mean) ** 2 for v in intervals) / len(intervals))
                if (min(intervals) >= self.min_interval_s and max(intervals) <= self.max_gap_s
                        and mean > 0 and std / mean <= self.max_cv):
                    self._intervals.clear()
                    self._intervals.extend(intervals)
                    committed.append((len(recent), self._cadence()))
                    self._in_bout = True
                    self._buffer = []
                else:
                    self._buffer = self._buffer[-(self.required_steps - 1):]
        self._last = t
        return committed


class _Window:
    __slots__ = ("start", "end", "m", "y", "hf", "lf")

    def __init__(self, start, end, m, y, hf, lf):
        self.start, self.end, self.m, self.y, self.hf, self.lf = start, end, m, y, hf, lf


class StepEngine:
    def __init__(self, sample_rate_hz: float = SAMPLE_RATE_HZ, gate=None, min_impact_g: float = 0.0):
        """``min_impact_g``: cửa sổ chỉ được AI tính là đi bộ khi còn có rung bước chân, tức
        ``hf_std >= min_impact_g``. Gót chân chạm đất truyền rung >5 Hz lên cổ tay; vung/khua tay
        tại chỗ thì không. Ngưỡng phụ thuộc thiết bị và cách đeo (hiệu chỉnh trong config.py);
        0 = tắt, dùng cho dữ liệu thiết bị khác như OxWalk."""
        if gate is not None and abs(gate.sample_rate_hz - sample_rate_hz) > 1e-6:
            raise ValueError("Mô hình được huấn luyện ở tần số lấy mẫu khác")
        if not (min_impact_g >= 0.0 and math.isfinite(min_impact_g)):
            raise ValueError("min_impact_g phải là số không âm")
        self.sample_rate_hz = sample_rate_hz
        self.gate = gate
        self.min_impact_g = float(min_impact_g)
        self.window_len = int(round((gate.window_s if gate else WINDOW_S) * sample_rate_hz))
        self._bandpass_high = butter_highpass(BANDPASS_LOW_HZ, sample_rate_hz)
        self._bandpass_low = butter_lowpass(BANDPASS_HIGH_HZ, sample_rate_hz)
        self._high_freq = butter_highpass(HIGH_FREQ_HZ, sample_rate_hz)
        self._low_freq = butter_lowpass(LOW_FREQ_HZ, sample_rate_hz)
        self._algorithm_picker = PeakPicker(
            sample_rate_hz, ALGORITHM_FLOOR_G, ALGORITHM_RMS_FACTOR, MIN_STEP_INTERVAL_S)
        self._candidate_picker = PeakPicker(
            sample_rate_hz, CANDIDATE_FLOOR_G, CANDIDATE_RMS_FACTOR, MIN_STEP_INTERVAL_S)
        self._bout = BoutCounter()
        self._delay = self._candidate_picker.min_gap + 2

        self.steps_algorithm = 0
        self.running_steps_algorithm = 0
        self.steps_ai = 0 if gate is not None else None
        self.running_steps_ai = 0 if gate is not None else None
        self.walking = None
        self.walking_probability = None
        self.cadence_hz = None
        self.windows_evaluated = 0
        self.windows_vetoed = 0  # AI nói đi bộ nhưng không có rung bước chân
        self.samples_processed = 0
        self.segments = 0
        self._start_segment()

    @property
    def model(self) -> dict | None:
        if self.gate is None:
            return None
        return {"name": self.gate.name, "version": self.gate.version}

    @property
    def primary_source(self) -> str:
        return "ai" if self.gate is not None else "algorithm"

    @property
    def primary_steps(self) -> int:
        return self.steps_ai if self.gate is not None else self.steps_algorithm

    @property
    def primary_running_steps(self) -> int:
        return self.running_steps_ai if self.gate is not None else self.running_steps_algorithm

    def _start_segment(self) -> None:
        self._started = False
        self._index = 0
        self._window_start = 0
        self._m, self._y, self._hf, self._lf = [], [], [], []
        self._closed = deque()
        self._candidates = deque()
        self._prev_features = None
        self._algorithm_picker.reset()
        self._candidate_picker.reset()
        self._bout.reset()
        self.segments += 1

    def reset_signal(self) -> None:
        """Gọi khi luồng mẫu bị đứt (tràn FIFO, khởi tạo lại cảm biến)."""
        if self._started:
            for index in self._algorithm_picker.flush():
                self._on_algorithm_peak(index)
            if self.gate is not None:
                self._candidates.extend(self._candidate_picker.flush())
                while self._closed:
                    self._evaluate(self._closed.popleft())
                self._count_trailing()
        self.walking = None
        self.walking_probability = None
        self.cadence_hz = None
        self._start_segment()

    def add_sample(self, ax: float, ay: float, az: float) -> None:
        m = math.sqrt(ax * ax + ay * ay + az * az)
        if not self._started:
            self._bandpass_high.reset(m)
            self._bandpass_low.reset(0.0)
            self._high_freq.reset(m)
            self._low_freq.reset(m)
            self._started = True
        y = self._bandpass_low.process(self._bandpass_high.process(m))
        index = self._index
        for peak in self._algorithm_picker.push(index, y):
            self._on_algorithm_peak(peak)

        if self.gate is not None:
            self._candidates.extend(self._candidate_picker.push(index, y))
            self._m.append(m)
            self._y.append(y)
            self._hf.append(self._high_freq.process(m))
            self._lf.append(self._low_freq.process(m))
        self._index += 1
        self.samples_processed += 1

        if self.gate is not None:
            if self._index - self._window_start >= self.window_len:
                self._closed.append(_Window(self._window_start, self._index,
                                            self._m, self._y, self._hf, self._lf))
                self._m, self._y, self._hf, self._lf = [], [], [], []
                self._window_start = self._index
            while self._closed and self._index >= self._closed[0].end + self._delay:
                self._evaluate(self._closed.popleft())

    def _add_steps(self, source: str, count: int, cadence_hz: float) -> None:
        running = count if cadence_hz >= RUNNING_CADENCE_HZ else 0
        if source == "ai":
            self.steps_ai += count
            self.running_steps_ai += running
        else:
            self.steps_algorithm += count
            self.running_steps_algorithm += running

    def _on_algorithm_peak(self, index: int) -> None:
        for count, cadence in self._bout.add(index / self.sample_rate_hz):
            self._add_steps("algorithm", count, cadence)

    def window_input(self, window: _Window, candidates: list[int]) -> list[float]:
        features = window_features(window.m, window.y, window.hf, window.lf,
                                   candidates, self.sample_rate_hz)
        previous = self._prev_features if self._prev_features is not None else features
        self._prev_features = features
        return features + previous

    def _evaluate(self, window: _Window) -> None:
        candidates = []
        while self._candidates and self._candidates[0] < window.end:
            index = self._candidates.popleft()
            if index >= window.start:
                candidates.append(index - window.start)
        x = self.window_input(window, candidates)
        probability = self.gate.predict_proba(x)
        walking = probability >= self.gate.threshold
        if walking and x[HF_STD_INDEX] < self.min_impact_g:
            walking = False
            self.windows_vetoed += 1
        cadence = None
        if len(candidates) >= 2 and candidates[-1] > candidates[0]:
            # Số bước / thời gian trong cửa sổ (xem CADENCE_INTERVALS về lý do không dùng trung vị).
            cadence = (len(candidates) - 1) * self.sample_rate_hz / (candidates[-1] - candidates[0])
        if walking:
            self._add_steps("ai", len(candidates), cadence or 0.0)
        self.walking = walking
        self.walking_probability = probability
        self.cadence_hz = cadence if walking else None
        self.windows_evaluated += 1
        self.on_window(window, candidates, x, probability)

    def _count_trailing(self) -> None:
        """Đoạn cuối chưa đủ một cửa sổ khi luồng mẫu dừng (tắt máy, đứt mẫu, hết phiên ghi).

        Không có đủ dữ liệu để AI phân loại, nên chỉ tính tiếp khi cửa sổ đầy đủ ngay trước là đi bộ
        và đoạn cuối vẫn có rung bước chân; nếu không thì bỏ như trước. Bỏ hẳn đoạn này làm AI thiếu
        ~4% trên một phiên đi bộ 2 phút dù đang dùng liên tục thì không mất bước nào.
        """
        candidates = [i for i in self._candidates if i >= self._window_start]
        self._candidates.clear()
        if not self.walking or len(candidates) < 2 or len(self._hf) < 2:
            return
        mean = sum(self._hf) / len(self._hf)
        hf_std = math.sqrt(sum((v - mean) ** 2 for v in self._hf) / len(self._hf))
        if hf_std < self.min_impact_g:
            return
        cadence = (len(candidates) - 1) * self.sample_rate_hz / (candidates[-1] - candidates[0])
        self._add_steps("ai", len(candidates), cadence)

    def on_window(self, window, candidates, x, probability) -> None:
        """Điểm móc cho công cụ huấn luyện/đánh giá (``ml/``); trên Pi không làm gì."""
