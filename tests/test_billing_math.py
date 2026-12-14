from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from consultations import billing

T0 = datetime(2026, 12, 14, 10, 0, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("elapsed", "expected"),
    [
        (timedelta(0), 1),  # minute 1 is charged at start
        (timedelta(seconds=59), 1),
        (timedelta(minutes=1), 1),  # exactly 1:00 is still 1 minute
        (timedelta(minutes=1, microseconds=1), 2),  # the next minute begins
        (timedelta(minutes=3), 3),
        (timedelta(minutes=3, seconds=1), 4),
        (timedelta(seconds=-5), 1),  # clock skew never bills less than 1
    ],
)
def test_minutes_due_rounds_up(elapsed, expected):
    assert billing.minutes_due(T0, T0 + elapsed) == expected


def test_paid_until():
    assert billing.paid_until(T0, 3) == T0 + timedelta(minutes=3)


def test_elapsed_seconds_truncates_to_whole_seconds():
    assert billing.elapsed_seconds(T0, T0 + timedelta(seconds=90, milliseconds=999)) == 90


def test_min_start_balance_is_five_minutes():
    assert billing.min_start_balance(Decimal("50.00")) == Decimal("250.00")
