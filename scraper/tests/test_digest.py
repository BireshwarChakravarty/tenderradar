"""The morning digest goes out once a day, from the first scan at or after 8 AM IST."""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import daily_digest
from dates import IST


class DigestDueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()) / "digest.json"
        p = mock.patch.object(daily_digest, "DIGEST_FILE", self.tmp)
        p.start(); self.addCleanup(p.stop)

    def test_not_before_eight(self):
        self.assertFalse(daily_digest.due(datetime(2026, 12, 3, 7, 59, tzinfo=IST)))
        self.assertTrue(daily_digest.due(datetime(2026, 12, 3, 8, 7, tzinfo=IST)))

    def test_once_a_day_even_when_scans_run_late(self):
        daily_digest.mark_sent("2026-12-03")
        self.assertFalse(daily_digest.due(datetime(2026, 12, 3, 22, 0, tzinfo=IST)))
        self.assertTrue(daily_digest.due(datetime(2026, 12, 4, 9, 30, tzinfo=IST)))

    def test_failed_send_is_retried_by_the_next_scan(self):
        with mock.patch.object(daily_digest, "build", return_value={"closing": [object()], "new": [], "open": 1}), \
             mock.patch.object(daily_digest, "email_section", return_value=""), \
             mock.patch.object(daily_digest, "email_page", return_value=""), \
             mock.patch.object(daily_digest, "telegram_message", return_value=""), \
             mock.patch.multiple(daily_digest, send_email=mock.Mock(return_value=False), send_telegram=mock.Mock(return_value=False),
                                 send_whatsapp=mock.Mock(return_value=False), EMAIL_ENABLED=True), \
             mock.patch.object(daily_digest, "now_ist", return_value=datetime(2026, 12, 3, 8, 30, tzinfo=IST)):
            daily_digest.run(if_due=True)
        self.assertEqual(daily_digest.last_sent(), "")


if __name__ == "__main__":
    unittest.main()
