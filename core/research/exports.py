"""Bibliographic exports; the lossless screening transfer is separate from RIS/NBIB."""
import io
import json
import xml.etree.ElementTree as ET
from core.bibliography import parser_record
from core.screening.exporters.ris import ScreeningRisExporter
from .metadata import metadata_for_record, transfer_record


def iter_records(records):
    return records.iterator(chunk_size=200) if hasattr(records, 'iterator') else iter(records)


def records_for_run(run):
    for record in run.records.order_by('pk').iterator(chunk_size=200):
        record.search = run
        yield record


def clean(value):
    return ' '.join(str(value or '').split())


def ris_chunks(records):
    exporter = ScreeningRisExporter(None)
    known_types = {'Journal Article', 'Review', 'Clinical Trial', 'Book', 'Book Chapter',
                   'Conference Paper', 'Thesis', 'Report', 'Web Page'}
    for row in iter_records(records):
        bibliography, _ = metadata_for_record(row)
        record = parser_record(bibliography)
        record = {k: [clean(v) for v in value] if isinstance(value, list) else clean(value)
                  for k, value in record.items()}
        output = io.StringIO()
        exporter._write_record(output, record, {'ReferenceType': bibliography['publication_type']})
        value = output.getvalue()
        if bibliography['publication_type'] not in known_types:
            value = value.replace('TY  - JOUR\n', 'TY  - GEN\n', 1)
        yield (value + '\n').encode('utf-8')


def ris_bytes(records):
    return b''.join(ris_chunks(records))


def nbib_chunks(records):
    for row in iter_records(records):
        b, _ = metadata_for_record(row)
        fields = [('PMID', b['pmid']), ('TI', b['title']), ('AB', b['abstract']),
            ('DP', b['publication_date'] or b['publication_year']), ('JT', b['journal']),
            ('VI', b['volume']), ('IP', b['issue']), ('PG', b['pages']), ('IS', b['issn']),
            ('ISBN', b['isbn']), ('PMC', b['pmcid']), ('PT', b['publication_type']),
            ('LA', b['language']), ('PB', b['publisher']), ('AD', b['address']),
            ('CN', b['organization']), ('URL', b['url']), ('DB', b['database']),
            ('AID', f"{b['doi']} [doi]" if b['doi'] else '')]
        fields.extend(('FAU', author) for author in b['authors'])
        fields.extend(('OT', keyword) for keyword in b['keywords'])
        yield (''.join(f'{tag:<4}- {clean(value)}\n' for tag, value in fields if value) + '\n').encode('utf-8')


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
