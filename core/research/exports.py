"""Bibliographic exports; the lossless screening transfer is separate from RIS/NBIB."""
import io
import json
import textwrap
import xml.etree.ElementTree as ET
from core.bibliography import parser_record
from core.screening.exporters.ris import ScreeningRisExporter
from .metadata import metadata_for_record, transfer_record
from .pubmed_export import source_fields


def iter_records(records):
    return records.iterator(chunk_size=200) if hasattr(records, 'iterator') else iter(records)


def records_for_run(run):
    for record in run.records.order_by('pk').iterator(chunk_size=200):
        record.search = run
        yield record


def clean(value):
    return ' '.join(str(value or '').split())


def export_bibliography(row):
    bibliography, _ = metadata_for_record(row)
    # RIS importers interpret semicolons as keyword separators. Apply the same
    # split to both downloads while retaining the original source snapshot.
    return {**bibliography, 'keywords': list(dict.fromkeys(
        part.strip() for value in bibliography['keywords'] for part in value.split(';') if part.strip()))}


def ris_chunks(records):
    exporter = ScreeningRisExporter(None)
    known_types = {'Journal Article', 'Review', 'Clinical Trial', 'Book', 'Book Chapter',
                   'Conference Paper', 'Thesis', 'Report', 'Web Page'}
    for row in iter_records(records):
        bibliography = export_bibliography(row)
        record = parser_record(bibliography)
        record = {k: [clean(v) for v in value] if isinstance(value, list) else clean(value)
                  for k, value in record.items()}
        output = io.StringIO()
        exporter._write_record(output, record, {'ReferenceType': bibliography['publication_type']})
        value = output.getvalue()
        if bibliography['publication_type'] not in known_types:
            value = value.replace('TY  - JOUR\n', 'TY  - GEN\n', 1)
        original = source_fields(row.raw) if row.search.source == 'pubmed' else {}
        extras = ''.join(f'N1  - Publication type: {clean(kind)}\n' for kind in original.get('PT', []))
        extras += ''.join(f'KW  - {clean(heading)}\n' for heading in original.get('MH', []) if '/' in heading or '*' in heading)
        value = value.replace('ER  -\n', extras + 'ER  -\n')
        yield (value + '\n').encode('utf-8')


def ris_bytes(records):
    return b''.join(ris_chunks(records))


def nbib_chunks(records):
    for row in iter_records(records):
        b = export_bibliography(row)
        fields = [('PMID', b['pmid']), ('TI', b['title']), ('AB', b['abstract']),
            ('DP', b['publication_date'] or b['publication_year']), ('JT', b['journal']),
            ('VI', b['volume']), ('IP', b['issue']), ('PG', b['pages']), ('IS', b['issn']),
            ('ISBN', b['isbn']), ('PMC', b['pmcid']), ('PT', b['publication_type']),
            ('LA', b['language']), ('PB', b['publisher']), ('AD', b['address']),
            ('CN', b['organization']), ('URL', b['url']), ('DB', b['database']),
            ('AID', f"{b['doi']} [doi]" if b['doi'] else '')]
        fields.extend(('FAU', author) for author in b['authors'])
        fields.extend(('OT', keyword) for keyword in b['keywords'])
        original = source_fields(row.raw) if row.search.source == 'pubmed' else {}
        # Both downloads use the same bibliography. Do not replace full names or
        # deduplicated affiliations with a second, differently normalized source map.
        types = list(dict.fromkeys([b['publication_type'], *original.get('PT', [])]))
        fields = [(tag, value) for tag, value in fields if tag != 'PT']
        fields.extend(('PT', value) for value in types if value)
        fields.extend(('MH', value) for value in original.get('MH', []))
        fields.extend(('AU', value) for value in original.get('AU', []))
        # Put the author block before publication/indexing fields for importers
        # that expect the usual PubMed field order. Use six-space continuations.
        order = ['PMID', 'TI', 'DP', 'JT', 'VI', 'IP', 'PG', 'FAU', 'AU', 'AD', 'LA', 'PT',
                 'AB', 'IS', 'ISBN', 'AID', 'PMC', 'PB', 'CN', 'URL', 'DB', 'OT', 'MH']
        fields.sort(key=lambda item: order.index(item[0]) if item[0] in order else len(order))
        output = []
        for tag, value in fields:
            if value:
                output.append(textwrap.fill(clean(value), width=78,
                    initial_indent=f'{tag:<4}- ', subsequent_indent='      ',
                    break_long_words=False, break_on_hyphens=False) + '\n')
        yield (''.join(output) + '\n').encode('utf-8')


def write_transfer(output, records, *, validate=None, max_bytes=None):
    """XML framing + JSON records preserve Unicode, lists, and arbitrary raw metadata."""
    output.write(b'<?xml version="1.0" encoding="UTF-8"?>\n<LiteratureSearchTransfer version="1">\n')
    for position, row in enumerate(iter_records(records), 1):
        record = transfer_record(row, position)
        if validate:
            validate(record)
        node = ET.Element('Record')
        node.text = json.dumps(record, ensure_ascii=False, separators=(',', ':'))
        chunk = ET.tostring(node, encoding='utf-8')
        if max_bytes is not None and output.tell() + len(chunk) + 40 > max_bytes:
            from .errors import ResearchError
            raise ResearchError('完整书目快照超过初筛文件大小限制，请缩小检索范围后重试。',
                                code='search_transfer_too_large', status=413)
        output.write(chunk)
        output.write(b'\n')
    output.write(b'</LiteratureSearchTransfer>\n')


def write_transfer_parts(records, *, open_stream, max_file_bytes, max_total_bytes, max_files, validate=None):
    """Split only between records; every part remains a standalone lossless XML.

    Streams are owned by the caller's ExitStack, including on validation failure.
    Both physical XML framing and all source metadata count toward the budgets.
    """
    header = b'<?xml version="1.0" encoding="UTF-8"?>\n<LiteratureSearchTransfer version="1">\n'
    footer = b'</LiteratureSearchTransfer>\n'
    parts, completed_bytes = [], 0

    def fail():
        from .errors import ResearchError
        raise ResearchError('完整书目快照超过初筛文件或总量限制，请缩小检索范围后重试。',
                            code='search_transfer_too_large', status=413)

    def new_part():
        if len(parts) >= max_files or len(header) + len(footer) > max_file_bytes:
            fail()
        stream = open_stream()
        stream.write(header)
        parts.append(stream)
        return stream

    stream = new_part()
    for position, row in enumerate(iter_records(records), 1):
        record = transfer_record(row, position)
        if validate:
            validate(record)
        node = ET.Element('Record')
        node.text = json.dumps(record, ensure_ascii=False, separators=(',', ':'))
        chunk = ET.tostring(node, encoding='utf-8') + b'\n'
        if len(header) + len(chunk) + len(footer) > max_file_bytes:
            fail()
        if stream.tell() + len(chunk) + len(footer) > max_file_bytes:
            stream.write(footer)
            completed_bytes += stream.tell()
            stream = new_part()
        if completed_bytes + stream.tell() + len(chunk) + len(footer) > max_total_bytes:
            fail()
        stream.write(chunk)
    if completed_bytes + stream.tell() + len(footer) > max_total_bytes:
        fail()
    stream.write(footer)
    return parts
