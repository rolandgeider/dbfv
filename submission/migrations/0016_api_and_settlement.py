import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


# Applications created via the REST API (key, reference, payment), settlement
# of fees collected by a state association, and bank accounts per state.

# Exactly the values that were hard-coded in get_bank_account() before:
# state pk -> (starter account pk, judge account pk)
PREVIOUS_RULES = {
    10: (2, 2),    # NRW
    3: (3, None),  # Berlin (judges paid the federal account)
}


def copy_hard_coded_accounts(apps, schema_editor):
    State = apps.get_model('submission', 'State')
    BankAccount = apps.get_model('submission', 'BankAccount')
    existing = set(BankAccount.objects.values_list('pk', flat=True))
    for state_pk, (starter, judge) in PREVIOUS_RULES.items():
        State.objects.filter(pk=state_pk).update(
            starter_bank_account_id=starter if starter in existing else None,
            judge_bank_account_id=judge if judge in existing else None,
        )

class Migration(migrations.Migration):

    dependencies = [
        ('submission', '0015_alter_submissiongym_options_and_more'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='bankaccount',
            options={'verbose_name': 'Bankverbindung', 'verbose_name_plural': 'Bankverbindungen'},
        ),
        migrations.AlterModelOptions(
            name='state',
            options={'verbose_name': 'Bundesland', 'verbose_name_plural': 'Bundesländer'},
        ),
        migrations.AddField(
            model_name='state',
            name='judge_bank_account',
            field=models.ForeignKey(blank=True, help_text='Leer: Konto des DBFV.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='submission.bankaccount', verbose_name='Konto für Kampfrichterlizenzen'),
        ),
        migrations.AddField(
            model_name='state',
            name='starter_bank_account',
            field=models.ForeignKey(blank=True, help_text='Auf dieses Konto überweisen Athleten aus Studios dieses Bundeslandes. Leer: Konto des DBFV.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='submission.bankaccount', verbose_name='Konto für Starterlizenzen'),
        ),
        migrations.AddField(
            model_name='submissiongym',
            name='api_key_prefix',
            field=models.CharField(blank=True, editable=False, max_length=8),
        ),
        migrations.AddField(
            model_name='submissiongym',
            name='created_via_api',
            field=models.BooleanField(default=False, editable=False),
        ),
        migrations.AddField(
            model_name='submissiongym',
            name='external_reference',
            field=models.CharField(blank=True, default=None, editable=False, max_length=120, null=True),
        ),
        migrations.AddField(
            model_name='submissiongym',
            name='payment_amount_cents',
            field=models.PositiveIntegerField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='submissiongym',
            name='payment_method',
            field=models.CharField(blank=True, editable=False, max_length=40),
        ),
        migrations.AddField(
            model_name='submissiongym',
            name='payment_note',
            field=models.TextField(blank=True, editable=False),
        ),
        migrations.AddField(
            model_name='submissiongym',
            name='payment_received_at',
            field=models.DateTimeField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='submissiongym',
            name='payment_reference',
            field=models.CharField(blank=True, editable=False, max_length=120),
        ),
        migrations.AddField(
            model_name='submissiongym',
            name='payment_status',
            field=models.CharField(choices=[('none', 'Keine Zahlung registriert'), ('pending', 'Zahlung vorgemerkt'), ('paid', 'Bezahlt'), ('failed', 'Zahlung fehlgeschlagen'), ('refunded', 'Erstattet')], default='none', editable=False, max_length=16),
        ),
        migrations.AddField(
            model_name='submissiongym',
            name='settlement_received_at',
            field=models.DateField(blank=True, editable=False, null=True, verbose_name='Beim DBFV eingegangen am'),
        ),
        migrations.AddField(
            model_name='submissiongym',
            name='settlement_reference',
            field=models.CharField(blank=True, editable=False, max_length=120, verbose_name='Verwendungszweck der Überweisung'),
        ),
        migrations.AddField(
            model_name='submissiongym',
            name='settlement_status',
            field=models.CharField(choices=[('none', 'Nicht abgerechnet'), ('transferred', 'An DBFV überwiesen'), ('received', 'Beim DBFV eingegangen')], default='none', editable=False, max_length=16, verbose_name='Abrechnung mit dem DBFV'),
        ),
        migrations.AddField(
            model_name='submissiongym',
            name='settlement_transferred_at',
            field=models.DateField(blank=True, editable=False, null=True, verbose_name='An DBFV überwiesen am'),
        ),
        migrations.AddField(
            model_name='submissioninternational',
            name='api_key_prefix',
            field=models.CharField(blank=True, editable=False, max_length=8),
        ),
        migrations.AddField(
            model_name='submissioninternational',
            name='created_via_api',
            field=models.BooleanField(default=False, editable=False),
        ),
        migrations.AddField(
            model_name='submissioninternational',
            name='external_reference',
            field=models.CharField(blank=True, default=None, editable=False, max_length=120, null=True),
        ),
        migrations.AddField(
            model_name='submissioninternational',
            name='payment_amount_cents',
            field=models.PositiveIntegerField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='submissioninternational',
            name='payment_method',
            field=models.CharField(blank=True, editable=False, max_length=40),
        ),
        migrations.AddField(
            model_name='submissioninternational',
            name='payment_note',
            field=models.TextField(blank=True, editable=False),
        ),
        migrations.AddField(
            model_name='submissioninternational',
            name='payment_received_at',
            field=models.DateTimeField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='submissioninternational',
            name='payment_reference',
            field=models.CharField(blank=True, editable=False, max_length=120),
        ),
        migrations.AddField(
            model_name='submissioninternational',
            name='payment_status',
            field=models.CharField(choices=[('none', 'Keine Zahlung registriert'), ('pending', 'Zahlung vorgemerkt'), ('paid', 'Bezahlt'), ('failed', 'Zahlung fehlgeschlagen'), ('refunded', 'Erstattet')], default='none', editable=False, max_length=16),
        ),
        migrations.AddField(
            model_name='submissioninternational',
            name='settlement_received_at',
            field=models.DateField(blank=True, editable=False, null=True, verbose_name='Beim DBFV eingegangen am'),
        ),
        migrations.AddField(
            model_name='submissioninternational',
            name='settlement_reference',
            field=models.CharField(blank=True, editable=False, max_length=120, verbose_name='Verwendungszweck der Überweisung'),
        ),
        migrations.AddField(
            model_name='submissioninternational',
            name='settlement_status',
            field=models.CharField(choices=[('none', 'Nicht abgerechnet'), ('transferred', 'An DBFV überwiesen'), ('received', 'Beim DBFV eingegangen')], default='none', editable=False, max_length=16, verbose_name='Abrechnung mit dem DBFV'),
        ),
        migrations.AddField(
            model_name='submissioninternational',
            name='settlement_transferred_at',
            field=models.DateField(blank=True, editable=False, null=True, verbose_name='An DBFV überwiesen am'),
        ),
        migrations.AddField(
            model_name='submissionjudge',
            name='api_key_prefix',
            field=models.CharField(blank=True, editable=False, max_length=8),
        ),
        migrations.AddField(
            model_name='submissionjudge',
            name='created_via_api',
            field=models.BooleanField(default=False, editable=False),
        ),
        migrations.AddField(
            model_name='submissionjudge',
            name='external_reference',
            field=models.CharField(blank=True, default=None, editable=False, max_length=120, null=True),
        ),
        migrations.AddField(
            model_name='submissionjudge',
            name='payment_amount_cents',
            field=models.PositiveIntegerField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='submissionjudge',
            name='payment_method',
            field=models.CharField(blank=True, editable=False, max_length=40),
        ),
        migrations.AddField(
            model_name='submissionjudge',
            name='payment_note',
            field=models.TextField(blank=True, editable=False),
        ),
        migrations.AddField(
            model_name='submissionjudge',
            name='payment_received_at',
            field=models.DateTimeField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='submissionjudge',
            name='payment_reference',
            field=models.CharField(blank=True, editable=False, max_length=120),
        ),
        migrations.AddField(
            model_name='submissionjudge',
            name='payment_status',
            field=models.CharField(choices=[('none', 'Keine Zahlung registriert'), ('pending', 'Zahlung vorgemerkt'), ('paid', 'Bezahlt'), ('failed', 'Zahlung fehlgeschlagen'), ('refunded', 'Erstattet')], default='none', editable=False, max_length=16),
        ),
        migrations.AddField(
            model_name='submissionjudge',
            name='settlement_received_at',
            field=models.DateField(blank=True, editable=False, null=True, verbose_name='Beim DBFV eingegangen am'),
        ),
        migrations.AddField(
            model_name='submissionjudge',
            name='settlement_reference',
            field=models.CharField(blank=True, editable=False, max_length=120, verbose_name='Verwendungszweck der Überweisung'),
        ),
        migrations.AddField(
            model_name='submissionjudge',
            name='settlement_status',
            field=models.CharField(choices=[('none', 'Nicht abgerechnet'), ('transferred', 'An DBFV überwiesen'), ('received', 'Beim DBFV eingegangen')], default='none', editable=False, max_length=16, verbose_name='Abrechnung mit dem DBFV'),
        ),
        migrations.AddField(
            model_name='submissionjudge',
            name='settlement_transferred_at',
            field=models.DateField(blank=True, editable=False, null=True, verbose_name='An DBFV überwiesen am'),
        ),
        migrations.AddField(
            model_name='submissionstarter',
            name='api_key_prefix',
            field=models.CharField(blank=True, editable=False, max_length=8),
        ),
        migrations.AddField(
            model_name='submissionstarter',
            name='created_via_api',
            field=models.BooleanField(default=False, editable=False),
        ),
        migrations.AddField(
            model_name='submissionstarter',
            name='external_reference',
            field=models.CharField(blank=True, default=None, editable=False, max_length=120, null=True),
        ),
        migrations.AddField(
            model_name='submissionstarter',
            name='payment_amount_cents',
            field=models.PositiveIntegerField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='submissionstarter',
            name='payment_method',
            field=models.CharField(blank=True, editable=False, max_length=40),
        ),
        migrations.AddField(
            model_name='submissionstarter',
            name='payment_note',
            field=models.TextField(blank=True, editable=False),
        ),
        migrations.AddField(
            model_name='submissionstarter',
            name='payment_received_at',
            field=models.DateTimeField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='submissionstarter',
            name='payment_reference',
            field=models.CharField(blank=True, editable=False, max_length=120),
        ),
        migrations.AddField(
            model_name='submissionstarter',
            name='payment_status',
            field=models.CharField(choices=[('none', 'Keine Zahlung registriert'), ('pending', 'Zahlung vorgemerkt'), ('paid', 'Bezahlt'), ('failed', 'Zahlung fehlgeschlagen'), ('refunded', 'Erstattet')], default='none', editable=False, max_length=16),
        ),
        migrations.AddField(
            model_name='submissionstarter',
            name='settlement_received_at',
            field=models.DateField(blank=True, editable=False, null=True, verbose_name='Beim DBFV eingegangen am'),
        ),
        migrations.AddField(
            model_name='submissionstarter',
            name='settlement_reference',
            field=models.CharField(blank=True, editable=False, max_length=120, verbose_name='Verwendungszweck der Überweisung'),
        ),
        migrations.AddField(
            model_name='submissionstarter',
            name='settlement_status',
            field=models.CharField(choices=[('none', 'Nicht abgerechnet'), ('transferred', 'An DBFV überwiesen'), ('received', 'Beim DBFV eingegangen')], default='none', editable=False, max_length=16, verbose_name='Abrechnung mit dem DBFV'),
        ),
        migrations.AddField(
            model_name='submissionstarter',
            name='settlement_transferred_at',
            field=models.DateField(blank=True, editable=False, null=True, verbose_name='An DBFV überwiesen am'),
        ),
        migrations.AddConstraint(
            model_name='submissiongym',
            constraint=models.UniqueConstraint(fields=('api_key_prefix', 'external_reference'), name='submissiongym_api_reference_unique'),
        ),
        migrations.AddConstraint(
            model_name='submissioninternational',
            constraint=models.UniqueConstraint(fields=('api_key_prefix', 'external_reference'), name='submissioninternational_api_reference_unique'),
        ),
        migrations.AddConstraint(
            model_name='submissionjudge',
            constraint=models.UniqueConstraint(fields=('api_key_prefix', 'external_reference'), name='submissionjudge_api_reference_unique'),
        ),
        migrations.AddConstraint(
            model_name='submissionstarter',
            constraint=models.UniqueConstraint(fields=('api_key_prefix', 'external_reference'), name='submissionstarter_api_reference_unique'),
        ),
        migrations.RunPython(copy_hard_coded_accounts, migrations.RunPython.noop),
    ]
