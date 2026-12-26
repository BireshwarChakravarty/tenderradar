"""
TenderRadar: TenderDetail.com collector.

TenderDetail aggregates central, state, municipal and PSU portals, including
many that CPPP doesn't carry. Its pages are served as ordinary HTML, so they
are read with plain HTTP requests (no browser), under TenderRadar's own name,
within what robots.txt allows and with a pause between requests:

  1. Listing pages: one per search keyword, collecting notice URLs.
  2. Detail pages:  new notices first, then every stored open tender whose
                    last check is older than REVERIFY_HOURS, oldest first,
                    within MAX_DETAIL_PAGES and CRAWL_BUDGET_MIN per run.

Field extraction lives in page_parser.py so it can be tested offline.
"""
import logging
import random
import re
import ssl
import time
import urllib.error
import urllib.request
import urllib.robotparser
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from config import CRAWL_BUDGET_MIN, KEEP_CLOSED_DAYS, MAX_DETAIL_PAGES, REVERIFY_HOURS
from dates import iso_now, today_ist
from integrity import _hours_since
from models import Tender, tender_id
from page_parser import html_to_text, is_bot_check, parse_detail, ref_from_url
from relevance import SEARCH_KEYWORDS, categorise

log = logging.getLogger("TenderDetail")

BASE = "https://www.tenderdetail.com"
SOURCE = "TenderDetail"
USER_AGENT = "TenderRadar/1.0 (tender monitoring for a communications agency)"
_NOTICE = re.compile(r'href="((?:https://www\.tenderdetail\.com)?/Indian-Tenders/TenderNotice/\d+/[0-9a-f]+)"', re.I)
_CTX = ssl.create_default_context()


class LayoutChanged(RuntimeError):
    """Pages loaded but nothing could be parsed; the site's HTML has changed."""


class SourceBlocked(RuntimeError):
    """The source refused us: a bot check, an HTTP refusal, or robots.txt."""


# Stop after this many refusals with nothing read: requesting more pages
# only wastes the run and adds load the site has said it doesn't want
BLOCKED_STOP_AFTER = 5


@dataclass
class CrawlResult:
    tenders: list[Tender] = field(default_factory=list)
    listed_ids: set[str] = field(default_factory=set)   # every notice seen on a listing page
    pages: int = 0
    seen_rows: int = 0
    unparsed: int = 0
    closed_on_arrival: int = 0
    closed_ids: set[str] = field(default_factory=set)
    backlog: int = 0                                    # notices left for the next run
    blocked: int = 0                                    # pages refused or answered with a bot check


def _pause(lo: float, hi: float) -> None:
    time.sleep(random.uniform(lo, hi))


def fetch(url: str, attempts: int = 2) -> tuple[int, str]:
    """(HTTP status, HTML). Status 0 means the request itself failed."""
    status, body = 0, ""
    for i in range(attempts):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "en-IN,en"})
        try:
            with urllib.request.urlopen(req, timeout=45, context=_CTX) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            status, body = e.code, e.read().decode("utf-8", "replace")
            if e.code in (403, 404, 410, 429):
                return status, body          # an answer, not a glitch: don't ask again
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            log.debug("%s failed: %s", url, e)
        time.sleep(5 * (i + 1))
    return status, body


def refused(status: int, body: str) -> bool:
    """The site said no: a bot check, or 403 / 429."""
    return status in (403, 429) or is_bot_check(html_to_text(body[:60000]))


def robots_allow() -> bool:
    """True when robots.txt lets TenderRadar read listing and notice pages."""
    status, text = fetch(BASE + "/robots.txt")
    if status != 200:
        log.warning("robots.txt not readable (HTTP %s); not crawling", status)
        return False
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(text.splitlines())
    return (rp.can_fetch(USER_AGENT, f"{BASE}/Indian-tender/{SEARCH_KEYWORDS[0]}-tenders")
            and rp.can_fetch(USER_AGENT, f"{BASE}/Indian-Tenders/TenderNotice/1/a"))


def _collect_listing_urls(res: CrawlResult) -> dict[str, str]:
    """{notice_url: keyword} across all search keywords."""
    found: dict[str, str] = {}
    for i, kw in enumerate(SEARCH_KEYWORDS):
        if i:
            _pause(3, 6)
        status, body = fetch(f"{BASE}/Indian-tender/{kw}-tenders")
        res.pages += 1
        if refused(status, body):
            res.blocked += 1
            if res.blocked >= 3 and not found:
                log.warning("Listing pages are being refused; skipping the remaining keywords")
                break
            continue
        links = []
        for href in _NOTICE.findall(body):
            full = href if href.startswith("http") else BASE + href
            if ref_from_url(full) and full not in links:
                links.append(full)
        before = len(found)
        for u in links:
            found.setdefault(u, kw)
        log.info("Listing %-26s HTTP %s %3d links, %3d new", kw, status, len(links), len(found) - before)
    return found


def crawl(store: dict[str, Tender], rejected=frozenset(), full: bool = False,
          budget_min: float | None = None) -> CrawlResult:
    """`rejected`: ids already turned down (excluded, duplicate, closed), never fetched again."""
    res = CrawlResult()
    if not robots_allow():
        raise SourceBlocked("TenderDetail's robots.txt does not allow TenderRadar to read its pages")

    listed = _collect_listing_urls(res)
    if res.blocked and not listed:
        raise SourceBlocked(f"TenderDetail refused {res.blocked} of {res.pages} listing pages "
                            "(bot check or HTTP 403/429), so nothing could be read.")
    loaded = res.pages - res.blocked
    if not listed and loaded >= 3:
        # Every keyword normally lists hundreds of notices. Listing pages that load
        # but list none mean the site is serving something unusual (it did on 23 Dec
        # 2026, and detail pages read then gave false closing dates), so nothing is
        # re-read: tenders keep their last verified dates until those are 36h old.
        raise LayoutChanged(
            f"{loaded} TenderDetail listing pages loaded but listed no notices, so no "
            "pages were re-read this run. If this repeats, update the patterns in "
            "scraper/tenderdetail.py and scraper/page_parser.py.")
    res.listed_ids = {tender_id(ref_from_url(u)) for u in listed}
    res.seen_rows = len(listed)

    new = [(u, k) for u, k in listed.items()
           if (tid := tender_id(ref_from_url(u))) not in store and tid not in rejected]
    # Re-read every open TenderDetail tender we hold (listed today or not),
    # least recently checked first: the site only shows what was re-verified
    today = today_ist().isoformat()
    listed_kw = {tender_id(ref_from_url(u)): k for u, k in listed.items()}
    due = sorted(
        (t for t in store.values()
         if t.source == SOURCE and t.deadline >= today and t.url
         and ((age := _hours_since(t.verified_at)) is None or age >= REVERIFY_HOURS)),
        key=lambda t: t.verified_at)
    # A page read without a closing date (the site sometimes serves pages without
    # one for a while) hides the tender until a read states one again. Re-read
    # those every run while the site still lists them or saw them this week,
    # or a passing glitch would hide an open tender for good.
    week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    undated = [t for t in store.values()
               if t.source == SOURCE and not t.deadline and t.url
               and (t.id in listed_kw or t.last_seen >= week_ago)
               and ((age := _hours_since(t.verified_at)) is None or age >= 1)]
    # A tender past its stored closing date is re-read while the site still
    # lists it (for up to KEEP_CLOSED_DAYS), so an extension is caught: the
    # fresh read replaces the date, and the publish gate decides as usual.
    closed_since = (today_ist() - timedelta(days=KEEP_CLOSED_DAYS)).isoformat()
    expired = sorted(
        (t for t in store.values()
         if t.source == SOURCE and t.url and t.id in listed_kw and closed_since <= t.deadline < today
         and ((age := _hours_since(t.verified_at)) is None or age >= REVERIFY_HOURS)),
        key=lambda t: t.verified_at)
    refresh = [(t.url, listed_kw.get(t.id, "")) for t in undated + due + expired]
    queue = new + refresh
    if not full:
        queue = queue[:MAX_DETAIL_PAGES]
    budget = (budget_min or CRAWL_BUDGET_MIN) * 60
    log.info("%d notices listed: %d new, %d due for re-verification (%d past their closing date "
             "but still listed), fetching up to %d", len(listed), len(new), len(refresh), len(expired), len(queue))

    started = time.monotonic()
    read = 0
    for n, (url, kw) in enumerate(queue, 1):
        if time.monotonic() - started > budget:
            log.warning("Time budget reached after %d pages; the rest wait for the next run", n - 1)
            break
        if n % 25 == 0:
            log.info("  %d / %d detail pages", n, len(queue))
        _pause(2, 4)
        status, body = fetch(url)
        res.pages += 1
        read += 1
        if refused(status, body):
            res.blocked += 1
            if res.blocked >= BLOCKED_STOP_AFTER and not res.tenders:
                log.warning("Source is refusing every page; stopping after %d", n)
                break
            continue
        if status == 404 or status == 410:
            continue                               # notice withdrawn; it ages out of the site
        p = parse_detail(html_to_text(body)) if status == 200 else {}
        if not p.get("title"):
            res.unparsed += 1
            if res.unparsed == 1:
                log.warning("Could not parse %s (HTTP %s), text starts:\n%s", url, status, html_to_text(body)[:500])
            continue
        tid = tender_id(ref_from_url(url))
        if p["closed"] and tid not in store:
            res.closed_on_arrival += 1
            res.closed_ids.add(tid)
            continue
        now = iso_now()
        res.tenders.append(Tender(
            id=tid, ref_no=ref_from_url(url), url=url, title=p["title"], source=SOURCE,
            portal=p["portal"], official_ref=p["official_ref"], authority=p["authority"], location=p["location"],
            state=p["state"], category=categorise(p["title"], kw),
            value_inr=p["value_inr"], emd_inr=p["emd_inr"],
            published=p["published"], deadline=p["deadline"],
            deadline_source=p["deadline_source"],
            first_seen=now, last_seen=now, verified_at=now,
        ))
    res.backlog = max(0, len(new) + len(refresh) - read)

    log.info("Read %d pages: %d tenders parsed, %d closed on arrival, %d unparsed, %d refused",
             res.pages, len(res.tenders), res.closed_on_arrival, res.unparsed, res.blocked)
    if res.blocked and not res.tenders and not res.closed_on_arrival:
        raise SourceBlocked(
            f"TenderDetail refused {res.blocked} of {res.pages} pages (bot check or HTTP 403/429), "
            "so nothing could be read or re-verified. CPPP and GeM carry on; TenderDetail tenders "
            "stay visible until their last check is 36 hours old.")
    # One odd notice is normal (a quiet run may open only a page or two); a
    # layout change shows as several pages read and none understood
    if res.unparsed >= 3 and not res.tenders and not res.closed_on_arrival:
        raise LayoutChanged(
            f"Parsed 0 of {res.unparsed} TenderDetail pages, the page layout has probably "
            "changed. Update the patterns in scraper/page_parser.py.")
    return res
