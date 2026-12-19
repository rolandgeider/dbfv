import api.models
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


# Group "API" holds the technical users of API keys (no permissions). The
# Bundesverband gets the rights for keys, key requests, the access log and the
# settlement page; user accounts are not touched (no is_staff).
API_GROUP = 'API'
BUNDESVERBAND_CODENAMES = [
    'view_scopedapikey', 'add_scopedapikey', 'change_scopedapikey', 'delete_scopedapikey',
    'view_apikeyrequest', 'change_apikeyrequest',
    'view_apiaccesslog',
    *[f'{action}_{model}'
      for model in ('settlementstarter', 'settlementinternational', 'settlementgym',
                    'settlementjudge')
      for action in ('view', 'change')],
]


def groups_and_rights(apps, schema_editor):
    from django.contrib.auth.management import create_permissions

    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    Group.objects.get_or_create(name=API_GROUP)
    group = Group.objects.filter(name='Bundesverband').first()
    if group is None:  # fresh install: the groups fixture carries the rights
        return
    # Permissions of new models normally appear only after migrate.
    app_config = apps.get_app_config('api')
    app_config.models_module = True
    create_permissions(app_config, apps=apps, verbosity=0)
    app_config.models_module = None
    group.permissions.add(*Permission.objects.filter(
        content_type__app_label='api', codename__in=BUNDESVERBAND_CODENAMES))


def remove_groups_and_rights(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    Group.objects.filter(name=API_GROUP, user__isnull=True).delete()
    group = Group.objects.filter(name='Bundesverband').first()
    if group is not None:
        group.permissions.remove(*Permission.objects.filter(
            content_type__app_label='api', codename__in=BUNDESVERBAND_CODENAMES))


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('submission', '0016_api_and_settlement'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]

    operations = [
        migrations.CreateModel(
            name='APIAccessLog',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('key_prefix', models.CharField(blank=True, db_index=True, default='-', max_length=8)),
                ('client_ip', models.GenericIPAddressField(blank=True, db_index=True, null=True)),
                ('method', models.CharField(db_index=True, max_length=8)),
                ('path', models.CharField(db_index=True, max_length=255)),
                ('status_code', models.PositiveSmallIntegerField(db_index=True)),
            ],
            options={
                'verbose_name': 'API-Zugriff',
                'verbose_name_plural': 'API-Zugriffe',
                'ordering': ('-created_at',),
            },
        ),
        migrations.CreateModel(
            name='SettlementGym',
            fields=[
            ],
            options={
                'verbose_name': 'Abrechnung Studiolizenz',
                'verbose_name_plural': 'Abrechnung Studiolizenzen',
                'proxy': True,
                'indexes': [],
                'constraints': [],
            },
            bases=('submission.submissiongym',),
        ),
        migrations.CreateModel(
            name='SettlementInternational',
            fields=[
            ],
            options={
                'verbose_name': 'Abrechnung internationale Lizenz',
                'verbose_name_plural': 'Abrechnung internationale Lizenzen',
                'proxy': True,
                'indexes': [],
                'constraints': [],
            },
            bases=('submission.submissioninternational',),
        ),
        migrations.CreateModel(
            name='SettlementJudge',
            fields=[
            ],
            options={
                'verbose_name': 'Abrechnung Kampfrichterlizenz',
                'verbose_name_plural': 'Abrechnung Kampfrichterlizenzen',
                'proxy': True,
                'indexes': [],
                'constraints': [],
            },
            bases=('submission.submissionjudge',),
        ),
        migrations.CreateModel(
            name='SettlementStarter',
            fields=[
            ],
            options={
                'verbose_name': 'Abrechnung Starterlizenz',
                'verbose_name_plural': 'Abrechnung Starterlizenzen',
                'proxy': True,
                'indexes': [],
                'constraints': [],
            },
            bases=('submission.submissionstarter',),
        ),
        migrations.CreateModel(
            name='ScopedAPIKey',
            fields=[
                ('id', models.CharField(editable=False, max_length=150, primary_key=True, serialize=False, unique=True)),
                ('prefix', models.CharField(editable=False, max_length=8, unique=True)),
                ('hashed_key', models.CharField(editable=False, max_length=150)),
                ('created', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('name', models.CharField(default=None, help_text='A free-form name for the API key. Need not be unique. 50 characters max.', max_length=50)),
                ('revoked', models.BooleanField(blank=True, default=False, help_text='If the API key is revoked, clients cannot use it anymore. (This cannot be undone.)')),
                ('expiry_date', models.DateTimeField(blank=True, help_text='Once API key expires, clients cannot use it anymore.', null=True, verbose_name='Expires')),
                ('write_allowed', models.BooleanField(default=False, help_text='Erlaubt POST/PUT/PATCH/DELETE. Ohne Haken nur Lesezugriff.', verbose_name='Schreibzugriff erlaubt')),
                ('allowed_ips', models.CharField(blank=True, default='', help_text='Kommagetrennte IPs oder CIDR-Bereiche (z. B. "203.0.113.5, 198.51.100.0/24"). Leer = keine IP-Einschränkung.', max_length=255, validators=[api.models.validate_ip_list], verbose_name='Erlaubte IPs')),
                ('sensitive_access', models.BooleanField(default=False, help_text='Erlaubt Zugriff auf personen-/finanzbezogene Ressourcen (Bankkonten, Benutzerprofile, Rohanträge, interne Modelle, Lizenz-Massenexport). Ohne Haken nur Stammdaten (Studios, Bundesländer, Länder) und die per Einzelrecht freigegebenen Lizenz-/Antrags-Endpunkte.', verbose_name='Zugriff auf sensible Daten')),
                ('federal_access', models.BooleanField(default=False, help_text='Erlaubt Zugriff über alle Landesverbände hinweg. Nur für Bundesverband, interne Dienste oder ausdrücklich geprüfte System-Keys.', verbose_name='Bundes-/Systemzugriff')),
                ('allow_submit_starter', models.BooleanField(default=False, help_text='Erlaubt das Anlegen von Starterlizenz-Anträgen über die Fach-API.', verbose_name='Starter-Anträge per API')),
                ('allow_submit_international', models.BooleanField(default=False, help_text='Erlaubt das Anlegen internationaler Lizenz-Anträge über die Fach-API.', verbose_name='Internationale Anträge per API')),
                ('allow_submit_gym', models.BooleanField(default=False, help_text='Erlaubt das Anlegen von Studio-/Vereinslizenz-Anträgen über die Fach-API.', verbose_name='Studio-Anträge per API')),
                ('allow_submit_judge', models.BooleanField(default=False, help_text='Erlaubt das Anlegen von Kampfrichterlizenz-Anträgen über die Fach-API.', verbose_name='Kampfrichter-Anträge per API')),
                ('allow_register_payments', models.BooleanField(default=False, help_text='Erlaubt Zahlungsdaten beim Anlegen eines API-Antrags zu speichern.', verbose_name='Zahlungen per API registrieren')),
                ('allow_lookup_licenses', models.BooleanField(default=False, help_text='Erlaubt gezielte, datensparsame Lizenz-Gültigkeitsabfragen.', verbose_name='Lizenz-Lookup per API')),
                ('allow_lookup_all_states', models.BooleanField(default=False, help_text='Erlaubt dem Lookup auch Lizenzen anderer Landesverbände zu prüfen (Gaststarter). Es wird weiterhin nur „gültig ja/nein" zurückgegeben, keine Personendaten.', verbose_name='Lizenz-Lookup bundesweit')),
                ('allow_export_licenses', models.BooleanField(default=False, help_text='Erlaubt den Massen-Export gültiger Lizenzen.', verbose_name='Lizenz-Export per API')),
                ('allow_read_submissions', models.BooleanField(default=False, help_text='Erlaubt Roh-Antragsdaten über die generischen Submission-Endpunkte zu lesen.', verbose_name='Anträge per API lesen')),
                ('auto_approve_paid', models.BooleanField(default=False, help_text='Aus (Standard): der DBFV bewilligt jeden Antrag wie bisher. An: ein Antrag, den der Verband als bezahlt meldet, ist sofort bewilligt und gültig (PDF geht raus, Studio wird aktiviert); der DBFV kann ihn danach noch ablehnen. Wirkt nur zusammen mit „Zahlungen per API registrieren“.', verbose_name='Bezahlte API-Anträge sofort bewilligen')),
                ('contact_name', models.CharField(blank=True, default='', max_length=100, verbose_name='Ansprechpartner')),
                ('contact_email', models.EmailField(blank=True, default='', help_text='Beim Anlegen geht der Key einmalig mit seinen Rechten an diese Adresse. Danach ist er nicht mehr einsehbar, nur noch ersetzbar.', max_length=254, verbose_name='E-Mail des Ansprechpartners')),
                ('notification_email', models.EmailField(blank=True, default='', help_text='Erhält Statusmeldungen: Antrag bewilligt, abgelehnt, zurückgesetzt oder gelöscht, Geldeingang beim DBFV bestätigt, Key gesperrt. Leer: E-Mail des Ansprechpartners.', max_length=254, verbose_name='E-Mail für Benachrichtigungen')),
                ('allowed_states', models.ManyToManyField(blank=True, help_text='Beschränkt diesen Key auf die ausgewählten Landesverbände. Für normale Landesverbands-Keys muss mindestens ein Verband gesetzt sein.', related_name='api_keys', to='submission.state', verbose_name='Erlaubte Landesverbände')),
                ('owner', models.ForeignKey(blank=True, editable=False, help_text='Benutzer der Gruppe „API“, angelegt mit dem Key.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='owned_api_keys', to=settings.AUTH_USER_MODEL, verbose_name='API-Benutzer')),
            ],
            options={
                'verbose_name': 'API-Key',
                'verbose_name_plural': 'API-Keys',
                'ordering': ('-created',),
                'abstract': False,
            },
        ),
        migrations.CreateModel(
            name='APIKeyRequest',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('status', models.CharField(choices=[('1', 'Eingegangen'), ('2', 'Bewilligt'), ('3', 'Abgelehnt')], default='1', max_length=2)),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='Eingegangen am')),
                ('organization', models.CharField(max_length=150, verbose_name='Organisation / Verband')),
                ('contact_name', models.CharField(max_length=100, verbose_name='Ansprechpartner')),
                ('email', models.EmailField(help_text='An diese Adresse geht der API-Key nach der Bewilligung.', max_length=254, verbose_name='E-Mail')),
                ('notification_email', models.EmailField(blank=True, default='', help_text='Hierhin melden wir, wenn ein Antrag bewilligt, abgelehnt oder geändert wird, der DBFV einen Geldeingang bestätigt oder der Key gesperrt wird. Leer: die E-Mail oben.', max_length=254, verbose_name='E-Mail für Benachrichtigungen')),
                ('phone', models.CharField(blank=True, max_length=40, verbose_name='Telefon')),
                ('allow_lookup_licenses', models.BooleanField(default=False, help_text='Abfragen, ob eine Person eine gültige Lizenz hat (ohne Personendaten).', verbose_name='Lizenzen prüfen')),
                ('allow_lookup_all_states', models.BooleanField(default=False, help_text='Auch Lizenzen anderer Landesverbände prüfen, z. B. für Gaststarter.', verbose_name='Lizenzen bundesweit prüfen')),
                ('allow_submit_starter', models.BooleanField(default=False, verbose_name='Starterlizenzen beantragen')),
                ('allow_submit_international', models.BooleanField(default=False, verbose_name='Internationale Starterlizenzen beantragen')),
                ('allow_submit_gym', models.BooleanField(default=False, verbose_name='Studiolizenzen beantragen')),
                ('allow_submit_judge', models.BooleanField(default=False, verbose_name='Kampfrichterlizenzen beantragen')),
                ('allow_register_payments', models.BooleanField(default=False, help_text='Beim Beantragen mitteilen, dass die Gebühr schon bezahlt wurde (z. B. über den eigenen Shop).', verbose_name='Zahlungen registrieren')),
                ('allow_read_submissions', models.BooleanField(default=False, help_text='Status und Daten der Anträge des eigenen Verbands abrufen.', verbose_name='Eigene Anträge lesen')),
                ('allow_export_licenses', models.BooleanField(default=False, help_text='Liste aller gültigen Lizenzen des eigenen Verbands abrufen.', verbose_name='Lizenzliste exportieren')),
                ('intended_use', models.TextField(verbose_name='Verwendungszweck')),
                ('allowed_ips', models.CharField(blank=True, help_text='Kommagetrennte IPs oder CIDR-Bereiche, von denen aus zugegriffen wird.', max_length=255, validators=[api.models.validate_ip_list], verbose_name='Server-IPs (optional)')),
                ('decided_at', models.DateTimeField(blank=True, editable=False, null=True, verbose_name='Entschieden am')),
                ('internal_note', models.TextField(blank=True, verbose_name='Interne Notiz')),
                ('decided_by', models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='Entschieden von')),
                ('states', models.ManyToManyField(help_text='Für welche Landesverbände der Zugang gelten soll.', related_name='api_key_requests', to='submission.state', verbose_name='Landesverbände')),
                ('api_key', models.OneToOneField(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='key_request', to='api.scopedapikey', verbose_name='Erstellter API-Key')),
            ],
            options={
                'verbose_name': 'API-Key-Antrag',
                'verbose_name_plural': 'API-Key-Anträge',
                'ordering': ['-created_at'],
            },
        ),
        migrations.RunPython(groups_and_rights, remove_groups_and_rights),
    ]
