import bootstrap
import asyncio
import json
import unittest
from unittest.mock import patch
import httpx
from mobile.provider import DEFAULT_MAX_TOKENS, ModelOutputError, generate

class ProviderTests(unittest.TestCase):
    def test_full_image_request_and_usage(self):
        captured=[]
        async def handler(request):
            captured.append(request)
            plan={'script':'result=None','questions':[],'assumptions':[],'dimensions':[],'summary':'test',
                  'measurement':{'parameters':[{'name':'孔径','value':'8 mm','source':'user'}],'issues':[]}}
            return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(plan)}}],'usage':{'total_tokens':100}})
        real=httpx.AsyncClient
        def client(**kwargs):return real(transport=httpx.MockTransport(handler),**kwargs)
        with patch('mobile.provider.httpx.AsyncClient',client):
            plan,usage=asyncio.run(generate({'url':'https://provider.test/v1','key':'secret','model':'custom'},'孔径改8',['data:image/png;base64,test'],'original-script'))
        body=json.loads(captured[0].content)
        self.assertEqual(str(captured[0].url),'https://provider.test/v1/chat/completions')
        self.assertEqual(body['messages'][-1]['content'][1]['type'],'image_url')
        self.assertIn('original-script',body['messages'][1]['content'])
        self.assertEqual(body['max_tokens'],DEFAULT_MAX_TOKENS)
        self.assertNotIn('reasoning_effort',body)
        self.assertEqual(usage,{'total_tokens':100,'finish_reason':'stop'})

    def test_complete_table_requires_nonblank_script(self):
        plan={'script':' \n','measurement':{'parameters':[{'name':'板厚','value':'5 mm','source':'user'}]}}
        response=httpx.Response(200,json={'choices':[{'message':{'content':json.dumps(plan)}}]})
        real=httpx.AsyncClient
        with patch('mobile.provider.httpx.AsyncClient',lambda **kwargs:real(transport=httpx.MockTransport(lambda r:response),**kwargs)):
            with self.assertRaisesRegex(ModelOutputError,'脚本为空') as caught:
                asyncio.run(generate({'url':'https://provider.test/v1','key':'secret','model':'custom'},'已有尺寸'))
        self.assertEqual(caught.exception.usage,{'finish_reason':None})

    def test_provider_error_hides_response_body(self):
        real=httpx.AsyncClient
        def client(**kwargs):return real(transport=httpx.MockTransport(lambda r:httpx.Response(401,text='secret')),**kwargs)
        with patch('mobile.provider.httpx.AsyncClient',client):
            with self.assertRaisesRegex(ValueError,'HTTP 401') as caught:
                asyncio.run(generate({'url':'https://provider.test/v1','key':'secret','model':'custom'},'test'))
        self.assertNotIn('secret',str(caught.exception))

if __name__=='__main__':unittest.main(verbosity=2)
