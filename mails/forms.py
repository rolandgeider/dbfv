# Standard Library
import re

# Django
from django import forms

# dbfv
from mails.render import placeholders_in


BRACES = re.compile(r'\{([^{}\n]*)\}')
# Placeholders carrying a secret (reset link, API key): only on their own line,
# at most behind a plain label, so the text cannot wrap them into another
# address (e.g. https://example.org/?u={link}).
SECRET_PLACEHOLDERS = ('link', 'api_key')
PLAIN_LABEL = re.compile(r'[\w ():-]*', re.UNICODE)


def _normalize(text):
    # Browsers send textarea lines with \r\n; mails are built with \n.
    return text.replace('\r\n', '\n').replace('\r', '\n')


class MailTemplateForm(forms.Form):
    subject = forms.CharField(label='Betreff', max_length=200)
    body = forms.CharField(label='Text', strip=False,
                           widget=forms.Textarea(attrs={'rows': 22, 'class': 'font-monospace',
                                                        'spellcheck': 'true'}))

    def __init__(self, mail, *args, **kwargs):
        self.mail = mail
        super().__init__(*args, **kwargs)

    def clean_body(self):
        return _normalize(self.cleaned_data['body'])

    def clean(self):
        data = super().clean()
        subject, body = data.get('subject', ''), data.get('body', '')
        allowed = set(self.mail.placeholders)
        # Anything in braces counts, so a typo like {gebühr} or {Name} is
        # reported instead of being sent literally.
        written = set(BRACES.findall(subject)) | set(BRACES.findall(body))
        unknown = sorted(written - allowed)
        if unknown:
            raise forms.ValidationError(
                'Diese Platzhalter gibt es für diese Mail nicht: %(unknown)s. '
                'Erlaubt sind die Platzhalter in der Liste rechts.',
                params={'unknown': ', '.join('{%s}' % name for name in unknown)})
        for name in SECRET_PLACEHOLDERS:
            token = '{%s}' % name
            if name not in self.mail.placeholders:
                continue
            if token in subject:
                raise forms.ValidationError('%(token)s darf nicht im Betreff stehen.',
                                            params={'token': token})
            # Only \n (the body is normalised): splitlines() would also split on
            # characters mail clients do not show as line breaks.
            for line in body.split('\n'):
                if token in line and not (
                        line.rstrip().endswith(token) and line.count(token) == 1
                        and PLAIN_LABEL.fullmatch(line.rstrip()[:-len(token)])):
                    raise forms.ValidationError(
                        '%(token)s muss allein in einer Zeile stehen (davor höchstens eine '
                        'Beschriftung wie „API-Key:“), damit er nicht in eine andere '
                        'Adresse eingebaut werden kann.', params={'token': token})
        missing = [name for name in self.mail.required if name not in placeholders_in(body)]
        if missing:
            raise forms.ValidationError(
                'Der Text muss %(missing)s enthalten, sonst fehlt in der Mail Wesentliches.',
                params={'missing': ', '.join('{%s}' % name for name in missing)})
        return data
