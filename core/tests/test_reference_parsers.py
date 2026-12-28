"""RIS 和内部 XML 文献文件的解析契约。"""

import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from django.test import TestCase

from core.screening.parsers import (
    ReferenceRecordValidationError,
    iter_file,
    parse_file,
    supported_extensions,
    validate_reference_record,
)
from core.screening.parsers.registry import get_parser
from core.screening.parsers.diagnostics import build_parse_report
from core.screening.executors.parse_handler import ParseHandler


FIXTURES = Path(__file__).parent / 'fixtures'


class ParserFixtureTests(TestCase):
    def test_ris_abstract_tag_priority_and_diagnostics(self):
        records = [
            'N2  - First line\n      continued',
            'AB  - Primary\nN2  - Alternate',
            'N2  - Alternate\nAB  - Primary',
            'AB  - N/A\nN2  - Actual abstract',
            'N2  - N/A\nN2  - Second abstract',
            'N1  - Notes only',
            'AB  - 原始记录未提供',
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'records.ris'
            path.write_text(''.join(
                f'TY  - JOUR\nTI  - Title {i}\n{fields}\nER  -\n'
                for i, fields in enumerate(records)
            ), encoding='utf-8')
            parsed = parse_file(str(path))
            report = build_parse_report(str(path), parsed)

        self.assertEqual([row['abstract'] for row in parsed], [
            'First line continued', 'Primary', 'Primary', 'Actual abstract', 'Second abstract', None, None,
        ])
        self.assertEqual(parsed[1]['_raw_metadata']['notes_abstract'], 'Alternate')
        self.assertEqual(report['missing_abstract_entries'], 2)

    def test_medline_other_abstract_and_embase_plain_text(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'records.nbib'
            path.write_text(
                'PMID- 123\nOAB - Other abstract\n      continued\nOABL- eng\n'
                'PMID- 124\nOAB - Translation\nAB  - Primary\n', encoding='utf-8',
            )
            self.assertEqual([row['abstract'] for row in parse_file(str(path))],
                             ['Other abstract continued', 'Primary'])
            path = path.with_suffix('.xml')
            path.write_text(
                '<bibdataset><item><abstracts><abstract>Plain text</abstract></abstracts></item>'
                '<item><abstract><p>First</p><p>Second</p></abstract></item></bibdataset>',
                encoding='utf-8',
            )
            self.assertEqual([row['abstract'] for row in parse_file(str(path))],
                             ['Plain text', 'First\nSecond'])

    def test_iter_file_yields_before_a_later_xml_syntax_error(self):
        content = """<references>
<reference><Title>First record</Title><Abstract>Present</Abstract></reference>
<reference><Title>Broken record</Title>
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'partial.xml'
            path.write_text(content, encoding='utf-8')
            records = iter_file(str(path))
            self.assertEqual(next(records)['title'], 'First record')
            with self.assertRaises(Exception):
                next(records)

    def test_xml_parser_rejects_dtd_and_excessive_nesting(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            dtd_path = Path(temp_dir) / 'dtd.xml'
            dtd_path.write_text(
                '<!DOCTYPE references [<!ENTITY x "boom">]>'
                '<references><reference><Title>&x;</Title></reference></references>',
                encoding='utf-8',
            )
            with self.assertRaisesMessage(ValueError, 'DTD'):
                parse_file(str(dtd_path))

            deep_path = Path(temp_dir) / 'deep.xml'
            deep_path.write_text(
                '<references>' + '<node>' * 128 + '</node>' * 128 + '</references>',
                encoding='utf-8',
            )
            with self.assertRaisesMessage(ValueError, '嵌套深度'):
                parse_file(str(deep_path))

    def test_streaming_report_caps_issue_payload_but_keeps_totals(self):
        content = ''.join(
            f'TY  - JOUR\nTI  - Record {index}\nER  -\n'
            for index in range(3)
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'warnings.ris'
            path.write_text(content, encoding='utf-8')
            report = build_parse_report(
                str(path), iter_file(str(path)), max_issues=1,
            )

        self.assertEqual(report['parsed_entries'], 3)
        self.assertEqual(report['warning_count'], 3)
        self.assertEqual(len(report['issues']), 1)
        self.assertTrue(report['issues_truncated'])

    def test_shared_record_validator_rejects_oversized_fields(self):
        limits = SimpleNamespace(
            max_title_chars=5,
            max_abstract_chars=20,
            max_authors=3,
            max_record_text_chars=50,
        )
        with self.assertRaises(ReferenceRecordValidationError) as raised:
            validate_reference_record({'title': '123456', 'authors': []}, limits)
        self.assertEqual(raised.exception.code, 'title_too_long')

    def test_bibtex_diagnostics_report_silently_skipped_invalid_key(self):
        content = """@article{ValidKey,
title = {Valid title},
abstract = {Present},
}
@article{Invalid Key,
title = {Silently skipped title},
abstract = {Present},
}
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'sample.bib'
            path.write_text(content, encoding='utf-8')
            parsed = parse_file(str(path))
            report = build_parse_report(str(path), parsed)

        self.assertEqual(len(parsed), 1)
        self.assertEqual(report['detected_entries'], 2)
        self.assertEqual(report['parsed_entries'], 1)
        self.assertEqual(report['skipped_entries'], 1)
        self.assertEqual(report['status'], 'partial')
        self.assertEqual(report['error_count'], 1)
        self.assertEqual(report['blocking_error_count'], 0)
        issue = next(item for item in report['issues'] if item['code'] == 'invalid_citation_key')
        self.assertEqual(issue['position'], 2)
        self.assertEqual(issue['line'], 5)
        self.assertEqual(issue['identifier'], 'Invalid Key')

    def test_bibtex_extended_bibliography_fields_are_normalized(self):
        content = """@article{CompleteKey,
title = {Complete title},
author = {Zhang, San and Li, Si},
keywords = {diagnosis, evidence; review},
language = {English},
publisher = {Example Publisher},
organization = {Example Organization},
database = {Example Database},
issn = {1234-5678},
isbn = {978-1},
pmid = {12345678},
pmcid = {PMC123456},
abstract = {Present}
}
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'complete.bib'
            path.write_text(content, encoding='utf-8')
            parsed = parse_file(str(path))[0]

        self.assertEqual(parsed['keywords'], ['diagnosis', 'evidence', 'review'])
        self.assertEqual(parsed['language'], 'English')
        self.assertEqual(parsed['publisher'], 'Example Publisher')
        self.assertEqual(parsed['organization'], 'Example Organization')
        self.assertEqual(parsed['database'], 'Example Database')
        self.assertEqual(parsed['issn'], '1234-5678')
        self.assertEqual(parsed['isbn'], '978-1')
        self.assertEqual(parsed['pmid'], '12345678')
        self.assertEqual(parsed['pmcid'], 'PMC123456')

    def test_diagnostics_count_missing_abstract_without_marking_record_skipped(self):
        content = """TY  - JOUR
TI  - Has abstract
AB  - Abstract text
ER  -
TY  - JOUR
TI  - Missing abstract
ER  -
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'sample.ris'
            path.write_text(content, encoding='utf-8')
            parsed = parse_file(str(path))
            report = build_parse_report(str(path), parsed)

        self.assertEqual(report['detected_entries'], 2)
        self.assertEqual(report['parsed_entries'], 2)
        self.assertEqual(report['skipped_entries'], 0)
        self.assertEqual(report['missing_abstract_entries'], 1)
        self.assertEqual(report['status'], 'warning')
        missing = [item for item in report['issues'] if item['code'] == 'missing_abstract']
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0]['position'], 2)

    def test_registry_exposes_all_supported_extensions(self):
        self.assertEqual(
            supported_extensions(),
            ['.bib', '.bibtex', '.ciw', '.doc', '.docx', '.enw', '.medline', '.nbib', '.ris', '.txt', '.xml'],
        )
        self.assertEqual(get_parser('example.ris').__module__, 'core.screening.parsers.ris')
        self.assertEqual(get_parser('example.xml').__module__, 'core.screening.parsers.xml')

    def test_registry_rejects_unsupported_extension(self):
        with self.assertRaisesMessage(ValueError, '不支持的文件格式: .pdf'):
            get_parser('example.pdf')

    def test_ris_fixture_normalizes_core_fields(self):
        result = parse_file(str(FIXTURES / 'references' / 'sample.ris'))
        self.assertEqual(len(result), 1)
        self.assertEqual(
            {key: result[0][key] for key in ('title', 'authors', 'journal', 'year', 'page', 'doi', 'url', 'source_type')},
            {
                'title': 'Diagnostic accuracy of Example Test',
                'authors': ['Zhang, San', 'Li, Si'],
                'journal': 'Journal of Evidence',
                'year': '2024',
                'page': '101-109',
                'doi': '10.1000/example.1',
                'url': 'https://example.org/article',
                'source_type': 'RIS',
            },
        )

    def test_ris_addresses_are_preserved(self):
        content = """TY  - JOUR
TI  - RIS address example
AD  - Department A, University X
AD  - Department B, Hospital Y
ER  -
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / 'address.ris'
            input_path.write_text(content, encoding='utf-8')
            parsed = parse_file(str(input_path))

        expected = 'Department A, University X; Department B, Hospital Y'
        self.assertEqual(parsed[0]['address'], expected)

    def test_ris_extended_bibliography_fields_are_preserved(self):
        content = """TY  - JOUR
TI  - Extended RIS example
KW  - diagnosis
KW  - evidence
LA  - English
PB  - Example Publisher
SN  - 1234-5678
AN  - 12345678
C2  - PMC123456
C1  - Example Organization
DB  - PubMed
DA  - 2026/10/14
ER  -
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / 'extended.ris'
            input_path.write_text(content, encoding='utf-8')
            parsed = parse_file(str(input_path))[0]

        self.assertEqual(parsed['keywords'], 'diagnosis; evidence')
        self.assertEqual(parsed['language'], 'English')
        self.assertEqual(parsed['publisher'], 'Example Publisher')
        self.assertEqual(parsed['issn'], '1234-5678')
        self.assertEqual(parsed['pmid'], '12345678')
        self.assertEqual(parsed['pmcid'], 'PMC123456')
        self.assertEqual(parsed['organization'], 'Example Organization')
        self.assertEqual(parsed['database'], 'PubMed')
        self.assertEqual(parsed['date'], '2026/10/14')

    def test_internal_xml_fixture_normalizes_core_fields(self):
        result = parse_file(str(FIXTURES / 'references' / 'sample.xml'))
        self.assertEqual(len(result), 1)
        self.assertEqual(
            {key: result[0][key] for key in ('title', 'authors', 'journal', 'year', 'doi', 'url', 'type')},
            {
                'title': 'Internal XML Example',
                'authors': ['Wang, Wu', 'Zhao, Liu'],
                'journal': 'Clinical Evidence',
                'year': '2023',
                'doi': '10.1000/example.2',
                'url': 'https://example.org/xml',
                'type': 'XML',
            },
        )

    def test_internal_xml_round_trip_fields_are_all_read(self):
        content = """<?xml version="1.0" encoding="UTF-8"?>
<References><Reference id="1" decision="included" manual_override="no">
<ReferenceType>Journal Article</ReferenceType><Title>Complete XML</Title>
<Authors>Zhang, San; Li, Si</Authors><Year>2026</Year><Journal>Journal</Journal>
<Volume>12</Volume><Issue>3</Issue><Page>101-109</Page><Date>2026-10-14</Date>
<Doi>10.1000/complete</Doi><PMID>123</PMID><PMCID>PMC123</PMCID>
<ISBN>978-1</ISBN><ISSN>1234-5678</ISSN><Abstract>Abstract</Abstract>
<URL>https://example.test</URL><Address>Address</Address><Keywords>A; B</Keywords>
<Language>English</Language><Publisher>Publisher</Publisher><Database>Database</Database>
<Organization>Organization</Organization><SourceIdentifier>SRC-123</SourceIdentifier>
</Reference></References>"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'complete.xml'
            path.write_text(content, encoding='utf-8')
            parsed = parse_file(str(path))[0]

        self.assertEqual(parsed['reference_type'], 'Journal Article')
        self.assertEqual(parsed['volume'], '12')
        self.assertEqual(parsed['issue'], '3')
        self.assertEqual(parsed['page'], '101-109')
        self.assertEqual(parsed['date'], '2026-10-14')
        self.assertEqual(parsed['pmid'], '123')
        self.assertEqual(parsed['pmcid'], 'PMC123')
        self.assertEqual(parsed['isbn'], '978-1')
        self.assertEqual(parsed['issn'], '1234-5678')
        self.assertEqual(parsed['keywords'], 'A; B')
        self.assertEqual(parsed['publisher'], 'Publisher')
        self.assertEqual(parsed['database'], 'Database')
        self.assertEqual(parsed['organization'], 'Organization')
        self.assertEqual(parsed['source_identifier'], 'SRC-123')

    def test_endnote_accession_number_is_not_assumed_to_be_pmid(self):
        content = """%0 Journal Article
%T Accession example
%M WOS:000123456
%@ 1234-5678
%W Web of Science
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'accession.enw'
            path.write_text(content, encoding='utf-8')
            parsed = parse_file(str(path))[0]

        self.assertEqual(parsed['source_identifier'], 'WOS:000123456')
        self.assertEqual(parsed['pmid'], '')
        self.assertEqual(parsed['issn'], '1234-5678')

    def test_endnote_book_serial_number_is_normalized_as_isbn(self):
        content = """%0 Book
%T Book example
%@ 978-1-2345-6789-0
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'book.enw'
            path.write_text(content, encoding='utf-8')
            parsed = parse_file(str(path))[0]

        self.assertEqual(parsed['isbn'], '978-1-2345-6789-0')
        self.assertEqual(parsed['issn'], '')

    def test_nbib_is_parsed_in_one_pass_without_losing_record_boundaries(self):
        content = """PMID- 1001
TI  - First title
FAU - Zhang, San
FAU - Li, Si
AB  - First abstract
      continued text
DP  - 2025 Jan

PMID- 1002
TI  - Second title
AU  - Wang W
DP  - 2024
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'sample.nbib'
            path.write_text(content, encoding='utf-8')
            parsed = parse_file(str(path))

        self.assertEqual([item['title'] for item in parsed], ['First title', 'Second title'])
        self.assertEqual(parsed[0]['authors'], ['Zhang, San', 'Li, Si'])
        self.assertEqual(parsed[0]['abstract'], 'First abstract continued text')
        self.assertEqual(parsed[0]['year'], '2025')
        self.assertEqual(parsed[1]['url'], 'https://pubmed.ncbi.nlm.nih.gov/1002')

    def test_ciw_normalizes_records_as_the_stream_is_consumed(self):
        content = """PT J
AU Zhang S
TI First title
AB First line
  continued text
PY 2025
ER

PT J
AU Wang W
TI Second title
DI 10.1000/example
ER
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'sample.ciw'
            path.write_text(content, encoding='utf-8')
            parsed = parse_file(str(path))

        self.assertEqual([item['title'] for item in parsed], ['First title', 'Second title'])
        self.assertEqual(parsed[0]['abstract'], 'First line continued text')
        self.assertEqual(parsed[0]['source_position'], 1)
        self.assertEqual(parsed[1]['url'], 'https://doi.org/10.1000/example')

    def test_ciw_c1_and_rp_addresses_are_preserved(self):
        content = """PT J
TI C1 address
C1 Department A, University X
C1 Department B, Hospital Y
ER

PT J
TI RP fallback address
RP Corresponding Author, Institute Z
ER
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / 'address.ciw'
            input_path.write_text(content, encoding='utf-8')
            parsed = parse_file(str(input_path))

        expected_c1 = 'Department A, University X; Department B, Hospital Y'
        self.assertEqual(parsed[0]['address'], expected_c1)
        self.assertEqual(parsed[1]['address'], 'Corresponding Author, Institute Z')

    def test_endnote_xml_stream_parser_preserves_nested_fields(self):
        content = """<?xml version="1.0" encoding="UTF-8"?>
<xml><records><record>
  <rec-number>7</rec-number><ref-type name="Journal Article" />
  <contributors><authors><author>Zhang, San</author></authors></contributors>
  <titles><title>EndNote title</title><secondary-title>Example Journal</secondary-title></titles>
  <dates><year>2025</year></dates><electronic-resource-num>doi:10.1000/endnote.</electronic-resource-num>
</record></records></xml>"""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'endnote.xml'
            path.write_text(content, encoding='utf-8')
            parsed = parse_file(str(path))

        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]['title'], 'EndNote title')
        self.assertEqual(parsed[0]['authors'], ['Zhang, San'])
        self.assertEqual(parsed[0]['year'], '2025')
        self.assertEqual(parsed[0]['doi'], '10.1000/endnote')

    def test_embase_xml_normalizes_namespaced_fields_and_deduplicates_authors(self):
        path = FIXTURES / 'references' / 'sample_embase.xml'
        parsed = parse_file(str(path))
        report = build_parse_report(str(path), parsed)

        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]['title'], 'Embase diagnostic study')
        self.assertEqual(parsed[0]['authors'], ['Alpha A.', 'Beta B.', 'Gamma C.'])
        self.assertEqual(parsed[0]['journal'], 'Evidence Journal')
        self.assertEqual(parsed[0]['year'], '2026')
        self.assertEqual(parsed[0]['volume'], '12')
        self.assertEqual(parsed[0]['issue'], '3')
        self.assertEqual(parsed[0]['page'], '101')
        self.assertEqual(parsed[0]['date'], '2026-02-08')
        self.assertEqual(parsed[0]['doi'], '10.1000/embase.1')
        self.assertEqual(parsed[0]['source_identifier'], '100001')
        self.assertEqual(parsed[0]['source_type'], 'EMBASE_XML')
        self.assertEqual(parsed[0]['abstract'], 'First abstract paragraph.')
        self.assertEqual(report['detected_entries'], 2)
        self.assertEqual(report['parsed_entries'], 2)
        self.assertEqual(report['skipped_entries'], 0)
        self.assertEqual(report['missing_abstract_entries'], 1)
        self.assertEqual(report['status'], 'warning')
        self.assertEqual(report['issues'][0]['position'], 2)

    def test_parse_handler_counts_records_and_collects_matching_diagnostics_for_embase_xml(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_dir = root / 'input'
            input_dir.mkdir()
            source = FIXTURES / 'references' / 'sample_embase.xml'
            (input_dir / source.name).write_bytes(source.read_bytes())
            handler = ParseHandler.__new__(ParseHandler)
            handler.logger = MagicMock()
            handler._update_parse_progress = lambda *args, **kwargs: None

            count = handler._run_parser(input_dir)

        self.assertEqual(count, 2)
        self.assertEqual(len(handler._parse_reports), 1)
        self.assertEqual(handler._parse_reports[0]['detected_entries'], 2)
        self.assertEqual(handler._parse_reports[0]['parsed_entries'], 2)

    def test_parse_handler_fails_when_no_usable_records_are_generated(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / 'unsupported.xml'
            source.write_text('<unsupported><entry /></unsupported>', encoding='utf-8')

            handler = ParseHandler.__new__(ParseHandler)
            handler.workspace = root / 'workspace'
            handler.logger = MagicMock()
            handler._get_upload_files = lambda: [SimpleNamespace(
                filename=source.name,
                file=SimpleNamespace(path=str(source)),
            )]
            handler.check_stop_signal = lambda: False
            handler._save_parse_reports = MagicMock()
            handler._write_final_stats = MagicMock()
            handler._update_parse_progress = MagicMock()

            success = handler.execute()

        self.assertFalse(success)
        handler._save_parse_reports.assert_called_once()
        self.assertEqual(handler._parse_reports[0]['status'], 'failed')
        self.assertEqual(handler._parse_reports[0]['parsed_entries'], 0)
        self.assertEqual(handler._update_parse_progress.call_args.args[0], 'failed')
        self.assertEqual(handler._write_final_stats.call_args.kwargs['progress_phase'], 'failed')

    def test_parse_handler_does_not_write_merged_or_split_outputs(self):
        ris = """TY  - JOUR
TI  - First
ER  -
TY  - JOUR
TI  - Second
ER  -
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_dir = root / 'input'
            input_dir.mkdir()
            (input_dir / 'sample.ris').write_text(ris, encoding='utf-8')
            handler = ParseHandler.__new__(ParseHandler)
            handler._update_parse_progress = lambda *args, **kwargs: None

            count = handler._run_parser(input_dir)

        self.assertEqual(count, 2)
        self.assertFalse((root / 'output').exists())
        self.assertFalse((root / 'split').exists())

    def test_parse_handler_accepts_ris_record_when_title_is_missing(self):
        ris = """TY  - JOUR
TI  - First
ER  -
TY  - JOUR
JO  - Journal Without Title
ER  -
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_dir = root / 'input'
            input_dir.mkdir()
            (input_dir / 'missing-title.ris').write_text(ris, encoding='utf-8')
            handler = ParseHandler.__new__(ParseHandler)
            handler._update_parse_progress = lambda *args, **kwargs: None

            count = handler._run_parser(input_dir)

        self.assertEqual(count, 2)
        self.assertEqual(handler._parse_reports[0]['parsed_entries'], 2)
