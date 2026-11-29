"""AWS Lambda API for telemetry, profiles and commands used by Health Watch.

Hồ sơ người đeo (chiều cao/cân nặng → quãng đường, kcal) được lưu đúng như bản local: một tin
**retained** trên topic ``health/v1/devices/<id>/config`` (contracts/mqtt/config.v1). Pi đã
subscribe topic này nên nhận lại hồ sơ mỗi lần kết nối; không cần thêm bảng DynamoDB.
"""

import json
import math
import os
import base64
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError


TABLE_NAME = os.environ.get("TABLE_NAME", "HealthWatchTelemetry")
ACTIVITY_TABLE_NAME = os.environ.get(
    "ACTIVITY_TABLE_NAME",
    "HealthWatchActivity",
)
DEVICE_IDS = [
    value.strip()
    for value in os.environ.get("DEVICE_IDS", "pi-watch-001").split(",")
    if value.strip()
]
LOCAL_TIMEZONE = os.environ.get("LOCAL_TIMEZONE", "Asia/Ho_Chi_Minh")
FRESH_DATA_S = int(os.environ.get("FRESH_DATA_S", "30"))
IOT_DATA_ENDPOINT = os.environ.get(
    "IOT_DATA_ENDPOINT",
    "https://ae9vwl9rpojp0-ats.iot.ap-southeast-2.amazonaws.com",
)

table = boto3.resource("dynamodb").Table(TABLE_NAME)
activity_table = boto3.resource("dynamodb").Table(ACTIVITY_TABLE_NAME)
iot_data = boto3.client("iot-data", endpoint_url=IOT_DATA_ENDPOINT)


def json_default(value):
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": "no-store",
        },
        "body": json.dumps(body, default=json_default),
    }


def epoch_ms(value):
    return int(value) if value is not None else None


def iso_from_ms(value):
    value = epoch_ms(value)
    if value is None:
        return None
    return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat().replace("+00:00", "Z")


def latest_item(device_id):
    result = table.query(
        KeyConditionExpression=Key("device_id").eq(device_id),
        ScanIndexForward=False,
        Limit=1,
    )
    items = result.get("Items", [])
    return items[0] if items else None


def utc_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def empty_alert_state():
    return {
        "known": False,
        "boot_id": None,
        "buzzer_active": False,
        "red_led_active": False,
        "source": "unknown",
        "expires_at": None,
        "reported_at": None,
        "pending": False,
        "pending_active": None,
        "pending_command_id": None,
    }


def retained_document(topic):
    """JSON của tin retained trên ``topic``; None nếu chưa có hoặc không đọc được nội dung."""
    try:
        result = iot_data.get_retained_message(topic=topic)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in {
            "ResourceNotFoundException",
            "ResourceNotFound",
        }:
            return None
        raise

    payload = result.get("payload", b"")
    if hasattr(payload, "read"):
        payload = payload.read()
    if isinstance(payload, str):
        try:
            payload = base64.b64decode(payload)
        except ValueError:
            payload = payload.encode("utf-8")

    try:
        document = json.loads(bytes(payload).decode("utf-8"))
    except (TypeError, ValueError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return document if isinstance(document, dict) else None


def alert_state_view(device_id):
    document = retained_document(f"health/v1/devices/{device_id}/alert-state")
    if document is None or document.get("device_id") != device_id:
        return empty_alert_state()
    return {
        "known": True,
        "boot_id": document.get("boot_id"),
        "buzzer_active": bool(document.get("buzzer_active")),
        "red_led_active": bool(document.get("red_led_active")),
        "source": document.get("source", "unknown"),
        "expires_at": document.get("expires_at"),
        "reported_at": document.get("reported_at"),
        "pending": False,
        "pending_active": None,
        "pending_command_id": None,
    }


def telemetry_view(item):
    metrics = item.get("metrics") or {}
    received_ms = epoch_ms(item.get("timestamp"))
    age_s = None if received_ms is None else max(0, (datetime.now(timezone.utc).timestamp() * 1000 - received_ms) / 1000)
    ai_steps = metrics.get("steps_ai_session")
    algorithm_steps = metrics.get("steps_algorithm_session")
    primary_source = "ai" if ai_steps is not None else "algorithm"
    distance_basis = item.get("distance_basis") or {}

    return {
        "device_id": item.get("device_id"),
        "boot_id": item.get("boot_id"),
        "sequence": item.get("sequence"),
        "schema_version": item.get("schema_version"),
        "legacy": (item.get("schema_version") or 1) < 2,
        "measured_at": item.get("measured_at"),
        "received_at": iso_from_ms(received_ms),
        "age_s": None if age_s is None else round(age_s, 1),
        "fresh": age_s is not None and age_s < FRESH_DATA_S,
        "clock_synced": item.get("clock_synced"),
        "clock_skew_s": None,
        "session_started_at": item.get("session_started_at"),
        "uptime_s": item.get("uptime_s"),
        "firmware_version": item.get("firmware_version"),
        "heart_rate_bpm": metrics.get("heart_rate_bpm"),
        "finger_present": metrics.get("finger_present"),
        "imu_status": metrics.get("imu_status"),
        "step_algorithm": item.get("step_algorithm"),
        "steps_algorithm_session": algorithm_steps,
        "steps_ai_session": ai_steps,
        "step_model": item.get("step_model"),
        "steps_primary_session": ai_steps if primary_source == "ai" else algorithm_steps,
        "steps_primary_source": primary_source,
        "walking": metrics.get("walking"),
        "walking_probability": metrics.get("walking_probability"),
        "cadence_spm": metrics.get("cadence_spm"),
        "distance_m_session": metrics.get("distance_m_session"),
        "calories_kcal_session": metrics.get("calories_kcal_session"),
        "step_length_m": distance_basis.get("step_length_m") if isinstance(distance_basis, dict) else None,
        "distance_method": distance_basis.get("method") if isinstance(distance_basis, dict) else None,
        "daily_totals": item.get("daily_totals"),
        "logs": item.get("logs") or [],
    }


def device_view(device_id, item, has_profile=False):
    if item is None:
        return {
            "id": device_id,
            "name": device_id,
            "online": False,
            "last_seen_at": None,
            "last_seen_age_s": None,
            "firmware_version": None,
            "has_profile": has_profile,
        }

    received_ms = epoch_ms(item.get("timestamp"))
    age_s = max(0, (datetime.now(timezone.utc).timestamp() * 1000 - received_ms) / 1000)
    return {
        "id": device_id,
        "name": device_id,
        "online": age_s < FRESH_DATA_S,
        "last_seen_at": iso_from_ms(received_ms),
        "last_seen_age_s": round(age_s, 1),
        "firmware_version": item.get("firmware_version"),
        "has_profile": has_profile,
    }


def devices_view():
    result = [
        device_view(device_id, latest_item(device_id), profile_view(device_id) is not None)
        for device_id in DEVICE_IDS
    ]
    result.sort(key=lambda item: (not item["online"], item["last_seen_age_s"] is None, item["last_seen_age_s"] or 0))
    return result


def latest_view(device_id):
    item = latest_item(device_id)
    if item is None:
        return None
    profile = profile_view(device_id)
    return {
        "device": device_view(device_id, item, profile is not None),
        "telemetry": telemetry_view(item),
        "remote_alert": alert_state_view(device_id),
    }


def events_view(device_id, limit):
    """Read recent Pi events embedded in the newest telemetry item."""
    item = latest_item(device_id)
    events = item.get("recent_events") if item else None
    if not isinstance(events, list):
        return []
    valid = [entry for entry in events if isinstance(entry, dict)
             and entry.get("device_id") == device_id and entry.get("event_id")
             and entry.get("event_type") and entry.get("occurred_at")]
    return list(reversed(valid))[:max(1, min(limit, 8))]


def remote_alert_view(device_id, body):
    item = latest_item(device_id)
    if item is None:
        return 404, {"detail": "Telemetry not found"}

    device = device_view(device_id, item)
    if not device["online"]:
        return 409, {"detail": "Device is offline or telemetry is stale"}

    active = body.get("active")
    duration_s = body.get("duration_s", 10)
    if not isinstance(active, bool):
        return 400, {"detail": "active must be boolean"}
    if isinstance(duration_s, bool) or not isinstance(duration_s, int) or not 1 <= duration_s <= 60:
        return 400, {"detail": "duration_s must be an integer from 1 to 60"}

    state = alert_state_view(device_id)
    if state["boot_id"] is not None and state["boot_id"] != item.get("boot_id"):
        return 409, {"detail": "Retained alert state belongs to a previous device session"}
    if active and not state["known"]:
        return 409, {"detail": "No retained alert state has been received from the device"}
    if active and state["buzzer_active"]:
        return 409, {"detail": "The buzzer is already active"}
    if not active and state["buzzer_active"] and state["source"] in {"fall", "sos"}:
        return 409, {"detail": "A fall or SOS alarm must be stopped on the device"}

    command_id = str(uuid4())
    issued_at = utc_iso()
    document = {
        "schema_version": 1,
        "command_id": command_id,
        "device_id": device_id,
        "command_type": "remote_alert",
        "active": active,
        "duration_s": duration_s,
        "issued_at": issued_at,
    }
    try:
        iot_data.publish(
            topic=f"health/v1/devices/{device_id}/commands",
            qos=1,
            retain=False,
            payload=json.dumps(document, separators=(",", ":")).encode("utf-8"),
        )
    except ClientError as exc:
        print(f"Could not publish remote alert for {device_id}: {exc}")
        return 503, {"detail": "Could not send the command to the device"}
    state.update(
        {
            "pending": True,
            "pending_active": active,
            "pending_command_id": command_id,
        }
    )
    return 202, {
        "accepted": True,
        "command_id": command_id,
        "device_id": device_id,
        "active": active,
        "duration_s": duration_s,
        "issued_at": issued_at,
        "state": state,
    }


# Giới hạn giống contracts/mqtt/config.v1.schema.json, backend ProfileInput và health_watch/user_profile.py.
PROFILE_LIMITS = {
    "height_cm": (100.0, 230.0),
    "weight_kg": (25.0, 250.0),
    "step_length_m": (0.25, 1.3),
}


def config_topic(device_id):
    return f"health/v1/devices/{device_id}/config"


def profile_view(device_id):
    """Hồ sơ đang áp dụng = tin retained trên topic config (Pi đọc cùng tin này)."""
    try:
        document = retained_document(config_topic(device_id))
    except ClientError as exc:
        # Thiếu quyền iot:GetRetainedMessage: ghi log (CloudWatch) nhưng không làm hỏng dashboard.
        print(f"Could not read retained profile for {device_id}: {exc}")
        return None
    if document is None or document.get("device_id") != device_id:
        return None
    raw = document.get("profile")
    if not isinstance(raw, dict):
        return None
    # Kiểm tra lại cùng giới hạn như khi lưu: tin retained hỏng không được hiện như hồ sơ thật.
    profile, error = parse_profile(raw)
    if error:
        print(f"Ignoring invalid retained profile for {device_id}: {ascii(error)}")
        return None
    return {**profile, "updated_at": document.get("updated_at")}


def parse_profile(body):
    unknown = set(body) - set(PROFILE_LIMITS)
    if unknown:
        return None, f"Trường không hợp lệ: {', '.join(sorted(unknown))}"
    profile = {}
    for name, (low, high) in PROFILE_LIMITS.items():
        value = body.get(name)
        if value is None and name == "step_length_m":
            profile[name] = None  # không tự đo: Pi dùng 0,414 × chiều cao
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return None, f"{name} phải là số"
        if not low <= value <= high:
            return None, f"{name} phải trong khoảng {low:g}–{high:g}"
        profile[name] = float(value)
    return profile, None


def publish_config(device_id, profile):
    document = {
        "schema_version": 1,
        "device_id": device_id,
        "profile": profile,
        "updated_at": utc_iso(),
    }
    iot_data.publish(
        topic=config_topic(device_id),
        qos=1,
        retain=True,
        payload=json.dumps(document, separators=(",", ":")).encode("utf-8"),
    )
    return document


PROFILE_PUBLISH_ERROR = (
    "Không gửi được hồ sơ qua AWS IoT; kiểm tra quyền iot:Publish và iot:RetainPublish của Lambda "
    "trên topic health/v1/devices/*/config"
)


def save_profile_view(device_id, body):
    profile, error = parse_profile(body)
    if error:
        return 400, {"detail": error}
    try:
        document = publish_config(device_id, profile)
    except ClientError as exc:
        print(f"Could not publish profile for {device_id}: {exc}")
        return 503, {"detail": PROFILE_PUBLISH_ERROR}
    return 200, {"profile": {**profile, "updated_at": document["updated_at"]}, "delivered_to_broker": True}


def clear_profile_view(device_id):
    try:
        publish_config(device_id, None)  # profile = null: Pi ngừng ước tính quãng đường/kcal
    except ClientError as exc:
        print(f"Could not clear profile for {device_id}: {exc}")
        return 503, {"detail": PROFILE_PUBLISH_ERROR}
    return 200, {"profile": None, "delivered_to_broker": True}


def history_view(device_id, limit):
    result = table.query(
        KeyConditionExpression=Key("device_id").eq(device_id),
        ScanIndexForward=False,
        Limit=max(1, min(limit, 500)),
    )
    return [telemetry_view(item) for item in reversed(result.get("Items", []))]


def latest_telemetry_between(device_id, start_ms, end_ms):
    """Find a telemetry sample without loading every item in a time range."""
    if end_ms < start_ms:
        return None
    condition = Key("device_id").eq(device_id) & Key("timestamp").between(start_ms, end_ms)
    recent = table.query(KeyConditionExpression=condition, ScanIndexForward=False, Limit=10).get("Items", [])
    return next((item for item in recent if isinstance(item.get("metrics"), dict)), None)


def boot_started_ms(item):
    received = epoch_ms(item.get("timestamp"))
    if received is None:
        return None
    uptime = item.get("uptime_s")
    uptime_start = None
    if uptime is not None:
        try:
            seconds = float(uptime)
            if math.isfinite(seconds) and 0 <= seconds <= 31536000:
                uptime_start = max(0, received - int(seconds * 1000))
        except (TypeError, ValueError):
            pass
    value = item.get("session_started_at")
    if isinstance(value, str):
        try:
            started = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if started.tzinfo is not None:
                result = int(started.timestamp() * 1000)
                if 0 < result <= received and (uptime_start is None or abs(result - uptime_start) < 60000):
                    return result
        except ValueError:
            pass
    return uptime_start


def add_session_totals(row, item, baseline=None):
    metrics = item["metrics"]
    older = baseline["metrics"] if baseline is not None else {}
    same_boot = baseline is not None and baseline.get("boot_id") == item.get("boot_id")

    def delta(name):
        current = metrics.get(name)
        if current is None:
            return None
        previous = older.get(name) if same_boot else None
        return max(0.0, float(current) - float(previous or 0))

    algorithm = delta("steps_algorithm_session")
    ai = delta("steps_ai_session")
    row["steps_algorithm"] += int(algorithm or 0)
    if ai is not None:
        row["steps_ai"] = (row["steps_ai"] or 0) + int(ai)
        row["steps"] += int(ai)
        row["_sources"].add("ai")
    else:
        row["steps"] += int(algorithm or 0)
        row["_sources"].add("algorithm")
    for output_name, metric_name in (("distance_m", "distance_m_session"),
                                     ("calories_kcal", "calories_kcal_session")):
        amount = delta(metric_name)
        if amount is not None:
            row[output_name] = (row[output_name] or 0.0) + amount
    row["sessions"] += 1


def valid_daily_snapshot(value, date):
    """Accept only a coherent Pi day counter; malformed IoT data must not break the API."""
    if not isinstance(value, dict) or value.get("date") != date:
        return None
    source = value.get("source")
    if source not in {"ai", "algorithm"}:
        return None
    for name in ("steps", "steps_algorithm"):
        number = value.get(name)
        if (isinstance(number, bool) or not isinstance(number, (int, Decimal))
                or (isinstance(number, Decimal) and not number.is_finite())):
            return None
        if number < 0 or number % 1 != 0:
            return None
    ai = value.get("steps_ai")
    if ai is not None and (isinstance(ai, bool) or not isinstance(ai, (int, Decimal))
                           or (isinstance(ai, Decimal) and not ai.is_finite()) or ai < 0 or ai % 1 != 0):
        return None
    if source == "ai" and (ai is None or ai != value["steps"]):
        return None
    if source == "algorithm" and value["steps"] != value["steps_algorithm"]:
        return None
    for name in ("distance_m", "calories_kcal"):
        number = value.get(name)
        if number is not None and (isinstance(number, bool) or not isinstance(number, (int, float, Decimal))
                                   or not math.isfinite(number) or number < 0):
            return None
    return value


def daily_steps_view(device_id, days):
    days = max(1, min(days, 31))
    zone = ZoneInfo(LOCAL_TIMEZONE)
    today = datetime.now(zone).date()
    first_day = today - timedelta(days=days - 1)
    output = []
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        start_ms = int(datetime.combine(day, time.min, zone).timestamp() * 1000)
        end_ms = int(datetime.combine(day + timedelta(days=1), time.min, zone).timestamp() * 1000) - 1
        row = {
            "date": day.isoformat(), "steps": 0, "source": None,
            "steps_ai": None, "steps_algorithm": 0, "distance_m": None,
            "calories_kcal": None, "sessions": 0, "complete": True,
            "_sources": set(),
        }
        newest = latest_telemetry_between(device_id, start_ms, end_ms)
        if newest is None:
            row.pop("_sources")
            output.append(row)
            continue

        # New Pi firmware persists the same daily counters shown on its screen.
        # One indexed query per day keeps this endpoint fast and avoids mixing
        # counters from different boots. Older firmware uses the fallback below.
        snapshot = valid_daily_snapshot(newest.get("daily_totals"), row["date"])
        if snapshot is not None:
            row.update({
                "steps": int(snapshot["steps"]),
                "source": snapshot["source"],
                "steps_ai": None if snapshot["steps_ai"] is None else int(snapshot["steps_ai"]),
                "steps_algorithm": int(snapshot["steps_algorithm"]),
                "distance_m": None if snapshot.get("distance_m") is None else round(float(snapshot["distance_m"]), 1),
                "calories_kcal": None if snapshot.get("calories_kcal") is None else round(float(snapshot["calories_kcal"]), 1),
                "sessions": 1,
            })
            row.pop("_sources")
            output.append(row)
            continue

        item = newest
        cutoff = end_ms
        seen_boots = set()
        for _ in range(50):
            boot_id = item.get("boot_id")
            if boot_id in seen_boots:
                row["complete"] = False
                break
            seen_boots.add(boot_id)
            boot_start = boot_started_ms(item)
            if boot_start is None:
                add_session_totals(row, item)
                row["complete"] = False
                break
            if boot_start < start_ms:
                baseline = latest_telemetry_between(device_id, 0, start_ms - 1)
                if baseline is None or baseline.get("boot_id") != item.get("boot_id"):
                    row["complete"] = False
                    # Full session counters may include yesterday. Do not present
                    # them as today's steps when the midnight baseline is missing.
                    row["sessions"] += 1
                else:
                    add_session_totals(row, item, baseline)
                break
            add_session_totals(row, item)
            cutoff = boot_start - 1
            if cutoff < start_ms:
                break
            item = latest_telemetry_between(device_id, start_ms, cutoff)
            if item is None:
                break
        else:
            row["complete"] = False

        if row["source"] is None and row["_sources"]:
            row["source"] = next(iter(row["_sources"])) if len(row["_sources"]) == 1 else "mixed"
        row.pop("_sources")
        for name in ("distance_m", "calories_kcal"):
            if row[name] is not None:
                row[name] = round(row[name], 1)
        output.append(row)
    return {"timezone": LOCAL_TIMEZONE, "days": output}


def integer_parameter(event, name, default):
    params = event.get("queryStringParameters") or {}
    try:
        return int(params.get(name, default))
    except (TypeError, ValueError):
        return default


def request_body(event):
    body = event.get("body")
    if body is None:
        return {}
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8")
    if isinstance(body, dict):
        return body
    try:
        value = json.loads(body)
    except (TypeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def activity_view(body):
    session_id = body.get("session_id")
    action = body.get("action")
    device_id = body.get("device_id")

    if not isinstance(session_id, str) or not session_id.strip():
        return 400, {"detail": "session_id is required"}

    allowed_actions = {
        "dashboard_view",
        "device_select",
        "profile_update",
        "profile_clear",
        "remote_alert_start",
        "remote_alert_stop",
    }
    if action not in allowed_actions:
        return 400, {"detail": "Unsupported activity action"}

    timestamp_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    item = {
        "session_id": session_id.strip(),
        "timestamp": timestamp_ms,
        "event_id": str(uuid4()),
        "action": action,
        "created_at": iso_from_ms(timestamp_ms),
    }
    if isinstance(device_id, str) and device_id.strip():
        item["device_id"] = device_id.strip()

    activity_table.put_item(Item=item)
    return 201, {
        "accepted": True,
        "event_id": item["event_id"],
        "timestamp": timestamp_ms,
    }


def lambda_handler(event, context):
    request = (event.get("requestContext") or {}).get("http") or {}
    method = request.get("method", "GET")
    path = event.get("rawPath") or request.get("path") or ""
    path_parameters = event.get("pathParameters") or {}
    device_id = path_parameters.get("device_id") or event.get("device_id")

    if method == "GET" and path == "/api/v1/devices":
        return response(200, devices_view())

    # Keep the simple Lambda console test event working.
    if method == "GET" and not path and device_id:
        data = latest_view(device_id)
        return response(200, data) if data else response(404, {"detail": "Telemetry not found"})

    if method == "POST" and path == "/api/v1/activity":
        body = request_body(event)
        if body is None:
            return response(400, {"detail": "Request body must be a JSON object"})
        status_code, data = activity_view(body)
        return response(status_code, data)

    if not device_id or device_id not in DEVICE_IDS:
        return response(404, {"detail": "Device not found"})

    if path.endswith("/profile"):
        if method == "GET":
            return response(200, {"profile": profile_view(device_id)})
        if method == "PUT":
            body = request_body(event)
            if body is None:
                return response(400, {"detail": "Request body must be a JSON object"})
            status_code, data = save_profile_view(device_id, body)
            return response(status_code, data)
        if method == "DELETE":
            status_code, data = clear_profile_view(device_id)
            return response(status_code, data)
        return response(405, {"detail": "Method not allowed"})

    if method == "POST" and path.endswith("/commands/remote-alert"):
        body = request_body(event)
        if body is None:
            return response(400, {"detail": "Request body must be a JSON object"})
        status_code, data = remote_alert_view(device_id, body)
        return response(status_code, data)

    if method != "GET":
        return response(405, {"detail": "Method not allowed"})

    if path.endswith("/latest"):
        data = latest_view(device_id)
        return response(200, data) if data else response(404, {"detail": "Telemetry not found"})
    if path.endswith("/history"):
        return response(200, history_view(device_id, integer_parameter(event, "limit", 60)))
    if path.endswith("/steps/daily"):
        return response(200, daily_steps_view(device_id, integer_parameter(event, "days", 7)))
    if path.endswith("/events"):
        return response(200, events_view(device_id, integer_parameter(event, "limit", 8)))
    return response(404, {"detail": "Route not found"})
