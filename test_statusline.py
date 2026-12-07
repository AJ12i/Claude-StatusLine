import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import statusline as sl  # noqa: E402

NOW = 1_800_000_000

FULL = {
    "cwd": "/tmp",
    "model": {"id": "claude-opus-5-5", "display_name": "Opus 5.5"},
    "effort": {"level": "medium"},
    "fast_mode": False,
    "workspace": {"current_dir": "/tmp", "project_dir": "/tmp"},
    "cost": {"total_cost_usd": 1.0, "total_duration_ms": 3_900_000,
             "total_lines_added": 120, "total_lines_removed": 7},
    "context_window": {"used_percentage": 42, "context_window_size": 200000},
    "rate_limits": {
        "five_hour": {"used_percentage": 63, "resets_at": NOW + 7800},
        "seven_day": {"used_percentage": 18, "resets_at": NOW + 3 * 86400},
    },
}


def plain(lines):
    return [sl.ANSI_RE.sub("", l) for l in lines]


class BuildTests(unittest.TestCase):
    def setUp(self):
        os.environ["STATUSLINE_NO_GIT"] = "1"

    def test_full_payload_one_line(self):
        [line] = plain(sl.build(FULL, columns=200, rate=0.5, now=NOW))
        for part in ("Opus 5.5", "medium", "42%", "€0.50", "1h05m",
                     "5h:63% (2h10m)", "7d:18%", "tmp", "+120 -7"):
            self.assertIn(part, line)
        self.assertNotIn("$", line)

    def test_minimal_payload(self):
        lines = plain(sl.build({}, columns=120, rate=0.9, now=NOW))
        self.assertEqual(lines, ["Claude"])

    def test_null_used_percentage_falls_back_to_tokens(self):
        data = {"context_window": {"used_percentage": None, "context_window_size": 200000,
                                   "current_usage": {"input_tokens": 50000,
                                                     "cache_read_input_tokens": 50000}}}
        [line] = plain(sl.build(data, columns=120, rate=1, now=NOW))
        self.assertIn("50%", line)

    def test_no_rate_limits(self):
        data = dict(FULL, rate_limits=None)
        [line] = plain(sl.build(data, columns=200, rate=1, now=NOW))
        self.assertNotIn("5h:", line)
        self.assertIn("€1.00", line)

    def test_narrow_drops_and_wraps(self):
        lines = plain(sl.build(FULL, columns=60, rate=0.5, now=NOW))
        self.assertEqual(len(lines), 2)
        self.assertNotIn("+120", lines[0])
        self.assertIn("€0.50", lines[0])
        self.assertEqual(lines[1], "tmp")
        self.assertLessEqual(len(lines[0]), 56)


class RateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"STATUSLINE_CACHE_DIR": self.tmp.name})
        self.env.start()
        os.environ.pop("STATUSLINE_USD_EUR", None)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_env_override(self):
        with mock.patch.dict(os.environ, {"STATUSLINE_USD_EUR": "0.5"}):
            self.assertEqual(sl.get_usd_eur_rate(fetch=lambda: 9), 0.5)

    def test_fetch_then_cache(self):
        calls = []
        fetch = lambda: calls.append(1) or 0.87
        self.assertEqual(sl.get_usd_eur_rate(now=NOW, fetch=fetch), 0.87)
        self.assertEqual(sl.get_usd_eur_rate(now=NOW + 3600, fetch=fetch), 0.87)
        self.assertEqual(len(calls), 1)
        # After 24h it refetches.
        sl.get_usd_eur_rate(now=NOW + 25 * 3600, fetch=fetch)
        self.assertEqual(len(calls), 2)

    def test_failure_uses_fallback_and_backs_off(self):
        calls = []

        def boom():
            calls.append(1)
            raise OSError("offline")

        self.assertEqual(sl.get_usd_eur_rate(now=NOW, fetch=boom), sl.FALLBACK_RATE)
        sl.get_usd_eur_rate(now=NOW + 60, fetch=boom)
        self.assertEqual(len(calls), 1)

    def test_failure_keeps_stale_rate(self):
        sl.get_usd_eur_rate(now=NOW, fetch=lambda: 0.8)

        def boom():
            raise OSError

        self.assertEqual(sl.get_usd_eur_rate(now=NOW + 2 * 86400, fetch=boom), 0.8)


class CliTests(unittest.TestCase):
    def run_cli(self, stdin):
        env = dict(os.environ, STATUSLINE_USD_EUR="0.5", STATUSLINE_NO_GIT="1", COLUMNS="200")
        return subprocess.run([sys.executable, sl.__file__], input=stdin,
                              capture_output=True, text=True, env=env)

    def test_cli_valid(self):
        r = self.run_cli(json.dumps(FULL))
        self.assertEqual(r.returncode, 0)
        self.assertIn("€0.50", r.stdout)

    def test_cli_garbage_input(self):
        r = self.run_cli("not json")
        self.assertEqual(r.returncode, 0)
        self.assertIn("Claude", r.stdout)


if __name__ == "__main__":
    unittest.main()
