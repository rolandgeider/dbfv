"""API key applications: multi-step form, approval, API user and one-time key mail."""
# Django
from django.contrib.auth.models import (
    Group,
    Permission,
    User,
)
from django.core import mail
from django.core.cache import cache
from django.test import (
    TestCase,
    override_settings,
)
from django.urls import reverse

# dbfv
from api.contact import ApiKeyRequestForm
from api.models import (
    APIKeyRequest,
    ScopedAPIKey,
)
from api.provisioning import (
    API_GROUP,
    approve_request,
    issue_key,
    reject_request,
)
from api.tests import make_bank
from submission.models import (
    Gym,
    ManagerEmail,
    State,
)


class KeyRequestBase(TestCase):
    def setUp(self):
        cache.clear()
        bank = make_bank(owner_name='DBFV', iban='DE00', bic='X', bank_name='B')
        self.nrw = State.objects.create(name='Nordrhein-Westfalen', short_name='NW',
                                        bank_account=bank)
        self.bw = State.objects.create(name='Baden-Württemberg', short_name='BW',
                                       bank_account=bank)
        ManagerEmail.objects.create(email='manager@dbfv.test')

    def payload(self, **over):
        data = {
            'organization': 'DBFV NRW', 'contact_name': 'Max Muster', 'email': 'max@nrw.test',
            'phone': '', 'states': [str(self.nrw.pk)], 'allow_lookup_licenses': 'on',
            'allow_submit_starter': 'on', 'allow_register_payments': 'on',
            'intended_use': 'Shop der Landesmeisterschaft', 'allowed_ips': '203.0.113.5',
            'privacy': 'on', 'website': '',
        }
        data.update(over)
        return {k: v for k, v in data.items() if v is not None}

    def make_request(self, **flags):
        req = APIKeyRequest.objects.create(
            organization='DBFV NRW', contact_name='Max Muster', email='max@nrw.test',
            intended_use='Test', **flags,
        )
        req.states.set([self.nrw])
        return req


class KeyRequestFormTest(KeyRequestBase):
    def test_form_renders_all_steps_in_both_designs(self):
        for design in ('classic', 'v2'):
            with self.subTest(design=design), override_settings(DBFV_UI_DESIGN=design):
                response = self.client.get(reverse('api-key-request'))
                self.assertEqual(response.status_code, 200)
                for step in ('1. Verband &amp; Kontakt', '2. Rechte', '3. Zweck &amp; Technik',
                             '4. Absenden'):
                    self.assertContains(response, step)
                self.assertContains(response, 'Zahlungen registrieren')

    def test_valid_request_is_stored_and_mailed(self):
        response = self.client.post(reverse('api-key-request'), self.payload())
        self.assertEqual(response.status_code, 200)
        req = APIKeyRequest.objects.get()
        self.assertContains(response, f'Antrag Nr. {req.pk}')
        self.assertEqual(req.status, APIKeyRequest.STATUS_EINGEGANGEN)
        self.assertEqual(list(req.states.all()), [self.nrw])
        self.assertTrue(req.allow_register_payments)
        self.assertFalse(req.allow_export_licenses)
        recipients = sorted(m.to[0] for m in mail.outbox)
        self.assertEqual(recipients, ['manager@dbfv.test', 'max@nrw.test'])
        manager_mail = next(m for m in mail.outbox if m.to == ['manager@dbfv.test'])
        self.assertIn('Zahlungen registrieren', manager_mail.body)
        self.assertNotIn('&amp;', manager_mail.body)

    def test_request_without_permission_is_rejected_on_rights_step(self):
        data = self.payload(allow_lookup_licenses=None, allow_submit_starter=None,
                            allow_register_payments=None)
        response = self.client.post(reverse('api-key-request'), data)
        self.assertContains(response, 'Bitte mindestens ein Recht auswählen.')
        self.assertContains(response, 'data-error-step="2"')
        self.assertFalse(APIKeyRequest.objects.exists())

    def test_inconsistent_rights_and_bad_ips_are_rejected(self):
        cases = [
            (self.payload(allow_lookup_licenses=None, allow_lookup_all_states='on'),
             'allow_lookup_all_states'),
            (self.payload(allow_submit_starter=None), 'allow_register_payments'),
            (self.payload(allowed_ips='kein-netz'), 'allowed_ips'),
            (self.payload(states=None), 'states'),
            (self.payload(privacy=None), 'privacy'),
        ]
        for data, field in cases:
            with self.subTest(field=field):
                response = self.client.post(reverse('api-key-request'), data)
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context['form'].errors)
        self.assertFalse(APIKeyRequest.objects.exists())

    def test_honeypot_blocks_spam(self):
        self.client.post(reverse('api-key-request'), self.payload(website='http://spam'))
        self.assertFalse(APIKeyRequest.objects.exists())


class SingleLineFieldsTest(KeyRequestBase):
    def test_line_breaks_in_organization_are_rejected(self):
        form = ApiKeyRequestForm(data={**self.payload(), 'organization': 'NRW\r\nBcc: x@evil.test'})
        self.assertFalse(form.is_valid())
        self.assertIn('organization', form.errors)


class KeyIssuingTest(KeyRequestBase):
    def test_approval_creates_scoped_key_user_and_one_time_mail(self):
        req = self.make_request(allow_lookup_licenses=True, allow_submit_starter=True,
                                allow_register_payments=True)
        api_key, plain_key = approve_request(req, None)
        self.assertTrue(issue_key(api_key, plain_key))

        req.refresh_from_db()
        self.assertEqual(req.status, APIKeyRequest.STATUS_BEWILLIGT)
        self.assertEqual(req.api_key, api_key)
        self.assertFalse(api_key.write_allowed)
        self.assertTrue(api_key.allow_register_payments)
        self.assertFalse(api_key.allow_export_licenses)
        self.assertFalse(api_key.federal_access)
        self.assertFalse(api_key.sensitive_access)
        self.assertEqual(list(api_key.allowed_states.all()), [self.nrw])

        owner = ScopedAPIKey.objects.get(pk=api_key.pk).owner
        self.assertEqual(owner.email, 'max@nrw.test')
        self.assertFalse(owner.is_active)
        self.assertFalse(owner.has_usable_password())
        self.assertTrue(owner.groups.filter(name=API_GROUP).exists())

        self.assertEqual(len(mail.outbox), 1)
        body = mail.outbox[0].body
        self.assertEqual(mail.outbox[0].to, ['max@nrw.test'])
        self.assertIn(plain_key, body)
        for label in ('Lizenzen prüfen', 'Starterlizenzen beantragen', 'Zahlungen registrieren',
                      'Nordrhein-Westfalen'):
            self.assertIn(label, body)
        self.assertNotIn('Lizenzliste exportieren', body)

        response = self.client.get(reverse('api-capabilities'),
                                   HTTP_AUTHORIZATION=f'Api-Key {plain_key}',
                                   REMOTE_ADDR='203.0.113.5')
        self.assertEqual(response.status_code, 200)

    def test_submission_key_cannot_change_master_data(self):
        # A key for submitting must not rewrite a studio (its e-mail address
        # receives the submission mails) or activate it.
        req = self.make_request(allow_submit_starter=True, allow_register_payments=True)
        api_key, plain_key = approve_request(req, None)
        gym = Gym.objects.create(name='Studio', state=self.nrw, email='alt@studio.test')
        auth = {'HTTP_AUTHORIZATION': f'Api-Key {plain_key}', 'REMOTE_ADDR': '203.0.113.5'}
        response = self.client.patch(f'/api/v1/gym/{gym.pk}/', {'email': 'neu@evil.test'},
                                     content_type='application/json', **auth)
        self.assertEqual(response.status_code, 403)
        gym.refresh_from_db()
        self.assertEqual(gym.email, 'alt@studio.test')
        response = self.client.post('/api/v1/settlements/', {}, content_type='application/json',
                                    **auth)
        self.assertEqual(response.status_code, 400)  # allowed, only the payload is empty

    def test_personal_data_rights_work_after_approval(self):
        req = self.make_request(allow_read_submissions=True, allow_export_licenses=True)
        api_key, plain_key = approve_request(req, None)
        self.assertTrue(api_key.sensitive_access)
        self.assertFalse(api_key.federal_access)
        auth = {'HTTP_AUTHORIZATION': f'Api-Key {plain_key}', 'REMOTE_ADDR': '203.0.113.5'}
        self.assertEqual(self.client.get('/api/v1/submissionstarter/', **auth).status_code, 200)
        self.assertEqual(self.client.get('/api/v1/licenses/valid/?license_type=starter',
                                         **auth).status_code, 200)
        # federal-only data stays hidden for a Landesverband key
        self.assertEqual(self.client.get('/api/v1/bankaccount/', **auth).json()['count'], 0)

    def test_read_only_request_gets_no_write_permission(self):
        req = self.make_request(allow_lookup_licenses=True)
        api_key, _ = approve_request(req, None)
        self.assertFalse(api_key.write_allowed)

    def test_reject_mails_applicant(self):
        req = self.make_request(allow_lookup_licenses=True)
        reject_request(req, None)
        req.refresh_from_db()
        self.assertEqual(req.status, APIKeyRequest.STATUS_ABGELEHNT)
        self.assertIsNone(req.api_key)
        self.assertEqual(mail.outbox[0].to, ['max@nrw.test'])

    def test_a_request_is_decided_only_once(self):
        req = self.make_request(allow_lookup_licenses=True)
        stale = APIKeyRequest.objects.get(pk=req.pk)  # e.g. a second browser tab
        self.assertIsNotNone(approve_request(req, None))
        mail.outbox.clear()
        self.assertIsNone(approve_request(stale, None))
        self.assertFalse(reject_request(stale, None))
        req.refresh_from_db()
        self.assertEqual(req.status, APIKeyRequest.STATUS_BEWILLIGT)
        self.assertEqual(ScopedAPIKey.objects.filter(contact_email=req.email).count(), 1)
        self.assertEqual(mail.outbox, [])

    def test_api_group_exists_after_migration(self):
        self.assertTrue(Group.objects.filter(name=API_GROUP).exists())


class KeyAdminTest(KeyRequestBase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_superuser('root', 'root@dbfv.test', 'pw')
        self.client.force_login(self.admin)

    def test_admin_approve_action_creates_and_mails_key(self):
        req = self.make_request(allow_lookup_licenses=True)
        response = self.client.post(
            reverse('admin:api_apikeyrequest_changelist'),
            {'action': 'approve', '_selected_action': [req.pk]}, follow=True,
        )
        self.assertEqual(response.status_code, 200)
        req.refresh_from_db()
        self.assertEqual(req.status, APIKeyRequest.STATUS_BEWILLIGT)
        self.assertEqual(req.decided_by, self.admin)
        self.assertEqual(len(mail.outbox), 1)
        self.assertContains(response, 'einmalig an max@nrw.test')

        # A second approval of the same request does nothing.
        self.client.post(reverse('admin:api_apikeyrequest_changelist'),
                         {'action': 'approve', '_selected_action': [req.pk]})
        self.assertEqual(ScopedAPIKey.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_status_cannot_be_set_by_hand(self):
        # Only the approve/reject actions decide; a status set in the form
        # would leave the request without key, mail or decided_*.
        req = self.make_request(allow_lookup_licenses=True)
        self.client.post(reverse('admin:api_apikeyrequest_change', args=[req.pk]), {
            'status': APIKeyRequest.STATUS_BEWILLIGT, 'organization': 'DBFV NRW',
            'contact_name': 'Max Muster', 'email': 'max@nrw.test', 'notification_email': '',
            'phone': '', 'states': [self.nrw.pk], 'intended_use': 'Test', 'allowed_ips': '',
            'allow_lookup_licenses': 'on', 'internal_note': '',
        })
        req.refresh_from_db()
        self.assertEqual(req.status, APIKeyRequest.STATUS_EINGEGANGEN)
        self.assertIsNone(req.decided_at)
        self.assertEqual(ScopedAPIKey.objects.count(), 0)

    def _add_key(self, **over):
        data = {'name': 'Manuell', 'contact_name': 'Erika', 'contact_email': 'erika@nrw.test',
                'allowed_states': [self.nrw.pk], 'allowed_ips': '', 'allow_lookup_licenses': 'on'}
        data.update(over)
        return self.client.post(reverse('admin:api_scopedapikey_add'), data, follow=True)

    def test_admin_key_with_contact_is_mailed_not_shown(self):
        response = self._add_key()
        key = ScopedAPIKey.objects.get()
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Nordrhein-Westfalen', mail.outbox[0].body)
        self.assertContains(response, 'nicht mehr einsehbar')
        self.assertTrue(key.owner.groups.filter(name=API_GROUP).exists())

    def test_admin_key_without_contact_is_shown_once(self):
        response = self._add_key(contact_name='', contact_email='')
        self.assertEqual(len(mail.outbox), 0)
        self.assertContains(response, 'keine E-Mail des Ansprechpartners')
        self.assertIsNone(ScopedAPIKey.objects.get().owner)


@override_settings(DBFV_UI_DESIGN='classic')
class BundesverbandKeyAdminTest(KeyRequestBase):
    """Bundesverband manages keys in the admin by group, without is_staff."""
    fixtures = ['groups']

    def setUp(self):
        super().setUp()
        self.bv = User.objects.create_user('bundesverband', 'bv@dbfv.test', 'pw')
        self.bv.groups.add(Group.objects.get(name='Bundesverband'))
        self.client.force_login(self.bv)

    def test_bundesverband_approves_requests_and_stays_non_staff(self):
        self.assertEqual(self.client.get(reverse('admin:index')).status_code, 200)
        self.assertEqual(
            self.client.get(reverse('admin:api_apikeyrequest_changelist')).status_code, 200)
        req = self.make_request(allow_lookup_licenses=True)
        self.client.post(reverse('admin:api_apikeyrequest_changelist'),
                         {'action': 'approve', '_selected_action': [req.pk]})
        req.refresh_from_db()
        self.assertEqual(req.status, APIKeyRequest.STATUS_BEWILLIGT)
        self.assertEqual(req.decided_by, self.bv)
        self.assertEqual(ScopedAPIKey.objects.count(), 1)
        self.assertEqual(
            self.client.get(reverse('admin:api_scopedapikey_changelist')).status_code, 200)
        self.bv.refresh_from_db()
        self.assertFalse(self.bv.is_staff)
        self.assertFalse(self.bv.is_superuser)

    def test_bundesverband_sees_menu_but_not_user_admin(self):
        page = self.client.get(reverse('index')).content.decode()
        self.assertIn(reverse('admin:api_apikeyrequest_changelist'), page)
        self.assertEqual(self.client.get('/admin/auth/user/').status_code, 403)
        self.assertEqual(self.client.get('/admin/auth/group/').status_code, 403)

    def test_account_permissions_do_not_open_the_user_admin(self):
        # Rights granted to the group by hand must not reach user accounts
        # (e.g. setting is_superuser) for a member without is_staff.
        group = Group.objects.get(name='Bundesverband')
        group.permissions.add(*Permission.objects.filter(
            content_type__app_label__in=['auth'], codename__in=[
                'view_user', 'change_user', 'add_user', 'delete_user',
                'view_group', 'change_group']))
        group.permissions.add(*Permission.objects.filter(
            codename__in=['view_userprofile', 'change_userprofile']))
        for url in ('/admin/auth/user/', f'/admin/auth/user/{self.bv.pk}/change/',
                    '/admin/auth/user/add/', '/admin/auth/group/',
                    '/admin/submission/userprofile/'):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertNotContains(self.client.get(reverse('admin:index')), '/admin/auth/user/')

    def test_staff_keeps_the_user_admin(self):
        staff = User.objects.create_user('staff', 's@x.test', 'pw', is_staff=True)
        staff.user_permissions.add(Permission.objects.get(codename='change_user'))
        self.client.force_login(staff)
        self.assertEqual(self.client.get('/admin/auth/user/').status_code, 200)

    def test_other_users_get_no_admin(self):
        athlete = User.objects.create_user('athlet', 'a@x.test', 'pw')
        athlete.groups.add(Group.objects.get(name='User'))
        self.client.force_login(athlete)
        self.assertEqual(self.client.get(reverse('admin:index')).status_code, 302)
        self.assertEqual(
            self.client.get(reverse('admin:api_apikeyrequest_changelist')).status_code, 302)
        page = self.client.get(reverse('index')).content.decode()
        self.assertNotIn('API-Key-Anträge', page)
