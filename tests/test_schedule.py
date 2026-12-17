from datetime import datetime, timezone

from scanner.schedule import plan


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def test_early_trigger_waits_for_the_slot():
    assert plan(at("2026-11-16 13:58"), "2026-11-15T22:00Z") == ("2026-11-16T14:00Z", 120)


def test_trigger_too_far_from_the_slot_does_nothing():
    assert plan(at("2026-11-16 06:25"), "2026-11-15T22:00Z") == ("", 0.0)
    assert plan(at("2026-11-16 10:40"), "2026-11-15T22:00Z") == ("", 0.0)       # no hours-long waits


def test_late_trigger_runs_a_missed_slot_at_once():
    assert plan(at("2026-11-16 16:10"), "2026-11-15T22:00Z") == ("2026-11-16T14:00Z", 0.0)


def test_slot_already_done_moves_to_the_next_one():
    assert plan(at("2026-11-16 21:50"), "2026-11-16T14:00Z") == ("2026-11-16T22:00Z", 600)
    assert plan(at("2026-11-16 16:40"), "2026-11-16T14:00Z") == ("", 0.0)
    assert plan(at("2026-11-16 14:20"), "2026-11-16T14:00Z") == ("", 0.0)


def test_slot_missed_by_more_than_the_grace_is_skipped():
    assert plan(at("2026-11-16 18:30"), "2026-11-15T22:00Z") == ("", 0.0)
    assert plan(at("2026-11-16 21:55"), "2026-11-15T22:00Z") == ("2026-11-16T22:00Z", 300)


def test_evening_slot_after_midnight_utc():
    assert plan(at("2026-11-17 00:00"), "2026-11-16T14:00Z") == ("2026-11-16T22:00Z", 0.0)
