"""Auto-approval of paid API applications and settlement of fees with the DBFV."""
# Standard Library
import datetime

# Django
from django.contrib.auth.models import User
from django.core import mail
from django.urls import reverse
from django.utils import timezone

# Third Party
from rest_framework.test import APITestCase

# dbfv
from api.models import ScopedAPIKey
from api.settlements import (
    confirm_received,
    reset_received,
)
from api.tests import SubmissionIntakeApiTest
from submission.models import (
    SubmissionGym,
    SubmissionStarter,
)


_Base = SubmissionIntakeApiTest


class AutoApproveAndSettlementTest(APITestCase):
    setUp = _Base.setUp
    _auth = _Base._auth
    _starter_payload = _Base._starter_payload
    _gym_payload = _Base._gym_payload

    def make_key(self, **flags):
        defaults = dict(write_allowed=False, allow_submit_starter=True, allow_submit_gym=True,
                        allow_register_payments=True)
        defaults.update(flags)
        api_key, key = ScopedAPIKey.objects.create_key(name='NRW', **defaults)
        api_key.allowed_states.add(self.nrw)
        self._auth(key)
        return api_key

    def post_starter(self, ref, paid=True):
        payload = self._starter_payload()
        payload['external_reference'] = ref
        if not paid:
            payload['payment'] = {'status': 'pending', 'method': 'dfvnrw'}
        return self.client.post(reverse('submission-starter-create'), payload, format='json')

    # --- Sofort-Bewilligung -------------------------------------------------
    def test_default_paid_submission_waits_for_dbfv(self):
        self.make_key()
        response = self.post_starter('A-1')
        self.assertEqual(response.status_code, 201)
        submission = SubmissionStarter.objects.get()
        self.assertEqual(submission.submission_status, SubmissionStarter.SUBMISSION_STATUS_EINGEGANGEN)
        self.assertFalse(submission.pdf_sent)

    def test_switch_on_paid_submission_is_valid_at_once_with_pdf(self):
        self.make_key(auto_approve_paid=True, allow_lookup_licenses=True)
        response = self.post_starter('A-1')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['status'], 'Bewilligt')
        submission = SubmissionStarter.objects.get()
        self.assertEqual(submission.submission_status, SubmissionStarter.SUBMISSION_STATUS_BEWILLIGT)
        self.assertTrue(submission.pdf_sent)
        pdf_mails = [m for m in mail.outbox if m.attachments]
        self.assertEqual([m.to for m in pdf_mails], [['max@example.test']])

        lookup = self.client.post(reverse('licenses-lookup'), {
            'first_name': 'Max', 'last_name': 'Mustermann', 'date_of_birth': '1990-05-01',
        }, format='json')
        self.assertTrue(lookup.data['valid'])

    def test_switch_on_unpaid_submission_still_waits(self):
        self.make_key(auto_approve_paid=True)
        self.post_starter('A-1', paid=False)
        self.assertEqual(SubmissionStarter.objects.get().submission_status,
                         SubmissionStarter.SUBMISSION_STATUS_EINGEGANGEN)

    def test_switch_on_paid_studio_is_activated(self):
        self.make_key(auto_approve_paid=True)
        payload = self._gym_payload()
        payload['payment'] = {'status': 'paid', 'method': 'dfvnrw', 'reference': 'G-1',
                              'amount_cents': SubmissionGym.FEE * 100}
        response = self.client.post(reverse('submission-gym-create'), payload, format='json')
        self.assertEqual(response.status_code, 201)
        submission = SubmissionGym.objects.get()
        self.assertEqual(submission.submission_status, SubmissionGym.SUBMISSION_STATUS_BEWILLIGT)
        self.assertTrue(submission.gym.is_active)

    def test_pdf_mail_failure_keeps_auto_approved_submission(self):
        # Standard Library
        from unittest.mock import patch
        self.make_key(auto_approve_paid=True)
        with patch.object(SubmissionStarter, 'send_pdf_email', side_effect=OSError('smtp')):
            response = self.post_starter('A-1')
        self.assertEqual(response.status_code, 201)
        submission = SubmissionStarter.objects.get()
        self.assertEqual(submission.submission_status, SubmissionStarter.SUBMISSION_STATUS_BEWILLIGT)
        self.assertFalse(submission.pdf_sent)

    # --- Abrechnung NRW -> DBFV ---------------------------------------------
    def settle(self, refs, reference='NRW-SAMMEL-01', day='2026-12-01'):
        return self.client.post(reverse('settlements'), {
            'license_type': 'starter', 'external_references': refs,
            'transferred_at': day, 'reference': reference,
        }, format='json')

    def test_reported_transfer_is_mailed_to_the_dbfv_once(self):
        # dbfv
        from submission.models import ManagerEmail
        ManagerEmail.objects.create(email='geschaeftsstelle@dbfv.test')
        self.make_key()
        for ref in ('A-1', 'A-2'):
            self.post_starter(ref)
        mail.outbox.clear()
        self.assertEqual(self.settle(['A-1', 'A-2']).status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertIn('geschaeftsstelle@dbfv.test', message.to)
        self.assertIn('Überweisung an den DBFV für 2 Anträge (Starterlizenzen)', message.subject)
        self.assertIn('NRW-SAMMEL-01', message.body)
        self.assertIn('180,00 €', message.body)
        self.assertIn('/abrechnung/?typ=starter&status=transferred', message.body)
        mail.outbox.clear()
        self.settle(['A-1', 'A-2'])  # same report again: nothing new, no mail
        self.assertEqual(len(mail.outbox), 0)

    def test_collective_transfer_is_recorded_and_idempotent(self):
        self.make_key()
        for ref in ('A-1', 'A-2'):
            self.post_starter(ref)
        response = self.settle(['A-1', 'A-2'])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 2)
        self.assertEqual(response.data['total_cents'], 2 * SubmissionStarter.FEE * 100)
        for submission in SubmissionStarter.objects.all():
            self.assertEqual(submission.settlement_status, 'transferred')
            self.assertEqual(submission.settlement_reference, 'NRW-SAMMEL-01')
            self.assertEqual(submission.settlement_transferred_at, datetime.date(2026, 12, 1))
        self.assertEqual(self.settle(['A-1', 'A-2']).status_code, 200)
        self.assertEqual(self.settle(['A-1'], reference='ANDERS').status_code, 409)

    def test_unknown_unpaid_and_foreign_submissions_are_rejected(self):
        own = self.make_key()
        self.post_starter('PAID')
        self.post_starter('OPEN', paid=False)
        self.assertEqual(self.settle(['NOPE']).status_code, 400)
        self.assertEqual(self.settle(['OPEN']).status_code, 400)
        self.assertEqual(self.settle(['PAID'], day='2999-01-01').status_code, 400)
        # Another key must not settle (or even see) NRW's applications.
        self.make_key()
        self.assertEqual(self.settle(['PAID']).status_code, 400)
        self.assertEqual(SubmissionStarter.objects.get(external_reference='PAID').settlement_status,
                         'none')
        self.assertTrue(own.pk)

    def test_key_no_longer_scoped_to_the_state_cannot_settle_or_list(self):
        api_key = self.make_key()
        self.post_starter('A-1')
        api_key.allowed_states.clear()
        api_key.allowed_states.add(self.hessen)
        self.assertEqual(self.settle(['A-1']).status_code, 403)
        self.assertEqual(SubmissionStarter.objects.get().settlement_status, 'none')
        response = self.client.get(reverse('settlements'), {'license_type': 'starter'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 0)

    def test_key_without_payment_right_cannot_settle(self):
        self.make_key(allow_register_payments=False)
        self.assertEqual(self.settle(['X']).status_code, 403)
        response = self.client.get(reverse('settlements'), {'license_type': 'starter'})
        self.assertEqual(response.status_code, 403)

    def test_dbfv_confirms_receipt_in_admin_and_association_sees_it(self):
        self.make_key()
        self.post_starter('A-1')
        self.settle(['A-1'])
        admin_user = User.objects.create_superuser('root', 'r@x.test', 'pw')
        web = self.client_class()
        web.force_login(admin_user)
        changelist = reverse('admin:api_settlementstarter_changelist')
        page = web.get(changelist)
        self.assertContains(page, 'NRW-SAMMEL-01')
        submission = SubmissionStarter.objects.get()
        web.post(changelist, {'action': 'confirm_received', '_selected_action': [submission.pk]})
        submission.refresh_from_db()
        self.assertEqual(submission.settlement_status, 'received')
        self.assertIsNotNone(submission.settlement_received_at)

        response = self.client.get(reverse('settlements'),
                                   {'license_type': 'starter', 'settlement_status': 'received'})
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['submissions'][0]['external_reference'], 'A-1')
        # The identical report again is harmless (API.md), a different one is not.
        self.assertEqual(self.settle(['A-1']).status_code, 200)
        self.assertEqual(self.settle(['A-1'], reference='ANDERS').status_code, 409)
        submission.refresh_from_db()
        self.assertEqual(submission.settlement_status, 'received')

        # A single application cannot be edited through the settlement admin
        # (that would bypass the application's rights and status mails).
        change = reverse('admin:api_settlementstarter_change', args=[submission.pk])
        web.post(change, {'submission_status': submission.SUBMISSION_STATUS_ABGELEHNT})
        submission.refresh_from_db()
        self.assertEqual(submission.settlement_status, 'received')
        self.assertNotEqual(submission.submission_status, submission.SUBMISSION_STATUS_ABGELEHNT)

    def test_dbfv_confirms_before_the_report_and_the_report_adds_the_reference(self):
        self.make_key()
        self.post_starter('A-1')
        submission = SubmissionStarter.objects.get()
        confirm_received(SubmissionStarter.objects.filter(pk=submission.pk))
        response = self.settle(['A-1'])
        self.assertEqual(response.status_code, 200)
        submission.refresh_from_db()
        self.assertEqual(submission.settlement_status, 'received')
        self.assertEqual(submission.settlement_reference, 'NRW-SAMMEL-01')
        self.assertEqual(self.settle(['A-1']).status_code, 200)
        self.assertEqual(self.settle(['A-1'], reference='ANDERS').status_code, 409)

    def test_confirming_twice_changes_and_mails_once(self):
        self.make_key()
        self.post_starter('A-1')
        self.settle(['A-1'])
        queryset = SubmissionStarter.objects.all()
        self.assertEqual(confirm_received(queryset), 1)
        self.assertEqual(confirm_received(queryset), 0)

    def test_resetting_twice_changes_and_mails_once(self):
        self.make_key(notification_email='shop@nrw.test')
        self.post_starter('A-1')
        self.settle(['A-1'])
        queryset = SubmissionStarter.objects.all()
        confirm_received(queryset)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(reset_received(queryset), 1)
            self.assertEqual(reset_received(queryset), 0)
        self.assertEqual(len([m for m in mail.outbox if 'shop@nrw.test' in m.to]), 1)
        self.assertEqual(SubmissionStarter.objects.get().settlement_status, 'transferred')


class BundesverbandSettlementAccessTest(APITestCase):
    fixtures = ['groups']
    setUp = _Base.setUp
    _auth = _Base._auth
    _starter_payload = _Base._starter_payload
    make_key = AutoApproveAndSettlementTest.make_key
    post_starter = AutoApproveAndSettlementTest.post_starter
    settle = AutoApproveAndSettlementTest.settle

    def _paid_settled_submission(self):
        self.make_key()
        self.post_starter('A-1')
        self.settle(['A-1'])
        self.client.credentials()
        return SubmissionStarter.objects.get()

    def test_bundesverband_confirms_receipt_without_admin_access(self):
        # Django
        from django.contrib.auth.models import Group
        sub = self._paid_settled_submission()
        bv = User.objects.create_user('bv', 'bv@x.test', 'pw')  # no is_staff
        bv.groups.add(Group.objects.get(name='Bundesverband'))
        self.client.force_login(bv)
        for design in ('classic', 'v2'):
            with self.subTest(design=design), self.settings(DBFV_UI_DESIGN=design):
                self.assertContains(self.client.get('/'), reverse('settlement-overview'))
                page = self.client.get(reverse('settlement-overview'))
                self.assertContains(page, sub.external_reference)
                self.assertContains(page, 'NRW-SAMMEL-01')
        self.client.post(reverse('settlement-overview') + '?typ=starter&status=transferred',
                         {'ids': [sub.pk], 'action': 'confirm'})
        sub.refresh_from_db()
        self.assertEqual(sub.settlement_status, sub.SETTLEMENT_RECEIVED)
        self.assertEqual(sub.settlement_received_at, timezone.localdate())
        self.client.post(reverse('settlement-overview') + '?typ=starter&status=received',
                         {'ids': [sub.pk], 'action': 'reset'})
        sub.refresh_from_db()
        self.assertEqual(sub.settlement_status, sub.SETTLEMENT_TRANSFERRED)
        bv.refresh_from_db()
        self.assertFalse(bv.is_staff)

    def test_other_users_get_no_access(self):
        response = self.client.get(reverse('settlement-overview'))
        self.assertEqual(response.status_code, 302)  # anonymous: to the login page
        user = User.objects.create_user('athlet', 'a@x.test', 'pw')
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse('settlement-overview')).status_code, 403)
        self.assertNotContains(self.client.get('/'), 'Abrechnung Landesverbände')
