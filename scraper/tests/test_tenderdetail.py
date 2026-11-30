"""TenderDetail collector: listing to detail pages over plain HTTP (requests mocked)."""
import unittest
from unittest import mock

import tenderdetail
from tests.test_parsing import HTML_NOV_2026

ROBOTS = "User-agent: *\nAllow: /\n"
LISTING = ('<a href="/Indian-Tenders/TenderNotice/58341523/c209d95d216462c9a0c08778b7335c97">PR agency</a>'
           '<a href="/Indian-Tenders/TenderNotice/58341523/c209d95d216462c9a0c08778b7335c97">again</a>')
BOT_CHECK = "<html><title>Just a moment...</title><body>Performing security verification</body></html>"


def site(listing=LISTING, detail=HTML_NOV_2026, robots=ROBOTS, status=200):
    def fetch(url, attempts=2):
        if url.endswith("/robots.txt"):
            return 200, robots
        if "/Indian-tender/" in url:
            return status, listing
        return status, detail
    return fetch


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.patches = [mock.patch("tenderdetail._pause"), mock.patch("tenderdetail.today_ist")]
        for p in self.patches:
            p.start()
        from datetime import date
        tenderdetail.today_ist.return_value = date(2026, 11, 30)
        self.addCleanup(lambda: [p.stop() for p in self.patches])

    def test_listing_then_detail(self):
        with mock.patch("tenderdetail.fetch", side_effect=site()), \
             mock.patch("page_parser.today_ist", return_value=__import__("datetime").date(2026, 11, 30)):
            res = tenderdetail.crawl({}, {})
        self.assertEqual(res.listed_ids, {"td-58341523"})
        self.assertEqual(len(res.tenders), 1)
        t = res.tenders[0]
        self.assertEqual((t.id, t.ref_no, t.source, t.deadline), ("td-58341523", "58341523", "TenderDetail", "2026-12-08"))
        self.assertEqual(t.authority, "Department Of Information And Public Relations")
        self.assertTrue(t.url.startswith("https://www.tenderdetail.com/Indian-Tenders/TenderNotice/58341523/"))

    def test_rejected_notices_are_not_fetched(self):
        with mock.patch("tenderdetail.fetch", side_effect=site()) as f:
            res = tenderdetail.crawl({}, {"td-58341523": "2026-11-29"})
        self.assertEqual(res.tenders, [])
        self.assertFalse(any("TenderNotice" in c.args[0] for c in f.call_args_list))

    def test_bot_check_raises_and_stops_early(self):
        with mock.patch("tenderdetail.fetch", side_effect=site(listing=BOT_CHECK)) as f:
            with self.assertRaises(tenderdetail.SourceBlocked):
                tenderdetail.crawl({}, {})
        self.assertLessEqual(f.call_count, 4)      # robots.txt + three refused listings

    def test_http_403_counts_as_refused(self):
        with mock.patch("tenderdetail.fetch", side_effect=site(status=403)):
            with self.assertRaises(tenderdetail.SourceBlocked):
                tenderdetail.crawl({}, {})

    def test_robots_disallow_means_no_crawl(self):
        with mock.patch("tenderdetail.fetch", side_effect=site(robots="User-agent: *\nDisallow: /\n")) as f:
            with self.assertRaises(tenderdetail.SourceBlocked):
                tenderdetail.crawl({}, {})
        self.assertEqual(f.call_count, 1)


if __name__ == "__main__":
    unittest.main()
