"""Alipay RSA2 page-pay, signed query and asynchronous notification boundary."""
import base64
import json
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo
import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.conf import settings


class PaymentError(ValueError):
    pass


def _key(value, private=False):
    value = value.replace('\\n', '\n').strip()
    if not value:
        raise PaymentError('支付宝密钥尚未配置')
    if '-----BEGIN' not in value:
        kind = 'PRIVATE KEY' if private else 'PUBLIC KEY'
        value = f'-----BEGIN {kind}-----\n{value}\n-----END {kind}-----'
    try:
        key = serialization.load_pem_private_key(value.encode(), password=None) if private else serialization.load_pem_public_key(value.encode())
        if not isinstance(key, (rsa.RSAPrivateKey if private else rsa.RSAPublicKey)) or key.key_size < 2048:
            raise ValueError()
        return key
    except (ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise PaymentError('支付宝 RSA2 密钥格式无效（需至少 2048 位）') from exc


def private_key():
    value = settings.ALIPAY_APP_PRIVATE_KEY
    if settings.ALIPAY_APP_PRIVATE_KEY_PATH:
        try:
            value = Path(settings.ALIPAY_APP_PRIVATE_KEY_PATH).read_text()
        except OSError as exc:
            raise PaymentError('应用私钥文件无法读取') from exc
    return _key(value, True)


def public_key():
    value = settings.ALIPAY_PUBLIC_KEY
    if settings.ALIPAY_PUBLIC_KEY_PATH:
        try:
            value = Path(settings.ALIPAY_PUBLIC_KEY_PATH).read_text()
        except OSError as exc:
            raise PaymentError('支付宝公钥文件无法读取') from exc
    return _key(value)


def ensure_configured():
    from urllib.parse import urlsplit
    if not settings.ALIPAY_APP_ID or not settings.ALIPAY_SELLER_ID:
        raise PaymentError('支付宝 APPID 或商户 PID 尚未配置')
    for value in (settings.ALIPAY_NOTIFY_URL, settings.ALIPAY_RETURN_URL):
        parsed = urlsplit(value)
        if parsed.scheme not in ('https','http') or not parsed.hostname or parsed.hostname in ('localhost','127.0.0.1') or parsed.username or parsed.password:
            raise PaymentError('请配置公网可访问的支付宝通知和返回地址')
    private_key()
    public_key()


def canonical(params):
    return '&'.join(f'{key}={value}' for key,value in sorted(params.items()) if key not in ('sign','sign_type') and value != '')


def verify(content, signature):
    try:
        public_key().verify(base64.b64decode(signature, validate=True), content.encode('utf-8'), padding.PKCS1v15(), hashes.SHA256())
        return True
    except PaymentError:
        raise
    except Exception:
        return False


def gateway():
    return 'https://openapi-sandbox.dl.alipaydev.com/gateway.do' if settings.ALIPAY_SANDBOX else 'https://openapi.alipay.com/gateway.do'


def parameters(method, biz, **extra):
    params = dict(app_id=settings.ALIPAY_APP_ID, method=method, charset='utf-8', sign_type='RSA2',
        timestamp=datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M:%S'), version='1.0',
        biz_content=json.dumps(biz, ensure_ascii=False, separators=(',',':')), **extra)
    # Request signing includes sign_type; notification signing excludes it.
    content = '&'.join(f'{key}={value}' for key,value in sorted(params.items()) if value != '')
    params['sign'] = base64.b64encode(private_key().sign(content.encode(), padding.PKCS1v15(), hashes.SHA256())).decode()
    return params


def payment_url(order):
    return gateway() + '?' + urlencode(parameters('alipay.trade.page.pay', {
        'out_trade_no': order.number, 'total_amount': str(order.amount),
        'subject': 'MetaFlow ' + order.product_snapshot['name'], 'product_code': 'FAST_INSTANT_TRADE_PAY',
        'time_expire': order.expires_at.astimezone(ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M:%S'),
    }, notify_url=settings.ALIPAY_NOTIFY_URL, return_url=settings.ALIPAY_RETURN_URL))


def call(method, biz):
    ensure_configured()
    try:
        with requests.post(gateway(), data=parameters(method,biz), timeout=(5,15), stream=True, allow_redirects=False) as response:
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_content(8192):
                data.extend(chunk)
                if len(data) > 262144:
                    raise PaymentError('支付宝响应过大')
            text = data.decode('utf-8')
        payload = json.loads(text)
        name = method.replace('.','_') + '_response'
        # Verify the exact JSON object bytes, without reserializing numeric/escaped values.
        marker = json.dumps(name)
        start = text.index(':', text.index(marker)) + 1
        start += len(text[start:]) - len(text[start:].lstrip())
        record, length = json.JSONDecoder().raw_decode(text[start:])
        if not verify(text[start:start+length], payload.get('sign','')):
            raise PaymentError('支付宝响应验签失败')
        if record.get('code') != '10000':
            if record.get('sub_code') == 'ACQ.TRADE_NOT_EXIST':
                return {'trade_status':'WAIT_BUYER_PAY', 'not_found':True}
            raise PaymentError('支付宝暂未确认交易，请稍后重试')
        return record
    except PaymentError:
        raise
    except (requests.RequestException, ValueError, KeyError) as exc:
        raise PaymentError('支付宝查单暂时不可用，请稍后重试') from exc
