from django.core.management.base import BaseCommand

from common.exceptions import InvalidTransition
from consultations.models import ConsultationSession
from consultations.services import SYSTEM, bill_session


class Command(BaseCommand):
    help = "Bill every in-progress session once. Run it periodically (for example, from cron)."

    def handle(self, *args, **options):
        ids = ConsultationSession.objects.filter(
            status=ConsultationSession.Status.IN_PROGRESS
        ).values_list("id", flat=True)
        billed = ended = 0
        for session_id in ids:
            try:
                result = bill_session(session_id=session_id, actor=SYSTEM)
            except InvalidTransition:
                continue  # ended between the query and the bill
            billed += result.minutes_charged
            ended += result.session.status == ConsultationSession.Status.COMPLETED
        self.stdout.write(f"Charged {billed} minute(s); {ended} session(s) ended by the system.")
