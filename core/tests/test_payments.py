import base64
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings, Client
from django.utils import timezone
from rest_framework.test import APIClient
from core.models_billing import PlanPriceVersion, AddonProductVersion, RechargeCode, CreditGrantBatch
from core.payments.alipay import canonical, payment_url, PaymentError
from core.payments.models import PaymentOrder
from core.payments.services import create_order, settle, reconcile


@override_settings(PLAN_BILLING_ENABLED=True, CREDIT_BATCH_LEDGER_ENABLED=True, ACCOUNT_RATE_LIMIT_ENABLED=False,
    ALIPAY_APP_ID='2021007130674034', ALIPAY_SELLER_ID='2088000000000000', ALIPAY_APP_PRIVATE_KEY_PATH='', ALIPAY_PUBLIC_KEY_PATH='',
    ALIPAY_NOTIFY_URL='https://example.com/api/payments/alipay/notify/', ALIPAY_RETURN_URL='https://example.com/billing', ALIPAY_SANDBOX=True)
class PaymentTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.app_key = rsa.generate_private_key(public_exponent=65537,key_size=2048)
        cls.alipay_key = rsa.generate_private_key(public_exponent=65537,key_size=2048)
        cls.keys = override_settings(ALIPAY_APP_PRIVATE_KEY=cls.app_key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()).decode(),
            ALIPAY_PUBLIC_KEY=cls.alipay_key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo).decode())
        cls.keys.enable()

    @classmethod
    def tearDownClass(cls):
        cls.keys.disable()
        super().tearDownClass()

    def setUp(self):
        self.user = get_user_model().objects.create_user('buyer',password='pw')
        self.other = get_user_model().objects.create_user('other',password='pw')
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.plan = PlanPriceVersion.objects.filter(plan__code='LITE',status='published',is_listed=True).first()
        self.addon = AddonProductVersion.objects.filter(product__code='TRIAL_5K').order_by('-created_at', '-pk').first()

    def order(self,kind='addon',key='request-key-123456'):
        return create_order(self.user,kind,self.plan.pk if kind=='plan' else self.addon.pk,key)

    def receipt(self,order,**changes):
        return dict(dict(out_trade_no=order.number,trade_no='20261203000001',trade_status='TRADE_SUCCESS',
            total_amount=str(order.amount),app_id=order.app_id,seller_id=order.seller_id),**changes)

    def sign(self,data):
        data = dict(data,sign_type='RSA2')
        data['sign'] = base64.b64encode(self.alipay_key.sign(canonical(data).encode(),padding.PKCS1v15(),hashes.SHA256())).decode()
        return data

    def test_server_pricing_ignores_client_amount_and_reuses_pending_order(self):
        response = self.client.post('/api/payments/orders/',{'kind':'addon','version_id':self.addon.pk,'amount':'0.01'},format='json',HTTP_IDEMPOTENCY_KEY='request-key-123456')
        self.assertEqual(response.status_code,201,response.data)
        self.assertEqual(response.data['amount'],'49.00')
        order = PaymentOrder.objects.get()
        self.assertEqual(self.order(key='different-key-12345').pk,order.pk)
        self.assertEqual(self.order().pk,order.pk)
        with self.assertRaises(PaymentError):
            create_order(self.user,'plan',self.plan.pk,'request-key-123456')

    def test_page_pay_url_is_rsa2_signed_with_exact_server_amount(self):
        order = self.order()
        params = {k:v[0] for k,v in parse_qs(urlsplit(payment_url(order)).query).items()}
        signature = base64.b64decode(params.pop('sign'))
        content = '&'.join(f'{k}={v}' for k,v in sorted(params.items()))
        self.app_key.public_key().verify(signature,content.encode(),padding.PKCS1v15(),hashes.SHA256())
        self.assertEqual(params['method'],'alipay.trade.page.pay')
        self.assertIn('49.00',params['biz_content'])
        self.assertEqual(params['sign_type'],'RSA2')

    def test_unlisted_plan_cannot_be_purchased(self):
        for legacy in PlanPriceVersion.objects.filter(plan__code='LITE', is_listed=False):
            with self.assertRaises(PaymentError):
                create_order(self.user, 'plan', legacy.pk, 'legacy-order-123456')

    def test_new_plan_orders_use_reduced_prices(self):
        for code, price in [('LITE', 199), ('PLUS', 399), ('PRO', 699)]:
            version = PlanPriceVersion.objects.get(plan__code=code, is_listed=True, status='published')
            order = create_order(self.user, 'plan', version.pk, f'new-price-order-{code}')
            self.assertEqual(order.amount, price)

    def test_new_credit_pack_orders_use_all_four_reduced_prices(self):
        from core.models_billing import UserPlanEntitlement
        UserPlanEntitlement.objects.create(user=self.user, price_version=self.plan,
            status='active', starts_at=timezone.now()-timedelta(days=1),
            expires_at=timezone.now()+timedelta(days=20))
        for code, amount, credits in [('TRIAL_5K', 49, 5000), ('CREDIT_10K', 79, 10000),
                                      ('CREDIT_50K', 299, 50000), ('CREDIT_100K', 499, 100000)]:
            version = AddonProductVersion.objects.get(version=f'{code.lower()}-2026-12-17')
            order = create_order(self.user, 'addon', version.pk, f'new-credit-price-{code}')
            self.assertEqual(order.amount, amount)
            self.assertEqual(order.product_snapshot['credits'], credits)

    def test_old_credit_version_cannot_create_a_new_order_but_paid_order_settles(self):
        old = AddonProductVersion.objects.get(version='trial_5k-2026-10-26')
        with self.assertRaises(PaymentError):
            create_order(self.user, 'addon', old.pk, 'old-addon-new-order-123')
        order = self.order()
        PaymentOrder.objects.filter(pk=order.pk).update(
            addon_version=old, amount=old.reference_price_cny,
            product_snapshot={**order.product_snapshot, 'version': old.version})
        order.refresh_from_db()
        for _ in range(2):
            response = self.client.post('/api/payments/alipay/notify/', self.sign(self.receipt(order)))
            self.assertEqual(response.content, b'success')
        self.assertEqual(CreditGrantBatch.objects.filter(addon_version=old).count(), 1)
        self.assertEqual(CreditGrantBatch.objects.get(addon_version=old).granted_amount, 5000)

    def test_storage_payment_settles_once_without_credits(self):
        from core.services.entitlement_service import resolve_user_entitlements
        self.addon = AddonProductVersion.objects.get(product__code='STORAGE_5G')
        before = resolve_user_entitlements(self.user)
        order = self.order()
        self.assertEqual(order.amount, 50)
        self.assertEqual(order.product_snapshot['storage_gb'], 5)
        receipt = self.sign(self.receipt(order))
        for _ in range(2):
            self.assertEqual(self.client.post('/api/payments/alipay/notify/', receipt).content, b'success')
        self.assertEqual(self.user.storage_grants.count(), 1)
        self.assertEqual(resolve_user_entitlements(self.user).storage_limit_mb, before.storage_limit_mb + 5120)
        self.assertFalse(CreditGrantBatch.objects.filter(addon_version=self.addon).exists())

    def test_signed_notification_grants_credits_once(self):
        order = self.order()
        initial = self.user.credit_account.balance
        data = self.sign(self.receipt(order))
        client = Client(enforce_csrf_checks=True)
        for _ in range(2):
            response = client.post('/api/payments/alipay/notify/',data)
            self.assertEqual(response.content,b'success')
        order.refresh_from_db()
        self.assertEqual(order.status,'fulfilled')
        self.user.credit_account.refresh_from_db()
        self.assertEqual(self.user.credit_account.balance,initial+5000)
        self.assertTrue(order.source_code.is_used)
        self.assertEqual(CreditGrantBatch.objects.filter(addon_version=self.addon).count(),1)

    def test_plan_payment_uses_existing_entitlement_rules(self):
        order = self.order('plan')
        result = settle(order.number,self.receipt(order),notification=True)
        self.assertEqual(result.status,'fulfilled')
        self.assertTrue(self.user.plan_entitlements.exists())

    def test_tampering_identity_amount_or_signature_never_grants(self):
        order = self.order()
        for changes in ({'total_amount':'0.01'},{'total_amount':'NaN'},{'seller_id':'wrong'},{'app_id':'wrong'}):
            data = self.sign(self.receipt(order,**changes))
            self.assertEqual(self.client.post('/api/payments/alipay/notify/',data).status_code,400)
        data = self.sign(self.receipt(order)); data['total_amount']='0.01'
        self.assertEqual(self.client.post('/api/payments/alipay/notify/',data).status_code,400)
        order.refresh_from_db()
        self.assertEqual(order.status,'pending')
        self.assertFalse(RechargeCode.objects.exists())

    def test_no_client_success_flag_can_fulfill_and_other_users_cannot_query(self):
        order = self.order()
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.post(f'/api/payments/orders/{order.number}/check/').status_code,404)
        self.assertEqual(self.client.get('/api/payments/orders/').data['results'],[])

    def test_subscription_gating_and_unpublished_products_are_rejected(self):
        version = AddonProductVersion.objects.filter(product__code='CREDIT_50K').order_by('-created_at', '-pk').first()
        with self.assertRaises(PaymentError):
            create_order(self.user,'addon',version.pk,'request-key-123456')
        AddonProductVersion.objects.filter(pk=self.addon.pk).update(status='revoked')
        with self.assertRaises(PaymentError): self.order()

    def test_paid_failure_is_preserved_and_retry_does_not_double_issue(self):
        order = self.order()
        with patch('core.services.billing_addon_service.redeem_addon_code',side_effect=ValueError('temporary')):
            with self.assertLogs('core.payments.services',level='ERROR'):
                result = settle(order.number,self.receipt(order),notification=True)
        self.assertEqual(result.status,'paid')
        self.assertTrue(result.fulfillment_error)
        self.assertFalse(RechargeCode.objects.exists())
        self.assertEqual(settle(order.number,self.receipt(order),notification=True).status,'fulfilled')
        self.assertEqual(RechargeCode.objects.count(),1)

    def test_query_uses_verified_adapter_and_is_throttled(self):
        order = self.order()
        with patch('core.payments.services.call',return_value=self.receipt(order)) as call:
            self.assertEqual(reconcile(order).status,'fulfilled')
            order.refresh_from_db()
            reconcile(order)
        self.assertEqual(call.call_count,1)

    def test_expired_uncreated_trade_closes_only_after_signed_query(self):
        order = self.order()
        PaymentOrder.objects.filter(pk=order.pk).update(expires_at=timezone.now()-timedelta(minutes=1))
        order.refresh_from_db()
        with patch('core.payments.services.call',return_value={'trade_status':'WAIT_BUYER_PAY','not_found':True}):
            self.assertEqual(reconcile(order).status,'closed')
        # A verified delayed receipt is still honored; local closure cannot discard real money.
        self.assertEqual(settle(order.number,self.receipt(order),notification=True).status,'fulfilled')

    def test_gateway_response_is_verified_before_business_fields_are_used(self):
        import json
        from unittest.mock import MagicMock
        from core.payments.alipay import call
        raw = '{"code":"10000","out_trade_no":"MFtest","trade_status":"WAIT_BUYER_PAY","total_amount":"99.00"}'
        sign = base64.b64encode(self.alipay_key.sign(raw.encode(),padding.PKCS1v15(),hashes.SHA256())).decode()
        response = MagicMock()
        response.__enter__.return_value = response
        response.iter_content.return_value = [('{"alipay_trade_query_response":'+raw+',"sign":'+json.dumps(sign)+'}').encode()]
        with patch('core.payments.alipay.requests.post',return_value=response):
            self.assertEqual(call('alipay.trade.query',{'out_trade_no':'MFtest'})['total_amount'],'99.00')
        response.iter_content.return_value = [('{"alipay_trade_query_response":'+raw.replace('99.00','0.01')+',"sign":'+json.dumps(sign)+'}').encode()]
        with patch('core.payments.alipay.requests.post',return_value=response):
            with self.assertRaisesMessage(PaymentError,'验签失败'):
                call('alipay.trade.query',{'out_trade_no':'MFtest'})

    def query_response(self, raw, *, encoding='utf-8', content_type='', signed=True):
        import json
        from unittest.mock import MagicMock
        signature = base64.b64encode(self.alipay_key.sign(raw.encode(encoding), padding.PKCS1v15(), hashes.SHA256())).decode()
        text = '{"alipay_trade_query_response":' + raw + (',"sign":' + json.dumps(signature) if signed else '') + '}'
        response = MagicMock()
        response.__enter__.return_value = response
        response.headers = {'Content-Type': content_type}
        data = text.encode(encoding)
        response.iter_content.return_value = [data[:135], data[135:]]
        return response

    def test_query_public_parameters_are_in_url_with_explicit_utf8_form_encoding(self):
        from core.payments.alipay import call
        raw = '{"code":"10000","out_trade_no":"MFtest","trade_status":"WAIT_BUYER_PAY"}'
        with patch('core.payments.alipay.requests.post', return_value=self.query_response(raw)) as post:
            call('alipay.trade.query', {'out_trade_no': 'MFtest'})
        args = post.call_args.kwargs
        self.assertEqual(args['params']['charset'], 'utf-8')
        self.assertEqual(args['headers']['Content-Type'], 'application/x-www-form-urlencoded;charset=utf-8')
        self.assertEqual(set(args['data']), {'biz_content'})
        signed = {**args['params'], **args['data']}
        signature = base64.b64decode(signed.pop('sign'))
        original = '&'.join(f'{key}={value}' for key, value in sorted(signed.items()) if value != '')
        self.app_key.public_key().verify(signature, original.encode(), padding.PKCS1v15(), hashes.SHA256())

    def test_chinese_query_responses_preserve_the_original_signature_bytes(self):
        from core.payments.alipay import call
        raw = '{"code":"10000","out_trade_no":"MFtest","trade_status":"WAIT_BUYER_PAY","buyer_logon_id":"测试买家"}'
        for encoding, header in [('utf-8', 'application/json;charset=UTF-8'),
                ('gbk', 'application/json; charset=GBK'), ('gb18030', 'application/json;charset=GB18030'),
                ('gbk', ''), ('gbk', 'application/json;charset=UTF-8')]:
            with self.subTest(encoding=encoding, header=header):
                with patch('core.payments.alipay.requests.post', return_value=self.query_response(raw, encoding=encoding, content_type=header)):
                    self.assertEqual(call('alipay.trade.query', {'out_trade_no': 'MFtest'})['buyer_logon_id'], '测试买家')

    def test_non_utf8_response_does_not_bypass_signature_or_fulfill_orders(self):
        from core.payments.alipay import call
        raw = '{"code":"10000","out_trade_no":"MFtest","trade_status":"TRADE_SUCCESS","buyer_logon_id":"测试买家"}'
        response = self.query_response(raw, encoding='gbk')
        data = b''.join(response.iter_content.return_value).replace(b'MFtest', b'MFevil')
        response.iter_content.return_value = [data]
        with patch('core.payments.alipay.requests.post', return_value=response):
            with self.assertRaisesMessage(PaymentError, '验签失败'):
                call('alipay.trade.query', {'out_trade_no': 'MFtest'})
        response = self.query_response(raw, encoding='gbk', signed=False)
        with patch('core.payments.alipay.requests.post', return_value=response):
            with self.assertRaisesMessage(PaymentError, '未签名'):
                call('alipay.trade.query', {'out_trade_no': 'MFtest'})
        self.assertFalse(PaymentOrder.objects.exists())

    def test_unsigned_gbk_gateway_error_has_actionable_diagnostic(self):
        from core.payments.alipay import call
        from unittest.mock import MagicMock
        response = MagicMock()
        response.__enter__.return_value = response
        response.headers = {'Content-Type': 'text/html;charset=GBK'}
        response.iter_content.return_value = ['{"error_response":{"code":"40002","msg":"参数无效","sub_msg":"字符编码错误"}}'.encode('gbk')]
        with patch('core.payments.alipay.requests.post', return_value=response):
            with self.assertRaisesMessage(PaymentError, '未签名响应（未验签: code=40002）'):
                call('alipay.trade.query', {'out_trade_no': 'MFtest'})

    def test_signed_gbk_query_fulfills_actual_order_only_once(self):
        import json
        order = self.order()
        initial = self.user.credit_account.balance
        raw = json.dumps({'code': '10000', **self.receipt(order), 'buyer_logon_id': '测试买家'}, ensure_ascii=False)
        with patch('core.payments.alipay.requests.post', return_value=self.query_response(raw, encoding='gbk')) as post:
            paid = reconcile(order)
            self.assertEqual(paid.status, 'fulfilled')
            self.assertEqual(reconcile(paid).status, 'fulfilled')
        post.assert_called_once()
        self.user.credit_account.refresh_from_db()
        self.assertEqual(self.user.credit_account.balance, initial+5000)
        self.assertEqual(CreditGrantBatch.objects.filter(addon_version=self.addon).count(), 1)

    def test_gbk_response_with_wrong_amount_cannot_fulfill_actual_order(self):
        import json
        order = self.order()
        initial = self.user.credit_account.balance
        raw = json.dumps({'code': '10000', **self.receipt(order, total_amount='0.01'), 'buyer_logon_id': '测试买家'}, ensure_ascii=False)
        with patch('core.payments.alipay.requests.post', return_value=self.query_response(raw, encoding='gbk')):
            with self.assertRaises(PaymentError):
                reconcile(order)
        order.refresh_from_db()
        self.assertEqual(order.status, 'pending')
        self.user.credit_account.refresh_from_db()
        self.assertEqual(self.user.credit_account.balance, initial)
        self.assertFalse(CreditGrantBatch.objects.filter(addon_version=self.addon).exists())

    def test_unsupported_or_broken_response_never_yields_a_trade(self):
        from core.payments.alipay import call
        for content_type, data in [('application/json;charset=unknown-codec', b'{}'),
                ('application/json', b'\xff'), ('text/html', b'<html>gateway error</html>')]:
            response = self.query_response('{"code":"10000"}')
            response.headers['Content-Type'] = content_type
            response.iter_content.return_value = [data]
            with self.subTest(content_type=content_type, data=data):
                with patch('core.payments.alipay.requests.post', return_value=response):
                    with self.assertRaises(PaymentError):
                        call('alipay.trade.query', {'out_trade_no': 'MFtest'})

    def test_notification_still_processes_during_maintenance(self):
        order = self.order()
        with patch('core.operations.middleware.get_system_state',return_value={'mode':'maintenance','message':'维护'}):
            response = Client(enforce_csrf_checks=True).post('/api/payments/alipay/notify/', self.sign(self.receipt(order)))
        self.assertEqual(response.content,b'success')

    @override_settings(ALIPAY_SELLER_ID='')
    def test_missing_configuration_is_explicit(self):
        response = self.client.post('/api/payments/orders/',{'kind':'addon','version_id':self.addon.pk},format='json',HTTP_IDEMPOTENCY_KEY='request-key-123456')
        self.assertEqual(response.status_code,400)
        self.assertIn('尚未配置',response.data['error'])


class PaymentReconciliationTaskTests(TestCase):
    def test_periodic_reconciliation_orders_unchecked_first_and_caps_batch_without_real_calls(self):
        from datetime import timedelta
        from core.payments.tasks import reconcile_orders
        user=get_user_model().objects.create_user('payment-periodic-test')
        now=timezone.now()
        rows=[]
        for i in range(23):
            rows.append(PaymentOrder.objects.create(user=user,request_key=f'periodic-{i}',
                product_snapshot={},amount='0.01',app_id='test-app',seller_id='test-seller',
                expires_at=now+timedelta(hours=1),status='paid' if i%2 else 'pending',
                checked_at=None if i>=3 else now))
        with patch('core.payments.tasks.ensure_configured'), patch('core.payments.tasks.reconcile') as reconcile:
            result=reconcile_orders.run()
        self.assertEqual(result,{'checked':20,'configured':True})
        self.assertEqual([call.args[0].pk for call in reconcile.call_args_list],[row.pk for row in rows[3:]])


class AlipayKeyFormatTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.key = rsa.generate_private_key(public_exponent=65537,key_size=2048)

    def test_pkcs1_and_pkcs8_private_formats_parse_same_key(self):
        from core.payments.alipay import _key
        for kind in (serialization.PrivateFormat.PKCS8,serialization.PrivateFormat.TraditionalOpenSSL):
            pem = self.key.private_bytes(serialization.Encoding.PEM,kind,serialization.NoEncryption()).decode()
            der = self.key.private_bytes(serialization.Encoding.DER,kind,serialization.NoEncryption())
            for value in (pem,base64.b64encode(der).decode(),pem.replace('\n','\\n'),pem.replace('\n',''), '\ufeff'+pem,"'"+pem+"'"):
                with self.subTest(format=kind,variant=len(value)):
                    self.assertEqual(_key(value,True).private_numbers(),self.key.private_numbers())

    def test_public_spki_and_pkcs1_formats(self):
        from core.payments.alipay import _key
        for kind in (serialization.PublicFormat.SubjectPublicKeyInfo,serialization.PublicFormat.PKCS1):
            raw = self.key.public_key().public_bytes(serialization.Encoding.DER,kind)
            pem = self.key.public_key().public_bytes(serialization.Encoding.PEM,kind).decode()
            for value in (base64.b64encode(raw).decode(),pem,pem.replace('\n','\\r\\n')):
                self.assertEqual(_key(value).public_numbers(),self.key.public_key().public_numbers())

    def test_invalid_private_key_and_certificate_have_safe_named_errors(self):
        from core.payments.alipay import _key
        with self.assertRaisesMessage(PaymentError,'应用私钥格式无法解析') as caught:
            _key('SECRET-INVALID-KEY',True)
        self.assertNotIn('SECRET-INVALID',str(caught.exception))
        with self.assertRaisesMessage(PaymentError,'支付宝公钥配置了证书'):
            _key('-----BEGIN CERTIFICATE-----\nexample\n-----END CERTIFICATE-----')
        pem = self.key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo).decode()
        with self.assertRaisesMessage(PaymentError,'应用私钥格式无法解析'):
            _key(pem,True)

    def test_short_rsa_still_rejected_with_specific_length(self):
        from core.payments.alipay import _key
        key = rsa.generate_private_key(public_exponent=65537,key_size=1024)
        raw = base64.b64encode(key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).decode()
        with self.assertRaisesMessage(PaymentError,'长度为 1024 位'):
            _key(raw)
