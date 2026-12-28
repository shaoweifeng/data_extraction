from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient
from core.models import Project
from core.research.models import LiteratureSearch, SearchStrategy
from core.research.presentation import searches_for, strategy_versions


class SearchPresentationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('search-numbering')
        self.project = Project.objects.create(name='numbering', owner=self.user)
        self.other_project = Project.objects.create(name='other', owner=self.user)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def version(self, topic, project=None):
        return SearchStrategy.objects.create(project=project or self.project, created_by=self.user,
            snapshot={'topic_id': topic, 'topic': topic, 'query': 'asthma', 'groups': []})

    def test_topic_heads_and_version_cursors_are_independent(self):
        first = self.version('older')
        recent = [self.version('new') for _ in range(35)]
        self.version('outside', self.other_project)
        def page(**kwargs):
            return self.client.get('/api/research/strategies/', {'project_id': self.project.pk, **kwargs}).data
        heads = page(view='topics', page_size=1)
        self.assertEqual(heads['versions'][0]['id'], recent[-1].pk)
        self.assertEqual(page(view='topics', before=heads['next_before'])['versions'][0]['id'], first.pk)
        cursor = page(topic_id='new')['next_before']
        self.assertEqual([r['display_number'] for r in page(topic_id='new', before=cursor)['versions']], [5,4,3,2,1])

    def test_prompt_version_labels_are_project_local(self):
        from core.research.models import ResearchPromptVersion
        self.user.profile.role='researcher'
        self.user.profile.save(update_fields=['role'])
        for project in (self.other_project,self.project,self.other_project,self.project):
            ResearchPromptVersion.objects.create(project=project,created_by=self.user,config={})
        result=self.client.get('/api/research/prompts/',{'project_id':self.project.pk})
        self.assertEqual(result.status_code,200)
        self.assertEqual([r['project_number'] for r in result.data['versions']],[2,1])
        other=self.client.get('/api/research/prompts/',{'project_id':self.other_project.pk})
        self.assertEqual([r['project_number'] for r in other.data['versions']],[2,1])

    def search(self, topic, version=None, project=None, **fields):
        snapshot = {'topic_id': topic, 'snapshot': {'topic': topic}}
        if version:
            snapshot['strategy_id'] = version.pk
        return LiteratureSearch.objects.create(project=project or self.project, created_by=self.user,
            source='pubmed', query='asthma', strategy_snapshot=snapshot, **fields)

    def test_numbers_restart_per_project_and_topic_and_survive_pagination(self):
        first = self.version('A')
        self.version('unrelated', self.other_project)
        second = self.version('A')
        fresh = self.version('B')
        versions = {row['id']: row for row in strategy_versions(self.project)}
        self.assertEqual([versions[v.pk]['display_number'] for v in (first, second, fresh)], [1, 2, 1])
        self.assertEqual([versions[v.pk]['history_number'] for v in (first, second, fresh)], [1, 2, 3])
        a1 = self.search('A')
        self.search('A', project=self.other_project)
        a2 = self.search('A')
        b1 = self.search('B')
        rows = dict(searches_for(self.project).values_list('pk', 'display_number'))
        self.assertEqual([rows[r.pk] for r in (a1, a2, b1)], [1, 2, 1])
        response = self.client.get('/api/research/searches/', {'project_id': self.project.pk, 'topic': 'A', 'page_size': 1, 'page': 2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['items'][0]['id'], a1.pk)
        self.assertEqual(response.data['items'][0]['display_number'], 1)
        self.assertEqual(response.data['total'], 2)

    def test_latest_full_result_is_preferred_without_summing_retries_or_previews(self):
        version = self.version('A')
        self.search('A', version, status='completed', retrieved=50, total=600, provenance={'purpose': 'preview'})
        self.search('A', version, status='partial', retrieved=200, total=600)
        self.search('A', version, status='completed', retrieved=600, total=600)
        self.search('A', version, status='completed', retrieved=100, total=600, provenance={'purpose': 'preview'})
        summary = strategy_versions(self.project)[0]['records']
        self.assertEqual(summary, {'preview': False, 'status': 'completed', 'retrieved': 600, 'total': 600})
        response = self.client.get('/api/research/strategies/', {'project_id': self.project.pk})
        self.assertEqual(response.data['versions'][0]['records']['retrieved'], 600)
        unused = self.version('B')
        self.assertIsNone(next(v for v in strategy_versions(self.project) if v['id'] == unused.pk)['records'])

    def test_completion_requires_nonempty_completed_full_results_in_current_topic(self):
        self.search('A', status='completed', retrieved=50, provenance={'purpose': 'preview'})
        self.search('A', status='partial', retrieved=60)
        self.search('B', status='completed', retrieved=100)
        active = self.search('B', status='running')
        params = {'project_id': self.project.pk, 'topic': 'A'}
        result = self.client.get('/api/research/searches/', params).data
        self.assertFalse(result['summary']['completed_full'])
        self.assertFalse(result['summary']['running'])
        self.assertEqual(result['active_run']['id'], active.pk)
        self.assertTrue(all(row['topic'] == 'A' for row in result['items']))
        self.search('A', status='completed', retrieved=0)
        self.assertFalse(self.client.get('/api/research/searches/', params).data['summary']['completed_full'])
        self.search('A', status='completed', retrieved=120)
        self.assertTrue(self.client.get('/api/research/searches/', params).data['summary']['completed_full'])

    def test_old_manual_records_and_new_topic_snapshots_receive_stable_numbers(self):
        manual = LiteratureSearch.objects.create(project=self.project, source='pubmed', query='old', strategy_snapshot={})
        new = LiteratureSearch.objects.create(project=self.project, source='pubmed', query='new', strategy_snapshot={'topic': 'B'})
        rows = {row.pk: row for row in searches_for(self.project)}
        self.assertEqual(rows[manual.pk].display_number, 1)
        self.assertEqual(rows[manual.pk].topic_name, '')
        self.assertEqual(rows[new.pk].display_number, 1)
        self.assertEqual(rows[new.pk].topic_name, 'B')

    def test_same_name_legacy_topics_are_independent_and_continuation_keeps_identity(self):
        first = SearchStrategy.objects.create(project=self.project, snapshot={'topic': 'same', 'groups': []})
        second = SearchStrategy.objects.create(project=self.project, snapshot={'topic': 'same', 'groups': []})
        one = self.search('same', first, retrieved=50, status='completed')
        two = self.search('same', second, retrieved=100, status='completed')
        # These predate topic IDs, as do the user's separate historical topics.
        for row in (one, two):
            row.strategy_snapshot.pop('topic_id')
            row.save(update_fields=['strategy_snapshot'])
        versions = {v['id']: v for v in strategy_versions(self.project)}
        self.assertNotEqual(versions[first.pk]['snapshot']['topic_id'], versions[second.pk]['snapshot']['topic_id'])
        params = {'project_id': self.project.pk, 'topic_id': f'legacy:{first.pk}'}
        result = self.client.get('/api/research/searches/', params).data
        self.assertEqual([row['id'] for row in result['items']], [one.pk])
        continued = SearchStrategy.objects.create(project=self.project, snapshot={'topic':'same', 'topic_id':f'legacy:{first.pk}'})
        versions = {v['id']: v for v in strategy_versions(self.project)}
        self.assertEqual(versions[continued.pk]['display_number'], 2)
        self.assertEqual(versions[second.pk]['display_number'], 1)

    def test_delete_history_topic_keeps_search_data_and_same_name_topics_separate(self):
        first = SearchStrategy.objects.create(project=self.project, snapshot={'topic': 'same', 'groups': []})
        other = SearchStrategy.objects.create(project=self.project, snapshot={'topic': 'same', 'groups': []})
        continuation = SearchStrategy.objects.create(project=self.project,
            snapshot={'topic': 'same', 'topic_id': f'legacy:{first.pk}', 'groups': []})
        search = self.search('same', first, status='completed', retrieved=3)
        result = self.client.post(f'/api/research/strategies/{continuation.pk}/delete-topic/',
                                 {'project_id': self.project.pk}, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual([v['id'] for v in result.data['versions']], [other.pk])
        self.assertEqual(result.data['versions'][0]['history_number'], 2)
        self.assertTrue(LiteratureSearch.objects.filter(pk=search.pk).exists())
        self.assertEqual(SearchStrategy.objects.filter(project=self.project).count(), 3)
        repeated = self.client.post(f'/api/research/strategies/{first.pk}/delete-topic/',
                                   {'project_id': self.project.pk}, format='json')
        self.assertEqual(repeated.status_code, 200)
        wrong_project = self.client.post(f'/api/research/strategies/{other.pk}/delete-topic/',
            {'project_id': self.other_project.pk}, format='json')
        self.assertEqual(wrong_project.status_code, 404)
        self.assertEqual(len(strategy_versions(self.project)), 1)

    def test_screening_batch_numbers_start_at_one_per_project(self):
        from core.screening.models import ReferenceImportBatch, ScreeningCorpus
        from core.screening.services.import_service import batch_payload
        other_corpus = ScreeningCorpus.objects.create(project=self.other_project)
        corpus = ScreeningCorpus.objects.create(project=self.project)
        ReferenceImportBatch.objects.create(project=self.other_project,corpus=other_corpus,
            operation='add',base_revision=0,target_revision=1)
        first = ReferenceImportBatch.objects.create(project=self.project,corpus=corpus,
            operation='add',base_revision=0,target_revision=1)
        second = ReferenceImportBatch.objects.create(project=self.project,corpus=corpus,
            operation='add',base_revision=0,target_revision=1)
        self.assertGreater(first.pk, 1)
        self.assertEqual(batch_payload(first)['display_number'],1)
        self.assertEqual(batch_payload(second)['display_number'],2)
        result=self.client.get('/api/screening-imports/',{'project':self.project.pk})
        self.assertEqual(result.status_code,200)
        self.assertEqual([item['display_number'] for item in result.data['results']],[2,1])
