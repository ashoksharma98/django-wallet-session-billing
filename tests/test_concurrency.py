"""
Concurrency: several threads hit the same row at the same moment, each in its
own database connection and real transaction. Row locks must serialise them.

PostgreSQL only: SQLite has no row-level locks (SELECT ... FOR UPDATE is a no-op).
"""

import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.db.models import Sum

from consultations import services
from payments.services import initiate_recharge, process_callback
from wallet.models import WalletTransaction

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(connection.vendor != "postgresql", reason="needs PostgreSQL row locks"),
    pytest.mark.django_db(transaction=True),  # real commits, visible across connections
]

THREADS = 8


def run_concurrently(target, count: int = THREADS) -> tuple[list, list]:
    """Start `count` threads that call `target()` at the same moment."""
    barrier = threading.Barrier(count)
    results, errors = [], []

    def worker():
        try:
            barrier.wait()
            results.append(target())
        except Exception as exc:  # surfaced by the test's assertions
            errors.append(exc)
        finally:
            connection.close()  # each thread has its own connection

    threads = [threading.Thread(target=worker) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results, errors


def test_simultaneous_duplicate_callbacks_credit_the_wallet_once(make_user):
    user = make_user()
    recharge = initiate_recharge(wallet=user.wallet, amount=Decimal("500.00"))

    results, errors = run_concurrently(
        lambda: process_callback(reference=str(recharge.reference), status="success")
    )

    assert errors == []
    assert sorted(r.already_processed for r in results) == [False] + [True] * (THREADS - 1)
    user.wallet.refresh_from_db()
    assert user.wallet.balance == Decimal("500.00")
    assert WalletTransaction.objects.filter(recharge=recharge).count() == 1


def test_simultaneous_bills_charge_each_minute_once(make_user, make_provider, clock):
    user = make_user(balance="500.00")
    provider = make_provider(rate="50.00")
    session = services.create_session(user=user, provider_id=provider.pk)
    services.accept_session(session_id=session.pk, actor=provider.user)
    services.start_session(session_id=session.pk, actor=user)  # minute 1

    clock.shift(timedelta(seconds=150))  # 2:30 -> minutes 2 and 3 are due

    results, errors = run_concurrently(
        lambda: services.bill_session(session_id=session.pk, actor=user)
    )

    assert errors == []
    assert sum(r.minutes_charged for r in results) == 2  # charged once, by one thread
    debits = WalletTransaction.objects.filter(session=session)
    assert sorted(debits.values_list("minute_number", flat=True)) == [1, 2, 3]
    user.wallet.refresh_from_db()
    assert user.wallet.balance == Decimal("350.00")
    assert user.wallet.balance == Decimal("500.00") - debits.aggregate(s=Sum("amount"))["s"]
