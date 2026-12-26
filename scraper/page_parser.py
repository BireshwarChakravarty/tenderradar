"""
TenderRadar: TenderDetail.com page parser.

Pure functions over a detail page's visible text (html_to_text of the HTML,
or a browser's document.body.innerText), so they can be tested offline.
Handles both page layouts:

  before July 2026   "TDR : 55145448 / Tender Notice / 3 Days Left / Jaipur , Rajasthan /
                      Tender Brief : <title> / … Submission Date …"
  since July 2026    "Closing in 13 days / TDR #57185957 / <title> /
                      Issued by <sector> · <city>, <state> / … / Authority Name / <buyer>"
"""
import html
import re
from datetime import date, timedelta

from dates import parse_date, plausible, to_str, today_ist

STATES = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa",
    "Gujarat", "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala",
    "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland",
    "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura",
    "Uttar Pradesh", "Uttarakhand", "West Bengal",
    "Andaman And Nicobar Islands", "Chandigarh", "Dadra And Nagar Haveli And Daman And Diu",
    "Delhi", "Jammu And Kashmir", "Ladakh", "Lakshadweep", "Puducherry",
]
_STATE_ALIASES = {"new delhi": "Delhi", "orissa": "Odisha", "pondicherry": "Puducherry",
                  "jammu & kashmir": "Jammu And Kashmir", "uttaranchal": "Uttarakhand"}
_STATE_LOOKUP = {s.lower(): s for s in STATES} | _STATE_ALIASES

# ── Title ─────────────────────────────────────────────────────────────
_TITLE_PATTERNS = [
    # Old layout: "Tender Brief : [Corrigendum :] <title>"
    re.compile(r"Tender Brief\s*[:\-]\s*(?:Corrigendum\s*[:\-]\s*)?([A-Za-z][^\n]{20,400})", re.I),
    re.compile(r"(?:Subject|Title|Brief)\s*[:\-]\s*([A-Za-z][^\n]{20,400})", re.I),
    # New layout: the title is the line right after "TDR #<id>"
    re.compile(r"TDR\s*[#:]\s*\d+\s*\n\s*([A-Za-z][^\n]{20,400})", re.I),
]

# ── Dates ─────────────────────────────────────────────────────────────
_COUNTDOWN = re.compile(
    r"Closing (?:in (\d+) days?|(today)|(tomorrow))|\b(\d+) Days? Left\b|\b(Last Day)\b", re.I)
_CLOSED = re.compile(r"^\s*(?:Expired|Closed|Tender Closed)\s*$", re.I | re.M)
_DEADLINE_LABEL = re.compile(
    r"(?:Bid\s+)?Submission\s+(?:End\s+|Last\s+|Closing\s+)?Date"
    r"|Last\s+Date(?:\s+(?:of|for))?(?:\s+Bid)?(?:\s+Submission)?"
    r"|Bid\s+(?:End|Closing)\s+Date|Closing\s+Date|Due\s+Date", re.I)
_PUBLISHED_LABEL = re.compile(
    r"Publish(?:ed|ing)?(?:\s+(?:Date|On))?|Posted\s+On|Release\s+Date|Tender\s+Date", re.I)

# ── Money ─────────────────────────────────────────────────────────────
_AMOUNT = r"(?:₹|Rs\.?|INR)?[ \t]*\n?[ \t]*(?:₹|Rs\.?|INR)?[ \t]*([\d,]+(?:\.\d+)?)[ \t]*(?:/-)?[ \t]*(crores?|cr\b\.?|lakhs?|lacs?|lakh)?"
_VALUE = re.compile(
    r"(?:Tender\s+Value|Estimated\s+(?:Cost|Value)|Contract\s+Value|Project\s+Cost)\s*[:\-]?[ \t]*" + _AMOUNT, re.I)
_EMD = re.compile(r"\bEMD\b(?:\s+Amount)?\s*[:\-]?[ \t]*" + _AMOUNT, re.I)

# ── Where ─────────────────────────────────────────────────────────────
# "Authority Name" (the buyer) is on every page since late 2026; "Issued by"
# usually only names a sector there
_AUTHORITY_NAME = re.compile(r"^\s*Authority Name\s*:?\s*\n\s*([^\n]{3,200})", re.I | re.M)
_ISSUED_BY = re.compile(r"Issued by\s+([^\n·]+?)\s*·\s*([^\n]+)", re.I)
_OLD_LOCATION = re.compile(r"View Tendering Authority\.?\s*\n\s*([^\n]{3,80})", re.I)
# TenderDetail's "Issued by" often names a sector, not the buyer
_SECTOR_LABEL = re.compile(
    r"^(?:government departments?|statutory bodies|boards?\s*/\s*undertakings|cooperatives?|local bodies"
    r"|private organi[sz]ations?|autonomous bodies|central government|state government|public sector"
    r"|banks?\b|educational institutions?|research institutes?)", re.I)


# The official reference ("Tender No" in TenderDetail's summary): a GeM bid
# number such as GEM/2026/B/8314984, or the buyer's own reference number
_TENDER_NO = re.compile(r"^\s*Tender\s+No\.?\s*:?\s*\n\s*([^\n]{3,80})", re.I | re.M)


def parse_official_ref(text: str) -> str:
    m = _TENDER_NO.search(text or "")
    if not m:
        return ""
    ref = _clean(m.group(1))
    # a value, not another label or a sign-up prompt
    if not re.search(r"\d", ref) or re.search(r"click|view|login|register|not available", ref, re.I):
        return ""
    return ref[:80]


# A bot-protection interstitial (Cloudflare and similar) served instead of the page
_BOT_CHECK = re.compile(
    r"Performing security verification|verifies you are not a bot|Verify you are human"
    r"|Checking (?:if the site connection is secure|your browser)|Attention Required!.{0,20}Cloudflare"
    r"|Just a moment\.\.\.", re.I)


def is_bot_check(text: str) -> bool:
    """True when the source showed a bot check instead of the tender page."""
    return bool(_BOT_CHECK.search((text or "")[:3000]))


def is_sector_label(s: str) -> bool:
    return bool(_SECTOR_LABEL.match((s or "").strip()))


_BLOCK_END = re.compile(r"<(?:br|/p|/div|/li|/tr|/h\d|/td|/th|/span|/a|/label|/dt|/dd|/section)\b[^>]*>", re.I)


def html_to_text(page_html: str) -> str:
    """A page's visible text, one block per line, roughly as a browser's innerText."""
    h = re.sub(r"<(script|style|noscript|svg|template)\b.*?</\1\s*>", " ", page_html or "", flags=re.S | re.I)
    h = re.sub(r"<!--.*?-->", " ", h, flags=re.S)
    h = _BLOCK_END.sub("\n", h)
    t = html.unescape(re.sub(r"<[^>]+>", " ", h))
    lines = (re.sub(r"[ \t\r\f\v\xa0]+", " ", ln).strip() for ln in t.splitlines())
    return "\n".join(ln for ln in lines if ln)


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(s or "")).strip(" .,-:")


def parse_title(text: str) -> str:
    for rx in _TITLE_PATTERNS:
        m = rx.search(text)
        if m:
            t = _clean(m.group(1))
            if len(t) > 15:
                return t[:300]
    return ""


def _labelled_date(text: str, label: re.Pattern) -> date | None:
    """Date within the 40 characters after the first label that has one."""
    for m in label.finditer(text):
        d = parse_date(text[m.end():m.end() + 40])
        if d and plausible(d):
            return d
    return None


# Deadline labels, most reliable first. Every TenderDetail page has a header
# box "BID SUBMISSION 15 Jun 2019" and most a summary "LAST DATE 15-06-2019";
# other labels (including corrigendum tables, whose first date is the
# corrigendum's own date) are only a fallback.
_HEADER_DEADLINE = re.compile(r"\bBid\s+Submission\b(?!\s+(?:Start|Opening|Open|Deadline)\b)", re.I)
_LAST_DATE = re.compile(r"\bLast\s+Date\b", re.I)
# Since December 2026 the "Tender Timeline" puts the date BEFORE its label:
#   "Jan 06, 2027 / 17:00 IST / Bid Submission Deadline / <note> / Upcoming · 11 days"
# and some pages show only this (the header box reads "Bid Submission / Ref Document").
_TIMELINE_DEADLINE = re.compile(
    r"^[ \t]*([A-Za-z]{3,9}\.?[ \t]+\d{1,2},?[ \t]+\d{4}|\d{1,2}[ \t-]+[A-Za-z]{3,9}[ \t,-]+\d{4})[ \t]*\n"
    r"(?:[ \t]*\d{1,2}:\d{2}[^\n]{0,12}\n)?"
    r"[ \t]*(?:Bid\s+Submission\s+(?:Deadline|End(?:\s+Date)?|Closing(?:\s+Date)?)|Submission\s+Deadline"
    r"|Last\s+Date(?:\s+(?:of|for)\s+(?:Bid\s+)?Submission)?)(?:[ \t]*\([^)\n]{0,30}\))?[ \t]*$",
    re.I | re.M)
# A countdown counts only where it belongs to this tender: beside its "TDR #<id>"
# (header "Closing in 13 days / TDR #57185957", old layout "TDR : 551 / Tender
# Notice / 3 Days Left"). On 23 Dec 2026 pages carried a countdown that was not
# the tender's, and every tender read that day got the same false closing date.
_TDR = re.compile(r"\bTDR\s*[#:]\s*\d{5,}", re.I)
_COUNTDOWN_NEAR_TDR = 60


def _stated_date(text: str, label: re.Pattern, today: date) -> date | None:
    """Date right after `label`, even if long past (an old date means the tender is closed)."""
    for m in label.finditer(text):
        d = parse_date(text[m.end():m.end() + 40])
        if d and date(2000, 1, 1) <= d <= today + timedelta(days=2 * 365):
            return d
    return None


def _timeline_date(text: str, today: date) -> date | None:
    """Latest "Bid Submission Deadline" in the Tender Timeline (an extension is listed after the original)."""
    found = [d for m in _TIMELINE_DEADLINE.finditer(text)
             if (d := parse_date(m.group(1))) and date(2000, 1, 1) <= d <= today + timedelta(days=2 * 365)]
    return max(found) if found else None


def _countdown(text: str, today: date) -> date | None:
    """The tender's own countdown ("Closing in N days" beside its TDR number), or None."""
    tdrs = [m.start() for m in _TDR.finditer(text)]
    for m in _COUNTDOWN.finditer(text):
        if not any(abs(m.start() - t) <= _COUNTDOWN_NEAR_TDR for t in tdrs):
            continue
        n_in, is_today, is_tomorrow, n_left, last_day = m.groups()
        days = int(n_in or n_left) if (n_in or n_left) else (1 if is_tomorrow else 0)
        return today + timedelta(days=days)
    return None


def parse_dates(text: str, today: date | None = None) -> dict:
    """
    {"deadline", "published", "closed"}: deadline/published are "YYYY-MM-DD" or "".

    The date the page states wins: the header box, then the Tender Timeline,
    then "LAST DATE", then other labels. A countdown ("Closing in 13 days") is
    only used when the page states no date, or when the stated date is past but
    the countdown says the tender is still open (an extension the summary
    missed); either way the source is "countdown", which the publish gate
    holds back, because a countdown is not a date anyone stated. Only the
    tender's own countdown, beside its TDR number, is read. TenderDetail shows
    "Closing in 0 days" for every expired tender, however old, so a zero
    countdown never makes a tender look open.
    """
    today = today or today_ist()
    stated = (_stated_date(text, _HEADER_DEADLINE, today)
              or _timeline_date(text, today)
              or _stated_date(text, _LAST_DATE, today)
              or _labelled_date(text, _DEADLINE_LABEL))
    published = _labelled_date(text, _PUBLISHED_LABEL)

    countdown = _countdown(text, today)
    live = countdown is not None and countdown > today   # at least a day left

    if stated and (stated >= today or not live):
        deadline, source = stated, "stated"
    elif live:
        deadline, source = countdown, "countdown"
    else:
        deadline, source = None, ""

    if published and (published > today or (deadline and published > deadline)):
        published = None  # mis-read: not yet published, or "published" after it closed

    closed = bool(deadline and deadline < today) or (bool(_CLOSED.search(text)) and not live)
    return {"deadline": to_str(deadline), "deadline_source": source,
            "published": to_str(published), "closed": closed}


def to_inr(amount: str, unit: str | None) -> float | None:
    try:
        n = float(amount.replace(",", ""))
    except ValueError:
        return None
    u = (unit or "").lower()
    if u.startswith("cr"):
        n *= 1e7
    elif u.startswith(("lakh", "lac")):
        n *= 1e5
    return round(n) if n >= 1000 else None  # smaller numbers are mis-reads


def parse_money(text: str) -> dict:
    out = {"value_inr": None, "emd_inr": None}
    for key, rx in (("value_inr", _VALUE), ("emd_inr", _EMD)):
        m = rx.search(text)
        if m:
            out[key] = to_inr(m.group(1), m.group(2))
    return out


def split_location(loc: str) -> tuple[str, str]:
    """('Gorakhpur, Uttar Pradesh', 'Uttar Pradesh') from messy text like ' Gorakhpur , Uttar Pradesh'."""
    parts = [p.strip() for p in re.split(r"\s*,\s*", _clean(loc)) if p.strip()]
    parts = [p.title() if p.islower() else p for p in parts]          # "jalandhar" to "Jalandhar"
    seen: set[str] = set()
    parts = [p for p in parts if not (p.lower() in seen or seen.add(p.lower()))]  # "Delhi, Delhi" to "Delhi"
    state = ""
    for p in reversed(parts):
        state = _STATE_LOOKUP.get(p.lower(), "")
        if state:
            break
    return ", ".join(parts), state


def parse_where(text: str) -> dict:
    out = {"authority": "", "location": "", "state": ""}
    named = _AUTHORITY_NAME.search(text)
    m = _ISSUED_BY.search(text)
    if m:
        name = _clean(m.group(1))
        out["authority"] = "" if is_sector_label(name) else name
        out["location"], out["state"] = split_location(m.group(2))
    else:
        m = _OLD_LOCATION.search(text)
        if m:
            out["location"], out["state"] = split_location(m.group(1))
    if named and not is_sector_label(_clean(named.group(1))):
        name = _clean(named.group(1))[:200]
        out["authority"] = name.title() if name.islower() else name
    return out


def detect_portal(text: str) -> str:
    """Only claims a portal when the page says so. (The old check matched "GEM" inside "MANAGEMENT".)"""
    if re.search(r"\bGeM\b|gem\.gov\.in|\bGEM/\d{4}/|Custom Bid For Services", text):
        return "GeM"
    if re.search(r"\bCPPP\b|eprocure\.gov\.in", text):
        return "CPPP"
    return ""


def parse_detail(text: str, today: date | None = None) -> dict:
    """Every field we can read from a detail page. Missing values are "" / None."""
    if not text or len(text) < 80:
        return {}
    return {
        "title": parse_title(text),
        "portal": detect_portal(text) or ("GeM" if re.match(r"GEM/\d{4}/", parse_official_ref(text)) else ""),
        "official_ref": parse_official_ref(text),
        **parse_where(text),
        **parse_dates(text, today),
        **parse_money(text),
    }


def ref_from_url(url: str) -> str:
    m = re.search(r"/TenderNotice/(\d+)", url or "")
    return m.group(1) if m else ""
