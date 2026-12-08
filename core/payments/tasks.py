"""Recheck pending/paid orders when notifications or browsers are interrupted."""
import logging
from celery import shared_task
from core.payments.models import PaymentOrder
from core.payments.alipay import ensure_configured, PaymentError
from core.payments.services import reconcile


@shared_task(name='core.payments.reconcile_orders')
def reconcile_orders():
    try:
        ensure_configured()
    except PaymentError:
        return {'checked':0, 'configured':False}
    count = 0
    from django.db.models import F
    for order in PaymentOrder.objects.filter(status__in=('pending','paid')).order_by(F('checked_at').asc(nulls_first=True), 'pk')[:20]:
        try:
            reconcile(order)
            count += 1
        except Exception:
            logging.getLogger(__name__).exception('支付宝订单补偿查单失败 order=%s', order.number)
    return {'checked':count, 'configured':True}
