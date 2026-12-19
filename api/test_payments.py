"""Later payment of an API application and the period filter/export of the
settlement page (invoice first, payment later; half-yearly DBFV invoice)."""
# Standard Library
import datetime

# Django
from django.contrib.auth.models import (
    Group,
    User,
)
from django.core import mail
from django.urls import reverse
from django.utils import timezone

# Third Party
from rest_framework.test import APITestCase

# dbfv
from api import test_settlements
from submission.models import (
    ManagerEmail,
    SubmissionStarter,
)


_Settle = test_settlements.AutoApproveAndSettlementTest
_Base = test_settlements._Base

FEE_CENTS = SubmissionStarter.FEE * 100


class LaterPaymentTest(APITestCase):
    setUp = _Base.setUp
    _auth = _Base._auth
    _starter_payload = _Base._starter_payload
    make_key = _Settle.make_key
    post_starter = _Settle.post_starter
    settle = _Settle.settle

    def pay(self, ref, reference='RE-2026-001', amount=FEE_CENTS, status='paid'):
        return self.client.post(reverse('submission-payment'), {
            'license_type': 'starter', 'external_reference': ref,
            'payment': {'status': status, 'method': 'rechnung', 'reference': reference,
                        'amount_cents': amount},
        }, format='json')

    def test_invoice_first_then_paid_then_settled(self):
        ManagerEmail.objects.create(email='geschaeftsstelle@dbfv.test')
        self.make_key()
        created = self.post_starter('A-1', paid=False)
        self.assertEqual(created.status_code, 201)
        self.assertTrue(created.data['id'])  # number for the invoice
        self.assertEqual(self.settle(['A-1']).status_code, 400)  # not paid yet

        mail.outbox.clear()
        response = self.pay('A-1')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data['unchanged'])
        submission = SubmissionStarter.objects.get()
        self.assertEqual(submission.payment_status, 'paid')
        self.assertEqual(submission.payment_reference, 'RE-2026-001')
        self.assertEqual(submission.submission_status, submission.SUBMISSION_STATUS_EINGEGANGEN)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('geschaeftsstelle@dbfv.test', mail.outbox[0].to)
        self.assertIn(f'Antrag Nr. {submission.pk} bezahlt', mail.outbox[0].subject)
        self.assertIn('kann jetzt bewilligt werden', mail.outbox[0].body)

        self.assertEqual(self.settle(['A-1']).status_code, 200)

    def test_switch_on_approves_with_pdf(self):
        self.make_key(auto_approve_paid=True)
        self.post_starter('A-1', paid=False)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.pay('A-1')
        self.assertEqual(response.data['status_display'], 'Bewilligt')
        submission = SubmissionStarter.objects.get()
        self.assertTrue(submission.pdf_sent)
        self.assertTrue([m for m in mail.outbox if m.attachments])

    def test_pdf_failure_keeps_the_payment_and_sends_no_status_mail(self):
        # Standard Library
        from unittest.mock import patch
        api_key = self.make_key(auto_approve_paid=True, notification_email='shop@nrw.test')
        self.post_starter('A-1', paid=False)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True), \
                patch.object(SubmissionStarter, 'send_pdf_email', side_effect=OSError('smtp')):
            response = self.pay('A-1')
        self.assertEqual(response.status_code, 200)
        submission = SubmissionStarter.objects.get()
        self.assertEqual(submission.payment_status, 'paid')
        self.assertEqual(submission.submission_status, submission.SUBMISSION_STATUS_BEWILLIGT)
        self.assertFalse(submission.pdf_sent)
        self.assertFalse([m for m in mail.outbox if api_key.notification_email in m.to])

    def test_retry_is_harmless_other_payment_conflicts(self):
        self.make_key()
        self.post_starter('A-1', paid=False)
        self.pay('A-1')
        mail.outbox.clear()
        again = self.pay('A-1')
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.data['unchanged'])
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self.pay('A-1', reference='ANDERS').status_code, 409)

    def test_wrong_amount_status_rejected_and_foreign_are_refused(self):
        self.make_key()
        self.post_starter('A-1', paid=False)
        self.assertEqual(self.pay('A-1', amount=100).status_code, 400)
        self.assertEqual(self.pay('A-1', status='pending').status_code, 400)
        self.assertEqual(self.pay('NOPE').status_code, 404)
        submission = SubmissionStarter.objects.get()
        submission.submission_status = submission.SUBMISSION_STATUS_ABGELEHNT
        submission.save()
        self.assertEqual(self.pay('A-1').status_code, 409)
        self.make_key()  # another association must not touch NRW's application
        self.assertEqual(self.pay('A-1').status_code, 404)
        self.assertEqual(SubmissionStarter.objects.get().payment_status, 'pending')

    def test_key_without_payment_right_is_refused(self):
        self.make_key(allow_register_payments=False)
        self.assertEqual(self.pay('A-1').status_code, 403)

    def test_key_moved_to_another_state_cannot_pay_old_applications(self):
        # dbfv
        from submission.models import State
        api_key = self.make_key(auto_approve_paid=True)
        self.post_starter('A-1', paid=False)
        other = State.objects.create(name='Hessen', short_name='HE',
                                     bank_account=self.nrw.bank_account)
        api_key.allowed_states.set([other])
        self.assertEqual(self.pay('A-1').status_code, 403)
        self.assertEqual(SubmissionStarter.objects.get().payment_status, 'pending')

    def test_paid_in_a_later_year_is_not_approved_automatically(self):
        ManagerEmail.objects.create(email='geschaeftsstelle@dbfv.test')
        self.make_key(auto_approve_paid=True)
        self.post_starter('A-1', paid=False)
        last_year = timezone.localdate().year - 1
        SubmissionStarter.objects.update(creation_date=datetime.date(last_year, 12, 20))
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            response = self.pay('A-1')
        self.assertEqual(response.status_code, 200)
        submission = SubmissionStarter.objects.get()
        self.assertEqual(submission.payment_status, 'paid')
        self.assertEqual(submission.submission_status, submission.SUBMISSION_STATUS_EINGEGANGEN)
        self.assertFalse(submission.pdf_sent)
        self.assertIn(f'gilt damit für {last_year}', mail.outbox[0].body)

    def test_mail_says_nothing_to_do_when_already_approved(self):
        ManagerEmail.objects.create(email='geschaeftsstelle@dbfv.test')
        self.make_key()
        self.post_starter('A-1', paid=False)
        SubmissionStarter.objects.update(
            submission_status=SubmissionStarter.SUBMISSION_STATUS_BEWILLIGT)
        mail.outbox.clear()
        self.pay('A-1')
        self.assertIn('bereits bewilligt', mail.outbox[0].body)
        self.assertNotIn('kann jetzt bewilligt werden', mail.outbox[0].body)

    def test_retry_of_creation_with_payment_does_not_drop_it(self):
        self.make_key()
        self.post_starter('A-1', paid=False)
        retry = self.post_starter('A-1')  # same reference, now paid
        self.assertEqual(retry.status_code, 409)
        self.assertIn('/submissions/payment/', retry.data['detail'])
        self.assertEqual(SubmissionStarter.objects.get().payment_status, 'pending')
        self.assertEqual(self.post_starter('A-1', paid=False).status_code, 200)

    def test_unpaid_application_has_no_payment_date_and_huge_amounts_are_refused(self):
        self.make_key()
        self.post_starter('A-1', paid=False)
        self.assertIsNone(SubmissionStarter.objects.get().payment_received_at)
        payload = self._starter_payload()
        payload['external_reference'] = 'A-2'
        payload['payment'] = {'status': 'pending', 'amount_cents': 10 ** 20}
        response = self.client.post(reverse('submission-starter-create'), payload, format='json')
        self.assertEqual(response.status_code, 400)


class SettlementPeriodTest(APITestCase):
    fixtures = ['groups']
    _auth = _Base._auth
    _starter_payload = _Base._starter_payload
    make_key = _Settle.make_key
    post_starter = _Settle.post_starter
    settle = _Settle.settle

    def setUp(self):
        _Base.setUp(self)
        self.make_key()
        for ref in ('H1', 'H2'):
            self.post_starter(ref)
        self.settle(['H1', 'H2'])
        tz = timezone.get_current_timezone()
        SubmissionStarter.objects.filter(external_reference='H1').update(
            payment_received_at=datetime.datetime(2026, 3, 10, 12, tzinfo=tz))
        SubmissionStarter.objects.filter(external_reference='H2').update(
            payment_received_at=datetime.datetime(2026, 7, 1, 0, 30, tzinfo=tz))
        self.client.credentials()
        bv = User.objects.create_user('bv', 'bv@x.test', 'pw')
        bv.groups.add(Group.objects.get(name='Bundesverband'))
        self.client.force_login(bv)

    def page(self, **params):
        return self.client.get(reverse('settlement-overview'),
                               {'typ': 'starter', 'status': 'alle', **params})

    def test_period_filters_by_payment_day(self):
        first = self.page(von='2026-01-01', bis='2026-06-30')
        self.assertContains(first, 'H1')
        self.assertNotContains(first, '>H2<')
        second = self.page(von='2026-07-01', bis='2026-12-31')
        self.assertContains(second, 'H2')
        self.assertNotContains(second, '>H1<')
        self.assertContains(self.page(), '2 Anträge')
        self.assertContains(self.page(von='kaputt'), '2 Anträge')  # bad input: no filter
        self.assertContains(self.page(bis='9999-12-31'), '2 Anträge')

    def test_csv_export_of_the_selection(self):
        response = self.page(von='2026-01-01', bis='2026-06-30', export='csv')
        self.assertEqual(response['Content-Type'], 'text/csv; charset=utf-8')
        self.assertIn('Abrechnung-starter-2026-01-01_bis_2026-06-30.csv',
                      response['Content-Disposition'])
        body = response.content.decode('utf-8-sig')
        lines = body.strip().splitlines()
        self.assertTrue(lines[0].startswith('Nr.;Lizenzart;Antragsteller'))
        self.assertEqual(len([line for line in lines if ';H1;' in line]), 1)
        self.assertNotIn(';H2;', body)
        self.assertIn('2026-03-10', body)
        self.assertIn(f'Summe;;;;;{SubmissionStarter.FEE},00', body)

    def test_confirm_keeps_the_period(self):
        sub = SubmissionStarter.objects.get(external_reference='H1')
        response = self.client.post(
            reverse('settlement-overview') + '?typ=starter&status=alle&von=2026-01-01&bis=2026-06-30',
            {'ids': [sub.pk], 'action': 'confirm'})
        self.assertIn('von=2026-01-01', response['Location'])
        self.assertIn('bis=2026-06-30', response['Location'])
        sub.refresh_from_db()
        self.assertEqual(sub.settlement_status, sub.SETTLEMENT_RECEIVED)

    def test_odd_input_is_ignored_not_an_error(self):
        self.assertContains(self.page(von='0001-01-01'), '2 Anträge')
        response = self.client.post(
            reverse('settlement-overview') + '?typ=starter&status=alle',
            {'ids': ['abc', '²', '9' * 30]})
        self.assertEqual(response.status_code, 302)

    def test_unknown_action_confirms_nothing(self):
        sub = SubmissionStarter.objects.get(external_reference='H1')
        self.client.post(reverse('settlement-overview') + '?typ=starter&status=alle',
                         {'ids': [sub.pk], 'action': 'zzz'})
        sub.refresh_from_db()
        self.assertNotEqual(sub.settlement_status, sub.SETTLEMENT_RECEIVED)

    def test_rights_are_checked_per_licence_type(self):
        # Django
        from django.contrib.auth.models import Permission
        user = User.objects.create_user('nurstarter', 's@x.test', 'pw')
        user.user_permissions.add(Permission.objects.get(codename='view_settlementstarter'))
        self.client.force_login(user)
        self.assertEqual(self.page().status_code, 200)
        self.assertEqual(self.page(typ='gym').status_code, 403)
        sub = SubmissionStarter.objects.get(external_reference='H1')
        self.client.post(reverse('settlement-overview') + '?typ=starter&status=alle',
                         {'ids': [sub.pk], 'action': 'confirm'})
        sub.refresh_from_db()
        self.assertNotEqual(sub.settlement_status, sub.SETTLEMENT_RECEIVED)

    def test_athlete_cannot_export(self):
        self.client.force_login(User.objects.create_user('athlet', 'a@x.test', 'pw'))
        self.assertEqual(self.page(export='csv').status_code, 403)
