"""Authenticated checkout; only the signature-verified callback bypasses CSRF."""
import logging
import re
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from core.payments.alipay import PaymentError, ensure_configured, payment_url, verify, canonical
from core.payments.models import PaymentOrder
from core.payments.services import create_order, reconcile, settle


def payload(order):
    from django.utils import timezone
    return dict(number=order.number, status=order.status, amount=str(order.amount), product=order.product_snapshot,
        created_at=order.created_at, expires_at=order.expires_at, paid_at=order.paid_at,
        fulfilled_at=order.fulfilled_at, message=order.fulfillment_error,
        payment_url=payment_url(order) if order.status == 'pending' and order.expires_at > timezone.now() else None)


@api_view(['GET','POST'])
@permission_classes([IsAuthenticated])
def orders(request):
    if request.method == 'GET':
        # Historical receipts remain readable when payment configuration is temporarily unavailable.
        return Response({'results':[dict(number=o.number, status=o.status, amount=str(o.amount), product=o.product_snapshot,
            created_at=o.created_at, message=o.fulfillment_error) for o in PaymentOrder.objects.filter(user=request.user).order_by('-pk')[:50]]})
    try:
        kind = request.data.get('kind')
        version_id = request.data.get('version_id')
        key = request.headers.get('Idempotency-Key','')
        if not re.fullmatch(r'[A-Za-z0-9_-]{16,64}',key) or type(version_id) is not int or version_id <= 0:
            raise PaymentError('缺少有效的商品版本或幂等请求标识')
        return Response(payload(create_order(request.user,kind,version_id,key)),status=201)
    except PaymentError as exc:
        return Response({'error':str(exc)},status=400)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def check(request, number):
    order = PaymentOrder.objects.filter(number=number,user=request.user).first()
    if not order:
        return Response({'error':'订单不存在'},status=404)
    try:
        return Response(payload(reconcile(order)))
    except PaymentError as exc:
        return Response({'error':str(exc)},status=503)


@csrf_exempt
@require_POST
def notify(request):
    try:
        if len(request.body) > 65536 or any(len(values) != 1 for _,values in request.POST.lists()):
            return HttpResponse('failure',status=400)
        data = request.POST.dict()
        if data.get('sign_type') != 'RSA2' or not verify(canonical(data),data.get('sign','')):
            return HttpResponse('failure',status=400)
        settle(data.get('out_trade_no',''),data,notification=True)
        return HttpResponse('success',content_type='text/plain')
    except (PaymentError, PaymentOrder.DoesNotExist):
        return HttpResponse('failure',status=400)
    except Exception:
        logging.getLogger(__name__).exception('支付宝通知处理失败')
        return HttpResponse('failure',status=500)
