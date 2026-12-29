"""Stage 7 database-backed AI screening regression tests."""

import hashlib
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from core.models import ActivityLog, DataFile, ManualReview, Project, QAReference, Task
from core.models_billing import CreditTransaction, TokenUsageLog
from core.executors.executor import StepExecutor
from core.screening.models import (
    ReferenceImportBatch,
    ReferenceImportFile,
    ScreeningCorpus,
    ScreeningReference,
    ScreeningResult,
    ScreeningRun,
)
from core.screening.selectors import load_ai_results
from core.screening.services.screening_run_service import (
    ScreeningRunError,
    complete_screening_run,
    next_result_batch,
    pause_screening_run,
    persist_result_batch,
    prepare_screening_run,
    reference_entry,
)
from core.services.billing_service import grant_credits
from core.services.project_service import initialize_project


@override_settings(
    BILLING_CREDIT_TOKEN_RATIO=1000,
    MODEL_WEIGHTED_BILLING_ENABLED=False,
    BILLING_RESERVATION_ENABLED=False,
    CREDIT_BATCH_LEDGER_ENABLED=False,
)
class ScreeningAIDatabaseTests(TestCase):
    def test_estimate_samples_real_abstract_and_prompt_and_changes_with_input(self):
        from core.services.billing_estimate_service import screening_workload
        with patch('core.services.screening_prompts.default_prompt',
                   return_value='{screening_criteria}\n{literature_record}'):
            before = screening_workload(self.project)
            ScreeningReference.objects.filter(corpus=self.corpus).update(abstract='word ' * 4000)
            after = screening_workload(self.project)
        self.assertGreater(after['input_tokens_per_call'], before['input_tokens_per_call'] + 3000)
        self.assertEqual(str(after['reserve_factor']), '1.10')

    def test_run_freezes_prompt_fields_models_and_thinking_for_retries(self):
        from core.screening.executors.ai_screen_handler import AIScreenHandler
        from core.screening.services.prompt_builder import ScreeningPromptBuilder
        run = self._prepare()
        handler = object.__new__(AIScreenHandler)
        handler.task_obj = self.task
        handler.config = dict(self.task.config)
        with patch.object(handler, '_get_prompt_template', return_value='original prompt'), \
                patch.object(handler, '_get_extraction_fields', return_value=[{'name': 'original field'}]):
            handler._freeze_run_inputs(run)
        run.refresh_from_db()
        # A resumed worker reads frozen DB values, even if current settings changed.
        handler.config['ai_models'] = ['different-model']
        handler.config['enable_thinking'] = True
        with patch.object(handler, '_get_prompt_template', return_value='changed prompt'), \
                patch.object(handler, '_get_extraction_fields', return_value=[]):
            handler._freeze_run_inputs(run)
        self.assertEqual(handler._screening_prompt_snapshot, 'original prompt')
        self.assertEqual(handler._screening_fields_snapshot, [{'name': 'original field'}])
        self.assertEqual(handler.config['ai_models'], run.model_config_snapshot['model_ids'])
        self.assertEqual(handler.config['enable_thinking'], run.model_config_snapshot['enable_thinking'])
        self.assertEqual(ScreeningPromptBuilder(handler)._get_prompt_template(), 'original prompt')

    @override_settings(MODEL_WEIGHTED_BILLING_ENABLED=True,
                       BILLING_RESERVATION_ENABLED=True, CREDIT_BATCH_LEDGER_ENABLED=True)
    def test_public_quote_matches_whole_task_hold_and_expected_charge_snapshot(self):
        from core.ai import AIQuotaService
        from core.models_billing import CreditReservation
        from core.services.credit_ledger_service import grant_batch_credits
        from core.services.billing_estimate_service import screening_workload
        from core.tests.test_screening_estimate_v2 import rates, FIXTURE
        self.references.extend(self._reference(i) for i in range(3, 38))
        self.corpus.active_reference_count = 37
        self.corpus.save(update_fields=['active_reference_count'])
        task_config = {'ai_models': ['deepseek-v4-flash'],
                       'billing_pricing_version': FIXTURE['pricing_version']}
        self.task.config = task_config
        self.task.save(update_fields=['config'])
        grant_batch_credits(self.user, 5000, batch_type='WELCOME', batch_key='quote:grant')
        self.client.force_login(self.user)
        with override_settings(MODEL_WEIGHTED_BILLING_PRICING_VERSION=FIXTURE['pricing_version']), \
                patch('core.services.billing_estimate_service._rate_snapshots', return_value=rates()):
            response = self.client.get('/api/billing/estimate/', {'project_id': self.project.pk,
                'ref_count': 37, 'model_ids': 'deepseek-v4-flash'})
            self.assertEqual(response.status_code, 200, response.content)
            quote = response.json()
            held = AIQuotaService.preflight(self.user, 37, ['deepseek-v4-flash'],
                task=self.task, workload=screening_workload(self.project))
        hold = CreditReservation.objects.get(task=self.task)
        self.assertEqual(quote['reserve_credits'], held)
        self.assertEqual(quote['expected_credits'], hold.estimate_snapshot['expected_credits'])
        self.assertEqual(quote['overage_policy'], 'platform_covers_above_hold')
        self.assertEqual(hold.user_charge_cap, held)
        self.assertGreater(held, quote['expected_credits'])
        # The second attempt returns the same full-task hold, not another charge.
        self.user.credit_account.refresh_from_db()
        self.assertEqual(self.user.credit_account.balance, 5000 - held)

    def _paused_capped_run(self):
        from core.services.credit_ledger_service import grant_batch_credits, reserve_credits
        from core.screening.services.reservation_policy import bind_run_hold, finish_task_hold
        grant_batch_credits(self.user, 100, batch_type='WELCOME', batch_key='pause:funds')
        run = self._prepare()
        hold = reserve_credits(self.user, 10, task=self.task, idempotency_key='pause:hold',
            pricing_version='legacy-test', user_charge_cap=10)
        bind_run_hold(run, self.task)
        persist_result_batch(next_result_batch(run, 1), [{'decision': 'included',
            'token_usage': {'prompt': 1000, 'completion': 0, 'total': 1000}}])
        pause_screening_run(run.pk)
        self.task.refresh_from_db()
        self.task.status = 'stopped'
        self.task.save(update_fields=['status'])
        self.assertTrue(finish_task_hold(self.task))
        hold.refresh_from_db()
        self.assertEqual(hold.status, 'reserved')
        return run, hold

    @override_settings(BILLING_RESERVATION_ENABLED=True, CREDIT_BATCH_LEDGER_ENABLED=True)
    def test_pause_resume_keeps_one_whole_run_cap_without_requiring_more_balance(self):
        from core.ai import AIQuotaService
        from core.services.credit_ledger_service import reserve_credits, account_reconciliation
        run, hold = self._paused_capped_run()
        # Other spending can use only the already-unreserved balance.
        reserve_credits(self.user, 90, task=None, idempotency_key='pause:other', pricing_version='legacy-test')
        resumed = Task.objects.create(project=self.project, task_type='ai_screen', created_by=self.user,
            status='running', config=dict(self.task.config))
        run, created = prepare_screening_run(project=self.project, task=resumed,
            criteria=['changed'], model_ids=['test-model'], config=resumed.config)
        self.assertFalse(created)
        held = AIQuotaService.preflight(self.user, 1, ['test-model'], task=resumed)
        self.assertEqual(held, 10)
        hold.refresh_from_db()
        self.assertEqual(hold.task_id, resumed.pk)
        self.assertEqual(hold.user_charge_cap, 10)
        persist_result_batch(next_result_batch(run, 1), [{'decision': 'included',
            'token_usage': {'prompt': 1000, 'completion': 0, 'total': 1000}}])
        _, stats = complete_screening_run(run.pk, task=resumed, model_ids=['test-model'])
        self.assertEqual(stats['credits_consumed'], 2)
        self.user.credit_account.refresh_from_db()
        self.assertEqual(self.user.credit_account.balance, 8)
        self.assertEqual(account_reconciliation(self.user.credit_account)['difference'], 0)

    @override_settings(BILLING_RESERVATION_ENABLED=True, CREDIT_BATCH_LEDGER_ENABLED=True)
    def test_abandon_settles_partial_usage_before_removing_results(self):
        from core.artifacts.services import clear_ai_screen_outputs
        run, hold = self._paused_capped_run()
        clear_ai_screen_outputs(self.project, self.user)
        hold.refresh_from_db()
        self.user.credit_account.refresh_from_db()
        self.assertFalse(ScreeningRun.objects.filter(pk=run.pk).exists())
        self.assertEqual(hold.status, 'settled')
        self.assertEqual(hold.settled_credits, 1)
        self.assertEqual(self.user.credit_account.balance, 99)

    @override_settings(BILLING_RESERVATION_ENABLED=True, CREDIT_BATCH_LEDGER_ENABLED=True)
    def test_direct_task_delete_settles_usage_and_frozen_task_config_cannot_be_patched(self):
        run, hold = self._paused_capped_run()
        self.client.force_login(self.user)
        response = self.client.patch(f'/api/tasks/{self.task.pk}/',
            data={'config': {'screening_run_id': 0}}, content_type='application/json')
        self.assertEqual(response.status_code, 400)
        response = self.client.delete(f'/api/tasks/{self.task.pk}/')
        self.assertEqual(response.status_code, 204, response.content)
        hold.refresh_from_db(); self.user.credit_account.refresh_from_db()
        self.assertEqual(hold.status, 'settled')
        self.assertEqual(hold.settled_credits, 1)
        self.assertIsNone(hold.task_id)
        self.assertEqual(self.user.credit_account.balance, 99)

    def setUp(self):
        self.user = get_user_model().objects.create_user('screening-ai-user', password='pw')
        self.project = Project.objects.create(name='AI database project', owner=self.user)
        initialize_project(self.project, self.user)
        self.corpus = ScreeningCorpus.objects.create(
            project=self.project,
            revision=1,
            active_reference_count=2,
            active_source_file_count=1,
        )
        self.batch = ReferenceImportBatch.objects.create(
            project=self.project,
            corpus=self.corpus,
            created_by=self.user,
            operation=ReferenceImportBatch.Operation.ADD,
            status=ReferenceImportBatch.Status.COMPLETED,
            base_revision=0,
            target_revision=1,
            published_revision=1,
        )
        self.source_file = DataFile.objects.create(
            project=self.project,
            filename='source.ris',
            file='screening/source.ris',
            file_size=100,
            file_type='ris',
            created_by=self.user,
        )
        self.import_file = ReferenceImportFile.objects.create(
            import_batch=self.batch,
            source_file=self.source_file,
            original_filename='source.ris',
            sha256='a' * 64,
            source_format='ris',
            introduced_revision=1,
        )
        self.references = [self._reference(1), self._reference(2)]
        self.task = Task.objects.create(
            project=self.project,
            task_type='ai_screen',
            status='running',
            config={'ai_model': 'test-model'},
            created_by=self.user,
        )

    def _reference(self, position):
        title = f'Reference {position}'
        return ScreeningReference.objects.create(
            project=self.project,
            corpus=self.corpus,
            import_batch=self.batch,
            import_file=self.import_file,
            source_file=self.source_file,
            source_record_index=position,
            introduced_revision=1,
            title=title,
            abstract=f'Abstract {position}',
            authors=[f'Author {position}'],
            publication_year='2026',
            normalized_title_hash=hashlib.sha256(title.lower().encode()).hexdigest(),
            record_hash=f'{position:064x}',
        )

    def _prepare(self):
        return prepare_screening_run(
            project=self.project,
            task=self.task,
            criteria=['Exclude ineligible studies'],
            model_ids=['test-model'],
            config=self.task.config,
        )[0]

    def test_reference_entry_exposes_normalized_common_fields(self):
        reference = self.references[0]
        reference.publication_date = '2026-09-30'
        reference.publication_type = 'Journal Article'
        reference.language = 'eng'
        reference.keywords = ['screening', 'review']
        reference.volume = '12'
        reference.issue = '3'
        reference.pages = '10-20'
        reference.doi = '10.1000/example'
        reference.pmid = '123456'
        reference.pmcid = 'PMC123456'
        reference.isbn = '9780000000000'
        reference.url = 'https://example.test/article'
        reference.address = 'Example University'
        reference.source_identifier = 'source-1'

        entry = reference_entry(reference)

        self.assertEqual(entry['authors'], ['Author 1'])
        self.assertEqual(entry['publication_year'], '2026')
        self.assertEqual(entry['publication_date'], '2026-09-30')
        self.assertEqual(entry['publication_type'], 'Journal Article')
        self.assertEqual(entry['language'], 'eng')
        self.assertEqual(entry['keywords'], ['screening', 'review'])
        self.assertEqual(entry['pages'], '10-20')
        self.assertEqual(entry['pmid'], '123456')
        self.assertEqual(entry['source_identifier'], 'source-1')

    def _complete_rows(self, run, *, tokens=1000):
        rows = next_result_batch(run, 10)
        persist_result_batch(rows, [
            {
                'decision': 'included',
                'consensus': 'included',
                'token_usage': {'prompt': tokens, 'completion': 0, 'total': tokens},
            },
            {
                'decision': 'conflict',
                'consensus': 'conflict',
                'ai_summary_reason': 'models disagree',
                'multi_model_results': [{'model_id': 'a'}, {'model_id': 'b'}],
            },
        ])

    def _completed_run_for_review(self):
        run = self._prepare()
        self._complete_rows(run)
        ScreeningRun.objects.filter(pk=run.pk).update(
            status=ScreeningRun.Status.COMPLETED,
            processed_count=2,
            included_count=1,
            uncertain_count=1,
        )
        run.refresh_from_db()
        return run

    def test_seeds_and_persists_one_result_per_reference_without_json_files(self):
        run = self._prepare()
        self.assertEqual(run.results.count(), 2)

        self._complete_rows(run)

        included, uncertain = run.results.order_by('reference_id')
        self.assertEqual(included.decision, ScreeningResult.Decision.INCLUDED)
        self.assertEqual(uncertain.decision, ScreeningResult.Decision.UNCERTAIN)
        self.assertEqual(uncertain.consensus, 'conflict')
        self.assertFalse(
            DataFile.objects.filter(
                project=self.project,
                metadata__artifact_type='screening_result_json',
            ).exists()
        )

    def test_pending_input_api_returns_database_titles_not_compatibility_filenames(self):
        self.client.force_login(self.user)
        response = self.client.get(
            f'/api/projects/{self.project.id}/ai_screen_inputs/',
            {'limit': 1, 'offset': 0},
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['total'], 2)
        self.assertEqual(response.json()['results'][0]['title'], 'Reference 1')
        self.assertEqual(response.json()['results'][0]['reference_id'], self.references[0].id)

    def test_ai_screen_stats_report_live_processed_and_remaining_counts(self):
        run = self._prepare()
        row = next_result_batch(run, 1)
        persist_result_batch(row, [{
            'decision': 'included',
            'consensus': 'included',
        }])
        self.client.force_login(self.user)

        response = self.client.get(f'/api/projects/{self.project.id}/ai_screen_stats/')

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['total'], 2)
        self.assertEqual(response.json()['processed_count'], 1)
        self.assertEqual(response.json()['remaining_count'], 1)
        self.assertEqual(response.json()['included_count'], 1)

    def test_ai_screen_results_list_processed_references_while_run_is_active(self):
        run = self._prepare()
        row = next_result_batch(run, 1)
        persist_result_batch(row, [{
            'decision': 'included',
            'consensus': 'included',
        }])
        self.client.force_login(self.user)

        response = self.client.get(
            f'/api/projects/{self.project.id}/ai_screen_results/',
            {'limit': 50, 'offset': 0},
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['screening_run_id'], run.id)
        self.assertEqual(response.json()['total'], 1)
        self.assertEqual(response.json()['results'][0]['title'], 'Reference 1')
        self.assertEqual(response.json()['results'][0]['ai_decision'], 'included')

    def test_stopped_run_resumes_same_rows_and_resets_processing_claims(self):
        run = self._prepare()
        claimed = next_result_batch(run, 1)
        self.assertEqual(claimed[0].status, ScreeningResult.Status.PROCESSING)
        pause_screening_run(run.id)

        resumed, created = prepare_screening_run(
            project=self.project,
            task=self.task,
            criteria=['changed client value is ignored on resume'],
            model_ids=['test-model'],
            config=self.task.config,
        )

        self.assertFalse(created)
        self.assertEqual(resumed.id, run.id)
        self.assertEqual(resumed.results.count(), 2)
        self.assertEqual(
            resumed.results.filter(status=ScreeningResult.Status.PENDING).count(),
            2,
        )

    @override_settings(SCREENING_AI_MAX_ATTEMPTS=2)
    def test_failed_results_retry_same_rows_until_attempt_limit(self):
        run = self._prepare()
        first_attempt = next_result_batch(run, 2)
        persist_result_batch(first_attempt, [{'error': 'timeout'}, {'error': 'timeout'}])

        retry = next_result_batch(run, 2)
        self.assertEqual(
            [row.id for row in retry],
            [row.id for row in first_attempt],
        )
        persist_result_batch(retry, [{'error': 'timeout'}, {'decision': 'included'}])

        self.assertEqual(next_result_batch(run, 2), [])
        run.refresh_from_db()
        self.assertEqual(run.processed_count, 2)
        self.assertEqual(run.failed_count, 1)
        self.assertEqual(run.included_count, 1)
        self.assertEqual(run.results.get(status=ScreeningResult.Status.FAILED).attempt_count, 2)

    def test_completion_and_retry_charge_once_and_selectors_read_database(self):
        grant_credits(self.user, 10, note='test')
        run = self._prepare()
        self._complete_rows(run)

        completed, _ = complete_screening_run(
            run.id,
            task=self.task,
            model_ids=['test-model'],
        )
        complete_screening_run(run.id, task=self.task, model_ids=['test-model'])

        self.user.credit_account.refresh_from_db()
        self.assertEqual(completed.status, ScreeningRun.Status.COMPLETED)
        self.assertEqual(self.user.credit_account.balance, 9)
        self.assertEqual(
            CreditTransaction.objects.filter(
                idempotency_key=f'screening-run:{run.id}:usage',
            ).count(),
            1,
        )
        self.assertEqual(TokenUsageLog.objects.filter(task=self.task).count(), 1)
        payloads = load_ai_results(self.project.id)
        self.assertEqual(len(payloads), 2)
        self.assertEqual(payloads[1]['consensus'], 'conflict')

        self.client.force_login(self.user)
        review_step = self.project.stages.get(stage_key='SCREEN_1').steps.get(step_key='review')
        response = self.client.get('/api/review/list/', {
            'project': self.project.id,
            'step': review_step.id,
            'page': 1,
            'page_size': 10,
        })
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['total'], 2)
        self.assertEqual(response.json()['results'][0]['reference_id'], self.references[0].id)

    def test_revision_conflict_rolls_back_billing_and_fails_run(self):
        grant_credits(self.user, 10, note='test')
        run = self._prepare()
        self._complete_rows(run)
        ScreeningCorpus.objects.filter(pk=self.corpus.pk).update(revision=2)

        with self.assertRaises(ScreeningRunError):
            complete_screening_run(run.id, task=self.task, model_ids=['test-model'])

        self.user.credit_account.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual(self.user.credit_account.balance, 10)
        self.assertEqual(run.status, ScreeningRun.Status.FAILED)
        self.assertFalse(
            CreditTransaction.objects.filter(
                idempotency_key=f'screening-run:{run.id}:usage',
            ).exists()
        )

    def test_incomplete_runs_expose_only_processed_rows_for_review_and_notes(self):
        run = self._prepare()
        persist_result_batch(next_result_batch(run, 1), [{'decision': 'included'}])
        self.client.force_login(self.user)
        step = self.project.stages.get(stage_key='SCREEN_1').steps.get(step_key='review')
        url = f'/api/review/runs/{run.pk}/references/{self.references[0].pk}/'
        for status in (ScreeningRun.Status.RUNNING, ScreeningRun.Status.STOPPING,
                       ScreeningRun.Status.CANCELLED, ScreeningRun.Status.FAILED):
            with self.subTest(status=status):
                ScreeningRun.objects.filter(pk=run.pk).update(status=status)
                listing = self.client.get('/api/review/list/', {'project':self.project.pk,'step':step.pk})
                self.assertEqual(listing.status_code, 200, listing.content)
                self.assertEqual(listing.json()['screening_run_id'], run.pk)
                self.assertEqual(listing.json()['total'], 1)
                self.assertTrue(listing.json()['is_current'])
                stats = self.client.get('/api/review/stats/', {'project':self.project.pk,'run':run.pk})
                self.assertEqual(stats.json()['total'], 1)
                self.assertEqual(self.client.get(url, {'project':self.project.pk}).status_code, 200)
                saved = self.client.patch(url, data={'project':self.project.pk,'step':step.pk,
                    'decision':'excluded','reason':'人群不符合'}, content_type='application/json')
                self.assertEqual(saved.status_code, 200, saved.content)
        missing = f'/api/review/runs/{run.pk}/references/{self.references[1].pk}/'
        self.assertEqual(self.client.get(missing, {'project':self.project.pk}).status_code, 404)
        denied = self.client.patch(missing, data={'project':self.project.pk,'step':step.pk,
            'decision':'included'}, content_type='application/json')
        self.assertEqual(denied.status_code, 404, denied.content)
        note = self.client.post(url+'notes/', data={'project':self.project.pk,'step':step.pk,
            'content':'暂停后仍可备注'}, content_type='application/json')
        self.assertEqual(note.status_code, 200, note.content)
        completed = self.client.post('/api/review/complete/', data={'project':self.project.pk,
            'step':step.pk,'screening_run':run.pk}, content_type='application/json')
        self.assertEqual(completed.status_code, 409, completed.content)
        self.assertEqual(completed.json()['error']['code'], 'screening_run_incomplete')

    def test_failed_processed_rows_remain_reviewable_but_new_run_makes_history_read_only(self):
        from core.screening.services.review_query import review_result_queryset
        run = self._prepare()
        persist_result_batch(next_result_batch(run, 1), [{'error':'provider unavailable'}])
        self.assertEqual(review_result_queryset(self.project.pk).count(), 1)
        self.client.force_login(self.user)
        step = self.project.stages.get(stage_key='SCREEN_1').steps.get(step_key='review')
        new_task = Task.objects.create(project=self.project, task_type='ai_screen', status='running',created_by=self.user)
        newer = ScreeningRun.objects.create(project=self.project, corpus=self.corpus, corpus_revision=1,
            task=new_task, status=ScreeningRun.Status.RUNNING, criteria_snapshot=[])
        latest = review_result_queryset(self.project.pk)
        self.assertEqual(latest._screening_run.pk, newer.pk)
        self.assertEqual(latest.count(), 0)
        historical = review_result_queryset(self.project.pk, run_id=run.pk)
        self.assertEqual(historical.count(), 1)
        self.assertFalse(historical._screening_is_current)
        url=f'/api/review/runs/{run.pk}/references/{self.references[0].pk}/'
        denied=self.client.patch(url,data={'project':self.project.pk,'step':step.pk,'decision':'included'},content_type='application/json')
        self.assertEqual(denied.status_code,409,denied.content)

    def test_review_list_is_lightweight_and_detail_is_loaded_by_reference(self):
        run = self._completed_run_for_review()
        self.client.force_login(self.user)
        review_step = self.project.stages.get(stage_key='SCREEN_1').steps.get(step_key='review')

        response = self.client.get('/api/review/list/', {
            'project': self.project.id,
            'step': review_step.id,
            'run': run.id,
        })
        self.assertEqual(response.status_code, 200, response.content)
        payload = response.json()
        self.assertEqual(payload['screening_run_id'], run.id)
        self.assertTrue(payload['is_current'])
        self.assertNotIn('abstract', payload['results'][0])
        self.assertNotIn('multi_model_results', payload['results'][0])

        detail = self.client.get(
            f'/api/review/runs/{run.id}/references/{self.references[0].id}/',
            {'project': self.project.id},
        )
        self.assertEqual(detail.status_code, 200, detail.content)
        self.assertEqual(detail.json()['abstract'], 'Abstract 1')
        self.assertIn('multi_model_results', detail.json())

    def test_review_stats_aggregate_database_results(self):
        run = self._completed_run_for_review()
        self.client.force_login(self.user)

        response = self.client.get('/api/review/stats/', {
            'project': self.project.id,
            'run': run.id,
        })

        self.assertEqual(response.status_code, 200, response.content)
        stats = response.json()
        self.assertEqual(stats['total'], 2)
        self.assertEqual(stats['unreviewed'], 2)
        self.assertEqual(stats['tab_included'], 1)
        self.assertEqual(stats['tab_excluded'], 0)
        self.assertEqual(stats['tab_pending'], 0)
        self.assertEqual(stats['tab_conflict'], 1)
        self.assertEqual(stats['screening_run_id'], run.id)
        self.assertTrue(stats['is_current'])

    def test_review_write_is_run_bound_audited_and_stale_run_is_read_only(self):
        run = self._completed_run_for_review()
        self.client.force_login(self.user)
        review_step = self.project.stages.get(stage_key='SCREEN_1').steps.get(step_key='review')
        url = f'/api/review/runs/{run.id}/references/{self.references[0].id}/'

        response = self.client.patch(url, data={
            'project': self.project.id,
            'step': review_step.id,
            'decision': 'excluded',
            'reason': 'Not eligible',
        }, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        review = ManualReview.objects.get(screening_run=run, reference=self.references[0])
        self.assertEqual(review.decision, 'excluded')
        audit = ActivityLog.objects.get(operation_type='review_decision')
        self.assertEqual(audit.operation_detail['screening_run_id'], run.id)
        self.assertEqual(audit.operation_detail['reference_id'], self.references[0].id)
        self.assertIsNone(audit.operation_detail['before'])

        note_response = self.client.post(
            f'{url}notes/',
            data={
                'project': self.project.id,
                'step': review_step.id,
                'content': 'Needs a second reviewer',
            },
            content_type='application/json',
        )
        self.assertEqual(note_response.status_code, 200, note_response.content)
        self.assertEqual(
            ActivityLog.objects.filter(operation_type='review_note').count(),
            1,
        )
        notes = self.client.get(f'{url}notes/', {'project': self.project.id})
        self.assertEqual(notes.status_code, 200, notes.content)
        self.assertEqual(notes.json()['notes'][0]['content'], 'Needs a second reviewer')

        ScreeningCorpus.objects.filter(pk=self.corpus.pk).update(revision=2)
        detail = self.client.get(url, {'project': self.project.id})
        self.assertEqual(detail.status_code, 200, detail.content)
        self.assertFalse(detail.json()['is_current'])
        denied = self.client.patch(url, data={
            'project': self.project.id,
            'step': review_step.id,
            'decision': 'included',
            'reason': '',
        }, content_type='application/json')
        self.assertEqual(denied.status_code, 409, denied.content)
        self.assertEqual(denied.json()['error']['code'], 'screening_run_stale')

    def test_review_reference_ids_do_not_cross_project_boundaries(self):
        run = self._completed_run_for_review()
        other = Project.objects.create(name='Other project', owner=self.user)
        initialize_project(other, self.user)
        self.client.force_login(self.user)

        response = self.client.get(
            f'/api/review/runs/{run.id}/references/{self.references[0].id}/',
            {'project': other.id},
        )
        self.assertEqual(response.status_code, 404)

    def test_qa_import_uses_one_current_run_and_persists_source_snapshot(self):
        run = self._completed_run_for_review()
        review_step = self.project.stages.get(stage_key='SCREEN_1').steps.get(step_key='review')
        ManualReview.objects.create(
            project=self.project,
            step=review_step,
            reference=self.references[0],
            screening_run=run,
            ai_decision='included',
            decision='excluded',
            is_override=True,
            reviewer=self.user,
        )
        ManualReview.objects.create(
            project=self.project,
            step=review_step,
            reference=self.references[1],
            screening_run=run,
            ai_decision='conflict',
            decision='included',
            is_override=True,
            reviewer=self.user,
        )
        self.client.force_login(self.user)

        response = self.client.post(
            '/api/qa/refs/import/',
            {'project_id': self.project.id, 'source_stage': 'SCREEN_1'},
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()['data']
        self.assertEqual(data['imported'], 1)
        self.assertEqual(data['skipped'], 1)
        self.assertEqual(data['skipped_by_decision'], {'excluded': 1})
        self.assertEqual(data['screening_run_id'], run.id)
        imported = QAReference.objects.get(project=self.project)
        self.assertEqual(imported.source_reference_id, self.references[1].id)
        self.assertEqual(imported.source_screening_run_id, run.id)
        self.assertEqual(imported.source_screening_decision, 'included')
        self.assertEqual(imported.title, self.references[1].title)
        self.assertEqual(imported.abstract, self.references[1].abstract)

    def test_qa_import_rejects_a_stale_completed_run(self):
        self._completed_run_for_review()
        ScreeningCorpus.objects.filter(pk=self.corpus.pk).update(revision=2)
        self.client.force_login(self.user)

        response = self.client.post(
            '/api/qa/refs/import/',
            {'project_id': self.project.id, 'source_stage': 'SCREEN_1'},
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()['error']['code'], 'current_screening_run_required')

    def test_handler_reads_corpus_and_writes_only_database_results(self):
        grant_credits(self.user, 10, note='test')
        config = dict(self.task.config)
        config.update({'criteria': ['Include eligible studies'], 'concurrency': 2})
        self.task.config = config
        self.task.save(update_fields=['config'])

        with tempfile.TemporaryDirectory() as temp_dir, override_settings(BASE_DIR=Path(temp_dir)):
            executor = StepExecutor(self.task.id, 'ai_screen', self.project.id)
            executor.config.update(config)
            executor.initialize()
            success = executor.execute()
            executor.finalize(success)

        self.assertTrue(success)
        run = ScreeningRun.objects.get(project=self.project)
        self.assertEqual(run.status, ScreeningRun.Status.COMPLETED)
        self.assertEqual(run.results.count(), 2)
        step = self.project.stages.get(stage_key='SCREEN_1').steps.get(step_key='ai_screen')
        self.assertEqual(step.metadata['stats_version'], 3)
        self.assertFalse(
            DataFile.objects.filter(
                project=self.project,
                metadata__artifact_type='screening_result_json',
            ).exists()
        )
