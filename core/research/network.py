"""Distributed upstream pacing and HTTP reads bounded by time and bytes."""
import http.client
import io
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
    paced(url, checkpoint=checkpoint)
    target = url + '?' + urlencode(params)
    connection = response = None
    try:
        checkpoint()
        connection, response = _open_pinned(target, timeout=10, deadline=deadline,
            response_class=deadline_response(deadline, checkpoint),
            request_headers={'User-Agent': 'MetaFlow-LiteratureSearch/1.0', 'Accept': '*/*'})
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
    except (OSError, http.client.HTTPException, FulltextError, ValueError) as exc:
        raise ResearchError('检索来源连接、解析或读取失败，请重试。', code='search_network_error', status=502) from exc
    finally:
        if response:
            response.close()
        if connection:
            connection.close()
