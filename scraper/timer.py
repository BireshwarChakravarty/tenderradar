"""
TenderRadar: timer that starts scans and the audit on time.

GitHub runs scheduled workflows on a best-effort basis: since late November
2026 it has skipped most scheduled runs of this repository and started the
rest hours late. A run started by a workflow through the API
(workflow_dispatch) is not affected. So .github/workflows/timer.yml runs this
every 20 minutes; whenever one of those gets through, it starts any scan or
audit whose slot has passed without a run since.

Needs GH_TOKEN (the workflow's own token, with actions: write) and REPO
("owner/name"). Run: python scraper/timer.py
"""
import json
import logging
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

log = logging.getLogger("Timer")

API = "https://api.github.com"
# Slots in UTC, as (hour, minute). The scan at 02:37 UTC (08:07 IST) is the
# first of the day, so it also sends the morning digest.
SCHEDULE = {
    "scrape.yml":       {"slots": [(2, 37), (8, 37), (14, 37), (20, 37)], "inputs": {"mode": "auto"}},
    "verify-dates.yml": {"slots": [(22, 17)], "inputs": {}},      # 03:47 IST
}


def last_slot(now: datetime, slots: list[tuple[int, int]]) -> datetime:
    """The most recent slot at or before `now` (UTC)."""
    times = [now.replace(hour=h, minute=m, second=0, microsecond=0) - timedelta(days=d)
             for d in (0, 1) for h, m in slots]
    return max(t for t in times if t <= now)


def _call(method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        API + path, method=method, data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
    return json.loads(raw) if raw else {}


def runs_since(repo: str, workflow: str, since: datetime) -> int:
    q = urllib.parse.urlencode({"created": ">=" + since.strftime("%Y-%m-%dT%H:%M:%SZ"), "per_page": 1})
    return _call("GET", f"/repos/{repo}/actions/workflows/{workflow}/runs?{q}").get("total_count", 0)


def dispatch(repo: str, workflow: str, inputs: dict) -> None:
    _call("POST", f"/repos/{repo}/actions/workflows/{workflow}/dispatches", {"ref": "main", "inputs": inputs})


def run(now: datetime | None = None) -> list[str]:
    """Starts what is due. Returns the workflows started."""
    now = now or datetime.now(timezone.utc)
    repo = os.environ["REPO"]
    started = []
    for workflow, cfg in SCHEDULE.items():
        slot = last_slot(now, cfg["slots"])
        n = runs_since(repo, workflow, slot)
        if n:
            log.info("%s: already ran since the %s UTC slot", workflow, f"{slot:%d %b %H:%M}")
            continue
        dispatch(repo, workflow, cfg["inputs"])
        log.info("%s: no run since the %s UTC slot, started one", workflow, f"{slot:%d %b %H:%M}")
        started.append(workflow)
    return started


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
                        datefmt="%H:%M:%S", stream=sys.stdout)
    try:
        run()
    except urllib.error.HTTPError as e:
        log.error("GitHub refused: HTTP %s %s", e.code, e.read()[:300])
        sys.exit(1)
