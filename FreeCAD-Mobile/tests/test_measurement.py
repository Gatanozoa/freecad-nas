import bootstrap
import asyncio
import copy
import json
import unittest
from unittest.mock import patch,AsyncMock
import httpx
import test_mobile
from mobile import worker
from mobile.measurement import CARD_REBUILD_HEADER, DEFAULT_QUESTION, MODIFICATION_SEPARATOR, review, approval_digest, approved
from mobile.script_contract import prepare_script

class MeasurementTests(unittest.TestCase):
    setUp=test_mobile.MobileTests.setUp
    tearDown=test_mobile.MobileTests.tearDown
    login=test_mobile.MobileTests.login
    job=test_mobile.MobileTests.job
    provider=test_mobile.MobileTests.provider
    measurement_plan=test_mobile.MobileTests.measurement_plan

    def run_plan(self,plan,parent=None):
        job=self.job(provider=self.provider(),demo=False,parent=parent)
        with patch('mobile.worker.generate',AsyncMock(return_value=(copy.deepcopy(plan),{'total_tokens':10}))),patch('mobile.worker.cad_call',AsyncMock()) as cad:
            asyncio.run(worker.process(self.store,job['id']))
            cad.assert_not_awaited()
        return self.store.job(job['id'])

    def test_discussion_informs_the_proposal_and_card_confirmation_starts_cad(self):
        advice='平放可以用带孔底板，侧装需要折角。零件打算固定在哪个面？'
        proposal={**self.measurement_plan(worker.DEMO),'response_type':'dimensions'}
        replies=iter([{'response_type':'discussion','reply':advice}, proposal])
        requests=[]

        def respond(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200,json={'choices':[{
                'finish_reason':'stop','message':{'content':json.dumps(next(replies))}
            }]})

        real_client=httpx.AsyncClient
        def client(**kwargs):
            return real_client(transport=httpx.MockTransport(respond),**kwargs)

        provider=self.provider()
        first=self.job(prompt='我想做一个小支架，有什么结构可以选？',provider=provider,demo=False)
        with patch('mobile.provider.httpx.AsyncClient',client), \
             patch('mobile.worker.execute',AsyncMock(return_value={'ok':True})) as execute, \
             patch('mobile.worker.archive',AsyncMock()):
            asyncio.run(worker.process(self.store,first['id']))
            response=self.client.get('/api/jobs/'+first['id']).json()
            self.assertEqual(response['status'],'discussion')
            self.assertEqual(response['plan'],{'response_type':'discussion','reply':advice})
            self.assertEqual(response['script'],'')
            execute.assert_not_awaited()
            self.assertEqual(self.client.post('/api/jobs/'+first['id']+'/confirm-dimensions',json={}).status_code,400)

            second=self.job(prompt='在桌面平放就行，按 60 × 30 × 5 mm 的带孔板做。',provider=provider,
                            demo=False,parent=first['id'])
            asyncio.run(worker.process(self.store,second['id']))
            self.assertIn(advice,requests[1]['messages'][-1]['content'])
            ready=self.store.job(second['id'])
            self.assertEqual(ready['status'],'needs_confirmation')
            self.assertTrue(ready['plan']['measurement']['parameters'])
            execute.assert_not_awaited()

            self.assertEqual(self.client.post('/api/jobs/'+second['id']+'/confirm-dimensions',json={}).status_code,200)
            asyncio.run(worker.process(self.store,second['id']))
            execute.assert_awaited_once()
            self.assertEqual(len(requests),2)

    def test_discussion_preserves_existing_model_and_script_context(self):
        base=self.job()
        self.store.update(base['id'],status='review',stage='review',archived=1,script=worker.DEMO)
        discussion=self.run_plan({'response_type':'discussion','reply':'这个孔是给 M6 螺栓穿过的。'},parent=base['id'])
        project=self.client.get('/api/jobs?view=projects').json()
        self.assertEqual([j['id'] for j in project],[base['id']])
        revision=self.job(prompt='还是用原来的模型，把孔改为 8 mm。',provider=discussion['provider'],
                          demo=False,parent=discussion['id'])
        model=AsyncMock(return_value=(self.measurement_plan(worker.DEMO),{}))
        with patch('mobile.worker.generate',model), patch('mobile.worker.execute',AsyncMock()) as execute:
            asyncio.run(worker.process(self.store,revision['id']))
            execute.assert_not_awaited()
        self.assertEqual(model.call_args.args[3],worker.DEMO)
        self.assertIn('M6 螺栓',model.call_args.args[1])
        self.assertEqual(self.store.job(revision['id'])['status'],'needs_confirmation')

    def test_rebuild_from_card_requires_matching_generated_values(self):
        for generated in ('6.20毫米','7 mm'):
            plan=self.measurement_plan(worker.DEMO)
            entry=plan['measurement']['parameters'][0]
            entry.update(name='孔径', value='6 mm', reference_value='6 mm')
            row=self.run_plan(plan)
            url='/api/jobs/'+row['id']+'/confirm-dimensions'
            payload={'values':{'孔径':'6.2 mm'},'revision':row['updated']}
            self.assertEqual(self.client.post(url,json={**payload,'revision':0}).status_code,400)
            response=self.client.post(url,json=payload)
            self.assertEqual(response.status_code,202,response.text)
            child=response.json()
            self.assertEqual(child['stage'],'dimensions_confirmed')
            self.assertEqual(child['parent'],row['id'])
            self.assertEqual(child['id'],self.client.post(url,json=payload).json()['id'])
            self.assertEqual(self.client.post(url,json={'values':{'孔径':'7 mm'}}).status_code,400)
            entry['value']=generated
            with patch('mobile.worker.generate',AsyncMock(return_value=(plan,{}))),patch('mobile.worker.execute',AsyncMock(return_value={})) as execute,patch('mobile.worker.archive',AsyncMock()):
                asyncio.run(worker.process(self.store,child['id']))
            if generated=='6.20毫米':
                execute.assert_awaited_once()
            else:
                execute.assert_not_awaited()
                self.assertEqual(self.store.job(child['id'])['status'],'needs_confirmation')

    def test_geometry_card_rebuilds_from_reviewed_structure_and_slider_values(self):
        plan = {
            'response_type': 'dimensions',
            'summary': '带中心通孔的阶梯轴',
            'measurement': {'parameters': [
                {'name': '基段长', 'value': '12 mm', 'source': 'user'},
                {'name': '轴端长', 'value': '2 cm', 'source': 'estimate'},
                {'name': '孔径', 'value': 'Ø4 mm', 'source': 'drawing'},
            ]},
            'geometry': {
                'add': [
                    {'shape': 'cylinder', 'size': [16, '基段长']},
                    {'shape': 'cylinder', 'size': [10, '轴端长'], 'at': [0, 0, '基段长']},
                ],
                'cut': [{'shape': 'cylinder', 'size': ['孔径', ['+', '基段长', '轴端长']]}],
            },
        }
        row = self.run_plan(plan)
        self.assertEqual(row['status'], 'needs_confirmation')
        self.assertIn('Part.makeCylinder(2.0, 32.0)', row['script'])
        url = f"/api/jobs/{row['id']}/confirm-dimensions"
        values = {'基段长': '14 mm', '轴端长': '2 cm', '孔径': 'Ø4 mm'}
        payload = {'values': values, 'revision': row['updated']}
        self.assertEqual(self.client.post(url, json={**payload, 'revision': 0}).status_code, 400)
        invalid = self.client.post(url, json={**payload, 'values': {**values, '基段长': '0 mm'}})
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(self.store.job(row['id'])['status'], 'needs_confirmation')

        response = self.client.post(url, json=payload)
        self.assertEqual(response.status_code, 202, response.text)
        child = response.json()
        self.assertEqual(child['id'], self.client.post(url, json=payload).json()['id'])
        self.assertEqual(child['stage'], 'dimensions_confirmed')
        self.assertEqual(child['plan']['geometry'], plan['geometry'])
        self.assertEqual([p['source'] for p in child['plan']['measurement']['parameters']],
                         ['user', 'estimate', 'drawing'])
        self.assertIn('Part.makeCylinder(2.0, 34.0)', child['script'])
        self.assertIn('translate(App.Vector(0.0, 0.0, 14.0))', child['script'])
        self.assertTrue(approved(child['plan'], child['script']))
        geometry_changed = copy.deepcopy(child['plan'])
        geometry_changed['geometry']['cut'].clear()
        self.assertFalse(approved(geometry_changed, child['script']))

        with patch('mobile.worker.generate', AsyncMock()) as model, \
             patch('mobile.worker.execute', AsyncMock(return_value={'ok': True})) as execute, \
             patch('mobile.worker.archive', AsyncMock()):
            asyncio.run(worker.process(self.store, child['id']))
        model.assert_not_awaited()
        execute.assert_awaited_once()
        self.assertEqual(execute.call_args.args[2], prepare_script(child['script']))

    def test_geometry_with_only_a_reference_value_stays_in_needs_input(self):
        plan = {
            'measurement': {'parameters': [
                {'name': '孔径', 'value': '', 'reference_value': '6 mm', 'source': 'unknown'},
            ]},
            'geometry': {
                'add': [{'shape': 'box', 'size': [60, 30, 5]}],
                'cut': [{'shape': 'cylinder', 'size': ['孔径', 5]}],
            },
        }
        row = self.run_plan(plan)
        self.assertEqual(row['status'], 'needs_input')
        self.assertEqual(row['script'], '')
        self.assertEqual(row['plan']['geometry'], plan['geometry'])
        self.assertEqual(row['plan']['measurement_review']['missing'][0]['name'], '孔径')
        self.assertEqual(self.client.post(f"/api/jobs/{row['id']}/confirm-dimensions", json={}).status_code, 400)

    def test_rebuild_normalizes_legacy_prefix_and_recovers_pre_upgrade_requests(self):
        for previously_submitted in (False, True):
            with self.subTest(previously_submitted=previously_submitted):
                plan=self.measurement_plan(worker.DEMO)
                plan['measurement']['parameters'][0].update(name='孔径',value='6 mm',reference_value='6 mm')
                parent=self.run_plan(plan)
                history='矩形板，中心贯通孔\n本次补充或修改：\n保留正文中的原需求：和测量记录。'
                old_prompt='原需求 ： \t原需求: 原需求：'+history
                self.store.update(parent['id'],prompt=old_prompt)
                parent=self.store.job(parent['id'])
                values={'孔径':'6.2 mm'}
                reply='\n本次补充或修改：\n按卡片确认的尺寸重建：\n孔径：6.2 mm（用户调整值）'
                if previously_submitted:
                    legacy_id=self.store.submit(old_prompt+reply,parent['provider'],[],parent['id'],
                                                request_id='dimensions-'+parent['id'],confirmed_values=values)
                path='/api/jobs/'+parent['id']+'/confirm-dimensions'
                payload={'values':values,'revision':parent['updated']}
                response=self.client.post(path,json=payload)
                self.assertEqual(response.status_code,202,response.text)
                child=response.json()
                if previously_submitted:
                    self.assertEqual(child['id'],legacy_id)
                    self.assertEqual(child['prompt'],old_prompt+reply)
                else:
                    self.assertEqual(child['prompt'],'原需求：'+history+reply)
                self.assertEqual(self.client.post(path,json=payload).json()['id'],child['id'])
                self.assertEqual(self.store.job(parent['id'])['prompt'],old_prompt)
                versions=self.client.get('/api/jobs',params={'project':parent['project']}).json()
                self.assertEqual([job['id'] for job in versions],[parent['id'],child['id']])

    def test_reference_only_does_not_resolve_unknown_dimension(self):
        row={'name':'孔径','value':'','source':'unknown','reference_value':'6 mm'}
        plan={'measurement':{'parameters':[row]}}
        result=review(plan,model_response=True)
        self.assertFalse(result['ready'])
        self.assertEqual(result['missing'][0]['reference_value'],'6 mm')
        del row['reference_value']
        with self.assertRaisesRegex(ValueError,'孔径'):
            review(plan,model_response=True)
        self.assertFalse(review(plan)['ready'])

    def test_rebuild_deduplicates_repeated_card_values_only(self):
        plan=self.measurement_plan('')
        plan['measurement']['parameters']=[
            {'name':'螺距','value':'1.5 mm','source':'user'},
            {'name':'牙宽','value':'','source':'unknown','reference_value':'0.8 mm'},
        ]
        parent=self.run_plan(plan)
        self.assertEqual(parent['status'],'needs_input')
        old_prompt=MODIFICATION_SEPARATOR.join([
            '建一个有螺纹的零件',
            CARD_REBUILD_HEADER+'\n螺距：2 mm（用户调整值）',
            '保留入口倒角，检查为什么内侧没有螺纹。',
            CARD_REBUILD_HEADER+'\n螺距：1.50毫米（用户调整值）',
            CARD_REBUILD_HEADER+'\n螺距：1.5 mm（沿用估算值）',
        ])
        self.store.update(parent['id'],prompt=old_prompt)
        path='/api/jobs/'+parent['id']+'/confirm-dimensions'
        payload={'values':{'螺距':'1.5 mm','牙宽':'0.8 mm'},'revision':self.store.job(parent['id'])['updated']}
        response=self.client.post(path,json=payload)
        self.assertEqual(response.status_code,202,response.text)
        child=response.json()
        self.assertEqual(child['prompt'].count(CARD_REBUILD_HEADER),1)
        self.assertIn('此前卡片确认的尺寸：\n螺距：2 mm',child['prompt'])
        self.assertIn('保留入口倒角',child['prompt'])
        self.assertIn('牙宽：0.8 mm',child['prompt'])
        self.assertNotIn('1.50毫米',child['prompt'])
        self.assertEqual(self.client.post(path,json=payload).json()['id'],child['id'])
        self.assertEqual(self.store.job(parent['id'])['prompt'],old_prompt)

    def test_long_request_compacts_only_the_model_context(self):
        plan=self.measurement_plan(worker.DEMO)
        parent=self.run_plan(plan)
        original='原需求：制作带孔矩形板'
        early='早期讨论原文'+'甲'*4100
        self.store.update(parent['id'],prompt=MODIFICATION_SEPARATOR.join([original,early]))
        current=MODIFICATION_SEPARATOR.join([original,early,'倒角改为 1 mm','中心孔改为 6 mm'])
        child=self.job(prompt=current,provider=parent['provider'],demo=False,parent=parent['id'])
        gen=AsyncMock(return_value=(plan,None))
        with patch('mobile.worker.generate',gen):
            asyncio.run(worker.process(self.store,child['id']))
        prompt=gen.call_args.args[1]
        self.assertTrue(prompt.startswith('早期修改已省略。\n'+original))
        self.assertIn('60 × 30 × 5 mm',prompt)
        self.assertIn('倒角改为 1 mm',prompt)
        self.assertIn('中心孔改为 6 mm',prompt)
        self.assertNotIn('早期讨论原文',prompt)
        self.assertEqual(self.store.job(child['id'])['prompt'],current)

    def test_missing_measurements_never_submit_despite_script(self):
        plan=self.measurement_plan(worker.DEMO)
        plan['questions']=[DEFAULT_QUESTION]
        plan['measurement']['parameters'].append({'name':'板厚','value':'','reference_value':'5 mm','source':'unknown','required':True,'question':'板厚是多少？','measurement_hint':'用卡尺夹住上下平面'})
        row=self.run_plan(plan)
        self.assertEqual(row['status'],'needs_input');self.assertEqual(row['script'],'')
        self.assertEqual(row['plan']['questions'],['板厚是多少？'])
        self.assertIn('卡尺',row['plan']['measurement']['parameters'][1]['measurement_hint'])
        self.assertEqual(self.client.post('/api/jobs/'+row['id']+'/confirm-dimensions',json={}).status_code,400)

    def test_missing_assessment_and_conflicting_dimensions_block(self):
        invalid=self.run_plan({'script':worker.DEMO,'questions':[]})
        self.assertEqual(invalid['status'],'failed')
        self.assertIn('尺寸参数表',invalid['error'])
        self.assertEqual(len(invalid['usage']),2)
        conflict=self.measurement_plan(worker.DEMO)
        conflict['measurement']['issues']=[{'kind':'conflict','message':'图纸板厚5mm与文字8mm冲突，请确认'}]
        self.assertEqual(self.run_plan(conflict)['status'],'needs_input')

    def test_truncated_and_empty_model_output_are_retried_with_usage(self):
        complete=self.measurement_plan(worker.DEMO)
        empty={'summary':'整体最大高度为 16 mm，','script':'','dimensions':[],'assumptions':[],
               'measurement':{'parameters':[],'issues':[]},'questions':[]}
        for first,second,expected,error in [
            (('stop',empty),('stop',empty),'failed','尺寸参数表'),
            (('length',complete),('stop',complete),'needs_confirmation','输出被截断'),
        ]:
            with self.subTest(expected=expected):
                replies=iter([first,second])
                requests=[]

                def respond(request):
                    requests.append(json.loads(request.content))
                    reason,plan=next(replies)
                    return httpx.Response(200,json={
                        'choices':[{'finish_reason':reason,'message':{'content':json.dumps(plan)}}],
                        'usage':{'prompt_tokens':5430,'completion_tokens':33397,
                                 'completion_tokens_details':{'reasoning_tokens':31059}},
                    })

                real_client=httpx.AsyncClient
                job=self.job(prompt='按已确认尺寸建模，整体最大高度 16 mm。',provider=self.provider(),demo=False)
                with patch('mobile.provider.httpx.AsyncClient',lambda **kw:real_client(transport=httpx.MockTransport(respond),**kw)), \
                     patch('mobile.worker.execute',AsyncMock()) as execute:
                    asyncio.run(worker.process(self.store,job['id']))
                    execute.assert_not_awaited()
                saved=self.store.job(job['id'])
                self.assertEqual(len(requests),2)
                self.assertIn(error,requests[1]['messages'][-1]['content'])
                self.assertEqual(saved['status'],expected)
                self.assertEqual([u['finish_reason'] for u in saved['usage']],[first[0],second[0]])
                self.assertEqual(saved['usage'][0]['completion_tokens_details']['reasoning_tokens'],31059)
                if expected=='failed':
                    self.assertIn(error,saved['error'])
                else:
                    self.assertTrue(saved['script'].strip())
                    self.assertTrue(saved['plan']['measurement']['parameters'])

    def test_estimates_require_explicit_confirmation_and_resume_without_llm(self):
        plan=self.measurement_plan(worker.DEMO);plan['measurement']['parameters'][0]['source']='estimate'
        row=self.run_plan(plan);self.assertEqual(row['status'],'needs_confirmation')
        self.assertEqual(row['plan']['measurement']['parameters'][0]['source'],'estimate')
        path='/api/jobs/'+row['id']+'/confirm-dimensions'
        self.assertEqual(self.client.post(path,json={'measurement_approval':'fake'}).status_code,200)
        self.assertEqual(self.client.post(path,json={}).status_code,200)
        self.assertEqual(self.store.job(row['id'])['stage'],'dimensions_confirmed')
        with patch('mobile.worker.generate',AsyncMock()) as gen,patch('mobile.worker.execute',AsyncMock(return_value={'ok':True})) as execute,patch('mobile.worker.archive',AsyncMock()):
            asyncio.run(worker.process(self.store,row['id']))
            gen.assert_not_awaited();execute.assert_awaited_once()

    def test_wrist_rest_advisories_after_model_correction_allow_one_confirmation(self):
        plan = self.measurement_plan(worker.DEMO)
        plan['measurement']['parameters'] = [
            {'name': name, 'value': value, 'reference_value': value or '省略装饰', 'source': source, 'required': required}
            for name, value, source, required in [
                ('手托总长', '320 mm', 'estimate', True),
                ('手托深度', '80 mm', 'estimate', True),
                ('靠键盘侧顶面高', '18 mm', 'user', True),
                ('靠人体侧顶面高', '14 mm', 'user', True),
                ('防滑垫槽偏移', '25 / 20 mm', 'estimate', False),
                ('可选装饰', '', 'unknown', False),
            ]
        ]
        advice = ['装配前建议用实物键盘复核外形尺寸', '顶面采用直线平面斜面', '防滑垫槽位置 25/20 mm 为建模假设']
        plan['measurement']['issues'] = [{'kind': 'advisory', 'message': note} for note in advice]
        plan['assumptions'] = [advice[0]]
        plan['questions'] = [advice[1]]
        for field in ('questions', 'issues'):
            with self.subTest(field=field):
                invalid = copy.deepcopy(plan)
                invalid['script'] = ''
                invalid['assumptions'] = []
                invalid['questions'] = advice if field == 'questions' else []
                invalid['measurement']['issues'] = advice if field == 'issues' else []
                responses = iter([invalid, plan])
                requests = []

                def respond(request):
                    requests.append(json.loads(request.content))
                    return httpx.Response(200, json={
                        'choices': [{'message': {'content': json.dumps(next(responses))}}],
                        'usage': {'total_tokens': 10},
                    })

                real_client = httpx.AsyncClient

                def client(**kwargs):
                    return real_client(transport=httpx.MockTransport(respond), **kwargs)

                job = self.job(prompt='我接受估算，手托长320 mm，深80 mm，斜面两侧高18 mm和14 mm，其余细节沿用建议值。',
                               provider=self.provider(), demo=False)
                with patch('mobile.provider.httpx.AsyncClient', client), patch('mobile.worker.execute', AsyncMock()) as execute:
                    asyncio.run(worker.process(self.store, job['id']))
                    execute.assert_not_awaited()
                saved = self.store.job(job['id'])
                self.assertEqual(len(requests), 2)
                self.assertIn('校验未通过', requests[1]['messages'][-1]['content'])
                self.assertEqual(saved['status'], 'needs_confirmation')
                self.assertEqual(saved['plan']['measurement']['issues'], [])
                self.assertEqual(saved['plan']['questions'], [])
                self.assertEqual(saved['plan']['assumptions'], advice)
                self.assertEqual(saved['plan']['measurement']['parameters'][0]['source'], 'estimate')
                self.assertEqual(self.client.post(f"/api/jobs/{job['id']}/confirm-dimensions", json={}).status_code, 200)
                with patch('mobile.worker.generate', AsyncMock()) as generate, \
                     patch('mobile.worker.execute', AsyncMock(return_value={'ok': True})) as execute, \
                     patch('mobile.worker.archive', AsyncMock()):
                    asyncio.run(worker.process(self.store, job['id']))
                    generate.assert_not_awaited()
                    execute.assert_awaited_once()

    def test_advice_does_not_override_a_structured_blocker(self):
        for kind, reason in [('conflict', '图纸标注 5 mm，与文字要求 8 mm 冲突'),
                             ('ambiguity', '安装槽的深度方向无法确定'),
                             ('unsupported', '所需输入的有机曲面超出服务能力')]:
            with self.subTest(kind=kind):
                plan = self.measurement_plan(worker.DEMO)
                plan['measurement']['issues'] = [
                    {'kind': 'advisory', 'message': '建议实物复核尺寸'},
                    {'kind': kind, 'message': reason},
                ]
                row = self.run_plan(plan)
                self.assertEqual(row['status'], 'needs_input')
                self.assertEqual(row['plan']['measurement']['issues'], [reason])
                self.assertEqual(row['plan']['assumptions'], ['建议实物复核尺寸'])
                self.assertEqual(row['plan']['questions'], [reason])
                self.assertEqual(self.client.post(f"/api/jobs/{row['id']}/confirm-dimensions", json={}).status_code, 400)

    def test_confirmation_survives_store_reopen(self):
        from mobile.store import Store
        row=self.run_plan(self.measurement_plan(worker.DEMO))
        self.client.post('/api/jobs/'+row['id']+'/confirm-dimensions',json={})
        reopened=Store(self.temp.name)
        with patch('mobile.worker.generate',AsyncMock()) as gen,patch('mobile.worker.execute',AsyncMock(return_value={'ok':True})) as execute,patch('mobile.worker.archive',AsyncMock()):
            asyncio.run(worker.process(reopened,row['id']))
            gen.assert_not_awaited();execute.assert_awaited_once()

    def test_repair_cannot_change_confirmed_dimensions_silently(self):
        row=self.run_plan(self.measurement_plan(worker.DEMO))
        self.client.post('/api/jobs/'+row['id']+'/confirm-dimensions',json={})
        changed=self.measurement_plan(worker.DEMO)
        changed['measurement']['parameters'][0]['value']='80 × 30 × 5 mm'
        with patch('mobile.worker.execute',AsyncMock(side_effect=ValueError('invalid solid'))) as execute,patch('mobile.worker.generate',AsyncMock(return_value=(changed,None))):
            asyncio.run(worker.process(self.store,row['id']))
            execute.assert_awaited_once()
        self.assertEqual(self.store.job(row['id'])['status'],'needs_confirmation')
        self.assertEqual(self.store.job(row['id'])['plan']['measurement']['parameters'][0]['value'],'80 × 30 × 5 mm')

    def test_model_cannot_self_approve(self):
        plan=self.measurement_plan(worker.DEMO);plan['measurement_approval']=approval_digest(plan,plan['script'])
        self.assertEqual(self.run_plan(plan)['status'],'needs_confirmation')

    def test_stale_card_and_cancel(self):
        first=self.run_plan(self.measurement_plan(worker.DEMO))
        second=self.run_plan(self.measurement_plan(worker.DEMO),parent=first['id'])
        self.assertEqual(self.client.post('/api/jobs/'+first['id']+'/confirm-dimensions',json={}).status_code,400)
        self.assertEqual(self.client.post('/api/jobs/'+second['id']+'/cancel',json={}).json()['status'],'cancelled')

    def test_history_contains_previous_questions_and_measurements(self):
        plan=self.measurement_plan('');plan['questions']=['请测量孔径'];plan['measurement']['parameters'].append({'name':'孔径','value':'','reference_value':'6 mm','source':'unknown'})
        parent=self.run_plan(plan)
        child=self.job(provider=self.provider(),demo=False,parent=parent['id'])
        gen=AsyncMock(return_value=(plan,None))
        with patch('mobile.worker.generate',gen):asyncio.run(worker.process(self.store,child['id']))
        context=gen.call_args.args[1]
        self.assertIn('请测量孔径',context);self.assertIn('60 × 30 × 5 mm',context)

    def test_edited_approved_script_cannot_reuse_approval(self):
        row=self.run_plan(self.measurement_plan(worker.DEMO))
        self.client.post('/api/jobs/'+row['id']+'/confirm-dimensions',json={})
        self.store.update(row['id'],script='result=None')
        with patch('mobile.worker.generate',AsyncMock(return_value=(self.measurement_plan(worker.DEMO),None))),patch('mobile.worker.execute',AsyncMock()) as execute:
            asyncio.run(worker.process(self.store,row['id']));execute.assert_not_awaited()
        self.assertEqual(self.store.job(row['id'])['status'],'needs_confirmation')

if __name__=='__main__':unittest.main()
