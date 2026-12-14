from datetime import UTC, datetime

import pytest

from common.exceptions import InvalidTransition, NotAllowed
from consultations import state_machine
from consultations.models import ConsultationSession
from consultations.state_machine import TRANSITIONS, Action, Party

Status = ConsultationSession.Status
NOW = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)

VALID = [
    (action, source, party)
    for action, transition in TRANSITIONS.items()
    for source in transition.sources
    for party in transition.parties
]


@pytest.mark.parametrize(("action", "source", "party"), VALID)
def test_every_transition_in_the_table_is_allowed(action, source, party):
    session = ConsultationSession(status=source)
    state_machine.apply(session, action, party, NOW)
    assert session.status == TRANSITIONS[action].target


INVALID_STATES = [
    (action, source, party)
    for action, transition in TRANSITIONS.items()
    for source in Status.values
    if source not in transition.sources
    for party in transition.parties
]


@pytest.mark.parametrize(("action", "source", "party"), INVALID_STATES)
def test_every_transition_outside_the_table_is_invalid(action, source, party):
    session = ConsultationSession(status=source)
    with pytest.raises(InvalidTransition):
        state_machine.apply(session, action, party, NOW)
    assert session.status == source


@pytest.mark.parametrize(
    ("action", "party"),
    [
        (Action.START, Party.PROVIDER),
        (Action.ACCEPT, Party.OWNER),
        (Action.REJECT, Party.OWNER),
        (Action.CANCEL, Party.PROVIDER),
        (Action.END, Party.SYSTEM),
        (Action.SYSTEM_END, Party.OWNER),
    ],
)
def test_wrong_party_is_not_allowed_even_in_the_right_state(action, party):
    session = ConsultationSession(status=next(iter(TRANSITIONS[action].sources)))
    with pytest.raises(NotAllowed):
        state_machine.apply(session, action, party, NOW)


@pytest.mark.parametrize(
    ("action", "source", "party", "ended_by", "end_reason"),
    [
        (Action.REJECT, Status.ASSIGNED, Party.PROVIDER, "provider", "provider_rejected"),
        (Action.CANCEL, Status.ASSIGNED, Party.OWNER, "user", "user_cancelled"),
        (Action.END, Status.IN_PROGRESS, Party.OWNER, "user", "user_ended"),
        (Action.END, Status.IN_PROGRESS, Party.PROVIDER, "provider", "provider_ended"),
        (Action.SYSTEM_END, Status.IN_PROGRESS, Party.SYSTEM, "system", "insufficient_balance"),
    ],
)
def test_terminal_transitions_record_who_and_why(action, source, party, ended_by, end_reason):
    session = ConsultationSession(status=source)
    state_machine.apply(session, action, party, NOW)
    assert (session.ended_by, session.end_reason, session.ended_at) == (ended_by, end_reason, NOW)
