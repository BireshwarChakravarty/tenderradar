"""
TenderRadar: morning digest (8 AM IST).

Sent once a day by the first scan from 8 AM IST on (`--if-due`), so a late
or dropped GitHub schedule can't skip it or send it in the middle of the
night. Running it without the flag sends it now (the manual workflow).

  Closing this week   recommended tenders with a deadline in the next 7 days
  New since yesterday recommended tenders first seen in the last 24 hours
  Still open          a count of every other recommended open tender

Nothing is sent when there is nothing in the first two sections.
"""
import json
import logging
import sys
from datetime import datetime, timedelta, timezone

from config import DIGEST_FILE, DIGEST_HOUR, EMAIL_ENABLED, TELEGRAM_ENABLED, WHATSAPP_ENABLED
from dates import days_until, now_ist
from notify import email_page, email_section, send_email, send_telegram, send_whatsapp, telegram_message
from relevance import is_recommended
from store import load_published

log = logging.getLogger("Digest")


def build() -> dict:
    # Only what the website shows: verified, open, and passed the publish gate
    rec = [t for t in load_published() if is_recommended(t)]
    since = (datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")

    closing = sorted((t for t in rec if (n := days_until(t.deadline)) is not None and n <= 7),
                     key=lambda t: t.deadline)
    closing_ids = {t.id for t in closing}
    new = sorted((t for t in rec if t.first_seen >= since and t.id not in closing_ids),
                 key=lambda t: -(t.score or 0))
    return {"closing": closing, "new": new, "open": len(rec)}


def last_sent() -> str:
    try:
        return json.loads(DIGEST_FILE.read_text()).get("sent", "")
    except (OSError, ValueError):
        return ""


def mark_sent(day: str) -> None:
    DIGEST_FILE.write_text(json.dumps({"sent": day}) + "\n")


def due(now: datetime | None = None) -> bool:
    """From DIGEST_HOUR IST on, once per IST day."""
    now = now or now_ist()
    return now.hour >= DIGEST_HOUR and last_sent() != now.date().isoformat()


def run(if_due: bool = False) -> None:
    today = now_ist().date().isoformat()
    if if_due and not due():
        log.info("Digest not due (sent %s; goes out from %02d:00 IST)", last_sent() or "never", DIGEST_HOUR)
        return
    g = build()
    if not g["closing"] and not g["new"]:
        log.info("Nothing closing this week and nothing new; no digest today.")
        if if_due:
            mark_sent(today)
        return

    date_str = f"{now_ist():%A}, {now_ist().day} {now_ist():%B}"
    summary = f"{len(g['closing'])} closing this week · {len(g['new'])} new · {g['open']} open in total"
    log.info("Digest: %s", summary)

    body = (email_section("Closing this week", g["closing"], "Deadlines in the next 7 days")
            + email_section("New since yesterday", g["new"]))
    sent = send_email(f"TenderRadar digest, {now_ist().day} {now_ist():%b}: {summary}",
                      email_page("Your morning digest", f"{date_str} · {summary}", body))
    sent |= send_telegram(telegram_message(f"☀️ TenderRadar · {date_str}\n{summary}",
                                   [("⏰ Closing this week", g["closing"]),
                                    ("✨ New since yesterday", g["new"])]))
    sent |= send_whatsapp(f"Morning digest, {now_ist().day} {now_ist():%b}: {summary}",
                          [("Closing this week", g["closing"]), ("New since yesterday", g["new"])])
    # A failed send is tried again by the next scan; nothing configured counts as done
    if if_due and (sent or not (EMAIL_ENABLED or TELEGRAM_ENABLED or WHATSAPP_ENABLED)):
        mark_sent(today)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
                        datefmt="%H:%M:%S", stream=sys.stdout)
    run(if_due="--if-due" in sys.argv)
