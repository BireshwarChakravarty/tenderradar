"""TenderDetail collector: listing to detail pages over plain HTTP (requests mocked)."""
import unittest
from datetime import date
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
        self.assertEqual(t.official_ref, "IPRD_PR_210951/26-27")
        self.assertTrue(t.url.startswith("https://www.tenderdetail.com/Indian-Tenders/TenderNotice/58341523/"))

    def test_tender_that_lost_its_date_is_read_again(self):
        from models import Tender
        url = "https://www.tenderdetail.com/Indian-Tenders/TenderNotice/58341523/c209d95d216462c9a0c08778b7335c97"
        stuck = Tender(id="td-58341523", ref_no="58341523", url=url, title="PR agency", source="TenderDetail",
                       deadline="", verified_at="2026-11-29T10:00:00Z", last_seen="2026-11-29T10:00:00Z", score=8.0)
        with mock.patch("tenderdetail.fetch", side_effect=site()) as f, \
             mock.patch("page_parser.today_ist", return_value=__import__("datetime").date(2026, 11, 30)):
            res = tenderdetail.crawl({stuck.id: stuck}, {})
        self.assertTrue(any(c.args[0] == url for c in f.call_args_list))
        self.assertEqual([(t.id, t.deadline) for t in res.tenders], [("td-58341523", "2026-12-08")])

    def test_listings_with_no_notices_stop_the_run_before_any_reread(self):
        from models import Tender
        url = "https://www.tenderdetail.com/Indian-Tenders/TenderNotice/58341523/c209d95d216462c9a0c08778b7335c97"
        due = Tender(id="td-58341523", ref_no="58341523", url=url, title="PR agency", source="TenderDetail",
                     deadline="2026-12-08", deadline_source="stated", verified_at="2026-11-28T10:00:00Z")
        with mock.patch("tenderdetail.fetch", side_effect=site(listing="<html><body>No results</body></html>")) as f:
            with self.assertRaises(tenderdetail.LayoutChanged):
                tenderdetail.crawl({due.id: due}, {})
        self.assertFalse(any("/TenderNotice/" in c.args[0] for c in f.call_args_list))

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


class ExtensionTests(unittest.TestCase):
    """A tender past its stored closing date is re-read while it is still listed, so extensions are caught."""
    URL = "https://www.tenderdetail.com/Indian-Tenders/TenderNotice/58341523/c209d95d216462c9a0c08778b7335c97"
    TODAY = date(2026, 11, 30)

    def setUp(self):
        for target in ("tenderdetail.today_ist", "page_parser.today_ist"):
            p = mock.patch(target, return_value=self.TODAY)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch("tenderdetail._pause")
        p.start()
        self.addCleanup(p.stop)

    def stored(self, deadline="2026-11-25", verified="2026-11-24T05:00:00Z"):
        from models import Tender
        return Tender(id="td-58341523", ref_no="58341523", url=self.URL, title="Request For Proposal For PR Agency",
                      source="TenderDetail", deadline=deadline, deadline_source="stated", published="2026-11-02",
                      verified_at=verified, first_seen="2026-11-04T08:00:00Z", last_seen="2026-11-29T08:00:00Z",
                      score=8.0, recommendation="Bid", kind="services")

    def crawl(self, store, listing=LISTING, detail=HTML_NOV_2026):
        with mock.patch("tenderdetail.fetch", side_effect=site(listing=listing, detail=detail)) as f:
            res = tenderdetail.crawl(store, {})
        return res, any(c.args[0] == self.URL for c in f.call_args_list)

    def test_extension_is_picked_up_and_the_tender_can_be_published_again(self):
        from integrity import blockers
        from store import merge
        t = self.stored()
        self.assertIn("closed", blockers(t, self.TODAY))
        store = {t.id: t}
        res, fetched = self.crawl(store)
        self.assertTrue(fetched)
        merge(store, res.tenders)
        self.assertEqual((store[t.id].deadline, store[t.id].deadline_source), ("2026-12-08", "stated"))
        self.assertEqual(blockers(store[t.id], self.TODAY), [])

    def test_no_extension_keeps_it_hidden(self):
        from integrity import blockers
        from store import merge
        same = HTML_NOV_2026.replace("Closing in 8 days", "Closing in 0 days").replace("08 Dec 2026", "25 Nov 2026") \
                            .replace("8 days left", "0 days left")
        t = self.stored()
        store = {t.id: t}
        res, fetched = self.crawl(store, detail=same)
        self.assertTrue(fetched)
        merge(store, res.tenders)
        self.assertEqual(store[t.id].deadline, "2026-11-25")
        self.assertIn("closed", blockers(store[t.id], self.TODAY))

    def test_not_read_again_when_no_longer_listed(self):
        t = self.stored()
        other = LISTING.replace("58341523", "58341599")
        _, fetched = self.crawl({t.id: t}, listing=other)
        self.assertFalse(fetched)

    def test_not_read_again_long_after_closing(self):
        t = self.stored(deadline="2026-10-15")          # more than KEEP_CLOSED_DAYS (30) before today
        _, fetched = self.crawl({t.id: t})
        self.assertFalse(fetched)

    def test_not_read_again_within_the_recheck_window(self):
        from datetime import datetime, timezone
        recent = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        t = self.stored(verified=recent)
        _, fetched = self.crawl({t.id: t})
        self.assertFalse(fetched)

    def test_a_known_tender_gains_its_official_reference_on_the_next_read(self):
        from store import merge
        t = self.stored(deadline="2026-12-08")
        t.official_ref = ""
        t.verified_at = "2026-11-28T05:00:00Z"
        store = {t.id: t}
        res, fetched = self.crawl(store)
        self.assertTrue(fetched)
        merge(store, res.tenders)
        self.assertEqual(store[t.id].official_ref, "IPRD_PR_210951/26-27")


if __name__ == "__main__":
    unittest.main()
