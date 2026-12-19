"""Issuing API keys: API user (group "API"), one-time key mail, approving requests."""
# Standard Library
import logging

# Django
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import (
    Group,
    User,
)
from django.db import (
    IntegrityError,
    transaction,
)
from django.utils import timezone

# dbfv
from api.models import (
    APIKeyRequest,
    ScopedAPIKey,
)
from mails import (
    render as mail_render,
    values as mail_values,
)
from submission.models import (
    ManagerEmail,
    SubmissionGym,
    SubmissionInternational,
    SubmissionJudge,
    SubmissionStarter,
)


logger = logging.getLogger('dbfv.audit')

API_GROUP = 'API'


class TransferError(Exception):
    pass


@transaction.atomic
def transfer_submissions(old_key, new_key):
    """Key change: the new key takes over the applications of the revoked one
    (payment, settlement and status by reference keep working). Returns the
    number moved. Refuses if the new key may not see a state of the old one or
    if a reference exists under both keys."""
    if not old_key.revoked or new_key.revoked:
        raise TransferError('Nur von einem gesperrten auf einen aktiven Key.')
    if not new_key.has_federal_access():
        if old_key.has_federal_access():
            raise TransferError('Der alte Key hatte Bundeszugriff, der neue nicht.')
        missing = set(old_key.allowed_state_ids()) - set(new_key.allowed_state_ids())
        if missing:
            raise TransferError('Der neue Key ist nicht für alle Landesverbände des alten '
                                'freigegeben.')
    # dbfv
    from api.submissions import (  # avoid import cycle
        APIUserConflict,
        _api_user,
    )
    try:
        new_owner = _api_user(new_key)  # applications move to its technical user
    except APIUserConflict:
        raise TransferError('Der technische Benutzer des neuen Keys ist belegt.') from None
    count = 0
    for model in (SubmissionStarter, SubmissionInternational, SubmissionGym, SubmissionJudge):
        moving = model.objects.select_for_update().filter(
            created_via_api=True, api_key_prefix=old_key.prefix)
        clash = sorted(set(moving.values_list('external_reference', flat=True)) & set(
            model.objects.filter(api_key_prefix=new_key.prefix).values_list(
                'external_reference', flat=True)))
        if clash:
            raise TransferError('Diese Referenzen gibt es unter beiden Keys: '
                                + ', '.join(clash[:20]))
        try:
            with transaction.atomic():
                count += moving.update(api_key_prefix=new_key.prefix, user=new_owner)
        except IntegrityError:
            # MySQL/MariaDB: references that differ only in case or accents
            raise TransferError('Einige Referenzen gibt es unter beiden Keys (Groß-/'
                                'Kleinschreibung ignoriert).') from None
    return count

# Permissions a key can be granted through a request, in display order.
REQUESTABLE_PERMISSIONS = [
    'allow_lookup_licenses',
    'allow_lookup_all_states',
    'allow_submit_starter',
    'allow_submit_international',
    'allow_submit_gym',
    'allow_submit_judge',
    'allow_register_payments',
    'allow_read_submissions',
    'allow_export_licenses',
]
# Rights that disclose personal data of the own Landesverband. The endpoints
# behind them additionally require ``sensitive_access`` (see permissions.py),
# so an approval of one of them grants that scope, limited to the key's states.
PERSONAL_DATA_PERMISSIONS = ['allow_read_submissions', 'allow_export_licenses']


def permission_labels(obj):
    """Human-readable list of the granted permissions of a key or request."""
    labels = [
        APIKeyRequest._meta.get_field(name).verbose_name
        for name in REQUESTABLE_PERMISSIONS if getattr(obj, name, False)
    ]
    if isinstance(obj, ScopedAPIKey):
        if obj.federal_access:
            labels.append('Bundes-/Systemzugriff')
        if obj.sensitive_access:
            labels.append('Zugriff auf personen- und finanzbezogene Daten')
    return labels


def _manager_recipients():
    return list(ManagerEmail.objects.values_list('email', flat=True))


def ensure_api_user(api_key):
    """
    Create (once) the user that represents the key holder: member of group
    "API", login disabled. Separate from the technical user that owns
    API-created submissions, so applicant PDFs never go to the key holder.
    """
    if api_key.owner_id:
        return api_key.owner
    username = f'api-owner:{api_key.prefix.encode("utf-8").hex()}'
    first, _, last = (api_key.contact_name or '').partition(' ')
    user, _ = User.objects.get_or_create(
        username=username,
        defaults={
            'first_name': first[:150], 'last_name': (last or api_key.name)[:150],
            'email': api_key.contact_email, 'is_active': False,
            'password': make_password(None),
        },
    )
    group, _ = Group.objects.get_or_create(name=API_GROUP)
    user.groups.add(group)
    ScopedAPIKey.objects.filter(pk=api_key.pk).update(owner=user)
    api_key.owner = user
    return user


def send_key_mail(api_key, plain_key):
    """
    Mail the key and its permissions once to the contact. The plain key exists
    only now; afterwards only its hash is stored. Returns True if delivered.
    """
    if not api_key.contact_email:
        return False
    try:
        sent = mail_render.send(
            'api_key_issued',
            lambda: mail_values.key_issued(api_key, plain_key, permission_labels(api_key)),
            [api_key.contact_email], fail_silently=False,
        )
    except Exception:
        logger.exception('API-Key-Mail für %s konnte nicht zugestellt werden', api_key.prefix)
        return False
    logger.info('API-Key %s per Mail an den Ansprechpartner übermittelt', api_key.prefix)
    return sent == 1


def issue_key(api_key, plain_key):
    """After a key was created: API user + one-time mail. Returns mail delivered."""
    if api_key.contact_email:
        ensure_api_user(api_key)
    return send_key_mail(api_key, plain_key)


@transaction.atomic
def approve_request(key_request, decided_by):
    """
    Create the key described by ``key_request`` (permissions and states as
    currently stored, i.e. possibly adjusted by the DBFV) and mark the request
    approved. Returns (api_key, plain_key); the caller sends the mail after
    the transaction so a mail failure never rolls back the key.
    Returns None if the request was decided in the meantime (double click,
    two people at once), so no second key is created.
    """
    key_request = APIKeyRequest.objects.select_for_update().get(pk=key_request.pk)
    if key_request.status != APIKeyRequest.STATUS_EINGEGANGEN:
        return None
    flags = {name: getattr(key_request, name) for name in REQUESTABLE_PERMISSIONS}
    api_key, plain_key = ScopedAPIKey.objects.create_key(
        name=f'{key_request.organization} (Antrag {key_request.pk})'[:50],
        contact_name=key_request.contact_name,
        contact_email=key_request.email,
        notification_email=key_request.notification_email,
        allowed_ips=key_request.allowed_ips,
        # Submission and settlement endpoints check their own right; the
        # generic write access to master data (e.g. a studio's e-mail address,
        # which receives submission mails) stays a separate admin decision.
        write_allowed=False,
        sensitive_access=any(flags[name] for name in PERSONAL_DATA_PERMISSIONS),
        **flags,
    )
    api_key.allowed_states.set(key_request.states.all())
    key_request.status = APIKeyRequest.STATUS_BEWILLIGT
    key_request.decided_at = timezone.now()
    key_request.decided_by = decided_by
    key_request.api_key = api_key
    key_request.save(update_fields=['status', 'decided_at', 'decided_by', 'api_key'])
    logger.info('API-Key-Antrag %s bewilligt, Key %s erstellt', key_request.pk, api_key.prefix)
    return api_key, plain_key


def reject_request(key_request, decided_by):
    """Returns False if the request was decided in the meantime (e.g. approved
    by someone else at the same moment); then nothing changes and no mail."""
    with transaction.atomic():
        key_request = APIKeyRequest.objects.select_for_update().get(pk=key_request.pk)
        if key_request.status != APIKeyRequest.STATUS_EINGEGANGEN:
            return False
        key_request.status = APIKeyRequest.STATUS_ABGELEHNT
        key_request.decided_at = timezone.now()
        key_request.decided_by = decided_by
        key_request.save(update_fields=['status', 'decided_at', 'decided_by'])
    mail_render.send('api_key_request_rejected', lambda: _request_values(key_request),
                     [key_request.email])
    return True


def _request_values(key_request):
    return mail_values.key_request(
        key_request, permission_labels(key_request),
        [s.name for s in key_request.states.order_by('name')])


def notify_new_request(key_request):
    """Mail the managers and confirm receipt to the applicant (never raises)."""
    managers = _manager_recipients()
    if managers:
        mail_render.send('api_key_request', lambda: _request_values(key_request), managers)
    else:
        logger.warning('API-Key-Antrag %s: keine ManagerEmail hinterlegt', key_request.pk)
    mail_render.send('api_key_request_confirmation', lambda: _request_values(key_request),
                     [key_request.email])
