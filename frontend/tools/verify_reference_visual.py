"""Fixture-backed browser layout/interaction checks, NOT backend acceptance.
Requires Playwright and a running Vite dev server. All /api replies are explicit
fixtures; native DOM, CSS, focus, fonts and viewport measurements are real.
"""
import argparse
import ast
import json
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

p = argparse.ArgumentParser()
p.add_argument('--base', default='http://127.0.0.1:5184')
p.add_argument('--chrome', required=True)
p.add_argument('--output', type=Path, required=True)
args = p.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
root = Path(__file__).resolve().parents[2]
tree = ast.parse((root / 'clipworkbench/storage.py').read_text())
presets = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'DEFAULT_PRESETS' for t in n.targets))
receipt = {'synthetic_api_responses': True, 'page_errors': [], 'viewports': [], 'screenshots': [], 'checks': []}

def api(route):
    path = route.request.url.removeprefix(args.base)
    if path == '/api/session': data = {'token': 'fixture-only'}
    elif path == '/api/bootstrap':
        data = {'app_name': '클립작업실', 'version': 'fixture', 'platform': 'Linux', 'deployment_mode': 'web', 'ffmpeg_ready': True, 'presets': presets, 'projects': [], 'library': [], 'voices': [], 'capcut_dir': None, 'capcut_detected': False, 'limits': {'upload_mb': 300, 'max_seconds': 180}, 'notice': 'Fixture-backed visual test'}
    elif path == '/api/presets':
        if route.request.method == 'POST':
            saved = {**route.request.post_data_json, 'id': 'a' * 32}
            presets.append(saved)
            data = saved
        else: data = {'items': presets}
    elif path in ('/api/library', '/api/projects'): data = {'items': []}
    else:
        route.fulfill(status=404, json={'detail': 'No fixture for this path'})
        return
    route.fulfill(json=data)

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=args.chrome, headless=True, args=['--no-sandbox', '--disable-dev-shm-usage'])
    page = browser.new_page(viewport={'width': 1440, 'height': 1000}, locale='ko-KR')
    page.route('**/api/**', api)
    page.on('pageerror', lambda error: receipt['page_errors'].append(str(error)))
    page.goto(args.base + '/presets')
    expect(page.locator('#editor-preset-name')).to_be_visible()
    page.evaluate('document.fonts.ready')
    cdp = page.context.new_cdp_session(page)
    cdp.send('DOM.enable'); cdp.send('CSS.enable')
    root_id = cdp.send('DOM.getDocument')['root']['nodeId']
    node = cdp.send('DOM.querySelector', {'nodeId': root_id, 'selector': '.workspace-heading h1'})['nodeId']
    receipt['fonts'] = cdp.send('CSS.getPlatformFontsForNode', {'nodeId': node})['fonts']
    assert any(font['familyName'].startswith('Noto Sans KR') and font['isCustomFont'] for font in receipt['fonts']), receipt['fonts']
    for width in (1440, 1280, 900, 700, 390, 320):
        page.set_viewport_size({'width': width, 'height': 1000 if width > 700 else 844})
        page.wait_for_timeout(220)  # Let the actual 170 ms drawer transition finish before measuring.
        result = page.evaluate('''() => ({width: innerWidth, scrollWidth: document.documentElement.scrollWidth,
            columns: [...document.querySelectorAll('.sidebar,.preset-editor-column,.preset-preview-column')].map(el => ({class: el.className, x: el.getBoundingClientRect().x, width: el.getBoundingClientRect().width}))})''')
        assert result['scrollWidth'] <= width, result
        receipt['viewports'].append(result)
        path = args.output / f'presets-{width}.png'
        page.screenshot(path=str(path), full_page=True)
        receipt['screenshots'].append(str(path))
    page.set_viewport_size({'width': 390, 'height': 844})
    page.get_by_role('button', name='메뉴 열기').click()
    expect(page.locator('main')).to_have_attribute('inert', '')
    page.get_by_label('프리셋과 제작 기록 검색').fill('집중')
    expect(page.get_by_role('button', name='화면에 집중 프리셋 열기')).to_be_visible()
    expect(page.get_by_role('button', name='깔끔한 설명 프리셋 열기')).to_have_count(0)
    page.keyboard.press('Escape')
    expect(page.get_by_role('button', name='메뉴 열기')).to_be_focused()
    receipt['checks'].append('mobile drawer search, inert main, Escape focus restoration')
    page.set_viewport_size({'width': 1280, 'height': 1000})
    page.get_by_label('프리셋과 제작 기록 검색').fill('')
    page.get_by_label('프리셋 이름', exact=True).fill('시각 검수용 스타일')
    page.get_by_role('button', name='화면에 집중 프리셋 열기').click()
    dialog = page.get_by_role('dialog', name='저장하지 않은 변경이 있습니다')
    expect(dialog).to_be_visible()
    page.get_by_role('button', name='계속 편집').click()
    expect(page.get_by_label('프리셋 이름', exact=True)).to_have_value('시각 검수용 스타일')
    page.get_by_role('button', name='복사본 저장', exact=True).click()
    expect(page.get_by_role('button', name='시각 검수용 스타일 프리셋 열기')).to_be_visible()
    page.get_by_role('button', name='이 프리셋으로 영상 만들기').click()
    expect(page.get_by_role('heading', name='영상 제작', exact=True)).to_be_visible()
    expect(page.locator('.preset-option.selected')).to_contain_text('시각 검수용 스타일')
    receipt['checks'].append('native unsaved dialog, explicit fixture save/readback and apply handoff')
    for width in (1280, 390, 320):
        page.set_viewport_size({'width': width, 'height': 900})
        page.wait_for_timeout(220)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        path = args.output / f'studio-{width}.png'
        page.screenshot(path=str(path), full_page=True)
        receipt['screenshots'].append(str(path))
    assert not receipt['page_errors'], receipt['page_errors']
    browser.close()
(args.output / 'visual-receipt.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
print(json.dumps(receipt, ensure_ascii=False, indent=2))
