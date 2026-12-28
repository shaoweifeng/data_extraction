"""Long PubMed queries exercise pinned transport; no external requests are sent."""
import http.client
import io
import ssl
from unittest.mock import Mock, patch
from urllib.parse import parse_qs
import requests
from django.test import SimpleTestCase
from core.fulltext.errors import FulltextError
from core.fulltext.network import checked_url
from core.research.errors import ResearchError
from core.research.network import bounded_get
from core.research.search import request,read_json,parse_pubmed

BASE='https://eutils.ncbi.nlm.nih.gov/entrez/eutils/'


class Response(io.BytesIO):
    status=200
    def getheader(self,name,default=None):
        return {'Content-Length':str(len(self.getvalue()))}.get(name,default)


@patch('core.research.network.paced')
class LongQueryTransportTests(SimpleTestCase):
    def transport(self,query,path='esearch.fcgi',params=None):
        connection=Mock(sock=None)
        connection.getresponse.return_value=Response(b'{"esearchresult":{"count":"0","idlist":[]}}')
        with patch('core.fulltext.network.public_addresses',return_value=['8.8.8.8']),patch('core.fulltext.network._PinnedHTTPS',return_value=connection) as pinned:
            response=bounded_get(BASE+path,params if params is not None else {'db':'pubmed','term':query,'retmode':'json'})
        self.assertEqual(response.status_code,200)
        pinned.assert_called_once()
        return connection.request.call_args

    def test_short_query_uses_post(self,paced):
        args=self.transport('asthma')
        self.assertEqual(args.args[0],'POST')
        self.assertEqual(args.args[1],'/entrez/eutils/esearch.fcgi')
        self.assertEqual(parse_qs(args.kwargs['body'].decode()),{'db':['pubmed'],'term':['asthma'],'retmode':['json']})

    def test_short_efetch_uses_post_and_preserves_parameters(self,paced):
        params={'db':'pubmed','id':'38503990','retmode':'xml'}
        args=self.transport('', 'efetch.fcgi',params)
        self.assertEqual(args.args[0],'POST')
        self.assertEqual(args.args[1],'/entrez/eutils/efetch.fcgi')
        self.assertEqual(parse_qs(args.kwargs['body'].decode()),{k:[v] for k,v in params.items()})

    def test_other_endpoints_and_databases_keep_get(self,paced):
        for path,params in (('esummary.fcgi',{'db':'pubmed','id':'1'}),
                            ('esearch.fcgi',{'db':'pmc','term':'asthma'})):
            with self.subTest(path=path,params=params):
                args=self.transport('',path,params)
                self.assertEqual(args.args[0],'GET')
                self.assertIsNone(args.kwargs['body'])

    def test_long_query_and_partition_terms_use_post_without_truncation(self,paced):
        # Includes Unicode, literal plus, quotes and field tags; URL encoding
        # is substantially larger than the visible query, as in the incident.
        for query in (' OR '.join(['"wearable activity tracker"[tiab]']*60),
                      ' OR '.join(f'"research synonym {i}"[tiab]' for i in range(500)),
                      ' OR '.join(['"活动追踪器 + adults"[tiab]']*100)+' AND 1:50000000[uid]'):
            with self.subTest(query_length=len(query)):
                args=self.transport(query)
                self.assertEqual(args.args[0],'POST')
                self.assertEqual(args.args[1],'/entrez/eutils/esearch.fcgi')
                self.assertEqual(parse_qs(args.kwargs['body'].decode())['term'],[query])
                self.assertIn('application/x-www-form-urlencoded',args.kwargs['headers']['Content-Type'])
                self.assertEqual(args.kwargs['headers']['Accept-Encoding'],'identity')

    def test_long_efetch_parameters_use_same_transport(self,paced):
        query=','.join(str(i) for i in range(1000,2000))
        args=self.transport(query,'efetch.fcgi',{'db':'pubmed','id':query,'retmode':'xml'})
        self.assertEqual(args.args[0],'POST')
        self.assertEqual(parse_qs(args.kwargs['body'].decode())['id'],[query])

    def test_preview_uses_post_for_long_queries(self,paced):
        from core.research.strategy import preview
        query=' OR '.join(['"wearable activity tracker"[tiab]']*100)
        connection=Mock(sock=None)
        connection.getresponse.return_value=Response(b'{"esearchresult":{"count":"12","idlist":["1"]}}')
        with patch('core.fulltext.network.public_addresses',return_value=['8.8.8.8']),patch('core.fulltext.network._PinnedHTTPS',return_value=connection):
            result=preview(query)
        self.assertEqual(result['count'],12)
        self.assertEqual(result['query'],query)
        args=connection.request.call_args
        self.assertEqual(args.args[0],'POST')
        self.assertEqual(parse_qs(args.kwargs['body'].decode())['term'],[query])

    def test_long_query_does_not_weaken_private_address_rejection(self,paced):
        with patch('core.fulltext.network.socket.getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',443))]),patch('core.fulltext.network._PinnedHTTPS') as pinned:
            with self.assertRaises(ResearchError) as caught:
                bounded_get(BASE+'esearch.fcgi',{'db':'pubmed','term':'asthma OR '*300})
        self.assertEqual(caught.exception.code,'search_unsafe_address')
        pinned.assert_not_called()
        with self.assertRaises(FulltextError):checked_url('https://example.org/'+('x'*2100))

    def test_other_service_long_urls_get_explicit_error(self,paced):
        with self.assertRaises(ResearchError) as caught:
            bounded_get('https://www.ebi.ac.uk/test',{'query':'x'*2100})
        self.assertEqual(caught.exception.code,'search_url_too_long')
        self.assertIn('2000',str(caught.exception))


class SearchErrorTests(SimpleTestCase):
    def test_connection_failures_preserve_actionable_causes(self):
        for error,code in (
            (FulltextError('dns_failed','hidden'),'search_dns_failed'),
            (FulltextError('unsafe_url','hidden'),'search_invalid_url'),
            (TimeoutError(),'search_network_timeout'),
            (ConnectionRefusedError(),'search_connection_refused'),
            (ConnectionResetError(),'search_connection_reset'),
            (http.client.RemoteDisconnected(),'search_connection_closed'),
            (http.client.IncompleteRead(b'x'),'search_incomplete_response')):
            with self.subTest(code=code),patch('core.research.network.paced'),patch('core.research.network._open_pinned',side_effect=error):
                with self.assertRaises(ResearchError) as caught:bounded_get(BASE+'esearch.fcgi',{})
                self.assertEqual(caught.exception.code,code)

    def test_pinned_transport_retains_certificate_verification_cause(self):
        connection=Mock()
        connection.request.side_effect=ssl.SSLCertVerificationError('certificate failure')
        with patch('core.research.network.paced'),patch('core.fulltext.network.public_addresses',return_value=['8.8.8.8']),patch('core.fulltext.network._PinnedHTTPS',return_value=connection):
            with self.assertRaises(ResearchError) as caught:bounded_get(BASE+'esearch.fcgi',{})
        self.assertEqual(caught.exception.code,'search_tls_verification_failed')
        connection.close.assert_called()

    def test_upstream_429_and_503_retry_three_times_then_report_status(self):
        for status,code in ((429,'search_upstream_rate_limited'),(503,'search_upstream_unavailable')):
            with self.subTest(status=status):
                connection=Mock(sock=None);response=Mock(status=status)
                with patch('core.research.network.paced'),patch('core.research.network._open_pinned',return_value=(connection,response)) as opened,patch('core.research.search.time.sleep'):
                    with self.assertRaises(ResearchError) as caught:request(requests.Session(),BASE+'esearch.fcgi',{})
                self.assertEqual(opened.call_count,3)
                self.assertEqual(caught.exception.code,code)
                self.assertIn(str(status),str(caught.exception))

    def test_malformed_json_xml_and_headers_have_specific_errors(self):
        with self.assertRaises(ResearchError) as caught:read_json(Mock(json=Mock(side_effect=ValueError('bad'))))
        self.assertEqual(caught.exception.code,'search_invalid_json')
        with self.assertRaises(ResearchError) as caught:read_json(Mock(json=lambda:{}),'esearchresult')
        self.assertEqual(caught.exception.code,'search_invalid_response')
        with self.assertRaises(ResearchError) as caught:parse_pubmed('<broken>')
        self.assertEqual(caught.exception.code,'search_invalid_xml')
        response=Mock(status=200)
        response.getheader.side_effect=lambda name,default=None:'invalid' if name=='Content-Length' else default
        with patch('core.research.network.paced'),patch('core.research.network._open_pinned',return_value=(Mock(),response)):
            with self.assertRaises(ResearchError) as caught:bounded_get(BASE+'esearch.fcgi',{})
        self.assertEqual(caught.exception.code,'search_invalid_response')
