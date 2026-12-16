"""Server-priced checkout and atomic, idempotent payment fulfillment."""
import secrets
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from core.models_billing import PlanPriceVersion, AddonProductVersion, RechargeCode
from core.payments.models import PaymentOrder
from core.payments.alipay import PaymentError, ensure_configured, call


@transaction.atomic
def create_order(user, kind, version_id, request_key):
    ensure_configured()
    from core.operations.services import assert_accepting_new_work
    try:
        assert_accepting_new_work()
    except RuntimeError as exc:
        raise PaymentError(str(exc)) from exc
    if not settings.PLAN_BILLING_ENABLED or not settings.CREDIT_BATCH_LEDGER_ENABLED:
        raise PaymentError('套餐和积分批次账本必须启用后才能购买')
    user = get_user_model().objects.select_for_update().get(pk=user.pk)
    if not user.is_active or getattr(user.profile, 'is_banned', False):
        raise PaymentError('当前账户无法购买')
    if user.is_superuser or user.profile.role == 'admin':
        raise PaymentError('管理员无需购买套餐权益，请使用普通账号')
    old = PaymentOrder.objects.filter(user=user, request_key=request_key).first()
    if old:
        if (kind == 'plan' and old.plan_version_id == version_id) or (kind == 'addon' and old.addon_version_id == version_id):
            return old
        raise PaymentError('该请求标识已用于其他商品')
    now = timezone.now()
    if PaymentOrder.objects.filter(user=user, created_at__gte=now-timedelta(minutes=10)).count() >= 10:
        raise PaymentError('创建订单过于频繁，请稍后再试')
    if kind == 'plan':
        version = PlanPriceVersion.objects.select_related('plan').filter(pk=version_id, status='published', is_listed=True, plan__is_active=True).first()
        if not version or (version.effective_from and now < version.effective_from) or (version.effective_until and now >= version.effective_until):
            raise PaymentError('套餐已下架，请刷新商城')
        name, amount = version.plan.name, version.monthly_price_cny * version.valid_months
        relation = {'plan_version':version}
        snapshot = dict(name=name, kind=kind, version=version.version, months=version.valid_months,
            credits=version.included_credits, ai_call_slots=version.ai_call_slots, project_limit=version.project_limit, storage_limit_mb=version.storage_limit_mb)
    elif kind == 'addon':
        from core.services.billing_addon_service import eligibility
        version = AddonProductVersion.objects.select_related('product').filter(pk=version_id, status='published', product__is_active=True).first()
        if not version:
            raise PaymentError('商品已下架，请刷新商城')
        reason = eligibility(user, version)
        if reason:
            raise PaymentError(reason)
        name, amount = version.product.name, version.reference_price_cny
        relation = {'addon_version':version}
        snapshot = dict(name=name, kind=version.kind, version=version.version, months=version.valid_months,
            credits=version.credits, target_slots=version.target_slots, storage_gb=version.storage_gb)
    else:
        raise PaymentError('未知商品类型')
    if amount <= 0:
        raise PaymentError('商品金额必须大于零')
    pending = PaymentOrder.objects.filter(user=user, status='pending', expires_at__gt=now, **relation).first()
    if pending:
        return pending
    return PaymentOrder.objects.create(user=user, request_key=request_key, amount=amount,
        product_snapshot=snapshot, app_id=settings.ALIPAY_APP_ID, seller_id=settings.ALIPAY_SELLER_ID,
        expires_at=now+timedelta(minutes=20), **relation)


@transaction.atomic
def settle(number, data, *, notification=False):
    """Only callers with a verified Alipay response may enter this boundary."""
    pointer = PaymentOrder.objects.get(number=number)
    user = get_user_model().objects.select_for_update().get(pk=pointer.user_id)
    order = PaymentOrder.objects.select_for_update().get(pk=pointer.pk)
    if notification and (data.get('app_id') != order.app_id or data.get('seller_id') != order.seller_id):
        raise PaymentError('付款应用或商户不匹配')
    if order.app_id != settings.ALIPAY_APP_ID or order.seller_id != settings.ALIPAY_SELLER_ID:
        raise PaymentError('订单收款配置已变化，请联系管理员核实')
    if data.get('out_trade_no') != order.number:
        raise PaymentError('订单号不匹配')
    status = data.get('trade_status')
    if status not in ('TRADE_SUCCESS','TRADE_FINISHED','TRADE_CLOSED'):
        return order
    try:
        amount = Decimal(str(data.get('total_amount','')))
        if not amount.is_finite() or amount != order.amount:
            raise PaymentError('付款金额与订单不一致')
    except InvalidOperation as exc:
        raise PaymentError('付款金额无效') from exc
    if status == 'TRADE_CLOSED':
        # Paid/refunded trades require deliberate financial handling, never revoke rights here.
        if order.status == 'pending':
            order.status = 'closed'
            order.save(update_fields=['status'])
        return order
    trade_no = data.get('trade_no','')
    if not trade_no or len(trade_no) > 80 or (order.trade_no and order.trade_no != trade_no):
        raise PaymentError('支付宝交易号不匹配')
    if order.status == 'fulfilled':
        return order
    order.status, order.trade_no = 'paid', trade_no
    order.paid_at = order.paid_at or timezone.now()
    order.save(update_fields=['status','trade_no','paid_at'])
    try:
        with transaction.atomic():
            code = order.source_code
            if not code:
                code = RechargeCode.objects.create(code=secrets.token_hex(16).upper(), credits=0,
                    code_type='PLAN' if order.plan_version_id else 'ADDON', plan_price_version=order.plan_version,
                    addon_version=order.addon_version, valid_months=order.product_snapshot['months'],
                    batch_no='payment:'+order.number, note='支付宝支付权益凭证（系统自动兑换）')
                order.source_code = code
            if order.plan_version_id:
                from core.services.entitlement_service import redeem_plan_code
                redeem_plan_code(user,code.code)
            else:
                from core.services.billing_addon_service import redeem_addon_code
                redeem_addon_code(user,code.code)
            order.status, order.fulfilled_at, order.fulfillment_error = 'fulfilled', timezone.now(), ''
            order.save(update_fields=['source_code','status','fulfilled_at','fulfillment_error'])
    except Exception:
        # Retain paid status even if current eligibility/version prevents immediate fulfillment.
        order.refresh_from_db()
        order.fulfillment_error = '付款已确认，权益暂未到账；请联系客服处理，勿重复付款。'
        order.save(update_fields=['fulfillment_error'])
        import logging
        logging.getLogger(__name__).exception('支付宝权益发放失败 order=%s', order.number)
    return order


def reconcile(order):
    ensure_configured()
    if order.status == 'fulfilled' or order.status == 'closed':
        return order
    now = timezone.now()
    claimed = PaymentOrder.objects.filter(pk=order.pk).filter(
        Q(checked_at__isnull=True) |
        Q(checked_at__lt=now-timedelta(seconds=5))).update(checked_at=now)
    if not claimed:
        return PaymentOrder.objects.get(pk=order.pk)
    result = call('alipay.trade.query', {'out_trade_no':order.number})
    if result.get('not_found') and now >= order.expires_at:
        PaymentOrder.objects.filter(pk=order.pk,status='pending').update(status='closed')
        return PaymentOrder.objects.get(pk=order.pk)
    if result.get('trade_status') == 'WAIT_BUYER_PAY' and now >= order.expires_at:
        call('alipay.trade.close', {'out_trade_no':order.number})
        result = call('alipay.trade.query', {'out_trade_no':order.number})
    if result.get('out_trade_no'):
        return settle(order.number,result)
    return PaymentOrder.objects.get(pk=order.pk)
