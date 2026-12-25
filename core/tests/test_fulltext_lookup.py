"""Durable local/open-access lookup with mocked third parties, never real API costs."""
from unittest.mock import patch, Mock
from django.test import override_settings
from core.fulltext.errors import FulltextError
from core.rescreening.errors import RescreenError
from core.fulltext.resolvers import europe_pmc, unpaywall
from core.fulltext.network import NetworkBudget
from core.models import Task
from core.rescreening.models import RescreenReference, FulltextLookupJob, FulltextCandidate
from core.rescreening.services.fulltext_fetch import process_lookup
from core.rescreening.services.fulltext_lookup import start_lookup, confirm_candidate
from core.rescreening.services.imports import start_import
from core.rescreening.services.processing import process_import
from core.tests.test_shared_fulltext import SharedFulltextFixture
from core.tests.test_qa_fulltext import make_pdf
from core.tests.test_screening_imports import ris_file
from core.tests.test_fulltext_network import FakeResponse


@override_settings(FULLTEXT_REQUIRE_DOWNLOAD_LICENSE=True, FULLTEXT_LOOKUP_ENGINE="legacy")
class FulltextLookupTests(SharedFulltextFixture):
    def setUp(self):
        super().setUp()
        # Keep all network sources mocked; individual tests override relevant providers.
        for name in ('semantic_scholar', 'crossref'):
            mocked = patch(f'core.rescreening.services.fulltext_fetch.{name}', return_value=([], 'not_found'))
            mocked.start()
            self.addCleanup(mocked.stop)
        batch = start_import(project=self.project, user=self.user, idempotency_key='source', uploads=[ris_file()])
        process_import(batch.pk)
        Task.objects.filter(pk=batch.task_id).update(status='completed')
        self.ref = RescreenReference.objects.get()
        self.ref.doi = '10.1234/study'
        self.ref.save(update_fields=['doi'])

    def start(self, **changes):
        return start_lookup(**dict(dict(project=self.project, user=self.user, ids=[self.ref.pk],
            mode='local', idempotency_key='lookup'), **changes))

    def candidate(self, **changes):
        return dict(dict(source='unpaywall', url='https://source.example/study.pdf', title='Study',
            doi=self.ref.doi, pmid='', license='cc-by', confidence='identifier', provenance={}), **changes)

    @override_settings(FULLTEXT_LOOKUP_MAX_REFERENCES=100)
    def test_progress_connection_cleanup_does_not_break_more_than_fifty_items(self):
        from django.db import connection

        RescreenReference.objects.bulk_create([
            RescreenReference(project=self.project, corpus=self.ref.corpus,
                import_batch=self.ref.import_batch, source_key=f'cursor-test-{index}',
                source_record_index=index + 2, introduced_revision=1,
                title=f'Study {index}', normalized_title_hash=str(index), record_hash=str(index))
            for index in range(50)
        ])
        ids = list(RescreenReference.objects.values_list('pk', flat=True))
        job = self.start(ids=ids)
        cursors, updates = [], []
        original = connection.chunked_cursor

        def track_cursor():
            cursor = original()
            cursors.append(cursor)
            return cursor

        def report_progress(current, total):
            # Connection recycling invalidates open chunked cursors; emulate that
            # without dropping the TestCase's in-memory database and transaction.
            for cursor in cursors:
                cursor.close()
            updates.append((current, total))

        with patch.object(connection, 'chunked_cursor', side_effect=track_cursor):
            process_lookup(job.pk, progress=report_progress)
        job.refresh_from_db()
        self.assertEqual((job.status, job.processed_count), ('completed', 51))
        self.assertEqual(updates[-1], (51, 51))
        self.assertEqual(job.items.filter(status='not_found').count(), 51)

    def test_new_provider_download_provenance_and_failure_are_durable(self):
        job = self.start(mode='online', download=True, auto_bind=True)
        body = make_pdf(text='DOI: 10.1234/study Methods and Results')
        data = self.candidate(source='semantic_scholar', provenance={'paper_id': 'test-paper'})
        with (patch('core.rescreening.services.fulltext_fetch.europe_pmc', return_value=([], 'not_found')),
              patch('core.rescreening.services.fulltext_fetch.unpaywall', return_value=([], 'email_not_configured')),
              patch('core.rescreening.services.fulltext_fetch.semantic_scholar', return_value=([data], '')),
              patch('core.rescreening.services.fulltext_fetch.crossref', side_effect=FulltextError('http_error', 'HTTP 429')),
              patch('core.fulltext.network._open_pinned', return_value=(Mock(), FakeResponse(body)))):
            process_lookup(job.pk)
        item = job.items.get()
        candidate = item.candidates.get()
        self.assertEqual(item.resolver_notes['crossref'], 'http_error')
        self.assertEqual(candidate.provenance['paper_id'], 'test-paper')
        self.assertEqual(candidate.status, 'bound')
        self.assertEqual(candidate.asset.provenance['resolver_metadata']['paper_id'], 'test-paper')
        self.assertEqual(candidate.asset.provenance['bibliography']['doi'], self.ref.doi)

    def test_local_exact_identifier_can_bind_and_versions_are_updated(self):
        asset, _ = self.ready(make_pdf(text='DOI: 10.1234/study research methods'))
        job = self.start(auto_bind=True)
        process_lookup(job.pk)
        self.ref.refresh_from_db()
        self.assertEqual(self.ref.current_binding.asset_id, asset.pk)
        self.assertEqual(self.ref.input_version, 2)
        self.assertEqual(self.ref.raw_metadata_versions.count(), 2)
        self.assertEqual(job.items.get().candidates.get().status, 'bound')

    def test_multiple_matching_pdfs_require_manual_confirmation(self):
        self.ready(make_pdf(text='DOI: 10.1234/study Version one'))
        self.ready(make_pdf(text='DOI: 10.1234/study Version two'))
        job = self.start(auto_bind=True)
        process_lookup(job.pk)
        self.ref.refresh_from_db()
        self.assertIsNone(self.ref.current_binding_id)
        self.assertEqual(job.items.get().candidates.count(), 2)
        candidate = job.items.get().candidates.first()
        ref = confirm_candidate(candidate=candidate, user=self.user, expected_version=1)
        self.assertEqual(ref.current_binding.asset_id, candidate.asset_id)
        with self.assertRaisesMessage(FulltextError, '已变化'):
            confirm_candidate(candidate=candidate, user=self.user, expected_version=1)

    def test_local_lookup_does_not_make_network_calls(self):
        job = self.start()
        with patch('core.fulltext.network._open_pinned') as opened:
            process_lookup(job.pk)
        opened.assert_not_called()
        self.assertEqual(job.items.get().status, 'not_found')

    def test_online_lookup_is_available_without_feature_configuration(self):
        job = self.start(mode='online')
        self.assertEqual(job.settings_snapshot['sources'], ['europe_pmc', 'unpaywall', 'semantic_scholar', 'crossref'])

    def test_job_idempotency_and_account_concurrency(self):
        job = self.start()
        self.assertEqual(self.start().pk, job.pk)
        with self.assertRaisesMessage(RescreenError, '活动任务'):
            self.start(idempotency_key='another')
        with self.assertRaisesMessage(FulltextError, '幂等键'):
            self.start(auto_bind=True)

    def test_cancel_never_downloads_or_binds(self):
        job = self.start()
        with self.assertRaisesMessage(FulltextError, '停止'):
            process_lookup(job.pk, check_stop=lambda: True)
        job.refresh_from_db()
        self.assertEqual(job.status, 'cancelled')
        self.assertEqual(FulltextCandidate.objects.count(), 0)
        self.ref.refresh_from_db()
        self.assertIsNone(self.ref.current_binding_id)

    def test_open_pdf_download_scans_extracts_and_only_then_auto_binds(self):
        body = make_pdf(text='DOI: 10.1234/study Methods and Results')
        job = self.start(mode='online', download=True, auto_bind=True)
        with (patch('core.rescreening.services.fulltext_fetch.europe_pmc', return_value=([self.candidate()], '')),
                patch('core.rescreening.services.fulltext_fetch.unpaywall', return_value=([], 'email_not_configured')),
                patch('core.fulltext.network._open_pinned', return_value=(Mock(), FakeResponse(body,
                    headers={'Content-Type': 'application/pdf', 'Content-Length': str(len(body))})))):
            process_lookup(job.pk)
        self.ref.refresh_from_db()
        self.assertIsNotNone(self.ref.current_binding_id)
        self.assertEqual(self.ref.current_binding.asset.status, 'ready')
        job.refresh_from_db()
        self.assertEqual(job.received_bytes, len(body))
        self.assertEqual(job.request_count, 1)

    def test_missing_license_offers_link_but_never_downloads(self):
        job = self.start(mode='online', download=True, auto_bind=True)
        with (patch('core.rescreening.services.fulltext_fetch.europe_pmc', return_value=([self.candidate(license='')], '')),
                patch('core.rescreening.services.fulltext_fetch.unpaywall', return_value=([], '')),
                patch('core.fulltext.network._open_pinned') as opened):
            process_lookup(job.pk)
        opened.assert_not_called()
        self.assertEqual(job.items.get().candidates.get().error_code, 'license_not_allowed')

    @override_settings(FULLTEXT_REQUIRE_DOWNLOAD_LICENSE=False)
    def test_optional_license_policy_uses_normal_asset_processing(self):
        body = make_pdf(text='DOI: 10.1234/study Methods and Results')
        job = self.start(mode='online', download=True, auto_bind=True)
        self.assertFalse(job.settings_snapshot['require_download_license'])
        with (patch('core.rescreening.services.fulltext_fetch.europe_pmc', return_value=([self.candidate(license='')], '')),
              patch('core.rescreening.services.fulltext_fetch.unpaywall', return_value=([], '')),
              patch('core.fulltext.network._open_pinned', return_value=(Mock(), FakeResponse(body)))):
            process_lookup(job.pk)
        candidate = job.items.get().candidates.get()
        self.assertEqual(candidate.asset.status, 'ready')
        self.assertEqual(candidate.status, 'bound')

    @override_settings(FULLTEXT_REQUIRE_DOWNLOAD_LICENSE=False)
    def test_optional_license_policy_exposes_the_real_download_action(self):
        job = self.start(mode='online')
        with (patch('core.rescreening.services.fulltext_fetch.europe_pmc', return_value=([self.candidate(license='')], '')),
              patch('core.rescreening.services.fulltext_fetch.unpaywall', return_value=([], ''))):
            process_lookup(job.pk)
        response = self.client.get(f'/api/rescreening/lookups/{job.pk}/items/')
        candidate = response.data['data']['items'][0]['candidates'][0]
        self.assertTrue(candidate['can_download'])
        self.assertEqual(candidate['error_code'], '')

    @override_settings(FULLTEXT_REQUIRE_DOWNLOAD_LICENSE=False)
    def test_legacy_job_keeps_its_original_license_policy(self):
        job = self.start(mode='online', download=True)
        job.settings_snapshot.pop('require_download_license')
        job.save(update_fields=['settings_snapshot'])
        with (patch('core.rescreening.services.fulltext_fetch.europe_pmc', return_value=([self.candidate(license='')], '')),
              patch('core.rescreening.services.fulltext_fetch.unpaywall', return_value=([], '')),
              patch('core.fulltext.network._open_pinned') as opened):
            process_lookup(job.pk)
        opened.assert_not_called()
        self.assertEqual(job.items.get().candidates.get().error_code, 'license_not_allowed')

    def test_wrong_downloaded_identifier_is_never_auto_bound(self):
        body = make_pdf(text='DOI: 10.1234/different A different study')
        job = self.start(mode='online', download=True, auto_bind=True)
        with (patch('core.rescreening.services.fulltext_fetch.europe_pmc', return_value=([self.candidate()], '')),
                patch('core.rescreening.services.fulltext_fetch.unpaywall', return_value=([], '')),
                patch('core.fulltext.network._open_pinned', return_value=(Mock(), FakeResponse(body)))):
            process_lookup(job.pk)
        self.ref.refresh_from_db()
        self.assertIsNone(self.ref.current_binding_id)
        self.assertEqual(job.items.get().candidates.get().confidence, 'conflict')

    @override_settings(FULLTEXT_LOOKUP_DAILY_BYTES=100)
    def test_daily_bytes_and_reference_count_limits(self):
        FulltextLookupJob.objects.create(project=self.project, created_by=self.user, mode='online',
            status='completed', idempotency_key='prior', request_hash='x', input_revision=1, received_bytes=100)
        with self.assertRaisesMessage(FulltextError, '今日'):
            self.start(mode='online')
        with self.assertRaisesMessage(FulltextError, '单次'):
            self.start(ids=[self.ref.pk]*51)

    @override_settings(FULLTEXT_LOOKUP_MAX_REFERENCES=50)
    def test_fifty_allowed_fifty_one_rejected_without_truncating_retry(self):
        from core.rescreening.models import FulltextLookupItem
        refs = [self.ref]
        for i in range(50):
            refs.append(RescreenReference.objects.create(project=self.project, corpus=self.ref.corpus,
                import_batch=self.ref.import_batch, source_key=f'batch-limit-{i}',
                introduced_revision=1, title=f'Study {i}', normalized_title_hash=str(i), record_hash=str(i)))
        url = '/api/rescreening/lookups/start/'
        payload = {'project_id': self.project.pk, 'mode': 'local', 'ids': [r.pk for r in refs[:50]]}
        response = self.client.post(url, payload, format='json')
        self.assertEqual(response.status_code, 202)
        job = FulltextLookupJob.objects.get(pk=response.data['data']['id'])
        self.assertEqual(job.items.count(), 50)
        payload['ids'] = [r.pk for r in refs]
        rejected = self.client.post(url, payload, format='json')
        self.assertEqual(rejected.status_code, 400)
        self.assertIn('最多 50 篇', rejected.data['error'])
        self.assertEqual(FulltextLookupJob.objects.count(), 1)
        with self.assertRaisesMessage(FulltextError, '分批'):
            self.start(ids=payload['ids'])
        FulltextLookupItem.objects.create(job=job, reference=refs[-1], input_version=1, bibliography_snapshot={})
        job.status = 'failed'
        job.save(update_fields=['status'])
        retry = self.client.post(f'/api/rescreening/lookups/{job.pk}/retry/')
        self.assertEqual(retry.status_code, 400)
        self.assertIn('分批', retry.data['error'])
        self.assertEqual(FulltextLookupJob.objects.count(), 1)

    def test_lookup_apis_are_paginated_and_isolated(self):
        self.ready(make_pdf(text='DOI: 10.1234/study original'))
        job = self.start()
        process_lookup(job.pk)
        response = self.client.get(f'/api/rescreening/lookups/{job.pk}/items/', {'page_size': 1})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['data']['total'], 1)
        self.assertNotIn('bibliography_snapshot', str(response.json()))
        self.assertEqual(self.client.get(f'/api/rescreening/lookups/{job.pk}/items/', {'reference_id': self.ref.pk}).data['data']['total'], 1)
        self.assertEqual(self.client.get(f'/api/rescreening/lookups/{job.pk}/items/', {'reference_id': 999999}).data['data']['total'], 0)
        self.assertEqual(self.client.get('/api/rescreening/lookups/', {'project_id': self.project.pk, 'reference_id': 999999}).data['data']['total'], 0)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(f'/api/rescreening/lookups/{job.pk}/').status_code, 404)

    def test_lookup_numbers_are_project_local_and_skip_hidden_downloads(self):
        from core.models import Project
        from core.rescreening.models import FulltextLookupItem

        other_project = Project.objects.create(name='Independent lookup history', owner=self.user)

        def job(project, key, **extra):
            return FulltextLookupJob.objects.create(project=project, created_by=self.user,
                mode=extra.pop('mode', 'online'), status='completed', idempotency_key=key,
                request_hash=key, input_revision=1, **extra)

        job(other_project, 'unrelated')
        first = job(self.project, 'first')
        hidden = job(self.project, 'internal-download', mode='download', request_count=2,
            settings_snapshot={'origin_candidate_id': 123})
        job(self.project, 'legacy-empty-download', mode='download')
        second = job(self.project, 'second')
        for row in (first, second):
            FulltextLookupItem.objects.create(job=row, reference=self.ref, input_version=1,
                bibliography_snapshot={'title': self.ref.title})
        query = {'project_id': self.project.pk, 'batches_only': 1, 'page_size': 1}
        newest = self.client.get('/api/rescreening/lookups/', query).data['data']
        oldest = self.client.get('/api/rescreening/lookups/', dict(query, page=2)).data['data']
        self.assertEqual((newest['total'], newest['items'][0]['id'], newest['items'][0]['project_number']), (2, second.pk, 2))
        self.assertEqual(oldest['items'][0]['project_number'], 1)
        filtered = self.client.get('/api/rescreening/lookups/', dict(query, reference_id=self.ref.pk)).data['data']
        self.assertEqual(filtered['items'][0]['project_number'], 2)
        self.assertEqual(self.client.get(f'/api/rescreening/lookups/{first.pk}/').data['data']['project_number'], 1)
        self.assertIsNone(self.client.get(f'/api/rescreening/lookups/{hidden.pk}/').data['data']['project_number'])
        self.assertEqual(self.client.get('/api/rescreening/lookups/', {'project_id': other_project.pk}).data['data']['items'][0]['project_number'], 1)

    def test_downloaded_candidate_still_waits_for_project_lookup_to_finish(self):
        self.ready(make_pdf(text='DOI: 10.1234/study original'))
        job = self.start()
        process_lookup(job.pk)
        candidate = job.items.get().candidates.get()
        FulltextLookupJob.objects.filter(pk=job.pk).update(status='running')
        url = f'/api/rescreening/candidates/{candidate.pk}/confirm/'
        response = self.client.post(url, {'expected_version': 1}, format='json')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'rescreen_busy')
        self.ref.refresh_from_db()
        self.assertIsNone(self.ref.current_binding_id)
        FulltextLookupJob.objects.filter(pk=job.pk).update(status='completed')
        self.assertEqual(self.client.post(url, {'expected_version': 1}, format='json').status_code, 200)

    def test_resolvers_check_identity_oa_license_and_missing_credentials(self):
        cap = NetworkBudget(5, 10000, 2, 5, 2)
        result = {'doi': self.ref.doi, 'source': 'MED', 'id': '123', 'isOpenAccess': 'Y',
            'title': 'A Study', 'license': 'cc-by', 'fullTextUrlList': {'fullTextUrl': [
                {'documentStyle': 'pdf', 'availabilityCode': 'OA', 'url': 'https://source.example/a.pdf'}]}}
        with patch('core.fulltext.resolvers.fetch_json', return_value={'resultList': {'result': [result]}}):
            found, _ = europe_pmc({'doi': self.ref.doi}, budget=cap, max_json_bytes=1000, limit=5)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]['license'], 'cc-by')
        with patch('core.fulltext.resolvers.fetch_json') as fetch:
            self.assertEqual(unpaywall({'doi': self.ref.doi}, budget=cap, max_json_bytes=1000, limit=5, email=''),
                             ([], 'email_not_configured'))
            fetch.assert_not_called()

    def test_manual_link_is_persisted_without_network_or_background_task(self):
        with patch('core.fulltext.network._open_pinned') as opened:
            job = self.start(mode='manual', manual_url='https://source.example/article?id=1')
        opened.assert_not_called()
        self.assertEqual(job.status, 'completed')
        self.assertIsNone(job.task_id)
        self.assertEqual(job.items.get().candidates.get().source, 'manual_link')

    def test_real_lookup_task_and_cancellation_endpoint(self):
        from core.executors.celery_tasks import execute_async_step
        job = self.start()
        result = execute_async_step.apply(args=[job.task_id, 'rescreen_fetch', self.project.pk], throw=True)
        self.assertTrue(result.result)
        job.refresh_from_db()
        self.assertEqual(job.status, 'completed')
        second = self.start(idempotency_key='second')
        response = self.client.post(f'/api/rescreening/lookups/{second.pk}/cancel/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['data']['status'], 'cancelled')
        response = self.client.post(f'/api/rescreening/lookups/{second.pk}/retry/')
        self.assertEqual(response.status_code, 202, response.content)
        self.assertNotEqual(response.json()['data']['id'], second.pk)

    def test_failed_download_counts_bytes_but_keeps_no_partial_file(self):
        job = self.start(mode='online', download=True)
        with (patch('core.rescreening.services.fulltext_fetch.europe_pmc', return_value=([self.candidate()], '')),
                patch('core.rescreening.services.fulltext_fetch.unpaywall', return_value=([], '')),
                patch('core.fulltext.network._open_pinned', return_value=(Mock(), FakeResponse(b'<html>login page</html>')))):
            process_lookup(job.pk)
        job.refresh_from_db()
        self.assertGreater(job.received_bytes, 0)
        self.assertEqual(job.items.get().status, 'failed')
        from core.fulltext.models import FulltextAsset
        self.assertEqual(FulltextAsset.objects.count(), 0)

    def test_rejected_download_never_creates_a_job_or_task(self):
        original = self.start(mode='online')
        original.status = 'completed'
        original.save()
        Task.objects.filter(pk=original.task_id).update(status='completed')
        item = original.items.get()
        tasks = Task.objects.count()
        for license_code in ('cc by-nc-nd', ''):
            candidate = FulltextCandidate.objects.create(item=item, **self.candidate(license=license_code))
            result = self.client.post('/api/rescreening/lookups/start/', {'project_id': self.project.pk,
                'mode': 'download', 'ids': [self.ref.pk], 'candidate_id': candidate.pk}, format='json')
            self.assertEqual(result.status_code, 409, result.content)
            self.assertEqual(result.data['code'], 'license_not_allowed')
        self.assertEqual(FulltextLookupJob.objects.count(), 1)
        self.assertEqual(Task.objects.count(), tasks)
        rows = self.client.get(f'/api/rescreening/lookups/{original.pk}/items/').data['data']['items'][0]['candidates']
        self.assertTrue(all(not row['can_download'] for row in rows))

    def test_explicit_candidate_download_updates_original_without_another_visible_batch(self):
        original = self.start(mode='online')
        with (patch('core.rescreening.services.fulltext_fetch.europe_pmc', return_value=([self.candidate()], '')),
              patch('core.rescreening.services.fulltext_fetch.unpaywall', return_value=([], ''))):
            process_lookup(original.pk)
        Task.objects.filter(pk=original.task_id).update(status='completed')
        candidate = original.items.get().candidates.get()
        download = self.start(mode='download', candidate_id=candidate.pk, idempotency_key='download')
        batches = self.client.get('/api/rescreening/lookups/', {'project_id': self.project.pk, 'batches_only': 1})
        self.assertEqual([job['id'] for job in batches.data['data']['items']], [original.pk])
        rows = self.client.get(f'/api/rescreening/lookups/{original.pk}/items/').data['data']['items'][0]['candidates']
        self.assertTrue(rows[0]['downloading'])
        body = make_pdf(text='DOI: 10.1234/study Confirmed full text')
        with patch('core.fulltext.network._open_pinned', return_value=(Mock(), FakeResponse(body))):
            process_lookup(download.pk)
        new_candidate = download.items.get().candidates.get()
        self.assertIsNotNone(new_candidate.asset_id)
        self.assertEqual(new_candidate.provenance['origin_candidate_id'], candidate.pk)
        candidate.refresh_from_db()
        self.assertEqual(candidate.asset_id, new_candidate.asset_id)
        self.assertEqual(candidate.status, 'downloaded')
        Task.objects.filter(pk=download.task_id).update(status='completed')
        with self.assertRaisesMessage(FulltextError, '已下载'):
            self.start(mode='download', candidate_id=candidate.pk, idempotency_key='again')


    @override_settings(FULLTEXT_UNPAYWALL_EMAIL='test@example.org')
    def test_title_resolution_supplies_doi_to_unpaywall_without_changing_reference(self):
        self.ref.doi = self.ref.pmid = self.ref.pmcid = ''
        self.ref.title = 'A sufficiently specific research article title'
        self.ref.save()
        job = self.start(mode='online', download=True, auto_bind=True)
        from core.fulltext.resolvers import crossref
        responses = [{'message': {'items': [{'title': [self.ref.title], 'DOI': '10.1234/new'}]}},
                     {'is_oa': True, 'doi': '10.1234/new', 'best_oa_location': {
                         'url_for_landing_page': 'https://example.org/article?secret=123',
                         'url_for_pdf': 'https://example.org/article.pdf', 'license': 'CC BY 4.0'}}]
        with (patch('core.rescreening.services.fulltext_fetch.europe_pmc', side_effect=FulltextError('network_timeout', 'x')),
              patch('core.rescreening.services.fulltext_fetch.crossref', crossref),
              patch('core.fulltext.resolvers.fetch_json', side_effect=responses) as fetch,
              patch('core.fulltext.network._open_pinned', return_value=(Mock(), FakeResponse(
                  make_pdf(text='DOI: 10.1234/new Study'))))):
            process_lookup(job.pk)
        self.assertIn('10.1234%2Fnew', fetch.call_args.args[0])
        item = job.items.get()
        self.assertEqual(item.status, 'found')
        self.assertEqual(item.candidates.get().status, 'downloaded')
        self.assertTrue(item.candidates.get().provenance['title_match'])
        self.assertEqual(item.bibliography_snapshot['doi'], '')
        self.ref.refresh_from_db()
        self.assertFalse(self.ref.current_binding_id)
        data = self.client.get(f'/api/rescreening/lookups/{job.pk}/items/').data['data']['items'][0]
        self.assertEqual(data['article_links']['DOI 原文'], 'https://doi.org/10.1234/new')
        self.assertEqual(data['article_links']['开放获取页面'], 'https://example.org/article')
        self.assertNotIn('_links', data['resolver_messages'])

    @override_settings(FULLTEXT_LOOKUP_MAX_REQUESTS=2, FULLTEXT_UNPAYWALL_EMAIL='test@example.org')
    def test_small_batch_budget_preserves_a_request_for_next_document(self):
        from core.rescreening.models import FulltextLookupItem
        job = self.start(mode='online')
        self.ref.pk = None
        self.ref.source_key = 'budget-second'
        self.ref.doi = '10.1234/second'
        self.ref.save()
        FulltextLookupItem.objects.create(job=job, reference=self.ref, input_version=self.ref.input_version,
                                          bibliography_snapshot={'doi': self.ref.doi})
        with patch('core.fulltext.network._open_pinned', side_effect=lambda *a, **kw: (
                Mock(), FakeResponse(b'{"is_oa": false}'))) as opened:
            process_lookup(job.pk)
        self.assertEqual(opened.call_count, 2)
        self.assertIn('second', opened.call_args.args[0])
        self.assertEqual(job.items.filter(status='processing').count(), 0)

    def test_source_failure_keeps_article_link_without_fake_pdf_candidate(self):
        job = self.start(mode='online')
        with (patch('core.rescreening.services.fulltext_fetch.europe_pmc', side_effect=FulltextError('network_failed', 'x')),
              patch('core.rescreening.services.fulltext_fetch.unpaywall', return_value=([], 'not_open_access'))):
            process_lookup(job.pk)
        data = self.client.get(f'/api/rescreening/lookups/{job.pk}/items/').data['data']['items'][0]
        self.assertEqual(data['article_links']['DOI 原文'], 'https://doi.org/10.1234/study')
        self.assertEqual(data['status'], 'failed')
        self.assertEqual(data['candidates'], [])


class AdditionalResolverTests(SharedFulltextFixture):
    def budget(self):
        return NetworkBudget(10, 100000, 2, 5, 2)

    @patch('core.fulltext.resolvers.fetch_json')
    def test_semantic_exact_identifier_retains_provenance_and_license(self, fetch):
        from core.fulltext.resolvers import semantic_scholar
        fetch.return_value = {'paperId': 'abc', 'title': 'Study', 'externalIds': {'DOI': '10.1234/test'},
            'isOpenAccess': True, 'openAccessPdf': {'url': 'https://example.org/test.pdf', 'license': 'CCBY'}}
        rows, _ = semantic_scholar({'doi': '10.1234/test'}, budget=self.budget(), max_json_bytes=10000, limit=5)
        self.assertEqual(rows[0]['source'], 'semantic_scholar')
        self.assertEqual(rows[0]['provenance']['paper_id'], 'abc')
        fetch.return_value['externalIds']['DOI'] = '10.1234/wrong'
        rows, note = semantic_scholar({'doi': '10.1234/test'}, budget=self.budget(), max_json_bytes=10000, limit=5)
        self.assertEqual((rows, note), ([], 'identifier_mismatch'))

    @patch('core.fulltext.resolvers.fetch_json')
    def test_crossref_tdm_links_do_not_imply_download_permission(self, fetch):
        from core.fulltext.resolvers import crossref
        fetch.return_value = {'message': {'DOI': '10.1234/test', 'title': ['Study'],
            'license': [{'URL': 'https://creativecommons.org/licenses/by/4.0/'}],
            'link': [{'URL': 'https://example.org/test.pdf', 'content-type': 'application/pdf',
                      'intended-application': 'text-mining'}]}}
        rows, _ = crossref({'doi': '10.1234/test'}, budget=self.budget(), max_json_bytes=10000, limit=5)
        self.assertEqual(rows[0]['license'], '')
        self.assertTrue(rows[0]['provenance']['license_declarations'])

    @patch('core.fulltext.resolvers.fetch_json')
    def test_missing_identifier_does_not_issue_requests(self, fetch):
        from core.fulltext.resolvers import semantic_scholar, crossref
        for resolver in (semantic_scholar, crossref):
            self.assertEqual(resolver({}, budget=self.budget(), max_json_bytes=10000, limit=5)[0], [])
        fetch.assert_not_called()

    @patch('core.fulltext.resolvers.fetch_json')
    def test_ambiguous_titles_and_wrong_year_do_not_resolve(self, fetch):
        from core.fulltext.resolvers import crossref
        ref = {'title': 'A study of multiple title matches', 'publication_year': '2021'}
        for years in ([2020], [2021, 2021]):
            fetch.return_value = {'message': {'items': [
                {'title': [ref['title']], 'DOI': f'10.1234/{i}', 'published': {'date-parts': [[year]]}}
                for i, year in enumerate(years)]}}
            self.assertFalse(crossref(ref, budget=self.budget(), max_json_bytes=5000, limit=5)[0])
            self.assertNotIn('doi', ref)

    def test_links_and_licenses(self):
        from core.fulltext.discovery import article_links
        from core.fulltext.resolvers import normalized_license
        from core.screening.parsers.common import custom_pmcid
        self.assertEqual(custom_pmcid('Selleck'), '')
        self.assertEqual(custom_pmcid('pmc123'), 'PMC123')
        self.assertEqual(article_links({'pmcid': 'Selleck', 'url': 'javascript:bad'}), {})
        self.assertEqual(normalized_license('CC BY-NC-ND 4.0'), 'cc-by-nc-nd')
        self.assertEqual(normalized_license('CC BY 4.0'), 'cc-by')
        self.assertNotEqual(normalized_license('https://badcreativecommons.org/licenses/by/4.0/'), 'cc-by')
