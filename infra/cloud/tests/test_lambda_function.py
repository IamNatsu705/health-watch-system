"""Lambda AWS: hồ sơ người đeo (retained config) và tổng quãng đường/kcal theo ngày.

boto3/botocore được giả lập, không gọi AWS thật:
    python -m pytest infra/cloud/tests
"""

import importlib
import json
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

CLOUD_DIR = Path(__file__).resolve().parents[1]


class ClientError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeKey:
    def __init__(self, name):
        self.name = name

    def eq(self, value):
        return FakeCondition(lambda item: item.get(self.name) == value)

    def gte(self, value):
        return FakeCondition(lambda item: item.get(self.name, -1) >= value)

    def between(self, low, high):
        return FakeCondition(lambda item: low <= item.get(self.name, -1) <= high)


class FakeCondition:
    def __init__(self, predicate):
        self.predicate = predicate

    def __and__(self, other):
        return FakeCondition(lambda item: self.predicate(item) and other.predicate(item))


class FakeTable:
    def __init__(self):
        self.items = []

    def query(self, **kwargs):
        condition = kwargs.get("KeyConditionExpression")
        items = [item for item in self.items if condition is None or condition.predicate(item)]
        items.sort(key=lambda item: item["timestamp"])
        if not kwargs.get("ScanIndexForward", True):
            items = items[::-1]
        if "ExclusiveStartKey" in kwargs:
            start = kwargs["ExclusiveStartKey"]
            items = [item for item in items if (item["device_id"], item["timestamp"]) !=
                     (start["device_id"], start["timestamp"])]
        if "Limit" in kwargs:
            items = items[:kwargs["Limit"]]
        return {"Items": items}

    def put_item(self, Item):
        self.items.append(Item)


class FakeIot:
    def __init__(self):
        self.retained = {}
        self.published = []
        self.fail_publish = None
        self.fail_read = None

    def get_retained_message(self, topic):
        if self.fail_read:
            raise ClientError(self.fail_read)
        if topic not in self.retained:
            raise ClientError("ResourceNotFoundException")
        return {"payload": self.retained[topic]}

    def publish(self, topic, qos, retain, payload):
        if self.fail_publish:
            raise ClientError(self.fail_publish)
        self.published.append((topic, qos, retain, json.loads(payload)))
        if retain:
            self.retained[topic] = payload


def load_lambda():
    table, iot = FakeTable(), FakeIot()
    boto3 = types.ModuleType("boto3")
    boto3.resource = lambda name: types.SimpleNamespace(Table=lambda table_name: table)
    boto3.client = lambda name, endpoint_url=None: iot
    conditions = types.ModuleType("boto3.dynamodb.conditions")
    conditions.Key = FakeKey
    exceptions = types.ModuleType("botocore.exceptions")
    exceptions.ClientError = ClientError
    sys.modules.update({
        "boto3": boto3, "boto3.dynamodb": types.ModuleType("boto3.dynamodb"),
        "boto3.dynamodb.conditions": conditions,
        "botocore": types.ModuleType("botocore"), "botocore.exceptions": exceptions,
    })
    sys.path.insert(0, str(CLOUD_DIR))
    try:
        sys.modules.pop("lambda_function", None)
        module = importlib.import_module("lambda_function")
    finally:
        sys.path.remove(str(CLOUD_DIR))
    return module, table, iot


def request(method, path, device_id="pi-watch-001", body=None):
    event = {
        "requestContext": {"http": {"method": method, "path": path}},
        "rawPath": path,
        "pathParameters": {"device_id": device_id},
    }
    if body is not None:
        event["body"] = json.dumps(body)
    return event


def call(module, *args, **kwargs):
    result = module.lambda_handler(request(*args, **kwargs), None)
    return result["statusCode"], json.loads(result["body"])


PROFILE_PATH = "/api/v1/devices/pi-watch-001/profile"


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.module, self.table, self.iot = load_lambda()

    def test_profile_round_trip_through_retained_config(self):
        self.assertEqual(call(self.module, "GET", PROFILE_PATH), (200, {"profile": None}))
        status, body = call(self.module, "PUT", PROFILE_PATH,
                            body={"height_cm": 170, "weight_kg": 60, "step_length_m": None})
        self.assertEqual(status, 200)
        self.assertTrue(body["delivered_to_broker"])
        topic, qos, retain, document = self.iot.published[-1]
        self.assertEqual((topic, qos, retain), ("health/v1/devices/pi-watch-001/config", 1, True))
        # Đúng contract config.v1 mà Pi kiểm tra.
        self.assertEqual(set(document), {"schema_version", "device_id", "profile", "updated_at"})
        self.assertEqual(document["profile"], {"height_cm": 170.0, "weight_kg": 60.0, "step_length_m": None})
        self.assertTrue(document["updated_at"].endswith("Z"))
        status, body = call(self.module, "GET", PROFILE_PATH)
        self.assertEqual(body["profile"]["weight_kg"], 60.0)
        self.assertEqual(body["profile"]["updated_at"], document["updated_at"])

        status, body = call(self.module, "DELETE", PROFILE_PATH)
        self.assertEqual((status, body["profile"]), (200, None))
        self.assertIsNone(self.iot.published[-1][3]["profile"])  # profile = null: Pi ngừng ước tính
        self.assertEqual(call(self.module, "GET", PROFILE_PATH)[1], {"profile": None})

    def test_invalid_profiles_are_rejected_without_publishing(self):
        for body in ({"height_cm": 170}, {"height_cm": 170, "weight_kg": True},
                     {"height_cm": 20, "weight_kg": 60}, {"height_cm": 170, "weight_kg": 60, "step_length_m": 3},
                     {"height_cm": 170, "weight_kg": 60, "extra": 1}):
            status, _ = call(self.module, "PUT", PROFILE_PATH, body=body)
            self.assertEqual(status, 400, body)
        self.assertEqual(self.iot.published, [])

    def test_missing_iot_permissions_fail_save_but_not_dashboard(self):
        self.iot.fail_publish = "AccessDeniedException"
        status, body = call(self.module, "PUT", PROFILE_PATH, body={"height_cm": 170, "weight_kg": 60})
        self.assertEqual(status, 503)
        self.assertIn("iot:RetainPublish", body["detail"])
        self.iot.fail_read = "AccessDeniedException"
        self.assertEqual(call(self.module, "GET", PROFILE_PATH), (200, {"profile": None}))

    def test_unregistered_device_is_rejected(self):
        status, _ = call(self.module, "PUT", "/api/v1/devices/other/profile", device_id="other",
                         body={"height_cm": 170, "weight_kg": 60})
        self.assertEqual(status, 404)


class DailyTotalsTests(unittest.TestCase):
    def setUp(self):
        self.module, self.table, self.iot = load_lambda()
        zone = ZoneInfo(self.module.LOCAL_TIMEZONE)
        self.noon = datetime.now(zone).replace(hour=12, minute=0, second=0, microsecond=0)
        if self.noon > datetime.now(zone):
            self.noon -= timedelta(days=1)  # chạy test trước 12 giờ: dùng trưa hôm qua

    def add(self, minutes, boot, metrics):
        stamp = self.noon + timedelta(minutes=minutes)
        started = self.noon + timedelta(minutes=0 if boot == "boot-a" else 5)
        item = {"device_id": "pi-watch-001", "timestamp": Decimal(int(stamp.timestamp() * 1000)),
                "boot_id": boot, "session_started_at": started.isoformat()}
        if metrics is not None:
            item["metrics"] = {key: (Decimal(str(value)) if isinstance(value, (int, float)) and
                                     not isinstance(value, bool) else value) for key, value in metrics.items()}
        self.table.items.append(item)

    def day(self):
        status, body = call(self.module, "GET", "/api/v1/devices/pi-watch-001/steps/daily")
        self.assertEqual(status, 200)
        return {row["date"]: row for row in body["days"]}[self.noon.date().isoformat()]

    def test_without_profile_distance_and_kcal_are_null_not_zero(self):
        for minute, steps in ((0, 10), (1, 40)):
            self.add(minute, "boot-a", {"steps_algorithm_session": steps, "steps_ai_session": steps,
                                        "distance_m_session": None, "calories_kcal_session": None})
        row = self.day()
        self.assertEqual(row["steps"], 40)
        self.assertIsNone(row["distance_m"])
        self.assertIsNone(row["calories_kcal"])

    def test_kcal_sums_increments_per_boot_and_ignores_status_items(self):
        self.add(0, "boot-a", {"steps_algorithm_session": 100, "steps_ai_session": 90,
                               "distance_m_session": 63.0, "calories_kcal_session": 1.89})
        self.add(1, "boot-a", {"steps_algorithm_session": 200, "steps_ai_session": 180,
                               "distance_m_session": 126.0, "calories_kcal_session": 3.78})
        self.add(2, "boot-a", None)  # bản tin status/không có metrics
        self.add(5, "boot-b", {"steps_algorithm_session": 50, "steps_ai_session": 40,
                               "distance_m_session": 28.0, "calories_kcal_session": 0.84})
        row = self.day()
        self.assertEqual((row["steps"], row["steps_ai"], row["source"]), (220, 220, "ai"))
        self.assertEqual(row["distance_m"], 154.0)
        self.assertEqual(row["calories_kcal"], 4.6)  # 3,78 + 0,84


if __name__ == "__main__":
    unittest.main()
