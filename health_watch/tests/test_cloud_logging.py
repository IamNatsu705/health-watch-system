"""Tests for logs buffered into telemetry without a real MQTT broker."""

import logging
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cloud_logging import TelemetryLogHandler


class TelemetryLogHandlerTests(unittest.TestCase):
    def setUp(self):
        self.handler = TelemetryLogHandler(dedupe_window_s=60, buffer_size=2)

    def emit(self, level, name="health_watch.sensor", message="I2C timeout"):
        record = logging.LogRecord(name, level, __file__, 10, message, (), None, "poll")
        if record.levelno >= self.handler.level:
            self.handler.handle(record)

    def test_warning_is_buffered_and_info_is_filtered(self):
        self.emit(logging.INFO)
        self.emit(logging.WARNING)
        entries = self.handler.drain()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["level"], "WARNING")
        self.assertEqual(entries[0]["operation"], "poll")
        self.assertEqual(self.handler.drain(), [])

    def test_identical_warning_is_deduplicated(self):
        self.emit(logging.WARNING)
        self.emit(logging.WARNING)
        self.assertEqual(len(self.handler.drain()), 1)

    def test_mqtt_warning_can_wait_for_reconnection(self):
        self.emit(logging.ERROR, name="health_watch.mqtt")
        self.assertEqual(self.handler.drain()[0]["component"], "health_watch.mqtt")

    def test_third_party_logger_is_excluded(self):
        self.emit(logging.ERROR, name="urllib3.connectionpool")
        self.assertEqual(self.handler.drain(), [])

    def test_buffer_keeps_only_latest_entries(self):
        self.emit(logging.WARNING, message="first")
        self.emit(logging.ERROR, message="second")
        self.emit(logging.CRITICAL, message="third")
        self.assertEqual([entry["message"] for entry in self.handler.drain()], ["second", "third"])
