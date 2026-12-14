"""Open-access metadata only; URLs are candidates, not a license or identity guarantee."""
import re
from urllib.parse import urlencode, quote
from django.conf import settings
from core.fulltext.discovery import add_link, identifiers, matches_title, title_key
from core.fulltext.errors import FulltextError
from core.fulltext.network import checked_url, fetch_json
from core.screening.services.reference_persistence import normalize_doi


# Available lookup providers; captured in each job for reproducibility.
LOOKUP_SOURCES = ('europe_pmc', 'unpaywall', 'semantic_scholar', 'crossref')


def normalized_license(value):
    value = str(value or '').lower().strip().replace('_', '-')
    value = re.sub(r'\s+', '-', value)
    value = re.sub(r'-\d+(?:\.\d+)*$', '', value)
    value = {'ccby': 'cc-by', 'ccbysa': 'cc-by-sa', 'ccbync': 'cc-by-nc', 'cc0': 'cc0'}.get(value, value)
    match = re.fullmatch(r'https?://(?:www\.)?creativecommons\.org/licenses/([a-z-]+)/(?:[0-9.]+/?)?', value)
    if match:
        return 'cc-' + match.group(1)
    if re.fullmatch(r'https?://(?:www\.)?creativecommons\.org/publicdomain/zero/[0-9.]+/?', value):
        return 'cc0'
    return value


def _candidate(*, source, url, title='', doi='', pmid='', license='', provenance=None):
    return dict(source=source, url=checked_url(url), title=str(title or '')[:2000],
        doi=normalize_doi(doi)[:255], pmid=str(pmid or '')[:64], license=normalized_license(license)[:100],
        confidence='identifier', provenance=provenance or {})


def europe_pmc(reference, *, budget, max_json_bytes, limit, links=None):
    ids = identifiers(reference)
    doi, pmid, pmcid = ids['doi'], ids['pmid'], ids['pmcid']
    title = str(reference.get('title') or '').strip()
    if doi:
        query = f'DOI:"{doi}"'
    elif pmid:
        query = f'EXT_ID:{pmid} AND SRC:MED'
    elif pmcid:
        query = f'PMCID:{pmcid}'
    elif len(title_key(title)) >= 16:
        query = 'TITLE:"' + re.sub(r'["\\\s]+', ' ', title[:350]) + '"'
    else:
        return [], 'identifier_missing'
    url = 'https://www.ebi.ac.uk/europepmc/webservices/rest/search?' + urlencode(
        {'query': query, 'format': 'json', 'resultType': 'core', 'pageSize': min(limit, 10)})
    payload = fetch_json(url, budget=budget, max_bytes=max_json_bytes)
    candidates = []
    result_list = payload.get('resultList')
    if not isinstance(result_list, dict) or not isinstance(result_list.get('result'), list):
        raise FulltextError('invalid_metadata', '开放来源返回的结果列表无效。')
    results = [r for r in result_list['result'] if isinstance(r, dict)]
    if not any(ids.values()):
        results = [r for r in results if matches_title(reference, r.get('title'), r.get('pubYear'))]
        if len(results) != 1:
            return [], 'title_ambiguous' if results else 'not_found'
    for result in results[:limit]:
        resolved = identifiers({'doi': result.get('doi'), 'pmcid': result.get('pmcid'),
            'pmid': result.get('pmid') or (result.get('id') if result.get('source') == 'MED' else '')})
        primary = 'doi' if doi else 'pmid' if pmid else 'pmcid'
        if any(ids.values()) and resolved[primary] != ids[primary]:
            continue
        if any(value and resolved[k] and resolved[k] != value for k, value in ids.items()):
            continue
        reference.update({k: v for k, v in resolved.items() if v})
        result_doi, result_pmid = resolved['doi'], resolved['pmid']
        urls = result.get('fullTextUrlList')
        urls = urls.get('fullTextUrl', []) if isinstance(urls, dict) else []
        for link in (urls if isinstance(urls, list) else [])[:30]:
            if not isinstance(link, dict):
                continue
            style = str(link.get('documentStyle', '')).lower()
            if style == 'html':
                add_link(links, 'Europe PMC 来源', link.get('url'))
            if style != 'pdf' or link.get('availabilityCode') != 'OA' or result.get('isOpenAccess') != 'Y':
                continue
            try:
                candidates.append(_candidate(source='europe_pmc', url=link.get('url'),
                    title=result.get('title'), doi=result_doi, pmid=result_pmid,
                    license=link.get('license') or result.get('license'),
                    provenance={'pmcid': result.get('pmcid'), 'availability_code': 'OA'}))
            except FulltextError:
                continue
    return candidates[:limit], ''


def unpaywall(reference, *, budget, max_json_bytes, limit, email, links=None):
    if not email:
        return [], 'email_not_configured'
    doi = normalize_doi(reference.get('doi'))
    if not re.fullmatch(r'10\.\d{4,9}/[^\s"<>]+', doi):
        return [], 'doi_missing'
    payload = fetch_json('https://api.unpaywall.org/v2/' + quote(doi, safe='') + '?' + urlencode({'email': email}),
                         budget=budget, max_bytes=max_json_bytes)
    if not payload.get('is_oa') or normalize_doi(payload.get('doi')) != doi:
        return [], 'not_open_access'
    locations = payload.get('oa_locations')
    locations = [payload.get('best_oa_location')] + (locations if isinstance(locations, list) else [])[:limit]
    found, seen = [], set()
    for location in locations:
        if not isinstance(location, dict):
            continue
        add_link(links, '开放获取页面', location.get('url_for_landing_page'))
        if not isinstance(location.get('url_for_pdf'), str) or location['url_for_pdf'] in seen:
            continue
        seen.add(location['url_for_pdf'])
        try:
            found.append(_candidate(source='unpaywall', url=location['url_for_pdf'], title=payload.get('title'),
                doi=doi, license=location.get('license'), provenance={'host_type': location.get('host_type'),
                    'version': location.get('version'), 'evidence': str(location.get('evidence') or '')[:200]}))
        except FulltextError:
            continue
    return found[:limit], ''


def semantic_scholar(reference, *, budget, max_json_bytes, limit):
    """Exact identifiers only; OA metadata without an explicit license stays link-only."""
    doi = normalize_doi(reference.get('doi'))
    pmid = str(reference.get('pmid') or '')
    if re.fullmatch(r'10\.\d{4,9}/[^\s"<>]+', doi):
        identifier = 'DOI:' + doi
    elif pmid.isdigit():
        identifier = 'PMID:' + pmid
    else:
        return [], 'identifier_missing'
    payload = fetch_json('https://api.semanticscholar.org/graph/v1/paper/' + quote(identifier, safe='') +
        '?fields=title,externalIds,isOpenAccess,openAccessPdf', budget=budget, max_bytes=max_json_bytes,
        semantic_key=settings.FULLTEXT_SEMANTIC_SCHOLAR_API_KEY)
    external = payload.get('externalIds') or {}
    if not isinstance(external, dict):
        raise FulltextError('invalid_metadata', '来源标识符格式无效。')
    if (doi and normalize_doi(external.get('DOI')) != doi) or (
            not doi and str(external.get('PubMed') or '') != pmid):
        return [], 'identifier_mismatch'
    resolved = identifiers({'doi': external.get('DOI'), 'pmid': external.get('PubMed'),
                            'pmcid': external.get('PubMedCentral')})
    for key, value in resolved.items():
        if value and not reference.get(key):
            reference[key] = value
    pdf = payload.get('openAccessPdf')
    if not payload.get('isOpenAccess') or not isinstance(pdf, dict) or not pdf.get('url'):
        return [], 'not_open_access'
    return [_candidate(source='semantic_scholar', url=pdf['url'], title=payload.get('title'),
        doi=external.get('DOI'), pmid=external.get('PubMed'), license=pdf.get('license'),
        provenance={'paper_id': payload.get('paperId'), 'external_ids': external,
                    'access_status': pdf.get('status'), 'resolver_version': 1})], ''


def crossref(reference, *, budget, max_json_bytes, limit, links=None):
    doi = identifiers(reference)['doi']
    title = str(reference.get('title') or '').strip()
    if doi:
        url = 'https://api.crossref.org/works/' + quote(doi, safe='')
    elif len(title_key(title)) >= 16:
        url = 'https://api.crossref.org/works?' + urlencode({'query.title': title[:350],
            'rows': 10, 'select': 'DOI,title,published,link,license,resource,URL'})
    else:
        return [], 'doi_missing'
    payload = fetch_json(url, budget=budget, max_bytes=max_json_bytes)
    record = payload.get('message')
    if not isinstance(record, dict):
        return [], 'invalid_metadata'
    if not doi:
        if not isinstance(record.get('items'), list):
            return [], 'invalid_metadata'
        matches = {}
        for row in record['items'][:10]:
            if not isinstance(row, dict) or not isinstance(row.get('title'), list) or not row['title']:
                continue
            try:
                year = row['published']['date-parts'][0][0]
            except (KeyError, TypeError, IndexError):
                year = None
            key = identifiers({'doi': row.get('DOI')})['doi']
            if key and matches_title(reference, row['title'][0], year):
                matches[key] = row
        if len(matches) != 1:
            return [], 'title_ambiguous' if matches else 'not_found'
        doi, record = next(iter(matches.items()))
        reference['doi'] = doi
    if normalize_doi(record.get('DOI')) != doi:
        return [], 'identifier_mismatch'
    resource = record.get('resource')
    primary = resource.get('primary') if isinstance(resource, dict) else None
    if isinstance(primary, dict):
        add_link(links, '出版商页面', primary.get('URL'))
    add_link(links, 'Crossref 原文', record.get('URL'))
    titles = record.get('title') or []
    # Crossref license declarations may apply to a different content version:
    # retain them for provenance, never treat a TDM link as download permission.
    licenses = record.get('license') or []
    found = []
    links = record.get('link') or []
    for link in (links if isinstance(links, list) else [])[:limit]:
        if not isinstance(link, dict) or link.get('content-type') != 'application/pdf':
            continue
        try:
            found.append(_candidate(source='crossref', url=link.get('URL'), doi=doi,
                title=titles[0] if isinstance(titles, list) and titles else '',
                provenance={'content_version': link.get('content-version'),
                    'intended_application': link.get('intended-application'),
                    'license_declarations': licenses[:10] if isinstance(licenses, list) else [],
                    'resolver_version': 1}))
        except FulltextError:
            continue
    return found[:limit], '' if found else 'no_pdf_link'
