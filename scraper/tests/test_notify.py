"""Telegram and WhatsApp messages: safe lengths, recipients and request shape (HTTP mocked)."""
import io
import json
import re
import unittest
from unittest import mock

import notify
from models import Tender


def _t(i, **kw) -> Tender:
    t = Tender(id=f"cppp-{i}", ref_no=str(i), url="https://eprocure.gov.in/cppp/", source="CPPP",
               title=f"Hiring of a PR agency <for> the {i}th campaign & outreach " + "x" * 80,
               headline=f"PR agency for campaign {i} & outreach", deadline="2026-12-08", score=8.5,
               recommendation="Bid", authority="Department of Information & Public Relations", location="Patna, Bihar")
    for k, v in kw.items():
        setattr(t, k, v)
    return t


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TelegramTests(unittest.TestCase):
    def test_long_messages_keep_whole_lines_and_valid_markup(self):
        many = [_t(i, headline="H & " + "y" * 300) for i in range(40)]
        text = notify.telegram_message("🔔 40 new tenders", [("Closing", many), ("New", many)], limit=40)
        self.assertLessEqual(len(text), notify.TELEGRAM_LIMIT)
        self.assertIn("more</i>", text)
        for tag in ("b", "a", "i"):
            self.assertEqual(len(re.findall(f"<{tag}[ >]", text)), text.count(f"</{tag}>"), tag)

    def test_sends_to_every_chat_and_reports_partial_success(self):
        calls = []

        def fake(req, timeout=0):
            calls.append(dict(x.split("=", 1) for x in req.data.decode().split("&")))
            return _Resp(json.dumps({"ok": len(calls) == 1}).encode())
        with mock.patch.multiple(notify, TELEGRAM_ENABLED=True, TELEGRAM_BOT_TOKEN="t",
                                 TELEGRAM_CHAT_ID="-1001, 42", DASHBOARD_URL="https://x.test/"), \
             mock.patch("urllib.request.urlopen", side_effect=fake):
            self.assertTrue(notify.send_telegram("<b>hi</b>"))
        self.assertEqual([c["chat_id"] for c in calls], ["-1001", "42"])
        self.assertIn("inline_keyboard", calls[0]["reply_markup"].replace("%22", '"').replace("%3A", ":"))


class WhatsAppTests(unittest.TestCase):
    def test_recipients(self):
        self.assertEqual(notify.whatsapp_recipients(" +91 98123 45678, group:ABC123 ,,919000000001"),
                         [("individual", "919812345678"), ("group", "ABC123"), ("individual", "919000000001")])

    def test_brief_is_one_line_and_bounded(self):
        brief = notify.whatsapp_brief([("", [_t(i) for i in range(12)])])
        self.assertNotIn("\n", brief)
        self.assertLessEqual(len(brief), notify.WA_PARAM_LIMIT)
        self.assertTrue(brief.startswith("1) PR agency for campaign 0 & outreach: fit 8.5 Bid"))
        self.assertIn("Plus 7 more.", brief)

    def test_request_shape_for_individuals_and_groups(self):
        sent = []

        def fake(req, timeout=0):
            sent.append((req.full_url, req.headers.get("Authorization"), json.loads(req.data)))
            return _Resp(json.dumps({"messages": [{"id": "wamid.1"}]}).encode())
        with mock.patch.multiple(notify, WHATSAPP_ENABLED=True, WHATSAPP_TOKEN="tok", WHATSAPP_PHONE_NUMBER_ID="555",
                                 WHATSAPP_TO="919812345678,group:G1", WHATSAPP_TEMPLATE="tenderradar_alert",
                                 WHATSAPP_API="https://graph.test/v27.0", DASHBOARD_URL="https://x.test/"), \
             mock.patch("urllib.request.urlopen", side_effect=fake):
            self.assertTrue(notify.send_whatsapp("2 new tenders worth a look", [("", [_t(1), _t(2)])]))
        self.assertEqual([s[0] for s in sent], ["https://graph.test/v27.0/555/messages"] * 2)
        self.assertEqual(sent[0][1], "Bearer tok")
        a, b = sent[0][2], sent[1][2]
        self.assertEqual((a["recipient_type"], a["to"], b["recipient_type"], b["to"]), ("individual", "919812345678", "group", "G1"))
        self.assertEqual(a["template"]["name"], "tenderradar_alert")
        params = [p["text"] for p in a["template"]["components"][0]["parameters"]]
        self.assertEqual(params[0], "2 new tenders worth a look")
        self.assertEqual(params[2], "https://x.test/")
        self.assertTrue(all("\n" not in p for p in params))

    def test_rejection_is_reported_not_raised(self):
        import urllib.error
        err = urllib.error.HTTPError("u", 400, "bad", {}, io.BytesIO(b'{"error":{"message":"Template name does not exist"}}'))
        with mock.patch.multiple(notify, WHATSAPP_ENABLED=True, WHATSAPP_TOKEN="t", WHATSAPP_PHONE_NUMBER_ID="5",
                                 WHATSAPP_TO="919812345678"), \
             mock.patch("urllib.request.urlopen", side_effect=err), self.assertLogs("Notify", "ERROR") as logs:
            self.assertFalse(notify.send_whatsapp("x", [("", [_t(1)])]))
        self.assertIn("Template name does not exist", logs.output[0])
        self.assertNotIn("98123", logs.output[0])     # numbers are masked in the public log

    def test_not_configured_is_a_no_op(self):
        with mock.patch.object(notify, "WHATSAPP_ENABLED", False), mock.patch("urllib.request.urlopen") as u:
            self.assertFalse(notify.send_whatsapp("x", []))
        u.assert_not_called()


if __name__ == "__main__":
    unittest.main()
