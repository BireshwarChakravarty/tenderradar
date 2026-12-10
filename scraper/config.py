"""
TenderRadar: configuration.

Everything comes from environment variables: GitHub Secrets in Actions, or a
local .env file during development. Defaults are sensible for a PR and
communications agency.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")


def _float(name: str, default: float) -> float:
    return float(os.getenv(name) or default)


def _int(name: str, default: int) -> int:
    return int(os.getenv(name) or default)


# ── AI scoring ────────────────────────────────────────────────────────
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
AI_MODEL          = os.getenv("AI_MODEL") or "claude-haiku-5-5"
# What the company does and how to judge fit. The public guide lives in the
# repo; private details (turnover, contract sizes, empanelments, named clients,
# bid history) come from the COMPANY_KNOWLEDGE secret so they stay out of the
# public repo. COMPANY_PROFILE, if set, is added as extra notes.
PROFILE_FILE = Path(__file__).resolve().parent / "knowledge" / "profile.md"


def _company_profile() -> str:
    parts = [PROFILE_FILE.read_text(encoding="utf-8").strip()] if PROFILE_FILE.exists() else []
    for name, heading in (("COMPANY_KNOWLEDGE", "Private notes"), ("COMPANY_PROFILE", "Extra notes")):
        text = os.getenv(name, "").strip()
        if text:
            parts.append(f"# {heading}\n\n{text}")
    return "\n\n".join(parts) or (
        "Communications and PR agency based in India: public relations, media relations, "
        "social media management, digital marketing, media monitoring, content and campaigns "
        "for government and PSU clients."
    )


COMPANY_PROFILE = _company_profile()
HAS_PRIVATE_KNOWLEDGE = bool(os.getenv("COMPANY_KNOWLEDGE", "").strip())

# Tenders scoring at least this (and not recommended "Skip") are "relevant":
# they trigger alerts and appear in the dashboard's Recommended view.
MIN_RELEVANCE_SCORE = _float("MIN_RELEVANCE_SCORE", 6.0)

# ── Scraping ──────────────────────────────────────────────────────────
# Detail pages take ~6 s each; this keeps a run well inside the 45-minute
# job limit. Anything left over is picked up on the next run.
MAX_DETAIL_PAGES = _int("MAX_DETAIL_PAGES", 260)
# Stop opening detail pages after this long, whatever is left, so the run
# always finishes and saves inside the job limit
CRAWL_BUDGET_MIN = _int("CRAWL_BUDGET_MIN", 30)
# Every stored open tender is re-read from the source once its last check is
# older than this, to catch extensions, cancellations and closures. The
# publish gate (integrity.py) hides anything not re-read within 36 hours.
REVERIFY_HOURS   = _int("REVERIFY_HOURS", 12)   # every second 6-hourly scan; leaves room for a skipped run
USER_AGENT = os.getenv("USER_AGENT") or (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

# ── Retention ─────────────────────────────────────────────────────────
KEEP_CLOSED_DAYS = _int("KEEP_CLOSED_DAYS", 30)   # closed tenders stay in data/store.json this long (never published)
STALE_DAYS       = _int("STALE_DAYS", 45)         # no-deadline tenders not seen for this long are dropped

# ── Notifications ─────────────────────────────────────────────────────
DASHBOARD_URL = os.getenv("DASHBOARD_URL", "")

SMTP_HOST      = os.getenv("SMTP_HOST") or "smtp.gmail.com"
SMTP_PORT      = _int("SMTP_PORT", 587)
SMTP_USER      = os.getenv("SMTP_USER", "")
SMTP_PASS      = os.getenv("SMTP_PASS", "")
ALERT_EMAIL_TO = os.getenv("ALERT_EMAIL_TO", "")
EMAIL_ENABLED  = bool(SMTP_USER and SMTP_PASS and ALERT_EMAIL_TO)

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID   = os.getenv("TELEGRAM_CHAT_ID", "")
TELEGRAM_ENABLED   = bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID)   # TELEGRAM_CHAT_ID: one or more, comma-separated

# WhatsApp Business Platform (Meta Cloud API). WHATSAPP_TO is comma-separated:
# phone numbers with country code (919812345678), and "group:<GROUP_ID>" for a
# group (needs an Official Business Account). Every message uses the approved
# utility template WHATSAPP_TEMPLATE; see README for its wording.
WHATSAPP_TOKEN           = os.getenv("WHATSAPP_TOKEN", "")
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_TO              = os.getenv("WHATSAPP_TO", "")
WHATSAPP_TEMPLATE        = os.getenv("WHATSAPP_TEMPLATE") or "tenderradar_alert"
WHATSAPP_LANG            = os.getenv("WHATSAPP_LANG") or "en"
WHATSAPP_API             = os.getenv("WHATSAPP_API") or "https://graph.facebook.com/v27.0"
WHATSAPP_ENABLED         = bool(WHATSAPP_TOKEN and WHATSAPP_PHONE_NUMBER_ID and WHATSAPP_TO)

# ── Files ─────────────────────────────────────────────────────────────
# Only the published file lives in docs/, so GitHub Pages serves it next to the dashboard.
DATA_DIR = ROOT_DIR / "docs" / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
TENDERS_FILE   = DATA_DIR / "tenders.json"     # published: only tenders that pass scraper/integrity.py
# The scraper's working store (everything, including held-back and recently
# closed tenders) lives outside docs/ so the website never serves it.
STORE_DIR      = ROOT_DIR / "data"
STORE_DIR.mkdir(parents=True, exist_ok=True)
STORE_FILE     = STORE_DIR / "store.json"
QUALITY_FILE   = STORE_DIR / "quality.json"   # what was held back or corrected, and why
ALERT_LOG_FILE = STORE_DIR / "alert_log.json" # tenders already alerted on
REJECTED_FILE  = STORE_DIR / "rejected.json"  # notices not worth storing, so they aren't re-fetched
DIGEST_FILE    = STORE_DIR / "digest.json"    # the date the morning digest last went out
DIGEST_HOUR    = _int("DIGEST_HOUR", 8)       # IST: the first scan from this hour on sends the digest

