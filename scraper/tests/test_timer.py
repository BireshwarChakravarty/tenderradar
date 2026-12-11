"""The timer starts a scan or audit only when its slot has passed without a run."""
import unittest
from datetime import datetime, timezone
from unittest import mock

import timer

UTC = timezone.utc


class TimerTests(unittest.TestCase):
    def test_last_slot(self):
        slots = timer.SCHEDULE["scrape.yml"]["slots"]
        self.assertEqual(timer.last_slot(datetime(2026, 12, 11, 9, 0, tzinfo=UTC), slots), datetime(2026, 12, 11, 8, 37, tzinfo=UTC))
        self.assertEqual(timer.last_slot(datetime(2026, 12, 11, 2, 36, tzinfo=UTC), slots), datetime(2026, 12, 10, 20, 37, tzinfo=UTC))
        self.assertEqual(timer.last_slot(datetime(2026, 12, 11, 2, 37, tzinfo=UTC), slots), datetime(2026, 12, 11, 2, 37, tzinfo=UTC))
        audit = timer.SCHEDULE["verify-dates.yml"]["slots"]
        self.assertEqual(timer.last_slot(datetime(2026, 12, 11, 10, 0, tzinfo=UTC), audit), datetime(2026, 12, 10, 22, 17, tzinfo=UTC))

    def test_starts_only_what_has_not_run(self):
        ran = {"scrape.yml": 0, "verify-dates.yml": 1}
        with mock.patch.dict("os.environ", {"REPO": "o/r", "GH_TOKEN": "t"}), \
             mock.patch.object(timer, "runs_since", side_effect=lambda repo, wf, since: ran[wf]) as rs, \
             mock.patch.object(timer, "dispatch") as d:
            started = timer.run(datetime(2026, 12, 11, 9, 0, tzinfo=UTC))
        self.assertEqual(started, ["scrape.yml"])
        d.assert_called_once_with("o/r", "scrape.yml", {"mode": "auto"})
        self.assertEqual(rs.call_args_list[0].args[2], datetime(2026, 12, 11, 8, 37, tzinfo=UTC))

    def test_dispatch_request_shape(self):
        sent = []

        class R:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b""
        def fake(req, timeout=0):
            sent.append((req.get_method(), req.full_url, req.data, req.headers.get("Authorization")))
            return R()
        with mock.patch.dict("os.environ", {"GH_TOKEN": "tok"}), mock.patch("urllib.request.urlopen", side_effect=fake):
            timer.dispatch("o/r", "scrape.yml", {"mode": "auto"})
        self.assertEqual(sent, [("POST", "https://api.github.com/repos/o/r/actions/workflows/scrape.yml/dispatches",
                                 b'{"ref": "main", "inputs": {"mode": "auto"}}', "Bearer tok")])


if __name__ == "__main__":
    unittest.main()
