# Standard Library
import ipaddress

# Django
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

# Third Party
from rest_framework_api_key.models import AbstractAPIKey

# dbfv
from submission.models import (
    SubmissionGym,
    SubmissionInternational,
    SubmissionJudge,
    SubmissionStarter,
)


def validate_ip_list(value):
    """Comma-separated IPs or CIDR ranges; empty = no restriction."""
    for entry in (value or '').split(','):
        entry = entry.strip()
        if not entry:
            continue
        try:
            ipaddress.ip_network(entry, strict=False)
        except ValueError:
            raise ValidationError(f'„{entry}“ ist keine gültige IP-Adresse oder kein CIDR-Bereich.')


class ScopedAPIKey(AbstractAPIKey):
    """
    API key with a configurable write scope.

    A valid, active key may always read (safe HTTP methods). Writing
    (POST/PUT/PATCH/DELETE) additionally requires ``write_allowed``.
    """

    write_allowed = models.BooleanField(
        default=False,
        verbose_name='Schreibzugriff erlaubt',
        help_text='Erlaubt POST/PUT/PATCH/DELETE. Ohne Haken nur Lesezugriff.',
    )
    allowed_ips = models.CharField(
        max_length=255,
        blank=True,
        default='',
        verbose_name='Erlaubte IPs',
        help_text='Kommagetrennte IPs oder CIDR-Bereiche (z. B. "203.0.113.5, '
        '198.51.100.0/24"). Leer = keine IP-Einschränkung.',
        validators=[validate_ip_list],
    )
    sensitive_access = models.BooleanField(
        default=False,
        verbose_name='Zugriff auf sensible Daten',
        help_text='Erlaubt Zugriff auf personen-/finanzbezogene Ressourcen '
        '(Bankkonten, Benutzerprofile, Rohanträge, interne Modelle, '
        'Lizenz-Massenexport). Ohne Haken nur Stammdaten (Studios, '
        'Bundesländer, Länder) und die per Einzelrecht freigegebenen '
        'Lizenz-/Antrags-Endpunkte.',
    )
    federal_access = models.BooleanField(
        default=False,
        verbose_name='Bundes-/Systemzugriff',
        help_text='Erlaubt Zugriff über alle Landesverbände hinweg. Nur für '
        'Bundesverband, interne Dienste oder ausdrücklich geprüfte System-Keys.',
    )
    allow_submit_starter = models.BooleanField(
        default=False,
        verbose_name='Starter-Anträge per API',
        help_text='Erlaubt das Anlegen von Starterlizenz-Anträgen über die Fach-API.',
    )
    allow_submit_international = models.BooleanField(
        default=False,
        verbose_name='Internationale Anträge per API',
        help_text='Erlaubt das Anlegen internationaler Lizenz-Anträge über die Fach-API.',
    )
    allow_submit_gym = models.BooleanField(
        default=False,
        verbose_name='Studio-Anträge per API',
        help_text='Erlaubt das Anlegen von Studio-/Vereinslizenz-Anträgen über die Fach-API.',
    )
    allow_submit_judge = models.BooleanField(
        default=False,
        verbose_name='Kampfrichter-Anträge per API',
        help_text='Erlaubt das Anlegen von Kampfrichterlizenz-Anträgen über die Fach-API.',
    )
    allow_register_payments = models.BooleanField(
        default=False,
        verbose_name='Zahlungen per API registrieren',
        help_text='Erlaubt Zahlungsdaten beim Anlegen eines API-Antrags zu speichern.',
    )
    allow_lookup_licenses = models.BooleanField(
        default=False,
        verbose_name='Lizenz-Lookup per API',
        help_text='Erlaubt gezielte, datensparsame Lizenz-Gültigkeitsabfragen.',
    )
    allow_lookup_all_states = models.BooleanField(
        default=False,
        verbose_name='Lizenz-Lookup bundesweit',
        help_text='Erlaubt dem Lookup auch Lizenzen anderer Landesverbände zu prüfen '
        '(Gaststarter). Es wird weiterhin nur „gültig ja/nein" zurückgegeben, '
        'keine Personendaten.',
    )
    allow_export_licenses = models.BooleanField(
        default=False,
        verbose_name='Lizenz-Export per API',
        help_text='Erlaubt den Massen-Export gültiger Lizenzen.',
    )
    allow_read_submissions = models.BooleanField(
        default=False,
        verbose_name='Anträge per API lesen',
        help_text='Erlaubt Roh-Antragsdaten über die generischen Submission-Endpunkte zu lesen.',
    )
    allowed_states = models.ManyToManyField(
        'submission.State',
        blank=True,
        related_name='api_keys',
        verbose_name='Erlaubte Landesverbände',
        help_text='Beschränkt diesen Key auf die ausgewählten Landesverbände. '
        'Für normale Landesverbands-Keys muss mindestens ein Verband gesetzt sein.',
    )

    auto_approve_paid = models.BooleanField(
        default=False,
        verbose_name='Bezahlte API-Anträge sofort bewilligen',
        help_text='Aus (Standard): der DBFV bewilligt jeden Antrag wie bisher. An: ein Antrag, '
        'den der Verband als bezahlt meldet, ist sofort bewilligt und gültig (PDF geht raus, '
        'Studio wird aktiviert); der DBFV kann ihn danach noch ablehnen. '
        'Wirkt nur zusammen mit „Zahlungen per API registrieren“.',
    )
    contact_name = models.CharField(
        max_length=100, blank=True, default='', verbose_name='Ansprechpartner',
    )
    contact_email = models.EmailField(
        blank=True, default='', verbose_name='E-Mail des Ansprechpartners',
        help_text='Beim Anlegen geht der Key einmalig mit seinen Rechten an diese Adresse. '
        'Danach ist er nicht mehr einsehbar, nur noch ersetzbar.',
    )
    notification_email = models.EmailField(
        blank=True, default='', verbose_name='E-Mail für Benachrichtigungen',
        help_text='Erhält Statusmeldungen: Antrag bewilligt, abgelehnt, zurückgesetzt oder '
        'gelöscht, Geldeingang beim DBFV bestätigt, Key gesperrt. Leer: E-Mail des '
        'Ansprechpartners.',
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='owned_api_keys', editable=False, verbose_name='API-Benutzer',
        help_text='Benutzer der Gruppe „API“, angelegt mit dem Key.',
    )

    def ip_allowed(self, client_ip):
        """True if client_ip matches the allowlist (empty allowlist = allow all)."""
        if not self.allowed_ips.strip():
            return True
        try:
            addr = ipaddress.ip_address(client_ip)
        except ValueError:
            return False
        for entry in self.allowed_ips.split(','):
            entry = entry.strip()
            if not entry:
                continue
            try:
                if addr in ipaddress.ip_network(entry, strict=False):
                    return True
            except ValueError:
                continue
        return False

    def allowed_state_ids(self):
        """Return state IDs this key may access."""
        if not self.pk:
            return []
        return list(self.allowed_states.values_list('pk', flat=True))

    def has_federal_access(self):
        """True if this key may access data across all state associations."""
        return bool(self.federal_access)

    def notification_recipients(self):
        address = self.notification_email or self.contact_email
        return [address] if address else []

    class Meta(AbstractAPIKey.Meta):
        verbose_name = 'API-Key'
        verbose_name_plural = 'API-Keys'


class APIAccessLog(models.Model):
    """Datensparsamer API-Zugriffsverlauf fuer Admin-Kontrolle."""

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    key_prefix = models.CharField(max_length=8, blank=True, default='-', db_index=True)
    client_ip = models.GenericIPAddressField(blank=True, null=True, db_index=True)
    method = models.CharField(max_length=8, db_index=True)
    path = models.CharField(max_length=255, db_index=True)
    status_code = models.PositiveSmallIntegerField(db_index=True)

    class Meta:
        ordering = ('-created_at',)
        verbose_name = 'API-Zugriff'
        verbose_name_plural = 'API-Zugriffe'


class APIKeyRequest(models.Model):
    """
    Application for an API key, submitted through the public multi-step form
    and decided by the DBFV in the admin (approve = key is created and mailed).
    """

    STATUS_EINGEGANGEN = '1'
    STATUS_BEWILLIGT = '2'
    STATUS_ABGELEHNT = '3'
    STATUS = (
        (STATUS_EINGEGANGEN, 'Eingegangen'),
        (STATUS_BEWILLIGT, 'Bewilligt'),
        (STATUS_ABGELEHNT, 'Abgelehnt'),
    )

    status = models.CharField(max_length=2, choices=STATUS, default=STATUS_EINGEGANGEN)
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Eingegangen am')

    organization = models.CharField(max_length=150, verbose_name='Organisation / Verband')
    contact_name = models.CharField(max_length=100, verbose_name='Ansprechpartner')
    email = models.EmailField(verbose_name='E-Mail',
                              help_text='An diese Adresse geht der API-Key nach der Bewilligung.')
    notification_email = models.EmailField(
        blank=True, default='', verbose_name='E-Mail für Benachrichtigungen',
        help_text='Hierhin melden wir, wenn ein Antrag bewilligt, abgelehnt oder geändert wird, '
        'der DBFV einen Geldeingang bestätigt oder der Key gesperrt wird. Leer: die E-Mail oben.',
    )
    phone = models.CharField(max_length=40, blank=True, verbose_name='Telefon')
    states = models.ManyToManyField(
        'submission.State', related_name='api_key_requests', verbose_name='Landesverbände',
        help_text='Für welche Landesverbände der Zugang gelten soll.',
    )

    allow_lookup_licenses = models.BooleanField(
        default=False, verbose_name='Lizenzen prüfen',
        help_text='Abfragen, ob eine Person eine gültige Lizenz hat (ohne Personendaten).',
    )
    allow_lookup_all_states = models.BooleanField(
        default=False, verbose_name='Lizenzen bundesweit prüfen',
        help_text='Auch Lizenzen anderer Landesverbände prüfen, z. B. für Gaststarter.',
    )
    allow_submit_starter = models.BooleanField(
        default=False, verbose_name='Starterlizenzen beantragen',
    )
    allow_submit_international = models.BooleanField(
        default=False, verbose_name='Internationale Starterlizenzen beantragen',
    )
    allow_submit_gym = models.BooleanField(default=False, verbose_name='Studiolizenzen beantragen')
    allow_submit_judge = models.BooleanField(
        default=False, verbose_name='Kampfrichterlizenzen beantragen',
    )
    allow_register_payments = models.BooleanField(
        default=False, verbose_name='Zahlungen registrieren',
        help_text='Beim Beantragen mitteilen, dass die Gebühr schon bezahlt wurde '
        '(z. B. über den eigenen Shop).',
    )
    allow_read_submissions = models.BooleanField(
        default=False, verbose_name='Eigene Anträge lesen',
        help_text='Status und Daten der Anträge des eigenen Verbands abrufen.',
    )
    allow_export_licenses = models.BooleanField(
        default=False, verbose_name='Lizenzliste exportieren',
        help_text='Liste aller gültigen Lizenzen des eigenen Verbands abrufen.',
    )

    intended_use = models.TextField(verbose_name='Verwendungszweck')
    allowed_ips = models.CharField(
        max_length=255, blank=True, validators=[validate_ip_list],
        verbose_name='Server-IPs (optional)',
        help_text='Kommagetrennte IPs oder CIDR-Bereiche, von denen aus zugegriffen wird.',
    )

    decided_at = models.DateTimeField(null=True, blank=True, editable=False,
                                      verbose_name='Entschieden am')
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        editable=False, related_name='+', verbose_name='Entschieden von',
    )
    api_key = models.OneToOneField(
        ScopedAPIKey, null=True, blank=True, on_delete=models.SET_NULL, editable=False,
        related_name='key_request', verbose_name='Erstellter API-Key',
    )
    internal_note = models.TextField(blank=True, verbose_name='Interne Notiz')

    class Meta:
        verbose_name = 'API-Key-Antrag'
        verbose_name_plural = 'API-Key-Anträge'
        ordering = ['-created_at']

    def __str__(self):
        return f'API-Key-Antrag {self.pk} – {self.organization}'

    def clean(self):
        submit = any(getattr(self, f) for f in (
            'allow_submit_starter', 'allow_submit_international', 'allow_submit_gym',
            'allow_submit_judge'))
        if self.allow_lookup_all_states and not self.allow_lookup_licenses:
            raise ValidationError({'allow_lookup_all_states':
                                   'Bundesweit prüfen setzt „Lizenzen prüfen“ voraus.'})
        if self.allow_register_payments and not submit:
            raise ValidationError({'allow_register_payments':
                                   'Zahlungen gibt es nur zusammen mit einem Antragsrecht.'})


# Proxies over the submission tables for the settlement admin (no new tables).
class SettlementStarter(SubmissionStarter):
    class Meta:
        proxy = True
        verbose_name = 'Abrechnung Starterlizenz'
        verbose_name_plural = 'Abrechnung Starterlizenzen'


class SettlementInternational(SubmissionInternational):
    class Meta:
        proxy = True
        verbose_name = 'Abrechnung internationale Lizenz'
        verbose_name_plural = 'Abrechnung internationale Lizenzen'


class SettlementGym(SubmissionGym):
    class Meta:
        proxy = True
        verbose_name = 'Abrechnung Studiolizenz'
        verbose_name_plural = 'Abrechnung Studiolizenzen'


class SettlementJudge(SubmissionJudge):
    class Meta:
        proxy = True
        verbose_name = 'Abrechnung Kampfrichterlizenz'
        verbose_name_plural = 'Abrechnung Kampfrichterlizenzen'
