"""When a scheduled run should scan (the `gate` job of .github/workflows/scan.yml).

GitHub starts a scheduled workflow late on this repo and fires only one or two of eight daily crons (measured Nov-Dec
2026), so a cron set to the wanted hour rarely lands on it. Instead the workflow is triggered every hour and this module turns
each trigger into "wait until the next slot, then scan" or "nothing to do". Only one trigger waits at a time (the
workflow's gate concurrency group); state/last_slot remembers the slot, so the triggers behind it stop at once.
The on-time trigger is a Cloudflare Worker (cloudflare/trigger) that dispatches the workflow at 13:58 and 21:58 UTC, with a
backup at 14:40 / 22:40; the hourly GitHub cron stays as the fallback.

Slots are 07:00 and 15:00 in British Columbia, which stays on UTC-7 all year since March 2026: 14:00 and 22:00 UTC.
Standard library only: the gate job runs this before any package is installed.
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

SLOT_HOURS_UTC = (14, 22)
GRACE = timedelta(hours=4)             # a trigger arriving this late after a slot nobody ran still runs it
MAX_WAIT = timedelta(hours=5, minutes=30)   # a job may run 6 h; a trigger further from its slot leaves it to the next one
STATE = Path("state/last_slot")


def slot_id(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%MZ")


def plan(now: datetime, last_done: str) -> tuple[str, float]:
    """(slot to run, seconds to wait first), or ("", 0) when this trigger has nothing to do."""
    day = now.replace(minute=0, second=0, microsecond=0)
    slots = sorted(day.replace(hour=h) + timedelta(days=d) for d in (-1, 0, 1) for h in SLOT_HOURS_UTC)
    for slot in slots:
        if slot < now - GRACE or slot_id(slot) <= last_done:
            continue
        wait = slot - now
        if wait > MAX_WAIT:
            return "", 0.0
        return slot_id(slot), max(0.0, wait.total_seconds())
    return "", 0.0


def main() -> int:
    last = STATE.read_text(encoding="utf-8").strip() if STATE.is_file() else ""
    slot, wait = plan(datetime.now(timezone.utc), last)
    print(f"slot={slot}")
    print(f"wait={int(wait)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
