"""Article entry points are separate from downloadable PDF candidates."""
import re
import unicodedata
from urllib.parse import quote, urlsplit, urlunsplit

from core.fulltext.errors import FulltextError
from core.fulltext.network import checked_url
from core.screening.services.reference_persistence import normalize_doi


def identifiers(record):
    doi = normalize_doi(record.get('doi'))
    pmid = str(record.get('pmid') or '').strip()
    pmcid = str(record.get('pmcid') or '').strip().upper()
    return {
        'doi': doi if re.fullmatch(r'10\.\d{4,9}/[^\s"<>\\]+', doi) and len(doi) <= 255 else '',
        'pmid': pmid if re.fullmatch(r'[0-9]{1,10}', pmid) else '',
        'pmcid': pmcid if re.fullmatch(r'PMC[0-9]{1,12}', pmcid) else '',
    }


def title_key(title):
    return re.sub(r'[\W_]+', '', unicodedata.normalize('NFKC', str(title or '')).casefold())


def matches_title(reference, title, year):
    key = title_key(reference.get('title'))
    expected = str(reference.get('publication_year') or '')
    return (len(key) >= 16 and key == title_key(title)
            and (not expected or not year or str(year) == expected))


def add_link(links, label, url):
    if links is None or not url or len(links) >= 10:
        return
    try:
        parts = urlsplit(checked_url(url))
    except FulltextError:
        return
    # Never publish signed query strings or credentials from provider responses.
    url = urlunsplit((parts.scheme, parts.netloc, parts.path, '', ''))
    if parts.path != '/' and url not in links.values():
        links.setdefault(label, url)


def article_links(record, extra=None):
    ids = identifiers(record)
    links = {}
    if ids['pmcid']:
        add_link(links, 'PMC 全文', f"https://pmc.ncbi.nlm.nih.gov/articles/{ids['pmcid']}/")
    extra = dict(extra or {})
    for label in ('PMC 全文', '开放获取页面', '出版商页面', 'DOI 原文'):
        add_link(links, label, extra.pop(label, None))
    if ids['doi']:
        add_link(links, 'DOI 原文', 'https://doi.org/' + quote(ids['doi'], safe='/():;'))
    if ids['pmid']:
        add_link(links, 'PubMed 题录', f"https://pubmed.ncbi.nlm.nih.gov/{ids['pmid']}/")
    for label, url in extra.items():
        add_link(links, label, url)
    add_link(links, '导入链接', record.get('url'))
    return links
