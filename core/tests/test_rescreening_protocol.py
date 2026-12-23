"""Exclusion polarity, coverage and consensus at the model protocol boundary."""
import json
from types import SimpleNamespace
from django.test import SimpleTestCase
from core.rescreening.services import ai_protocol as protocol
from core.rescreening.errors import RescreenError


class RescreenProtocolTests(SimpleTestCase):
    criteria = [{'id': 'C1', 'text': '未提到奥希替尼'}, {'id': 'C2', 'text': '未提到无进展生存期'}]

    def package(self, strategy='full'):
        return {'strategy': strategy, 'total_spans': 4, 'selected_spans': 4 if strategy == 'full' else 1,
                'source_complete': True, 'criterion_evidence': {'C1': ['S1'], 'C2': ['S1']},
                'evidence': [{'id': 'S1', 'text': 'We studied cardiovascular AI prediction models.', 'page': 1}]}

    def test_negative_exclusions_and_coverage_are_explicit_in_each_request(self):
        for strategy in ('full', 'retrieved'):
            prompt = protocol.make_prompt(self.package(strategy), {'title': 'Cardiovascular AI'}, self.criteria)
            data = json.loads(prompt.split('\n')[-1])
            self.assertEqual(data['criteria'], self.criteria)
            self.assertEqual(data['coverage']['strategy'], strategy)
            self.assertIn('完整全文确认该内容未出现', prompt)
            self.assertIn('片段中未出现某词，不能证明全文未提到', prompt)
            self.assertIn('不能反转为', prompt)
            self.assertNotIn('不得把未提到某事项当作触发排除', prompt)

    def test_exclusion_and_uncertainty_are_derived_from_per_criterion_judgments(self):
        for judgments, expected in [(('violated', 'violated'), 'excluded'),
                                     (('satisfied', 'satisfied'), 'included'),
                                     (('unclear', 'unclear'), 'pending'),
                                     (('unclear', 'violated'), 'excluded')]:
            body = {'decision': expected, 'reason': '按当前标准及覆盖范围判断', 'criteria_results': [
                {'criterion_id': criterion['id'], 'judgment': judgment,
                 'reason': '核对全文报告范围', 'evidence_ids': ['S1']}
                for criterion, judgment in zip(self.criteria, judgments)]}
            parsed = protocol.parse_result(json.dumps(body), self.package(), self.criteria)
            self.assertEqual(parsed['decision'], expected)

    def test_disagreement_is_distinct_from_uncertain_or_failed_models(self):
        def results(*decisions):
            return [SimpleNamespace(status='completed', decision=decision) for decision in decisions]
        self.assertEqual(protocol.consensus(results('included', 'excluded')), 'conflict')
        self.assertEqual(protocol.consensus(results('included', 'excluded', 'pending')), 'conflict')
        self.assertEqual(protocol.consensus(results('included', 'pending')), 'pending')
        self.assertEqual(protocol.consensus(results('included', 'included')), 'included')
        self.assertEqual(protocol.consensus([SimpleNamespace(status='failed', decision='')]), 'pending')

    def test_contradictory_overall_decision_is_rejected(self):
        body = {'decision': 'included', 'reason': '两条排除条件均触发', 'criteria_results': [
            {'criterion_id': row['id'], 'judgment': 'violated', 'reason': '未报告', 'evidence_ids': ['S1']}
            for row in self.criteria]}
        with self.assertRaisesMessage(RescreenError, '整体结论与逐条排除判断矛盾'):
            protocol.parse_result(json.dumps(body), self.package(), self.criteria)
