"""
Pure billing arithmetic: no database, no clock. Callers pass in the times.

Billing is in advance, rounded up: a minute is charged the moment it begins.
One formula serves both periodic billing and the final bill at end:

    minutes_due = max(1, ceil(elapsed / 60s))

    0:00 -> 1    1:00 -> 1    1:00.000001 -> 2    3:00 -> 3    3:01 -> 4
"""

from datetime import datetime, timedelta
from decimal import Decimal

MINUTE = timedelta(minutes=1)
MIN_START_BALANCE_MINUTES = 5


def minutes_due(started_at: datetime, now: datetime) -> int:
    elapsed = now - started_at
    full, remainder = divmod(elapsed, MINUTE)  # exact integer arithmetic on timedeltas
    return max(1, full + (1 if remainder else 0))


def paid_until(started_at: datetime, billed_minutes: int) -> datetime:
    return started_at + billed_minutes * MINUTE


def elapsed_seconds(started_at: datetime, ended_at: datetime) -> int:
    return max(0, (ended_at - started_at) // timedelta(seconds=1))


def min_start_balance(rate_per_minute: Decimal) -> Decimal:
    return rate_per_minute * MIN_START_BALANCE_MINUTES
