"""
Status mails to the association behind an API key (its notification address).

Only API applications are concerned; web applications behave as before. The
mails name the application number, the association's own reference and the
new state, never personal data of the applicant.
"""
# Standard Library
import logging
from collections import defaultdict

# Django
from django.db import transaction
from django.db.models.signals import (
    post_delete,
    post_save,
    pre_save,
)
from django.dispatch import receiver
from django.utils import timezone

# dbfv
from api.models import ScopedAPIKey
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

SUBMISSION_MODELS = (SubmissionStarter, SubmissionInternational, SubmissionGym, SubmissionJudge)
LICENSE_TYPES = {
    SubmissionStarter: 'starter',
    SubmissionInternational: 'international',
    SubmissionGym: 'gym',
    SubmissionJudge: 'judge',
}
LICENSE_LABELS = {
    'starter': 'Starterlizenz',
    'international': 'Internationaler Start',
    'gym': 'Studiolizenz',
    'judge': 'Kampfrichterlizenz',
}

EVENT_APPROVED = 'Bewilligt: die Lizenz ist gültig.'
EVENT_REJECTED = 'Abgelehnt vom DBFV.'
EVENT_RESET = 'Zurück auf „Eingegangen“ gesetzt: die Lizenz ist bis zur erneuten Bewilligung nicht gültig.'
EVENT_DELETED = 'Vom DBFV gelöscht.'
EVENT_RECEIVED = 'Geldeingang beim DBFV bestätigt.'
EVENT_RECEIVED_RESET = 'Bestätigung des Geldeingangs vom DBFV zurückgenommen.'


def _license_type(submission):
    for model, name in LICENSE_TYPES.items():
        if isinstance(submission, model):
            return name
    return ''


def _key_for(prefix):
    return ScopedAPIKey.objects.filter(prefix=prefix).first() if prefix else None


def notify_submissions(submissions, event):
    """One mail per API key listing the affected applications. Sent after
    the surrounding transaction commits, so a rollback sends nothing."""
    by_prefix = defaultdict(list)
    for submission in submissions:
        if submission.created_via_api and submission.api_key_prefix:
            by_prefix[submission.api_key_prefix].append({
                'id': submission.pk,
                'license': LICENSE_LABELS.get(_license_type(submission), ''),
                'reference': submission.external_reference,
            })
    for prefix, items in by_prefix.items():
        transaction.on_commit(lambda prefix=prefix, items=items: _deliver(prefix, items, event))


def _deliver(prefix, items, event):
    api_key = _key_for(prefix)
    recipients = api_key.notification_recipients() if api_key else []
    if not recipients:
        logger.warning('Statusmeldung für Key %s ohne Empfänger: %s', prefix, event)
        return
    mail_render.send('api_status',
                     lambda: mail_values.status_change(api_key, items, event, timezone.localdate()),
                     recipients)


# --- Status changes of API applications (web: DBFV edits the status) --------

def _remember_status(sender, instance, **kwargs):
    instance._previous_status = None
    if instance.pk and instance.created_via_api:
        instance._previous_status = (
            sender.objects.filter(pk=instance.pk)
            .values_list('submission_status', flat=True).first())


def _status_changed(sender, instance, created, **kwargs):
    previous = getattr(instance, '_previous_status', None)
    if created or previous is None or previous == instance.submission_status:
        return
    event = {
        instance.SUBMISSION_STATUS_BEWILLIGT: EVENT_APPROVED,
        instance.SUBMISSION_STATUS_ABGELEHNT: EVENT_REJECTED,
        instance.SUBMISSION_STATUS_EINGEGANGEN: EVENT_RESET,
    }.get(instance.submission_status)
    if event:
        notify_submissions([instance], event)


def _deleted(sender, instance, **kwargs):
    notify_submissions([instance], EVENT_DELETED)


for _model in SUBMISSION_MODELS:
    pre_save.connect(_remember_status, sender=_model, dispatch_uid=f'api-status-pre-{_model.__name__}')
    post_save.connect(_status_changed, sender=_model, dispatch_uid=f'api-status-post-{_model.__name__}')
    post_delete.connect(_deleted, sender=_model, dispatch_uid=f'api-status-del-{_model.__name__}')


# --- Key revoked -----------------------------------------------------------

@receiver(pre_save, sender=ScopedAPIKey, dispatch_uid='api-key-revoked-pre')
def _remember_revoked(sender, instance, **kwargs):
    instance._was_revoked = bool(
        instance.pk and sender.objects.filter(pk=instance.pk, revoked=True).exists())


@receiver(post_save, sender=ScopedAPIKey, dispatch_uid='api-key-revoked-post')
def _key_revoked(sender, instance, created, **kwargs):
    if created or not instance.revoked or getattr(instance, '_was_revoked', True):
        return
    recipients = instance.notification_recipients()
    if not recipients:
        return
    transaction.on_commit(lambda: mail_render.send(
        'api_key_revoked', lambda: mail_values.key_revoked(instance), recipients))
