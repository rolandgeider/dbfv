"""
Page "Mailvorlagen": the Bundesverband edits the texts of all automatic
mails. Who receives a mail and when stays fixed in the code.
"""
# Standard Library
import logging

# Django
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import (
    login_required,
    permission_required,
)
from django.core.mail import send_mail
from django.http import Http404
from django.shortcuts import (
    redirect,
    render,
)

# dbfv
from mails.forms import MailTemplateForm
from mails.models import MailTemplate
from mails.registry import (
    GROUPS,
    MAILS,
    MAILS_LIST,
)
from mails.render import (
    fill,
    one_line,
)


logger = logging.getLogger('dbfv.audit')


@login_required
@permission_required('mails.view_mailtemplate', raise_exception=True)
def mail_list(request):
    edited = {t.key: t for t in MailTemplate.objects.select_related('updated_by')}
    groups = [(group, [(mail, edited.get(mail.key)) for mail in MAILS_LIST if mail.group == group])
              for group in GROUPS]
    return render(request, 'mails/list.html', {'groups': groups})


@login_required
@permission_required('mails.view_mailtemplate', raise_exception=True)
def mail_edit(request, key):
    mail = MAILS.get(key)
    if mail is None:
        raise Http404
    edited = MailTemplate.objects.filter(key=key).first()
    can_change = request.user.has_perm('mails.change_mailtemplate')
    current = {'subject': edited.subject if edited else mail.subject,
               'body': edited.body if edited else mail.body}
    preview = None
    form = MailTemplateForm(mail, initial=current)

    if request.method == 'POST':
        if not can_change:
            messages.error(request, 'Sie dürfen Mailvorlagen nicht ändern.')
            return redirect('mail-template-edit', key=key)
        action = request.POST.get('action')
        if action == 'reset':
            if edited:
                edited.delete()
                logger.info('Mailvorlage %s auf Standard zurückgesetzt von %s', key,
                            request.user.username)
            messages.success(request, 'Der Standardtext gilt wieder.')
            return redirect('mail-template-edit', key=key)

        form = MailTemplateForm(mail, request.POST)
        if form.is_valid():
            subject, body = form.cleaned_data['subject'], form.cleaned_data['body']
            examples = mail.examples()
            if action == 'save':
                _save(request, mail, edited, subject, body)
                return redirect('mail-template-edit', key=key)
            if action == 'test':
                _send_test(request, mail, subject, body)
            preview = {'subject': one_line(fill(subject, examples)),
                       'body': fill(body, examples)}

    return render(request, 'mails/edit.html', {
        'mail': mail,
        'form': form,
        'edited': edited,
        'preview': preview,
        'can_change': can_change,
        'placeholders': [(name, desc, example, name in mail.required)
                         for name, (desc, example) in mail.placeholders.items()],
    })


def _save(request, mail, edited, subject, body):
    if subject == mail.subject and body == mail.body:
        # Same as the standard: no own version, the mail runs as before.
        if edited:
            edited.delete()
        messages.info(request, 'Der Text entspricht dem Standard, es gilt der Standardtext.')
        return
    MailTemplate.objects.update_or_create(
        key=mail.key, defaults={'subject': subject, 'body': body, 'updated_by': request.user})
    logger.info('Mailvorlage %s geändert von %s', mail.key, request.user.username)
    messages.success(request, 'Gespeichert. Die nächste Mail dieser Art geht mit dem neuen Text raus.')


def _send_test(request, mail, subject, body):
    address = request.user.email
    if not address:
        messages.warning(request, 'Ihr Benutzerkonto hat keine E-Mail-Adresse für die Testmail.')
        return
    examples = mail.examples()
    try:
        send_mail(subject=one_line('[Test] ' + fill(subject, examples)),
                  message=fill(body, examples),
                  from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@dbfv.com'),
                  recipient_list=[address], fail_silently=False)
    except Exception:
        logger.exception('Testmail %s nicht zugestellt', mail.key)
        messages.error(request, 'Die Testmail konnte nicht verschickt werden.')
        return
    messages.success(request, f'Testmail mit Beispieldaten an {address} verschickt.')
