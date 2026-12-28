"""Distributed upstream pacing and HTTP reads bounded by time and bytes."""
import http.client
import io
import ssl
import time
from urllib.parse import urlencode, urlsplit
import requests
from core.fulltext.network import _open_pinned
from core.fulltext.errors import FulltextError
from core.services.concurrency_service import _get_redis
from .errors import ResearchError

_RATE = '''
redis.replicate_commands()
local now = redis.call('TIME')
local ms = tonumber(now[1])*1000 + math.floor(tonumber(now[2])/1000)
local next_at = tonumber(redis.call('GET', KEYS[1]) or '0')
if next_at > ms then return next_at-ms end
redis.call('SET', KEYS[1], ms+400, 'PX', 2000)
return 0
'''
_ALLOWED = {'eutils.ncbi.nlm.nih.gov', 'www.ebi.ac.uk', 'id.nlm.nih.gov'}


def network_error(exc):
    """Return actionable public categories without exposing URLs or credentials."""
    causes=[]
    current=exc
    while current is not None and len(causes)<8:
        causes.append(current)
        current=current.__cause__
    for error_type,code,message in (
        (ssl.SSLCertVerificationError,'search_tls_verification_failed','检索来源 TLS 证书校验失败，请检查服务器信任证书和系统时间。'),
        (ssl.SSLError,'search_tls_error','与检索来源的 TLS 握手失败，请稍后重试或检查服务器网络。'),
        (TimeoutError,'search_network_timeout','连接或读取检索来源超时，请稍后重试。'),
        (ConnectionRefusedError,'search_connection_refused','检索来源拒绝连接，请检查服务器出站网络或稍后重试。'),
        (http.client.IncompleteRead,'search_incomplete_response','检索来源响应传输中断，已接收的内容不完整，请重试。'),
        (http.client.RemoteDisconnected,'search_connection_closed','检索来源在返回响应前关闭了连接，请稍后重试。'),
        (ConnectionResetError,'search_connection_reset','检索来源连接被重置，请稍后重试。'),
        (http.client.BadStatusLine,'search_invalid_response','检索来源返回了无效的 HTTP 响应，请稍后重试。'),
    ):
        if any(isinstance(cause,error_type) for cause in causes):
            return ResearchError(message,code=code,status=502)
    if isinstance(exc,FulltextError):
        code,message={
            'unsafe_url':('search_invalid_url','检索请求地址格式无效，请联系管理员检查。'),
            'unsafe_address':('search_unsafe_address','检索来源解析到非公网地址，连接已被拒绝。'),
            'dns_failed':('search_dns_failed','检索来源域名解析失败或超时，请检查服务器 DNS。'),
            'network_timeout':('search_network_timeout','连接检索来源超时，请稍后重试。'),
        }.get(exc.code,('search_connection_failed','无法连接检索来源，请检查服务器出站网络后重试。'))
        return ResearchError(message,code=code,status=502)
    return ResearchError('读取检索来源响应失败，请稍后重试。',code='search_read_failed',status=502)


def deadline_response(deadline, checkpoint):
    """A slow header or chunk-size line must obey the same wall-clock budget as the body."""
    class Reader:
        def __init__(self, stream, sock):
            self.stream, self.sock = stream, sock
            self.last_checkpoint = 0.0

        def check(self):
            now = time.monotonic()
            if now-self.last_checkpoint >= .5:
                checkpoint()
                self.last_checkpoint = now
            remaining = deadline-now
            if remaining <= 0:
                raise ResearchError('检索请求超过总超时。', code='search_network_timeout')
            self.sock.settimeout(min(10, remaining))

        def read1(self, size=-1):
            self.check()
            return self.stream.read1(size)

        def readline(self, limit=-1):
            value = bytearray()
            while limit < 0 or len(value) < limit:
                part = self.read1(1)
                if not part:
                    break
                value.extend(part)
                if part == b'\n':
                    break
            return bytes(value)

        def read(self, size=-1):
            value = bytearray()
            while size < 0 or len(value) < size:
                part = self.read1(65536 if size < 0 else size-len(value))
                if not part:
                    break
                value.extend(part)
            return bytes(value)

        def close(self):
            return self.stream.close()

        def flush(self):
            return self.stream.flush()

    class Response(http.client.HTTPResponse):
        def __init__(self, sock, *args, **kwargs):
            super().__init__(sock, *args, **kwargs)
            self.fp = Reader(self.fp, sock)
    return Response


def paced(url, *, checkpoint=lambda: None):
    host = urlsplit(url).hostname
    if host not in _ALLOWED:
        raise ResearchError('不支持此检索服务地址。', status=400)
    started = time.monotonic()
    while True:
        checkpoint()
        if time.monotonic()-started > 15:
            raise ResearchError('检索服务繁忙，请稍后重试。', status=503)
        try:
            delay = _get_redis().eval(_RATE, 1, f'literature-search:pace:{host}')
        except Exception as exc:
            raise ResearchError('检索限流服务不可用，请稍后重试。', code='search_limiter_unavailable', status=503) from exc
        if int(delay) <= 0:
            return
        time.sleep(min(.4, int(delay)/1000))


def bounded_get(url, params, *, checkpoint=lambda: None, max_bytes=8*1024*1024, total_deadline=None):
    """Use the shared pinned TLS/DNS implementation, with read1 to bound slow streams."""
    deadline = time.monotonic()+30
    if total_deadline is not None:
        deadline = min(deadline, total_deadline)
    original_checkpoint = checkpoint
    def checkpoint():
        if time.monotonic() >= deadline:
            raise ResearchError('检索请求超过总超时。', code='search_network_timeout')
        original_checkpoint()
    encoded = urlencode(params)
    target = url + ('&' if '?' in url else '?') + encoded
    parts = urlsplit(url)
    # Both PubMed endpoints accept form POSTs; keep queries/ID lists out of URLs
    # consistently, including short requests and partitioned searches.
    post = params.get('db') == 'pubmed' and parts.hostname == 'eutils.ncbi.nlm.nih.gov' and parts.path in (
        '/entrez/eutils/esearch.fcgi', '/entrez/eutils/efetch.fcgi')
    if post:
        target = url
    elif len(target) > 2000:
        raise ResearchError(f'检索 GET 请求地址长 {len(target)} 字符，超过 2000 字符上限；请缩短该来源的查询条件。',
                            code='search_url_too_long',status=400)
    paced(url, checkpoint=checkpoint)
    connection = response = None
    try:
        checkpoint()
        headers={'User-Agent': 'MetaFlow-LiteratureSearch/1.0', 'Accept': '*/*'}
        options={}
        if post:
            headers['Content-Type']='application/x-www-form-urlencoded; charset=UTF-8'
            options={'method':'POST','body':encoded.encode('ascii')}
        connection, response = _open_pinned(target, timeout=10, deadline=deadline,
            response_class=deadline_response(deadline, checkpoint),request_headers=headers,**options)
        status = response.status
        if status in (429, 500, 502, 503, 504):
            result = requests.Response()
            result.status_code, result._content = status, b''
            result.raise_for_status()
        if status not in (200, 400, 422):
            raise ResearchError(f'检索来源返回 HTTP {status}，请稍后重试。', code='search_http_error', status=502)
        if response.getheader('Content-Encoding', 'identity').lower() not in ('identity', ''):
            raise ResearchError('检索来源返回不支持的压缩内容。', status=502)
        size = response.getheader('Content-Length')
        if size:
            try: int(size)
            except ValueError as exc:
                raise ResearchError('检索来源返回的 Content-Length 响应头无效。',code='search_invalid_response',status=502) from exc
        if size and (int(size) < 0 or int(size) > max_bytes):
            raise ResearchError('检索响应超过字节预算。', code='search_response_too_large')
        output = io.BytesIO()
        while True:
            checkpoint()
            remaining = deadline-time.monotonic()
            if remaining <= 0:
                raise ResearchError('检索单次请求超过总超时。', code='search_network_timeout')
            sock = connection.sock or getattr(getattr(getattr(response, 'fp', None), 'raw', None), '_sock', None)
            if sock and hasattr(sock, 'settimeout'):
                sock.settimeout(min(10, remaining))
            chunk = response.read1(min(65536, max_bytes-output.tell()+1))
            if not chunk:
                break
            if output.tell()+len(chunk) > max_bytes:
                raise ResearchError('检索响应超过字节预算。', code='search_response_too_large')
            output.write(chunk)
        if size and output.tell() != int(size):
            raise ResearchError('检索响应传输不完整。', code='search_incomplete_response')
        result = requests.Response()
        result.status_code, result._content, result.encoding = status, output.getvalue(), 'utf-8'
        return result
    except requests.HTTPError:
        # HTTPError inherits OSError: preserve it for bounded upstream retries.
        raise
    except (OSError, http.client.HTTPException, FulltextError) as exc:
        raise network_error(exc) from exc
    finally:
        if response:
            response.close()
        if connection:
            connection.close()
