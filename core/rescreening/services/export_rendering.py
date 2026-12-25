"""Streaming bibliography/PDF renderers; task lifecycle and snapshots live in exports.py."""
import hashlib
import json
import csv
import re
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from django.conf import settings
from core.rescreening.errors import RescreenError


def _text(value):
    return json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value if value is not None else '')


def _xml_text(value):
    # XML 1.0 excludes control chars; JSONL remains the lossless original representation.
    return ''.join(c for c in _text(value) if c in '\t\n\r' or '\u0020' <= c <= '\ud7ff' or '\ue000' <= c <= '\ufffd' or '\U00010000' <= c <= '\U0010ffff')


def write_export(job, path, tick):
    import xml.etree.ElementTree as ET
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from core.screening.exporters.ris import ScreeningRisExporter
    items = job.items.select_related('asset').order_by('pk').iterator(chunk_size=100)
    if job.format == 'xlsx':
        from openpyxl.worksheet._writer import WorksheetWriter, ALL_TEMP_FILES
        workbook = Workbook(write_only=True)
        job._export_workbook = workbook
        def sheet(name, columns=None):
            result = workbook.create_sheet(name)
            if columns:
                from openpyxl.utils import get_column_letter
                result.freeze_panes = 'F2'
                for index, column in enumerate(columns, 1):
                    result.column_dimensions[get_column_letter(index)].width = 55 if column in ('Title', 'Abstract', 'ai_reason') else 22
            # Keep openpyxl XML in this job's private spool too, so hard-kill orphans can expire.
            result._writer = WorksheetWriter(result, out=str(path.parent / f'sheet_{len(workbook.worksheets)}.xml'))
            result._writer.write_top()
            ALL_TEMP_FILES.append(result._writer.out)
            return result
        overflow_count, overflow_number = 1, 1
        from core.screening.exporters.common import SCREENING_RESULT_COLUMNS, SCREENING_BIBLIOGRAPHY_COLUMNS, _lookup_criteria_id
        from core.screening.exporters.excel import ScreeningExcelExporter
        # Source filenames and internal identifiers remain in the lossless appendix.
        bibliography_columns = [(name, key) for name, key in SCREENING_BIBLIOGRAPHY_COLUMNS
                                if key not in ('database', 'source_identifier')]
        extra_columns = ('fulltext_status', 'fulltext_pages', 'ai_suggestion', 'ai_reason', 'review_note', 'review_status', 'decision_source')
        reserved = {*SCREENING_RESULT_COLUMNS, *(name for name, _ in bibliography_columns), *extra_columns}
        extracted_names = []
        # Read only the two small JSON subfields, never materialize all snapshots.
        for index, (definitions, extracted) in enumerate(job.items.order_by('pk').values_list(
                'payload__raw_metadata__source_field_definitions',
                'payload__raw_metadata__source_extracted_fields').iterator(chunk_size=100)):
            fields = (definitions or {}).get('metadata', {}).get('fields', []) if isinstance(definitions, dict) else []
            names = [field.get('name') for field in fields if isinstance(field, dict)]
            names += list(extracted) if isinstance(extracted, dict) else []
            for name in names:
                if isinstance(name, str) and name and name not in extracted_names:
                    extracted_names.append(name)
            if index % 100 == 0:
                tick(0)
        extracted_columns = {name: f'extracted:{name}' if name in reserved else name for name in extracted_names}
        headers = [*SCREENING_RESULT_COLUMNS, *(name for name, _ in bibliography_columns),
                   *extracted_columns.values(), *extra_columns]
        main = sheet('复筛结果', headers)
        overflow = sheet('长字段与原始元数据')
        from openpyxl.styles import Font, PatternFill, Alignment
        heading = []
        for name in headers:
            value = WriteOnlyCell(main, name)
            value.data_type = 's'
            value.font = Font(bold=True, color='334155')
            value.fill = PatternFill('solid', fgColor='EEF2FF')
            value.alignment = Alignment(vertical='center')
            heading.append(value)
        main.append(heading)
        overflow.append(['reference_id', 'field', 'part', 'text（按 part 拼接还原）'])

        def cell(sheet, value):
            result = WriteOnlyCell(sheet, value=ILLEGAL_CHARACTERS_RE.sub('', _text(value)))
            result.data_type = 's'  # Prevent formulas/URLs from becoming executable cells.
            return result

        def append_overflow(reference_id, key, part, value):
            nonlocal overflow, overflow_count, overflow_number
            if overflow_count >= 1000000:
                overflow_number += 1
                overflow = sheet(f'长字段与原始元数据_{overflow_number}')
                overflow.append(['reference_id', 'field', 'part', 'text（按 part 拼接还原）'])
                overflow_count = 1
            overflow.append([reference_id, cell(overflow, key), part, cell(overflow, value)])
            overflow_count += 1

        for index, item in enumerate(items, 1):
            p = item.payload
            review = p.get('review') or {}
            decision = p.get('decision', 'pending')
            reason = p.get('decision_reason', review.get('exclusion_reason', '')) if decision == 'excluded' else ''
            human = p.get('decision_source') == 'human' if 'decision_source' in p else bool(review) and not p.get('needs_reconfirmation')
            criteria = [row.get('text', '') if isinstance(row, dict) else str(row) for row in p.get('criteria', [])]
            fulltext = p.get('fulltext') or {}
            values = {
                'id': index,
                'include_or_not': {'included': 'yes', 'excluded': 'no'}.get(decision, decision),
                'manual_override': 'yes' if human and p.get('ai_suggestion') and review.get('decision') != p['ai_suggestion'] else 'no',
                'exclusion_reason_id': _lookup_criteria_id(reason, criteria), 'exclusion_reason': reason,
                **{name: ScreeningExcelExporter._cell_value(p['bibliography'].get(key, '')) for name, key in bibliography_columns},
                **{column: ScreeningExcelExporter._cell_value((p.get('raw_metadata', {}).get('source_extracted_fields') or {}).get(name, ''))
                   for name, column in extracted_columns.items()},
                'fulltext_status': '已获取' if fulltext.get('status') == 'ready' else '未获取',
                'fulltext_pages': fulltext.get('page_count') or '', 'ai_suggestion': p.get('ai_suggestion') or '',
                'ai_reason': '\n'.join(f"{row.get('model_id', '')}: {row.get('reason', '')}" for row in p.get('model_results', []) if row.get('status') == 'completed' and row.get('reason')),
                'review_note': '\n'.join(row['text'] for row in p.get('notes', [])) or review.get('note', ''),
                'review_status': '需重新确认' if p.get('needs_reconfirmation') else '已确认' if review else '未审阅',
                'decision_source': {'human': '人工决定', 'ai': 'AI 建议', 'none': '未判定'}.get(p.get('decision_source'), '人工决定' if human else '未判定'),
            }
            cells = []
            for key in headers:
                value = _text(values.get(key, ''))
                if len(value) > 15000:
                    for part, offset in enumerate(range(0, len(value), 15000), 1):
                        append_overflow(item.reference_id_snapshot, key, part, value[offset:offset+15000])
                    value = '完整内容见长字段与原始元数据工作表'
                cells.append(cell(main, value))
            main.append(cells)
            # Preserve unmapped vendor fields and AI extraction fields without inventing columns.
            value = json.dumps(p, ensure_ascii=False)
            for part, offset in enumerate(range(0, len(value), 15000), 1):
                append_overflow(item.reference_id_snapshot, 'complete_record_json', part, value[offset:offset+15000])
            tick(index)
        workbook.save(path)
    elif job.format == 'pdf':
        if not job.items.filter(asset__isnull=False).exists():
            raise RescreenError('no_fulltext_files', '所选文献没有可打包的 PDF，请先获取并绑定全文，或调整导出范围。', status=409)
        with ZipFile(path, 'w', compression=ZIP_DEFLATED, allowZip64=True) as archive:
            manifest_path = path.with_suffix('.manifest.json')
            catalog_path = path.with_suffix('.catalog.csv')
            total, available = 0, 0
            with manifest_path.open('w', encoding='utf-8') as manifest, catalog_path.open('w', encoding='utf-8-sig', newline='') as catalog:
                writer = csv.writer(catalog)
                writer.writerow(['序号', '文献题名', '全文文件', '状态'])
                manifest.write(json.dumps({'mode': job.mode, 'scope': job.scope, 'fingerprint': job.fingerprint})[:-1] + ', "files": [\n')
                for index, item in enumerate(items, 1):
                    title = item.payload['bibliography']['title']
                    entry = {'reference_id': item.reference_id_snapshot, 'title': title, 'file': None,
                             'decision': item.payload['decision'], 'decision_source': item.payload.get('decision_source', '')}
                    if item.asset:
                        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', title).strip(' .') or '未命名文献'
                        stem = stem.encode('utf-8')[:180].decode('utf-8', errors='ignore').rstrip(' .')
                        name = f'{index:04d}_{stem}.pdf'
                        entry['file'] = name
                        entry['sha256'] = item.asset.sha256
                        checksum = hashlib.sha256()
                        with item.asset.raw_file.storage.open(item.asset.raw_file.name, 'rb') as source, archive.open(name, 'w', force_zip64=True) as target:
                            while body := source.read(1024*1024):
                                total += len(body)
                                if total > settings.RESCREEN_EXPORT_MAX_BYTES:
                                    raise RescreenError('export_too_large', 'PDF 包超过大小上限。', status=413)
                                checksum.update(body)
                                target.write(body)
                                tick(index-1)
                        if checksum.hexdigest() != item.asset.sha256:
                            raise RescreenError('asset_checksum_mismatch', '全文文件校验失败，导出已中止。')
                        available += 1
                    safe_title = "'" + title if title.lstrip().startswith(('=', '+', '-', '@')) else title
                    writer.writerow([index, safe_title, entry['file'] or '', '已打包' if entry['file'] else '未获取全文'])
                    manifest.write((',' if index > 1 else '') + json.dumps(entry, ensure_ascii=False) + '\n')
                    tick(index)
                manifest.write(']}\n')
            archive.write(manifest_path, 'manifest.json')
            archive.write(catalog_path, '文件清单.csv')
            archive.writestr('阅读说明.txt', f'本包包含 {available} 份 PDF，已直接放在压缩包根目录，并按文献题名命名。\n文件清单.csv 可查看所选文献与缺失全文；manifest.json 为机器可读校验清单。\n')
    else:
        with open(path, 'w', encoding='utf-8') as output:
            if job.format == 'xml':
                output.write(f'<?xml version="1.0" encoding="UTF-8"?>\n<References mode="{job.mode}" scope="{job.scope}">\n')
            for index, item in enumerate(items, 1):
                p = item.payload
                if job.format == 'metadata':
                    output.write(json.dumps(p, ensure_ascii=False) + '\n')
                elif job.format == 'xml':
                    node = ET.Element('Reference', {'id': str(item.reference_id_snapshot), 'decision': p['decision']})
                    from core.screening.exporters.xml import ScreeningXmlExporter
                    # Same public bibliography tags as initial screening; retain full JSON alongside.
                    mapping = dict(zip((field for field,tag in ScreeningXmlExporter.FIELD_TAGS),
                        ('publication_type', 'title', 'authors', 'publication_year', 'journal', 'volume', 'issue', 'pages',
                         'publication_date', 'doi', 'pmid', 'pmcid', 'isbn', 'issn', 'abstract', 'url', 'address',
                         'keywords', 'language', 'publisher', 'database', 'organization', 'source_identifier')))
                    for field, tag in ScreeningXmlExporter.FIELD_TAGS:
                        value = p['bibliography'][mapping[field]]
                        if field == 'Author':
                            authors = ET.SubElement(node, tag)
                            for author in value:
                                ET.SubElement(authors, 'Author').text = _xml_text(author)
                            continue
                        if field == 'Keywords':
                            value = '; '.join(value)
                        ET.SubElement(node, tag).text = _xml_text(value)
                    for key, value in p.items():
                        ET.SubElement(node, key).text = _xml_text(value)
                    output.write(ET.tostring(node, encoding='unicode') + '\n')
                else:
                    from io import StringIO
                    b = p['bibliography']
                    fields = {field: b[key] for field, key in [('Title','title'), ('Author','authors'), ('Year','publication_year'),
                        ('Journal','journal'), ('Volume','volume'), ('Issue','issue'), ('Page','pages'), ('Date','publication_date'),
                        ('Doi','doi'), ('PMID','pmid'), ('PMCID','pmcid'), ('ISBN','isbn'), ('ISSN','issn'), ('Abstract','abstract'),
                        ('URL','url'), ('Address','address'), ('Keywords','keywords'), ('Language','language'), ('Publisher','publisher'),
                        ('Database','database'), ('Organization','organization'), ('SourceIdentifier','source_identifier'), ('ReferenceType','publication_type')]}
                    # Newlines must not inject additional RIS records/tags. Spaces preserve reading order.
                    fields = {k: [str(x).replace('\n',' ').replace('\r',' ') for x in v] if isinstance(v,list)
                              else str(v).replace('\n',' ').replace('\r',' ') for k,v in fields.items()}
                    record = StringIO()
                    ScreeningRisExporter(None)._write_record(record, {}, fields)
                    output.write(record.getvalue().removesuffix('ER  -\n'))
                    output.write('N1  - MetaFlow ' + json.dumps(p, ensure_ascii=False) + '\nER  -\n')
                tick(index)
            if job.format == 'xml':
                output.write('</References>\n')

