"""Kiểm tra tương đương phép tính và vòng đời phép đo (không cần phần cứng)."""
import math
import random
import sys
import unittest
from pathlib import Path
from statistics import mean, median, pstdev
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from processing.pulse import PulseMonitor, remove_baseline, estimate_bpm
from config import (MAX30102_SAMPLE_RATE, MAX30102_SAMPLE_AVERAGING,
                    MAX30102_SAMPLES_PER_SECOND, PULSE_CONTACT_THRESHOLD, PULSE_MEASUREMENT_S)


def original_bpm(values, fs):
    h = max(2, fs // 4)
    y = [v - mean(values[max(0, i-h):min(len(values), i+h+1)]) for i,v in enumerate(values)]
    threshold = max(80., pstdev(y)*.45)
    peaks = []
    for i in range(1,len(y)-1):
        if y[i] > threshold and y[i] > y[i-1] and y[i] >= y[i+1]:
            if not peaks or i-peaks[-1] >= int(.35*fs): peaks.append(i)
            elif y[i] > y[peaks[-1]]: peaks[-1] = i
    intervals = [(b-a)/fs for a,b in zip(peaks,peaks[1:]) if .35 <= (b-a)/fs <= 1.5]
    if len(intervals)<3: return None
    bpm=round(60/median(intervals))  # mọi IBI trong cửa sổ (bản gốc: 5 IBI cuối), xem processing/pulse.py
    return bpm if 40<=bpm<=180 else None


class PulseTests(unittest.TestCase):
    def setUp(self):
        self.p = PulseMonitor(100)
        self.n = 0

    def feed(self, count, bpm=75, dc=130000, amp=1200):
        for _ in range(count):
            ir = round(dc + amp*math.sin(2*math.pi*bpm*self.n/6000))
            self.p.add(ir,ir)
            self.p.analyze(self.n/100)
            self.n += 1

    def test_config(self):
        self.assertEqual((MAX30102_SAMPLE_RATE, MAX30102_SAMPLE_AVERAGING, MAX30102_SAMPLES_PER_SECOND,
                          PULSE_CONTACT_THRESHOLD, PULSE_MEASUREMENT_S), (400,4,100,100000,10.))

    def test_prefix_identical_to_original(self):
        rng = random.Random(42)
        for fs in (25,50,100,200):
            x = [rng.randrange(100000,150000) for _ in range(fs*8)]
            h=max(2,fs//4)
            self.assertEqual(remove_baseline(x,h), [v-mean(x[max(0,i-h):min(len(x),i+h+1)]) for i,v in enumerate(x)])
            for bpm in (60,75,100):
                v=[round(130000+1200*math.sin(2*math.pi*bpm*i/(60*fs))+rng.randrange(-30,31)) for i in range(fs*8)]
                self.assertEqual(estimate_bpm(v,fs),original_bpm(v,fs))
                self.assertLessEqual(abs(estimate_bpm(v,fs)-bpm),2)

    def test_no_contact(self):
        self.feed(3000,dc=900,amp=20)
        self.assertEqual(self.p.state,'no_contact')
        self.assertIsNone(self.p.bpm)
        self.assertEqual(len(self.p.ir_history),0)

    def test_first_result_after_window(self):
        self.feed(99)
        self.assertEqual(self.p.state,'no_contact')
        self.feed(1)
        self.assertEqual(self.p.state,'measuring')
        self.assertEqual(self.p.remaining_s,10)
        self.feed(998)
        self.assertIsNone(self.p.bpm)
        self.assertEqual(self.p.remaining_s,1)
        self.feed(1)
        self.assertEqual(self.p.state,'result')
        self.assertEqual(self.p.bpm,75)

    def test_live_updates_once_per_second_of_new_samples(self):
        self.feed(1099)
        self.assertEqual(self.p.bpm,75)
        with patch('processing.pulse.estimate_bpm',return_value=90) as estimate:
            self.feed(99)
            estimate.assert_not_called()  # chưa đủ 1 s mẫu mới
            self.feed(1)
            estimate.assert_called_once()

    def test_follows_heart_rate_change_without_lifting_finger(self):
        self.feed(1099)
        self.assertEqual(self.p.bpm,75)
        self.feed(2500,bpm=100)
        self.assertEqual(self.p.state,'result')
        self.assertEqual(self.p.bpm,100)

    def test_one_outlier_update_does_not_move_display(self):
        self.feed(1099)
        for _ in range(4):
            self.feed(100)
        self.assertEqual(self.p.bpm,75)
        with patch('processing.pulse.estimate_bpm',return_value=150):
            self.feed(100)
        self.assertEqual(self.p.bpm,75)  # trung vị 5 lần cập nhật gần nhất

    def test_short_noise_keeps_reading_long_noise_restarts(self):
        self.feed(1099)
        with patch('processing.pulse.estimate_bpm',return_value=None):
            self.feed(300)
            self.assertEqual(self.p.bpm,75)  # 3 s nhiễu: giữ số
            self.feed(700)
        self.assertIsNone(self.p.bpm)  # nhiễu cả cửa sổ 10 s: bỏ số, không hiện số cũ như số mới
        self.assertEqual(self.p.state,'retry')
        self.assertEqual(self.p.remaining_s,10)
        self.feed(1000)
        self.assertEqual(self.p.bpm,75)

    def test_remove_and_reapply(self):
        self.feed(1000)
        self.feed(100,dc=900,amp=0)
        self.assertEqual(self.p.state,'no_contact')
        self.assertEqual(len(self.p.ir_history),0)
        self.feed(1000)
        self.assertIsNone(self.p.bpm)
        self.feed(1000)
        self.assertEqual(self.p.bpm,75)
        self.feed(100,dc=900,amp=0)
        self.assertIsNone(self.p.bpm)
        self.assertEqual(self.p.state,'no_contact')

    def test_flat_signal_retries_without_fake_bpm(self):
        self.feed(1100,amp=0)
        self.assertEqual(self.p.state,'retry')
        self.assertIsNone(self.p.bpm)
        self.feed(1000)
        self.assertEqual(self.p.bpm,75)

    def test_error_resets_all(self):
        self.feed(2000)
        self.p.reset(sensor_error=True)
        self.assertEqual(self.p.state,'sensor_error')
        self.assertIsNone(self.p.bpm)
        self.feed(1)
        self.assertEqual(self.p.state,'no_contact')
        self.feed(1000)
        self.assertIsNone(self.p.bpm)  # 1 s đầu chỉ để nhận diện tiếp xúc, cửa sổ chưa đủ 10 s

    def test_threshold_equality(self):
        self.feed(100,dc=100000,amp=0)
        self.assertTrue(self.p.finger_present)

    def test_wall_clock_does_not_replace_samples(self):
        self.feed(900)
        self.p.analyze(1000.)
        self.assertIsNone(self.p.bpm)
        self.feed(1099-900)
        bpm = self.p.bpm
        with patch('processing.pulse.estimate_bpm',side_effect=AssertionError('chưa có 1 s mẫu mới')):
            self.p.analyze(5000.)
        self.assertEqual(self.p.bpm,bpm)

if __name__=='__main__': unittest.main()
