# Standard Library
from datetime import timedelta

# Django
from django.contrib import (
    admin,
    messages,
)
from django.contrib.admin.actions import delete_selected as django_delete_selected
from django.contrib.auth.models import (
    Group,
    User,
)
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy

# Third Party
from rest_framework_api_key.admin import APIKeyModelAdmin
from rest_framework_api_key.models import APIKey

# dbfv
from api.audit import (
    log_key_revoked,
    log_key_transfer,
)
from api.models import (
    APIAccessLog,
    APIKeyRequest,
    ScopedAPIKey,
    SettlementGym,
    SettlementInternational,
    SettlementJudge,
    SettlementStarter,
)
from api.provisioning import (
    PERSONAL_DATA_PERMISSIONS,
    TransferError,
    approve_request,
    issue_key,
    permission_labels,
    reject_request,
    transfer_submissions,
)
from api.settlements import (
    confirm_received,
    reset_received,
    settlement_queryset,
)
from submission.models import UserProfile


# The library registers its own plain APIKey model; keys of that type are never
# accepted by the API, so hide it to avoid a second, non-functional key admin.
admin.site.unregister(APIKey)


@admin.register(ScopedAPIKey)
class ScopedAPIKeyAdmin(APIKeyModelAdmin):
    list_display = [
        *APIKeyModelAdmin.list_display, 'write_allowed', 'sensitive_access',
        'federal_access', 'submission_scope', 'state_scope', 'allowed_ips',
    ]
    list_filter = [
        *APIKeyModelAdmin.list_filter, 'write_allowed', 'sensitive_access',
        'federal_access', 'allow_submit_starter', 'allow_submit_international',
        'allow_submit_gym', 'allow_submit_judge', 'allow_register_payments',
        'allow_lookup_licenses', 'allow_lookup_all_states', 'allow_export_licenses',
        'allow_read_submissions', 'auto_approve_paid',
    ]
    filter_horizontal = ['allowed_states']
    actions = ['transfer_submissions']

    @admin.action(description='Anträge vom gesperrten auf den neuen Key übertragen '
                              '(Schlüsselwechsel, genau zwei Keys auswählen)',
                  permissions=['change'])
    def transfer_submissions(self, request, queryset):
        keys = list(queryset)
        old = [k for k in keys if k.revoked]
        new = [k for k in keys if not k.revoked]
        if len(keys) != 2 or len(old) != 1 or len(new) != 1:
            messages.error(request, 'Bitte genau zwei Keys auswählen: den gesperrten alten '
                                    'und den aktiven neuen.')
            return
        try:
            count = transfer_submissions(old[0], new[0])
        except TransferError as error:
            messages.error(request, str(error))
            return
        log_key_transfer(old[0].prefix, new[0].prefix, count, request.user.get_username())
        messages.success(request, f'{count} Anträge von Key {old[0].prefix} auf '
                                  f'{new[0].prefix} übertragen.')

    def changelist_view(self, request, extra_context=None):
        soon = timezone.now() + timedelta(days=30)
        expiring = self.model.objects.filter(
            revoked=False, expiry_date__isnull=False,
            expiry_date__gt=timezone.now(), expiry_date__lte=soon)
        for key in expiring:
            messages.warning(request, f'Key {key.prefix} ({key.name}) läuft am '
                             f'{timezone.localtime(key.expiry_date):%d.%m.%Y} ab.')
        return super().changelist_view(request, extra_context)

    @admin.display(description='Landesverbände')
    def state_scope(self, obj):
        if obj.federal_access:
            return 'Bund/System'
        names = list(obj.allowed_states.values_list('short_name', flat=True))
        return ', '.join(names) if names else 'Keine'

    @admin.display(description='API-Anträge')
    def submission_scope(self, obj):
        scopes = []
        if obj.allow_submit_starter:
            scopes.append('Starter')
        if obj.allow_submit_international:
            scopes.append('International')
        if obj.allow_submit_gym:
            scopes.append('Studio')
        if obj.allow_submit_judge:
            scopes.append('Kampfrichter')
        if obj.allow_register_payments:
            scopes.append('Zahlung (sofort gültig)' if obj.auto_approve_paid else 'Zahlung')
        if obj.allow_lookup_licenses:
            scopes.append('Lookup bundesweit' if obj.allow_lookup_all_states else 'Lookup')
        if obj.allow_export_licenses:
            scopes.append('Export')
        if obj.allow_read_submissions:
            scopes.append('Lesen')
        return ', '.join(scopes) if scopes else 'Keine'

    # Far-reaching flags: only a superuser may set them. A federal or write
    # key could otherwise change user profiles (e.g. make an athlete a
    # Bundesverband account) or queue mails, beyond the group's own rights.
    SUPERUSER_ONLY_FIELDS = ('federal_access', 'write_allowed', 'sensitive_access')

    def get_readonly_fields(self, request, obj=None):
        fields = (*super().get_readonly_fields(request, obj), 'owner')
        if not request.user.is_superuser:
            fields = (*fields, *self.SUPERUSER_ONLY_FIELDS)
        return fields

    def save_model(self, request, obj, form, change):
        rights_changed = not obj.pk or any(
            name in form.changed_data for name in PERSONAL_DATA_PERMISSIONS)
        if (not request.user.is_superuser and rights_changed
                and not (obj.federal_access or obj.write_allowed)):
            # As when approving a key request: follows the personal-data rights
            # (keys a superuser set up with federal/write access stay as they are).
            # Only when those rights change, so other edits keep a value a
            # superuser set.
            obj.sensitive_access = any(getattr(obj, name) for name in PERSONAL_DATA_PERMISSIONS)
        if obj.pk:
            if 'revoked' in form.changed_data and obj.revoked:
                log_key_revoked(obj.prefix, request.user.get_username())
            obj.save()
            return
        # New key: keep the plain key until the states are saved, then mail it.
        plain_key = self.model.objects.assign_key(obj)
        obj.save()
        request._dbfv_new_api_key = (obj, plain_key)

    def changeform_view(self, request, *args, **kwargs):
        # The admin saves inside a transaction; the key is mailed only after
        # it has been committed, never for a rolled-back key.
        response = super().changeform_view(request, *args, **kwargs)
        pending = getattr(request, '_dbfv_new_api_key', None)
        if pending:
            request._dbfv_new_api_key = None
            _report_new_key(request, *pending)
        return response


def _report_new_key(request, api_key, plain_key):
    """Mail the key once (API user is created); show it only if mailing failed."""
    if issue_key(api_key, plain_key):
        messages.success(
            request,
            f'API-Key {api_key.prefix} erstellt und einmalig an {api_key.contact_email} '
            'geschickt (mit Rechten). Er ist ab jetzt nicht mehr einsehbar.',
        )
        return
    reason = ('keine E-Mail des Ansprechpartners hinterlegt' if not api_key.contact_email
              else 'die E-Mail konnte nicht zugestellt werden')
    messages.warning(
        request,
        f'API-Key für {api_key.name}: {plain_key} – nicht per Mail verschickt ({reason}). '
        'Bitte jetzt sicher übermitteln, er ist danach nicht mehr einsehbar.',
    )


@admin.register(APIKeyRequest)
class APIKeyRequestAdmin(admin.ModelAdmin):
    list_display = ['id', 'organization', 'contact_name', 'status', 'created_at',
                    'state_list', 'requested', 'api_key']
    list_filter = ['status', 'states', 'created_at']
    search_fields = ['organization', 'contact_name', 'email']
    filter_horizontal = ['states']
    readonly_fields = ['created_at', 'decided_at', 'decided_by', 'api_key']
    actions = ['approve', 'reject']
    fieldsets = [
        ('Antrag', {'fields': ['status', 'created_at', 'organization', 'contact_name',
                               'email', 'notification_email', 'phone', 'states',
                               'intended_use', 'allowed_ips']}),
        ('Beantragte Rechte (vor dem Bewilligen anpassbar)', {'fields': [
            'allow_lookup_licenses', 'allow_lookup_all_states', 'allow_submit_starter',
            'allow_submit_international', 'allow_submit_gym', 'allow_submit_judge',
            'allow_register_payments', 'allow_read_submissions', 'allow_export_licenses']}),
        ('Entscheidung', {'fields': ['decided_at', 'decided_by', 'api_key', 'internal_note']}),
    ]

    def get_readonly_fields(self, request, obj=None):
        # Only the approve/reject actions change the status; set by hand it
        # would leave a request decided without key, mail or decided_*.
        fields = [*self.readonly_fields, 'status']
        if obj is not None and obj.status != APIKeyRequest.STATUS_EINGEGANGEN:
            # Decided requests are a record; only the note stays editable.
            fields += [f.name for f in obj._meta.get_fields()
                       if getattr(f, 'editable', False) and f.name not in ('internal_note', 'id')]
        return fields

    @admin.display(description='Landesverbände')
    def state_list(self, obj):
        return ', '.join(obj.states.values_list('short_name', flat=True))

    @admin.display(description='Rechte')
    def requested(self, obj):
        return ', '.join(permission_labels(obj))

    @admin.action(description='Bewilligen und API-Key per Mail verschicken',
                  permissions=['change'])
    def approve(self, request, queryset):
        open_requests = list(queryset.filter(status=APIKeyRequest.STATUS_EINGEGANGEN))
        skipped = queryset.count() - len(open_requests)
        for key_request in open_requests:
            result = approve_request(key_request, request.user)
            if result is None:  # decided meanwhile (e.g. a second click)
                skipped += 1
                continue
            _report_new_key(request, *result)
        if skipped:
            messages.info(request, f'{skipped} bereits entschiedene Anträge übersprungen.')

    @admin.action(description='Ablehnen (Antragsteller wird per Mail informiert)',
                  permissions=['change'])
    def reject(self, request, queryset):
        count = 0
        for key_request in queryset.filter(status=APIKeyRequest.STATUS_EINGEGANGEN):
            if reject_request(key_request, request.user):
                count += 1
        messages.info(request, f'{count} Anträge abgelehnt.')


@admin.register(APIAccessLog)
class APIAccessLogAdmin(admin.ModelAdmin):
    list_display = ['created_at', 'key_prefix', 'method', 'path', 'status_code', 'client_ip']
    list_filter = ['status_code', 'method', 'key_prefix', 'created_at']
    search_fields = ['key_prefix', 'client_ip', 'path']
    date_hierarchy = 'created_at'
    ordering = ['-created_at']
    readonly_fields = ['created_at', 'key_prefix', 'client_ip', 'method', 'path', 'status_code']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class SettlementAdmin(admin.ModelAdmin):
    """
    Paid API applications of state associations that collect fees themselves,
    with the forwarding to the DBFV: reported by the association via API
    ("An DBFV überwiesen"), receipt confirmed here ("Beim DBFV eingegangen").
    """

    list_display = ['id', 'applicant', 'state_short', 'external_reference', 'api_key_prefix',
                    'amount', 'payment_received_at', 'submission_status', 'settlement_status',
                    'settlement_reference', 'settlement_transferred_at', 'settlement_received_at']
    list_filter = ['settlement_status', 'api_key_prefix', 'submission_status',
                   'settlement_transferred_at']
    search_fields = ['external_reference', 'settlement_reference', 'payment_reference']
    actions = ['confirm_received', 'reset_received']
    list_display_links = None

    def get_queryset(self, request):
        return settlement_queryset(self.model)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        # Only the list with its actions. A single application must not be
        # edited here: that would bypass the application's own permissions
        # and the status mails (signals are bound to the real models).
        if obj is not None:
            return False
        return super().has_change_permission(request, obj)

    @admin.display(description='Antragsteller')
    def applicant(self, obj):
        return obj.get_name

    @admin.display(description='LV')
    def state_short(self, obj):
        state = getattr(obj, 'state', None) or getattr(getattr(obj, 'gym', None), 'state', None)
        return state.short_name if state else ''

    @admin.display(description='Betrag')
    def amount(self, obj):
        return obj.payment_amount_display

    @admin.action(description='Eingang beim DBFV bestätigen (heute)',
                  permissions=['change'])
    def confirm_received(self, request, queryset):
        count = confirm_received(queryset)
        messages.success(request, f'Eingang für {count} Anträge bestätigt.')

    @admin.action(description='Eingangsbestätigung zurücknehmen', permissions=['change'])
    def reset_received(self, request, queryset):
        count = reset_received(queryset)
        messages.info(request, f'Eingangsbestätigung für {count} Anträge zurückgenommen.')


for _model in (SettlementStarter, SettlementInternational, SettlementGym, SettlementJudge):
    admin.site.register(_model, SettlementAdmin)


def admin_access(request):
    """Admin login for staff and for the group Bundesverband, so the
    Bundesverband can manage API keys without changing any user account.
    What is visible inside still depends on the group's permissions."""
    user = request.user
    return user.is_active and (
        user.is_staff or user.groups.filter(name='Bundesverband').exists())


admin.site.has_permission = admin_access


class StaffOnlyAdminMixin:
    """Accounts stay staff-only: the group Bundesverband gets admin login for
    the API keys, but whatever account permissions it holds (also ones granted
    by hand) must not turn into editing users, groups or rights in the admin."""

    def has_module_permission(self, request):
        return request.user.is_staff and super().has_module_permission(request)

    def has_view_permission(self, request, obj=None):
        return request.user.is_staff and super().has_view_permission(request, obj)

    def has_add_permission(self, request):
        return request.user.is_staff and super().has_add_permission(request)

    def has_change_permission(self, request, obj=None):
        return request.user.is_staff and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return request.user.is_staff and super().has_delete_permission(request, obj)


for _model in (User, Group, UserProfile):
    if admin.site.is_registered(_model):
        _base = type(admin.site.get_model_admin(_model))
        admin.site.unregister(_model)
        admin.site.register(_model, type(_base.__name__, (StaffOnlyAdminMixin, _base), {}))


@admin.action(permissions=['delete'],
              description=gettext_lazy('Delete selected %(verbose_name_plural)s'))
def delete_selected(modeladmin, request, queryset):
    """Django's bulk delete in one transaction: if the delete is refused
    (paid API applications, see submission/middleware.py), the "deleted"
    history entries written before it are rolled back as well."""
    with transaction.atomic():
        return django_delete_selected(modeladmin, request, queryset)


admin.site.disable_action('delete_selected')
admin.site.add_action(delete_selected, 'delete_selected')

