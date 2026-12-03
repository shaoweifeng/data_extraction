"""Durable payment orders; amounts and purchased versions are server-owned."""
import uuid
from django.conf import settings
from django.db import models


def order_number():
    return 'MF' + uuid.uuid4().hex


class PaymentOrder(models.Model):
    number = models.CharField('订单号', max_length=40, unique=True, default=order_number, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, verbose_name='购买用户')
    request_key = models.CharField('幂等键', max_length=64)
    plan_version = models.ForeignKey('core.PlanPriceVersion', null=True, on_delete=models.PROTECT, verbose_name='套餐版本')
    addon_version = models.ForeignKey('core.AddonProductVersion', null=True, on_delete=models.PROTECT, verbose_name='加购版本')
    product_snapshot = models.JSONField('商品快照')
    amount = models.DecimalField('金额（元）', max_digits=10, decimal_places=2)
    app_id = models.CharField('支付宝应用', max_length=32)
    seller_id = models.CharField('收款商户', max_length=32)
    status = models.CharField('状态', max_length=20, default='pending', choices=[('pending','待付款'), ('paid','已付款待发放'), ('fulfilled','已到账'), ('closed','已关闭')])
    trade_no = models.CharField('支付宝交易号', max_length=80, null=True, blank=True, unique=True)
    source_code = models.OneToOneField('core.RechargeCode', null=True, blank=True, on_delete=models.PROTECT, verbose_name='内部权益凭证')
    fulfillment_error = models.CharField('权益发放异常', max_length=255, blank=True)
    created_at = models.DateTimeField('创建时间', auto_now_add=True)
    expires_at = models.DateTimeField('付款截止时间')
    paid_at = models.DateTimeField('确认付款时间', null=True, blank=True)
    fulfilled_at = models.DateTimeField('到账时间', null=True, blank=True)
    checked_at = models.DateTimeField('最后查单时间', null=True, blank=True)

    class Meta:
        app_label = 'core'
        db_table = 'plat_payment_order'
        verbose_name = '支付宝订单'
        verbose_name_plural = verbose_name
        constraints = [models.UniqueConstraint(fields=['user','request_key'], name='payment_user_request_unique')]
        indexes = [models.Index(fields=['status','created_at'], name='payment_status_created_idx')]
