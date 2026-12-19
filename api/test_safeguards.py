"""Safeguards across the API, the admin and the mail templates: exact
references, out-of-range dates, key flags, delete protection of paid API
applications, key change and texts that stay as before Django 5.2."""
# Standard Library
from unittest.mock import patch

# Django
from django.contrib.auth.models import (
    Group,
    User,
)
from django.core import mail
from django.core.management import call_command
from django.test import (
    TestCase,
    override_settings,
)
from django.urls import reverse

# Third Party
from rest_framework.test import (
    APITestCase,
    APITransactionTestCase,
)

# dbfv
from api import test_settlements
from api.models import ScopedAPIKey
from api.submissions import StarterSubmissionCreateView
from mails.forms import MailTemplateForm
from mails.registry import MAILS
from submission.models import (
    ManagerEmail,
    State,
    SubmissionGym,
    SubmissionStarter,
)


_Settle = test_settlements.AutoApproveAndSettlementTest
_Base = test_settlements._Base


class _Api(APITestCase):
    setUp = _Base.setUp
    _auth = _Base._auth
    _starter_payload = _Base._starter_payload
    _gym_payload = _Base._gym_payload
    make_key = _Settle.make_key
    post_starter = _Settle.post_starter

    def pay(self, ref, license_type='starter', amount=None, **payment):
        fee = {'starter': SubmissionStarter.FEE, 'gym': SubmissionGym.FEE}[license_type]
        return self.client.post(reverse('submission-payment'), {
            'license_type': license_type, 'external_reference': ref,
            'payment': {'status': 'paid', 'reference': 'RE-1',
                        'amount_cents': amount or fee * 100, **payment},
        }, format='json')


class ReferenceIsExactTest(_Api):
    """MySQL/MariaDB compare case-insensitively; a reference that differs only
    in case must never be answered with another application."""

    def test_case_variant_never_returns_the_other_application(self):
        self.make_key()
        first = self.post_starter('NRW-a1')
        second = self.post_starter('nrw-A1')
        # SQLite: two applications (201). MariaDB: 409. Never "reused" (200).
        self.assertIn(second.status_code, (201, 409))
        if second.status_code == 201:
            self.assertNotEqual(second.data['id'], first.data['id'])

    def test_reused_response_refuses_a_case_variant(self):
        self.make_key()
        self.post_starter('NRW-a1')
        existing = SubmissionStarter.objects.get()
        with patch.object(StarterSubmissionCreateView, '_existing', return_value=existing):
            response = self.post_starter('nrw-A1')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(SubmissionStarter.objects.count(), 1)

    def test_payment_and_status_compare_exactly(self):
        self.make_key()
        self.post_starter('NRW-a1', paid=False)
        self.assertEqual(self.pay('nrw-A1').status_code, 404)
        response = self.client.get(reverse('submission-status'),
                                   {'license_type': 'starter', 'external_reference': 'nrw-A1'})
        self.assertEqual(response.data, [])


class ControlCharactersInNamesTest(_Api):
    def test_control_character_in_name_is_a_client_error(self):
        self.make_key()
        for char in ('\x0b', '\x0c', '\x1c', '\u2028'):
            with self.subTest(char=repr(char)):
                payload = self._starter_payload()
                payload['external_reference'] = 'A-1'
                payload['last_name'] = f'Muster{char}X'
                response = self.client.post(reverse('submission-starter-create'), payload,
                                            format='json')
                self.assertEqual(response.status_code, 400)
                self.assertIn('last_name', response.data)
        self.assertEqual(SubmissionStarter.objects.count(), 0)


class StudioPaymentTest(_Api):
    def test_studio_payment_mails_the_dbfv_without_pdf_promise(self):
        ManagerEmail.objects.create(email='gs@dbfv.test')
        self.make_key(auto_approve_paid=True)
        payload = self._gym_payload()
        payload['payment'] = {'status': 'pending'}
        self.assertEqual(self.client.post(reverse('submission-gym-create'), payload,
                                          format='json').status_code, 201)
        ref = SubmissionGym.objects.get().external_reference
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.pay(ref, license_type='gym').status_code, 200)
        dbfv = [m for m in mail.outbox if 'gs@dbfv.test' in m.to]
        self.assertEqual(len(dbfv), 1)
        self.assertIn('automatisch bewilligt', dbfv[0].body)
        self.assertNotIn('PDF', dbfv[0].body)  # studio licences have no PDF

    def test_studio_application_has_a_working_url(self):
        self.make_key()
        self.client.post(reverse('submission-gym-create'), self._gym_payload(), format='json')
        url = SubmissionGym.objects.get().get_absolute_url()
        self.assertTrue(url.startswith('/'))


class OutOfRangeDatesTest(_Api):
    def test_year_one_is_a_client_error(self):
        self.make_key()
        self.post_starter('A-1', paid=False)
        response = self.pay('A-1', received_at='0001-01-01T00:00:00')
        self.assertEqual(response.status_code, 400)

    def test_transfer_date_before_2020_is_refused(self):
        self.make_key()
        self.post_starter('A-1')
        response = self.client.post(reverse('settlements'), {
            'license_type': 'starter', 'external_references': ['A-1'],
            'transferred_at': '0001-01-01', 'reference': 'X'}, format='json')
        self.assertEqual(response.status_code, 400)


class ApiRootLinksTest(_Api):
    def test_web_and_api_names_do_not_clash(self):
        self.assertEqual(reverse('gym-list'), '/studio/liste/alle/')
        self.assertEqual(reverse('api-gym-list'), '/api/v1/gym/')
        self.assertEqual(reverse('api-state-list'), '/api/v1/state/')


class KeyFlagsOnlyForSuperusersTest(TestCase):
    fixtures = ['groups']

    def setUp(self):
        self.nrw = State.objects.create(name='NRW', short_name='NW', bank_account=_bank())
        self.bv = User.objects.create_user('bv', 'bv@dbfv.test', 'pw')
        self.bv.groups.add(Group.objects.get(name='Bundesverband'))
        self.client.force_login(self.bv)

    def test_bundesverband_cannot_issue_a_federal_write_key(self):
        response = self.client.post(reverse('admin:api_scopedapikey_add'), {
            'name': 'Versuch', 'contact_name': 'X', 'contact_email': 'x@nrw.test',
            'allowed_states': [self.nrw.pk], 'allowed_ips': '',
            'federal_access': 'on', 'write_allowed': 'on', 'sensitive_access': 'on',
            'allow_export_licenses': 'on',
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        key = ScopedAPIKey.objects.get()
        self.assertFalse(key.federal_access)
        self.assertFalse(key.write_allowed)
        # As with a key request: the export right brings sensitive_access.
        self.assertTrue(key.sensitive_access)
        self.assertEqual(len(mail.outbox), 1)  # mailed once, after saving

    def _change_key(self, key, **over):
        data = {'name': key.name, 'contact_name': 'X', 'contact_email': 'x@nrw.test',
                'notification_email': 'neu@nrw.test', 'allowed_states': [self.nrw.pk],
                'allowed_ips': ''}
        data.update(over)
        self.client.post(reverse('admin:api_scopedapikey_change', args=[key.pk]), data)
        key.refresh_from_db()
        return key

    def test_other_edits_keep_sensitive_access_set_by_a_superuser(self):
        key, _ = ScopedAPIKey.objects.create_key(
            name='Lesen', sensitive_access=True, allow_lookup_licenses=True)
        key.allowed_states.add(self.nrw)
        key = self._change_key(key, allow_lookup_licenses='on')
        self.assertEqual(key.notification_email, 'neu@nrw.test')
        self.assertTrue(key.sensitive_access)
        # Changing the personal-data rights still lets it follow them, also downwards.
        key = self._change_key(key, allow_lookup_licenses='on', allow_read_submissions='on')
        self.assertTrue(key.sensitive_access)
        key = self._change_key(key, allow_lookup_licenses='on')
        self.assertFalse(key.allow_read_submissions)
        self.assertFalse(key.sensitive_access)

    def test_superuser_still_can(self):
        root = User.objects.create_superuser('root', 'root@dbfv.test', 'pw')
        self.client.force_login(root)
        self.client.post(reverse('admin:api_scopedapikey_add'), {
            'name': 'Bund', 'contact_name': '', 'contact_email': '', 'allowed_ips': '',
            'federal_access': 'on', 'write_allowed': 'on', 'sensitive_access': 'on',
        })
        key = ScopedAPIKey.objects.get()
        self.assertTrue(key.federal_access and key.write_allowed and key.sensitive_access)


class SecretPlaceholdersTest(TestCase):
    def form(self, key, body, subject='Betreff'):
        return MailTemplateForm(MAILS[key], data={'subject': subject, 'body': body})

    def test_link_and_key_cannot_be_built_into_another_address(self):
        for key, token in (('password_reset', '{link}'), ('api_key_issued', '{api_key}')):
            with self.subTest(key=key):
                for body in (f'https://example.org/?u={token}', f'{token}x',
                             f'Klick {token} jetzt', f'{token} {token}',
                             f'example.org/{token}'):
                    self.assertFalse(self.form(key, body).is_valid(), body)
                self.assertFalse(self.form(key, f'Hallo\n{token}\n', subject=token).is_valid())

    def test_standard_texts_and_labels_are_fine(self):
        for key in ('password_reset', 'api_key_issued'):
            item = MAILS[key]
            self.assertTrue(self.form(key, item.body, item.subject).is_valid(), key)
        self.assertTrue(self.form('api_key_issued', 'Ihr Key:\nAPI-Key:  {api_key}\n').is_valid())


@override_settings(DBFV_UI_DESIGN='classic')
class TextsAsBeforeDjango52Test(TestCase):
    def test_password_mail_and_email_error_are_german_as_before(self):
        user = User.objects.create_user('neu1', 'neu1@example.test', 'pw')
        self.client.post(reverse('password_reset'), {'email': user.email})
        self.assertIn('Der Benutzername, falls vergessen: neu1', mail.outbox[0].body)
        self.assertNotIn('forgotten', mail.outbox[0].body)
        # Django
        from django import forms
        field = forms.EmailField()
        with self.assertRaisesMessage(forms.ValidationError,
                                      'Bitte gültige E-Mail-Adresse eingeben.'):
            field.clean('kein-mail')


class FreshInstallKeepsNrwAccountTest(TestCase):
    def test_fixture_gives_nrw_its_accounts(self):
        call_command('loaddata', 'bank_accounts', 'federal_states', verbosity=0)
        nrw = State.objects.get(pk=10)
        self.assertEqual(nrw.starter_bank_account_id, 2)
        self.assertEqual(nrw.judge_bank_account_id, 2)


class ResendRecordsTheApiPdfTest(_Api):
    def test_manual_resend_of_an_api_pdf_prevents_a_second_one(self):
        self.make_key()
        self.post_starter('A-1')
        SubmissionStarter.objects.update(
            submission_status=SubmissionStarter.SUBMISSION_STATUS_BEWILLIGT, pdf_sent=False)
        submission = SubmissionStarter.objects.get()
        root = User.objects.create_superuser('root', 'root@dbfv.test', 'pw')
        web = self.client_class()
        web.force_login(root)
        web.post(reverse('submission-resend-pdf', kwargs={'pk': submission.pk}))
        submission.refresh_from_db()
        self.assertTrue(submission.pdf_sent)
        mail.outbox.clear()
        submission.save()
        self.assertEqual([m for m in mail.outbox if m.attachments], [])


def _bank():
    # dbfv
    from api.tests import make_bank
    return make_bank(owner_name='DBFV', iban='DE00', bic='X', bank_name='B')


class PaidApiApplicationsStayTest(_Api):
    """Payment and settlement must survive: paid API applications are not
    deleted (reject instead); web applications delete as before."""

    def test_web_delete_of_a_paid_api_application_is_refused(self):
        self.make_key()
        self.post_starter('A-1')
        submission = SubmissionStarter.objects.get()
        root = User.objects.create_superuser('root', 'root@dbfv.test', 'pw')
        web = self.client_class()
        web.force_login(root)
        url = reverse('submission-delete', kwargs={'pk': submission.pk})
        response = web.post(url, follow=True)
        self.assertContains(response, 'können nicht gelöscht werden')
        self.assertTrue(SubmissionStarter.objects.filter(pk=submission.pk).exists())
        # The same reference again stays the same application.
        self.assertEqual(self.post_starter('A-1').status_code, 200)
        self.assertEqual(SubmissionStarter.objects.count(), 1)

    def test_cascade_and_api_delete_are_refused_too(self):
        # Django
        from django.db.models import ProtectedError
        self.make_key()
        self.post_starter('A-1')
        submission = SubmissionStarter.objects.get()
        # Django
        from django.db import transaction
        with self.assertRaises(ProtectedError), transaction.atomic():
            submission.gym.delete()
        self.assertTrue(SubmissionStarter.objects.filter(pk=submission.pk).exists())
        _, federal = ScopedAPIKey.objects.create_key(
            name='bund', federal_access=True, sensitive_access=True, write_allowed=True,
            allow_read_submissions=True)
        self._auth(federal)
        response = self.client.delete(f'/api/v1/submissionstarter/{submission.pk}/')
        self.assertEqual(response.status_code, 405)  # applications are read-only in the API
        self.assertTrue(SubmissionStarter.objects.filter(pk=submission.pk).exists())

    def test_unpaid_api_and_web_applications_delete_as_before(self):
        self.make_key()
        self.post_starter('A-1', paid=False)
        SubmissionStarter.objects.get().delete()
        self.assertFalse(SubmissionStarter.objects.exists())


class KeyChangeTest(_Api):
    """A new key takes over the applications of the revoked old one."""

    def test_transfer_keeps_payment_and_settlement_working(self):
        # dbfv
        from api.provisioning import (
            TransferError,
            transfer_submissions,
        )
        old = self.make_key()
        self.post_starter('A-1', paid=False)
        old.revoked = True
        old.save()
        new = self.make_key()  # authenticates as the new key
        self.assertEqual(self.pay('A-1').status_code, 404)  # before the transfer
        self.assertEqual(transfer_submissions(old, new), 1)
        self.assertEqual(self.pay('A-1').status_code, 200)
        # The same reference under the new key is the same application.
        self.assertEqual(self.post_starter('A-1').status_code, 200)
        self.assertEqual(SubmissionStarter.objects.count(), 1)
        with self.assertRaises(TransferError):
            transfer_submissions(new, old)  # only from revoked to active

    def test_transfer_refuses_other_states_and_clashes(self):
        # dbfv
        from api.provisioning import (
            TransferError,
            transfer_submissions,
        )
        old = self.make_key()
        self.post_starter('A-1')
        old.revoked = True
        old.save()
        other_state = ScopedAPIKey.objects.create_key(name='Hessen')[0]
        other_state.allowed_states.add(self.hessen)
        with self.assertRaises(TransferError):
            transfer_submissions(old, other_state)
        new = self.make_key()
        self.post_starter('A-1')  # same reference already used by the new key
        with self.assertRaises(TransferError):
            transfer_submissions(old, new)
        self.assertEqual(SubmissionStarter.objects.filter(api_key_prefix=old.prefix).count(), 1)

    def test_admin_action_for_the_bundesverband(self):
        old = self.make_key()
        self.post_starter('A-1')
        old.revoked = True
        old.save()
        new = self.make_key()
        root = User.objects.create_superuser('root', 'root@dbfv.test', 'pw')
        web = self.client_class()
        web.force_login(root)
        response = web.post(reverse('admin:api_scopedapikey_changelist'), {
            'action': 'transfer_submissions', '_selected_action': [old.pk, new.pk]},
            follow=True)
        self.assertContains(response, '1 Anträge von Key')
        self.assertEqual(SubmissionStarter.objects.get().api_key_prefix, new.prefix)


class DeleteProtectionMessageTest(_Api):
    """Deleting something a paid API application belongs to shows a message
    instead of an error page; nothing is deleted."""

    def setUp(self):
        super().setUp()
        self.make_key()
        self.post_starter('A-1')
        self.submission = SubmissionStarter.objects.get()
        root = User.objects.create_superuser('root', 'root@dbfv.test', 'pw')
        self.web = self.client_class()
        self.web.force_login(root)

    def test_deleting_the_technical_user_in_the_admin(self):
        # (The web delete pages for gyms and states fail on master already.)
        url = reverse('admin:auth_user_delete', args=[self.submission.user_id])
        response = self.web.post(url, {'post': 'yes'}, HTTP_REFERER='/', follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'können nicht gelöscht werden')
        self.assertTrue(SubmissionStarter.objects.filter(pk=self.submission.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.submission.user_id).exists())

    def test_api_delete_of_the_gym_is_403(self):
        _, federal = ScopedAPIKey.objects.create_key(
            name='bund', federal_access=True, sensitive_access=True, write_allowed=True)
        self._auth(federal)
        response = self.client.delete(f'/api/v1/gym/{self.submission.gym_id}/')
        self.assertEqual(response.status_code, 403)
        # dbfv
        from submission.models import DELETE_PROTECTED_MESSAGE
        self.assertEqual(response.data['detail'], DELETE_PROTECTED_MESSAGE)
        self.assertTrue(SubmissionStarter.objects.filter(pk=self.submission.pk).exists())

    def test_hidden_line_breaks_do_not_bypass_the_link_rule(self):
        for sep in ('\x1d', '\x85', ' ', '\x0c'):
            form = MailTemplateForm(MAILS['password_reset'], data={
                'subject': 'S', 'body': f'https://example.org/?u={sep}{{link}}'})
            self.assertFalse(form.is_valid(), repr(sep))


class BulkDeleteHistoryTest(APITransactionTestCase):
    """Real transactions: a refused bulk delete in the admin leaves no false
    "deleted" entry in the admin history."""
    setUp = _Base.setUp
    _auth = _Base._auth
    _starter_payload = _Base._starter_payload
    make_key = _Settle.make_key
    post_starter = _Settle.post_starter

    def test_refused_bulk_delete_writes_no_history(self):
        # Django
        from django.contrib.admin.models import (
            DELETION,
            LogEntry,
        )
        self.make_key()
        self.post_starter('A-1')
        owner = SubmissionStarter.objects.get().user
        root = User.objects.create_superuser('root', 'root@dbfv.test', 'pw')
        web = self.client_class()
        web.force_login(root)
        response = web.post(reverse('admin:auth_user_changelist'), {
            'action': 'delete_selected', '_selected_action': [owner.pk], 'post': 'yes'},
            HTTP_REFERER='/', follow=True)
        self.assertContains(response, 'können nicht gelöscht werden')
        self.assertTrue(User.objects.filter(pk=owner.pk).exists())
        self.assertFalse(LogEntry.objects.filter(action_flag=DELETION,
                                                 object_id=str(owner.pk)).exists())
