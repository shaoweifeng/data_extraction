"""Search bibliography must survive parsing, import, deduplication and export."""
import copy
import io
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import TestCase, SimpleTestCase, override_settings
from rest_framework.test import APIClient

from core.bibliography import BIBLIOGRAPHY_FIELDS, bibliography_snapshot
from core.executors.celery_tasks import execute_async_step
from core.models import Project
from core.research.models import LiteratureSearch, LiteratureRecord, SearchStrategy
from core.research.search import parse_pubmed
from core.research.metadata import europe_pmc_record, metadata_for_record, raw_hash
from core.research.exports import write_transfer, ris_bytes, nbib_chunks
from core.research.handoff import source_records_for_reference, source_records_for_group
from core.screening.parsers import parse_xml, parse_ris, parse_nbib
from core.screening.models import ScreeningReference, ReferenceImportBatch
from core.screening.services.dedup_service import create_dedup_run, build_dedup_run
from core.services.project_service import initialize_project

PUBMED_XML = '''<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>12345</PMID>
<Article><Journal><ISSN>1234-5678</ISSN><Title>测试医学期刊</Title><JournalIssue><Volume>12</Volume><Issue>3</Issue><PubDate><Year>2026</Year><Month>Nov</Month><Day>09</Day></PubDate></JournalIssue></Journal>
<ArticleTitle>中文研究 &amp; <i>clinical</i> evidence</ArticleTitle><Pagination><MedlinePgn>101-109</MedlinePgn></Pagination>
<Abstract><AbstractText Label="目的">比较治疗效果。</AbstractText><AbstractText Label="结果">纳入100人。</AbstractText></Abstract>
<AuthorList><Author><LastName>张</LastName><ForeName>三</ForeName><Initials>S</Initials><AffiliationInfo><Affiliation>University X</Affiliation></AffiliationInfo></Author><Author><CollectiveName>研究协作组</CollectiveName><AffiliationInfo><Affiliation>Hospital Y</Affiliation></AffiliationInfo></Author></AuthorList>
<Language>chi</Language><PublicationTypeList><PublicationType>Journal Article</PublicationType><PublicationType>Randomized Controlled Trial</PublicationType></PublicationTypeList></Article>
<KeywordList><Keyword>治疗</Keyword></KeywordList><MeshHeadingList><MeshHeading><DescriptorName>Humans</DescriptorName></MeshHeading></MeshHeadingList></MedlineCitation>
<PubmedData><ArticleIdList><ArticleId IdType="pubmed">12345</ArticleId><ArticleId IdType="doi">10.1234/test</ArticleId><ArticleId IdType="pmc">PMC12345</ArticleId></ArticleIdList><ReferenceList><Reference><ArticleIdList><ArticleId IdType="doi">10.9999/cited</ArticleId></ArticleIdList></Reference></ReferenceList></PubmedData>
</PubmedArticle></PubmedArticleSet>'''
BOOK_XML = '''<PubmedArticleSet><PubmedBookArticle><BookDocument><PMID>67890</PMID><ArticleTitle>一章 &amp; 两个观点</ArticleTitle><Book><BookTitle>循证医学</BookTitle><PubDate><Year>2025</Year></PubDate><Publisher><PublisherName>Medical Press</PublisherName></Publisher><Isbn>978-1-234</Isbn></Book><AuthorList><Author><LastName>Li</LastName><ForeName>Ming</ForeName></Author></AuthorList><Pagination><MedlinePgn>21-30</MedlinePgn></Pagination><Abstract><AbstractText>章节摘要</AbstractText></Abstract></BookDocument></PubmedBookArticle></PubmedArticleSet>'''
EUROPE_RECORD = dict(source='MED', id='12345', title='中文研究 &amp; <i>clinical</i> evidence',
    abstractText='<p>目的 比较治疗效果。</p><p>结果 纳入100人。</p>', doi='10.1234/test', pmcid='PMC12345',
    pubYear='2026', firstPublicationDate='2026-11-09', language='chi', pageInfo='101-109',
    journalInfo=dict(volume='12', issue='3', journal=dict(title='测试医学期刊', issn='1234-5678')),
    authorList=dict(author=[dict(fullName='张, 三', authorAffiliationDetailsList=dict(authorAffiliation=[dict(affiliation='University X')]))]),
    keywordList=dict(keyword=['治疗']), pubTypeList=dict(pubType=['Journal Article']),
    fullTextUrlList=dict(fullTextUrl=[dict(url='https://example.org/fulltext')]))


class SearchMetadataMappingTests(SimpleTestCase):
    def test_same_name_authors_are_not_deduplicated(self):
        xml = '<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID><Article><ArticleTitle>Title</ArticleTitle><AuthorList>'
        author = '<Author><LastName>Wang</LastName><ForeName>Wei</ForeName></Author>'
        xml += author * 2 + '</AuthorList></Article></MedlineCitation></PubmedArticle></PubmedArticleSet>'
        self.assertEqual(parse_pubmed(xml)[0]['authors'], ['Wang, Wei', 'Wang, Wei'])
        raw = copy.deepcopy(EUROPE_RECORD)
        raw['authorList']['author'] *= 2
        self.assertEqual(europe_pmc_record(raw)['authors'], ['张, 三', '张, 三'])

    def test_pubmed_preserves_full_fields_and_own_identifiers(self):
        record = parse_pubmed(PUBMED_XML)[0]
        b = record['bibliography']
        self.assertEqual(set(b), set(BIBLIOGRAPHY_FIELDS))
        self.assertEqual(b['title'], '中文研究 & clinical evidence')
        self.assertEqual(b['authors'], ['张, 三', '研究协作组'])
        self.assertEqual((b['volume'], b['issue'], b['pages']), ('12', '3', '101-109'))
        self.assertEqual(b['publication_date'], '2026-Nov-09')
        self.assertEqual((b['doi'], b['pmid'], b['pmcid']), ('10.1234/test', '12345', 'PMC12345'))
        self.assertEqual(b['issn'], '1234-5678')
        self.assertEqual(b['keywords'], ['治疗', 'Humans'])
        self.assertEqual(b['address'], 'University X; Hospital Y')
        self.assertEqual(record['field_status']['publisher'], 'source_missing')
        self.assertEqual(record['field_status']['url'], 'derived')
        self.assertIn('10.9999/cited', record['raw']['xml'])
        self.assertEqual(record['raw_sha256'], raw_hash(record['raw']))

    def test_book_keeps_type_publisher_isbn_and_pages(self):
        b = parse_pubmed(BOOK_XML)[0]['bibliography']
        self.assertEqual(b['publication_type'], 'Book Chapter')
        self.assertEqual(b['publisher'], 'Medical Press')
        self.assertEqual(b['isbn'], '978-1-234')
        self.assertEqual(b['pages'], '21-30')
        self.assertEqual(b['journal'], '循证医学')
        whole_book = BOOK_XML.replace('一章 &amp; 两个观点', '循证医学')
        self.assertEqual(parse_pubmed(whole_book)[0]['bibliography']['publication_type'], 'Book')

    def test_cited_doi_is_never_substituted_for_missing_own_doi(self):
        xml = PUBMED_XML.replace('<ArticleId IdType="doi">10.1234/test</ArticleId>', '')
        record = parse_pubmed(xml)[0]
        self.assertEqual(record['doi'], '')
        self.assertEqual(record['field_status']['doi'], 'source_missing')

    def test_europe_pmc_retains_raw_json_and_distinguishes_unstructured_authors(self):
        result = europe_pmc_record(EUROPE_RECORD)
        self.assertEqual(result['raw'], EUROPE_RECORD)
        self.assertEqual(result['bibliography']['title'], '中文研究 & clinical evidence')
        self.assertEqual(result['bibliography']['abstract'], '目的 比较治疗效果。\n结果 纳入100人。')
        self.assertEqual(result['bibliography']['publication_date'], '2026-11-09')
        self.assertEqual(result['field_status']['url'], 'present')
        raw = dict(EUROPE_RECORD, authorList={}, authorString='Smith J, Trial Group', bookOrReportDetails=None)
        result = europe_pmc_record(raw)
        self.assertEqual(result['authors'], [])
        self.assertEqual(result['field_status']['authors'], 'unstructured_source')
        raw = copy.deepcopy(EUROPE_RECORD)
        raw['journalInfo']['journal']['essn'] = '8765-4321'
        self.assertEqual(europe_pmc_record(raw)['bibliography']['issn'], '1234-5678; 8765-4321')
        raw['pubYear'] = ''
        raw['pubTypeList'] = {'pubType': ['research-article']}
        mapped = europe_pmc_record(raw)
        self.assertEqual(mapped['bibliography']['publication_type'], 'Journal Article')
        self.assertEqual(mapped['bibliography']['publication_year'], '2026')
        self.assertEqual(mapped['field_status']['publication_year'], 'derived')

    def test_ris_repeated_sn_retains_both_isbn_and_issn(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'serials.ris'
            path.write_text('TY  - CHAP\nTI  - Chapter\nSN  - 9787301234567\nSN  - 1234-5678\nER  -\n')
            record = next(parse_ris(str(path)))
        self.assertEqual(record['isbn'], '9787301234567')
        self.assertEqual(record['issn'], '1234-5678')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'serial-only.ris'
            path.write_text('TY  - CHAP\nTI  - Chapter\nSN  - 1234-5678\nER  -\n')
            record = next(parse_ris(str(path)))
        self.assertIsNone(record['isbn'])
        self.assertEqual(record['issn'], '1234-5678')


class SearchMetadataIntegrationTests(TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.settings_override = override_settings(BASE_DIR=Path(self.root.name),
            MEDIA_ROOT=Path(self.root.name)/'media')
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.user = get_user_model().objects.create_user('search-metadata-owner')
        self.project = Project.objects.create(name='Metadata', owner=self.user)
        initialize_project(self.project, self.user)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def run_with_record(self, *, source='pubmed', payload=None, **changes):
        run = LiteratureSearch.objects.create(project=self.project, source=source, query='evidence',
            status=changes.pop('status', 'completed'), retrieved=1, total=1,
            strategy_snapshot={'source': source, 'query': 'evidence', 'snapshot': {'groups': ['evidence']}}, **changes)
        payload = payload or (parse_pubmed(PUBMED_XML)[0] if source == 'pubmed' else europe_pmc_record(EUROPE_RECORD))
        LiteratureRecord.objects.create(search=run, **payload)
        return run

    def handoff(self, run, **payload):
        with patch('core.executors.celery_tasks.execute_async_step.delay', return_value=SimpleNamespace(id='search-import-job')):
            with self.captureOnCommitCallbacks(execute=True):
                return self.client.post(f'/api/research/searches/{run.pk}/export/', payload, format='json')

    def process(self, response):
        self.assertEqual(response.status_code, 202, response.data)
        batch = ReferenceImportBatch.objects.get(pk=response.data['batch_id'])
        self.assertTrue(execute_async_step.run(batch.task_id, 'parse', self.project.pk))
        batch.refresh_from_db()
        self.assertEqual(batch.status, 'completed')
        return batch

    def test_lossless_transfer_survives_real_screening_parser_and_raw_persistence(self):
        run = self.run_with_record()
        record = run.records.get()
        response = self.handoff(run)
        batch = self.process(response)
        ref = ScreeningReference.objects.get(import_batch=batch)
        self.assertEqual(bibliography_snapshot(ref), record.bibliography)
        raw = ref.raw_metadata_record.raw_fields
        self.assertNotIn('source_response', raw)
        self.assertEqual(raw['search']['record_id'], record.pk)
        self.assertNotIn('strategy_snapshot', raw['search'])
        self.assertNotIn('query', raw['search'])
        self.assertEqual(raw['source_sha256'], record.raw_sha256)
        self.assertEqual(list(source_records_for_reference(ref)), [record])
        self.assertEqual(batch.files.get().source_file.metadata['literature_search_id'], run.pk)
        second = self.handoff(run)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.data['batch_id'], batch.pk)
        self.assertEqual(ReferenceImportBatch.objects.count(), 1)

    def test_date_range_survives_saved_strategy_preview_full_retrieval_and_retry(self):
        from core.tests.test_search_strategy import draft
        from core.models import Task
        dates={'from':'2020-01-01','to':'2025-12-31'}
        payload={**draft(),'project_id':self.project.pk,'date_range':dates}
        saved=self.client.post('/api/research/strategies/',payload,format='json')
        self.assertEqual(saved.status_code,201,saved.data)
        strategy=saved.data
        with patch('core.research.api.dispatch'):
            response=self.client.post('/api/research/searches/',{'project_id':self.project.pk,'source':'pubmed',
                'query':strategy['snapshot']['query_without_dates'],'date_range':dates,
                'strategy_id':strategy['id'],'preview':True,'limit':50},format='json')
            self.assertEqual(response.status_code,202,response.data)
            preview=LiteratureSearch.objects.get(pk=response.data['id'])
            self.assertEqual(preview.query,strategy['snapshot']['query'])
            self.assertEqual(preview.strategy_snapshot['date_range'],dates)
            preview.status='completed';preview.retrieved=1;preview.save(update_fields=['status','retrieved'])
            Task.objects.filter(pk=preview.task_id).update(status='completed')
            full=self.client.post('/api/research/searches/',{'project_id':self.project.pk,'source':'pubmed',
                'query':preview.query,'preview_id':preview.pk,'limit':0},format='json')
            self.assertEqual(full.status_code,202,full.data)
            run=LiteratureSearch.objects.get(pk=full.data['id'])
            self.assertEqual(run.strategy_snapshot['date_range'],dates)
            self.assertEqual(run.query,preview.query)
            run.status='failed';run.save(update_fields=['status'])
            Task.objects.filter(pk=run.task_id).update(status='failed')
            retry=self.client.post(f'/api/research/searches/{run.pk}/retry/',{},format='json')
            self.assertEqual(retry.status_code,202,retry.data)
            repeated=LiteratureSearch.objects.get(pk=retry.data['id'])
            self.assertEqual(repeated.query,preview.query)
            self.assertEqual(repeated.strategy_snapshot['date_range'],dates)
        history=self.client.get('/api/research/strategies/',{'project_id':self.project.pk}).data
        self.assertEqual(history['versions'][0]['snapshot']['date_range'],dates)

    def test_source_fields_survive_nbib_and_ris_export_without_another_request(self):
        xml = PUBMED_XML.replace('<DescriptorName>Humans</DescriptorName>', '<DescriptorName MajorTopicYN="Y">Humans</DescriptorName><QualifierName MajorTopicYN="Y">therapy</QualifierName>')
        run = self.run_with_record(payload=parse_pubmed(xml)[0])
        record = run.records.get()
        output = b''.join(nbib_chunks([record])).decode()
        self.assertIn('PT  - Journal Article', output)
        self.assertIn('PT  - Randomized Controlled Trial', output)
        self.assertIn('MH  - *Humans/*therapy', output)
        self.assertIn('OT  - 治疗', output)
        self.assertIn('FAU - 张, 三', output)
        self.assertIn('FAU - 研究协作组', output)
        self.assertIn('AD  - University X; Hospital Y', output)
        self.assertNotIn('PHST-', output)
        self.assertNotIn('COIS-', output)
        self.assertNotIn('10.9999/cited', output)
        ris = ris_bytes([record]).decode()
        self.assertIn('Publication type: Randomized Controlled Trial', ris)
        self.assertIn('KW  - *Humans/*therapy', ris)

    def test_export_roundtrip_matches_bibliography_and_handles_multiple_identifiers(self):
        run = self.run_with_record()
        row = run.records.get()
        ris_path, nbib_path = Path(self.root.name)/'roundtrip.ris', Path(self.root.name)/'roundtrip.nbib'
        ris_path.write_bytes(ris_bytes([row]))
        nbib_path.write_bytes(b''.join(nbib_chunks([row])))
        ris, nbib = next(parse_ris(str(ris_path))), next(parse_nbib(str(nbib_path)))
        for field in ('title','authors','abstract','doi','journal','year','volume','issue','page','pmid','pmcid','address'):
            self.assertEqual(ris.get(field), nbib.get(field), field)
        self.assertEqual(set(ris['keywords'].split('; ')), set(nbib['keywords']))
        nbib_path.write_text('PMID- 1\nAID - pii-id [pii]\nAID - 10.1234/right [doi]\nFAU - Smith, John\nCN  - Study Group\nOT  - keyword\nMH  - Humans\n')
        parsed = next(parse_nbib(str(nbib_path)))
        self.assertEqual(parsed['doi'], '10.1234/right')
        self.assertEqual(parsed['authors'], ['Smith, John','Study Group'])
        self.assertEqual(parsed['keywords'], ['keyword','Humans'])
        self.assertEqual(parsed['url'], 'https://pubmed.ncbi.nlm.nih.gov/1')

    def test_book_import_and_ris_nbib_exports_do_not_turn_into_journal_article(self):
        run = self.run_with_record(payload=parse_pubmed(BOOK_XML)[0])
        record = run.records.get()
        batch = self.process(self.handoff(run))
        ref = ScreeningReference.objects.get(import_batch=batch)
        self.assertEqual(bibliography_snapshot(ref), record.bibliography)
        ris = ris_bytes([record])
        self.assertTrue(ris.startswith(b'TY  - CHAP'))
        path = Path(self.root.name)/'book.ris'
        path.write_bytes(ris)
        parsed = next(parse_ris(str(path)))
        self.assertEqual(parsed['isbn'], '978-1-234')
        self.assertEqual(parsed['publisher'], 'Medical Press')
        nbib = b''.join(nbib_chunks([record]))
        self.assertIn(b'PT  - Book Chapter', nbib)
        path = Path(self.root.name)/'book.nbib'
        path.write_bytes(nbib)
        self.assertEqual(next(parse_nbib(str(path)))['isbn'], '978-1-234')

    def test_partial_requires_explicit_confirmation_and_preview_cannot_be_imported(self):
        run = self.run_with_record(status='partial')
        denied = self.handoff(run)
        self.assertEqual(denied.status_code, 400)
        self.assertEqual(denied.data['code'], 'partial_acknowledgement_required')
        self.process(self.handoff(run, acknowledge_partial=True))
        preview = self.run_with_record(provenance={'purpose': 'preview'})
        self.assertEqual(self.handoff(preview).status_code, 400)
        self.assertEqual(ReferenceImportBatch.objects.count(), 1)

    def test_two_databases_dedup_without_losing_either_provenance(self):
        pubmed = self.run_with_record()
        europe = self.run_with_record(source='europe_pmc')
        self.process(self.handoff(pubmed))
        self.process(self.handoff(europe))
        dedup = create_dedup_run(project=self.project, created_by=self.user)
        build_dedup_run(dedup.pk)
        group = dedup.groups.get()
        self.assertEqual(group.member_count, 2)
        self.assertEqual(set(source_records_for_group(group).values_list('search_id', flat=True)), {pubmed.pk, europe.pk})
        self.assertEqual(ScreeningReference.objects.count(), 2)
        self.assertEqual(set(ref.raw_metadata_record.raw_fields['search']['source']
                             for ref in ScreeningReference.objects.all()), {'pubmed', 'europe_pmc'})

    def test_overlong_field_fails_before_creating_import_rows(self):
        record = parse_pubmed(PUBMED_XML)[0]
        record['bibliography']['journal'] = 'x' * 501
        run = self.run_with_record(payload=record)
        response = self.handoff(run)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.data['code'], 'field_too_long')
        self.assertFalse(ReferenceImportBatch.objects.exists())

    def test_secondary_storage_field_limits_do_not_depend_on_mysql_truncation(self):
        record = parse_pubmed(BOOK_XML)[0]
        record['bibliography']['isbn'] = 'x' * 65
        response = self.handoff(self.run_with_record(payload=record))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.data['code'], 'field_too_long')
        self.assertIn('isbn', response.data['error'])
        self.assertFalse(ReferenceImportBatch.objects.exists())

    def test_deleted_screening_sources_can_be_reimported_without_losing_historical_provenance(self):
        from core.screening.services.import_service import remove_source_file
        run = self.run_with_record()
        batch = self.process(self.handoff(run))
        old_reference = ScreeningReference.objects.get(import_batch=batch)
        remove_source_file(batch.files.get().source_file, self.user)
        detail = self.client.get(f'/api/research/searches/{run.pk}/').data
        self.assertEqual(detail['screening_import_state'], 'removed')
        self.assertEqual(detail['screening_active_count'], 0)
        restored = self.process(self.handoff(run))
        self.assertNotEqual(restored.pk, batch.pk)
        run.refresh_from_db()
        self.assertEqual(run.screening_batch_id, restored.pk)
        self.assertEqual(source_records_for_reference(old_reference).get().search_id, run.pk)
        self.assertEqual(ReferenceImportBatch.objects.filter(operation='add').count(), 2)
        self.assertEqual(self.handoff(run).data['batch_id'], restored.pk)
        self.assertEqual(self.client.get(f'/api/research/searches/{run.pk}/').data['screening_import_state'], 'active')

    def test_storage_quota_is_enforced_by_existing_import_service(self):
        valid = self.run_with_record()
        self.user.profile.quota_storage_mb_override = 0
        self.user.profile.save(update_fields=['quota_storage_mb_override'])
        self.assertEqual(self.handoff(valid).status_code, 413)
        self.assertFalse(ReferenceImportBatch.objects.exists())

    def test_large_transfer_splits_into_one_batch_without_losing_records_or_provenance(self):
        run = self.run_with_record()
        second = parse_pubmed(PUBMED_XML.replace('12345', '54321'))[0]
        LiteratureRecord.objects.create(search=run, **second)
        run.retrieved = run.total = 2
        run.save(update_fields=['retrieved', 'total'])
        single = io.BytesIO()
        write_transfer(single, [run.records.first()])
        limit = len(single.getvalue()) + 16
        with override_settings(SCREENING_IMPORT_MAX_FILE_BYTES=limit):
            response = self.handoff(run)
            batch = self.process(response)
            self.assertEqual(batch.files.count(), 2)
            self.assertTrue(all(source.raw_file.size <= limit for source in batch.files.all()))
            refs = ScreeningReference.objects.filter(import_batch=batch)
            self.assertEqual(set(refs.values_list('source_record_key', flat=True)), {'12345', '54321'})
            for ref in refs:
                self.assertEqual(source_records_for_reference(ref).count(), 1)
            repeated = self.handoff(run)
            self.assertEqual(repeated.data['batch_id'], batch.pk)
            self.assertEqual(ReferenceImportBatch.objects.count(), 1)
            from core.screening.services.import_service import remove_source_file
            remove_source_file(batch.files.first().source_file, self.user)
            current = self.client.get(f'/api/research/searches/{run.pk}/').data
            self.assertEqual(current['screening_import_state'], 'partial')
            self.assertEqual(current['screening_active_count'], 1)
            rejected = self.handoff(run)
            self.assertEqual(rejected.status_code, 409)
            self.assertEqual(rejected.data['code'], 'screening_import_partially_removed')

    @override_settings(SCREENING_IMPORT_MAX_FILE_BYTES=300)
    def test_generated_snapshot_size_is_bounded_before_persisting(self):
        response = self.handoff(self.run_with_record())
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.data['code'], 'search_transfer_too_large')
        self.assertFalse(ReferenceImportBatch.objects.exists())

    @override_settings(SCREENING_IMPORT_MAX_REFERENCES=1, SCREENING_IMPORT_WARNING_REFERENCES=1,
                       SCREENING_IMPORT_MAX_REPORTED_ERRORS=1, SCREENING_IMPORT_DB_BATCH_SIZE=1)
    def test_capacity_preflight_includes_existing_corpus(self):
        self.process(self.handoff(self.run_with_record()))
        response = self.handoff(self.run_with_record(source='europe_pmc'))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.data['code'], 'too_many_references')
        self.assertEqual(ReferenceImportBatch.objects.count(), 1)

    def test_legacy_raw_is_reparsed_without_inventing_missing_metadata(self):
        run = self.run_with_record()
        record = run.records.get()
        record.bibliography = {}
        record.field_status = {}
        record.metadata_version = 0
        record.save()
        bibliography, statuses = metadata_for_record(record)
        self.assertEqual(bibliography['volume'], '12')
        self.assertEqual(statuses['publisher'], 'source_missing')
        record.raw = {}
        bibliography, statuses = metadata_for_record(record)
        self.assertEqual(statuses['volume'], 'unknown')
        self.assertEqual(statuses['title'], 'legacy_value')

    def test_cancelled_download_only_with_saved_full_records(self):
        run = self.run_with_record()
        run.status = 'cancelled'
        run.save()
        url = f'/api/research/searches/{run.pk}/export/'
        for fmt in ('ris', 'nbib'):
            response = self.client.get(url, {'export_format': fmt})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(b''.join(response.streaming_content))
        self.assertEqual(self.client.post(url, {}, format='json').status_code, 400)
        run.provenance = {'purpose': 'preview'}
        run.save()
        self.assertEqual(self.client.get(url).status_code, 400)

    def test_non_medline_records_require_ris_instead_of_fake_pmid(self):
        raw = dict(EUROPE_RECORD, source='PMC', id='PMC12345')
        run = self.run_with_record(source='europe_pmc', payload=europe_pmc_record(raw))
        endpoint = f'/api/research/searches/{run.pk}/export/'
        self.assertEqual(self.client.get(endpoint, {'export_format': 'nbib'}).status_code, 422)
        response = self.client.get(endpoint, {'export_format': 'ris'})
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'C2  - PMC12345', b''.join(response.streaming_content))
        self.process(self.handoff(run))

    def test_handoff_dispatch_failure_keeps_a_single_retryable_batch(self):
        run = self.run_with_record()
        with patch('core.screening.services.import_service.dispatch_step_task', side_effect=RuntimeError('broker down')):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(f'/api/research/searches/{run.pk}/export/', {}, format='json')
        # A TestCase defers on_commit; production sees the failed status after commit.
        batch = ReferenceImportBatch.objects.get(pk=response.data['batch_id'])
        self.assertEqual(batch.status, 'failed')
        retry = self.handoff(run)
        self.assertEqual(retry.status_code, 503)
        self.assertEqual(retry.data['batch_id'], batch.pk)
        self.assertEqual(ReferenceImportBatch.objects.count(), 1)

    @patch('core.executors.celery_tasks.execute_async_step.apply_async')
    def test_saved_strategy_snapshot_is_project_scoped_and_immutable(self, delay):
        delay.return_value.id = 'test-search-snapshot'
        strategy = SearchStrategy.objects.create(project=self.project, snapshot={'query': 'evidence', 'groups': ['original']})
        payload = dict(project_id=self.project.pk, source='pubmed', query='evidence', strategy_id=strategy.pk)
        response = self.client.post('/api/research/searches/', payload, format='json')
        self.assertEqual(response.status_code, 202)
        run = LiteratureSearch.objects.get(pk=response.data['id'])
        strategy.snapshot['groups'] = ['changed']
        strategy.save()
        run.refresh_from_db()
        self.assertEqual(run.strategy_snapshot['snapshot']['groups'], ['original'])
        other = Project.objects.create(name='other', owner=self.user)
        self.assertEqual(self.client.post('/api/research/searches/', dict(payload, project_id=other.pk), format='json').status_code, 400)

    def test_admin_models_are_chinese_and_readonly(self):
        self.assertEqual(LiteratureRecord._meta.verbose_name, '文献检索题录')
        model_admin = admin.site._registry[LiteratureRecord]
        request = type('Request', (), {'user': self.user})()
        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_change_permission(request))


class TransferPartBudgetTests(SimpleTestCase):
    def test_split_roundtrip_and_all_size_budgets(self):
        from core.research.exports import write_transfer_parts
        from core.research.errors import ResearchError
        import xml.etree.ElementTree as ET
        rows = [{'title': '文献' * 20, 'source_identifier': str(i)} for i in range(3)]
        with patch('core.research.exports.transfer_record', side_effect=lambda row, position: row):
            single = io.BytesIO()
            write_transfer(single, rows[:1])
            limit = len(single.getvalue())
            parts = write_transfer_parts(rows, open_stream=io.BytesIO, max_file_bytes=limit,
                max_total_bytes=limit*3, max_files=3)
            self.assertEqual(len(parts), 3)
            restored = []
            for stream in parts:
                self.assertLessEqual(stream.tell(), limit)
                root = ET.fromstring(stream.getvalue())
                restored.extend(__import__('json').loads(node.text) for node in root.findall('Record'))
            self.assertEqual(restored, rows)
            for file_limit, total_limit, files_limit in [(limit-1,limit*3,3), (limit,limit*3-1,3), (limit,limit*3,2)]:
                with self.assertRaises(ResearchError) as caught:
                    write_transfer_parts(rows, open_stream=io.BytesIO, max_file_bytes=file_limit,
                        max_total_bytes=total_limit, max_files=files_limit)
                self.assertEqual(caught.exception.code, 'search_transfer_too_large')
