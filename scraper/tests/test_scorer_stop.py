"""The scorer stops at the first account-level error instead of trying every tender."""
import unittest
from unittest import mock

import anthropic

import ai_scorer
from models import Tender


def _err(cls, status, msg):
    """An SDK error carrying `msg`, without a real HTTP response behind it."""
    e = cls.__new__(cls)
    Exception.__init__(e, msg)
    e.message, e.status_code = msg, status
    return e


class ScorerStopTests(unittest.TestCase):
    def _run(self, exc):
        client = mock.Mock()
        client.messages.parse.side_effect = exc
        ts = [Tender(id=f"td-{i}", ref_no=str(i), url=f"https://www.tenderdetail.com/Indian-Tenders/TenderNotice/{i}/a", title=f"PR agency {i}", deadline="2026-12-20") for i in range(5)]
        with mock.patch.object(ai_scorer, "_client", return_value=client):
            done = ai_scorer.score(ts)
        return done, client.messages.parse.call_count

    def test_out_of_credit_stops_at_once(self):
        done, calls = self._run(_err(anthropic.BadRequestError, 400, "Your credit balance is too low to access the Anthropic API."))
        self.assertEqual((done, calls), (0, 1))
        self.assertIn("run out of credit", ai_scorer.problem)

    def test_a_one_off_error_moves_on(self):
        done, calls = self._run(_err(anthropic.BadRequestError, 400, "prompt is too long"))
        self.assertEqual((done, calls), (0, 5))
        self.assertEqual(ai_scorer.problem, "")


if __name__ == "__main__":
    unittest.main()
