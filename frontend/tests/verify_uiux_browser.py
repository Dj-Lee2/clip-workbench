"""Built-artifact UI geometry checks. API responses are explicit fixtures, NOT backend acceptance.
Usage: python verify_uiux_browser.py --static ../clipworkbench/static --out evidence --browser /path/chrome
Requires an externally installed Playwright Python; no product dependency is added.
"""
import argparse
import functools
import http.server
import json
import threading
from pathlib import Path
from playwright.sync_api import sync_playwright
from blue_palette_probe import verify_palette

parser = argparse.ArgumentParser()
parser.add_argument('--static', type=Path, required=True)
parser.add_argument('--out', type=Path, required=True)
parser.add_argument('--browser', required=True)
parser.add_argument('--media', type=Path)
args = parser.parse_args()
args.out.mkdir(parents=True, exist_ok=True)

class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if not self.path.startswith('/assets/'):
            self.path = '/index.html'
        super().do_GET()
    def log_message(self, *unused):
        pass

server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Handler, directory=str(args.static.resolve())))
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f'http://127.0.0.1:{server.server_port}'
clean = dict(id='clean', name='깔끔한 기본', description='수동 스타일 fixture', background='#f2f4f8', title_color='#223344', caption_color='#ffffff', accent='#446699', caption_y=.78, font_size=36, fit='contain')
asset = dict(id='1'*32, name='fixture-source.mp4', duration=6, width=1280, height=720, has_audio=False, size=10000, url='/api/media/'+'1'*32)
failures, rows, errors = [], [], []
def check(ok, message):
    if not ok:
        failures.append(message)

def geometry(page, selector):
    return page.locator(selector).evaluate('''el => {const r=el.getBoundingClientRect(),s=getComputedStyle(el); return {x:r.x,y:r.y,width:r.width,height:r.height,bottom:r.bottom,font:s.fontSize,visible:!!(r.width&&r.height),hit:el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}}''')

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=args.browser, headless=True, args=['--no-sandbox'])
    for width, height in [(320,740),(390,844),(768,1024),(900,900),(1024,768),(1366,768),(1440,900),(390,420),(1440,500)]:
        context = browser.new_context(viewport={'width':width,'height':height})
        items = [clean, {**clean,'id':'focus','name':'집중 스타일'}, {**clean,'id':'note','name':'노트 스타일'}, {**clean,'id':'a'*32,'name':'내 저장 스타일'}]
        def api(route):
            path=route.request.url.split(base)[-1]
            method=route.request.method
            if path == '/api/session': data={'token':'browser-fixture-only'}
            elif path == '/api/chat/status': data=dict(enabled=False,provider='',model='',limits=dict(global_requests_per_day=100,session_requests_per_day=20,ip_requests_per_day=30,max_message_chars=3000,max_attachments=2),remaining=dict(global_requests=0,session_requests=0),privacy_notice='synthetic disabled fixture')
            elif path.startswith('/api/chat/conversations?'): data={'items':[]}
            elif path == '/api/bootstrap': data=dict(app_name='클립작업실',version='fixture-only',deployment_mode='web',platform='Linux',ffmpeg_ready=True,capcut_detected=False,capcut_dir=None,voices=[],presets=items,library=[],projects=[],limits=dict(upload_mb=300,max_seconds=180),notice='Fixture only')
            elif path == '/api/presets' and method == 'GET': data={'items':items}
            elif path.startswith('/api/presets') and method in ('POST','PUT'):
                data={**route.request.post_data_json,'id': 'a'*32 if method=='PUT' else 'b'*32}; items[:]=[item for item in items if item['id']!=data['id']]+[data]
            elif path == '/api/library' or path == '/api/projects': data={'items':[]}
            elif path == '/api/media' or path == '/api/media/demo': data=asset
            elif path.startswith('/api/media/') and args.media:
                route.fulfill(path=str(args.media),content_type='video/mp4'); return
            else:
                route.fulfill(status=404,json={'detail':'No fixture for '+path}); return
            route.fulfill(json=data)
        context.route('**/api/**',api)
        page=context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        for route in ['/presets','/studio','/explore','/library','/projects','/settings']:
            page.goto(base+route); page.locator('main > section:not([hidden]) h1').wait_for()
            page.evaluate('document.fonts.ready'); page.wait_for_timeout(120)
            overflow=page.evaluate('document.documentElement.scrollWidth > innerWidth')
            check(not overflow,f'{width}x{height} {route}: horizontal overflow')
            row={'viewport':[width,height],'route':route,'overflow':overflow}
            if route in ('/presets','/studio'):
                page.get_by_role('button',name='직접 조정',exact=True).click()
            if route=='/presets':
                if width<=900 and height>=520: page.get_by_role('button',name='미리보기 펼치기',exact=True).click()
                button='.preset-save-actions .make-from-preset'
                g=geometry(page,button); row['primary']=g
                check(g['y']>=0 and g['bottom']<=height and g['hit'],f'{width}x{height}: primary not visible/hittable {g}')
                check(not page.locator('.style-starters').count(),f'{width}: duplicate central selector')
                color=geometry(page,'#preset-background');row['color']=color
                check(color['height']>=44,f'{width}: color hit target below44')
                row['color_full_row']=page.locator('#preset-background').evaluate('el=>{const a=el.getBoundingClientRect(),b=el.parentElement.getBoundingClientRect();return Math.abs(a.width-b.width)<=2 && Math.abs(a.height-b.height)<=2}')
                check(row['color_full_row'],f'{width}: native color does not fill row')
                row['preview']=geometry(page,'.preset-preview-frame')
                if width<=900:
                    check(row['preview']['y']<300 or height<520,f'{width}: preview not at top')
                    if height>=520:
                        check(row['preview']['height']<=180,f'{width}: preview not compact')
                    page.locator('#preset-description').fill('화면 크기별 입력 유지 검증')
                    field=geometry(page,'#preset-description');row['last_input']=field
                    check(field['hit'] and field['y']>=0 and field['bottom']<=height,f'{width}: last input occluded {field}')
                    check(float(field['font'].rstrip('px'))>=16,f'{width}: mobile input below16')
                    page.locator('#preset-background').evaluate("el => {Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,'#aabbcc');el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));}")
                    check(page.locator('.preset-preview-frame').evaluate("el=>getComputedStyle(el).backgroundColor")=='rgb(170, 187, 204)',f'{width}: preview did not update')
                    page.locator('.preset-management button').first.scroll_into_view_if_needed()
                    check(geometry(page,'.preset-management button')['hit'],f'{width}: management occluded')
                    row['primary_after_scroll']=geometry(page,button)
                    check(row['primary_after_scroll']['hit'],f'{width}: scrolled CTA hidden')
                    page.locator('.preset-editor-column').evaluate('el=>el.scrollTop=0')
                    page.get_by_role('button',name='메뉴 열기',exact=True).click()
                    page.wait_for_timeout(220)
                    check(page.locator('#app-sidebar').is_visible(),f'{width}: drawer unavailable')
                    for link in page.locator('#app-sidebar .nav-link').all():
                        check(link.bounding_box()['height']>=44,f'{width}: nav touch below44')
                    page.keyboard.press('Escape');page.wait_for_timeout(220)
                    check(page.get_by_role('button',name='메뉴 열기',exact=True).evaluate('el=>el===document.activeElement'),f'{width}: drawer focus not restored')
                    if height>=520:
                        toggle=page.get_by_role('button',name='미리보기 접기',exact=True)
                        toggle.click(); check(not page.locator('.preset-preview-frame').is_visible(),f'{width}: preview collapse failed')
                        page.get_by_role('button',name='미리보기 펼치기',exact=True).click()
                        check(page.locator('.preset-preview-frame').is_visible(),f'{width}: preview expand failed')
                    if width==390 and height==844:
                        # Deterministic keyboard-height simulation; not a physical phone claim.
                        page.locator('#preset-description').focus()
                        page.evaluate("Object.defineProperty(visualViewport,'height',{configurable:true,value:430});visualViewport.dispatchEvent(new Event('resize'))")
                        page.wait_for_timeout(100)
                        row['simulated_keyboard_primary']=geometry(page,button)
                        row['simulated_keyboard_input']=geometry(page,'#preset-description')
                        check(row['simulated_keyboard_primary']['bottom']<=430 and row['simulated_keyboard_primary']['hit'],'keyboard simulation: primary occluded')
                        check(row['simulated_keyboard_input']['hit'] and row['simulated_keyboard_input']['bottom']<=row['simulated_keyboard_primary']['y'],'keyboard simulation: input occluded')
                        check(not page.locator('.preset-preview-frame').is_visible(),'keyboard simulation: preview did not compact')
                        page.screenshot(path=str(args.out/'keyboard-height-simulation.png'))
                        page.evaluate("delete visualViewport.height;visualViewport.dispatchEvent(new Event('resize'))")
                        page.wait_for_timeout(100)
                        page.locator('.preset-editor-column').evaluate('el=>el.scrollTop=0')
                else:
                    page.locator('#preset-background').focus()
                    check(page.locator('#preset-background').evaluate('el=>el===document.activeElement'),f'{width}: color not keyboard focusable')
                if width in (390,1440) and height>=740:
                    cdp=context.new_cdp_session(page); cdp.send('DOM.enable');cdp.send('CSS.enable')
                    root=cdp.send('DOM.getDocument')['root']['nodeId']
                    node=cdp.send('DOM.querySelector',{'nodeId':root,'selector':'#style-colors-heading'})['nodeId']
                    row['actual_fonts']=cdp.send('CSS.getPlatformFontsForNode',{'nodeId':node})['fonts']
                page.screenshot(path=str(args.out/f'presets-{width}x{height}.png'))
                if width in (390,1440) and height>=740:
                    page.locator('.preset-save-actions .save-only').click()
                    page.locator('.preset-action-status').wait_for()
                    row['post_save_primary']=geometry(page,button)
                    check(row['post_save_primary']['hit'],f'{width}: saved status blocks primary')
                    page.screenshot(path=str(args.out/f'presets-saved-{width}x{height}.png'))
                    page.get_by_role('button',name='프리셋 삭제',exact=True).click()
                    page.get_by_role('dialog').wait_for()
                    page.screenshot(path=str(args.out/f'presets-danger-{width}x{height}.png'))
                    page.get_by_role('button',name='삭제 확인',exact=True).click()
                    page.locator('dialog .notice.error').wait_for()
                    row['delete_error_fixture']=True
                    page.screenshot(path=str(args.out/f'presets-error-{width}x{height}.png'))
                    page.keyboard.press('Escape')
            if route=='/studio':
                button=page.get_by_role('button',name='파일 선택',exact=True)
                g=button.bounding_box();row['upload']=g
                check(page.locator('main > section:not([hidden]) .preview-column video').count()==0,f'{width}: empty preview contains a fake player')
                if width==390 and height==844:
                    check(g['y']+g['height']<=height,f'{width}: upload below initial viewport')
                page.screenshot(path=str(args.out/f'studio-{width}x{height}.png'))
                zone=page.locator('main > section:not([hidden]) .upload-zone')
                before=zone.evaluate('el=>getComputedStyle(el).backgroundColor')
                zone.dispatch_event('dragover')
                row['drag_feedback']=zone.evaluate('el=>({background:getComputedStyle(el).backgroundColor,border:getComputedStyle(el).borderColor})')
                check(row['drag_feedback']['background']=='rgb(232, 243, 255)' and row['drag_feedback']['border']=='rgb(27, 100, 218)' and before!=row['drag_feedback']['background'],f'{width}: drag feedback lost')
                zone.dispatch_event('dragleave')
                if args.media and height>=740:
                    page.locator('#video-file').set_input_files(args.media)
                    video=page.locator('main > section:not([hidden]) video');video.wait_for()
                    check(video.count()==1,f'{width}: multiple Studio players')
                    check(not page.evaluate('document.documentElement.scrollWidth > innerWidth'),f'{width}: upload introduced overflow')
                    row['uploaded_player_count']=video.count()
                    page.locator('#clip-start').fill('1') if page.locator('#clip-start').count() else None
            if route not in ('/presets','/studio') and width in (390,1440) and height>=740:
                page.screenshot(path=str(args.out/f'{route[1:]}-{width}x{height}.png'))
            row['palette'] = verify_palette(page)
            rows.append(row)
            (args.out/'measurements.json').write_text(json.dumps({'fixture':True,'browser':browser.version,'rows':rows,'failures':failures,'page_errors':errors},ensure_ascii=False,indent=2))
        context.close()
    browser.close()
server.shutdown()
print(json.dumps({'rows':len(rows),'failures':failures,'page_errors':errors},ensure_ascii=False,indent=2))
assert not failures and not errors
