"""config.py tự nạp .env: cùng kết quả với `source` của bash, không đè biến đã có."""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import load_env_file, parse_env_line

APP_DIR = Path(__file__).resolve().parents[1]

TRICKY = """\
# chú thích
MQTT_ENABLED=1

export MQTT_HOST=abc.iot.ap-southeast-1.amazonaws.com
MQTT_PORT=8883   # cổng TLS
MQTT_PASSWORD='p@ss #1 có khoảng trắng'
MQTT_DEVICE_ID="pi-watch-001"
MQTT_CA_CERT=/home/pi/certs/AmazonRootCA1.pem
EMPTY=
"""


class ParseTests(unittest.TestCase):
    def test_blank_and_comment_lines_have_no_entry(self):
        for line in ("", "   ", "# MQTT_HOST=x", "  # chú thích"):
            self.assertIsNone(parse_env_line(line))

    def test_values(self):
        self.assertEqual(parse_env_line("MQTT_ENABLED=1"), ("MQTT_ENABLED", "1"))
        self.assertEqual(parse_env_line("export MQTT_PORT=8883"), ("MQTT_PORT", "8883"))
        self.assertEqual(parse_env_line("MQTT_PORT=8883  # TLS"), ("MQTT_PORT", "8883"))
        self.assertEqual(parse_env_line("K='a #b c'"), ("K", "a #b c"))
        self.assertEqual(parse_env_line('K="x" # chú thích'), ("K", "x"))
        self.assertEqual(parse_env_line("K=a#b"), ("K", "a#b"))  # # không sau khoảng trắng
        self.assertEqual(parse_env_line("K="), ("K", ""))

    def test_malformed_lines_raise(self):
        for line in ("MQTT_HOST = x", "khong_co_dau_bang", "1KEY=x", "K='chua dong"):
            with self.assertRaises(ValueError, msg=line):
                parse_env_line(line)


class LoadTests(unittest.TestCase):
    def write(self, text: str) -> Path:
        directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, directory)
        path = Path(directory) / ".env"
        path.write_text(text, encoding="utf-8")
        return path

    def test_loads_file(self):
        environ = {}
        loaded = load_env_file(self.write(TRICKY), environ)
        self.assertEqual(environ["MQTT_ENABLED"], "1")
        self.assertEqual(environ["MQTT_PORT"], "8883")
        self.assertEqual(environ["MQTT_PASSWORD"], "p@ss #1 có khoảng trắng")
        self.assertEqual(environ["MQTT_DEVICE_ID"], "pi-watch-001")
        self.assertEqual(environ["EMPTY"], "")
        self.assertEqual(set(loaded), set(environ))

    def test_existing_environment_wins(self):
        environ = {"MQTT_ENABLED": "0"}
        loaded = load_env_file(self.write("MQTT_ENABLED=1\nMQTT_PORT=8883\n"), environ)
        self.assertEqual(environ, {"MQTT_ENABLED": "0", "MQTT_PORT": "8883"})
        self.assertEqual(loaded, ["MQTT_PORT"])

    def test_missing_file_loads_nothing(self):
        environ = {}
        self.assertEqual(load_env_file(Path(tempfile.gettempdir()) / "khong-co-file.env", environ), [])
        self.assertEqual(environ, {})

    def test_bad_line_is_skipped_without_printing_its_value(self):
        environ = {}
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            load_env_file(self.write("MQTT_PASSWORD = bi_mat\nMQTT_PORT=8883\n"), environ)
        self.assertEqual(environ, {"MQTT_PORT": "8883"})
        self.assertIn("dòng 1", stderr.getvalue())
        self.assertNotIn("bi_mat", stderr.getvalue())

    def test_windows_bom_and_crlf(self):
        directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, directory)
        path = Path(directory) / ".env"
        path.write_bytes("﻿MQTT_ENABLED=1\r\nMQTT_PORT=8883\r\n".encode("utf-8"))
        environ = {}
        load_env_file(path, environ)
        self.assertEqual(environ, {"MQTT_ENABLED": "1", "MQTT_PORT": "8883"})

    def test_example_file_has_no_bad_lines(self):
        stderr = io.StringIO()
        environ = {}
        with redirect_stderr(stderr):
            load_env_file(APP_DIR / ".env.example", environ)
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(environ["MQTT_ENABLED"], "1")


@unittest.skipIf(os.name == "nt" or shutil.which("bash") is None, "cần bash thật (Pi/Linux)")
class SameAsBashTests(unittest.TestCase):
    """Kết quả phải trùng với cách run.sh nạp .env (`set -a; source .env`)."""

    def bash_values(self, path: Path, keys) -> dict:
        script = 'set -a; source "$1"; set +a; shift; for k in "$@"; do printf "%s\\0%s\\0" "$k" "${!k-}"; done'
        output = subprocess.run(["bash", "-c", script, "bash", str(path), *keys],
                                capture_output=True, check=True, env={"PATH": os.environ.get("PATH", "")}).stdout
        parts = output.decode("utf-8").split("\0")[:-1]
        return dict(zip(parts[0::2], parts[1::2]))

    def check(self, path: Path):
        environ = {}
        load_env_file(path, environ)
        self.assertEqual(environ, self.bash_values(path, list(environ)))

    def test_example_file(self):
        self.check(APP_DIR / ".env.example")

    def test_tricky_file(self):
        directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, directory)
        path = Path(directory) / ".env"
        path.write_text(TRICKY, encoding="utf-8")
        self.check(path)


if __name__ == "__main__":
    unittest.main()
