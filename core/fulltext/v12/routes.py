"""Public discovery routes adapted from the user-provided fulltext v1.2.
Transport is supplied by the platform adapter; this module opens no connections.
"""
import time,re,urllib.parse
from lxml import html,etree

def public_url(u):
 try:
  p=urllib.parse.urlsplit(u)
  return p.scheme in ('http','https') and bool(p.hostname) and not p.username
 except:return False

class Arm:
 def __init__(self,rec,method):
  self.rec=rec;self.method=method;self.start=time.monotonic();self.end=self.start+28
  self.logs=[];self.candidates=[];self.seen=set()
 def remaining(self):return self.end-time.monotonic()
 def get(self,url,params=None):raise NotImplementedError
 def pmc(self,pmcid):
  q=self.get(f'https://pmc-oa-opendata.s3.amazonaws.com/metadata/{pmcid}.1.json')
  if q is None or q.status_code!=200:return False
  try:data=q.json()
  except:return False
  url=data.get('pdf_url','')
  if url.startswith('s3://pmc-oa-opendata/'):
   url=url.replace('s3://pmc-oa-opendata/','https://pmc-oa-opendata.s3.amazonaws.com/',1).split('?')[0]
  if url and self.fetch(url,'PMC official cloud main pdf_url',depth=0):return True
  return False

 def fetch(self,url,route,depth=1):
  if not public_url(url) or url in self.seen or self.remaining()<.5:return False
  self.seen.add(url)
  pm=re.search(r'PMC\d+',url)
  if pm and '.s3.' not in url and self.pmc(pm.group()):return True
  q=self.get(url)
  if q is None:return False
  if q.content.lstrip().startswith(b'%PDF-'):return self.save(q,route)
  if q.status_code!=200 or depth<1:return False
  try:
   doc=html.fromstring(q.content[:1500000])
  except (ValueError, etree.ParserError):
   return False
  links=[]
  for m in doc.iter('meta'):
   if (m.get('name') or m.get('property') or '').lower() in ('citation_pdf_url','dc.relation','eprints.document_url') and m.get('content'):
    links.append(urllib.parse.urljoin(q.url,m.get('content')))
  for node in doc.iter('a'):
   h=node.get('href','')
   if h and ('.pdf' in h.lower() or 'pdf' in node.text_content().strip().lower()[:30]):
    links.append(urllib.parse.urljoin(q.url,h))
  for u in list(dict.fromkeys(links))[:4]:
   if self.fetch(u,route+' -> page PDF link',depth=0):return True
   if self.remaining()<.5:break
  return False
 def doi(self,doi):
  if not doi:return False
  # DOI is an input identifier, OpenAlex/Crossref/publisher are actual sources.
  q=self.get('https://api.openalex.org/works/https://doi.org/'+doi)
  locations=[]
  if q is not None and q.status_code==200:
   try:
    data=q.json();locs=data.get('locations',[])
    for l in locs:
     if l.get('pdf_url'):locations.append((l['pdf_url'],'DOI -> OpenAlex PDF'))
    for l in locs:
     if 'PMC' in (l.get('landing_page_url') or ''):locations.append((l['landing_page_url'],'DOI -> OpenAlex PMC'))
    for l in locs:
     if l.get('landing_page_url') and not l.get('pdf_url'):locations.append((l['landing_page_url'],'DOI -> OpenAlex landing'))
   except (ValueError,KeyError,TypeError,AttributeError):pass
  for url,route in locations[:4]:
   if self.fetch(url,route):return True
   if self.remaining()<1:return False
  q=self.get('https://api.crossref.org/works/'+urllib.parse.quote(doi,safe=''))
  if q is not None and q.status_code==200:
   try:
    data=q.json()['message'];links=data.get('link',[]);links.sort(key=lambda l:'pdf' not in l.get('content-type','').lower())
    for l in links[:3]:
     if l.get('URL') and self.fetch(l['URL'],'DOI -> Crossref fulltext'):return True
   except (ValueError,KeyError,TypeError,AttributeError):pass
  return self.fetch('https://doi.org/'+doi,'DOI -> publisher')
 def title(self,title):
  q=self.get('https://api.crossref.org/works',{'query.bibliographic':title,'rows':3})
  candidates=[]
  if q is not None and q.status_code==200:
   try:candidates=q.json()['message']['items']
   except (ValueError,KeyError,TypeError,AttributeError):pass
  if candidates:
   from difflib import SequenceMatcher
   def score(x):return SequenceMatcher(None,re.sub(r'\W','',title.lower()),re.sub(r'\W','',' '.join(x.get('title',[])).lower())).ratio()
   candidates.sort(key=score,reverse=True)
   x=candidates[0];self.logs.append({'title_resolved_to':x.get('title'), 'resolved_doi':x.get('DOI'), 'retrieval_title_similarity':score(x)})
   if x.get('DOI') and self.doi(x['DOI']):return True
  # Independent title-index fallback. Does not read original DOI or URL.
  q=self.get('https://www.ebi.ac.uk/europepmc/webservices/rest/search',{'query':'TITLE:"'+title+'"','format':'json','resultType':'core','pageSize':2})
  if q is not None and q.status_code==200:
   try:
    for x in q.json().get('resultList',{}).get('result',[]):
     if x.get('pmcid') and self.pmc(x['pmcid']):return True
   except (ValueError,KeyError,TypeError,AttributeError):pass
  return False
