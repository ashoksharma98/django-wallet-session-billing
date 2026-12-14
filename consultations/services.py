"""
Session lifecycle and per-minute billing.

Conventions:
- Each public function is one transaction. It locks the session row first; the
  wallet, if touched, is locked last (inside wallet.services).
- `now` is read once per operation and passed down, so a final bill, ended_at
  and actual_seconds all use the same instant.
- `actor` is the requesting user, or SYSTEM for automatic actions.
"""

from dataclasses import dataclass
from datetime import datetime

from django.db import IntegrityError, transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from accounts.models import ProviderProfile, User
from common.exceptions import (
    ActiveSessionExists,
    InsufficientBalance,
    InvalidTransition,
    NotFound,
    ProviderBusy,
    ValidationFailed,
)
from wallet import services as wallet_services
from wallet.models import Wallet

from . import billing, state_machine
from .models import ConsultationSession
from .state_machine import Action, Party

Status = ConsultationSession.Status


class _System:
    """The platform itself, as the actor of automatic actions."""

    def __repr__(self) -> str:
        return "SYSTEM"


SYSTEM = _System()
Actor = User | _System


@dataclass(frozen=True)
class BillingResult:
    session: ConsultationSession
    minutes_charged: int


def sessions_visible_to(user: User) -> QuerySet[ConsultationSession]:
    """Sessions where the user is the booking user or the assigned provider."""
    return ConsultationSession.objects.filter(Q(user=user) | Q(provider__user=user))


# --- Create & simple transitions -------------------------------------------------


def create_session(*, user: User, provider_id: int | None = None) -> ConsultationSession:
    """`user` must have the USER role; the API enforces it with the IsUser permission."""
    with transaction.atomic():
        session = ConsultationSession.objects.create(user=user)
        if provider_id is not None:
            _assign(session, Party.OWNER, provider_id)
            session.save()
    return session


@transaction.atomic
def assign_session(*, session_id: int, actor: Actor, provider_id: int) -> ConsultationSession:
    session = _lock(session_id)
    _assign(session, _party(session, actor), provider_id)
    session.save()
    return session


def accept_session(*, session_id: int, actor: Actor) -> ConsultationSession:
    return _simple_transition(session_id, actor, Action.ACCEPT)


def reject_session(*, session_id: int, actor: Actor) -> ConsultationSession:
    return _simple_transition(session_id, actor, Action.REJECT)


def cancel_session(*, session_id: int, actor: Actor) -> ConsultationSession:
    return _simple_transition(session_id, actor, Action.CANCEL)


# --- Start, bill, end ----------------------------------------------------------------


@transaction.atomic
def start_session(*, session_id: int, actor: Actor) -> ConsultationSession:
    """Copy the provider's rate, check the 5-minute minimum, and charge minute 1 in advance."""
    session = _lock(session_id)
    party = _party(session, actor)
    state_machine.check(session, Action.START, party)

    if ConsultationSession.objects.filter(
        user_id=session.user_id, status=Status.IN_PROGRESS
    ).exists():
        raise ActiveSessionExists("You already have a session in progress.")
    if ConsultationSession.objects.filter(
        provider_id=session.provider_id, status=Status.IN_PROGRESS
    ).exists():
        raise ProviderBusy("The provider is in another session right now.")

    rate = session.provider.rate_per_minute
    wallet = Wallet.objects.select_for_update().get(user_id=session.user_id)
    required = billing.min_start_balance(rate)
    if wallet.balance < required:
        raise InsufficientBalance(
            f"Starting needs a balance of at least {required} "
            f"({billing.MIN_START_BALANCE_MINUTES} minutes at {rate}/min); "
            f"current balance is {wallet.balance}."
        )

    now = timezone.now()
    state_machine.apply(session, Action.START, party, now)
    session.rate_per_minute = rate
    session.started_at = now
    session.billed_minutes = 1
    _save_start(session)
    wallet_services.debit(user_id=session.user_id, amount=rate, session=session, minute_number=1)
    return session


@transaction.atomic
def bill_session(*, session_id: int, actor: Actor) -> BillingResult:
    """
    Charge every minute due by now. Safe to call any number of times: a repeat
    within the same minute charges nothing. If the next minute can't be paid,
    the system ends the session.
    """
    session = _lock(session_id)
    _party(session, actor)
    if session.status != Status.IN_PROGRESS:
        raise InvalidTransition(f"Cannot bill a session that is '{session.status}'.")
    charged = _bill_locked(session, timezone.now(), end_on_shortfall=True)
    return BillingResult(session=session, minutes_charged=charged)


@transaction.atomic
def end_session(*, session_id: int, actor: Actor) -> ConsultationSession:
    """End by the user or the provider: run a final bill first, then complete."""
    session = _lock(session_id)
    party = _party(session, actor)
    state_machine.check(session, Action.END, party)
    now = timezone.now()
    _bill_locked(session, now, end_on_shortfall=False)
    _finish(session, Action.END, party, now)
    session.save()
    return session


# --- Internals -------------------------------------------------------------------------


def _lock(session_id: int) -> ConsultationSession:
    try:
        return ConsultationSession.objects.select_for_update().get(pk=session_id)
    except ConsultationSession.DoesNotExist:
        raise NotFound(f"No session with id {session_id}.") from None


def _party(session: ConsultationSession, actor: Actor) -> Party:
    """Map the actor to their role in this session; outsiders get 404, not 403."""
    if actor is SYSTEM:
        return Party.SYSTEM
    if session.user_id == actor.pk:
        return Party.OWNER
    # A ProviderProfile's primary key is its user's id.
    if session.provider_id is not None and session.provider_id == actor.pk:
        return Party.PROVIDER
    raise NotFound(f"No session with id {session.pk}.")


def _simple_transition(session_id: int, actor: Actor, action: Action) -> ConsultationSession:
    with transaction.atomic():
        session = _lock(session_id)
        state_machine.apply(session, action, _party(session, actor), timezone.now())
        session.save()
    return session


def _assign(session: ConsultationSession, party: Party, provider_id: int) -> None:
    state_machine.check(session, Action.ASSIGN, party)
    provider = ProviderProfile.objects.filter(pk=provider_id).first()
    if provider is None:
        raise ValidationFailed(f"No provider with id {provider_id}.")
    state_machine.apply(session, Action.ASSIGN, party, timezone.now())
    session.provider = provider


def _save_start(session: ConsultationSession) -> None:
    """
    The exists() checks above can't see a concurrent start that hasn't committed
    yet; the partial unique constraints catch that race. Translate it into the
    same errors as the checks.
    """
    try:
        with transaction.atomic():
            session.save()
    except IntegrityError:
        if ConsultationSession.objects.filter(
            user_id=session.user_id, status=Status.IN_PROGRESS
        ).exists():
            raise ActiveSessionExists("You already have a session in progress.") from None
        raise ProviderBusy("The provider is in another session right now.") from None


def _bill_locked(session: ConsultationSession, now: datetime, *, end_on_shortfall: bool) -> int:
    """
    Charge minutes billed+1 .. due, one ledger row each, stopping at the first
    one the wallet can't cover. The caller must hold the session lock.
    """
    due = billing.minutes_due(session.started_at, now)
    charged = 0
    for minute in range(session.billed_minutes + 1, due + 1):
        try:
            wallet_services.debit(
                user_id=session.user_id,
                amount=session.rate_per_minute,
                session=session,
                minute_number=minute,
            )
        except InsufficientBalance:
            if end_on_shortfall:
                _finish(session, Action.SYSTEM_END, Party.SYSTEM, now)
            break
        session.billed_minutes = minute
        charged += 1
    session.save()
    return charged


def _finish(session: ConsultationSession, action: Action, party: Party, now: datetime) -> None:
    state_machine.apply(session, action, party, now)
    session.actual_seconds = billing.elapsed_seconds(session.started_at, now)
