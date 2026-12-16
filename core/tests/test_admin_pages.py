"""Exercise Django's generated forms and registered admin routes."""
from unittest.mock import patch
from uuid import uuid4

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.feedback.models import UserFeedback
from core.models_billing import PlanPriceVersion
from core.payments.models import PaymentOrder


class AdminPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.operator = get_user_model().objects.create_superuser('admin-smoke', 'admin@example.com', 'test')
        cls.member = get_user_model().objects.create_user('member-smoke')

    def setUp(self):
        self.client.force_login(self.operator)

    def test_registered_pages(self):
        request = RequestFactory().get('/admin/')
        request.user = self.operator
        self.assertEqual(self.client.get(reverse('admin:index')).status_code, 200)
        for model, manager in admin.site._registry.items():
            prefix = f'admin:{model._meta.app_label}_{model._meta.model_name}_'
            with self.subTest(model=model.__name__, page='list'):
                url = reverse(prefix + 'changelist')
                self.assertEqual(self.client.get(url).status_code, 200)
                if manager.get_search_fields(request):
                    self.assertEqual(self.client.get(url, {'q': 'sample'}).status_code, 200)
            if manager.has_add_permission(request):
                with self.subTest(model=model.__name__, page='add'):
                    self.assertEqual(self.client.get(reverse(prefix + 'add')).status_code, 200)
                with self.subTest(model=model.__name__, page='post'):
                    response = self.client.post(reverse(prefix + 'add'), {})
                    self.assertIn(response.status_code, (200, 302))
            obj = manager.get_queryset(request).first()
            if obj is not None:
                for page in ['change', 'history', 'delete']:
                    if page == 'delete' and not manager.has_delete_permission(request, obj):
                        continue
                    with self.subTest(model=model.__name__, page=page):
                        response = self.client.get(reverse(prefix + page, args=[obj.pk]))
                        self.assertEqual(response.status_code, 200)

    @override_settings(AI_SCREEN_MAX_GLOBAL_THREADS=8)
    def test_profile_update_validates_overrides_and_preserves_legacy_fields(self):
        profile = self.member.profile
        url = reverse('admin:core_userprofile_change', args=[profile.pk])
        data = dict(user=self.member.pk, role='researcher', ai_call_slots_override=9,
                    concurrency_limit=7, quota_projects=500, is_approved='on')
        response = self.client.post(url, data)
        self.assertIn('ai_call_slots_override', response.context['adminform'].form.errors)
        data['ai_call_slots_override'] = 5
        self.assertEqual(self.client.post(url, data).status_code, 302)
        saved = type(profile).objects.get(pk=profile.pk)
        self.assertEqual((saved.role, saved.ai_call_slots_override), ('researcher', 5))
        self.assertEqual(saved.concurrency_limit, profile.concurrency_limit)
        self.assertEqual(saved.quota_projects, profile.quota_projects)

    def test_staff_without_change_permissions_has_no_mutating_actions(self):
        self.member.is_staff = True
        request = RequestFactory().get('/admin/')
        request.user = self.member
        for model, manager in admin.site._registry.items():
            if model._meta.app_label in ('core', 'feedback', 'auth', 'account'):
                with self.subTest(model=model.__name__):
                    self.assertFalse(manager.get_actions(request))
                    self.assertFalse(manager.has_add_permission(request))

    def test_plan_publish_then_read_only(self):
        version = PlanPriceVersion.objects.filter(status='published').first()
        version.pk = None
        version.version = 'admin-draft'
        version.status = 'draft'
        version.save()
        url = reverse('admin:core_planpriceversion_changelist')
        data = {'action': 'publish_selected_versions', '_selected_action': version.pk}
        self.assertEqual(self.client.post(url, data).status_code, 200)
        self.assertEqual(self.client.post(url, dict(data, confirm_publish='yes')).status_code, 302)
        version.refresh_from_db()
        self.assertEqual(version.status, 'published')
        detail = reverse('admin:core_planpriceversion_change', args=[version.pk])
        self.assertNotContains(self.client.get(detail), 'name="_save"')
        self.assertEqual(self.client.post(detail, {}).status_code, 403)

    @patch('core.payments.admin.reconcile')
    def test_order_action_remains_available_without_direct_edit(self, reconcile):
        order = PaymentOrder.objects.create(user=self.member, request_key='test', product_snapshot={},
                                            amount=1, expires_at=timezone.now())
        reconcile.return_value = order
        detail = reverse('admin:core_paymentorder_change', args=[order.pk])
        self.assertEqual(self.client.post(detail, {}).status_code, 403)
        url = reverse('admin:core_paymentorder_changelist')
        self.assertEqual(self.client.post(url, {
            'action': 'check_payment', '_selected_action': order.pk,
        }).status_code, 302)
        reconcile.assert_called_once_with(order)

    def test_feedback_actions(self):
        item = UserFeedback.objects.create(user=self.member, reporter_user_id=self.member.pk,
                                           reporter_username=self.member.username, client_request_id=uuid4())
        url = reverse('admin:feedback_userfeedback_changelist')
        for status in ('resolved', 'reviewing', 'rejected'):
            response = self.client.post(url, {'action': 'mark_' + status, '_selected_action': item.pk})
            self.assertEqual(response.status_code, 302)
            item.refresh_from_db()
            self.assertEqual(item.status, status)
            self.assertEqual(item.resolved_by, None if status == 'reviewing' else self.operator)

    def test_view_only_staff_can_open_private_file_and_profile_pages(self):
        from django.contrib.auth.models import Permission
        from core.models import DataFile, Project, ServiceContactSetting

        self.member.is_staff = True
        self.member.save(update_fields=['is_staff'])
        project = Project.objects.create(owner=self.member, name='Test')
        document = DataFile.objects.create(project=project, filename='test.pdf', file='sample.pdf', file_size=5)
        contact, _ = ServiceContactSetting.objects.update_or_create(pk=1, defaults={'wechat_qr': 'sample.png'})
        self.member.user_permissions.add(*Permission.objects.filter(
            content_type__app_label='core',
            codename__in=['view_userprofile', 'view_datafile', 'view_servicecontactsetting'],
        ))
        self.client.force_login(self.member)
        for obj in (document, contact, self.member.profile):
            with self.subTest(model=obj._meta.model_name):
                url = reverse(f'admin:core_{obj._meta.model_name}_change', args=[obj.pk])
                response = self.client.get(url)
                self.assertNotContains(response, 'name="_save"')
                if obj is document:
                    self.assertContains(response, reverse('file-download', args=[document.pk]))
                elif obj is contact:
                    self.assertContains(response, reverse('billing_service_contact_qr'))
                self.assertEqual(self.client.post(url, {}).status_code, 403)

    def test_addon_publish_and_revoke(self):
        from core.models_billing import AddonProductVersion

        item = AddonProductVersion.objects.filter(status='published').first()
        item.pk = None
        item.version = 'test-addon-draft'
        item.status = 'draft'
        item.save()
        url = reverse('admin:core_addonproductversion_changelist')
        for action, status in [('publish_selected_versions', 'published'), ('revoke_selected_versions', 'revoked')]:
            response = self.client.post(url, {
                'action': action, '_selected_action': item.pk, 'confirm_publish': 'yes',
            })
            self.assertEqual(response.status_code, 302)
            item.refresh_from_db()
            self.assertEqual(item.status, status)

    def test_ban_then_unban(self):
        for action, banned in [('ban_accounts', True), ('unban_accounts', False)]:
            response = self.client.post(reverse('admin:auth_user_changelist'), {
                'action': action, '_selected_action': self.member.pk, 'confirmed': 'yes', 'reason': 'test',
            })
            self.assertEqual(response.status_code, 302)
            self.member.profile.refresh_from_db()
            self.assertEqual(self.member.profile.is_banned, banned)

    def test_rate_publication_includes_same_version_only(self):
        from core.models_billing import ModelBillingRate

        ids = list(ModelBillingRate.objects.filter(status='published').values_list('pk', flat=True)[:3])
        ModelBillingRate.objects.filter(pk__in=ids[:2]).update(status='draft', version='test-group')
        ModelBillingRate.objects.filter(pk=ids[2]).update(status='draft', version='other-group')
        url = reverse('admin:core_modelbillingrate_changelist')
        response = self.client.post(url, {
            'action': 'publish_selected_versions', '_selected_action': ids[0], 'confirm_publish': 'yes',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ModelBillingRate.objects.filter(version='test-group', status='published').count(), 2)
        self.assertEqual(ModelBillingRate.objects.get(pk=ids[2]).status, 'draft')
