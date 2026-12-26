"""v1.2 routes with platform-pinned networking and bounded temporary artifacts.

No upstream Paper Finder globals, subprocess patches, browser or shadow sources.
Workers perform network/PDF inspection only; ORM writes stay in the task thread.
"""
import json
import re
import time
from threading import Lock
from urllib.parse import urlsplit
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode
import fitz
from core.fulltext.discovery import identifiers, title_key, matches_title
from core.fulltext.errors import FulltextError
from core.fulltext.network import NetworkBudget, fetch_to, checked_url
from .routes import Arm
from core.fulltext.discovery import add_link

_RATE_LOCK = Lock()
_NEXT, _COOLDOWN = {}, {}


def document_kind(data, record):
    with fitz.open(stream=data, filetype='pdf') as doc:
        if doc.needs_pass or not len(doc):
            return 'invalid'
        front = '\n'.join(p.get_text(sort=sort) for sort in (False,True) for p in list(doc)[:2])
        first = doc[0].get_text(sort=True)
        key = title_key(record.get('title'))
        if len(key) < 20 or key not in title_key(front):
            return 'unmatched'
        if re.search(r'author correction|correction to:|retraction|corrigendum|supplementary (?:information|material)|supporting information', first[:1200], re.I):
            return 'other_version'
        if re.search(r'preprint|not peer.reviewed|research square|medrxiv|biorxiv|10\.21203/', front, re.I):
            return 'preprint'
        if ('suppl' in str(record.get('issue','')).lower() or '.suppl' in str(record.get('doi','')).lower()
                or re.match(r'^S\d',str(record.get('pages','')),re.I)
                or re.search(r'\babstracts\b',first[:300],re.I)):
            return 'abstract'
        if len(doc) < 2 or re.search(r'^(?:\d{1,4}(?:P|O|TiP|PD)\b|(?:MA|OA|EP)\d)', record.get('title',''), re.I):
            return 'abstract'
        return 'fulltext'


class Search(Arm):
    def __init__(self, record, snapshot, folder, stop):
        rec = dict(record, **identifiers(record))
        rec['urls'] = list(dict.fromkeys([u for u in [record.get('url'), *record.get('urls',[])] if isinstance(u,str) and u]))
        super().__init__(rec, 'v12')
        self.end = time.monotonic() + snapshot.get('v12_record_seconds', 100)
        self.folder, self.stop, self.snapshot = Path(folder), stop, snapshot
        self.files, self.cache, self.links = [], {}, {}
        self.budget = NetworkBudget(snapshot['max_requests'],snapshot['max_bytes'],
            min(snapshot['timeout'],8),min(snapshot['total_seconds'],20),snapshot['max_redirects'],
            checkpoint=lambda _: self.check())
        self.budget.shared = snapshot.get('_shared_budget')

    def check(self):
        if self.stop.is_set():
            raise FulltextError('lookup_cancelled', '查找已停止。')
        if self.remaining() <= 0:
            raise FulltextError('network_timeout','本篇查找达到时间上限。')

    def get(self, url, params=None):
        self.check()
        if params:
            url += ('&' if '?' in url else '?') + urlencode(params)
        try:
            url=checked_url(url)
            host=urlsplit(url).hostname
            with _RATE_LOCK:
                if _COOLDOWN.get(host,0)>time.monotonic():
                    self.logs.append({'error':'source_rate_limited'});return None
                delay=max(0,_NEXT.get(host,0)-time.monotonic())
                _NEXT[host]=time.monotonic()+delay+(.3 if 'api.' in host else .1)
            if delay and self.stop.wait(min(delay,max(0,self.remaining()))):
                self.check()
            if url in self.cache:
                return self.cache[url]
            out=BytesIO()
            self.budget.total_seconds=max(1,min(20,int(self.remaining())))
            info=fetch_to(url,out,budget=self.budget,max_bytes=self.snapshot.get('max_file_bytes',50*1024*1024))
            data=out.getvalue()
            if info['content_type']=='text/html':
                add_link(self.links,'出版商页面',info['url'])
            response=SimpleNamespace(status_code=200,content=data,url=info['url'],
                json=lambda:json.loads(data))
            # Cache only small metadata/HTML; never retain duplicate PDF bodies.
            if not data.lstrip().startswith(b'%PDF-') and len(data)<2*1024*1024:
                self.cache[url]=response
            return response
        except FulltextError as exc:
            if exc.code=='lookup_cancelled':raise
            if exc.code=='source_rate_limited':
                with _RATE_LOCK:_COOLDOWN[urlsplit(url).hostname]=time.monotonic()+60
            self.logs.append({'url':url,'error':exc.code})
            return None

    def fetch(self,url,route,depth=1):
        if not self.snapshot['download'] and re.search(r'\.pdf\b|/pdf\b',url,re.I):
            if url not in self.seen:
                self.seen.add(url);self.files.append({'url':checked_url(url),'source':route,'kind':'link'})
            return False
        return super().fetch(url,route,depth)

    def save(self,response,route):
        if not self.snapshot['download']:
            self.files.append({'url':response.url,'source':route,'kind':'link'})
            return False
        try:
            kind=document_kind(response.content,self.rec)
        except Exception:
            self.logs.append({'error':'download_validation_failed'})
            return False
        if kind in ('unmatched','invalid','abstract','other_version'):
            return False
        import hashlib
        digest=hashlib.sha256(response.content).hexdigest()
        if any(f.get('sha256')==digest for f in self.files):
            return kind=='fulltext'
        path=self.folder/(digest+'.pdf');path.write_bytes(response.content)
        with fitz.open(stream=response.content,filetype='pdf') as doc:
            front='\n'.join(p.get_text(sort=sort) for sort in (False,True) for p in list(doc)[:2])
        doi=self.rec.get('doi','')
        verified=bool(doi and title_key(doi) in title_key(front))
        self.files.append({'url':response.url,'source':route,'kind':kind,'path':str(path),'sha256':digest,'identifier_verified':verified})
        return kind=='fulltext'

    def europe(self, query):
        q=self.get('https://www.ebi.ac.uk/europepmc/webservices/rest/search',
            {'query':query,'format':'json','resultType':'core','pageSize':2})
        if not q:return False
        for row in q.json().get('resultList',{}).get('result',[]):
            if not self.rec['doi'] and not self.rec['pmid'] and not matches_title(self.rec,row.get('title'),row.get('pubYear')):
                continue
            if row.get('pmcid') and self.pmc(row['pmcid']):return True
            for link in row.get('fullTextUrlList',{}).get('fullTextUrl',[]):
                if link.get('documentStyle')=='pdf' and self.fetch(link['url'],'Europe PMC'):return True
        return False

    def run(self,email):
        try:
            for url in self.rec['urls']:
                if re.search(r'\.pdf\b|/pdf\b',url,re.I) and self.fetch(url,'Imported PDF'):return
            if self.rec['doi'] and self.doi(self.rec['doi']):return
            if self.rec['pmcid'] and self.pmc(self.rec['pmcid']):return
            if self.rec['pmid'] and self.europe('EXT_ID:'+self.rec['pmid']+' AND SRC:MED'):return
            if self.rec['doi'] and self.europe('DOI:"'+self.rec['doi']+'"'):return
            if email and self.rec['doi']:
                q=self.get('https://api.unpaywall.org/v2/'+self.rec['doi'],{'email':email})
                if q:
                    for loc in q.json().get('oa_locations',[]):
                        url=loc.get('url_for_pdf') or loc.get('url')
                        if url and self.fetch(url,'Unpaywall'):return
            for url in self.rec['urls']:
                if self.fetch(url,'Imported landing page'):return
            if not self.rec['doi'] and self.rec.get('title'):
                self.title(self.rec['title'])
        except FulltextError as exc:
            if exc.code=='lookup_cancelled':raise
            self.logs.append({'error':exc.code})
        except (ValueError,KeyError,TypeError,AttributeError):
            self.logs.append({'error':'invalid_metadata'})


def acquire(record,snapshot,folder,stop,email=''):
    search=Search(record,snapshot,folder,stop)
    try:
        try:
            search.run(email)
        except FulltextError as exc:
            if exc.code != 'lookup_cancelled': raise
        return {'files':search.files[:snapshot['max_candidates']], 'requests':search.budget.requests,
            'bytes':search.budget.received,'notes':search.logs,'links':search.links,'engine':'v12'}
    finally:
        search.cache.clear()
