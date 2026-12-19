"""Public multi-step application for an API key (stored as APIKeyRequest)."""
# Standard Library
import logging

# Django
from django import forms
from django.conf import settings
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import render

# dbfv
from api.client_ip import client_ip
from api.models import APIKeyRequest
from api.provisioning import (
    PERSONAL_DATA_PERMISSIONS,
    REQUESTABLE_PERMISSIONS,
    notify_new_request,
    permission_labels,
)
from api.rate_limit import check_rate_limit
from submission.models import State


logger = logging.getLogger('dbfv.audit')

# Steps of the form: (title, fields). Rendered by api/api_key_request.html.
STEPS = [
    ('Verband & Kontakt', ['organization', 'contact_name', 'email', 'notification_email',
                           'phone', 'states']),
    ('Rechte', REQUESTABLE_PERMISSIONS),
    ('Zweck & Technik', ['intended_use', 'allowed_ips']),
    ('Absenden', ['privacy']),
]


class ApiKeyRequestForm(forms.ModelForm):
    privacy = forms.BooleanField(
        label='Ich bin berechtigt, den Zugang für diese Organisation zu beantragen, und '
              'mit der Verarbeitung meiner Angaben zur Bearbeitung des Antrags einverstanden.',
        required=True,
    )
    # Honeypot: real users leave this hidden field empty.
    website = forms.CharField(required=False, widget=forms.HiddenInput, label='')

    class Meta:
        model = APIKeyRequest
        fields = ['organization', 'contact_name', 'email', 'notification_email', 'phone', 'states',
                  *REQUESTABLE_PERMISSIONS, 'intended_use', 'allowed_ips']
        widgets = {
            'states': forms.CheckboxSelectMultiple,
            'intended_use': forms.Textarea(attrs={'rows': 4}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['states'].queryset = State.objects.order_by('name')
        for name, field in self.fields.items():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs['class'] = 'form-check-input'
            elif not isinstance(widget, (forms.CheckboxSelectMultiple, forms.HiddenInput)):
                widget.attrs['class'] = 'form-control'
        for name in PERSONAL_DATA_PERMISSIONS:
            self.fields[name].help_text += (
                ' Enthält personenbezogene Daten des eigenen Verbands; wird nur mit '
                'begründetem Zweck bewilligt.'
            )

    def _single_line(self, name):
        value = self.cleaned_data.get(name, '')
        if '\r' in value or '\n' in value:
            raise forms.ValidationError('Zeilenumbrüche sind hier nicht erlaubt.')
        return value

    def clean_organization(self):
        return self._single_line('organization')

    def clean_contact_name(self):
        return self._single_line('contact_name')

    def clean_website(self):
        if self.cleaned_data.get('website'):
            raise forms.ValidationError('Spam erkannt.')
        return ''

    def clean(self):
        cleaned = super().clean()
        if not any(cleaned.get(name) for name in REQUESTABLE_PERMISSIONS):
            raise forms.ValidationError('Bitte mindestens ein Recht auswählen.')
        return cleaned

    def steps(self):
        """Bound fields grouped by step, plus the first step with an error."""
        groups = [(title, [self[name] for name in names]) for title, names in STEPS]
        return groups

    def first_error_step(self):
        if self.non_field_errors():
            return 2
        for index, (_, names) in enumerate(STEPS, start=1):
            if any(name in self.errors for name in names):
                return index
        return 1


def api_key_request(request):
    if request.method == 'POST':
        rate = getattr(settings, 'API_KEY_REQUEST_RATE_LIMIT', '5/hour')
        allowed, retry_after = check_rate_limit(
            'api-key-request', client_ip(request) or 'unknown', rate
        )
        if not allowed:
            response = HttpResponse(
                'Zu viele Anfragen. Bitte später erneut versuchen.', status=429
            )
            response['Retry-After'] = str(retry_after)
            return response
        form = ApiKeyRequestForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                key_request = form.save()
            logger.info('API-Key-Antrag %s eingegangen (%s)', key_request.pk,
                        key_request.organization)
            notify_new_request(key_request)
            return render(request, 'api/api_key_request_done.html', {
                'req': key_request, 'permissions': permission_labels(key_request),
            })
    else:
        form = ApiKeyRequestForm()
    return render(request, 'api/api_key_request.html', {'form': form})
