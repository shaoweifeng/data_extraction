"""Alipay RSA2 page-pay, signed query and asynchronous notification boundary."""
import base64
import json
import re
from email.message import Message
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
    """Parse PEM or bare DER/Base64 without assuming the private-key container."""
    label = '应用私钥' if private else '支付宝公钥'
    value = value.strip().lstrip('\ufeff').strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1].strip()
    value = value.replace('\\r', '\r').replace('\\n', '\n').strip()
    if not value:
        raise PaymentError(f'{label}尚未配置')
    if 'CERTIFICATE' in value:
        raise PaymentError(f'{label}配置了证书；当前使用密钥模式，请填写 RSA 密钥文本')
    try:
        if '-----BEGIN' in value:
            match = re.fullmatch(r'-----BEGIN ([A-Z ]+)-----\s*(.*?)\s*-----END \1-----', value, re.S)
            allowed = ('PRIVATE KEY', 'RSA PRIVATE KEY') if private else ('PUBLIC KEY', 'RSA PUBLIC KEY')
            if not match or match[1] not in allowed:
                raise ValueError('unexpected PEM type')
            value = match[2]
        data = base64.b64decode(re.sub(r'\s+', '', value), validate=True)
        key = serialization.load_der_private_key(data, password=None) if private else serialization.load_der_public_key(data)
        if not isinstance(key, rsa.RSAPrivateKey if private else rsa.RSAPublicKey):
            raise ValueError('not RSA')
    except (ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise PaymentError(f'{label}格式无法解析：请检查密钥是否完整、类型是否正确；支持 PKCS1/PKCS8 Base64 或 PEM，文件路径应填到 PATH 配置项') from exc
    if key.key_size < 2048:
        raise PaymentError(f'{label}长度为 {key.key_size} 位；RSA2 至少需要 2048 位')
    return key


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
        content_bytes = content if isinstance(content, bytes) else content.encode('utf-8')
        public_key().verify(base64.b64decode(signature, validate=True), content_bytes, padding.PKCS1v15(), hashes.SHA256())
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
        common = parameters(method, biz)
        body = {'biz_content': common.pop('biz_content')}
        # Like the official SDK, expose charset/common parameters in the URL so
        # the gateway knows the encoding before it parses the form body.
        with requests.post(gateway(), params=common, data=body,
                headers={'Content-Type': 'application/x-www-form-urlencoded;charset=utf-8'},
                timeout=(5,15), stream=True, allow_redirects=False) as response:
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_content(8192):
                data.extend(chunk)
                if len(data) > 262144:
                    raise PaymentError('支付宝响应过大')
            text, encoding = decode_response(data, response.headers.get('Content-Type', ''))
        payload = json.loads(text)
        name = method.replace('.','_') + '_response'
        if not isinstance(payload, dict):
            raise PaymentError('支付宝响应格式无效')
        if name not in payload and 'error_response' in payload:
            name = 'error_response'
        if not isinstance(payload.get(name), dict):
            raise PaymentError('支付宝响应缺少查单结果')
        if not isinstance(payload.get('sign'), str) or not payload['sign']:
            # Only bounded protocol codes are diagnostic here; an unsigned
            # error must never become a confirmed/not-found trade result.
            codes = ', '.join(f'{key}={payload[name][key]}' for key in ('code', 'sub_code')
                if isinstance(payload[name].get(key), str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,100}', payload[name][key]))
            raise PaymentError(f'支付宝返回未签名响应（未验签{": " + codes if codes else ""}），请检查请求编码、APPID、密钥及接口权限')
        # Verify the exact JSON object bytes, without reserializing numeric/escaped values.
        marker = json.dumps(name)
        start = text.index(':', text.index(marker)) + 1
        start += len(text[start:]) - len(text[start:].lstrip())
        record, length = json.JSONDecoder().raw_decode(text[start:])
        if record != payload[name] or not verify(text[start:start+length].encode(encoding), payload['sign']):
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


def decode_response(data, content_type):
    """Strict decoding only; never replace bytes that will later be verified."""
    header = Message()
    header['content-type'] = content_type if isinstance(content_type, str) else ''
    declared = (header.get_content_charset() or '').lower()
    allowed = {'utf-8': 'utf-8', 'utf8': 'utf-8', 'gbk': 'gbk',
               'gb2312': 'gb18030', 'gb18030': 'gb18030'}
    if declared and declared not in allowed:
        raise PaymentError('支付宝响应使用不支持的字符编码')
    # Missing or incorrect charset headers occur on gateway error responses.
    # Each candidate is strict, and only a signed raw object can affect an order.
    candidates = list(dict.fromkeys([allowed.get(declared, 'utf-8'), 'utf-8', 'gb18030']))
    for encoding in candidates:
        try:
            text = data.decode(encoding)
            if text.startswith('\ufeff'):
                text = text[1:]
            return text, encoding
        except UnicodeDecodeError:
            continue
    raise PaymentError('支付宝响应字符编码无效，请稍后重试')
