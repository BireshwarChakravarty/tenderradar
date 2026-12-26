"""Run from the repo root:  python -m unittest discover -s scraper/tests -t scraper"""
import unittest
from datetime import date

from dates import days_until, parse_date, plausible
from page_parser import detect_portal, is_bot_check, parse_detail, parse_money, split_location, to_inr

TODAY = date(2026, 10, 10)

# Text of a detail page as rendered since July 2026 (document.body.innerText)
NEW_LAYOUT = """Indian Tenders
 AI Search
Sales : +91-777 804 8217
Home  ›
Indian Tenders  › Tender #57300001
Media and Publicity
State Government
Closing in 6 days
TDR #57300001
Tender For Hiring Of Public Relations Agency For Department Of Information And Public Relations
Issued by Department Of Information · Lucknow, Uttar Pradesh
Tender Value ₹ 45.50 Lakh
EMD ₹ 91,000
"""

# Text of a detail page in the layout used until June 2026
OLD_LAYOUT = """Indian Tenders
Home  ›  Indian Tenders  › Tender Notice : 55145448
Tender For Providing Outdoor Media Services, Jaipur-Rajasthan
TDR : 55145448
Tender Notice
5 Days Left
Click Here To View Tendering Authority.
 Jaipur , Rajasthan
Tender Brief : Corrigendum : Tender For Providing Outdoor Media Services For All Rajasthan
Document Fees
Refer document
EMD
₹ 2,50,000 /-
Tender Value
₹ 1.25 Crore
Submission Date
15-10-2026
Published Date : 01/10/2026
"""


# Real TenderDetail pages, October 2026 (from the deadline verification run).
# Expired tenders still say "Closing in 0 days"; the header box has the date.
EXPIRED_2019 = """Home  ›
Indian Tenders  › Tender #20524678
Road Transport and Highways
Government Departments
Closing in 0 days
TDR #20524678
Paper and Printing Services, Paper Materials, Paper Products, Stationery
Share
Set Alert
TENDER VALUE
Ref. Documents
Estimated cost
BID SUBMISSION
15 Jun 2019
0 days left
EMD
10000
"""

EXPIRED_2024 = """Closing in 0 days
TDR #45640369
Tender For Request For Proposal For Selection Of Agency For Mass Media Network Platform
TENDER VALUE
21.16 Crore
BID SUBMISSION
29 Oct 2024
0 days left
Corrigendum
Sr No Corrigendum Date Corrigendum Type New Submission Date
1
17-Oct-2024
Final RFP After Prebid
TENDER VALUE 21.16 Crore
LAST DATE
29-10-2024
KEY DATES
PUBLISH DATE
10 Oct 2024
SUBMISSION DATE
29 Oct 2024
"""

# Live tender with a corrigendum table whose first date is the corrigendum's own
LIVE_WITH_CORRIGENDUM = """Closing in 1 days
TDR #57529822
Bids Are invited for Equipment For Establishment Of Police Research Institute
BID SUBMISSION
12 Oct 2026
1 days left
Corrigendum
Sr No Corrigendum Date Corrigendum Type New Submission Date
1
03-Oct-2026
12-Oct-2026
LAST DATE
12-10-2026
KEY DATES
PUBLISH DATE
19 Sep 2026
"""


# Real page, Dec 2026: no date in the header box ("Bid Submission / Ref Document"),
# no countdown, the closing date only in the Tender Timeline, date before label.
TIMELINE_ONLY_DEC_2026 = """Home
Indian Tenders
Tender #59201156
Health and Family Welfare
Government Departments
TDR #59201156
Tender For Maintenance, Up Gradation, Hosting And Technical Support Of The Official Website Of Jkmcl
Issued by Government Departments · Jammu, Jammu And Kashmir
Tender Value
Ref. Documents
Bid Submission
Ref Document
EMD
Ref. Documents
Tender Type
Offline
Tender Timeline
Dec 22, 2026
11:30 IST
Tender Published
Tender notice published.
Completed
Jan 06, 2027
17:00 IST
Bid Submission Deadline
Offline submission at the designated office.
Upcoming · 11 days
Tender Documents
"""


class DateTests(unittest.TestCase):
    def test_formats_are_day_first(self):
        self.assertEqual(parse_date("15-10-2026"), date(2026, 10, 15))
        self.assertEqual(parse_date("05/03/26"), date(2026, 3, 5))
        self.assertEqual(parse_date("14 Oct 2026"), date(2026, 10, 14))
        self.assertEqual(parse_date("14-Oct-2026 05:00 PM"), date(2026, 10, 14))
        self.assertEqual(parse_date("October 14, 2026"), date(2026, 10, 14))
        self.assertEqual(parse_date("2026-10-14"), date(2026, 10, 14))
        self.assertIsNone(parse_date("Refer document"))
        self.assertIsNone(parse_date("31-02-2026"))

    def test_implausible_dates_rejected(self):
        self.assertFalse(plausible(date(2018, 3, 7), TODAY))
        self.assertFalse(plausible(date(2031, 1, 1), TODAY))
        self.assertTrue(plausible(date(2026, 11, 1), TODAY))

    def test_open_through_closing_day(self):
        self.assertEqual(days_until("2026-10-10", TODAY), 0)
        self.assertEqual(days_until("2026-10-09", TODAY), -1)
        self.assertIsNone(days_until("", TODAY))


class PageParserTests(unittest.TestCase):
    def test_new_layout(self):
        p = parse_detail(NEW_LAYOUT, TODAY)
        self.assertEqual(p["title"], "Tender For Hiring Of Public Relations Agency For "
                                     "Department Of Information And Public Relations")
        self.assertEqual(p["deadline"], "2026-10-16")           # from "Closing in 6 days"
        self.assertEqual(p["authority"], "Department Of Information")
        self.assertEqual(p["location"], "Lucknow, Uttar Pradesh")
        self.assertEqual(p["state"], "Uttar Pradesh")
        self.assertEqual(p["value_inr"], 4_550_000)
        self.assertEqual(p["emd_inr"], 91_000)
        self.assertFalse(p["closed"])

    def test_old_layout(self):
        p = parse_detail(OLD_LAYOUT, TODAY)
        self.assertEqual(p["title"], "Tender For Providing Outdoor Media Services For All Rajasthan")
        self.assertEqual(p["deadline"], "2026-10-15")           # labelled date wins over countdown
        self.assertEqual(p["published"], "2026-10-01")
        self.assertEqual(p["state"], "Rajasthan")
        self.assertEqual(p["value_inr"], 12_500_000)
        self.assertEqual(p["emd_inr"], 250_000)

    def test_past_labelled_date_loses_to_live_countdown(self):
        # Seen on the July 2026 layout: the label picked up an unrelated, past date
        text = NEW_LAYOUT + "Due Date 08-09-2026\n"
        self.assertEqual(parse_detail(text, TODAY)["deadline"], "2026-10-16")

    def test_expired_page_is_closed(self):
        text = OLD_LAYOUT.replace("5 Days Left", "Expired").replace("15-10-2026", "01-10-2026")
        p = parse_detail(text, TODAY)
        self.assertTrue(p["closed"])
        self.assertEqual(p["deadline"], "2026-10-01")

    def test_no_deadline_is_left_empty(self):
        text = NEW_LAYOUT.replace("Closing in 6 days\n", "")
        self.assertEqual(parse_detail(text, TODAY)["deadline"], "")

    def test_expired_tender_with_zero_countdown_is_closed(self):
        # "Closing in 0 days" on a 2019 tender used to read as "closes today"
        today = date(2026, 10, 11)
        p = parse_detail(EXPIRED_2019, today)
        self.assertEqual(p["deadline"], "2019-06-15")
        self.assertTrue(p["closed"])
        p = parse_detail(EXPIRED_2024, today)
        self.assertEqual(p["deadline"], "2024-10-29")
        self.assertTrue(p["closed"])

    def test_header_date_beats_corrigendum_table(self):
        p = parse_detail(LIVE_WITH_CORRIGENDUM, date(2026, 10, 11))
        self.assertEqual(p["deadline"], "2026-10-12")
        self.assertEqual(p["published"], "2026-09-19")
        self.assertFalse(p["closed"])

    def test_timeline_date_when_the_header_has_none(self):
        p = parse_detail(TIMELINE_ONLY_DEC_2026, date(2026, 12, 26))
        self.assertEqual((p["deadline"], p["deadline_source"]), ("2027-01-06", "stated"))
        self.assertFalse(p["closed"])

    def test_timeline_takes_the_latest_deadline(self):
        extended = TIMELINE_ONLY_DEC_2026.replace(
            "Tender Documents", "Jan 13, 2027\n17:00 IST\nBid Submission Deadline (Extended)\nCorrigendum 1.\nTender Documents")
        p = parse_detail(extended, date(2026, 12, 26))
        self.assertEqual(p["deadline"], "2027-01-13")

    def test_timeline_opening_date_is_not_a_deadline(self):
        text = TIMELINE_ONLY_DEC_2026.replace("Bid Submission Deadline", "Bid Opening Date")
        p = parse_detail(text, date(2026, 12, 26))
        self.assertEqual(p["deadline"], "")

    def test_header_label_does_not_borrow_a_timeline_date(self):
        # "Bid Submission Deadline" with a short note must not read the next entry's date
        text = ("TDR #58917375\nTender For Selection Of Agency For Integrated Communication\n"
                "Tender Timeline\nDec 31, 2026\n17:00 IST\nBid Submission Deadline\nOnline.\n"
                "Jan 02, 2027\nBid Opening Date\n")
        p = parse_detail(text, date(2026, 12, 26))
        self.assertEqual(p["deadline"], "2026-12-31")

    def test_countdown_away_from_the_tender_is_ignored(self):
        # 23 Dec 2026: a countdown that was not the tender's gave 21 tenders 31 Dec
        text = NEW_LAYOUT.replace("Closing in 6 days\n", "") + "Year-end plans\nOffer closing in 8 days\n8 Days Left\n"
        p = parse_detail(text, TODAY)
        self.assertEqual((p["deadline"], p["deadline_source"]), ("", ""))

    def test_countdown_beside_the_tender_number_is_read_as_countdown(self):
        p = parse_detail(NEW_LAYOUT, TODAY)
        self.assertEqual((p["deadline"], p["deadline_source"]), ("2026-10-16", "countdown"))

    def test_zero_countdown_without_a_date_is_unknown(self):
        text = NEW_LAYOUT.replace("Closing in 6 days", "Closing in 0 days")
        p = parse_detail(text, TODAY)
        self.assertEqual(p["deadline"], "")
        self.assertFalse(p["closed"])

    def test_closes_today_when_the_page_says_today(self):
        text = EXPIRED_2019.replace("15 Jun 2019", "10 Oct 2026")
        p = parse_detail(text, TODAY)
        self.assertEqual(p["deadline"], "2026-10-10")
        self.assertFalse(p["closed"])

    def test_future_published_date_is_dropped(self):
        text = LIVE_WITH_CORRIGENDUM.replace("19 Sep 2026", "19 Sep 2027")
        self.assertEqual(parse_detail(text, date(2026, 10, 11))["published"], "")

    def test_bot_check_page_is_recognised(self):
        # Served by TenderDetail on 14 October 2026 instead of tender pages
        page = ("www.tenderdetail.com\nPerforming security verification\n\nThis website uses a security "
                "service to protect against malicious bots. This page is displayed while the website "
                "verifies you are not a bot.\n\nRay ID: a4a6f8eadc866bb6\nPerformance and Security by Cloudflare")
        self.assertTrue(is_bot_check(page))
        self.assertEqual(parse_detail(page, TODAY).get("title", ""), "")

    def test_real_pages_are_not_bot_checks(self):
        for page in (NEW_LAYOUT, OLD_LAYOUT, EXPIRED_2019, LIVE_WITH_CORRIGENDUM):
            self.assertFalse(is_bot_check(page))

    def test_gem_not_matched_inside_management(self):
        self.assertEqual(detect_portal("TENDER FOR SOCIAL MEDIA MANAGEMENT AGENCY"), "")
        self.assertEqual(parse_detail(NEW_LAYOUT + "Bid No: GEM/2026/B/123\n", TODAY)["portal"], "GeM")

    def test_money(self):
        self.assertEqual(to_inr("2.5", "Crore"), 25_000_000)
        self.assertEqual(to_inr("12,34,567", None), 1_234_567)
        self.assertIsNone(to_inr("24", None))                      # "Apr. 24" style mis-reads
        self.assertEqual(parse_money("Tender Value\nRefer document\nEMD\nRefer document"),
                         {"value_inr": None, "emd_inr": None})

    def test_location(self):
        self.assertEqual(split_location(" Jaipur , Rajasthan"), ("Jaipur, Rajasthan", "Rajasthan"))
        self.assertEqual(split_location("New Delhi"), ("New Delhi", "Delhi"))
        self.assertEqual(split_location("jalandhar, Punjab"), ("Jalandhar, Punjab", "Punjab"))
        self.assertEqual(split_location("Delhi, Delhi"), ("Delhi", "Delhi"))
        self.assertEqual(split_location("multi state, Multi State"), ("Multi State", ""))



# The page structure TenderDetail served on 30 Nov 2026, read as HTML (no browser)
HTML_NOV_2026 = """<html><head><script>var x = "Closing in 99 days";</script>
<style>.dh-h1{color:red}</style></head><body>
<div class="dh-meta-top"><span class="dh-badge cyan">Information and Broadcasting</span>
  <span class="dh-badge">Local Bodies</span> <span class="dh-badge orange">Closing in 8 days</span>
  <span class="dh-tid">TDR #58341523</span></div>
<h1 class="dh-h1">Request For Proposal (RFP) For The Selection Of A Public Relations (PR) Agency For Bihar Samvad Samiti</h1>
<div class="dh-authority"><span>Issued by <strong>Local Bodies</strong> &middot; Chamber, Bihar</span></div>
<div class="ks-cell"><div class="ks-lbl">Tender Value</div><div class="ks-val">Ref. Documents</div><div class="ks-sub">Estimated cost</div></div>
<div class="ks-cell"><div class="ks-lbl">Bid Submission</div><div class="ks-val orange">
   08 Dec 2026 </div><div class="ks-sub">8 days left</div></div>
<div class="ks-cell"><div class="ks-lbl">EMD</div><div class="ks-val">5 Lakhs</div></div>
<div class="ai-sum-sec-hd">Authority</div><div class="ai-sum-row"><span class="ai-sum-lbl">Authority Name</span>
  <span class="ai-sum-val">Department Of Information And Public Relations</span></div>
<div class="ai-sum-row"><span class="ai-sum-lbl">Publish Date</span><span class="ai-sum-val">02 Nov 2026</span></div>
<div class="ai-sum-row"><span class="ai-sum-lbl">Tender No</span><span class="ai-sum-val">IPRD_PR_210951/26-27</span></div>
</body></html>"""


class HtmlPageTests(unittest.TestCase):
    def test_html_page_parses_without_a_browser(self):
        from datetime import date
        from page_parser import html_to_text, parse_detail
        text = html_to_text(HTML_NOV_2026)
        self.assertNotIn("99 days", text)          # scripts are not page text
        p = parse_detail(text, date(2026, 11, 30))
        self.assertTrue(p["title"].startswith("Request For Proposal (RFP) For The Selection Of A Public Relations"))
        self.assertEqual((p["deadline"], p["deadline_source"], p["published"]), ("2026-12-08", "stated", "2026-11-02"))
        self.assertEqual(p["authority"], "Department Of Information And Public Relations")
        self.assertEqual((p["location"], p["state"]), ("Chamber, Bihar", "Bihar"))
        self.assertEqual((p["emd_inr"], p["value_inr"]), (500000, None))
        self.assertEqual(p["official_ref"], "IPRD_PR_210951/26-27")
        self.assertFalse(p["closed"])

    def test_sector_label_is_not_taken_as_the_authority(self):
        from page_parser import html_to_text, parse_where
        page = HTML_NOV_2026.replace("Department Of Information And Public Relations", "Local Bodies")
        self.assertEqual(parse_where(html_to_text(page))["authority"], "")


class OfficialRefTests(unittest.TestCase):
    def test_gem_bid_number_marks_the_portal(self):
        from page_parser import html_to_text, parse_detail
        page = HTML_NOV_2026.replace("IPRD_PR_210951/26-27", "GEM/2026/B/8314984")
        p = parse_detail(html_to_text(page), date(2026, 11, 30))
        self.assertEqual((p["official_ref"], p["portal"]), ("GEM/2026/B/8314984", "GeM"))

    def test_prompts_and_labels_are_not_references(self):
        from page_parser import parse_official_ref
        for value in ("Click here to view tender id", "Ref. Documents", "Not Available"):
            self.assertEqual(parse_official_ref(f"Tender No\n{value}\n"), "", value)
        self.assertEqual(parse_official_ref("Tender No\n126/F/apdu/reg\n"), "126/F/apdu/reg")

if __name__ == "__main__":
    unittest.main()
