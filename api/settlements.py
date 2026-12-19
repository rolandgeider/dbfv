"""
Settlement of fees a state association collected itself (e.g. NRW).

The association reports via API which of its paid API applications it has
transferred to the DBFV (date + payment reference, one or many per call, so
both single and collective transfers work). The DBFV confirms receipt on the
page "Abrechnung Landesverbände" (api/settlement_views.py) or in the admin.
Both states are readable by the association.
"""
# Standard Library
import logging

# Django
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

# Third Party
from drf_spectacular.utils import (
    OpenApiParameter,
    extend_schema,
)
from rest_framework import (
    serializers,
    status,
)
from rest_framework.response import Response
from rest_framework.views import APIView

# dbfv
from api.access import api_key_from_request
from api.submissions import _state_allowed
from mails import (
    render as mail_render,
    values as mail_values,
)
from submission.models import (
    SubmissionGym,
    SubmissionInternational,
    SubmissionJudge,
    SubmissionStarter,
)


logger = logging.getLogger('dbfv.audit')

MODELS = {
    'starter': SubmissionStarter,
    'international': SubmissionInternational,
    'gym': SubmissionGym,
    'judge': SubmissionJudge,
}
NONE = SubmissionStarter.SETTLEMENT_NONE
TRANSFERRED = SubmissionStarter.SETTLEMENT_TRANSFERRED
PAID = SubmissionStarter.PAYMENT_STATUS_PAID
RECEIVED = SubmissionStarter.SETTLEMENT_RECEIVED


def amount_cents(submission):
    """Collected amount: the registered payment, else the fee of its type."""
    if submission.payment_amount_cents is not None:
        return submission.payment_amount_cents
    return submission.FEE * 100


def submission_state_id(submission):
    """Landesverband of an application (Starter/International via the gym)."""
    if isinstance(submission, (SubmissionStarter, SubmissionInternational)):
        return submission.gym.state_id if submission.gym_id else None
    return submission.state_id


def settlement_queryset(model):
    """Paid API applications whose fee a state association collected itself."""
    return model.objects.filter(created_via_api=True, payment_status=PAID)


LICENSE_LABELS = {
    'starter': 'Starterlizenzen',
    'international': 'Internationale Starts',
    'gym': 'Studiolizenzen',
    'judge': 'Kampfrichterlizenzen',
}


def notify_settlement_reported(request, api_key, data, submissions):
    """Tell the DBFV office (ManagerEmail) that an association reported a
    transfer, so the receipt can be checked against the bank statement."""
    # dbfv
    from api.provisioning import _manager_recipients  # avoid import cycle

    recipients = _manager_recipients()
    if not recipients:
        logger.warning('Abrechnung %s gemeldet, aber keine ManagerEmail hinterlegt',
                       api_key.prefix)
        return
    count = len(submissions)
    values = {
        'verband': api_key.name,
        'verwendungszweck': data['reference'],
        'datum': data['transferred_at'].strftime('%d.%m.%Y'),
        'lizenzart': LICENSE_LABELS[data['license_type']],
        'anzahl': '1 Antrag' if count == 1 else f'{count} Anträge',
        'summe': mail_values.euro(sum(amount_cents(s) for s in submissions)),
        'antraege': '\n'.join(
            f'* Nr. {s.pk}, {s.get_name} (Referenz {s.external_reference})' for s in submissions),
        'link': request.build_absolute_uri(
            reverse('settlement-overview') + f"?typ={data['license_type']}&status={TRANSFERRED}"),
    }
    mail_render.send('settlement_reported', values, recipients)


def confirm_received(queryset):
    """DBFV confirms receipt of the money (today). Returns the number changed.
    The association gets a status mail."""
    # dbfv
    from api.notifications import (
        EVENT_RECEIVED,
        notify_submissions,
    )
    model = queryset.model
    with transaction.atomic():
        # Locked, so two clicks at once confirm (and mail) each one only once.
        pending = list(model.objects.select_for_update().filter(
            pk__in=list(queryset.values_list('pk', flat=True))).exclude(
            settlement_status=RECEIVED))
        count = model.objects.filter(pk__in=[s.pk for s in pending]).update(
            settlement_status=RECEIVED, settlement_received_at=timezone.localdate(),
        )
        notify_submissions(pending, EVENT_RECEIVED)
    return count


def reset_received(queryset):
    """Withdraw a receipt confirmation; back to the reported state."""
    # dbfv
    from api.notifications import (
        EVENT_RECEIVED_RESET,
        notify_submissions,
    )
    model = queryset.model
    with transaction.atomic():
        # Locked, so two clicks at once reset (and mail) each one only once.
        affected = list(model.objects.select_for_update().filter(
            pk__in=list(queryset.values_list('pk', flat=True)),
            settlement_status=RECEIVED))
        received = model.objects.filter(pk__in=[s.pk for s in affected])
        received.filter(settlement_transferred_at__isnull=False).update(
            settlement_status=TRANSFERRED, settlement_received_at=None)
        received.filter(settlement_transferred_at__isnull=True).update(
            settlement_status=NONE, settlement_received_at=None)
        notify_submissions(affected, EVENT_RECEIVED_RESET)
    return len(affected)


class SettlementRequestSerializer(serializers.Serializer):
    license_type = serializers.ChoiceField(choices=sorted(MODELS))
    external_references = serializers.ListField(
        child=serializers.CharField(max_length=120), min_length=1, max_length=500,
        help_text='external_reference der eigenen, bezahlten API-Anträge, die in dieser '
                  'Überweisung enthalten sind.',
    )
    transferred_at = serializers.DateField(help_text='Datum der Überweisung an den DBFV.')
    reference = serializers.CharField(max_length=120,
                                      help_text='Verwendungszweck der Überweisung.')

    def validate_transferred_at(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError('Das Überweisungsdatum liegt in der Zukunft.')
        if value.year < 2020:
            raise serializers.ValidationError('Das Überweisungsdatum ist zu alt.')
        return value


class SettlementItemSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    external_reference = serializers.CharField()
    payment_status = serializers.CharField()
    settlement_status = serializers.CharField()
    settlement_reference = serializers.CharField()
    settlement_transferred_at = serializers.DateField(allow_null=True)
    settlement_received_at = serializers.DateField(allow_null=True)


class SettlementResponseSerializer(serializers.Serializer):
    license_type = serializers.CharField()
    count = serializers.IntegerField()
    total_cents = serializers.IntegerField()
    submissions = SettlementItemSerializer(many=True)


def _item(submission):
    return {
        'id': submission.pk,
        'external_reference': submission.external_reference,
        'payment_status': submission.payment_status,
        'settlement_status': submission.settlement_status,
        'settlement_reference': submission.settlement_reference,
        'settlement_transferred_at': submission.settlement_transferred_at,
        'settlement_received_at': submission.settlement_received_at,
    }


class SettlementView(APIView):
    """Abrechnung selbst kassierter Gebühren mit dem DBFV."""

    # POST needs this right instead of the generic write_allowed (permissions.py).
    api_submission_permission_flag = 'allow_register_payments'

    def _key(self, request):
        api_key = api_key_from_request(request)
        if not api_key or not api_key.allow_register_payments:
            return None
        return api_key

    @extend_schema(
        parameters=[
            OpenApiParameter('license_type', str, required=True, enum=sorted(MODELS)),
            OpenApiParameter('settlement_status', str,
                             enum=[c[0] for c in SubmissionStarter.SETTLEMENT_STATUS]),
        ],
        responses=SettlementResponseSerializer,
    )
    def get(self, request):
        """Bezahlte eigene API-Anträge mit ihrem Abrechnungsstand."""
        api_key = self._key(request)
        if api_key is None:
            return Response({'detail': 'Dieser API-Key darf keine Zahlungen abrechnen.'},
                            status=status.HTTP_403_FORBIDDEN)
        model = MODELS.get(request.query_params.get('license_type', ''))
        if model is None:
            return Response({'license_type': [f'Einer von: {", ".join(sorted(MODELS))}.']},
                            status=status.HTTP_400_BAD_REQUEST)
        queryset = model.objects.filter(
            created_via_api=True, api_key_prefix=api_key.prefix, payment_status=PAID,
        ).order_by('pk')
        wanted = request.query_params.get('settlement_status')
        if wanted:
            queryset = queryset.filter(settlement_status=wanted)
        # Same scope as for payments: only the key's current states.
        if model in (SubmissionStarter, SubmissionInternational):
            queryset = queryset.select_related('gym')
        subs = [s for s in queryset if _state_allowed(api_key, submission_state_id(s))]
        return Response({
            'license_type': request.query_params['license_type'], 'count': len(subs),
            'total_cents': sum(amount_cents(s) for s in subs),
            'submissions': [_item(s) for s in subs],
        })

    @extend_schema(request=SettlementRequestSerializer, responses=SettlementResponseSerializer)
    def post(self, request):
        """Überweisung an den DBFV für eigene, bezahlte API-Anträge melden."""
        api_key = self._key(request)
        if api_key is None:
            return Response({'detail': 'Dieser API-Key darf keine Zahlungen abrechnen.'},
                            status=status.HTTP_403_FORBIDDEN)
        serializer = SettlementRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        model = MODELS[data['license_type']]
        references = list(dict.fromkeys(data['external_references']))

        with transaction.atomic():
            found = {
                s.external_reference: s for s in model.objects.select_for_update().filter(
                    created_via_api=True, api_key_prefix=api_key.prefix,
                    external_reference__in=references,
                )
            }
            missing = [r for r in references if r not in found]
            if missing:
                return Response({'external_references': [
                    'Nicht gefunden (nur eigene API-Anträge): ' + ', '.join(missing)]},
                    status=status.HTTP_400_BAD_REQUEST)
            outside = [r for r in references
                       if not _state_allowed(api_key, submission_state_id(found[r]))]
            if outside:
                return Response({'detail': 'Außerhalb des erlaubten Landesverbands: '
                                           + ', '.join(outside)},
                                status=status.HTTP_403_FORBIDDEN)
            unpaid = [r for r in references if found[r].payment_status != PAID]
            if unpaid:
                return Response({'external_references': [
                    'Nicht als bezahlt registriert: ' + ', '.join(unpaid)]},
                    status=status.HTTP_400_BAD_REQUEST)
            # Repeating the same report is harmless (also after the DBFV
            # confirmed). If the DBFV confirmed the receipt before the report
            # came in, the report only adds reference and date. Anything else
            # already settled must not be overwritten.
            def same_report(s):
                return (s.settlement_reference == data['reference']
                        and s.settlement_transferred_at == data['transferred_at'])

            def confirmed_unreported(s):
                return s.settlement_status == RECEIVED and not s.settlement_transferred_at

            conflicts = [
                r for r in references
                if found[r].settlement_status != NONE
                and not same_report(found[r]) and not confirmed_unreported(found[r])
            ]
            if conflicts:
                return Response({'external_references': [
                    'Bereits abgerechnet: ' + ', '.join(conflicts)]},
                    status=status.HTTP_409_CONFLICT)
            newly_reported = [s.pk for s in found.values() if s.settlement_status == NONE]
            model.objects.filter(
                pk__in=[s.pk for s in found.values() if confirmed_unreported(s)]).update(
                settlement_reference=data['reference'],
                settlement_transferred_at=data['transferred_at'],
            )
            model.objects.filter(pk__in=newly_reported).update(
                settlement_status=TRANSFERRED, settlement_reference=data['reference'],
                settlement_transferred_at=data['transferred_at'],
            )
        logger.info('Abrechnung %s: %s %s-Anträge an DBFV überwiesen (%s)',
                    api_key.prefix, len(references), data['license_type'], data['reference'])
        submissions = list(
            model.objects.filter(pk__in=[s.pk for s in found.values()]).order_by('pk'))
        if newly_reported:
            notify_settlement_reported(
                request, api_key, data, [s for s in submissions if s.pk in newly_reported])
        return Response({
            'license_type': data['license_type'], 'count': len(references),
            'total_cents': sum(amount_cents(s) for s in submissions),
            'submissions': [_item(s) for s in submissions],
        })


class SubmissionStatusItemSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    license_type = serializers.CharField()
    external_reference = serializers.CharField()
    status = serializers.CharField()
    status_display = serializers.CharField()
    payment_status = serializers.CharField()
    settlement_status = serializers.CharField()
    settlement_received_at = serializers.DateField(allow_null=True)


class SubmissionStatusView(APIView):
    """Stand der eigenen API-Anträge über die eigene Referenz, ohne Personendaten.

    Jeder gültige Key sieht nur Anträge, die er selbst angelegt hat."""

    @extend_schema(
        parameters=[
            OpenApiParameter('license_type', str, required=True, enum=sorted(MODELS)),
            OpenApiParameter('external_reference', str, required=True,
                             description='Eigene Referenz; mehrere mit Komma getrennt (max. 100).'),
        ],
        responses=SubmissionStatusItemSerializer(many=True),
    )
    def get(self, request):
        api_key = api_key_from_request(request)
        license_type = request.query_params.get('license_type', '')
        model = MODELS.get(license_type)
        if model is None:
            return Response({'license_type': [f'Einer von: {", ".join(sorted(MODELS))}.']},
                            status=status.HTTP_400_BAD_REQUEST)
        refs = [r.strip() for r in request.query_params.get('external_reference', '').split(',')
                if r.strip()]
        if not refs or len(refs) > 100:
            return Response({'external_reference': ['1 bis 100 Referenzen angeben.']},
                            status=status.HTTP_400_BAD_REQUEST)
        found = model.objects.filter(
            created_via_api=True, api_key_prefix=api_key.prefix, external_reference__in=refs,
        ).order_by('pk')
        return Response([{
            'id': s.pk,
            'license_type': license_type,
            'external_reference': s.external_reference,
            'status': s.submission_status,
            'status_display': s.get_submission_status_display(),
            'payment_status': s.payment_status,
            'settlement_status': s.settlement_status,
            'settlement_received_at': s.settlement_received_at,
        } for s in found if s.external_reference in refs])  # exact, see _existing
