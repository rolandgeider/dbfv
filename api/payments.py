"""
Register the payment of an existing API application afterwards.

For associations that invoice first (application -> number -> invoice ->
payment): the application is created without payment or as "pending", and
once the money is in, the association marks it as paid here. Same rules as a
payment sent along on creation (amount = fee, reference required, the switch
"auto_approve_paid" approves it at once). After that it can be settled with
the DBFV like any other paid application (api/settlements.py).
"""
# Standard Library
import logging

# Django
from django.db import transaction
from django.utils import timezone

# Third Party
from drf_spectacular.utils import extend_schema
from rest_framework import (
    serializers,
    status,
)
from rest_framework.response import Response
from rest_framework.views import APIView

# dbfv
from api.access import api_key_from_request
from api.settlements import (
    LICENSE_LABELS,
    MODELS,
    PAID,
    submission_state_id,
)
from api.submissions import (
    PaymentSerializer,
    _state_allowed,
    send_license_pdf,
)
from mails import render as mail_render
from submission.models import SubmissionGym


logger = logging.getLogger('dbfv.audit')

PAYMENT_FIELDS = ['payment_status', 'payment_method', 'payment_reference',
                  'payment_amount_cents', 'payment_received_at', 'payment_note']


class PaymentUpdateSerializer(serializers.Serializer):
    license_type = serializers.ChoiceField(choices=sorted(MODELS))
    external_reference = serializers.CharField(max_length=120,
                                               help_text='Eigene Referenz des Antrags.')
    payment = PaymentSerializer()

    def validate_payment(self, value):
        if value['status'] != PAID:
            raise serializers.ValidationError(
                'Nachträglich kann nur eine Zahlung als "paid" registriert werden.')
        return value


class PaymentUpdateResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    license_type = serializers.CharField()
    external_reference = serializers.CharField()
    status = serializers.CharField()
    status_display = serializers.CharField()
    payment_status = serializers.CharField()
    unchanged = serializers.BooleanField()


def _other_year(submission):
    """The licence is for the year of the application (as everywhere in the
    system). Paid in a later year, the DBFV decides by hand."""
    return submission.creation_date.year != timezone.localdate().year


def _next_step(api_key, submission, approved):
    if approved:
        return ('Der Antrag wurde damit automatisch bewilligt'
                + (', das Lizenz-PDF geht an den Antragsteller'
                   if submission.license_pdf_goes_out() else '')
                + '. Für den DBFV ist nichts zu tun.')
    if submission.submission_status == submission.SUBMISSION_STATUS_BEWILLIGT:
        return 'Der Antrag ist bereits bewilligt. Für den DBFV ist nichts zu tun:'
    if _other_year(submission):
        year = submission.creation_date.year
        return (f'Achtung: Der Antrag ist von {year}, die Lizenz gilt damit für {year}.'
                + (' Er wurde deshalb nicht automatisch bewilligt.'
                   if api_key.auto_approve_paid else '')
                + ' Bitte prüfen:')
    return 'Der Antrag kann jetzt bewilligt werden:'


def _notify_dbfv(request, api_key, license_type, submission, approved):
    """The money went to the association, not to the DBFV: tell the office.
    Never fails the request: the payment is stored already."""
    # dbfv
    from api.provisioning import _manager_recipients  # avoid import cycle

    recipients = _manager_recipients()
    if not recipients:
        logger.warning('Zahlung für %s %s registriert, aber keine ManagerEmail hinterlegt',
                       license_type, submission.pk)
        return

    def values():
        paid_at = timezone.localtime(submission.payment_received_at)
        return {
            'verband': api_key.name,
            'antragsnummer': submission.pk,
            'name': submission.get_name,
            'lizenzart': LICENSE_LABELS[license_type],
            'referenz': submission.external_reference,
            'zahlungsreferenz': submission.payment_reference,
            'datum': paid_at.strftime('%d.%m.%Y'),
            'naechster_schritt': _next_step(api_key, submission, approved),
            'link': request.build_absolute_uri(submission.get_absolute_url()),
        }

    mail_render.send('payment_registered', values, recipients)


class PaymentUpdateView(APIView):
    """Zahlung für einen bestehenden eigenen API-Antrag nachträglich registrieren."""

    api_submission_permission_flag = 'allow_register_payments'

    @extend_schema(request=PaymentUpdateSerializer, responses=PaymentUpdateResponseSerializer)
    def post(self, request):
        api_key = api_key_from_request(request)
        if not api_key or not api_key.allow_register_payments:
            return Response({'detail': 'Dieser API-Key darf keine Zahlungen registrieren.'},
                            status=status.HTTP_403_FORBIDDEN)
        serializer = PaymentUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        license_type = data['license_type']
        payment = data['payment']
        model = MODELS[license_type]

        with transaction.atomic():
            submission = model.objects.select_for_update().filter(
                created_via_api=True, api_key_prefix=api_key.prefix,
                external_reference=data['external_reference'],
            ).first()
            # MySQL/MariaDB compare case-insensitively; references are exact.
            if submission is not None and (
                    submission.external_reference != data['external_reference']):
                submission = None
            if submission is None:
                return Response({'external_reference': [
                    'Nicht gefunden (nur eigene API-Anträge).']},
                    status=status.HTTP_404_NOT_FOUND)
            # Same scope as on creation: only the key's current states.
            if not _state_allowed(api_key, submission_state_id(submission)):
                return Response(
                    {'detail': 'Der Antrag liegt außerhalb des erlaubten Landesverbands.'},
                    status=status.HTTP_403_FORBIDDEN)

            if submission.payment_status == PAID:
                # A retry of the same message is harmless; a different payment
                # must not overwrite one that may already be settled.
                same = (submission.payment_reference == payment['reference']
                        and submission.payment_amount_cents == payment['amount_cents'])
                if not same:
                    return Response({'payment': [
                        'Für diesen Antrag ist bereits eine andere Zahlung registriert.']},
                        status=status.HTTP_409_CONFLICT)
                return Response(self._payload(license_type, submission, unchanged=True))

            if submission.submission_status == submission.SUBMISSION_STATUS_ABGELEHNT:
                return Response({'detail': 'Der Antrag wurde vom DBFV abgelehnt.'},
                                status=status.HTTP_409_CONFLICT)

            fee_cents = submission.FEE * 100
            if payment['amount_cents'] != fee_cents:
                return Response({'payment': {'amount_cents': [
                    f'Der Betrag muss der Gebühr von {submission.FEE} € entsprechen '
                    f'({fee_cents} Cent).']}}, status=status.HTTP_400_BAD_REQUEST)

            submission.payment_status = PAID
            submission.payment_method = payment.get('method', '') or submission.payment_method
            submission.payment_reference = payment['reference']
            submission.payment_amount_cents = payment['amount_cents']
            submission.payment_received_at = payment.get('received_at') or timezone.now()
            if payment.get('note'):
                submission.payment_note = payment['note']
            approve = (api_key.auto_approve_paid and submission.submission_status
                       == submission.SUBMISSION_STATUS_EINGEGANGEN
                       and not _other_year(submission))
            # Payment fields only: the model sends the license PDF when the
            # status is saved, which must not happen inside this transaction.
            submission.save(update_fields=PAYMENT_FIELDS)
            if approve:
                # Like the auto-approval on creation: no status signal (the
                # association gets the state in this response), PDF after commit.
                model.objects.filter(pk=submission.pk).update(
                    submission_status=submission.SUBMISSION_STATUS_BEWILLIGT)
                submission.submission_status = submission.SUBMISSION_STATUS_BEWILLIGT
                if isinstance(submission, SubmissionGym) and submission.gym_id:
                    submission.gym.is_active = True
                    submission.gym.save(update_fields=['is_active'])

        logger.info('API-Antrag %s %s nachträglich bezahlt gemeldet (%s)%s',
                    license_type, submission.pk, api_key.prefix,
                    ', sofort bewilligt' if approve else '')
        if approve:
            send_license_pdf(submission)
        _notify_dbfv(request, api_key, license_type, submission, approve)
        return Response(self._payload(license_type, submission, unchanged=False))

    @staticmethod
    def _payload(license_type, submission, unchanged):
        return {
            'id': submission.pk,
            'license_type': license_type,
            'external_reference': submission.external_reference,
            'status': submission.submission_status,
            'status_display': submission.get_submission_status_display(),
            'payment_status': submission.payment_status,
            'unchanged': unchanged,
        }
