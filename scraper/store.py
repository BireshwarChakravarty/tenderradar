"""
TenderRadar: the tender store.

data/store.json is the scraper's working copy of everything it knows.
docs/data/tenders.json, which the website, alerts and digest read, gets only
the tenders that pass the publish gate in integrity.py.

Keeps one record per tender notice and applies the house rules:
  - a tender already closed when first found is never stored
  - titles that match the exclusion rules are never stored
  - notices published before 2026 are never stored
  - closed tenders stay in the working store for KEEP_CLOSED_DAYS (to recognise
    duplicates) but are never published
  - a tender with no stated deadline is dropped once it hasn't been seen
    on the site for STALE_DAYS

"""
import json
import logging
import re
from datetime import timedelta

from config import (ALERT_LOG_FILE, KEEP_CLOSED_DAYS, MIN_RELEVANCE_SCORE, QUALITY_FILE, REJECTED_FILE,
                    STALE_DAYS, STORE_FILE, TENDERS_FILE)
from dates import from_str, iso_now, today_ist
from integrity import MIN_PUBLISHED, gate
from models import SCHEMA_VERSION, Tender, plain
from page_parser import is_sector_label, split_location
from relevance import exclusion_reason

log = logging.getLogger("Store")


# ── Load / save ───────────────────────────────────────────────────────

def load() -> tuple[dict[str, Tender], dict]:
    """The working store: ({id: Tender}, meta)."""
    src = STORE_FILE if STORE_FILE.exists() else TENDERS_FILE   # first run after the split
    if not src.exists():
        return {}, {}
    try:
        data = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        log.error("Could not read %s: %s", src, e)
        raise
    meta = data.get("meta", {})
    rows = data.get("tenders", [])
    if meta.get("schema", 1) < 2:
        raise ValueError(f"{src} uses an unsupported format (schema {meta.get('schema', 1)})")
    store = {r["id"]: Tender.from_dict(r) for r in rows if r.get("id")}
    for t in store.values():
        if is_sector_label(t.authority):
            t.authority = ""  # stored before sector labels were recognised
        if t.location:
            t.location = split_location(t.location)[0]
        for f in ("title", "headline", "authority", "location", "fit", "reason", "eligibility"):
            setattr(t, f, plain(getattr(t, f)))
    return store, meta


def _write(path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def save(tenders: dict[str, Tender], run: dict | None = None, state: dict | None = None) -> dict:
    """
    Write the working store, then publish only what passes the gate. Returns the quality report.
    `state` is kept in the store's meta for the next run (where the collector got to).
    """
    now = iso_now()
    rows = sorted(tenders.values(), key=lambda t: (t.first_seen, t.id), reverse=True)
    published, report = gate(tenders)          # also corrects bad fields in place
    _write(STORE_FILE, {"meta": {"schema": SCHEMA_VERSION, "last_updated": now, "total": len(rows),
                                 **(state or {})},
                        "tenders": [t.to_dict() for t in rows]})

    pub_rows = sorted(published, key=lambda t: (t.first_seen, t.id), reverse=True)
    meta = {
        "schema": SCHEMA_VERSION,
        "last_updated": now,
        "total": len(pub_rows),
        "open": len(pub_rows),
        "min_score": MIN_RELEVANCE_SCORE,   # the dashboard's "Recommended" threshold
        "oldest_check": min((t.verified_at for t in pub_rows), default=""),
        "held_back": report["held_back"],
    }
    if run:
        meta["last_run"] = run
    _write(TENDERS_FILE, {"meta": meta, "tenders": [t.to_dict() for t in pub_rows]})
    _write(QUALITY_FILE, {"checked_at": now, **report})
    log.info("Store: %d tenders. Published %d; held back %d %s; fields corrected %d; AI text reset %d",
             len(rows), report["published"], report["held_back"], report["held_reasons"],
             report["fields_fixed"], report["ai_text_reset"])
    return report


def load_published() -> list[Tender]:
    """What the website shows: tenders that passed the publish gate on the last run."""
    if not TENDERS_FILE.exists():
        return []
    data = json.loads(TENDERS_FILE.read_text(encoding="utf-8"))
    return [Tender.from_dict(r) for r in data.get("tenders", []) if r.get("id")]


# ── Merge a scrape into the store ─────────────────────────────────────

_BOILERPLATE = re.compile(r"\b(?:corrigendum|tender for|tender|bids are invited for|notice inviting|nit)\b|[^a-z0-9 ]", re.I)


def dupe_key(t: Tender) -> str:
    """
    The same tender is often listed several times: the original notice plus each
    corrigendum gets its own number. Same wording + same deadline = same tender.
    """
    words = _BOILERPLATE.sub(" ", t.title.lower()).split()
    return " ".join(words) + "|" + t.deadline


def merge(store: dict[str, Tender], scraped: list[Tender]) -> dict:
    """
    Add new tenders and refresh known ones in place.
    Returns counts plus "new_ids" for the scorer.
    """
    today = today_ist()
    stats = {"new": 0, "updated": 0, "excluded": 0, "closed_on_arrival": 0, "duplicates": 0,
             "new_ids": [], "rejected_ids": []}
    # A tender from a direct source (CPPP, GeM) is added even when an aggregator
    # copy is already stored (prune() then keeps the direct one); an aggregator
    # copy of anything already stored is a duplicate
    seen_all = {dupe_key(t) for t in store.values()}
    seen_direct = {dupe_key(t) for t in store.values() if t.source not in AGGREGATOR_SOURCES}
    for t in scraped:
        known = store.get(t.id)
        if known:
            # The fresh read is the truth for the closing date, even when the
            # page no longer states one (an old date must not look re-verified)
            known.deadline, known.deadline_source = t.deadline, t.deadline_source
            known.verified_at = t.verified_at
            # Other fields: refresh what the page states, keep the rest
            for f in ("published", "value_inr", "emd_inr", "authority", "location", "state", "portal", "official_ref"):
                v = getattr(t, f)
                if v not in ("", None):
                    setattr(known, f, v)
            known.last_seen = t.last_seen
            stats["updated"] += 1
            continue
        if exclusion_reason(t.title):
            stats["excluded"] += 1
            stats["rejected_ids"].append(t.id)
            continue
        d = from_str(t.deadline)
        pub = from_str(t.published)
        if (d and d < today) or (pub and pub < MIN_PUBLISHED):
            stats["closed_on_arrival"] += 1     # closed, or a pre-2026 notice
            stats["rejected_ids"].append(t.id)
            continue
        k = dupe_key(t)
        if k in (seen_all if t.source in AGGREGATOR_SOURCES else seen_direct):
            stats["duplicates"] += 1
            stats["rejected_ids"].append(t.id)
            continue
        seen_all.add(k)
        if t.source not in AGGREGATOR_SOURCES:
            seen_direct.add(k)
        store[t.id] = t
        stats["new"] += 1
        stats["new_ids"].append(t.id)
    return stats


# Sources that copy tenders from the official portals. When the same tender
# also comes straight from an official list (CPPP, GeM), that record is kept.
AGGREGATOR_SOURCES = ("TenderDetail",)
_ASSESSMENT = ("headline", "score", "recommendation", "kind", "fit", "reason", "eligibility",
               "scored_at", "scoring_version")


# {dropped duplicate id: id kept in its place} from the last prune(), so alerts
# already sent for the dropped record aren't sent again for the one kept
replaced: dict[str, str] = {}


def _inherit(keep: Tender, dupe: Tender) -> None:
    """Carry an assessment over from a duplicate that is being dropped, so it isn't paid for twice."""
    if keep.score is None and dupe.score is not None:
        for f in _ASSESSMENT:
            setattr(keep, f, getattr(dupe, f))
    for f in ("value_inr", "emd_inr", "location", "state"):
        if getattr(keep, f) in ("", None) and getattr(dupe, f) not in ("", None):
            setattr(keep, f, getattr(dupe, f))


def prune(store: dict[str, Tender]) -> int:
    """Remove long-closed and stale tenders. Returns how many were removed."""
    today = today_ist()
    closed_cutoff = today - timedelta(days=KEEP_CLOSED_DAYS)
    stale_cutoff = (today - timedelta(days=STALE_DAYS)).isoformat()
    doomed = []
    replaced.clear()
    for tid, t in store.items():
        d = from_str(t.deadline)
        if d and d < closed_cutoff:
            doomed.append(tid)
        elif not d and t.last_seen[:10] < stale_cutoff:
            doomed.append(tid)
        elif exclusion_reason(t.title):  # rules may have been tightened since it was stored
            doomed.append(tid)
    # Collapse duplicates already in the store, keeping the first one found, but
    # always preferring the official source's record over an aggregator's copy.
    # Two keys: the source wording, and the AI headline (catches corrigenda
    # worded differently).
    first: dict[str, str] = {}
    for t in sorted(store.values(), key=lambda t: (t.source in AGGREGATOR_SOURCES, t.first_seen, t.id)):
        keys = [dupe_key(t)]
        if t.headline and t.deadline:
            keys.append("h|" + re.sub(r"[^a-z0-9]+", " ", t.headline.lower()).strip() + "|" + t.deadline + "|" + t.state)
        kept = next((first[k] for k in keys if k in first), None)
        if kept and t.id not in doomed:
            doomed.append(t.id)
            _inherit(store[kept], t)
            replaced[t.id] = kept
        for k in keys:
            first.setdefault(k, t.id)
    for tid in doomed:
        del store[tid]
    return len(doomed)


# ── Rejected notices ──────────────────────────────────────────────────
# {id: date} for notices turned down, so the crawler doesn't fetch them every run.
# Entries expire after 60 days, by which time the tender has closed anyway.

def load_rejected() -> dict[str, str]:
    try:
        return json.loads(REJECTED_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_rejected(rejected: dict[str, str]) -> None:
    cutoff = (today_ist() - timedelta(days=60)).isoformat()
    keep = {k: v for k, v in rejected.items() if v >= cutoff}
    REJECTED_FILE.write_text(json.dumps(dict(sorted(keep.items())), indent=0) + "\n")


# ── Alert log ─────────────────────────────────────────────────────────

def load_alerted() -> set[str]:
    try:
        return set(json.loads(ALERT_LOG_FILE.read_text())["alerted_ids"])
    except (OSError, ValueError, KeyError):
        return set()


def save_alerted(ids: set[str]) -> None:
    ALERT_LOG_FILE.write_text(json.dumps(
        {"alerted_ids": sorted(ids), "updated_at": iso_now()}, indent=1) + "\n")
