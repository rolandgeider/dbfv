"""Status mails to the association behind an API key, status lookup by
reference, notification address in the key application."""
# Django
from django.core import mail
from django.urls import reverse

# dbfv
from api import test_settlements
from api.models import ScopedAPIKey
from api.settlements import (
    confirm_received,
    reset_received,
)
from submission.models import SubmissionStarter


_Base = test_settlements.AutoApproveAndSettlementTest


class StatusNotificationTest(_Base):
    """Inherits helpers only; its own tests start with test_notify_."""

    def make_key(self, **flags):
        flags.setdefault('contact_email', 'kontakt@nrw.test')
        flags.setdefault('notification_email', 'shop@nrw.test')
        return super().make_key(**flags)

    def mails_to(self, address):
        return [m for m in mail.outbox if address in m.to]

    def created(self, ref='A-1'):
        self.assertEqual(self.post_starter(ref).status_code, 201)
        submission = SubmissionStarter.objects.get(external_reference=ref)
        mail.outbox.clear()
        return submission

    def change_status(self, submission, new_status):
        with self.captureOnCommitCallbacks(execute=True):
            submission.submission_status = new_status
            submission.save()

    def test_notify_approval_rejection_and_reset(self):
        self.make_key()
        submission = self.created()
        for new_status, text in (
            (SubmissionStarter.SUBMISSION_STATUS_BEWILLIGT, 'Bewilligt'),
            (SubmissionStarter.SUBMISSION_STATUS_EINGEGANGEN, 'Eingegangen'),
            (SubmissionStarter.SUBMISSION_STATUS_ABGELEHNT, 'Abgelehnt'),
        ):
            mail.outbox.clear()
            self.change_status(submission, new_status)
            sent = self.mails_to('shop@nrw.test')
            self.assertEqual(len(sent), 1, text)
            self.assertIn(text, sent[0].body)
            self.assertIn('Ihre Referenz A-1', sent[0].body)
            # no personal data of the applicant
            self.assertNotIn('Mustermann', sent[0].body + sent[0].subject)
            self.assertNotIn('max@example.test', sent[0].body)

    def test_notify_nothing_without_status_change_or_for_web(self):
        self.make_key()
        submission = self.created()
        with self.captureOnCommitCallbacks(execute=True):
            submission.save()  # e.g. pdf_sent, notes: no status change
        self.assertEqual(self.mails_to('shop@nrw.test'), [])
        SubmissionStarter.objects.filter(pk=submission.pk).update(created_via_api=False)
        web = SubmissionStarter.objects.get(pk=submission.pk)
        self.change_status(web, SubmissionStarter.SUBMISSION_STATUS_BEWILLIGT)
        self.assertEqual(self.mails_to('shop@nrw.test'), [])

    def test_notify_auto_approval_at_creation_sends_no_status_mail(self):
        self.make_key(auto_approve_paid=True)
        with self.captureOnCommitCallbacks(execute=True):
            self.post_starter('A-1')
        self.assertEqual(self.mails_to('shop@nrw.test'), [])
        dbfv_mail = [m for m in mail.outbox if 'boss@example.test' in m.to]
        self.assertIn('automatisch bewilligt', dbfv_mail[0].body)

    def test_notify_deletion(self):
        # Only unpaid API applications can be deleted (paid ones stay for the
        # settlement, see test_safeguards.PaidApiApplicationsStayTest).
        self.make_key()
        self.assertEqual(self.post_starter('A-1', paid=False).status_code, 201)
        submission = SubmissionStarter.objects.get(external_reference='A-1')
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            submission.delete()
        self.assertIn('gelöscht', self.mails_to('shop@nrw.test')[0].body)

    def test_notify_settlement_receipt_and_reset_in_one_mail(self):
        self.make_key()
        for ref in ('A-1', 'A-2'):
            self.created(ref)
        self.settle(['A-1', 'A-2'])
        mail.outbox.clear()
        queryset = SubmissionStarter.objects.all()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(confirm_received(queryset), 2)
        sent = self.mails_to('shop@nrw.test')
        self.assertEqual(len(sent), 1)
        self.assertIn('Geldeingang beim DBFV bestätigt', sent[0].body)
        self.assertIn('A-1', sent[0].body)
        self.assertIn('A-2', sent[0].body)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(confirm_received(queryset), 0)  # nothing new, no mail
        self.assertEqual(self.mails_to('shop@nrw.test'), [])
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(reset_received(queryset), 2)
        self.assertIn('zurückgenommen', self.mails_to('shop@nrw.test')[0].body)

    def test_notify_falls_back_to_contact_address(self):
        self.make_key(notification_email='')
        submission = self.created()
        self.change_status(submission, SubmissionStarter.SUBMISSION_STATUS_BEWILLIGT)
        self.assertEqual(len(self.mails_to('kontakt@nrw.test')), 1)

    def test_notify_key_revoked_once(self):
        api_key = self.make_key()
        with self.captureOnCommitCallbacks(execute=True):
            api_key.revoked = True
            api_key.save()
        self.assertIn('gesperrt', self.mails_to('shop@nrw.test')[0].subject)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            api_key.name = 'NRW alt'
            api_key.save()
        self.assertEqual(mail.outbox, [])

    def test_notify_status_lookup_by_reference_only_own(self):
        self.make_key()
        submission = self.created('A-1')
        self.created('A-2')
        response = self.client.get(reverse('submission-status'),
                                   {'license_type': 'starter', 'external_reference': 'A-1,X-9'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([r['external_reference'] for r in response.data], ['A-1'])
        self.assertEqual(response.data[0]['id'], submission.pk)
        self.assertEqual(response.data[0]['status_display'], 'Eingegangen')
        self.assertNotIn('last_name', response.data[0])
        # Another key does not see these applications.
        other, key = ScopedAPIKey.objects.create_key(name='Anderer')
        self._auth(key)
        response = self.client.get(reverse('submission-status'),
                                   {'license_type': 'starter', 'external_reference': 'A-1'})
        self.assertEqual(response.data, [])
        self.assertEqual(self.client.get(reverse('submission-status'),
                                         {'license_type': 'x', 'external_reference': 'A'}
                                         ).status_code, 400)


# Do not run the inherited tests twice.
for _name in [n for n in dir(StatusNotificationTest)
              if n.startswith('test_') and not n.startswith('test_notify_')]:
    setattr(StatusNotificationTest, _name, None)


del _Base
