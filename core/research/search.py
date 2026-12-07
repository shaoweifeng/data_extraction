"""Bounded, auditable public literature searches; no claim of multi-database coverage."""
import hashlib
import json
import threading
import time
import xml.etree.ElementTree as ET

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from django.db import transaction
from django.utils import timezone

from .errors import ResearchError
from .models import LiteratureRecord

_lock = threading.Lock()
_last_request = 0.0


def request(session, url, params):
    # One process's public E-utilities traffic is kept below three requests/sec.
    global _last_request
    with _lock:
        time.sleep(max(0, 0.4 - (time.monotonic() - _last_request)))
        _last_request = time.monotonic()
        response = session.get(url, params=params, timeout=(10, 40))
    response.raise_for_status()
    if len(response.content) > 20_000_000:
        raise ResearchError('检索服务返回内容过大，请缩小检索范围。')
    return response


def content(node, path):
    child = node.find(path)
    return ''.join(child.itertext()).strip() if child is not None else ''


def parse_pubmed(text):
    root = ET.fromstring(text)
    if root.find('.//ERROR') is not None:
        raise ResearchError('PubMed 返回错误，请修改检索式后重试。')
    records = []
    for article in root.findall('PubmedArticle'):
        pmid = content(article, './MedlineCitation/PMID')
        body = article.find('./MedlineCitation/Article')
        if body is None or not pmid:
            continue
        doi = next((n.text or '' for n in article.findall('.//ArticleId') if n.get('IdType') == 'doi'), '')
        records.append(dict(identifier=pmid, pmid=pmid, doi=doi,
            title=content(body, 'ArticleTitle'),
            abstract='\n'.join((n.get('Label', '') + ' ' + ''.join(n.itertext())).strip()
                               for n in body.findall('./Abstract/AbstractText')),
            year=content(body, './Journal/JournalIssue/PubDate/Year') or content(body, './Journal/JournalIssue/PubDate/MedlineDate')[:4],
            journal=content(body, './Journal/Title'),
            authors=[content(n, 'CollectiveName') or ' '.join(filter(None, [content(n, 'LastName'), content(n, 'Initials')]))
                     for n in body.findall('./AuthorList/Author')],
            raw={'xml': ET.tostring(article, encoding='unicode')}))
    for article in root.findall('PubmedBookArticle'):
        body = article.find('BookDocument')
        if body is None:
            continue
        pmid = content(body, 'PMID')
        if not pmid:
            continue
        records.append(dict(identifier=pmid, pmid=pmid,
            doi=next((n.text or '' for n in article.findall('.//ArticleId') if n.get('IdType') == 'doi'), ''),
            title=content(body, 'ArticleTitle') or content(body, 'Book/BookTitle'),
            abstract='\n'.join(''.join(n.itertext()).strip() for n in body.findall('./Abstract/AbstractText')),
            year=content(body, 'Book/PubDate/Year'), journal=content(body, 'Book/BookTitle'),
            authors=[content(n, 'CollectiveName') or ' '.join(filter(None, [content(n, 'LastName'), content(n, 'Initials')]))
                     for n in body.findall('./AuthorList/Author')],
            raw={'xml': ET.tostring(article, encoding='unicode')}))
    return records


def pubmed_batches(get, query, result, all_records, limit):
    """Disjoint UID partitions avoid PubMed's per-query 9999-ID ceiling."""
    def search(expression, maximum):
        data = get('https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi',
            {'db': 'pubmed', 'term': expression, 'retmode': 'json', 'retmax': maximum,
             'sort': 'pub date'}).json()['esearchresult']
        if data.get('error') or data.get('errorlist'):
            raise ResearchError('PubMed 未接受检索式或分片条件。')
        return data

    def split(lo, hi, parent):
        count = int(parent['count'])
        if count <= 9999:
            ids = parent.get('idlist', [])
            if len(ids) != count:
                parent = search(f'({query}) AND {lo}:{hi}[uid]', 9999)
                ids = parent.get('idlist', [])
            if len(ids) != int(parent['count']):
                raise ResearchError('PubMed 分片取号不完整，请重试。')
            for i in range(0, len(ids), 100):
                yield ids[i:i+100]
            return
        if lo >= hi:
            raise ResearchError('PubMed 分片仍超过上限，无法确认全量覆盖。')
        mid = (lo + hi) // 2
        left = search(f'({query}) AND {lo}:{mid}[uid]', 9999)
        right = search(f'({query}) AND {mid+1}:{hi}[uid]', 9999)
        if int(left['count']) + int(right['count']) != count:
            raise ResearchError('PubMed 索引在获取期间变化或分片数量不一致，请重试。')
        yield from split(lo, mid, left)
        yield from split(mid+1, hi, right)

    if all_records:
        yield from split(1, 999999999, result)
    else:
        ids = result.get('idlist', [])[:limit]
        for i in range(0, len(ids), 100):
            yield ids[i:i+100]


def run_search(run):
    """Retrieve all by default, commit progress per page, never label truncation complete."""
    responses = []
    deadline = time.monotonic() + 85500
    base = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/'
    session = requests.Session()
    session.mount('https://', HTTPAdapter(max_retries=Retry(total=2, backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504], respect_retry_after_header=False)))
    all_records = run.limit == 0
    preview_mode = run.provenance.get('purpose') == 'preview'

    def get(url, params):
        if time.monotonic() >= deadline:
            raise ResearchError('本次检索达到执行期限，已获取记录保留，可重试。')
        if not type(run).objects.filter(pk=run.pk, status='running').exists():
            raise ResearchError('检索已停止。', code='cancelled')
        response = request(session, url, params)
        if not type(run).objects.filter(pk=run.pk, status='running').exists():
            raise ResearchError('检索已停止。', code='cancelled')
        responses.append({'endpoint': url, 'sha256': hashlib.sha256(response.content).hexdigest(),
                          'received_at': timezone.now().isoformat()})
        return response

    if not type(run).objects.filter(pk=run.pk, status__in=['pending', 'running']).update(status='running'):
        return
    run.status = 'running'
    seen = set()
    try:
        if run.source == 'pubmed':
            result = get(base + 'esearch.fcgi', {'db': 'pubmed', 'term': run.query, 'retmode': 'json',
                'retmax': 9999 if all_records else min(9999, run.limit), 'sort': 'pub date'}).json()['esearchresult']
            run.provenance = {**run.provenance, 'database_diagnostics': {
                'translation': result.get('querytranslation'),
                'warnings': result.get('warninglist', {}),
                'errors': result.get('errorlist') or ({'message': result['error']} if result.get('error') else {}),
            }}
            if result.get('error') or result.get('errorlist'):
                raise ResearchError('PubMed 未接受检索式，请检查字段与布尔表达式。')
            run.total = int(result['count'])
            run.save(update_fields=['total'])
            pages = iter(pubmed_batches(get, run.query, result, all_records or run.limit > 9999, run.limit))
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
                result = get('https://www.ebi.ac.uk/europepmc/webservices/rest/search', {
                    'query': run.query, 'format': 'json', 'resultType': 'core',
                    'pageSize': 100 if all_records else min(100, run.limit - len(seen)), 'cursorMark': cursor}).json()
                run.total = int(result['hitCount'])
                rows = [dict(identifier=f"{r['source']}:{r['id']}", pmid=r['id'] if r['source'] == 'MED' else '',
                    doi=r.get('doi', ''), title=r.get('title', ''), abstract=r.get('abstractText', ''),
                    year=r.get('pubYear', ''), journal=r.get('journalInfo', {}).get('journal', {}).get('title', ''),
                    authors=[a.get('fullName', '') for a in r.get('authorList', {}).get('author', [])], raw=r)
                    for r in result.get('resultList', {}).get('result', [])]
            new_rows = list({r['identifier']: r for r in rows if r['identifier'] not in seen}.values())
            if not all_records:
                new_rows = new_rows[:run.limit-len(seen)]
            with transaction.atomic():
                LiteratureRecord.objects.bulk_create([LiteratureRecord(search=run, **r) for r in new_rows])
                seen.update(r['identifier'] for r in new_rows)
                run.retrieved = len(seen)
                run.provenance = {**run.provenance, 'responses': responses, 'query': run.query, 'source': run.source,
                    'limit': run.limit, 'coverage': 'all_results' if all_records else 'sample',
                    'heartbeat': timezone.now().isoformat()}
                run.save(update_fields=['retrieved', 'total', 'provenance'])
            if len(seen) >= (run.total if all_records else min(run.limit, run.total)):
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
                '尚未获取全部命中记录。' + ('当前选择了抽样获取。' if not all_records else '上游未返回全部题录，请重试。'))
    except Exception as exc:
        run.status = 'cancelled' if isinstance(exc, ResearchError) and exc.code == 'cancelled' else ('partial' if seen else 'failed')
        run.error = str(exc) if isinstance(exc, ResearchError) else '网络或上游服务异常；已获取的记录已保存，请重试。'
        raise
    finally:
        session.close()
        run.provenance = {**run.provenance, 'responses': responses, 'query': run.query,
                          'source': run.source, 'limit': run.limit, 'complete': run.status == 'completed' and not preview_mode}
        run.finished_at = timezone.now()
        type(run).objects.filter(pk=run.pk, status='running').update(
            status=run.status, error=run.error, total=run.total, retrieved=run.retrieved,
            provenance=run.provenance, finished_at=run.finished_at,
        )


def ris_bytes(records):
    def clean(value):
        return ' '.join(str(value).split())
    lines = []
    for row in records:
        lines.extend(['TY  - JOUR', f'TI  - {clean(row.title)}', f'AB  - {clean(row.abstract)}',
            f'DO  - {clean(row.doi)}', f'PY  - {clean(row.year)}', f'JO  - {clean(row.journal)}'])
        lines.extend(f'AU  - {clean(a)}' for a in row.authors)
        if row.pmid:
            lines.append(f'AN  - {clean(row.pmid)}')
        lines.extend(['ER  - ', ''])
    return '\n'.join(lines).encode('utf-8')

def nbib_chunks(records):
    """Export stored bibliographic fields in MEDLINE tagged text format."""
    for row in records.iterator(chunk_size=500):
        fields = [
            ('PMID', row.pmid), ('TI', row.title), ('AB', row.abstract),
            ('DP', row.year), ('JT', row.journal),
            ('AID', f'{row.doi} [doi]' if row.doi else ''),
        ]
        fields.extend(('FAU', author) for author in row.authors)
        yield ''.join(
            f'{tag:<4}- {" ".join(str(value).split())}\n'
            for tag, value in fields if value
        ).encode('utf-8') + b'\n'
