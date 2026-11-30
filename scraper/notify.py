"""
TenderRadar: email, Telegram and WhatsApp delivery, plus the shared message
templates used by alerts.py (new tenders) and daily_digest.py (morning summary).
"""
import html
import json
import logging
import smtplib
import urllib.error
import urllib.parse
import urllib.request
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from config import (ALERT_EMAIL_TO, DASHBOARD_URL, EMAIL_ENABLED, SMTP_HOST, SMTP_PASS, SMTP_PORT,
                    SMTP_USER, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, TELEGRAM_ENABLED, WHATSAPP_API,
                    WHATSAPP_ENABLED, WHATSAPP_LANG, WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_TEMPLATE,
                    WHATSAPP_TO, WHATSAPP_TOKEN)
from dates import days_until, from_str
from models import Tender

log = logging.getLogger("Notify")

E = html.escape


# ── Formatting ────────────────────────────────────────────────────────

def fmt_inr(v: float | None) -> str:
    if not v:
        return ""
    if v >= 1e7:
        return f"₹{v / 1e7:.2f}".rstrip("0").rstrip(".") + " Cr"
    if v >= 1e5:
        return f"₹{v / 1e5:.2f}".rstrip("0").rstrip(".") + " L"
    return f"₹{v:,.0f}"


def fmt_closing(deadline: str) -> str:
    """'Tue 14 Oct · 4 days left', 'Closes today', 'Deadline not stated'."""
    n = days_until(deadline)
    if n is None:
        return "Deadline not stated"
    dt = from_str(deadline)
    d = f"{dt:%a} {dt.day} {dt:%b}"
    if n < 0:
        return f"Closed {d}"
    if n == 0:
        return f"Closes today ({d})"
    if n == 1:
        return f"Closes tomorrow ({d})"
    return f"{d} · {n} days left"


def title_of(t: Tender) -> str:
    return t.headline or t.title


def where_of(t: Tender) -> str:
    return " · ".join(x for x in (t.authority, t.location) if x)


# ── Email ─────────────────────────────────────────────────────────────

_REC_COLOURS = {"Bid": ("#047857", "#ecfdf5"), "Watch": ("#b45309", "#fffbeb"), "Skip": ("#475569", "#f1f5f9")}


def _chip(text: str, fg: str, bg: str) -> str:
    return (f'<span style="display:inline-block;padding:2px 8px;border-radius:999px;'
            f'background:{bg};color:{fg};font-size:12px;font-weight:600">{E(text)}</span>')


def link_of(t: Tender) -> str:
    """The tender on the dashboard (assessment, ID and source link), or the source if there's no dashboard."""
    if DASHBOARD_URL:
        return f"{DASHBOARD_URL}#t={urllib.parse.quote(t.id, safe='')}"
    return t.url


def email_card(t: Tender) -> str:
    fg, bg = _REC_COLOURS.get(t.recommendation, ("#475569", "#f1f5f9"))
    n = days_until(t.deadline)
    urgent = n is not None and 0 <= n <= 3
    chips = []
    if t.score is not None:
        chips.append(_chip(f"{t.score:.1f}/10 · {t.recommendation or 'Unrated'}", fg, bg))
    chips.append(_chip(fmt_closing(t.deadline), "#b91c1c" if urgent else "#334155",
                       "#fef2f2" if urgent else "#f1f5f9"))
    if t.value_inr:
        chips.append(_chip(fmt_inr(t.value_inr), "#334155", "#f1f5f9"))
    reason = f'<p style="margin:8px 0 0;color:#475569;font-size:13px;line-height:1.5">{E(t.reason)}</p>' if t.reason else ""
    if t.eligibility:
        reason += (f'<p style="margin:6px 0 0;color:#475569;font-size:13px;line-height:1.5">'
                   f'<b>Eligibility:</b> {E(t.eligibility)}</p>')
    return f"""
      <tr><td style="padding:16px 0;border-bottom:1px solid #e2e8f0">
        <a href="{E(link_of(t))}" style="color:#0f172a;font-size:15px;font-weight:600;text-decoration:none;line-height:1.4">{E(title_of(t))}</a>
        <div style="color:#64748b;font-size:13px;margin-top:3px">{E(where_of(t)) or "&nbsp;"}</div>
        <div style="margin-top:8px">{" ".join(chips)}</div>
        {reason}
      </td></tr>"""


def email_section(title: str, tenders: list[Tender], note: str = "") -> str:
    if not tenders:
        return ""
    note_html = f'<div style="color:#64748b;font-size:13px;margin-top:2px">{E(note)}</div>' if note else ""
    return f"""
    <tr><td style="padding:24px 28px 0">
      <div style="font-size:12px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#4f5bd5">{E(title)}</div>
      {note_html}
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0">{"".join(email_card(t) for t in tenders)}</table>
    </td></tr>"""


def email_page(heading: str, subheading: str, body_rows: str) -> str:
    # Email clients don't render SVG, so the header uses the hosted PNG icon
    logo = (f'<td style="padding-right:10px;vertical-align:middle"><img src="{E(DASHBOARD_URL)}assets/icon-192.png" '
            f'width="28" height="28" alt="" style="display:block;border-radius:7px"></td>') if DASHBOARD_URL else ""
    button = (f'<a href="{E(DASHBOARD_URL)}" style="display:inline-block;background:#4f5bd5;color:#fff;'
              f'padding:10px 18px;border-radius:8px;font-size:14px;font-weight:600;text-decoration:none">'
              f'Open dashboard</a>') if DASHBOARD_URL else ""
    return f"""<!DOCTYPE html>
<html><body style="margin:0;padding:0;background:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f1f5f9;padding:24px 12px">
<tr><td align="center">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:640px;background:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #e2e8f0">
    <tr><td style="background:#07090d;padding:18px 28px">
      <table role="presentation" cellpadding="0" cellspacing="0"><tr>
        {logo}<td style="color:#ffffff;font-size:16px;font-weight:700;letter-spacing:-.01em;vertical-align:middle">TenderRadar</td>
      </tr></table>
    </td></tr>
    <tr><td style="padding:24px 28px 0">
      <div style="font-size:20px;font-weight:700;color:#0f172a">{E(heading)}</div>
      <div style="color:#64748b;font-size:14px;margin-top:4px">{E(subheading)}</div>
    </td></tr>
    {body_rows}
    <tr><td style="padding:24px 28px 28px">{button}
      <p style="color:#94a3b8;font-size:12px;margin:16px 0 0;line-height:1.5">
        Scores and recommendations are AI estimates against your company profile. Always check the tender document before bidding.
      </p>
      <p style="color:#94a3b8;font-size:12px;margin:8px 0 0">TenderRadar · Designed and built by Bireshwar Chakravarty · © 2026 Bireshwar Chakravarty. All rights reserved.</p>
    </td></tr>
  </table>
</td></tr></table>
</body></html>"""


def send_email(subject: str, html_body: str) -> bool:
    if not EMAIL_ENABLED:
        log.info("Email not configured, skipping")
        return False
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"TenderRadar <{SMTP_USER}>"
    msg["To"] = ALERT_EMAIL_TO
    msg.attach(MIMEText(html_body, "html", "utf-8"))
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as s:
            s.starttls()
            s.login(SMTP_USER, SMTP_PASS)
            s.sendmail(SMTP_USER, [a.strip() for a in ALERT_EMAIL_TO.split(",")], msg.as_string())
    except (smtplib.SMTPException, OSError) as e:
        log.error("Email failed: %s", e)
        return False
    log.info("Email sent: %s", subject)
    return True


# ── Telegram ──────────────────────────────────────────────────────────

def telegram_line(t: Tender) -> str:
    score = f"<b>{t.score:.1f}</b> {E(t.recommendation)} · " if t.score is not None else ""
    value = f" · {E(fmt_inr(t.value_inr))}" if t.value_inr else ""
    where = f"\n{E(where_of(t))}" if where_of(t) else ""
    return (f'• <a href="{E(link_of(t))}">{E(title_of(t)[:110])}</a>{where}\n'
            f"  {score}{E(fmt_closing(t.deadline))}{value}")


TELEGRAM_LIMIT = 4096        # characters per message, after entities are parsed


def telegram_message(heading: str, sections: list[tuple[str, list[Tender]]], limit: int = 8) -> str:
    """
    Whole lines only: a message cut mid-way could split an HTML tag, and Telegram
    rejects the entire message when its markup doesn't parse.
    """
    footer = f'\n<a href="{E(DASHBOARD_URL)}">Open dashboard →</a>' if DASHBOARD_URL else ""
    budget = TELEGRAM_LIMIT - 200 - len(footer)      # room for the "...and N more" lines
    parts = [f"<b>{E(heading)}</b>"]
    used = len(parts[0])
    for title, tenders in sections:
        if not tenders:
            continue
        if title:
            parts.append(f"\n<b>{E(title)}</b>")
            used += len(parts[-1]) + 1
        shown = 0
        for t in tenders[:limit]:
            line = telegram_line(t)
            if used + len(line) + 1 > budget:
                break
            parts.append(line)
            used += len(line) + 1
            shown += 1
        if len(tenders) > shown:
            parts.append(f"<i>…and {len(tenders) - shown} more</i>")
            used += len(parts[-1]) + 1
    return "\n".join(parts) + footer


def chat_ids(raw: str) -> list[str]:
    return [c.strip() for c in (raw or "").split(",") if c.strip()]


def send_telegram(text: str) -> bool:
    """Sends to every chat in TELEGRAM_CHAT_ID. True if at least one chat got it."""
    if not TELEGRAM_ENABLED:
        log.info("Telegram not configured, skipping")
        return False
    sent = 0
    for chat in chat_ids(TELEGRAM_CHAT_ID):
        fields = {"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"}
        if DASHBOARD_URL:
            fields["reply_markup"] = json.dumps({"inline_keyboard": [[{"text": "Open dashboard", "url": DASHBOARD_URL}]]})
        req = urllib.request.Request(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                                     data=urllib.parse.urlencode(fields).encode())
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                body = json.loads(r.read())
        except urllib.error.HTTPError as e:
            body = safe_json(e)
        except (OSError, ValueError) as e:
            log.error("Telegram to chat %s failed: %s", _mask(chat), e)
            continue
        if body.get("ok"):
            sent += 1
        else:
            log.error("Telegram rejected the message for chat %s: %s", _mask(chat), body.get("description", "no reason given"))
    if sent:
        log.info("Telegram message sent to %d of %d chats", sent, len(chat_ids(TELEGRAM_CHAT_ID)))
    return sent > 0


def safe_json(e) -> dict:
    try:
        return json.loads(e.read())
    except (OSError, ValueError):
        return {"description": f"HTTP {e.code}"}


def _mask(s: str) -> str:
    """Enough of an ID or phone number to tell recipients apart in a public log."""
    s = str(s)
    return ("…" + s[-4:]) if len(s) > 4 else s


# ── WhatsApp ──────────────────────────────────────────────────────────
# Business-initiated WhatsApp messages must use a template Meta has approved.
# TenderRadar's template (utility category) has three body variables:
#   {{1}} the heading, {{2}} the tenders in brief, {{3}} the dashboard link.
# Template variables can't contain line breaks, so {{2}} is a single line.

WA_PARAM_LIMIT = 700


def _clip(s: str, n: int) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def whatsapp_brief(sections: list[tuple[str, list[Tender]]], limit: int = 5) -> str:
    """One line: '1) PR agency for Bihar Samvad Samiti: fit 8.5 Bid, Tue 8 Dec · 8 days left. 2) …'"""
    items, total = [], 0
    for title, tenders in sections:
        total += len(tenders)
        for t in tenders:
            if len(items) >= limit:
                break
            score = f"fit {t.score:.1f} {t.recommendation}".strip() if t.score is not None else ""
            bits = ", ".join(x for x in (score, fmt_closing(t.deadline), fmt_inr(t.value_inr)) if x)
            items.append(f"{len(items) + 1}) {_clip(title_of(t), 90)}: {bits}.")
    text = " ".join(items)
    if total > len(items):
        text += f" Plus {total - len(items)} more."
    return _clip(text, WA_PARAM_LIMIT) or "No tenders."


def whatsapp_recipients(raw: str) -> list[tuple[str, str]]:
    """[("individual", "919812345678"), ("group", "<group id>")] from WHATSAPP_TO."""
    out = []
    for r in (raw or "").split(","):
        r = r.strip()
        if r.lower().startswith("group:"):
            out.append(("group", r.split(":", 1)[1].strip()))
        elif r:
            out.append(("individual", "".join(ch for ch in r if ch.isdigit())))
    return [(k, v) for k, v in out if v]


def whatsapp_payload(kind: str, to: str, heading: str, brief: str) -> dict:
    return {
        "messaging_product": "whatsapp", "recipient_type": kind, "to": to, "type": "template",
        "template": {"name": WHATSAPP_TEMPLATE, "language": {"code": WHATSAPP_LANG}, "components": [
            {"type": "body", "parameters": [
                {"type": "text", "text": _clip(heading, 120)},
                {"type": "text", "text": brief},
                {"type": "text", "text": DASHBOARD_URL or "the TenderRadar dashboard"},
            ]}]},
    }


def send_whatsapp(heading: str, sections: list[tuple[str, list[Tender]]]) -> bool:
    """Sends the template to every recipient in WHATSAPP_TO. True if at least one accepted it."""
    if not WHATSAPP_ENABLED:
        log.info("WhatsApp not configured, skipping")
        return False
    brief = whatsapp_brief(sections)
    recipients = whatsapp_recipients(WHATSAPP_TO)
    sent = 0
    for kind, to in recipients:
        req = urllib.request.Request(
            f"{WHATSAPP_API}/{WHATSAPP_PHONE_NUMBER_ID}/messages",
            data=json.dumps(whatsapp_payload(kind, to, heading, brief)).encode(),
            headers={"Authorization": f"Bearer {WHATSAPP_TOKEN}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                body = json.loads(r.read())
        except urllib.error.HTTPError as e:
            body = safe_json(e)
        except (OSError, ValueError) as e:
            log.error("WhatsApp to %s %s failed: %s", kind, _mask(to), e)
            continue
        if body.get("messages"):
            sent += 1
        else:
            err = body.get("error", {})
            log.error("WhatsApp rejected the message for %s %s: %s", kind, _mask(to),
                      err.get("message") or body.get("description") or "no reason given")
    if sent:
        log.info("WhatsApp message accepted for %d of %d recipients", sent, len(recipients))
    return sent > 0
