from django.test import SimpleTestCase
from core.research.date_range import normalize_date_range, apply_date_range
from core.research.errors import ResearchError
from core.research.strategy import compile_strategy


class PublicationDateTests(SimpleTestCase):
    def test_long_compiled_query_and_date_filter_are_not_cut_at_5000(self):
        data={'topic':'长检索式','groups':[{'name':f'概念{g}','terms':[
            {'text':f'long research concept {g} synonym {i}','field':'tiab'} for i in range(30)]} for g in range(8)],
            'date_range':{'from':'2020-01-01'}}
        result=compile_strategy(data)
        self.assertGreater(len(result['query']),10000)
        self.assertIn('long research concept 7 synonym 29',result['query'])
        self.assertTrue(result['query'].endswith('"3000/12/31"[dp])'))

    def test_ranges_are_outer_and_constraints_even_with_not_or_logic(self):
        dates = {'from':'2020-01-01','to':'2024-02-29'}
        data={'topic':'日期测试','operator':'OR','study_operator':'NOT','study_types':['cohort'],
              'groups':[{'name':'主题','enabled':True,'terms':[{'text':'asthma','field':'tiab'}]}], 'date_range':dates}
        result=compile_strategy(data)
        self.assertEqual(result['date_range'], dates)
        self.assertEqual(result['query'], apply_date_range(result['query_without_dates'], dates))
        self.assertTrue(result['query'].endswith('AND ("2020/01/01"[dp] : "2024/02/29"[dp])'))
        self.assertIn(' NOT ', result['query_without_dates'])

    def test_invalid_dates_and_reversed_ranges_are_rejected(self):
        for dates in [[],False,{'from':'2023-02-29'},{'from':'2024-13-01'},
                      {'from':'20250101'},{'to':17},{'from':'2025-01-02','to':'2025-01-01'}, {'from':'0999-12-31'}]:
            with self.subTest(dates=dates), self.assertRaises(ResearchError):normalize_date_range(dates)

    def test_unrestricted_and_open_ranges(self):
        self.assertEqual(apply_date_range('asthma',{}),'asthma')
        self.assertIn('"1000/01/01"[dp]',apply_date_range('asthma',{'to':'2020-12-31'}))
        self.assertIn('"3000/12/31"[dp]',apply_date_range('asthma',{'from':'2020-01-01'}))
