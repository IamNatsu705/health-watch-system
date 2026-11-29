"""Số bước trong ngày, quãng đường/kcal cộng dồn theo hồ sơ tại thời điểm bước được đếm."""

import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from step_tracker import StepTracker
from storage import DailyStepStore
from user_profile import UserProfile


class FakeEngine:
    def __init__(self, gate=True):
        self.gate = object() if gate else None
        self.steps_algorithm = 0
        self.running_steps_algorithm = 0
        self.steps_ai = 0 if gate else None
        self.running_steps_ai = 0 if gate else None


class StepTrackerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        day = time.struct_time((2026, 11, 28, 9, 0, 0, 5, 332, 0))
        self.daily = DailyStepStore(Path(self.tmp.name) / "daily.json", clock=lambda: day, synced=lambda: True)
        self.engine = FakeEngine()
        self.tracker = StepTracker(self.engine, self.daily, None)

    def tearDown(self):
        self.tmp.cleanup()

    def walk(self, ai, algorithm=None):
        self.engine.steps_ai += ai
        self.engine.steps_algorithm += algorithm if algorithm is not None else ai
        self.tracker.sync()

    def test_no_profile_means_no_estimates(self):
        self.walk(100)
        self.assertEqual(self.tracker.session_estimates(), (None, None))
        view = self.tracker.screen_view(SimpleNamespace(ok=True))
        self.assertEqual(view.steps, 100)
        self.assertIsNone(view.distance_km)
        self.assertEqual(view.title, "BƯỚC HÔM NAY")

    def test_profile_change_does_not_recompute_earlier_steps(self):
        self.walk(1000)                                   # trước khi có hồ sơ: không tính quãng đường
        self.tracker.profile = UserProfile(170, 60, step_length_m=0.5)
        self.walk(100)                                    # 100 × 0,5 m
        self.tracker.profile = UserProfile(170, 60, step_length_m=0.8)
        self.walk(10)                                     # 10 × 0,8 m
        distance, kcal = self.tracker.session_estimates()
        self.assertAlmostEqual(distance, 58.0)
        self.assertAlmostEqual(self.daily.counts["distance_m"], 58.0)
        self.assertAlmostEqual(kcal, 60 * (0.05 + 0.008) * 0.5)
        self.assertEqual(self.daily.counts["ai"], 1110)

    def test_clearing_profile_keeps_earlier_distance_and_calories_visible(self):
        self.tracker.profile = UserProfile(170, 60, step_length_m=0.5)
        self.walk(100)
        self.tracker.profile = None
        view = self.tracker.screen_view(SimpleNamespace(ok=True))
        self.assertEqual(view.distance_km, 0.05)
        self.assertGreater(view.calories_kcal, 0)
        self.assertEqual(self.tracker.session_estimates(), (None, None))

    def test_daily_steps_survive_process_restart(self):
        self.walk(612, algorithm=700)
        self.daily.save()
        restarted = DailyStepStore(self.daily.path, clock=self.daily.clock, synced=lambda: True)
        self.assertEqual(restarted.counts["ai"], 612)
        self.assertEqual(restarted.counts["algorithm"], 700)
        fresh_engine = FakeEngine()
        view = StepTracker(fresh_engine, restarted, None).screen_view(SimpleNamespace(ok=True))
        self.assertEqual(view.steps, 612)

    def test_algorithm_is_primary_without_model(self):
        engine = FakeEngine(gate=False)
        tracker = StepTracker(engine, self.daily, UserProfile(170, 60, step_length_m=0.7))
        engine.steps_algorithm = 10
        tracker.sync()
        self.assertAlmostEqual(tracker.session_estimates()[0], 7.0)
        self.assertEqual(tracker.screen_view(SimpleNamespace(ok=True)).source_label, "Thuật toán")

    def test_midnight_rollover_happens_without_new_steps(self):
        state = {"day": time.struct_time((2026, 11, 28, 23, 59, 0, 5, 332, 0))}
        daily = DailyStepStore(Path(self.tmp.name) / "roll.json", clock=lambda: state["day"], synced=lambda: True)
        tracker = StepTracker(self.engine, daily, None)
        self.engine.steps_ai = 3000
        tracker.sync()
        state["day"] = time.struct_time((2026, 11, 29, 6, 0, 0, 6, 333, 0))
        tracker.sync()                                    # chưa đi bước nào sáng nay
        view = tracker.screen_view(SimpleNamespace(ok=True))
        self.assertEqual(view.steps, 0)
        self.assertEqual(daily.date, "2026-11-29")

    def test_late_ntp_sync_restores_today_without_new_steps(self):
        path = Path(self.tmp.name) / "late.json"
        today = time.struct_time((2026, 11, 28, 9, 0, 0, 5, 332, 0))
        seeded = DailyStepStore(path, clock=lambda: today, synced=lambda: True)
        seeded.add(ai=2500)
        seeded.save()
        state = {"synced": False}
        daily = DailyStepStore(path, clock=lambda: today, synced=lambda: state["synced"])
        tracker = StepTracker(self.engine, daily, None)
        tracker.sync()
        self.assertEqual(tracker.screen_view(SimpleNamespace(ok=True)).title, "BƯỚC TỪ KHI BẬT")
        state["synced"] = True
        tracker.sync()                                    # người đeo ngồi yên
        view = tracker.screen_view(SimpleNamespace(ok=True))
        self.assertEqual(view.title, "BƯỚC HÔM NAY")
        self.assertEqual(view.steps, 2500)

    def test_unknown_date_is_labelled(self):
        daily = DailyStepStore(Path(self.tmp.name) / "other.json", synced=lambda: False)
        tracker = StepTracker(self.engine, daily, None)
        self.assertEqual(tracker.screen_view(SimpleNamespace(ok=True)).title, "BƯỚC TỪ KHI BẬT")


if __name__ == "__main__":
    unittest.main()
