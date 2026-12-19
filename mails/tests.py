"""Online mail templates: unchanged mails, edited texts and the editor."""
# Django
from django.contrib.auth.models import (
    Group,
    User,
)
from django.core import mail
from django.test import (
    TestCase,
    override_settings,
)
from django.urls import reverse

# dbfv
from api.tests import _make_starter
from mails.models import MailTemplate
from mails.registry import MAILS
from mails.render import (
    compose,
    fill,
)
from submission.forms import DbfvPasswordResetForm
from submission.models import (
    ManagerEmail,
    SubmissionGym,
    SubmissionInternational,
    SubmissionJudge,
    SubmissionStarter,
)


CLASSIC_KEYS = ['starter_new', 'international_new', 'gym_new', 'judge_new', 'starter_pdf',
                'judge_pdf', 'starter_no_gym_email', 'international_no_gym_email',
                'password_reset']


class ClassicMailsTest(TestCase):
    """Mails that existed before the editor: without an edited text they are
    sent as before, and the standard text in the editor gives the same mail."""

    def setUp(self):
        ManagerEmail.objects.create(email='boss@example.test')
        self.web = _make_starter(submission_status='1', email='max@example.test')
        self.web.gym.state.email = 'lv@example.test'
        self.web.gym.state.save()
        self.web.user.email = 'konto-max@example.test'  # web PDF goes to the account
        self.web.user.save()
        self.api = _make_starter(
            submission_status=SubmissionStarter.SUBMISSION_STATUS_BEWILLIGT, state_name='Hessen',
            state_short='HE', email='api@example.test', created_via_api=True,
            api_key_prefix='abc', external_reference='NRW-1',
            payment_status=SubmissionStarter.PAYMENT_STATUS_PAID, payment_method='stripe',
            payment_reference='PI-1', payment_amount_cents=9000)
        self.international = SubmissionInternational.objects.create(
            user=self.web.user, date_of_birth='1990-01-01', last_name='Intl', first_name='Ivan',
            street='Weg 1', zip_code=12345, city='Köln', tel_number='0', email='i@example.test',
            nationality=self.web.nationality, height=180, weight=80, category='MP',
            championship='Open', championship_date='2027-01-01', best_placement='1.',
            gym=self.web.gym)
        self.gym = SubmissionGym.objects.create(
            user=self.web.user, name='Neuer Verein', founded='2020-01-01', street='Weg',
            zip_code=12345, city='Bonn', tel_number='0', email='verein@example.test',
            state=self.web.gym.state)
        self.judge = SubmissionJudge.objects.create(
            user=self.web.user, last_name='Richter', first_name='Rita', street='Weg 1',
            zip_code=12345, city='Köln', tel_number='0', email='rita@example.test',
            state=self.web.gym.state)
        self.account = User.objects.create_user('maxm', 'konto@example.test', 'pw')
        mail.outbox.clear()

    def send_all(self):
        mail.outbox.clear()
        self.web.send_emails({'championships': ['NRW Meisterschaft', 'Deutsche']})
        self.api.send_emails()
        self.international.send_emails()
        self.gym.send_emails()
        self.judge.send_emails()
        self.web.send_pdf_email()
        self.judge.send_pdf_email()
        form = DbfvPasswordResetForm({'email': 'konto@example.test'})
        self.assertTrue(form.is_valid())
        form.save(domain_override='lizenzen.dbfv.de', use_https=True,
                  token_generator=_FixedToken())
        return [(m.subject, m.body, m.to) for m in mail.outbox]

    def test_standard_text_gives_exactly_the_old_mail(self):
        before = self.send_all()
        self.assertGreater(len(before), 15)
        for key in CLASSIC_KEYS:
            MailTemplate.objects.create(key=key, subject=MAILS[key].subject, body=MAILS[key].body)
        after = self.send_all()
        self.assertEqual(len(before), len(after))
        for old, new in zip(before, after):
            with self.subTest(subject=old[0], to=old[2]):
                self.assertEqual(old, new)

    def test_all_classic_mails_are_covered(self):
        subjects = {subject for subject, _, _ in self.send_all()}
        for expected in ('Neue Starterlizenz beantragt von Mustermann, Max',
                         'Neue Internationaler Start beantragt von Intl, Ivan',
                         'Neue Studiolizenz beantragt von Neuer Verein',
                         'Neue Kampfrichterlizenz beantragt von Richter, Rita',
                         'Studio hat keine Emailadresse', 'Passwort auf lizenzen.dbfv.de zurücksetzen'):
            self.assertTrue(any(s.startswith(expected) for s in subjects), expected)
        self.assertTrue(any(s.startswith('Starterlizenz ') for s in subjects))
        self.assertTrue(any(s.startswith('Kampfrichterlizenz ') for s in subjects))

    def test_edited_text_is_used(self):
        MailTemplate.objects.create(
            key='starter_new', subject='Antrag {antragsnummer}: {name}',
            body='Hallo,\n{antragsdaten}\n{ueberweisung}Ende {unbekannt} {{ submission.user.password }}')
        mail.outbox.clear()
        self.web.send_emails()
        to_user = next(m for m in mail.outbox if m.to == ['max@example.test'])
        to_boss = next(m for m in mail.outbox if m.to == ['boss@example.test'])
        self.assertEqual(to_user.subject, f'Antrag {self.web.pk}: Mustermann, Max')
        self.assertIn('* Name:                  Mustermann', to_user.body)
        self.assertIn('IBAN:', to_user.body)  # bank details for the applicant only
        self.assertNotIn('IBAN:', to_boss.body)
        # Unknown placeholders and template syntax stay text: nothing is evaluated.
        self.assertIn('Ende {unbekannt} {{ submission.user.password }}', to_user.body)
        self.assertNotIn('pbkdf2', to_user.body)

    def test_edited_password_mail_needs_and_gets_the_link(self):
        MailTemplate.objects.create(key='password_reset', subject='Neues Passwort',
                                    body='Link: {link}\nBenutzer: {benutzername}')
        form = DbfvPasswordResetForm({'email': 'konto@example.test'})
        form.is_valid()
        form.save(domain_override='lizenzen.dbfv.de', use_https=True, token_generator=_FixedToken())
        message = mail.outbox[-1]
        self.assertEqual(message.subject, 'Neues Passwort')
        self.assertIn('Link: https://lizenzen.dbfv.de/user/password/reset/check/', message.body)
        self.assertIn('Benutzer: maxm', message.body)


class _FixedToken:
    def make_token(self, user):
        return 'token-123'


class ComposeTest(TestCase):
    def test_fill_only_replaces_known_names(self):
        self.assertEqual(fill('{a} {b} {A} { a } {}', {'a': 1}), '1 {b} {A} { a } {}')

    def test_broken_edited_text_falls_back_to_the_old_mail(self):
        MailTemplate.objects.create(key='starter_new', subject='x', body='{name}')

        def broken():
            raise ValueError('kaputt')
        self.assertEqual(compose('starter_new', broken, classic=('alt', 'text')), ('alt', 'text'))

    def test_subject_is_one_line(self):
        MailTemplate.objects.create(key='api_key_revoked', subject='Key\n{praefix}', body='x')
        subject, _ = compose('api_key_revoked', {'praefix': 'abc'})
        self.assertEqual(subject, 'Key abc')

    def test_every_standard_text_uses_only_its_placeholders(self):
        # dbfv
        from mails.render import placeholders_in
        for key, item in MAILS.items():
            with self.subTest(key=key):
                used = placeholders_in(item.subject) | placeholders_in(item.body)
                self.assertLessEqual(used, set(item.placeholders))
                self.assertLessEqual(set(item.required), placeholders_in(item.body))


@override_settings(DBFV_UI_DESIGN='classic')
class EditorTest(TestCase):
    fixtures = ['groups']

    def setUp(self):
        self.bv = User.objects.create_user('bv', 'bv@example.test', 'pw')
        self.bv.groups.add(Group.objects.get(name='Bundesverband'))
        self.client.force_login(self.bv)
        self.url = reverse('mail-template-edit', kwargs={'key': 'api_key_request_rejected'})

    def post(self, action, subject='Ihr Antrag {antragsnummer}', body='Text {organisation}',
             url=None):
        return self.client.post(url or self.url,
                                {'action': action, 'subject': subject, 'body': body})

    def test_bundesverband_sees_all_mails_in_both_designs(self):
        for design in ('classic', 'v2'):
            with self.subTest(design=design), self.settings(DBFV_UI_DESIGN=design):
                self.assertContains(self.client.get('/'), reverse('mail-templates'))
                page = self.client.get(reverse('mail-templates'))
                for item in MAILS.values():
                    self.assertContains(page, reverse('mail-template-edit', args=[item.key]))
                edit = self.client.get(self.url)
                self.assertContains(edit, '{organisation}')
        self.bv.refresh_from_db()
        self.assertFalse(self.bv.is_staff)

    def test_others_get_no_access(self):
        athlete = User.objects.create_user('athlet', 'a@example.test', 'pw')
        self.client.force_login(athlete)
        self.assertEqual(self.client.get(reverse('mail-templates')).status_code, 403)
        self.assertEqual(self.post('save').status_code, 403)
        self.assertNotContains(self.client.get('/'), 'Mailvorlagen')
        self.assertFalse(MailTemplate.objects.exists())
        self.client.logout()
        self.assertEqual(self.client.get(reverse('mail-templates')).status_code, 302)
        self.assertEqual(self.client.get('/mailvorlagen/gibtsnicht/').status_code, 302)

    def test_save_preview_reset(self):
        preview = self.post('preview')
        self.assertContains(preview, 'Ihr Antrag 7')
        self.assertContains(preview, 'Text DBFV NRW e. V.')
        self.assertFalse(MailTemplate.objects.exists())

        self.post('save', body='Zeile 1\r\nZeile 2 {organisation}\r\n')
        saved = MailTemplate.objects.get(key='api_key_request_rejected')
        self.assertEqual(saved.body, 'Zeile 1\nZeile 2 {organisation}\n')
        self.assertEqual(saved.updated_by, self.bv)
        self.assertContains(self.client.get(reverse('mail-templates')), 'Angepasst')

        self.post('reset')
        self.assertFalse(MailTemplate.objects.exists())

    def test_saving_the_standard_text_keeps_the_standard(self):
        item = MAILS['api_key_request_rejected']
        self.post('save', subject=item.subject, body=item.body.replace('\n', '\r\n'))
        self.assertFalse(MailTemplate.objects.exists())

    def test_unknown_and_missing_placeholders_are_refused(self):
        response = self.post('save', body='Hallo {vorname}')
        self.assertContains(response, 'Diese Platzhalter gibt es für diese Mail nicht: {vorname}')
        for typo in ('{Organisation}', '{organisätion}', '{ organisation }', '{organisation2}'):
            with self.subTest(typo=typo):
                response = self.post('save', body=f'Hallo {typo}')
                self.assertContains(response, 'Diese Platzhalter gibt es für diese Mail nicht')
        issued = reverse('mail-template-edit', kwargs={'key': 'api_key_issued'})
        response = self.post('save', subject='Key', body='Ohne Key', url=issued)
        self.assertContains(response, 'Der Text muss {api_key} enthalten')
        self.assertFalse(MailTemplate.objects.exists())

    def test_test_mail_goes_to_the_editor_with_examples(self):
        self.post('test')
        self.assertEqual(mail.outbox[-1].to, ['bv@example.test'])
        self.assertEqual(mail.outbox[-1].subject, '[Test] Ihr Antrag 7')
        self.assertFalse(MailTemplate.objects.exists())

    def test_unknown_mail_is_404(self):
        self.assertEqual(self.client.get('/mailvorlagen/gibtsnicht/').status_code, 404)
