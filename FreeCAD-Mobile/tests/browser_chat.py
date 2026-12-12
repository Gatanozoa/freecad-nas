"""Isolated chat UX checks with real HTTP, local saved STL, and no NAS/model requests."""
import bootstrap
import io
import json
import os
import re
import socket
import tempfile
import threading
import time
from pathlib import Path
from cryptography.fernet import Fernet
from PIL import Image
import uvicorn
from playwright.sync_api import sync_playwright, expect
from starlette.testclient import TestClient
from mobile.store import Store
from mobile.api import create_app
from mobile.worker import DEMO
from mobile.measurement import review

qa=bootstrap.ROOT/'.qa'; screens=qa/'screens';screens.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=qa) as directory:
    os.environ['MASTER_KEY']=Fernet.generate_key().decode()
    sock=socket.socket();sock.bind(('127.0.0.1',0));origin='http://127.0.0.1:'+str(sock.getsockname()[1]);os.environ['PUBLIC_URL']=origin
    store=Store(directory);app=create_app(store)
    client=TestClient(app);client.post('/api/login',json={'username':'admin','password':'admin'})
    provider=client.post('/api/providers',json={'name':'零件建模','url':'https://example.invalid/v1','model':'test-model','key':'local-test-only','vision':True}).json()['id']
    # Deterministic closed box mesh for browser rendering/download checks.
    import struct
    fixture=Path(directory)/'fixture.stl'
    vertices=[(0,0,0),(60,0,0),(60,30,0),(0,30,0),(0,0,5),(60,0,5),(60,30,5),(0,30,5)]
    faces=[(0,2,1),(0,3,2),(4,5,6),(4,6,7),(0,1,5),(0,5,4),(3,7,6),(3,6,2),(0,4,7),(0,7,3),(1,2,6),(1,6,5)]
    payload=b'Browser fixture'.ljust(80,b'\0')+struct.pack('<I',len(faces))
    for a,b,c in faces:payload+=struct.pack('<12fH',0,0,0,*vertices[a],*vertices[b],*vertices[c],0)
    fixture.write_bytes(payload)
    model_files={'model.stl':fixture.read_bytes(),'model.step':b'STEP fixture','model.3mf':b'3MF fixture','source.sculta':DEMO.encode()}
    def finish(job):
        target=store.root/'files'/job
        target.mkdir(parents=True,exist_ok=True)
        for name,data in model_files.items():
            (target/name).write_bytes(data)
        store.update(job,status='review',stage='review',archived=1,report=json.dumps({'dimensions':[60,30,5]}),plan=json.dumps({'summary':'带中心贯穿孔的矩形板','assumptions':['单位为毫米']}))
    server=uvicorn.Server(uvicorn.Config(app,log_level='critical',access_log=False))
    thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
    while not server.started:time.sleep(.05)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel=os.environ.get('BROWSER_CHANNEL') or None,headless=True,args=['--enable-unsafe-swiftshader'])
            context=browser.new_context(viewport={'width':390,'height':844},has_touch=True,accept_downloads=True,color_scheme='dark')
            page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(origin);page.locator('[name=password]').fill('admin');page.locator('#login-form button').click()
            expect(page.locator('#main h1')).to_have_text('新建对话');expect(page.locator('#provider')).to_have_value(provider)
            expect(page.locator('nav a[aria-current=page]')).to_have_text('会话')
            assert page.locator('.workbench-header').evaluate('el=>getComputedStyle(el).backgroundColor')=='rgb(28, 30, 34)'
            expect(page.locator('#create-add-provider')).to_have_count(0)
            assert page.locator('html').evaluate("el=>getComputedStyle(el).backgroundColor")=='rgb(17, 18, 20)'
            page.emulate_media(color_scheme='light')
            expect(page.locator('html')).to_have_css('background-color','rgb(242, 242, 247)')
            expect(page.locator('.workbench-header')).to_have_css('background-color','rgb(255, 255, 255)')
            page.emulate_media(color_scheme='dark')
            tab_bar=page.locator('nav').bounding_box()
            assert tab_bar['x'] >= 16 and tab_bar['y']+tab_bar['height'] <= 844-8
            for link in page.locator('nav a').all():
                expect(link.locator('.tab-icon')).to_be_visible()
                assert link.bounding_box()['height'] >= 44
            boxes=[page.locator(s).bounding_box() for s in ('#attach','#provider','#generate')]
            assert all(abs(b['height']-44)<1 for b in boxes),boxes
            assert max(b['y'] for b in boxes)-min(b['y'] for b in boxes)<1,boxes
            page.screenshot(path=str(screens/'11-chat-home-mobile.png'),full_page=True)
            def write_prompt(text):
                page.locator('#edit-prompt').click()
                page.locator('#keyboard-prompt').fill(text)
                page.locator('#close-keyboard').click()
                expect(page.locator('#keyboard-editor')).not_to_be_visible()

            # Emulate a keyboard reducing ONLY the visual viewport.
            page.locator('#edit-prompt').click()
            editor=page.locator('#keyboard-editor')
            expect(editor).to_be_visible()
            expect(page.locator('#keyboard-prompt')).to_be_focused()
            expect(page.locator('#create-form')).not_to_be_visible()
            expect(page.locator('nav')).not_to_be_visible()
            page.evaluate("""() => {
                window.keyboardHeight=420;window.keyboardTop=0;
                Object.defineProperty(visualViewport,'height',{configurable:true,get:()=>window.keyboardHeight});
                Object.defineProperty(visualViewport,'offsetTop',{configurable:true,get:()=>window.keyboardTop});
                visualViewport.dispatchEvent(new Event('resize'));
            }""")
            expect(editor).not_to_have_class(re.compile('keyboard-unmeasured'))
            sample='将直径改为 100 毫米，厚度保持 5 毫米。\n'*15
            page.locator('#keyboard-prompt').fill(sample)
            entry=page.locator('.keyboard-entry')
            box=entry.bounding_box()
            assert abs(box['y']+box['height']-420)<2,box
            page.screenshot(path=str(screens/'17-keyboard-visual-viewport.png'))
            page.evaluate("window.keyboardTop=35;visualViewport.dispatchEvent(new Event('scroll'))")
            page.wait_for_function("Math.abs(document.querySelector('.keyboard-entry').getBoundingClientRect().bottom-455)<2")
            page.evaluate("delete visualViewport.height;delete visualViewport.offsetTop;visualViewport.dispatchEvent(new Event('resize'))")
            expect(editor).not_to_be_visible()
            expect(page.locator('nav')).to_be_visible()
            expect(page.locator('#prompt')).to_have_value(sample)

            # Some WebViews overlay the keyboard without exposing any geometry.
            page.locator('#edit-prompt').tap()
            expect(editor).to_have_class(re.compile('keyboard-unmeasured'))
            expect(page.locator('#keyboard-prompt')).to_have_value(sample)
            box=entry.bounding_box()
            assert 390<box['y']+box['height']<490,box
            expect(page.locator('header')).to_be_visible()
            expect(page.locator('nav')).not_to_be_visible()
            page.screenshot(path=str(screens/'18-keyboard-no-resize-fallback.png'))
            page.locator('#close-keyboard').tap()
            expect(editor).not_to_be_visible()
            expect(page.locator('nav')).to_be_visible()
            expect(page.locator('#edit-prompt')).to_contain_text('将直径改为')

            original_prompt='创建 60×30×5 mm 矩形板，中心开直径 6 mm 的孔。'
            write_prompt(original_prompt)
            image=io.BytesIO();Image.new('RGB',(30,30),'white').save(image,'PNG')
            page.locator('#image-input').set_input_files({'name':'reference.png','mimeType':'image/png','buffer':image.getvalue()})
            expect(page.locator('#images img')).to_have_count(1)
            page.locator('[data-nav=settings]').click()
            expect(page.locator('#add-provider')).to_be_visible()
            page.locator('[data-nav=conversation]').click()
            expect(page.locator('#images img')).to_have_count(1)
            with page.expect_response(lambda r:r.url==origin+'/api/jobs' and r.request.method=='POST') as response:page.locator('#generate').click()
            first=response.value.json()
            assert first['prompt']==original_prompt
            job=first['id'];expect(page.locator('.user-message')).to_contain_text('矩形板')
            expect(page.locator('.user-message img')).to_have_count(1);expect(page.locator('#generate')).to_be_disabled()
            store.update(job,status='working',stage='cad_queued',position=2)
            expect(page.locator('.thinking')).to_contain_text('等待 Sculta 建模',timeout=15000)
            cancel=page.locator('.thinking [data-cancel]')
            expect(cancel).to_be_visible()
            assert cancel.evaluate('el=>getComputedStyle(el).color')=='rgb(255, 150, 147)'
            status_box=page.locator('.thinking strong').bounding_box()
            cancel_box=cancel.bounding_box()
            assert cancel_box['x']>=status_box['x']+status_box['width']
            assert abs(cancel_box['y']+cancel_box['height']/2-status_box['y']-status_box['height']/2)<2
            write_prompt('将厚度改为 8 mm')
            store.update(job,stage='building');expect(page.locator('.thinking')).to_contain_text('正在建模',timeout=15000)
            expect(page.locator('#prompt')).to_have_value('将厚度改为 8 mm')
            page.screenshot(path=str(screens/'12-chat-progress-mobile.png'),full_page=True)
            store.update(job,stage='archiving')
            finish(job);expect(page.locator('.model-thumbnail img')).to_be_visible(timeout=30000)
            expect(page.locator('nav')).to_be_visible()
            record=page.locator(f'[data-record="{job}"]')
            expect(record).not_to_have_attribute('open','')
            card=record.bounding_box()
            summary=record.locator('summary').bounding_box()
            assert abs(card['width']-summary['width'])<=2, (card,summary)
            page.mouse.click(card['x']+3,summary['y']+summary['height']/2)
            expect(record).to_have_attribute('open','')
            expect(record.locator('ol')).to_contain_text('进入 Sculta 队列')
            expect(record.locator('ol')).to_contain_text('建模与检查')
            expect(record.locator('ol')).to_contain_text('保存模型文件')
            expect(record.locator('time')).to_have_count(5)
            page.locator('[data-nav=settings]').click()
            expect(page.locator('#add-provider')).to_be_visible()
            page.locator('[data-nav=conversation]').click()
            expect(page.locator('.user-message')).to_contain_text('矩形板')
            expect(page.locator('#prompt')).to_have_value('将厚度改为 8 mm')
            expect(record).to_have_attribute('open','')
            record.locator('summary').click()
            expect(page.locator('#generate')).to_be_enabled();page.screenshot(path=str(screens/'13-chat-result-mobile.png'),full_page=True)
            page.locator('[data-preview]').click();expect(page.locator('#preview-viewer canvas')).to_be_visible(timeout=30000)
            page.locator('#preview-drawings').click();expect(page.locator('#preview-projections img')).to_have_count(3)
            expect(page.locator('#preview-drawings')).to_have_attribute('aria-selected','true')
            expect(page.locator('#preview-dialog[open]')).to_have_count(1)
            page.screenshot(path=str(screens/'16-dark-projections-mobile.png'),full_page=True)
            page.locator('#preview-model').click();page.screenshot(path=str(screens/'14-chat-preview-mobile.png'),full_page=True)
            dialog=page.locator('#preview-dialog')
            sheet=dialog.bounding_box()
            assert abs(sheet['y']+sheet['height']-(844-8))<2,sheet
            expect(dialog.locator('.viewer-label')).to_have_count(1)
            for view_name in ('俯视','立体'):
                view_button=dialog.get_by_role('button',name=view_name,exact=True)
                view_button.click()
                expect(view_button).to_have_attribute('aria-pressed','true')
            expect(dialog.locator('#confirm-model')).to_have_count(0)
            for name,data in model_files.items():
                button=dialog.locator(f'[data-download="{name}"]')
                expect(button).to_be_visible()
                with page.expect_download() as dl:
                    button.click()
                assert dl.value.suggested_filename==name
                assert Path(dl.value.path()).read_bytes()==data
            assert store.job(job)['status']=='review'

            # Browser Back dismisses the preview while keeping the current conversation and draft.
            conversation=page.url
            page.go_back()
            expect(dialog).not_to_be_visible()
            expect(page).to_have_url(conversation)
            expect(page.locator('#prompt')).to_have_value('将厚度改为 8 mm')
            page.go_forward()
            expect(dialog).to_be_visible()
            dialog.locator('[data-close-preview]').click()
            expect(dialog).not_to_be_visible()
            page.go_back()
            expect(page).to_have_url(origin+'/#settings')
            page.go_forward()
            expect(page).to_have_url(conversation)

            page.locator('[data-preview]').click()
            page.reload()
            expect(dialog).to_be_visible()
            dialog.locator('#continue-chat').click()
            expect(dialog).not_to_be_visible()
            expect(page.locator('#keyboard-prompt')).to_have_value('将厚度改为 8 mm')
            page.locator('#close-keyboard').click()
            reply_separator='\n本次补充或修改：\n'
            previous_history=original_prompt+reply_separator+'保留正文中的「原需求：」字样。'
            legacy_prompt=' 原需求 ： 原需求:  原需求：'+previous_history
            store.update(job,prompt=legacy_prompt)
            page.reload();expect(page.locator('.model-thumbnail img')).to_be_visible(timeout=30000)
            expect(page.locator('#prompt')).to_have_value('将厚度改为 8 mm')
            with page.expect_response(lambda r:r.url==origin+'/api/jobs' and r.request.method=='POST') as response:page.locator('#generate').click()
            second=response.value.json();assert second['parent']==job and second['version']==2
            assert second['prompt']=='原需求：'+previous_history+reply_separator+'将厚度改为 8 mm'
            assert store.job(job)['prompt']==legacy_prompt
            expect(page.locator('.user-message')).to_have_count(2);expect(page.locator('.user-message').last).to_have_text('将厚度改为 8 mm')
            plate_parameters=[
                {'name':'孔径','value':'','source':'unknown','required':True,'reference_value':'6 mm',
                 'measurement_hint':'用卡尺内测量爪测量孔的内径'},
                {'name':'倒角','value':'','reference_value':'0.5 mm','source':'unknown','required':False},
                *[{'name':name,'value':value,'source':'user','required':True}
                  for name,value in [('板长','60 mm'),('板宽','30 mm'),('板厚','8 mm')]],
            ]
            store.update(second['id'],status='needs_input',stage='needs_input',plan=json.dumps({
                'questions':['孔径保持 6 mm 吗？'],'measurement':{'parameters':plate_parameters,'issues':[]}
            }))
            expect(page.locator('.assistant-message').last).to_contain_text('孔径保持',timeout=15000)
            expect(page.locator('.measurement-card h3')).to_be_in_viewport(ratio=.99)
            expect(page.locator('.measurement-parameters dd small').first).to_contain_text('参考')
            turn=page.locator('.chat-turn').last.bounding_box()
            user=page.locator('.user-message').last.bounding_box()
            assistant=page.locator('.assistant-message').last.bounding_box()
            assert abs(user['x']+user['width']-turn['x']-turn['width'])<2
            assert abs(assistant['x']-turn['x'])<2
            assert user['x']>assistant['x']
            page.reload();expect(page.locator('.user-message')).to_have_count(2)
            expect(page.locator('.measurement-tip')).to_contain_text('卡尺')
            page.locator('[data-edit-measurements]').click()
            form=page.locator('.dimension-editor')
            writes=[]
            page.on('request',lambda r:writes.append(r.url) if r.method=='POST' else None)
            hole=form.get_by_role('slider',name='孔径')
            expect(hole).to_have_value('6')
            expect(form.locator('figcaption')).to_contain_text('板件草模')
            before=form.locator('canvas').evaluate('(c)=>c.toDataURL()')
            hole.press('ArrowRight')
            hole.press('ArrowRight')
            expect(hole).to_have_value('6.2')
            expect(form.locator('.axis-current').first).to_have_text('6.2 mm')
            expect(form.locator('.axis-ref').first).to_have_text('参考 6 mm')
            page.wait_for_function('(previous)=>document.querySelector(\'.dimension-editor canvas\').toDataURL()!==previous',arg=before)
            for width,height in ((320,568),(667,375),(844,390),(390,844)):
                page.set_viewport_size({'width':width,'height':height})
                expect(form.locator('footer button')).to_be_in_viewport(ratio=.99)
                expect(form.locator('canvas')).to_be_in_viewport(ratio=.99)
                assert form.evaluate('el=>el.scrollWidth<=el.clientWidth && el.querySelector(".dimension-fields").clientHeight>100')
            expect(hole).to_have_value('6.2')
            assert not writes
            page.screenshot(path=str(screens/'measurement-input-mobile.png'))
            with page.expect_response(lambda r:r.url.endswith('/confirm-dimensions') and r.request.method=='POST') as response:
                form.get_by_role('button',name='确认尺寸并建模').click()
            third=response.value.json()
            assert third['prompt'].startswith(second['prompt']+reply_separator+'按卡片确认的尺寸重建：\n')
            assert third['plan']['card_values']=={'孔径':'6.2 mm','倒角':'0.5 mm','板长':'60 mm','板宽':'30 mm','板厚':'8 mm'}
            plan={'summary':'尺寸已整理','questions':[],'assumptions':['中心孔贯通'],
                  'measurement':{'parameters':[{'name':'板厚','value':'8 mm','source':'user','required':True},
                                               {'name':'孔径','value':'6 mm','source':'user','required':True},
                                               {'name':'倒角','value':'0.5 mm','source':'estimate','required':False}],'issues':[]}}
            plan['measurement_review']=review(plan)
            def suspend_chat(hidden):
                page.evaluate('''hidden=>{
                    Object.defineProperty(document,'hidden',{configurable:true,get:()=>hidden});
                    document.dispatchEvent(new Event('visibilitychange'));
                }''',hidden)

            # A queued conversation gets its latest position when it becomes visible.
            store.update(third['id'],status='pending',stage='cad_queued',position=4)
            expect(page.locator('.assistant-message').last).to_contain_text('前方 3 个任务',timeout=15000)
            suspend_chat(True)
            store.update(third['id'],position=2)
            suspend_chat(False)
            expect(page.locator('.assistant-message').last).to_contain_text('前方 1 个任务',timeout=3000)

            store.update(third['id'],status='working',stage='generating',position=None)
            expect(page.locator('.thinking')).to_contain_text('正在分析需求')
            suspend_chat(True)
            store.update(third['id'],status='needs_confirmation',stage='dimensions_review',script=DEMO,plan=json.dumps(plan))
            page.wait_for_timeout(2700)
            expect(page.locator('.thinking')).to_contain_text('正在分析需求')
            suspend_chat(False)
            expect(page.locator('[data-edit-measurements]')).to_be_enabled(timeout=3000)

            # A page restored from history fetches even when task polling has stopped.
            # If that request is already in flight when visibility returns, also fetch after it settles.
            project=third['project']
            project_jobs=re.compile(r'/api/jobs\?project='+re.escape(project)+r'$')
            stale=client.get('/api/jobs',params={'project':project}).json()
            held_requests=[]
            def hold_first_refresh(route):
                if held_requests:
                    route.continue_()
                else:
                    held_requests.append(route)
            page.route(project_jobs,hold_first_refresh)
            with page.expect_request(project_jobs,timeout=3000):
                page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))")
            suspend_chat(True)
            plan['assumptions'].append('尺寸说明已同步')
            store.update(third['id'],plan=json.dumps(plan))
            suspend_chat(False)
            held_requests[0].fulfill(json=stale)
            expect(page.get_by_text('尺寸说明已同步',exact=True)).to_be_visible(timeout=3000)
            page.unroute(project_jobs)
            page.evaluate('delete document.hidden')
            expect(page.locator('.estimated')).to_contain_text('建议 / 估算')
            expect(page.get_by_text('中心孔贯通', exact=True)).to_be_visible()
            expect(page.locator('.thinking')).to_have_count(0)
            page.screenshot(path=str(screens/'19-measurement-confirmation-mobile.png'),full_page=True)
            page.locator('[data-edit-measurements]').click()
            expect(form.get_by_role('slider',name='孔径')).to_have_value('6')
            form.get_by_role('button',name='确认尺寸并建模').click()
            expect(form).not_to_be_visible()
            expect(page.locator('.thinking')).to_be_visible()
            assert store.job(third['id'])['stage']=='dimensions_confirmed'
            finish(third['id']);expect(page.locator('[data-thumb="'+third['id']+'"] img')).to_be_visible(timeout=30000)
            expect(page.locator('.model-message').last).to_be_in_viewport(ratio=.99)
            page.set_viewport_size({'width':1440,'height':1000});page.screenshot(path=str(screens/'15-chat-history-desktop.png'),full_page=True)
            expect(page.locator('.chat-sidebar')).to_be_visible()
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            page.locator('[data-nav=library]').click()
            expect(page.locator('.library-cards .card')).to_have_count(1)
            page.locator('[data-filter=review]').click()
            expect(page.locator('.library-cards .card')).to_have_count(0)
            page.locator('[data-filter=confirmed]').click()
            expect(page.locator('.library-cards .card')).to_have_count(1)
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path=str(screens/'20-library-mobile.png'),full_page=True)
            page.locator('.library-cards .card').click()
            expect(page.locator('#versions option')).to_have_count(3)
            page.locator('#detail-preview').click()
            expect(page.locator('#preview-viewer canvas')).to_be_visible(timeout=30000)
            page.locator('#preview-drawings').click()
            expect(page.locator('#preview-projections img')).to_have_count(3)
            detail_url=page.url
            page.go_back()
            expect(page.locator('#preview-dialog')).not_to_be_visible()
            expect(page).to_have_url(detail_url)
            expect(page.locator('#task-panel [data-download]')).to_have_count(4)
            page.locator('#detail-preview').click()
            page.keyboard.press('Escape')
            expect(page.locator('#preview-dialog')).not_to_be_visible()
            page.locator('#detail-preview').click()
            page.locator('#continue-chat').click()
            expect(page.locator('.chat-turn')).to_have_count(3)

            # Explicit New survives tab switches. Recent restores the previous project.
            page.locator('.chat-new').click()
            expect(page.locator('.chat-heading h1')).to_have_text('新建对话')
            page.locator('[data-nav=settings]').click()
            expect(page.locator('#add-provider')).to_be_visible()
            page.locator('[data-nav=conversation]').click()
            expect(page.locator('.chat-heading h1')).to_have_text('新建对话')
            page.locator('.chat-recent').click()
            expect(page.locator('.chat-turn')).to_have_count(3)
            page.goto(origin)
            expect(page.locator('.chat-turn')).to_have_count(3)
            page.locator('.chat-new').click()

            # Lose the response after the server committed the job, then retry after reload.
            submissions=[]
            committed_ids=[]
            def lose_response(route):
                submissions.append(route.request.post_data_json)
                committed=route.fetch()
                assert committed.status==202
                committed_ids.append(committed.json()['id'])
                route.abort()
            endpoint=origin+'/api/jobs'
            page.route(endpoint,lambda route:lose_response(route) if route.request.method=='POST' else route.continue_())
            page.locator('#edit-prompt').click()
            page.locator('#keyboard-prompt').fill('测试断线恢复：建立一个 20 mm 立方体')
            page.locator('#keyboard-send').click()
            offline=page.locator('.connection-card')
            expect(offline).to_contain_text('暂时无法确认消息是否送达')
            expect(offline).to_contain_text('Caddy')
            page.screenshot(path=str(screens/'21-offline-mobile.png'),full_page=True)
            expect(page.locator('.pending-message')).to_contain_text('20 mm 立方体')
            page.goto(origin)
            page.reload()
            expect(offline.locator('button')).to_have_text('重试连接')
            page.unroute(endpoint)
            with page.expect_response(lambda r:r.url==endpoint and r.request.method=='POST') as response:
                offline.locator('button').click()
            assert response.value.request.post_data_json==submissions[0]
            retried=response.value.json()
            assert retried['id']==committed_ids[0]
            assert len(client.get('/api/jobs').json())==4
            expect(page.locator('.thinking')).to_be_visible()
            expect(offline).not_to_be_visible()

            # Poll failure retains messages. Retry only reloads task state.
            polling=re.compile(r'/api/jobs\?project=')
            page.route(polling,lambda route:route.fulfill(status=503,body='Proxy unavailable'))
            expect(offline).to_contain_text('暂时无法获取会话或任务状态',timeout=15000)
            expect(page.locator('.user-message')).to_contain_text('20 mm 立方体')
            page.unroute(polling)
            offline.locator('button').click()
            expect(offline).not_to_be_visible()
            expect(page.locator('.thinking')).to_be_visible()
            assert len(client.get('/api/jobs').json())==4
            assert store.job(retried['id'])['version']==1
            page.locator('[data-cancel]').click()
            expect(page.locator('.assistant-message')).to_contain_text('任务已取消')
            page.locator('.task-record summary').click()
            expect(page.locator('.task-record li').last).to_contain_text('任务已取消')
            page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            page.goto(origin+'/#settings');page.locator('#settings-connection > summary').click();expect(page.locator('#client-version')).to_contain_text('0.11.0');expect(page.locator('#viewport-report')).not_to_contain_text('将直径改为');page.locator('#add-provider').click();expect(page.locator('#provider-form')).to_be_visible()
            expect(page.locator('body')).not_to_have_class(__import__('re').compile('chat-viewport'))
            # The wrist-rest draft uses the target side height even when the keyboard's
            # existing front height is listed first as a separate reference.
            wrist=client.post('/api/jobs',json={
                'prompt':'做一个斜面键盘手托','provider':provider,'demo':False
            }).json()
            wrist_parameters=[
                {'name':name,'value':value,'source':'estimate','required':required}
                for name,value,required in [
                    ('键盘前高','18 mm',False),('手托总长','320 mm',True),('手托深度','80 mm',True),
                    ('靠键盘侧顶面高','18 mm',True),('靠人体侧顶面高','14 mm',True),
                ]
            ]
            wrist_plan={'summary':'斜面键盘手托','measurement':{'parameters':wrist_parameters,'issues':[]}}
            store.update(wrist['id'],status='needs_confirmation',stage='dimensions_review',plan=json.dumps(wrist_plan))
            page.goto(origin+'/#job/'+wrist['id'])
            page.locator('[data-edit-measurements]').click()
            expect(form.locator('figcaption')).to_have_text('手托草模 · 外形与斜面')
            canvas_before=form.locator('canvas').evaluate('(canvas)=>canvas.toDataURL()')
            count_before=len(writes)
            rear=form.get_by_role('slider',name='靠键盘侧顶面高')
            rear.scroll_into_view_if_needed()
            bounds=rear.bounding_box()
            x,y=bounds['x']+bounds['width']/2,bounds['y']+bounds['height']/2
            page.mouse.move(x,y)
            page.mouse.down()
            page.mouse.move(x+bounds['width']*.12,y,steps=8)
            page.mouse.up()
            assert float(rear.input_value())>18
            expect(form.locator('figcaption')).to_have_text('手托草模 · 外形与斜面')
            page.wait_for_function("(before)=>document.querySelector('.dimension-editor canvas').toDataURL()!==before",arg=canvas_before)
            assert len(writes)==count_before
            page.screenshot(path=str(screens/'measurement-wrist-preview-mobile.png'))
            form.get_by_role('button',name='关闭').click()
            expect(form).not_to_be_visible()
            assert store.job(wrist['id'])['status']=='needs_confirmation'

            page.goto(origin+'/#new')
            write_prompt('我想做一个轴套，先比较一下结构方案。')
            with page.expect_response(lambda r:r.url==origin+'/api/jobs' and r.request.method=='POST') as sent:
                page.locator('#generate').click()
            discussion=sent.value.json()
            store.update(discussion['id'],status='discussion',stage='discussion',plan=json.dumps({
                'response_type':'discussion','reply':'需要从侧面装入就考虑开口套筒。可以从轴端装入时，整圈套筒更容易保持同轴。'
            }))
            expect(page.locator('.discussion-reply')).to_contain_text('开口套筒')
            expect(page.locator('.measurement-card')).to_have_count(0)
            expect(page.locator('.task-details')).to_have_count(0)
            page.reload()
            expect(page.locator('.discussion-reply')).to_contain_text('整圈套筒')
            page.goto(origin+'/#library')
            discussion_card=page.locator(f'.library-cards a[href="#job/{discussion["id"]}"]')
            expect(discussion_card).to_contain_text('需求讨论')
            discussion_card.click()
            expect(page.locator('.discussion-reply')).to_contain_text('保持同轴')

            write_prompt('可以从轴端装入，按整圈方案给一组尺寸。')
            with page.expect_response(lambda r:r.url==origin+'/api/jobs' and r.request.method=='POST') as sent:
                page.locator('#generate').click()
            sleeve=sent.value.json()
            assert sleeve['parent']==discussion['id']
            sleeve_parameters=[
                {'name':name,'value':value,'source':'estimate','required':True}
                for name,value in [('主体横向尺寸','24 mm'),('轴向配合长度','30 mm'),
                                   ('通过尺寸','12 mm'),('安装面倒角','1 mm')]
            ]
            sleeve_plan={'summary':'整圈轴套，内孔贯通',
                         'measurement':{'parameters':sleeve_parameters,'issues':[]},
                         'draft':{'shape':'cylinder','dimensions':{'diameter':'主体横向尺寸',
                                                                   'height':'轴向配合长度','hole_diameter':'通过尺寸'}}}
            store.update(sleeve['id'],status='needs_confirmation',stage='dimensions_review',plan=json.dumps(sleeve_plan))
            page.locator('[data-edit-measurements]').click()
            expect(form.locator('figcaption')).to_have_text('圆件草模 · 外形与轴孔')
            canvas_before=form.locator('canvas').evaluate('(canvas)=>canvas.toDataURL()')
            count_before=len(writes)
            bore=form.get_by_role('slider',name='通过尺寸')
            bore.scroll_into_view_if_needed()
            bounds=bore.bounding_box()
            x,y=bounds['x']+bounds['width']/2,bounds['y']+bounds['height']/2
            page.mouse.move(x,y)
            page.mouse.down()
            page.mouse.move(x+bounds['width']*.08,y,steps=6)
            page.mouse.up()
            assert float(bore.input_value())>12
            page.wait_for_function("(before)=>document.querySelector('.dimension-editor canvas').toDataURL()!==before",arg=canvas_before)
            form.get_by_role('slider',name='安装面倒角').press('ArrowRight')
            expect(form.locator('figcaption')).to_contain_text('圆件草模 · 外形与轴孔')
            expect(form.locator('figcaption')).to_contain_text('安装面倒角')
            assert len(writes)==count_before
            form.locator('.dimension-fields').evaluate('(fields)=>fields.scrollTop=0')
            form.screenshot(path=str(screens/'measurement-sleeve-preview-mobile.png'))
            with page.expect_response(lambda r:r.url.endswith('/confirm-dimensions') and r.request.method=='POST') as response:
                form.get_by_role('button',name='确认尺寸并建模').click()
            assert response.value.json()['stage']=='dimensions_confirmed'

            flange=client.post('/api/jobs',json={
                'prompt':('按参考图建模，与其匹配的螺丝参数是：螺纹外径23mm，螺距2mm。\n'
                          '零件为贯通孔，开孔23mm是指内螺纹大径。底部法兰外径36mm，厚度4mm。'
                          '4个凸耳，按图片推测尺寸，均布，凸耳外缘与底部法兰平齐，外边缘为弧面。零件总高为15mm'),
                'provider':provider,
            }).json()
            flange_parameters=[
                {'name':name,'value':value,'source':source,'required':True}
                for name,value,source in [
                    ('总高','15 mm','user'),('底部法兰外径','36 mm','user'),
                    ('底部法兰厚度','4 mm','user'),('主筒外径','30 mm','estimate'),
                    ('内螺纹大径','23 mm','user'),('内螺纹小径','21 mm','estimate'),
                    ('螺距','2 mm','user'),('凸耳宽度','8 mm','estimate'),
                    ('凸耳顶面高度','11 mm','estimate'),
                ]
            ]
            # These saved card names were produced before flange draft mappings existed.
            flange_plan={'summary':'带内螺纹的法兰和四个弧边凸耳',
                         'measurement':{'parameters':flange_parameters,'issues':[]}}
            store.update(flange['id'],status='needs_confirmation',stage='dimensions_review',plan=json.dumps(flange_plan))
            page.set_viewport_size({'width':975,'height':899})
            page.goto(origin+'/#job/'+flange['id'])
            page.locator('[data-edit-measurements]').click()
            caption=form.locator('figcaption')
            expect(caption).to_have_text('法兰草模 · 主筒与 4 个凸耳 · 内螺纹按大径示意')
            count_before=len(writes)
            for name in ('底部法兰外径','底部法兰厚度','主筒外径','内螺纹大径','凸耳宽度','凸耳顶面高度'):
                before=form.locator('canvas').evaluate('(canvas)=>canvas.toDataURL()')
                slider=form.get_by_role('slider',name=name)
                slider.press('ArrowRight')
                page.wait_for_function("(before)=>document.querySelector('.dimension-editor canvas').toDataURL()!==before",arg=before)
                expect(caption).to_contain_text('主筒与 4 个凸耳')
            form.get_by_role('slider',name='螺距').press('ArrowRight')
            expect(caption).to_contain_text('主筒与 4 个凸耳')
            expect(caption).to_contain_text('螺距在建模时体现')
            form.locator('.dimension-fields').evaluate('(fields)=>fields.scrollTop=0')
            form.screenshot(path=str(screens/'measurement-flange-preview.png'))
            assert len(writes)==count_before
            form.get_by_role('button',name='关闭').click()
            assert store.job(flange['id'])['status']=='needs_confirmation'

            flange_parameters[1]['name']='底盘直径'
            flange_parameters[3]['name']='上段直径'
            flange_parameters.append({'name':'耳片数量','value':'4 个','source':'user','required':True})
            flange_plan['draft']={'shape':'flange','dimensions':{
                'flange_diameter':'底盘直径','body_diameter':'上段直径','total_height':'总高',
                'flange_thickness':'底部法兰厚度','thread_major_diameter':'内螺纹大径',
                'lug_count':'耳片数量','lug_width':'凸耳宽度','lug_top_height':'凸耳顶面高度',
            }}
            store.update(flange['id'],plan=json.dumps(flange_plan))
            page.reload()
            page.locator('[data-edit-measurements]').click()
            expect(caption).to_contain_text('主筒与 4 个凸耳')
            form.get_by_role('slider',name='耳片数量').press('ArrowRight')
            expect(caption).to_contain_text('主筒与 5 个凸耳')
            assert len(writes)==count_before
            assert not errors,errors
            browser.close()
        print('PASS chat: home, upload, submit, live phases, draft preservation, true STL thumbnail, modal, projections, direct downloads and preview history, refresh, versions, questions, cancel, mobile/desktop, settings, conversation resume, timeline, offline and idempotent retry, separate mobile editing, message alignment, whole-row disclosure, live measurement drafts and confirmed rebuilds')
    finally:
        client.close();server.should_exit=True;thread.join(timeout=10)
