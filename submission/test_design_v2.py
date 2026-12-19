"""UI fixes that only apply to Design 2.0; the classic design stays as it was."""

# Django
from django.contrib.auth.models import (
    Group,
    User,
)
from django.test import (
    TestCase,
    override_settings,
)
from django.urls import reverse


@override_settings(DBFV_UI_DESIGN='v2')
class DesignV2PagesTest(TestCase):
    fixtures = ['groups']

    @classmethod
    def setUpTestData(cls):
        cls.bv = User.objects.create_user('bv', 'bv@x.test', 'pw')
        cls.bv.groups.add(Group.objects.get(name='Bundesverband'))
        cls.bv.userprofile.type = 2
        cls.bv.userprofile.save()

    def setUp(self):
        self.client.force_login(self.bv)

    def test_index_offers_management_instead_of_login(self):
        page = self.client.get(reverse('index'))
        self.assertNotContains(page, 'Bitte melden Sie sich an')
        self.assertContains(page, reverse('submission-list'))

    def test_login_page_when_already_logged_in(self):
        self.assertContains(self.client.get(reverse('login')), 'bereits als')

    def test_password_change_uses_bootstrap5(self):
        page = self.client.get(reverse('change-password'))
        self.assertContains(page, 'class="btn btn-primary"')
        self.assertNotContains(page, 'btn-default')
        self.assertNotContains(page, 'help-block')

    def test_status_form_label_is_german(self):
        # dbfv
        from submission.forms import SubmissionStarterFormBV
        self.assertEqual(SubmissionStarterFormBV().fields['submission_status'].label, 'Status')

    def test_list_shows_status_text(self):
        html = open('submission/templates_v2/tags/render_submission_list.html').read()
        self.assertNotIn('status_bv_display', html)
        self.assertIn('table-responsive', html)


@override_settings(DBFV_UI_DESIGN='classic')
class ClassicPagesUnchangedTest(TestCase):
    fixtures = ['groups']

    def test_classic_status_label_and_login_unchanged(self):
        # dbfv
        from submission.forms import SubmissionStarterFormBV
        self.assertNotEqual(SubmissionStarterFormBV().fields['submission_status'].label, 'Status')
        user = User.objects.create_user('u', 'u@x.test', 'pw')
        self.client.force_login(user)
        self.assertNotContains(self.client.get(reverse('login')), 'bereits als')
