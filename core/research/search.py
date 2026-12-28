"""Bounded, auditable public literature searches; no claim of multi-database coverage."""
import hashlib
import json
import time
import xml.etree.ElementTree as ET

import requests
from django.db import transaction
from django.utils import timezone

from .errors import ResearchError
from .models import LiteratureRecord

def request(session, url, params):
    from .network import bounded_get
    # Explicit retries stay finite; no requests adapter can hide extra network calls.
    for attempt in range(3):
        try:
            return bounded_get(url, params, checkpoint=getattr(session, '_search_checkpoint', lambda: None),
                               max_bytes=getattr(session, '_search_max_bytes', 8*1024*1024),
                               total_deadline=getattr(session, '_search_deadline', None))
        except requests.HTTPError as exc:
            if attempt == 2:
                status=exc.response.status_code if exc.response is not None else None
                if status == 429:
                    raise ResearchError('检索来源限流（HTTP 429），已重试 3 次，请稍后再试。',code='search_upstream_rate_limited',status=503) from exc
                raise ResearchError(f'检索来源暂不可用（HTTP {status or "未知"}），已重试 3 次，请稍后再试。',code='search_upstream_unavailable',status=502) from exc
            getattr(session, '_search_checkpoint', lambda: None)()
            time.sleep(.5*(attempt+1))


def content(node, path):
    child = node.find(path)
    return ''.join(child.itertext()).strip() if child is not None else ''


def parse_pubmed(text):
    from .metadata import pubmed_record
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ResearchError('PubMed 返回的题录 XML 格式无效，请稍后重试。',code='search_invalid_xml',status=502) from exc
    if root.find('.//ERROR') is not None:
        raise ResearchError('PubMed 返回错误，请修改检索式后重试。')
    records = []
    for article in root:
        if article.tag in ('PubmedArticle', 'PubmedBookArticle'):
            record = pubmed_record(article)
            if record is not None:
                records.append(record)
    return records


def read_json(response, key=None):
    try:
        data=response.json()
    except (ValueError,TypeError) as exc:
        raise ResearchError('检索来源返回的 JSON 格式无效，请稍后重试。',code='search_invalid_json',status=502) from exc
    if not isinstance(data,dict) or (key is not None and not isinstance(data.get(key),dict)):
        raise ResearchError('检索来源响应缺少预期的数据字段，请稍后重试。',code='search_invalid_response',status=502)
    return data[key] if key is not None else data


def source_count(value):
    try:
        if isinstance(value,bool):raise ValueError()
        count=int(value)
        if count<0:raise ValueError()
        return count
    except (ValueError,TypeError,OverflowError) as exc:
        raise ResearchError('检索来源返回的文献数量缺失或无效，请稍后重试。',code='search_invalid_response',status=502) from exc


def pubmed_batches(get, query, result, all_records, limit):
    """Disjoint UID partitions avoid PubMed's per-query 9999-ID ceiling."""
    def search(expression, maximum):
        data = read_json(get('https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi',
            {'db': 'pubmed', 'term': expression, 'retmode': 'json', 'retmax': maximum,
             'sort': 'pub date'}),'esearchresult')
        if data.get('error') or data.get('errorlist'):
            raise ResearchError('PubMed 未接受检索式或分片条件。')
        return data

    def split(lo, hi, parent):
        count = source_count(parent.get('count'))
        if count <= 9999:
            ids = parent.get('idlist', [])
            if len(ids) != count:
                parent = search(f'({query}) AND {lo}:{hi}[uid]', 9999)
                ids = parent.get('idlist', [])
            if len(ids) != source_count(parent.get('count')):
                raise ResearchError('PubMed 分片取号不完整，请重试。')
            for i in range(0, len(ids), 100):
                yield ids[i:i+100]
            return
        if lo >= hi:
            raise ResearchError('PubMed 分片仍超过上限，无法确认全量覆盖。')
        mid = (lo + hi) // 2
        left = search(f'({query}) AND {lo}:{mid}[uid]', 9999)
        right = search(f'({query}) AND {mid+1}:{hi}[uid]', 9999)
        if source_count(left.get('count')) + source_count(right.get('count')) != count:
            raise ResearchError('PubMed 索引在获取期间变化或分片数量不一致，请重试。')
        yield from split(lo, mid, left)
        yield from split(mid+1, hi, right)

    if all_records:
        yield from split(1, 999999999, result)
    else:
        ids = result.get('idlist', [])[:limit]
        for i in range(0, len(ids), 100):
            yield ids[i:i+100]


def run_search(run, *, reporter=None):
    """Retrieve all by default, commit progress per page, never label truncation complete."""
    responses = []
    from .limits import budget
    from .runtime import check_live, persist_page, finish_task
    limits = run.limits_snapshot or budget()
    deadline = time.monotonic() + limits['run_seconds']
    requested = run.limit or limits['max_records']
    target_count = min(requested, limits['max_records'])
    received_bytes = 0
    base = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/'
    session = requests.Session()
    last_checkpoint = [0.0]
    def checkpoint():
        now = time.monotonic()
        if now-last_checkpoint[0] >= .5:
            check_live(run)
            last_checkpoint[0] = now
    session._search_checkpoint = checkpoint
    session._search_max_bytes = limits['response_bytes']
    all_records = run.limit == 0
    preview_mode = run.provenance.get('purpose') == 'preview'

    def get(url, params):
        nonlocal received_bytes
        check_live(run)
        if len(responses) >= limits['requests']:
            raise ResearchError('检索请求次数达到预算，已获取记录保留。', code='search_request_limit')
        if time.monotonic() >= deadline:
            raise ResearchError('本次检索达到执行期限，已获取记录保留，可重试。')
        if not type(run).objects.filter(pk=run.pk, status='running').exists():
            raise ResearchError('检索已停止。', code='cancelled')
        session._search_max_bytes = min(limits['response_bytes'], limits['network_bytes']-received_bytes)
        session._search_deadline = min(deadline, time.monotonic() + max(0,
            limits['run_seconds']-(timezone.now()-run.started_at).total_seconds()))
        if session._search_max_bytes <= 0:
            raise ResearchError('检索网络字节预算已用完。', code='search_network_limit')
        response = request(session, url, params)
        received_bytes += len(response.content)
        if received_bytes > limits['network_bytes']:
            raise ResearchError('检索网络字节预算已用完。', code='search_network_limit')
        if not type(run).objects.filter(pk=run.pk, status='running').exists():
            raise ResearchError('检索已停止。', code='cancelled')
        responses.append({'endpoint': url, 'sha256': hashlib.sha256(response.content).hexdigest(),
                          'received_at': timezone.now().isoformat()})
        run.provenance = {**run.provenance, 'responses': responses, 'network_bytes': received_bytes}
        persist_page(run, [])
        return response

    if not type(run).objects.filter(pk=run.pk, status__in=['pending', 'running']).update(status='running'):
        return
    run.status = 'running'
    if run.started_at is None:
        run.started_at, run.heartbeat_at = timezone.now(), timezone.now()
        run.save(update_fields=['started_at', 'heartbeat_at'])
    seen = set()
    try:
        if run.source == 'pubmed':
            result = read_json(get(base + 'esearch.fcgi', {'db': 'pubmed', 'term': run.query, 'retmode': 'json',
                'retmax': min(9999, target_count), 'sort': 'pub date'}),'esearchresult')
            run.provenance = {**run.provenance, 'database_diagnostics': {
                'translation': result.get('querytranslation'),
                'warnings': result.get('warninglist', {}),
                'errors': result.get('errorlist') or ({'message': result['error']} if result.get('error') else {}),
            }}
            if result.get('error') or result.get('errorlist'):
                raise ResearchError('PubMed 未接受检索式，请检查字段与布尔表达式。')
            run.total = source_count(result.get('count'))
            run.save(update_fields=['total'])
            pages = iter(pubmed_batches(get, run.query, result, target_count > 9999, target_count))
        cursor = '*'
        while True:
            if run.source == 'pubmed':
                batch = next(pages, None)
                if batch is None:
                    break
                rows = parse_pubmed(get(base + 'efetch.fcgi', {'db': 'pubmed', 'id': ','.join(batch),
                    'retmode': 'xml', 'rettype': 'abstract'}).text)
                if not rows:
                    raise ResearchError('PubMed 题录批次为空，已保存记录保留，请重试。')
            else:
                result = read_json(get('https://www.ebi.ac.uk/europepmc/webservices/rest/search', {
                    'query': run.query, 'format': 'json', 'resultType': 'core',
                    'pageSize': min(100, target_count-len(seen)), 'cursorMark': cursor}))
                run.total = source_count(result.get('hitCount'))
                from .metadata import europe_pmc_record
                rows = [europe_pmc_record(r) for r in result.get('resultList', {}).get('result', [])]
            new_rows = list({r['identifier']: r for r in rows if r['identifier'] not in seen}.values())
            new_rows = new_rows[:target_count-len(seen)]
            run.provenance = {**run.provenance, 'responses': responses, 'query': run.query, 'source': run.source,
                'limit': run.limit, 'coverage': 'all_results' if all_records else 'sample',
                'heartbeat': timezone.now().isoformat(), 'network_bytes': received_bytes}
            persist_page(run, new_rows)
            if reporter:
                reporter.update_progress(run.retrieved, max(1, min(target_count, run.total)), '条题录')
            seen.update(r['identifier'] for r in new_rows)
            if len(seen) >= min(target_count, run.total):
                break
            if run.source != 'pubmed':
                next_cursor = result.get('nextCursorMark')
                if not next_cursor or next_cursor == cursor:
                    break
                cursor = next_cursor
        if not type(run).objects.filter(pk=run.pk, status='running').exists():
            raise ResearchError('检索已停止。', code='cancelled')
        expected = min(run.total, run.limit) if preview_mode else run.total
        run.status = 'completed' if len(seen) == expected else 'partial'
        if run.status == 'partial':
            run.error = ('上游未返回所选范围内的预览题录，请重试。' if preview_mode else
                '尚未获取全部命中记录。' + ('达到本次获取数量或资源上限。' if len(seen) >= target_count else '上游未返回全部题录，请重试。'))
    except Exception as exc:
        if isinstance(exc, ResearchError) and exc.code in ('search_storage_limit', 'storage_quota_exceeded'):
            # Never bypass a rejected storage write in the terminal-state update below.
            saved = type(run).objects.get(pk=run.pk)
            run.provenance = saved.provenance
            responses = saved.provenance.get('responses', [])
        run.status = 'cancelled' if isinstance(exc, ResearchError) and exc.code == 'cancelled' else ('partial' if seen else 'failed')
        run.error = str(exc) if isinstance(exc, ResearchError) else '网络或上游服务异常；已获取的记录已保存，请重试。'
        raise
    finally:
        session.close()
        run.provenance = {**run.provenance, 'responses': responses, 'query': run.query,
                          'source': run.source, 'limit': run.limit, 'complete': run.status == 'completed' and not preview_mode}
        run.finished_at = timezone.now()
        updated = type(run).objects.filter(pk=run.pk, status='running', execution_token=run.execution_token).update(
            status=run.status, error=run.error, total=run.total, retrieved=run.retrieved,
            provenance=run.provenance, finished_at=run.finished_at, heartbeat_at=timezone.now(),
        )
        if updated and run.task_id:
            finish_task(run.task, 'completed' if run.status == 'completed' else 'stopped' if run.status == 'cancelled' else 'failed', run.error)


# Keep stage-1 import paths available; serialization is owned by the search exporters.
from .exports import ris_bytes, nbib_chunks  # noqa: E402,F401
