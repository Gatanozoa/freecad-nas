import bootstrap
import os
import socket
import tempfile
import threading
import time
from cryptography.fernet import Fernet
import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from playwright.sync_api import sync_playwright,expect
from mobile.store import Store
from mobile.api import create_app

qa=bootstrap.ROOT/'.qa';qa.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=qa) as directory:
    os.environ['MASTER_KEY']=Fernet.generate_key().decode()
    sock=socket.socket();sock.bind(('127.0.0.1',0));origin='http://127.0.0.1:'+str(sock.getsockname()[1]);os.environ['PUBLIC_URL']=origin
    store=Store(directory)
    async def unavailable_cad(request):
        return JSONResponse({'ready':False})
    os.environ['CAD_URL']=origin+'/fixture/mcp'
    app=Starlette(routes=[Route('/fixture/healthz',unavailable_cad),Mount('/',app=create_app(store))])
    server=uvicorn.Server(uvicorn.Config(app,log_level='critical',access_log=False))
    with store.db() as db: db.execute('INSERT OR REPLACE INTO runtime VALUES(1,?)',(time.time()+120,))
    thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
    while not server.started:time.sleep(.05)
    try:
        with sync_playwright() as p:
            if os.environ.get('BROWSER_ENGINE') == 'webkit':
                browser=p.webkit.launch()
                context=browser.new_context(**p.devices['iPhone 13'])
            else:
                browser=p.chromium.launch(channel=os.environ.get('BROWSER_CHANNEL') or None,headless=True)
                context=browser.new_context(viewport={'width':390,'height':844})
            page=context.new_page();errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.clock.install()
            page.goto(origin);page.locator('[name=password]').fill('admin');page.locator('#login-form button').click();expect(page.locator('#main h1')).to_have_text('新建对话')
            expect(page.locator('#connection')).to_have_text('任务后台在线')
            settings=page.locator('nav a[data-nav=settings]')
            expect(settings.locator('.tab-icon')).to_be_visible()
            assert settings.bounding_box()['height'] >= 44
            settings.click()
            expect(settings).to_have_attribute('aria-current','page')
            page.locator('#settings-connection > summary').click()
            with page.expect_response(lambda response:response.url==origin+'/api/cad') as checked:
                page.locator('#test-cad').click()
            assert checked.value.json()=={'ready':False}
            expect(page.locator('#cad-status')).to_contain_text('暂未就绪')
            expect(page.locator('#connection')).to_have_text('任务后台在线')
            with store.db() as db: db.execute('UPDATE runtime SET heartbeat=0 WHERE id=1')
            page.clock.fast_forward(21000);expect(page.locator('#connection')).to_have_text('任务后台未就绪')
            with store.db() as db: db.execute('UPDATE runtime SET heartbeat=? WHERE id=1',(time.time()+120,))
            page.clock.fast_forward(21000);expect(page.locator('#connection')).to_have_text('任务后台在线')
            page.goto(origin+'/#settings');page.locator('#add-provider').click();expect(page.locator('#provider-form')).to_be_visible()
            page.locator('[name=name]').fill('我的图文模型');page.locator('[name=url]').fill('https://provider.test/v1/responses');page.locator('[name=model]').fill('custom-model');page.locator('[name=key]').fill('Bearer fake-key-for-test');page.locator('[name=vision]').check();page.locator('#save-provider').click()
            expect(page.locator('#provider-error')).to_contain_text('Chat Completions');expect(page.locator('#save-provider')).to_be_enabled()
            page.locator('[name=url]').fill('https://provider.test/v1/chat/completions')
            page.locator('#provider-advanced summary').click()
            page.locator('[name=max_tokens]').fill('8192');page.locator('[name=reasoning_effort]').fill('low')
            page.locator('#save-provider').click();expect(page.locator('#providers')).to_contain_text('我的图文模型')
            page.reload();page.locator('#settings-providers > summary').click();expect(page.locator('#providers')).to_contain_text('我的图文模型');page.locator('[data-edit]').click();expect(page.locator('[name=key]')).to_have_value('')
            page.screenshot(path=str(qa/'screens/09-model-settings-mobile.png'),full_page=True)
            expect(page.locator('[name=max_tokens]')).to_have_value('8192')
            expect(page.locator('[name=reasoning_effort]')).to_have_value('low')
            page.locator('[name=model]').fill('updated-model');page.locator('#save-provider').click();expect(page.locator('#providers')).to_contain_text('updated-model')
            page.goto(origin+'/#create');expect(page.locator('#provider')).to_have_value(store.default_provider());expect(page.locator('#provider')).to_contain_text('updated-model')
            local=page.evaluate('JSON.stringify(localStorage)');assert 'fake-key' not in local
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            assert not errors,errors
            browser.close()
        print('Mobile browser passed: independent backend/CAD status, periodic refresh, config and persistence; no cloud call')
    finally:server.should_exit=True;thread.join(timeout=10)
