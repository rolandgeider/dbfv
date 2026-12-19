"""
Fill and send automatic mails.

Texts use plain placeholders such as {antragsnummer}; each mail allows only
its own list (mails.registry). Placeholders are filled with prepared text,
never with objects, so an edited text cannot read anything else (unlike a
Django template, which could reach e.g. user.password).

Mails that existed before the online editor keep their old code path as long
as nobody changed their text: compose() then returns the classic result
unchanged, byte for byte.
"""
# Standard Library
import logging
import re

# Django
from django.conf import settings
from django.core.mail import send_mail


logger = logging.getLogger('dbfv.audit')

PLACEHOLDER = re.compile(r'\{([a-z_]+)\}')


def placeholders_in(text):
    return set(PLACEHOLDER.findall(text or ''))


def fill(text, values):
    """Replace known placeholders; anything else in braces stays as written."""
    return PLACEHOLDER.sub(
        lambda m: str(values[m[1]]) if m[1] in values else m[0], text)


def one_line(subject):
    return ' '.join(subject.split())


def override(key):
    """The edited text of ``key`` or None. Before ``migrate`` created the
    table (deploy window) every mail simply keeps its standard text."""
    # Django
    from django.db import (
        OperationalError,
        ProgrammingError,
    )

    # dbfv
    from mails.models import MailTemplate
    try:
        return MailTemplate.objects.filter(key=key).first()
    except (OperationalError, ProgrammingError):
        logger.warning('Mailvorlagen nicht lesbar (migrate gelaufen?), Standardtext für %s', key)
        return None


def compose(key, values, classic=None):
    """
    Subject and text of mail ``key``.

    ``values``: dict of placeholder values, or a callable returning it (only
    called when needed). ``classic``: (subject, body) as rendered by the old
    code; returned unchanged while the text was not edited online.
    """
    # dbfv
    from mails.registry import MAILS

    edited = override(key)
    if edited is None and classic is not None:
        return classic
    mail = MAILS[key]
    subject, body = (edited.subject, edited.body) if edited else (mail.subject, mail.body)
    if classic is None:
        values = values() if callable(values) else values
        return one_line(fill(subject, values)), fill(body, values)
    try:
        values = values() if callable(values) else values
        return one_line(fill(subject, values)), fill(body, values)
    except Exception:
        # An edited text must never block an application: fall back to the
        # mail as it was before.
        logger.exception('Mailvorlage %s nicht anwendbar, Standardtext verwendet', key)
        return classic


def send(key, values, recipients, fail_silently=True):
    """Compose and send one mail; never raises when fail_silently."""
    subject = key
    try:
        subject, body = compose(key, values)
        return send_mail(subject=subject, message=body,
                         from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@dbfv.com'),
                         recipient_list=recipients, fail_silently=False)
    except Exception:
        if not fail_silently:
            raise
        logger.exception('Mail "%s" konnte nicht zugestellt werden', subject)
        return 0
