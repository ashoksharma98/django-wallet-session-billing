r"""
The session lifecycle as one explicit table.

    unassigned -> assigned -> accepted_by_provider -> in_progress -> completed
         \____________\_____________/  (cancel / reject)
                       -> cancelled

Anything not in the table is invalid. Side effects (balance checks, copying the
rate, charging minutes) live in the services that call this module.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from common.exceptions import InvalidTransition, NotAllowed

from .models import ConsultationSession

Status = ConsultationSession.Status
EndedBy = ConsultationSession.EndedBy
EndReason = ConsultationSession.EndReason


class Party(StrEnum):
    OWNER = "owner"  # the session's user
    PROVIDER = "provider"  # the session's assigned provider
    SYSTEM = "system"  # the platform itself (auto-end)


class Action(StrEnum):
    ASSIGN = "assign"
    ACCEPT = "accept"
    REJECT = "reject"
    CANCEL = "cancel"
    START = "start"
    END = "end"
    SYSTEM_END = "system_end"


@dataclass(frozen=True)
class Transition:
    sources: frozenset[str]
    target: str
    parties: frozenset[Party]


def _t(sources, target, *parties) -> Transition:
    return Transition(frozenset(sources), target, frozenset(parties))


TRANSITIONS: dict[Action, Transition] = {
    Action.ASSIGN: _t({Status.UNASSIGNED}, Status.ASSIGNED, Party.OWNER),
    Action.ACCEPT: _t({Status.ASSIGNED}, Status.ACCEPTED_BY_PROVIDER, Party.PROVIDER),
    Action.REJECT: _t({Status.ASSIGNED}, Status.CANCELLED, Party.PROVIDER),
    Action.CANCEL: _t(
        {Status.UNASSIGNED, Status.ASSIGNED, Status.ACCEPTED_BY_PROVIDER},
        Status.CANCELLED,
        Party.OWNER,
    ),
    Action.START: _t({Status.ACCEPTED_BY_PROVIDER}, Status.IN_PROGRESS, Party.OWNER),
    Action.END: _t({Status.IN_PROGRESS}, Status.COMPLETED, Party.OWNER, Party.PROVIDER),
    Action.SYSTEM_END: _t({Status.IN_PROGRESS}, Status.COMPLETED, Party.SYSTEM),
}

# Who ended a session and why, for every transition into a terminal state.
END_RECORDS: dict[tuple[Action, Party], tuple[str, str]] = {
    (Action.REJECT, Party.PROVIDER): (EndedBy.PROVIDER, EndReason.PROVIDER_REJECTED),
    (Action.CANCEL, Party.OWNER): (EndedBy.USER, EndReason.USER_CANCELLED),
    (Action.END, Party.OWNER): (EndedBy.USER, EndReason.USER_ENDED),
    (Action.END, Party.PROVIDER): (EndedBy.PROVIDER, EndReason.PROVIDER_ENDED),
    (Action.SYSTEM_END, Party.SYSTEM): (EndedBy.SYSTEM, EndReason.INSUFFICIENT_BALANCE),
}


def check(session: ConsultationSession, action: Action, party: Party) -> Transition:
    """Raise unless `party` may perform `action` on the session in its current state."""
    transition = TRANSITIONS[action]
    if party not in transition.parties:
        raise NotAllowed(f"The {party} of a session cannot {action} it.")
    if session.status not in transition.sources:
        raise InvalidTransition(f"Cannot {action} a session that is '{session.status}'.")
    return transition


def apply(session: ConsultationSession, action: Action, party: Party, now: datetime) -> None:
    """Check, then move the session to its new state (in memory; the caller saves)."""
    transition = check(session, action, party)
    session.status = transition.target
    end_record = END_RECORDS.get((action, party))
    if end_record:
        session.ended_by, session.end_reason = end_record
        session.ended_at = now
