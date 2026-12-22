"""Source-specific bibliography mapping and lossless snapshots for literature searches."""
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

from core.bibliography import BIBLIOGRAPHY_FIELDS, bibliography_fields, parser_record

METADATA_VERSION = 1


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_endtag(self, tag):
        if tag in ('p', 'div', 'h2', 'h3', 'li'):
            self.parts.append('\n')


def plain_text(value):
    parser = _PlainText()
    parser.feed(value or '')
    return ''.join(parser.parts).strip()


def text(node, path):
    child = node.find(path) if node is not None else None
    return ''.join(child.itertext()).strip() if child is not None else ''


def unique(values):
    return list(dict.fromkeys(str(value).strip() for value in values if str(value or '').strip()))


def raw_hash(raw):
    return hashlib.sha256(json.dumps(raw, ensure_ascii=False, sort_keys=True,
        separators=(',', ':')).encode('utf-8')).hexdigest()


def _authors(nodes):
    result = []
    for node in nodes:
        collective = text(node, 'CollectiveName')
        last = text(node, 'LastName')
        given = text(node, 'ForeName') or text(node, 'Initials')
        result.append(collective or ', '.join(v for v in (last, given) if v))
    # Same-name authors can be different people; preserve source order and multiplicity.
    return [name for name in result if name]


def _date(node):
    if node is None:
        return ''
    return text(node, 'MedlineDate') or '-'.join(filter(None,
        (text(node, 'Year'), text(node, 'Month'), text(node, 'Day'))))


def _primary_type(values, default=''):
    # Keep all source types in raw; the existing bibliography uses one display type.
    aliases = {'research-article': 'Journal Article', 'review-article': 'Review',
               'book-chapter': 'Book Chapter', 'journal article': 'Journal Article',
               'book chapter': 'Book Chapter', 'book': 'Book', 'review': 'Review'}
    values = [aliases.get(str(value).lower(), value) for value in values]
    for preferred in ('Book Chapter', 'Book', 'Review', 'Journal Article'):
        if preferred in values:
            return preferred
    return next(iter(values), default)


def make_record(identifier, record, raw):
    bibliography = bibliography_fields(record)
    statuses = {field: ('present' if bibliography[field] else 'source_missing')
                for field in BIBLIOGRAPHY_FIELDS}
    # URLs synthesized from stable IDs are useful, but must not be called upstream values.
    if record.get('_derived_url'):
        statuses['url'] = 'derived'
    if record.get('_derived_type'):
        statuses['publication_type'] = 'derived'
    if record.get('_derived_year'):
        statuses['publication_year'] = 'derived'
    return dict(identifier=str(identifier), title=bibliography['title'], abstract=bibliography['abstract'],
        doi=bibliography['doi'], pmid=bibliography['pmid'], year=bibliography['publication_year'],
        authors=bibliography['authors'], journal=bibliography['journal'], bibliography=bibliography,
        field_status=statuses, metadata_version=METADATA_VERSION, raw=raw, raw_sha256=raw_hash(raw))


def pubmed_record(article):
    book = article.tag == 'PubmedBookArticle'
    citation = article.find('BookDocument' if book else 'MedlineCitation')
    body = citation if book else (citation.find('Article') if citation is not None else None)
    pmid = text(citation, 'PMID')
    if body is None or not pmid:
        return None
    # Restrict identifier lookup to this record's own identifiers, not cited references.
    identifiers = article.findall('./PubmedData/ArticleIdList/ArticleId') if not book else article.findall('./BookDocument/ArticleIdList/ArticleId') + article.findall('./PubmedBookData/ArticleIdList/ArticleId')
    ids = {n.get('IdType', '').lower(): ''.join(n.itertext()).strip() for n in identifiers}
    doi = ids.get('doi') or next((n.text or '' for n in body.findall('./ELocationID')
                                if n.get('EIdType') == 'doi' and n.get('ValidYN') != 'N'), '')
    date_node = body.find('Book/PubDate' if book else 'Journal/JournalIssue/PubDate')
    if date_node is None and not book:
        date_node = body.find('ArticleDate')
    date = _date(date_node)
    year_match = re.search(r'\b\d{4}\b', date)
    author_nodes = [n for group in body.findall('./AuthorList')
                    if group.get('Type', 'authors').lower() == 'authors' for n in group.findall('Author')]
    if not author_nodes and book:
        author_nodes = [n for group in body.findall('./Book/AuthorList')
                        if group.get('Type', 'authors').lower() == 'authors' for n in group.findall('Author')]
    keywords = unique(''.join(n.itertext()) for n in article.findall('./MedlineCitation/KeywordList/Keyword'))
    mesh = unique(''.join(n.itertext()) for n in article.findall('./MedlineCitation/MeshHeadingList/MeshHeading/DescriptorName'))
    types = unique(''.join(n.itertext()) for n in body.findall('./PublicationTypeList/PublicationType'))
    if book:
        # An ArticleTitle within a book is a chapter; a book without it is a whole book.
        chapter_title, book_title = text(body, 'ArticleTitle'), text(body, 'Book/BookTitle')
        reference_type = 'Book Chapter' if chapter_title and chapter_title != book_title else 'Book'
    else:
        reference_type = _primary_type(types, 'Journal Article')
    url = f'https://pubmed.ncbi.nlm.nih.gov/{pmid}/'
    record = dict(title=text(body, 'ArticleTitle') or text(body, 'Book/BookTitle'),
        abstract='\n'.join((n.get('Label', '') + ' ' + ''.join(n.itertext())).strip()
                           for n in body.findall('./Abstract/AbstractText')),
        authors=_authors(author_nodes), journal=text(body, 'Book/BookTitle' if book else 'Journal/Title'),
        year=year_match.group() if year_match else '', date=date, doi=doi, pmid=pmid,
        pmcid=ids.get('pmc') or ids.get('pmcid', ''),
        isbn='; '.join(unique(''.join(n.itertext()) for n in body.findall('Book/Isbn'))),
        issn=text(body, 'Journal/ISSN') or text(citation, 'MedlineJournalInfo/ISSNLinking'),
        volume=text(body, 'Journal/JournalIssue/Volume'), issue=text(body, 'Journal/JournalIssue/Issue'),
        page=text(body, 'Pagination/MedlinePgn') or '-'.join(filter(None,
            (text(body, 'Pagination/StartPage'), text(body, 'Pagination/EndPage')))),
        keywords=unique(keywords + mesh), language='; '.join(unique(n.text for n in body.findall('Language'))),
        publisher=text(body, 'Book/Publisher/PublisherName'),
        address='; '.join(unique(''.join(n.itertext()) for n in body.findall('./AuthorList/Author/AffiliationInfo/Affiliation'))),
        organization='', reference_type=reference_type, source_identifier=pmid,
        database='PubMed', url=url, _derived_url=True, _derived_type=book or not types)
    return make_record(pmid, record, {'xml': ET.tostring(article, encoding='unicode')})


def europe_pmc_record(raw):
    source, identifier = str(raw['source']), str(raw['id'])
    journal_info = raw.get('journalInfo') or {}
    journal = journal_info.get('journal') or {}
    book = raw.get('bookOrReportDetails') or {}
    authors = (raw.get('authorList') or {}).get('author') or []
    keywords = (raw.get('keywordList') or {}).get('keyword') or []
    mesh = (raw.get('meshHeadingList') or {}).get('meshHeading') or []
    types = (raw.get('pubTypeList') or {}).get('pubType') or []
    if isinstance(types, str):
        types = [types]
    urls = (raw.get('fullTextUrlList') or {}).get('fullTextUrl') or []
    explicit_url = next((item.get('url') for item in urls if item.get('url')), '')
    pmid = identifier if source == 'MED' else str(raw.get('pmid') or '')
    url = explicit_url or f'https://europepmc.org/article/{source}/{identifier}'
    affiliations = []
    for author in authors:
        affiliations.extend(item.get('affiliation', '') for item in
            (author.get('authorAffiliationDetailsList') or {}).get('authorAffiliation') or [])
        if author.get('affiliation'):
            affiliations.append(author['affiliation'])
    title = plain_text(raw.get('title', ''))
    date = raw.get('firstPublicationDate') or journal_info.get('dateOfPublication', '')
    date_year = re.match(r'\d{4}', date or '')
    record = dict(title=title, abstract=plain_text(raw.get('abstractText', '')),
        authors=[name for a in authors
                 if (name := a.get('fullName') or ', '.join(filter(None, (a.get('lastName'), a.get('firstName')))))],
        journal=journal.get('title') or book.get('bookTitle', ''),
        year=raw.get('pubYear') or (date_year.group() if date_year else ''), date=date,
        doi=raw.get('doi', ''), pmid=pmid, pmcid=raw.get('pmcid', ''),
        volume=journal_info.get('volume', ''), issue=journal_info.get('issue', ''), page=raw.get('pageInfo', ''),
        issn='; '.join(unique([journal.get('issn'), journal.get('essn')])), isbn=raw.get('isbn', ''),
        publisher=book.get('publisher', ''),
        keywords=unique(keywords + [m.get('descriptorName', '') for m in mesh]),
        language=raw.get('language', ''), reference_type=_primary_type(types), database='Europe PMC',
        source_identifier=f'{source}:{identifier}', url=url, address='; '.join(unique(affiliations)),
        organization='', _derived_url=not explicit_url, _derived_year=not raw.get('pubYear') and bool(date_year))
    result = make_record(f'{source}:{identifier}', record, raw)
    if not result['authors'] and raw.get('authorString'):
        result['field_status']['authors'] = 'unstructured_source'
    return result


def metadata_for_record(row):
    """Read legacy stage-1 rows without rewriting their original stored response."""
    if row.metadata_version == METADATA_VERSION and row.bibliography:
        if row.raw_sha256 and raw_hash(row.raw) != row.raw_sha256:
            from .errors import ResearchError
            raise ResearchError('原始元数据与保存的哈希不一致，请核对检索记录。',
                                code='source_metadata_changed', status=409)
        return row.bibliography, row.field_status
    parsed = None
    if row.search.source == 'pubmed' and row.raw.get('xml'):
        parsed = pubmed_record(ET.fromstring(row.raw['xml']))
    elif row.search.source == 'europe_pmc' and row.raw.get('id') and row.raw.get('source'):
        parsed = europe_pmc_record(row.raw)
    if parsed:
        return parsed['bibliography'], parsed['field_status']
    fallback = make_record(row.identifier, dict(title=row.title, abstract=row.abstract, authors=row.authors,
        journal=row.journal, year=row.year, doi=row.doi, pmid=row.pmid,
        source_identifier=row.identifier, database=row.search.source), row.raw)
    # No raw source is available: absence cannot be classified as upstream absence.
    statuses = {field: ('legacy_value' if value else 'unknown')
                for field, value in fallback['bibliography'].items()}
    return fallback['bibliography'], statuses


def transfer_record(row, position):
    """Transfer bibliography plus stable provenance; the retained search owns raw XML.

    Linked searches are excluded from retention purges. Never duplicate their
    upstream response, query or complete strategy into every screening record.
    """
    from core.screening.parsers.common import REFERENCE_RECORD_FIELDS
    bibliography, status = metadata_for_record(row)
    normalized = {key: value for key, value in parser_record(bibliography).items()
                  if key in REFERENCE_RECORD_FIELDS}
    return {**normalized, 'source_position': position,
        'source_type': 'PUBMED_XML' if row.search.source == 'pubmed' else 'EUROPE_PMC_JSON',
        '_raw_metadata': {'source_sha256': raw_hash(row.raw),
            'field_status': status, 'metadata_version': METADATA_VERSION,
            'search': {'id': row.search_id, 'source': row.search.source,
                'identifier': row.identifier,
                'record_id': row.pk}}}
