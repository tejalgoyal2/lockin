"""When a scheduled run should scan (the `gate` job of .github/workflows/scan.yml).

The on-time trigger is a Cloudflare Worker (cloudflare/trigger): it dispatches the workflow at 13:58 and 21:58 UTC and this
module makes that trigger wait the two minutes to the slot. GitHub's own cron is only the fallback (it starts runs late
and fires one or two of eight a day, measured Nov-Dec 2026): it fires in the four hours after each slot, and a trigger
there runs a slot nobody scanned, late. Any trigger more than MAX_WAIT before a slot, or after a slot already scanned
(state/last_slot), does nothing and ends in seconds, so no run sits waiting for hours.

Slots are 07:00 and 15:00 in British Columbia, which stays on UTC-7 all year since March 2026: 14:00 and 22:00 UTC.
Standard library only: the gate job runs this before any package is installed.
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

SLOT_HOURS_UTC = (14, 22)
GRACE = timedelta(hours=4)             # a trigger arriving this late after a slot nobody ran still runs it
MAX_WAIT = timedelta(minutes=15)   # the Worker fires 2 min before a slot; a trigger further away does nothing (no hours-long gates)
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
