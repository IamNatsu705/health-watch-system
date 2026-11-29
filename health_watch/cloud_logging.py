"""Buffer important Python logs for inclusion in the next telemetry item."""

import logging
import time
from collections import deque
from datetime import datetime, timezone


class TelemetryLogHandler(logging.Handler):
    """Keep a small, deduplicated WARNING+ buffer in RAM."""

    def __init__(
        self,
        *,
        level: int = logging.WARNING,
        dedupe_window_s: float = 60.0,
        buffer_size: int = 20,
    ):
        super().__init__(level=level)
        self.dedupe_window_s = max(0.0, float(dedupe_window_s))
        self.buffer = deque(maxlen=max(1, int(buffer_size)))
        self._last_seen: dict[tuple[str, str, str], float] = {}

    def emit(self, record: logging.LogRecord) -> None:
        if not record.name.startswith("health_watch."):
            return
        try:
            message = record.getMessage().strip()
            if not message:
                return
            message = message[:1000]
            level = (
                "CRITICAL" if record.levelno >= logging.CRITICAL else
                "ERROR" if record.levelno >= logging.ERROR else
                "WARNING"
            )
            key = (level, record.name, message)
            now = time.monotonic()
            previous = self._last_seen.get(key)
            if previous is not None and now - previous < self.dedupe_window_s:
                return
            self._last_seen[key] = now
            if len(self._last_seen) > 256:
                cutoff = now - self.dedupe_window_s
                self._last_seen = {
                    item: seen_at for item, seen_at in self._last_seen.items() if seen_at >= cutoff
                }

            occurred_at = datetime.now(timezone.utc).isoformat(
                timespec="milliseconds"
            ).replace("+00:00", "Z")
            self.buffer.append({
                "occurred_at": occurred_at,
                "level": level,
                "component": record.name[:128],
                "operation": record.funcName[:128],
                "message": message,
            })
        except Exception:
            self.handleError(record)

    def drain(self) -> list[dict]:
        entries = list(self.buffer)
        self.buffer.clear()
        return entries
