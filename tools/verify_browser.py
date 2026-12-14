"""Real local-server/browser acceptance. No response mocks and no credentials.
Run with a dedicated disposable CLIP_WORKBENCH_HOME, never a user's workspace.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time
import traceback
from playwright.sync_api import sync_playwright, expect


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base', default='http://127.0.0.1:8765')
    parser.add_argument('--chrome', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--expect-platform', default=None)
    parser.add_argument('--expect-version', default=None)
    parser.add_argument('--expect-mode', choices=['local','web'], default='local')
    parser.add_argument('--restart-ssh', default=None, help='Explicit SSH target to restart only clip-workbench after web checks')
    parser.add_argument('--restart-identity', default=None)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    receipt = {'base': args.base, 'synthetic_responses': False, 'checks': [], 'screenshots': [], 'downloads': {}, 'page_errors': [], 'api_responses': []}
    def check(name, detail: object = True):
        receipt['checks'].append({'name': name, 'detail': detail})
        print('PASS', name, flush=True)
    def save():
        (args.output / 'receipt.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome, headless=True, args=['--no-sandbox', '--disable-dev-shm-usage'])
        receipt['browser_version'] = browser.version
        context = browser.new_context(viewport={'width':1440, 'height':1000}, locale='ko-KR', accept_downloads=True)
        page = context.new_page()
        page.set_default_timeout(15000)
        page.on('pageerror', lambda err: receipt['page_errors'].append(str(err)))
        page.on('response', lambda r: receipt['api_responses'].append({'path':r.url.removeprefix(args.base), 'status':r.status}) if r.url.startswith(args.base + '/api/') else None)
        def screenshot(name):
            path=args.output / (name+'.png')
            page.screenshot(path=str(path), full_page=True, timeout=30000)
            receipt['screenshots'].append(str(path))
        def wait_video(selector, field, minimum):
            deadline=time.monotonic()+30
            last=None
            while time.monotonic()<deadline:
                if page.locator(selector).count():
                    last=page.locator(selector).evaluate('(v)=>({readyState:v.readyState,currentTime:v.currentTime,paused:v.paused,error:v.error?.message})')
                    if last[field] is not None and last[field]>=minimum:
                        return last
                page.wait_for_timeout(100)
            raise AssertionError(('video did not reach expected state',selector,field,minimum,last))
        def nav(path, title):
            page.locator(f'.sidebar a.nav-link[href="{path}"]').click()
            expect(page.get_by_role('heading',name=title,exact=True)).to_be_visible()
            assert page.url == args.base + path
        try:
            r=page.goto(args.base+'/library')
            assert r.status == 200
            expect(page.get_by_role('heading',name='아직 저장한 소재가 없습니다')).to_be_visible()
            native_boot=context.request.get(args.base+'/api/bootstrap')
            assert native_boot.status == 200
            native_boot=native_boot.json()
            receipt['platform']=native_boot['platform']
            receipt['app_version']=native_boot['version']
            if args.expect_platform:
                assert native_boot['platform'] == args.expect_platform
            if args.expect_version:
                assert native_boot['version'] == args.expect_version
            assert native_boot.get('deployment_mode','local') == args.expect_mode
            if native_boot['platform'] == 'Linux':
                expect(page.locator('.sidebar .local-pill')).to_have_text('웹 작업실' if args.expect_mode == 'web' else 'Linux · 로컬 작업')
                assert native_boot['voices'] == [] and native_boot['capcut_dir'] is None
                check('native Linux bootstrap and shell')
            check('fresh workspace empty library')
            nav('/explore', '소재 탐색')
            page.get_by_role('button',name='영상 URL 가져오기').click()
            page.locator('#import-url').fill('https://example.invalid/watch?v=2q3VqV3fINM')
            with page.expect_response(lambda r:r.url.endswith('/api/library/import')) as response:
                page.get_by_role('button',name='가져와 저장',exact=True).click()
            assert response.value.status == 400
            expect(page.get_by_role('alert').first).to_be_visible()
            check('invalid URL is rejected visibly')
            page.locator('#import-url').fill('https://www.youtube.com/watch?v=2q3VqV3fINM&t=1082s')
            with page.expect_response(lambda r:r.url.endswith('/api/library/import'), timeout=60000) as response:
                page.get_by_role('button',name='가져와 저장',exact=True).click()
            assert response.value.status==200, response.value.text()
            imported=response.value.json()
            assert imported['id']=='2q3VqV3fINM'
            expect(page.locator('.source-card:visible')).to_have_count(1)
            check('real YouTube URL import and library save', {k:imported.get(k) for k in ('id','title','view_count','published_at','collected_at')})
            page.get_by_role('button',name='키워드 검색',exact=True).click()
            page.locator('#explore-query').fill('영상 편집 기초')
            with page.expect_response(lambda r:r.url.endswith('/api/explore'), timeout=60000) as response:
                page.get_by_role('button',name='검색',exact=True).click()
            assert response.value.status==200, response.value.text()
            results=response.value.json()['items']
            assert 1<=len(results)<=8
            expect(page.locator('.source-card:visible')).to_have_count(len(results))
            page.locator('.source-card:visible').first.get_by_role('button',name='소재 저장',exact=True).click()
            expect(page.locator('.source-card:visible').first.get_by_role('button',name='저장됨')).to_be_visible()
            check('real public search and selected save', {'count':len(results),'ids':[r['id'] for r in results]})
            screenshot('01-explore')
            nav('/library','보관함')
            expect(page.locator('.source-card:visible')).to_have_count(2)
            reference=page.locator('.source-card:visible').filter(has=page.locator(f'a[href="{imported["url"]}"]'))
            with page.expect_response(lambda r:r.url.endswith('/refresh'), timeout=60000) as response:
                reference.get_by_role('button',name='새로 관측',exact=True).click()
            assert response.value.status==200
            refreshed=response.value.json()
            assert refreshed['id']==imported['id']
            initial_title=imported['title']
            imported=refreshed  # Live providers may change/localize titles between observations.
            reference.get_by_role('button',name=imported['title']+' 관측 기록',exact=True).click()
            expect(page.get_by_role('dialog')).to_be_visible()
            expect(page.get_by_role('dialog').locator('tbody tr')).to_have_count(2)
            page.keyboard.press('Escape')
            expect(page.get_by_role('dialog')).to_have_count(0)
            check('second real observation and Escape dismissal', {'id':imported['id'],'initial_title':initial_title,'refreshed_title':imported['title']})
            reference.get_by_role('button',name='제작에 참고',exact=True).click()
            expect(page.get_by_role('heading',name='영상 제작',exact=True)).to_be_visible()
            expect(page.locator('.reference-strip')).to_contain_text(imported['title'])
            assert page.locator('.preview-frame video').count()==0
            check('reference handoff without downloading third-party source')
            with page.expect_response(lambda r:r.url.endswith('/api/media/demo'),timeout=120000) as response:
                page.get_by_role('button',name='기능 확인용 예제',exact=True).click()
            assert response.value.status==200,response.value.text()
            asset=response.value.json()
            wait_video('.preview-frame video', 'readyState', 1)
            page.get_by_role('button',name='구간 재생',exact=True).click()
            wait_video('.preview-frame video', 'currentTime', 0.1)
            page.locator('.preview-frame video').evaluate('(v)=>v.pause()')
            check('generated original demo and genuine browser playback', {'duration':asset['duration'],'width':asset['width'],'height':asset['height']})
            # Exercise a real multipart upload using only this app-generated original.
            original=context.request.get(args.base+asset['url'])
            assert original.status==200
            source=args.output/'original-demo.mp4';source.write_bytes(original.body())
            with page.expect_response(lambda r:r.url.endswith('/api/media') and r.request.method=='POST',timeout=60000) as response:
                page.locator('#video-file').set_input_files(str(source))
            assert response.value.status==200
            uploaded=response.value.json()
            roundtrip=context.request.get(args.base+uploaded['url']).body()
            assert hashlib.sha256(roundtrip).digest()==hashlib.sha256(source.read_bytes()).digest()
            check('real multipart upload and source-byte preservation')
            page.locator('#project-name').fill('첫 세로 영상 · 통합 확인')
            page.locator('#video-title').fill('나만의 첫 세로 영상')
            page.locator('#video-script').fill('직접 만든 영상으로 시작합니다.\n제목과 자막을 입혀 완성했어요.')
            page.locator('#clip-end').fill('99')
            expect(page.get_by_role('button',name='영상 만들기',exact=True)).to_be_disabled()
            page.locator('#clip-end').fill('6')
            page.locator('.style-details summary').click()
            page.locator('#color-caption_color').fill('#ffe4a0')
            expect(page.get_by_role('button',name='영상 만들기',exact=True)).to_be_disabled()
            page.get_by_role('button',name='새 프리셋으로 저장',exact=True).click()
            page.locator('#preset-name').fill('나의 첫 스타일')
            with page.expect_response(lambda r:r.url.endswith('/api/presets') and r.request.method=='POST') as response:
                page.get_by_role('button',name='저장하고 선택',exact=True).click()
            assert response.value.status==200
            preset=response.value.json()
            expect(page.get_by_role('dialog')).to_have_count(0)
            check('invalid trim guard and custom preset persistence',preset['id'])
            nav('/settings','설정')
            if native_boot['platform'] == 'Linux':
                assert page.locator('#capcut-directory').count() == 0
                expect(page.get_by_text('Linux에서는 제공하지 않음',exact=True)).to_be_visible()
                expect(page.get_by_text('CapCut ZIP을 Windows 편집 환경으로 옮길 수 있습니다. 실제 CapCut에서 열리는지는 검증되지 않았습니다.',exact=True)).to_be_visible()
                screenshot('04-linux-settings')
                check('Linux settings omit unsupported native editor controls')
            nav('/studio','영상 제작')
            if native_boot['platform'] == 'Linux':
                expect(page.locator('#tts-mode')).to_be_disabled()
                expect(page.locator('#tts-mode')).to_have_value('none')
                assert page.locator('#tts-mode option[value="windows"]').count() == 0
                check('Linux narration unavailable without Windows option')
            expect(page.locator('#video-title')).to_have_value('나만의 첫 세로 영상')
            expect(page.locator('#video-script')).to_have_value('직접 만든 영상으로 시작합니다.\n제목과 자막을 입혀 완성했어요.')
            page.evaluate('scrollTo(0,0)')
            screenshot('02-studio')
            check('route navigation preserves entered draft')
            with page.expect_response(lambda r:r.url.endswith('/api/jobs') and r.request.method=='POST') as response:
                page.get_by_role('button',name='영상 만들기',exact=True).click()
            assert response.value.status==200,response.value.text()
            jobid=response.value.json()['id'];receipt['job_id']=jobid
            nav('/projects','제작 기록')
            expect(page.get_by_role('heading',name='영상이 완성되었습니다',exact=True)).to_be_visible(timeout=120000)
            result=context.request.get(args.base+'/api/jobs/'+jobid)
            assert result.status==200 and result.json()['status']=='completed',result.text()
            check('real render and cross-route job polling',result.json()['result'])
            if native_boot['platform'] == 'Linux':
                assert result.json()['options']['tts_mode']=='none'
                assert page.get_by_role('button',name='CapCut 폴더에 추가',exact=True).count()==0
                check('Linux output retains ZIP without editor installation')
            for label,key,filename in [('MP4 다운로드','video','video.mp4'),('SRT 자막','subtitles','subtitles.srt'),('CapCut ZIP','capcut','capcut.zip')]:
                with page.expect_download() as download:
                    page.get_by_role('link',name=label,exact=True).click()
                target=args.output/filename
                download.value.save_as(str(target))
                assert target.stat().st_size>0
                receipt['downloads'][key]={'path':str(target),'bytes':target.stat().st_size,'sha256':hashlib.sha256(target.read_bytes()).hexdigest()}
            check('three real downloadable outputs')
            wait_video('.selected-project video', 'readyState', 1)
            page.locator('.selected-project video').evaluate('(v)=>v.play()')
            wait_video('.selected-project video', 'currentTime', 0.1)
            page.locator('.selected-project video').evaluate('(v)=>v.pause()')
            screenshot('03-result')
            check('completed MP4 browser playback')
            page.reload()
            expect(page.get_by_role('heading',name='영상이 완성되었습니다',exact=True)).to_be_visible()
            assert context.request.get(args.base+'/api/projects').json()['items'][0]['id']==jobid
            nav('/library','보관함')
            expect(page.locator('.source-card:visible')).to_have_count(2)
            check('reload keeps library and completed output')
            if args.expect_mode == 'web':
                other=browser.new_context(locale='ko-KR')
                try:
                    assert other.request.get(args.base+uploaded['url']).status == 401
                    assert other.request.get(args.base+'/api/session').status == 200
                    assert other.request.get(args.base+'/api/projects').json()['items'] == []
                    assert other.request.get(args.base+'/api/library').json()['items'] == []
                    for path in [uploaded['url'], '/api/jobs/'+jobid, *result.json()['downloads'].values()]:
                        assert other.request.get(args.base+path).status == 404, path
                    check('independent browser cannot read source, history or any output')
                finally:
                    other.close()
                cookies=context.cookies(args.base)
                workspace_cookie=next(c for c in cookies if c['name']=='__Host-clip_workspace')
                assert workspace_cookie['secure'] and workspace_cookie['httpOnly'] and workspace_cookie['sameSite']=='Strict'
                assert '__Host-clip_workspace' not in page.evaluate('document.cookie')
                check('private Secure HttpOnly Strict browser workspace cookie')
                if args.restart_ssh:
                    assert args.restart_identity, 'restart requires an explicit identity path'
                    restart=subprocess.run(['ssh','-i',args.restart_identity,'-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',args.restart_ssh,'systemctl','restart','clip-workbench.service'],capture_output=True,text=True,timeout=120)
                    assert restart.returncode == 0, restart.stderr
                    deadline=time.monotonic()+30
                    ready=False
                    while time.monotonic()<deadline:
                        try:
                            health=context.request.get(args.base+'/api/health')
                            if health.status == 200 and health.json().get('ok') is True:
                                ready=True
                                break
                        except Exception: pass
                        time.sleep(0.5)
                    assert ready, 'public service did not become healthy after restart'
                    assert context.request.get(args.base+'/api/jobs/'+jobid).json()['status']=='completed'
                    assert context.request.get(args.base+result.json()['downloads']['video']).body() == (args.output/'video.mp4').read_bytes()
                    page.reload()
                    expect(page.locator('.source-card:visible')).to_have_count(2)
                    assert next(c for c in context.cookies(args.base) if c['name']=='__Host-clip_workspace')['value']==workspace_cookie['value']
                    check('same browser keeps private history and exact output across service restart')
            # Exact font fallback inspection rather than CSS declaration only.
            page.evaluate('document.fonts.ready')
            session=context.new_cdp_session(page)
            session.send('DOM.enable');session.send('CSS.enable')
            doc=session.send('DOM.getDocument')['root']['nodeId']
            page.get_by_role('heading',name='보관함',exact=True).evaluate('(el)=>{el.id="font-probe-current"}')
            node=session.send('DOM.querySelector',{'nodeId':doc,'selector':'#font-probe-current'})['nodeId']
            fonts=session.send('CSS.getPlatformFontsForNode',{'nodeId':node})['fonts']
            assert any(f['isCustomFont'] and f['glyphCount']>0 for f in fonts),fonts
            check('actual Korean custom-font glyph rendering',fonts)
            geometry=[]
            for width in (1440,1280,390):
                page.set_viewport_size({'width':width,'height':900})
                for route,title in [('/explore','소재 탐색'),('/library','보관함'),('/studio','영상 제작'),('/projects','제작 기록'),('/settings','설정')]:
                    page.goto(args.base+route)
                    expect(page.get_by_role('heading',name=title,exact=True)).to_be_visible()
                    g=page.evaluate('({viewport:innerWidth,scroll:document.documentElement.scrollWidth})')
                    assert g['scroll']<=g['viewport']+1,(route,g)
                    geometry.append({'route':route,**g})
                    if width==390 and route in ('/explore','/projects'):
                        screenshot('mobile-'+route[1:])
            check('responsive route geometry',geometry)
            assert not receipt['page_errors'],receipt['page_errors']
            receipt['status']='passed'
            save()
            print('BROWSER_ACCEPTANCE_PASSED',args.output/'receipt.json',flush=True)
        except BaseException as exc:
            receipt['status']='failed';receipt['error']=repr(exc);receipt['traceback']=traceback.format_exc()
            try:screenshot('failure')
            except Exception:pass
            save()
            raise
        finally:
            browser.close()


if __name__=='__main__':
    main()
