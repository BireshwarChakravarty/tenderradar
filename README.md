# TenderRadar

**Government tender intelligence for communications agencies.**

TenderRadar finds public tenders for PR, communications, social media, digital, creative and
website work across Indian government procurement, assesses each one against the company's
capabilities, verifies it against its source, and delivers the ones worth pursuing to a private
dashboard, email and Telegram.

---

## What it does

- **Discovers** new tenders several times a day from three sources: the Central Public
  Procurement Portal (CPPP), which lists open tenders from central ministries, PSUs and state
  e-procurement portals; the Government e-Marketplace (GeM) bids that CPPP lists; and
  TenderDetail.com, which adds state, municipal, university and PSU portals that CPPP doesn't
  carry. When the same tender appears in more than one, the official listing is kept.
- **Screens out** what is never a fit, such as goods supply, civil works and auctions.
- **Assesses** every remaining tender with AI: a plain-English headline, a fit score, a
  Bid / Watch / Skip recommendation, and notes on fit, risk and eligibility.
- **Verifies** every published tender against its source at least once a day, and publishes only tenders
  that are open, current and confirmed. A tender the source stops listing comes down within
  36 hours.
- **Alerts** the team when a strong new match appears, and sends a morning digest of what is
  closing this week.
- **Tracks** bids from shortlist to submission on the dashboard, with notes and CSV export.

## Data integrity

Accuracy comes first. A tender appears on the dashboard, in an alert or in the digest only if:

- its source states a closing date, and that date has not passed;
- it was published in 2026 or later;
- the source was re-read within the last 36 hours and still lists it;
- it has been assessed and judged relevant.

Anything that fails a check is held back, never shown. Contradictory values are removed rather
than displayed, and the dashboard hides any tender that passes its closing date between updates.

An independent audit runs every night. It re-checks every published tender against these rules,
re-reads a sample of the sources (CPPP with a second, separate parser, and TenderDetail notice
pages), and compares closing dates. If a
single date disagrees, the audit fails and the repository owner is notified by email.

## Architecture

```
GitHub Actions   every 6 hours   discover, verify, assess, publish, alert
                                 (08:07, 14:07, 20:07, 02:07 IST; the timer fills skipped slots)
                                 (every listing re-read about once a day)
                 from 08:00 IST  morning digest, with the first scan of the day
                 03:47 IST       independent audit of published data
                 every 20 min    timer: starts any scan or audit whose time has passed
                                 (GitHub skips most scheduled runs; runs started by a
                                 workflow are never skipped)
GitHub Pages     dashboard (docs/), reading only the published data
```

| Path | Contents |
|---|---|
| `scraper/` | Collection, verification, assessment, publishing and notifications |
| `scraper/tests/` | Unit tests, run before every update |
| `docs/` | The dashboard and the published data it reads |
| `data/` | Working store and quality reports (not served by the website) |
| `.github/workflows/` | Schedules |

## Setup

1. **GitHub Pages:** Settings, Pages, deploy from branch `main`, folder `/docs`.
2. **Secrets:** Settings, Secrets and variables, Actions.

   | Secret | Purpose | Required |
   |---|---|---|
   | `ANTHROPIC_API_KEY` | AI assessment | Yes |
   | `COMPANY_KNOWLEDGE` | Private company profile used for assessment | Yes |
   | `SMTP_USER`, `SMTP_PASS`, `ALERT_EMAIL_TO` | Email alerts and digest (Gmail App Password) | For email |
   | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Telegram alerts; the chat ID can list several chats, comma-separated | For Telegram |
   | `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_TO` | WhatsApp alerts and digest (see below) | For WhatsApp |
   | `MIN_RELEVANCE_SCORE` | Score treated as recommended (default 6.0) | No |

3. **First run:** Actions, TenderRadar Scraper, Run workflow. The first run reads the whole
   source list, which takes one or two runs of up to 90 minutes; later runs take about half an
   hour each.

### WhatsApp

WhatsApp messages go through Meta's WhatsApp Business Platform (Cloud API), which only allows
a business to start a conversation with an approved message template.

1. In Meta Business Suite, create a WhatsApp Business account and add a phone number that is
   not used in the WhatsApp app. Note its **Phone number ID**.
2. Create a system user with the `whatsapp_business_messaging` permission and generate a
   permanent access token: this is `WHATSAPP_TOKEN`.
3. In WhatsApp Manager, create a template named `tenderradar_alert`, category **Utility**,
   language **English**, with this body:

   ```
   TenderRadar: {{1}}

   {{2}}

   Full details on the dashboard: {{3}}
   ```

   Example values for approval: `2 new tenders worth a look`, `1) PR agency for Bihar Samvad
   Samiti: fit 8.5 Bid, Tue 8 Dec · 8 days left.`, `https://example.com/`.
4. Set `WHATSAPP_TO` to the recipients, comma-separated: phone numbers with the country code
   (`919812345678`), and `group:<GROUP_ID>` for a WhatsApp group. Groups need an Official
   Business Account and hold up to 8 people; each recipient is billed per message at Meta's
   utility rate.

Optional: `WHATSAPP_TEMPLATE` and `WHATSAPP_LANG` if the template has another name or language.

## Operations

| Signal | Meaning | Action |
|---|---|---|
| Scraper run fails | The source could not be read or understood | Check the run log in Actions |
| Audit run fails | A published date no longer matches its source | Usually corrected by the next update; check the audit log |
| Dashboard says an update didn't finish | The latest run stopped early | Data shown is still verified; check Actions |
| No email | Gmail rejected the login | Use an App Password; check spam |
| No WhatsApp message | Meta rejected it (reason in the run log) | Check the template is approved and the token is valid |

GitHub pauses scheduled workflows in repositories with no activity for 60 days. Re-enable them
from the Actions tab if that happens.

## Local development

```bash
pip install -r scraper/requirements.txt                # exact versions, checksum-verified; update via scraper/requirements.in
cp .env.example .env                                   # add keys
python -m unittest discover -s scraper/tests -t scraper
python scraper/main.py
python -m http.server -d docs                          # dashboard at http://localhost:8000
```

## Data sources

Tender data comes from the Central Public Procurement Portal (eprocure.gov.in) and the
Government e-Marketplace bids it lists, Government of India, and from TenderDetail.com. Each is
shown with the source acknowledged. Only public listing and notice pages are read, at a measured
pace and within each site's robots.txt; search forms and anything behind a captcha or bot check
are never used.

---

Designed and built by Bireshwar Chakravarty. © 2026 Bireshwar Chakravarty. All rights reserved.
See [LICENSE](LICENSE).
