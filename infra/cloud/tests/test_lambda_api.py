"""Lambda API: hồ sơ qua tin retained và log nhúng trong telemetry; boto3 được giả lập.

Chạy cùng các test Lambda khác: python -m pytest infra/cloud/tests
"""

import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path


class FakeClientError(Exception):
    def __init__(self, code="ResourceNotFoundException"):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeTable:
    pass


class FakeDynamoResource:
    def Table(self, name):
        return FakeTable()


class FakeIotData:
    def __init__(self):
        self.retained = {}
        self.published = []

    def get_retained_message(self, topic):
        if topic not in self.retained:
            raise FakeClientError()
        return {"payload": self.retained[topic]}

    def publish(self, **kwargs):
        self.published.append(kwargs)
        if kwargs.get("retain"):
            self.retained[kwargs["topic"]] = kwargs["payload"]


def load_lambda():
    fake_iot = FakeIotData()
    boto3 = types.ModuleType("boto3")
    boto3.resource = lambda service: FakeDynamoResource()
    boto3.client = lambda service, endpoint_url=None: fake_iot

    conditions = types.ModuleType("boto3.dynamodb.conditions")
    conditions.Key = object
    dynamodb = types.ModuleType("boto3.dynamodb")
    dynamodb.conditions = conditions
    exceptions = types.ModuleType("botocore.exceptions")
    exceptions.ClientError = FakeClientError
    botocore = types.ModuleType("botocore")
    botocore.exceptions = exceptions

    old_modules = {name: sys.modules.get(name) for name in (
        "boto3", "boto3.dynamodb", "boto3.dynamodb.conditions",
        "botocore", "botocore.exceptions",
    )}
    sys.modules.update({
        "boto3": boto3,
        "boto3.dynamodb": dynamodb,
        "boto3.dynamodb.conditions": conditions,
        "botocore": botocore,
        "botocore.exceptions": exceptions,
    })
    try:
        path = Path(__file__).resolve().parents[1] / "lambda_function.py"
        spec = importlib.util.spec_from_file_location("health_watch_cloud_lambda_test", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        for name, previous in old_modules.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
    return module, fake_iot


def api_event(method, path, body=None):
    event = {
        "requestContext": {"http": {"method": method, "path": path}},
        "rawPath": path,
        "pathParameters": {"device_id": "pi-watch-001"},
    }
    if body is not None:
        event["body"] = json.dumps(body)
    return event


class ProfileApiTests(unittest.TestCase):
    def setUp(self):
        self.api, self.iot = load_lambda()
        self.path = "/api/v1/devices/pi-watch-001/profile"

    def call(self, method, body=None):
        result = self.api.lambda_handler(api_event(method, self.path, body), None)
        return result["statusCode"], json.loads(result["body"])

    def test_put_get_delete_share_one_retained_config(self):
        status, body = self.call("PUT", {
            "height_cm": 168,
            "weight_kg": 58.5,
            "step_length_m": None,
        })
        self.assertEqual(status, 200)
        self.assertTrue(body["delivered_to_broker"])
        self.assertEqual(body["profile"]["height_cm"], 168)

        publish = self.iot.published[-1]
        self.assertEqual(publish["topic"], "health/v1/devices/pi-watch-001/config")
        self.assertTrue(publish["retain"])
        self.assertEqual(publish["qos"], 1)
        document = json.loads(publish["payload"])
        self.assertEqual(document["schema_version"], 1)
        self.assertEqual(document["profile"]["weight_kg"], 58.5)

        status, body = self.call("GET")
        self.assertEqual(status, 200)
        self.assertEqual(body["profile"]["weight_kg"], 58.5)

        status, body = self.call("DELETE")
        self.assertEqual(status, 200)
        self.assertIsNone(body["profile"])
        self.assertIsNone(json.loads(self.iot.published[-1]["payload"])["profile"])
        self.assertIsNone(self.call("GET")[1]["profile"])

    def test_corrupt_retained_profile_is_not_shown(self):
        self.iot.retained["health/v1/devices/pi-watch-001/config"] = json.dumps({
            "schema_version": 1, "device_id": "pi-watch-001",
            "profile": {"height_cm": 5, "weight_kg": 60, "step_length_m": None},
            "updated_at": "2026-11-29T00:00:00.000Z",
        }).encode()
        self.assertIsNone(self.call("GET")[1]["profile"])

    def test_publish_failure_is_reported_not_hidden(self):
        def denied(**kwargs):
            raise self.api.ClientError("AccessDeniedException")
        self.iot.publish = denied
        status, body = self.call("PUT", {"height_cm": 170, "weight_kg": 60})
        self.assertEqual(status, 503)
        self.assertIn("iot:Publish", body["detail"])

    def test_validation_matches_pi_profile_contract(self):
        invalid = (
            {"height_cm": 99, "weight_kg": 60},
            {"height_cm": 170, "weight_kg": True},
            {"height_cm": 170, "weight_kg": 60, "step_length_m": 1.31},
            {"height_cm": 170, "weight_kg": 60, "unknown": 1},
        )
        for payload in invalid:
            with self.subTest(payload=payload):
                status, body = self.call("PUT", payload)
                self.assertEqual(status, 400)  # nhóm web/app chọn 400 cho hồ sơ sai (commit 8fe9200)
                self.assertIn("detail", body)


class TelemetryViewTests(unittest.TestCase):
    def test_embedded_logs_are_returned_by_api(self):
        api, _ = load_lambda()
        logs = [{
            "occurred_at": "2026-11-29T00:00:00.000Z",
            "level": "WARNING",
            "component": "health_watch.sensor",
            "operation": "poll",
            "message": "I2C timeout",
        }]
        view = api.telemetry_view({
            "device_id": "pi-watch-001",
            "timestamp": 1795892372171,
            "schema_version": 2,
            "metrics": {},
            "logs": logs,
        })
        self.assertEqual(view["logs"], logs)

    def test_recent_sos_events_are_returned_after_button_release(self):
        api, _ = load_lambda()
        pressed = {"event_id": "press", "device_id": "pi-watch-001", "event_type": "sos_pressed", "occurred_at": "2026-11-29T00:00:00Z"}
        released = {"event_id": "release", "device_id": "pi-watch-001", "event_type": "sos_released", "occurred_at": "2026-11-29T00:00:01Z"}
        api.latest_item = lambda device_id: {"recent_events": [pressed, released]}
        result = api.lambda_handler(api_event("GET", "/api/v1/devices/pi-watch-001/events"), None)
        self.assertEqual(result["statusCode"], 200)
        self.assertEqual([event["event_type"] for event in json.loads(result["body"])], ["sos_released", "sos_pressed"])


if __name__ == "__main__":
    unittest.main()
