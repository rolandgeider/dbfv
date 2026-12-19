# -*- coding: utf-8 -*-

# This file is part of the DBFV submission site
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with the DBFV site.  If not, see <http://www.gnu.org/licenses/>.

# Standard Library
import logging
from email.mime.application import MIMEApplication
from functools import wraps

# Django
from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.core.mail import EmailMultiAlternatives
from django.db import models
from django.db.models.signals import post_save
from django.http import (
    HttpRequest,
    HttpResponse,
)
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

# dbfv
from mails import values as mail_values
from mails.render import compose
from submission.helpers import build_starter_pdf, build_judge_pdf

logger = logging.getLogger(__name__)


class ManagerEmail(models.Model):
    """
    Emails to be notified when a new submission is entered
    """

    email = models.EmailField(_(u'Email'), max_length=30)

    def __str__(self):
        """
        Return a more human-readable representation
        """
        return self.email


# Account of the DBFV federal association (used whenever a state has no own account)
FEDERAL_BANK_ACCOUNT_ID = 1


class BankAccount(models.Model):
    """
    Model for a bank account
    """

    class Meta:
        verbose_name = 'Bankverbindung'
        verbose_name_plural = 'Bankverbindungen'

    owner_name = models.CharField(
        verbose_name='Begünstigter',
        max_length=100,
    )
    iban = models.CharField(
        verbose_name='IBAN',
        max_length=34,
    )
    bic = models.CharField(
        verbose_name='BIC', max_length=11, help_text=u'Nur bei Auslandsüberweisung nötig'
    )
    bank_name = models.CharField(
        verbose_name='Bankname',
        max_length=30,
    )

    def __str__(self):
        """
        Return a more human-readable representation
        """
        return "%s, BIC: %s" % (self.iban, self.bic)


class State(models.Model):
    """
    Model for a state
    """

    class Meta:
        verbose_name = 'Bundesland'
        verbose_name_plural = 'Bundesländer'

    name = models.CharField(
        verbose_name='Name',
        max_length=100,
    )
    short_name = models.CharField(
        verbose_name='Kürzel',
        max_length=3,
    )
    email = models.EmailField(verbose_name='Email', max_length=120, blank=True)
    bank_account = models.ForeignKey(
        BankAccount, verbose_name='Bankkonto', on_delete=models.CASCADE
    )
    starter_bank_account = models.ForeignKey(
        BankAccount,
        verbose_name='Konto für Starterlizenzen',
        help_text='Auf dieses Konto überweisen Athleten aus Studios dieses Bundeslandes. '
        'Leer: Konto des DBFV.',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
    )
    judge_bank_account = models.ForeignKey(
        BankAccount,
        verbose_name='Konto für Kampfrichterlizenzen',
        help_text='Leer: Konto des DBFV.',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
    )

    def __str__(self):
        """
        Return a more human-readable representation
        """
        return self.name


class Gym(models.Model):
    """
    Model for a gym
    """

    class Meta:
        """
        Order first by state name, then by gym name
        """
        ordering = ["state__name", "name"]

    # Properties
    name = models.CharField(
        verbose_name='Name',
        max_length=100,
    )
    email = models.EmailField(verbose_name='Email', blank=True, null=True)
    state = models.ForeignKey(State, verbose_name='Bundesland', on_delete=models.CASCADE)

    owner = models.CharField(verbose_name='Inhaber', max_length=100, blank=True, null=True)
    zip_code = models.IntegerField(_(u'PLZ'), blank=True, null=True)
    city = models.CharField(_(u'Ort'), max_length=30, blank=True, null=True)
    street = models.CharField(_(u'Straße'), max_length=30, blank=True, null=True)
    is_active = models.BooleanField(_('Ist aktiv'), default=True)

    def __str__(self):
        """
        Return a more human-readable representation
        """
        return u"{0} ({1}, {2})".format(self.name, self.city, self.state)

    def get_absolute_url(self):
        return reverse('gym-view', kwargs={'pk': self.id})


class Country(models.Model):
    """
    Model for a country
    """

    # This field is required.
    name = models.CharField(max_length=40)

    def __str__(self):
        """
        Return a more human-readable representation
        """
        return self.name


def attachment_submission_dir(instance, filename):
    return "anlagen/antrag/%s/%s/%s" % (instance.gym.state.short_name, instance.gym_id, filename)


#
#
# Submissions
#
#
def api_reference_constraint(model_name):
    """Unique (api_key_prefix, external_reference) per submission model.

    NULL references (web submissions) never collide, on every supported
    backend, which is why ``external_reference`` is nullable instead of ''.
    """
    return models.UniqueConstraint(
        fields=['api_key_prefix', 'external_reference'],
        name=f'{model_name}_api_reference_unique',
    )


class AbstractSubmission(models.Model):
    """
    Abstract class with fields and logic common to all submissions types
    (starter, gym and judge)
    """

    class Meta:
        """
        This is an abstract class
        """
        abstract = True

    MAILMERGE_HEADER = []

    SUBMISSION_STATUS_EINGEGANGEN = '1'
    SUBMISSION_STATUS_BEWILLIGT = '2'
    SUBMISSION_STATUS_ABGELEHNT = '3'

    SUBMISSION_STATUS = (
        (SUBMISSION_STATUS_EINGEGANGEN, 'Eingegangen'),
        (SUBMISSION_STATUS_BEWILLIGT, 'Bewilligt'),
        (SUBMISSION_STATUS_ABGELEHNT, 'Abgelehnt'),
    )
    PAYMENT_STATUS_NONE = 'none'
    PAYMENT_STATUS_PENDING = 'pending'
    PAYMENT_STATUS_PAID = 'paid'
    PAYMENT_STATUS_FAILED = 'failed'
    PAYMENT_STATUS_REFUNDED = 'refunded'
    PAYMENT_STATUS = (
        (PAYMENT_STATUS_NONE, 'Keine Zahlung registriert'),
        (PAYMENT_STATUS_PENDING, 'Zahlung vorgemerkt'),
        (PAYMENT_STATUS_PAID, 'Bezahlt'),
        (PAYMENT_STATUS_FAILED, 'Zahlung fehlgeschlagen'),
        (PAYMENT_STATUS_REFUNDED, 'Erstattet'),
    )

    user = models.ForeignKey(User, verbose_name=_('User'), editable=False, on_delete=models.CASCADE)
    creation_date = models.DateField(_('Creation date'), auto_now_add=True)
    submission_status = models.CharField(
        max_length=2, choices=SUBMISSION_STATUS, default=SUBMISSION_STATUS_EINGEGANGEN
    )
    mail_merge = models.BooleanField(default=False, editable=False)
    """Deprecated"""

    pdf_sent = models.BooleanField(default=False)
    """Flag indicating whether the athlete has received the confirmation PDF"""

    created_via_api = models.BooleanField(default=False, editable=False)
    api_key_prefix = models.CharField(max_length=8, blank=True, editable=False)
    external_reference = models.CharField(
        max_length=120, blank=True, null=True, default=None, editable=False
    )
    """Client-side reference of API-created submissions; NULL for web submissions.
    Unique per API key (see ``api_reference_constraint``) so that a retried
    request can never create a second submission."""
    payment_status = models.CharField(
        max_length=16, choices=PAYMENT_STATUS, default=PAYMENT_STATUS_NONE, editable=False
    )
    payment_method = models.CharField(max_length=40, blank=True, editable=False)
    payment_reference = models.CharField(max_length=120, blank=True, editable=False)
    payment_amount_cents = models.PositiveIntegerField(blank=True, null=True, editable=False)
    payment_received_at = models.DateTimeField(blank=True, null=True, editable=False)
    payment_note = models.TextField(blank=True, editable=False)

    # Forwarding of fees a state association collected itself (e.g. NRW) to the
    # DBFV: the association reports the transfer via API, the DBFV confirms
    # receipt in the admin. Not used for web submissions.
    SETTLEMENT_NONE = 'none'
    SETTLEMENT_TRANSFERRED = 'transferred'
    SETTLEMENT_RECEIVED = 'received'
    SETTLEMENT_STATUS = (
        (SETTLEMENT_NONE, 'Nicht abgerechnet'),
        (SETTLEMENT_TRANSFERRED, 'An DBFV überwiesen'),
        (SETTLEMENT_RECEIVED, 'Beim DBFV eingegangen'),
    )
    settlement_status = models.CharField(
        'Abrechnung mit dem DBFV', max_length=16, choices=SETTLEMENT_STATUS,
        default=SETTLEMENT_NONE, editable=False,
    )
    settlement_reference = models.CharField(
        'Verwendungszweck der Überweisung', max_length=120, blank=True, editable=False,
    )
    settlement_transferred_at = models.DateField(
        'An DBFV überwiesen am', blank=True, null=True, editable=False,
    )
    settlement_received_at = models.DateField(
        'Beim DBFV eingegangen am', blank=True, null=True, editable=False,
    )

    @property
    def payment_amount_display(self):
        """Registered payment amount as '90,00 €' for mails; '' if none."""
        if self.payment_amount_cents is None:
            return ''
        euro, cents = divmod(self.payment_amount_cents, 100)
        return f'{euro},{cents:02d} €'

    def get_bank_designated_use(self):
        """
        Returns the designated use to be used when doing the bank transfer
        """
        return u'{0} {1}<br>\n{2}'.format(self.get_license_type(), self.pk, self.get_name)

    def get_bank_designated_use_text(self):
        """Plain-text variant of the designated use (API responses, mails)."""
        return u'{0} {1} {2}'.format(self.get_license_type(), self.pk, self.get_name)

    def is_delete_protected(self):
        """Paid API applications stay: the payment went to the association and
        belongs in the settlement with the DBFV. Reject instead of deleting."""
        return bool(self.created_via_api and self.payment_status == self.PAYMENT_STATUS_PAID)

    def license_pdf_goes_out(self):
        """Whether an approval mails a licence PDF: only starter and judge
        licences have one, and only with a recipient address."""
        return hasattr(self, 'send_pdf_email') and bool(self.pdf_recipient())

    def pdf_recipient(self):
        """
        Address the license PDF goes to: the applicant's address from the
        submission, falling back to the owning account. API-created submissions
        belong to a technical user without e-mail, so the submission's own
        address is the only one that reaches the athlete.
        """
        if not self.created_via_api:
            # Web submissions: unchanged, the PDF goes to the account address.
            return (self.user.email or '').strip()
        return (getattr(self, 'email', '') or self.user.email or '').strip()

    def _send_approval_pdf(self, update_fields):
        """Send on approval or retry an undelivered PDF; preserve partial saves."""
        if not self.pk or self.submission_status != self.SUBMISSION_STATUS_BEWILLIGT:
            return update_fields
        if not self.created_via_api:
            # Web submissions: unchanged behaviour, every save of an approved
            # submission (re)sends the PDF.
            self.send_pdf_email()
            self.pdf_sent = True
            if update_fields is not None:
                return set(update_fields) | {'pdf_sent'}
            return update_fields
        if update_fields is not None and not {'submission_status', 'email'} & set(update_fields):
            return update_fields
        previous = type(self).objects.filter(pk=self.pk).values('submission_status', 'pdf_sent').first()
        if previous and (
            previous['submission_status'] != self.SUBMISSION_STATUS_BEWILLIGT
            or not previous['pdf_sent']
        ) and self.send_pdf_email():
            self.pdf_sent = True
            if update_fields is not None:
                return set(update_fields) | {'pdf_sent'}
        return update_fields

    def get_email_list(self):
        """
        Collects and returns a list with the recipients of notification emails
        """
        raise NotImplementedError('You must implement this method in derived classes')

    def get_email_subject(self):
        """
        Returns the subject for the notification email
        """
        return u'Neue {0} beantragt von {1}'.format(self.get_license_type(), self.get_name)

    def get_email_template(self):
        """
        Returns the template used for the notification email
        """
        raise NotImplementedError('You must implement this method in derived classes')

    @staticmethod
    def get_license_type():
        """
        Returns the name of the license, this is used e.g. in the email subject
        """
        raise NotImplementedError('You must implement this method in derived classes')

    def get_search_json(self):
        """
        Returns the necessary JSON to be used in the search
        """
        return {
            'id': self.id,
            'name': self.get_name,
            'status': self.get_submission_status_display(),
            'date': self.creation_date.strftime("%d.%m.%Y")
        }

    def notification_email_hook(self):
        """
        Hook to perform custom logic after sending the notification emails
        """
        pass

    def send_emails(self, extra_data=None):
        """
        Email the managers
        """
        if extra_data is None:
            extra_data = []
        context = {'submission': self,
                   'fee': self.FEE,
                   'bankaccount': BankAccount.objects.get(pk=self.get_bank_account()),
                   'extra_data': extra_data}
        for email in self.get_email_list():

            if email == self.email:
                context['is_user'] = True
            else:
                context['is_user'] = False

            message = render_to_string(self.get_email_template(), context)
            subject, message = compose(
                self.MAIL_KEY_NEW,
                lambda context=dict(context): mail_values.new_submission(self, context),
                classic=(self.get_email_subject(), message),
            )
            mail.send_mail(
                subject,
                message,
                settings.DEFAULT_FROM_EMAIL,
                [email],
                fail_silently=True,
            )

        # Perform custom logic
        self.notification_email_hook()

    def get_mailmerge_row(self):
        """
        Returns a row for the mailmerge CSV export
        """
        raise NotImplementedError('You must implement this method in derived classes')


class SubmissionStarter(AbstractSubmission):
    """
    Model for a submission
    """

    MAIL_KEY_NEW = 'starter_new'

    class Meta:
        """
        Order first by state name, then by gym name
        """
        ordering = ["creation_date", "gym"]
        constraints = [api_reference_constraint("submissionstarter")]

    MAILMERGE_HEADER = [
        'ID', 'Vorname', 'Nachname', 'Geburtsdatum', 'Aktiv Seit', 'Straße', 'Hausnummer', 'PLZ',
        'Stadt', 'Telefon', 'Email', 'Nationalität', 'Größe', 'Gewicht', 'Kategorie', 'Studio',
        'Bundesverband', 'Datum', 'Jahr'
    ]

    SUBMISSION_CATEGORY = (
        ('1', u'Bikini-Fitness Klasse I'),
        ('19', u'Bikini-Fitness Klasse II'),
        ('20', u'Bikini-Fitness Klasse III'),
        ('21', u'Frauen Wellness Klasse'),
        ('2', u'Frauen Fitness-Figur Klasse I'),
        ('22', u'Frauen Fitness-Figur Klasse II'),
        # ('3', u'Frauen Bodyklasse'),
        ('4', u'Frauen Physique'),
        # ('5', u'Juniorenklasse'),
        ('6', u'Classic-Bodybuilding Klasse I'),
        ('23', u'Classic-Bodybuilding Klasse II'),
        ('30', u'Classic Physique'),
        ('7', u'Paare'),
        ('31', u'Fit Pairs'),
        ('8', u'Männer Physique Klassse I'),
        ('24', u'Männer Physique Klasse II'),
        ('25', u'Männer Physique Klasse III'),
        # ('9', u'Männer Bodyklasse'),
        # ('10', u'Wellness-Fitness'),
        ('11', u'Muscular-Physique'),
        # ('12', u'Masters-Männer BB'),
        ('26', u'Männer Klasse I'),
        ('27', u'Männer Klasse II'),
        ('28', u'Männer Klasse III'),
        ('29', u'Männer Klasse IV'),
        ('30', u'Männer Klasse V'),
        # ('13', u'Masters-Männer Classic BB'),
        # ('14', u'Masters-Männer Physique'),
        # ('15', u'Masters-Frauen Physique'),
        # ('16', u'Masters-Frauen Bikini Fitness'),
        # ('17', u'Masters-Frauen Figur'),
    )
    # Commented out: out = [3, 5, 9, 10, 12, 13, 14, 15, 16, 17]

    FEE = 90

    # Personal information
    date_of_birth = models.DateField(_('Geburtsdatum'))
    active_since = models.CharField(_('Aktiv seit'), max_length=20)
    last_name = models.CharField(_('Familienname'), max_length=30)
    first_name = models.CharField(_('Vorname'), max_length=30)
    street = models.CharField(_(u'Straße'), max_length=30)
    house_nr = models.CharField(_(u'Hausnummer'), max_length=30)
    zip_code = models.IntegerField(_(u'PLZ'))
    city = models.CharField(_(u'Ort'), max_length=30)
    tel_number = models.CharField(_(u'Tel. Nr.'), max_length=20)
    email = models.EmailField(_(u'Email'), max_length=120)
    nationality = models.ForeignKey(
        Country,
        verbose_name=u'Staatsangehörigkeit',
        default=37,  # Germany
        on_delete=models.CASCADE
    )
    height = models.IntegerField(_(u'Größe (cm)'))
    weight = models.DecimalField(_(u'Wettkampfgewicht (kg)'), max_digits=5, decimal_places=2)
    category = models.CharField(
        _(u'Kategorie'),
        max_length=2,
        choices=SUBMISSION_CATEGORY,
    )
    terms_and_conditions = models.BooleanField(
        'Hiermit erkläre ich mich mit den Regeln des DBFV e.V.', blank=False
    )

    # Other fields
    submission_last_year = models.BooleanField(
        u"Im Vorjahr wurde bereits eine Lizenz beantragt", default=False
    )

    gym = models.ForeignKey(Gym, verbose_name='Studio', on_delete=models.CASCADE)

    def __str__(self):
        """
        Return a more human-readable representation
        """
        return "%s - %s" % (self.creation_date, self.user)

    def get_absolute_url(self):
        return reverse('submission-view', kwargs={'pk': self.pk})

    @property
    def get_name(self):
        """
        Returns the name of the participant
        """
        return u"{0}, {1}".format(self.last_name, self.first_name)

    def get_bank_account(self):
        """
        Returns the correct bank account for this submission: the starter
        account of the gym's state, otherwise the federal account.

        Until 2026-12 this was hard-coded (NRW: 2, Berlin: 3); migration
        submission 0020 copies exactly these values into the states.
        """
        return self.gym.state.starter_bank_account_id or FEDERAL_BANK_ACCOUNT_ID

    @staticmethod
    def get_license_type():
        """
        Returns the name of the license, this is used e.g. in the email subject
        """
        return 'Starterlizenz'

    @staticmethod
    def get_email_template():
        """
        Returns the template used for the notification email
        """
        return 'submission/starter/email_new_submission.html'

    def send_pdf_email(self):
        """
        Sends the confirmation PDF to the user
        """
        email_subject = f'Starterlizenz {self.creation_date.year}'
        email_text = f"""Sehr geeehrte Dame, sehr geehrter Herr {self.last_name},
        
mit dieser E-Mail erhalten Sie ihre beantragte Starterlizenz des DBFV e. V. für
das Kalenderjahr {self.creation_date.year}.

Wir wünschen Ihnen eine gute Vorbereitung und viel Spaß und Erfolg bei der
Teilnahme an unseren Meisterschaften.

Ihr DBFV e. V.
        """
        email_subject, email_text = compose(
            'starter_pdf', lambda: mail_values.license_pdf(self), classic=(email_subject, email_text))
        recipient = self.pdf_recipient()
        if not recipient:
            logger.warning(f'No recipient for PDF of submission {self.id}, skipping')
            return False
        logger.info(f'Sending PDF for submission {self.id} - ({recipient})')
        msg = EmailMultiAlternatives(
            email_subject,
            email_text,
            settings.DEFAULT_FROM_EMAIL,
            [recipient],
        )
        msg.mixed_subtype = 'related'

        # Build the PDF and attach it to the email
        response = HttpResponse(content_type='application/pdf')
        build_starter_pdf(HttpRequest(), self, response)
        msg_part = MIMEApplication(response.content)
        msg_part['Content-Disposition'] = f'attachment; filename="Starterlizenz-{self.id}.pdf"'
        msg.attach(msg_part)

        # Send the email
        return msg.send() == 1

    def get_email_list(self):
        """
        Collects and returns a list with the recipients of notification emails
        """
        email_list = []
        for email in ManagerEmail.objects.all():
            email_list.append(email.email)

        if self.gym.email:
            email_list.append(self.gym.email)

        if self.gym.state.email:
            email_list.append(self.gym.state.email)

        # Hamburg
        if self.gym.state.pk == 6:
            email_list.append('clausmaibaum@web.de')

        # Hessen
        if self.gym.state.pk == 7:
            email_list.append('info@hbbkv.com')

        # Bayern
        if self.gym.state.pk == 2:
            email_list.append('lambert.boehm@blv-bfk.de')

        email_list.append(self.email)
        return email_list

    def notification_email_hook(self):
        """
        Notify the managers if the selected gym has no email
        """
        if not self.gym.email:
            subject, body = compose(
                'starter_no_gym_email', lambda: mail_values.gym_without_email(self),
                classic=(
                    'Studio hat keine Emailadresse',
                    u"Eine Starterlizenz wurde für ein Studio beantragt, dass\n"
                    u"keine Emailadresse im System hinterlegt hat.\n\n"
                    u"* Nr.:        {studio.pk}\n"
                    u"* Name:       {studio.name}\n"
                    u"* Bundesland: {studio.state.name}\n".format(studio=self.gym),
                ),
            )
            for email in ManagerEmail.objects.all():
                mail.send_mail(
                    subject,
                    body,
                    settings.DEFAULT_FROM_EMAIL, [email.email],
                    fail_silently=True
                )

    def get_search_json(self):
        """
        Returns the necessary JSON to be used in the search
        """
        data = super(SubmissionStarter, self).get_search_json()
        data['state'] = self.gym.state.name
        data['category'] = self.get_category_display()
        data['gym'] = self.gym.name
        return data

    def get_mailmerge_row(self):
        """
        Returns a row for the mailmerge CSV export
        """
        return [
            self.pk,
            self.first_name,
            self.last_name,
            self.date_of_birth,
            self.active_since,
            self.street,
            self.house_nr,
            self.zip_code,
            self.city,
            self.tel_number,
            self.email,
            self.nationality.name,
            self.height,
            self.weight,
            self.get_category_display(),
            self.gym.name,
            self.gym.state,
            self.creation_date,
            self.creation_date.year,
        ]

    def save(self, *args, **kwargs):
        """
        For existing submissions, if we change the status to approved, email the user
        """
        kwargs['update_fields'] = self._send_approval_pdf(kwargs.get('update_fields'))

        super().save(*args, **kwargs)


class SubmissionInternational(AbstractSubmission):
    """
    Model for a submission
    """

    MAIL_KEY_NEW = 'international_new'

    class Meta:
        """
        Order first by state name, then by gym name
        """
        ordering = ["creation_date", "gym"]
        constraints = [api_reference_constraint("submissioninternational")]

    MAILMERGE_HEADER = [
        'ID', 'Vorname', 'Nachname', 'Geburtsdatum', 'Aktiv Seit', 'Straße', 'PLZ', 'Stadt',
        'Telefon', 'Email', 'Nationalität', 'Größe', 'Gewicht', 'Kategorie', 'Studio',
        'Bundesverband', 'Datum', 'Jahr', 'Meisterschaft', 'Datum der Meisterschaft'
    ]

    FEE = 20

    # Personal information
    date_of_birth = models.DateField(_('Geburtsdatum'))
    last_name = models.CharField(_('Familienname'), max_length=30)
    first_name = models.CharField(_('Vorname'), max_length=30)
    street = models.CharField(_(u'Straße'), max_length=30)
    zip_code = models.IntegerField(_(u'PLZ'))
    city = models.CharField(_(u'Ort'), max_length=30)
    tel_number = models.CharField(_(u'Tel. Nr.'), max_length=20)
    email = models.EmailField(_(u'Email'), max_length=120)
    nationality = models.ForeignKey(
        Country,
        verbose_name=u'Staatsangehörigkeit',
        default=37,  # Germany
        on_delete=models.CASCADE
    )
    height = models.IntegerField(_(u'Größe (cm)'))
    weight = models.DecimalField(_(u'Wettkampfgewicht in kg (ca.)'), max_digits=5, decimal_places=2)
    category = models.CharField(_(u'Kategorie'), max_length=100)
    championship = models.CharField(
        _(u'Meisterschaft'), help_text=u'Meisterschaft in der Du starten möchtest', max_length=150
    )
    championship_date = models.DateField(_(u'Datum der Meisterschaft'))

    best_placement = models.CharField(
        u'Beste Platzierung',
        max_length=150,
        help_text='Beste Platzierung auf einer deutschen '
        'DBFV/IFBB-Meisterschaft, mit Datum und Kategorie'
    )

    gym = models.ForeignKey(Gym, verbose_name='Studio', on_delete=models.CASCADE)

    def __str__(self):
        """
        Return a more human-readable representation
        """
        return "%s - %s" % (self.creation_date, self.user)

    def get_absolute_url(self):
        return reverse('submission-international-view', kwargs={'pk': self.pk})

    @property
    def get_name(self):
        """
        Returns the name of the participant
        """
        return u"{0}, {1}".format(self.last_name, self.first_name)

    def get_bank_account(self):
        """
        Returns the correct bank account for this submission

        Since 2024-04-04: always return the federal account
        """

        return 1

    @staticmethod
    def get_license_type():
        """
        Returns the name of the license, this is used e.g. in the email subject
        """
        return 'Internationaler Start'

    def get_email_template(self):
        """
        Returns the template used for the notification email
        """
        return 'submission/international/email_new_submission.html'

    def get_email_list(self):
        """
        Collects and returns a list with the recipients of notification emails
        """

        # TODO: we should probably just read this from the admin list
        email_list = [
            'info@dbfv.de',
            'Margret.Netack@t-online.de',
            self.email
        ]

        if self.gym.state.email:
            email_list.append(self.gym.state.email)
        return email_list

    def notification_email_hook(self):
        """
        Notify the managers if the selected gym has no email
        """
        if not self.gym.email:
            subject, body = compose(
                'international_no_gym_email', lambda: mail_values.gym_without_email(self),
                classic=(
                    'Studio hat keine Emailadresse',
                    u"Eine internationale Lizenz wurde für ein Studio beantragt, dass\n"
                    u"keine Emailadresse im System hinterlegt hat.\n\n"
                    u"* Nr.:        {studio.pk}\n"
                    u"* Name:       {studio.name}\n"
                    u"* Bundesland: {studio.state.name}\n".format(studio=self.gym),
                ),
            )
            for email in ManagerEmail.objects.all():
                mail.send_mail(
                    subject,
                    body,
                    settings.DEFAULT_FROM_EMAIL, [email.email],
                    fail_silently=True
                )

    def get_search_json(self):
        """
        Returns the necessary JSON to be used in the search
        """
        data = super().get_search_json()
        data['state'] = self.gym.state.name
        data['category'] = self.category
        data['gym'] = self.gym.name
        return data

    def get_mailmerge_row(self):
        """
        Returns a row for the mailmerge CSV export
        """
        return [
            self.pk, self.first_name, self.last_name, self.date_of_birth,
            self.street, self.zip_code, self.city, self.tel_number, self.email,
            self.nationality.name, self.height, self.weight,
            self.category, self.gym.name, self.gym.state, self.creation_date,
            self.creation_date.year, self.championship, self.championship_date
        ]


class SubmissionGym(AbstractSubmission):
    """
    Model for a gym submission
    """

    MAIL_KEY_NEW = 'gym_new'
    class Meta:
        """
        Order first by state name, then by gym name
        """
        ordering = ["creation_date", "state"]
        constraints = [api_reference_constraint("submissiongym")]

    FEE = 30

    # Personal information
    state = models.ForeignKey(State, verbose_name=_(u'Landesverband'), on_delete=models.CASCADE)
    name = models.CharField(
        verbose_name=_('Name'), max_length=30, help_text=_('Name des Studios oder Verein')
    )
    owner = models.CharField(
        verbose_name='Inhaber', max_length=30,
    )
    founded = models.DateField(_(u'Gegründet am'))
    street = models.CharField(_(u'Straße'), max_length=30)
    zip_code = models.IntegerField(_(u'PLZ'))
    city = models.CharField(_(u'Ort'), max_length=30)
    tel_number = models.CharField(_(u'Tel. Nr.'), max_length=20)
    email = models.EmailField(_(u'Email'), max_length=120)

    # Other fields
    gym = models.OneToOneField(
        Gym, verbose_name='Studio', editable=False, blank=True, null=True, on_delete=models.CASCADE,
    )

    def __str__(self):
        """
        Return a more human-readable representation
        """
        return u"Studiolizenz {0}".format(self.get_name)

    def get_absolute_url(self):
        return reverse('submission-studio-view', kwargs={'pk': self.pk})

    @property
    def get_name(self):
        """
        Returns the name of the participant
        """
        return self.name

    def get_bank_account(self):
        """
        Returns the correct bank account for this submission
        """
        return self.state.bank_account.pk

    @staticmethod
    def get_license_type():
        """
        Returns the name of the license, this is used e.g. in the email subject
        """
        return 'Studiolizenz'

    def get_email_template(self):
        """
        Returns the template used for the notification email
        """
        return 'submission/gym/email_new_submission.html'

    def get_email_list(self):
        """
        Collects and returns a list with the recipients of notification emails
        """
        email_list = []
        for email in ManagerEmail.objects.all():
            email_list.append(email.email)

        if self.state.email:
            email_list.append(self.state.email)

        email_list.append(self.email)
        return email_list


class SubmissionJudge(AbstractSubmission):
    """
    Model for a judge submission
    """

    MAIL_KEY_NEW = 'judge_new'
    class Meta:
        """
        Order first by state name, then by gym name
        """
        ordering = ["creation_date", "state"]
        constraints = [api_reference_constraint("submissionjudge")]

    MAILMERGE_HEADER = [
        'ID', 'Vorname', 'Nachname', 'Straße', 'PLZ', 'Stadt', 'Telefon', 'Email', 'Bundesverband',
        'Datum', 'Jahr'
    ]

    FEE = 20

    last_name = models.CharField('Familienname', max_length=30)
    first_name = models.CharField('Vorname', max_length=30)
    street = models.CharField(u'Straße', max_length=30)
    zip_code = models.IntegerField(u'PLZ')
    city = models.CharField(u'Ort', max_length=30)
    state = models.ForeignKey(State, verbose_name=u'Landesverband', on_delete=models.CASCADE)
    tel_number = models.CharField(u'Tel. Nr.', max_length=20)
    email = models.EmailField(u'Email', max_length=120, null=True, blank=True)

    def __str__(self):
        """
        Return a more human-readable representation
        """
        return u"Kampfrichterlizenz {0}".format(self.get_name)

    def get_absolute_url(self):
        return reverse('submission-judge-view', kwargs={'pk': self.pk})

    @property
    def get_name(self):
        """
        Returns the name of the participant
        """
        return u"{0}, {1}".format(self.last_name, self.first_name)

    def get_bank_account(self):
        """
        Returns the correct bank account for this submission: the judge
        account of the state, otherwise the federal account (until 2026-12
        hard-coded: NRW 2, see migration submission 0020).
        """
        return self.state.judge_bank_account_id or FEDERAL_BANK_ACCOUNT_ID

    @staticmethod
    def get_license_type():
        """
        Returns the name of the license, this is used e.g. in the email subject
        """
        return 'Kampfrichterlizenz'

    def get_email_template(self):
        """
        Returns the template used for the notification email
        """
        return 'submission/judge/email_new_submission.html'

    def get_email_list(self):
        """
        Collects and returns a list with the recipients of notification emails
        """
        email_list = []
        for email in ManagerEmail.objects.all():
            email_list.append(email.email)

        if self.state.email:
            email_list.append(self.state.email)

        # E-mail is optional for judges; a None recipient would make the whole
        # mail dispatch (and with it the application) fail.
        if self.email:
            email_list.append(self.email)
        email_list.append('kampfrichter@dbfv.de')

        # Hamburg
        if self.state.pk == 6:
            email_list.append('clausmaibaum@web.de')

        return email_list

    def get_mailmerge_row(self):
        """
        Returns a row for the mailmerge CSV export
        """
        return [
            self.pk, self.first_name, self.last_name, self.street, self.zip_code, self.city,
            self.tel_number, self.email, self.state.name, self.creation_date,
            self.creation_date.year
        ]

    def send_pdf_email(self):
        """
        Sends the confirmation PDF to the user
        """
        email_subject = f'Kampfrichterlizenz {self.creation_date.year}'
        email_text = f"""Sehr geeehrte Dame, sehr geehrter Herr {self.last_name},

mit dieser E-Mail erhalten Sie ihre beantragte Kampfrichterlizenz des DBFV e. V. für
das Kalenderjahr {self.creation_date.year}.

Wir wünschen Ihnen eine gute Vorbereitung und viel Spaß und Erfolg bei der
Teilnahme an unseren Meisterschaften.

Ihr DBFV e. V.
        """
        email_subject, email_text = compose(
            'judge_pdf', lambda: mail_values.license_pdf(self), classic=(email_subject, email_text))
        recipient = self.pdf_recipient()
        if not recipient:
            logger.warning(f'No recipient for PDF of judge submission {self.id}, skipping')
            return False
        logger.info(f'Sending PDF for judge submission {self.id} - ({recipient})')
        msg = EmailMultiAlternatives(
            email_subject,
            email_text,
            settings.DEFAULT_FROM_EMAIL,
            [recipient],
        )
        msg.mixed_subtype = 'related'

        # Build the PDF and attach it to the email
        response = HttpResponse(content_type='application/pdf')
        build_judge_pdf(HttpRequest(), self, response)
        msg_part = MIMEApplication(response.content)
        msg_part['Content-Disposition'] = f'attachment; filename="Kampfrichterlizenz-{self.id}.pdf"'
        msg.attach(msg_part)

        # Send the email
        return msg.send() == 1

    def save(self, *args, **kwargs):
        """
        For existing submissions, if we change the status to approved, email the user
        """
        kwargs['update_fields'] = self._send_approval_pdf(kwargs.get('update_fields'))

        super().save(*args, **kwargs)


USER_TYPE_UNKNOWN = -1
USER_TYPE_BUNDESVERBAND = 2
USER_TYPE_USER = 3
USER_TYPES = (
    (USER_TYPE_BUNDESVERBAND, u'Bundesverband'),
    (USER_TYPE_USER, u'User'),
    (USER_TYPE_UNKNOWN, u'Unbekannt'),
)


class UserProfile(models.Model):
    """
    Model for a user's profile
    """
    user = models.OneToOneField(User, on_delete=models.CASCADE)

    email_verified = models.BooleanField(default=False)
    """Flag indicating whether the user's email has been verified"""

    # User type
    type = models.IntegerField(choices=USER_TYPES, default=USER_TYPE_USER)

    # Personal information
    state = models.ForeignKey(State, blank=True, null=True, on_delete=models.CASCADE)

    terms_and_conditions = models.BooleanField(
        'Hiermit erkläre ich mich mit den Regeln des DBFV e.V.', blank=False, default=False
    )

    def __str__(self):
        """
        Return a more human-readable representation
        """
        return 'Profile for %s' % self.user.username


def disable_for_loaddata(signal_handler):
    """
    Decorator to prevent clashes when loading data with loaddata and
    post_connect signals. See also:
    http://stackoverflow.com/questions/3499791/how-do-i-prevent-fixtures-from-conflicting
    """

    @wraps(signal_handler)
    def wrapper(*args, **kwargs):
        if kwargs['raw']:
            # print "Skipping signal for {0} {1}".format(args, kwargs)
            return
        signal_handler(*args, **kwargs)

    return wrapper


# Every new user gets a profile
@disable_for_loaddata
def create_user_profile(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.get_or_create(user=instance)


post_save.connect(create_user_profile, sender=User)


def user_profile(user):
    """
    Return the profile of user or None if the user is not authenticated.
    """
    if not user.is_authenticated:
        return None

    # for authenticated users, look into the profile.
    return user.userprofile


def user_type(user):
    """
    Return the type of user or None if the user is not authenticated.
    """
    profile = user_profile(user)
    if profile is None:
        return None

    return profile.type


DELETE_PROTECTED_MESSAGE = (
    'Bezahlte API-Anträge können nicht gelöscht werden, weil Zahlung und Abrechnung '
    'erhalten bleiben müssen. Bitte stattdessen ablehnen.')


def _protect_paid_api_submissions(sender, instance, **kwargs):
    """Safety net for every delete path (also cascades, e.g. deleting a gym)."""
    if instance.is_delete_protected():
        raise models.ProtectedError(DELETE_PROTECTED_MESSAGE, [instance])


for _model in (SubmissionStarter, SubmissionInternational, SubmissionGym, SubmissionJudge):
    models.signals.pre_delete.connect(_protect_paid_api_submissions, sender=_model,
                                      dispatch_uid=f'protect-paid-api-{_model.__name__}')
