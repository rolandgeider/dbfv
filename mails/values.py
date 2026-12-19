"""
Placeholder values for each mail, built from the objects the old code used.

Blocks of the classic submission mails (details, bank transfer) are cut from
the existing template files and rendered with the same context, so the
standard text of the editor and the old mail cannot drift apart.
"""
# Django
from django.template import engines
from django.template.loader import (
    get_template,
    render_to_string,
)
from django.utils import timezone


PAYMENT_INCLUDE = '{% include "tags/email_payment_block.html" %}'
BANK_START = '{% if is_user'
BANK_END = '{% endif %}'


def _render_fragment(source, context):
    return engines['django'].from_string(source).render(context)


def _submission_parts(template_name):
    """(details, bank) template sources of a classic submission mail."""
    source = get_template(template_name).template.source
    _heading, rest = source.split('\n\n', 1)
    details, after = rest.split(PAYMENT_INCLUDE, 1)
    bank = ''
    if BANK_START in after:
        start = after.index(BANK_START)
        end = after.rindex(BANK_END) + len(BANK_END)
        bank = after[start:end]
    return details, bank


def new_submission(submission, context):
    """Values for the mail about a new application (one recipient)."""
    details, bank = _submission_parts(submission.get_email_template())
    return {
        'antragsnummer': submission.pk,
        'lizenzart': submission.get_license_type(),
        'name': submission.get_name,
        'gebuehr': submission.FEE,
        'antragsdaten': _render_fragment(details, context),
        'zahlung': render_to_string('tags/email_payment_block.html', context),
        'ueberweisung': _render_fragment(bank, context) if bank else '',
    }


def license_pdf(submission):
    return {
        'nachname': submission.last_name,
        'vorname': submission.first_name,
        'name': submission.get_name,
        'jahr': submission.creation_date.year,
        'antragsnummer': submission.pk,
    }


def gym_without_email(submission):
    gym = submission.gym
    return {
        'studio_nr': gym.pk,
        'studio_name': gym.name,
        'bundesland': gym.state.name,
        'antragsnummer': submission.pk,
        'name': submission.get_name,
    }


def password_reset(context):
    # Django
    from django.urls import reverse
    link = '{}://{}{}'.format(
        context['protocol'], context['domain'],
        reverse('password_reset_confirm', kwargs={'uidb64': context['uid'],
                                                  'token': context['token']}))
    return {
        'seite': context['site_name'],
        'link': link,
        'benutzername': context['user'].get_username(),
    }


def _bullets(labels, empty='  - keine'):
    return '\n'.join(f'  - {label}' for label in labels) or empty


def key_request(key_request, permissions, states):
    return {
        'antragsnummer': key_request.pk,
        'organisation': key_request.organization,
        'ansprechpartner': key_request.contact_name,
        'email': key_request.email,
        'benachrichtigung': key_request.notification_email or 'wie E-Mail',
        'telefon': key_request.phone or '-',
        'landesverbaende': ', '.join(states) or '-',
        'server_ips': key_request.allowed_ips or '-',
        'rechte': _bullets(permissions),
        'verwendungszweck': key_request.intended_use or '-',
    }


def _key(api_key):
    states = list(api_key.allowed_states.order_by('name').values_list('name', flat=True))
    if api_key.federal_access:
        state_text = 'alle (Bundeszugriff)'
    else:
        state_text = ', '.join(states) or 'keine'
    return {
        'anrede': f'Guten Tag {api_key.contact_name}' if api_key.contact_name else 'Guten Tag',
        'bezeichnung': api_key.name,
        'praefix': api_key.prefix,
        'landesverbaende': state_text,
    }


def key_issued(api_key, plain_key, permissions):
    expiry = api_key.expiry_date
    return {
        **_key(api_key),
        'api_key': plain_key,
        'gueltig_bis': timezone.localtime(expiry).strftime('%d.%m.%Y %H:%M') if expiry
        else 'unbegrenzt',
        'erlaubte_ips': api_key.allowed_ips or 'alle',
        'benachrichtigung': api_key.notification_email or api_key.contact_email,
        'rechte': _bullets(permissions, empty='  - nur Stammdaten lesen'),
    }


def key_revoked(api_key):
    return _key(api_key)


def status_change(api_key, items, event, date):
    count = len(items)
    return {
        'anzahl': 'Antrag' if count == 1 else f'{count} Anträge',
        'ereignis_kurz': event.split(':')[0].rstrip('.'),
        'ereignis': event,
        'antraege': '\n'.join(
            f"* Nr. {i['id']}, {i['license']}, Ihre Referenz {i['reference']}" for i in items),
        'datum': date.strftime('%d.%m.%Y'),
        'praefix': api_key.prefix,
        'bezeichnung': api_key.name,
    }


def euro(cents):
    whole, rest = divmod(cents, 100)
    return f'{whole:,}'.replace(',', '.') + f',{rest:02d} €'
