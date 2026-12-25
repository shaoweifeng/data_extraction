"""Stage 7: SQL workflow state, private settings and optimistic human review."""
from unittest.mock import patch
from core.models import ProjectStage
from core.rescreening.errors import RescreenError
from core.rescreening.models import RescreenReviewEvent, RescreenRunItem
from core.rescreening.services.workspace import save_configuration, save_review, workspace_state, reference_query
from core.tests.test_shared_fulltext import SharedFulltextFixture


class RescreenWorkspaceTests(SharedFulltextFixture):
    def setUp(self):
        super().setUp()
        _, refs = self.ready(references=True)
        self.ref = refs[0]
        self.ref.refresh_from_db()

    def config(self, **changes):
        payload = dict(project=self.project, user=self.user, expected_version=0,
                       criteria=['排除动物研究'], model_ids=['deepseek-v4-flash'])
        payload.update(changes)
        return save_configuration(**payload)

    def save(self, **changes):
        state = workspace_state(self.project, self.user)
        row = reference_query(self.project).get(pk=self.ref.pk)
        payload = dict(project=self.project, user=self.user, reference_id=self.ref.pk,
            input_version=self.ref.input_version, expected_version=0,
            criteria_revision_id=state['configuration']['criteria_revision_id'],
            suggestion_id=row.suggestion_id, suggestion_revision=row.suggestion_revision or 0,
            decision='included')
        payload.update(changes)
        return save_review(**payload)

    def test_empty_project_and_persistent_step_gates(self):
        state = workspace_state(self.project, self.user)
        self.assertEqual(state['counts']['total'], 1)
        self.assertFalse(state['steps'][3]['enabled'])
        self.config()
        state = workspace_state(self.project, self.user)
        self.assertTrue(state['steps'][3]['enabled'])
        self.assertFalse(state['steps'][4]['completed'])
        self.save()
        self.assertTrue(workspace_state(self.project, self.user)['steps'][4]['completed'])
        self.assertFalse(workspace_state(self.project, self.user)['steps'][5]['completed'])

    def test_review_save_version_conflict_and_audit(self):
        self.config()
        self.save(note='第一次确认')
        with self.assertRaisesMessage(RescreenError, '另一页面'):
            self.save(decision='excluded', reason='不同意见')
        self.save(expected_version=1, decision='excluded', reason='目标人群不符')
        self.assertEqual(RescreenReviewEvent.objects.count(), 2)
        self.assertEqual(RescreenReviewEvent.objects.first().payload['note'], '第一次确认')
        state = workspace_state(self.project, self.user)
        self.assertEqual(state['counts']['excluded'], 1)
        self.assertEqual(state['counts']['included'], 0)

    def test_manual_review_can_skip_ai_and_no_new_model_calls(self):
        self.save(decision='included')
        state = workspace_state(self.project, self.user)
        self.assertEqual(state['counts']['finalized'], 1)
        self.assertIsNone(state['latest_run_id'])

    def test_criteria_change_requires_reconfirmation_without_destroying_review(self):
        self.config()
        self.save()
        self.config(expected_version=1, criteria=['排除非随机研究'])
        state = workspace_state(self.project, self.user)
        self.assertEqual(state['counts']['remaining'], 1)
        self.assertEqual(state['counts']['needs_reconfirmation'], 1)
        row = reference_query(self.project).get()
        self.assertEqual(row.current_review.decision, 'included')

    def test_excluded_requires_reason_and_existing_pdf_cannot_be_not_retrieved(self):
        with self.assertRaisesMessage(RescreenError, '理由'):
            self.save(decision='excluded')
        with self.assertRaisesMessage(RescreenError, '已存在'):
            self.save(decision='not_retrieved')

    def test_stale_input_and_criteria_cannot_overwrite(self):
        self.config()
        with self.assertRaisesMessage(RescreenError, '已变化'):
            self.save(input_version=99)
        with self.assertRaisesMessage(RescreenError, '已变化'):
            self.save(criteria_revision_id=999)

    def test_private_prompt_is_not_returned_to_regular_user_or_stage_metadata(self):
        self.user.profile.role = 'researcher'
        self.user.profile.save(update_fields=['role'])
        config = self.config(custom_prompt='PRIVATE-PROMPT-MARKER')
        self.assertIn('custom_prompt', config)
        self.user.profile.role = 'user'
        self.user.profile.save(update_fields=['role'])
        state = self.client.get('/api/rescreening/workspace/', {'project_id': self.project.pk})
        self.assertEqual(state.status_code, 200)
        self.assertNotIn('PRIVATE-PROMPT-MARKER', str(state.data))
        self.assertNotIn('protocol_prompt', str(state.data))
        self.assertNotIn('PRIVATE-PROMPT-MARKER', str(list(ProjectStage.objects.filter(project=self.project).values())))
        with self.assertRaisesMessage(RescreenError, '无权修改'):
            self.config(expected_version=1, custom_prompt='try overwrite')

    def test_settings_conflict_and_normal_save_preserves_private_prompt(self):
        self.user.profile.role = 'researcher'
        self.user.profile.save(update_fields=['role'])
        self.config(custom_prompt='private')
        with self.assertRaisesMessage(RescreenError, '其他页面'):
            self.config()
        self.user.profile.role = 'user'
        self.user.profile.save(update_fields=['role'])
        self.config(expected_version=1)
        from core.rescreening.models import RescreenSettings
        self.assertEqual(RescreenSettings.objects.get().custom_prompt, 'private')

    def test_paginated_api_counts_filters_and_permissions(self):
        self.config()
        self.save()
        url = '/api/rescreening/workspace/references/'
        response = self.client.get(url, {'project_id': self.project.pk, 'status': 'included', 'page_size': 1})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['data']['total'], 1)
        self.assertTrue(response.data['data']['items'][0]['review_valid'])
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(url, {'project_id': self.project.pk}).status_code, 403)
        self.assertEqual(self.client.get(f'/api/rescreening/references/{self.ref.pk}/review/').status_code, 404)

    def test_selection_identifiers_cover_all_pages_and_keep_filters_and_permissions(self):
        from core.rescreening.models import RescreenReference
        refs = [RescreenReference.objects.create(
            project=self.project, corpus=self.ref.corpus, import_batch=self.ref.import_batch,
            introduced_revision=self.ref.introduced_revision,
            source_key=f'selection:{index}', title=f'Selection article {index}',
        ) for index in range(3)]
        url = '/api/rescreening/workspace/references/'
        params = {'project_id': self.project.pk, 'q': 'Selection', 'ids_only': '1', 'page_size': 1}
        response = self.client.get(url, params)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['data'], [row.pk for row in refs])
        refs[0].removed_revision = self.ref.introduced_revision + 1
        refs[0].save(update_fields=['removed_revision'])
        self.assertEqual(self.client.get(url, params).data['data'], [row.pk for row in refs[1:]])
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(url, params).status_code, 403)

    def test_review_tabs_use_global_counts_and_sql_filters(self):
        self.config()
        suggestion = self.suggestion()
        suggestion.consensus = 'conflict'
        suggestion.save(update_fields=['consensus'])
        self.save(decision='pending')
        state = workspace_state(self.project, self.user)
        self.assertEqual(state['counts']['conflict'], 1)
        self.assertEqual(state['counts']['pending'], 1)
        url = '/api/rescreening/workspace/references/'
        for status in ('conflict', 'pending'):
            response = self.client.get(url, {'project_id': self.project.pk, 'status': status, 'page_size': 1})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data['data']['total'], int(status == 'pending'))
            if status == 'pending':
                self.assertEqual(response.data['data']['items'][0]['source_type'], 'pdf')
        self.config(expected_version=1, criteria=['排除非随机研究'])
        state = workspace_state(self.project, self.user)
        self.assertEqual(state['counts']['pending'], 0)
        self.assertEqual(state['counts']['conflict'], 0)
        self.assertEqual(state['counts']['needs_reconfirmation'], 1)
        for status in ('conflict', 'pending'):
            response = self.client.get(url, {'project_id': self.project.pk, 'status': status})
            self.assertEqual(response.data['data']['total'], 0)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(url, {'project_id': self.project.pk, 'status': 'conflict'}).status_code, 403)

    def test_fulltext_cards_count_all_references_not_current_page(self):
        state = workspace_state(self.project, self.user)
        self.assertEqual((state['counts']['bound'], state['counts']['missing'], state['counts']['fulltext_failed']), (1, 0, 0))
        asset = self.ref.current_binding.asset
        asset.status = 'failed'
        asset.save(update_fields=['status'])
        state = workspace_state(self.project, self.user)
        self.assertEqual((state['counts']['bound'], state['counts']['ready'], state['counts']['fulltext_failed']), (1, 0, 1))
        from core.rescreening.services.fulltext_binding import bind_fulltext
        bind_fulltext(reference=self.ref, asset=None, user=self.user, expected_version=self.ref.input_version)
        state = workspace_state(self.project, self.user)
        self.assertEqual((state['counts']['bound'], state['counts']['missing'], state['counts']['fulltext_failed']), (0, 1, 0))

    def test_ai_lists_track_current_results_and_invalidate_changed_inputs(self):
        self.config()
        url = '/api/rescreening/workspace/references/'

        def assert_lists(pending, completed):
            counts = workspace_state(self.project, self.user)['counts']
            self.assertEqual((counts['ai_pending'], counts['ai_completed']), (pending, completed))
            for status, count in [('ai_pending', pending), ('ai_completed', completed)]:
                response = self.client.get(url, {'project_id': self.project.pk, 'status': status, 'page_size': 1})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data['data']['total'], count)

        assert_lists(1, 0)
        item = self.suggestion()
        assert_lists(0, 1)
        item.status = 'partial'
        item.save(update_fields=['status'])
        assert_lists(1, 0)
        item.status = 'completed'
        item.save(update_fields=['status'])
        assert_lists(0, 1)
        self.config(expected_version=1, criteria=['新的排除标准'])
        assert_lists(1, 0)
        self.suggestion()
        assert_lists(0, 1)
        self.ref.input_version += 1
        self.ref.save(update_fields=['input_version'])
        assert_lists(1, 0)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(url, {'project_id': self.project.pk, 'status': 'ai_completed'}).status_code, 403)

    def test_save_api_refreshes_stats_and_history(self):
        detail = self.client.get(f'/api/rescreening/references/{self.ref.pk}/review/').data['data']
        response = self.client.post(f'/api/rescreening/references/{self.ref.pk}/review/', {
            'input_version': detail['input_version'], 'expected_version': 0, 'criteria_revision_id': None,
            'suggestion_id': None, 'suggestion_revision': 0, 'decision': 'included', 'note': '已阅读全文',
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['data']['review_valid'])
        history = self.client.get(f'/api/rescreening/references/{self.ref.pk}/review/history/').data['data']
        self.assertEqual(history['total'], 1)

    def suggestion(self):
        from core.rescreening.models import RescreenRun, RescreenCriteriaRevision
        from core.bibliography import bibliography_snapshot
        run = RescreenRun.objects.create(corpus=self.ref.corpus, input_revision=self.ref.corpus.revision,
            criteria_revision=RescreenCriteriaRevision.objects.latest('pk'), model_ids=['deepseek-v4-flash'],
            config_snapshot={}, status='completed', total_count=1, processed_count=1)
        return RescreenRunItem.objects.create(run=run, reference=self.ref, input_version=self.ref.input_version,
            raw_metadata_version=self.ref.raw_metadata_versions.get(input_version=self.ref.input_version),
            asset=self.ref.current_binding.asset, bibliography_snapshot=bibliography_snapshot(self.ref),
            status='completed', consensus='included', result_revision=1)

    def test_ai_categories_before_review_do_not_finalize_or_unlock_export(self):
        self.config()
        item = self.suggestion()
        url = '/api/rescreening/workspace/references/'
        for decision in ('included', 'excluded', 'pending'):
            item.consensus = decision
            item.save(update_fields=['consensus'])
            state = workspace_state(self.project, self.user)
            self.assertEqual(state['review_counts'][decision], 1)
            self.assertEqual(state['review_counts']['unreviewed'], 0)
            self.assertEqual(state['counts']['finalized'], 0)
            self.assertEqual(state['counts']['remaining'], 1)
            self.assertFalse(state['steps'][4]['completed'])
            response = self.client.get(url, {'project_id': self.project.pk, 'status': decision})
            self.assertEqual(response.data['data']['total'], 1)
        self.config(expected_version=1, criteria=['排除非临床研究'])
        self.assertEqual(workspace_state(self.project, self.user)['review_counts']['unreviewed'], 1)

    def test_two_completed_three_partial_share_all_list_and_review_counts(self):
        from core.rescreening.models import RescreenModelResult
        from core.tests.test_qa_fulltext import make_pdf
        from core.bibliography import bibliography_snapshot
        refs = [self.ref]
        for i in range(4):
            _, added = self.ready(make_pdf(text=f'Unique paper {i}', pages=2), references=True)
            refs.append(added[0])
        for ref in refs:
            ref.refresh_from_db()
        self.config()
        first = self.suggestion()
        items = [first]
        for ref in refs[1:]:
            items.append(RescreenRunItem.objects.create(run=first.run, reference=ref,
                input_version=ref.input_version, raw_metadata_version=ref.raw_metadata_versions.get(input_version=ref.input_version),
                asset=ref.current_binding.asset, bibliography_snapshot=bibliography_snapshot(ref),
                status='partial', consensus='pending', result_revision=1))
        for i, item in enumerate(items):
            item.status = 'completed' if i < 2 else 'partial'
            item.consensus = 'pending'
            item.save(update_fields=['status', 'consensus'])
            RescreenModelResult.objects.create(item=item, model_id='model-a', status='completed', decision='pending')
            RescreenModelResult.objects.create(item=item, model_id='model-b', status='completed' if i < 2 else 'failed', decision='pending' if i < 2 else '')
        state = workspace_state(self.project, self.user)
        self.assertEqual((state['counts']['ai_completed'], state['counts']['ai_pending']), (5, 0))
        self.assertEqual((state['review_counts']['pending'], state['review_counts']['unreviewed']), (5, 0))
        self.assertEqual(state['counts']['finalized'], 0)
        for status in ('ai_completed', 'pending'):
            response = self.client.get('/api/rescreening/workspace/references/', {'project_id':self.project.pk,'status':status,'page_size':2})
            self.assertEqual(response.data['data']['total'],5)
        # Failed models remain failed and eligible for explicit retry.
        self.assertEqual(RescreenModelResult.objects.filter(status='failed').count(),3)
        items[-1].model_results.update(status='failed',decision='')
        state = workspace_state(self.project, self.user)
        self.assertEqual((state['counts']['ai_completed'],state['counts']['ai_pending']), (4,1))
        self.assertEqual(state['review_counts']['unreviewed'],1)

    def test_run_numbers_restart_in_each_project_and_are_stable_across_pages(self):
        from core.models import Project
        from core.rescreening.models import RescreenCorpus,RescreenRun,RescreenCriteriaRevision
        other=Project.objects.create(name='Other numbering project',owner=self.user)
        corpus=RescreenCorpus.objects.create(project=other)
        criteria=RescreenCriteriaRevision.objects.create(corpus=corpus,revision=1,criteria=['Exclude'])
        RescreenRun.objects.create(corpus=corpus,criteria_revision=criteria,input_revision=1,model_ids=[],config_snapshot={})
        self.config()
        first=self.suggestion().run
        second=self.suggestion().run
        url='/api/rescreening/ai/runs/'
        response=self.client.get(url,{'project_id':self.project.pk,'page_size':1})
        self.assertEqual(response.data['data']['items'][0]['project_number'],2)
        response=self.client.get(url,{'project_id':self.project.pk,'page_size':1,'page':2})
        self.assertEqual(response.data['data']['items'][0]['project_number'],1)
        self.assertEqual(self.client.get(f'/api/rescreening/ai/runs/{first.pk}/').data['data']['project_number'],1)
        response=self.client.get(url,{'project_id':other.pk})
        self.assertEqual(response.data['data']['items'][0]['project_number'],1)

    def test_legacy_model_disagreement_and_manual_override_share_filters(self):
        from core.rescreening.models import RescreenModelResult
        self.config()
        item = self.suggestion()
        item.consensus = 'pending'
        item.save(update_fields=['consensus'])
        for model, decision in [('model-a', 'included'), ('model-b', 'excluded')]:
            RescreenModelResult.objects.create(item=item, model_id=model, status='completed', decision=decision)
        self.assertEqual(workspace_state(self.project, self.user)['review_counts']['conflict'], 1)
        response = self.client.get('/api/rescreening/workspace/references/', {'project_id': self.project.pk, 'status': 'conflict'})
        self.assertEqual(response.data['data']['total'], 1)
        self.assertEqual(response.data['data']['items'][0]['suggestion'], 'conflict')
        item.status='partial'
        item.save(update_fields=['status'])
        RescreenModelResult.objects.create(item=item, model_id='model-c',status='failed')
        self.assertEqual(workspace_state(self.project,self.user)['review_counts']['conflict'],1)
        detail=self.client.get(f'/api/rescreening/ai/items/{item.pk}/')
        self.assertEqual(detail.data['data']['consensus'],'conflict')
        self.save(decision='included')
        state = workspace_state(self.project, self.user)
        self.assertEqual(state['review_counts']['included'], 1)
        self.assertEqual(state['review_counts']['conflict'], 0)

    def test_bound_and_missing_filters_partition_the_list(self):
        for status, total in [('bound', 1), ('missing', 0)]:
            response = self.client.get('/api/rescreening/workspace/references/', {'project_id': self.project.pk, 'status': status})
            self.assertEqual(response.data['data']['total'], total)

    def test_new_run_or_retry_changes_suggestion_but_preserves_human_history(self):
        self.config()
        first = self.suggestion()
        self.save()
        self.assertEqual(workspace_state(self.project, self.user)['counts']['remaining'], 0)
        first.result_revision += 1
        first.save(update_fields=['result_revision'])
        self.assertEqual(workspace_state(self.project, self.user)['counts']['needs_reconfirmation'], 1)
        with self.assertRaisesMessage(RescreenError, '已变化'):
            self.save(expected_version=1, suggestion_revision=1)
        self.save(expected_version=1)
        second = self.suggestion()
        self.assertEqual(workspace_state(self.project, self.user)['counts']['remaining'], 1)
        self.assertEqual(RescreenReviewEvent.objects.count(), 2)
        self.assertNotEqual(second.pk, first.pk)

    def test_review_after_bibliography_enrichment_and_multiple_runs_uses_current_input_version(self):
        from core.rescreening.models import RescreenReview
        from core.rescreening.services.pdf_bibliography import enrich_pdf_references
        self.config()
        self.suggestion()
        first_review = self.save(note='保留旧输入的审核')
        self.save(expected_version=1, note='旧审核第二次修改')
        enrich_pdf_references(self.ref.current_binding.asset, {
            'version': 'test', 'fields': {'publication_year': '2020'}, 'sources': {}})
        self.ref.refresh_from_db()
        self.suggestion()
        latest = self.suggestion()
        url = f'/api/rescreening/references/{self.ref.pk}/review/'
        detail = self.client.get(url).data['data']
        self.assertTrue(detail['needs_reconfirmation'])
        self.assertEqual(detail['review']['version'], 2)
        self.assertEqual(detail['review_version'], 0)
        self.assertEqual(detail['suggestion_id'], latest.pk)
        payload = dict(input_version=detail['input_version'], expected_version=detail['review_version'],
            criteria_revision_id=detail['criteria_revision_id'], suggestion_id=detail['suggestion_id'],
            suggestion_revision=detail['suggestion_revision'], decision='included', note='确认新输入')
        response = self.client.post(url, payload, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['data']['review_version'], 1)
        self.assertFalse(response.data['data']['needs_reconfirmation'])
        self.assertEqual(self.client.post(url, payload, format='json').status_code, 409)
        payload['expected_version'] = 1
        self.assertEqual(self.client.post(url, payload, format='json').status_code, 200)
        self.assertEqual(RescreenReview.objects.filter(reference=self.ref).count(), 2)
        first_review.refresh_from_db()
        self.assertEqual(first_review.note, '旧审核第二次修改')
        self.assertEqual(first_review.version, 2)

    def test_not_retrieved_can_be_finalized_without_any_pdf(self):
        from core.rescreening.services.fulltext_binding import bind_fulltext
        self.ref = bind_fulltext(reference=self.ref, asset=None, user=self.user, expected_version=self.ref.input_version)
        self.save(decision='not_retrieved', note='已尝试获取，作者未回复')
        self.assertEqual(workspace_state(self.project, self.user)['counts']['not_retrieved'], 1)

    def test_prompt_is_frozen_in_actual_estimate_without_any_provider_calls(self):
        from core.rescreening.services.ai_runs import prepare
        self.user.profile.role = 'researcher'
        self.user.profile.save(update_fields=['role'])
        self.config(custom_prompt='私有项目补充要求')
        with patch('core.ai.providers.provider_is_configured', return_value=True):
            prepared = prepare(self.project, [self.ref.pk], ['排除动物研究'], ['deepseek-v4-flash'])
        self.assertIn('私有项目补充要求', prepared['template'])
        self.assertIn('criteria_results', prepared['template'])
        self.assertEqual(prepared['settings_version'], 1)

    def test_noop_settings_save_does_not_invalidate_runs(self):
        self.config()
        unchanged = self.config(expected_version=1)
        self.assertEqual(unchanged['version'], 1)
