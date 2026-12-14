"""Synthetic CSS-state probes on the shipped artifact, not backend acceptance."""

def verify_palette(page):
    """Exercise shared classes in each route; keep fixtures out of app screenshots."""
    result = page.evaluate('''() => {
      const style = el => {const s=getComputedStyle(el); return {color:s.color,background:s.backgroundColor,border:s.borderColor,shadow:s.boxShadow,accent:s.accentColor}};
      return {root:style(document.documentElement), active:Array.from(document.querySelectorAll('.nav-link.active')).map(style),
        panels:Array.from(document.querySelectorAll('.panel,.preset-paper')).map(style),
        links:Array.from(document.querySelectorAll('.workflow-footer a')).map(style)};
    }''')
    assert result['root']['color'] == 'rgb(25, 31, 40)', result
    for item in result['active']:
        assert item['color'] == 'rgb(27, 100, 218)' and item['background'] == 'rgb(232, 243, 255)', item
    for item in result['panels']:
        assert item['background'] == 'rgb(255, 255, 255)' and item['shadow'] in ('rgba(25, 31, 40, 0.03) 0px 2px 4px 0px', 'rgb(229, 232, 235) 0px 4px 0px 0px'), item
    for item in result['links']:
        assert item['color'] == 'rgb(27, 100, 218)', item
    # Check actual visible editable controls, not only decorative panel borders.
    import re
    def contrast(foreground, background):
        def luminance(color):
            channels = [int(v) / 255 for v in re.findall(r'\d+', color)[:3]]
            linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in channels]
            return sum(v * weight for v, weight in zip(linear, [.2126, .7152, .0722]))
        low, high = sorted([luminance(foreground), luminance(background)])
        return (high + .05) / (low + .05)
    result['control_boundaries'] = page.evaluate('''() => Array.from(document.querySelectorAll('input:not([type=range]):not([type=color]):not([type=checkbox]):not([type=file]),select,textarea')).filter(el => el.getBoundingClientRect().width && el.getBoundingClientRect().height && !el.disabled && !el.matches(':focus,:hover')).map(el => {const s=getComputedStyle(el);return {id:el.id,border:s.borderTopColor,background:s.backgroundColor,width:s.borderTopWidth}})''')
    for control in result['control_boundaries']:
        control['contrast'] = contrast(control['border'], control['background'])
        assert control['contrast'] >= 3, control
        assert float(control['width'].removesuffix('px')) > 0, control
    # Explicitly synthetic markup exercises shared class ownership even on empty routes.
    page.evaluate('''() => {
      const host=document.createElement('dialog'); host.id='blue-css-probe'; host.className='modal';
      host.innerHTML='<button class="button primary">Primary probe</button><button class="button danger">Danger probe</button><div class="notice success">Success probe</div><div class="notice error">Error probe</div><span class="status-badge running">Running</span><span class="status-badge completed">Completed</span><span class="status-badge failed">Failed</span><label>Checkbox<input type="checkbox" checked></label><label>Range<input type="range"></label><a href="#blue-css-probe">Probe link</a>';
      document.body.append(host);host.showModal();
    }''')
    def style(selector):
        return page.locator('#blue-css-probe '+selector).evaluate('el=>{const s=getComputedStyle(el);return {color:s.color,background:s.backgroundColor,accent:s.accentColor,outline:s.outlineColor,width:s.outlineWidth,shadow:s.boxShadow}}')
    primary=page.locator('#blue-css-probe .primary')
    page.mouse.move(0,0)
    assert style('.primary')['background']=='rgb(27, 100, 218)'
    assert style('.primary')['color']=='rgb(255, 255, 255)'
    primary.hover()
    assert style('.primary')['background']=='rgb(27, 100, 218)'
    page.mouse.down()
    assert style('.primary')['background']=='rgb(25, 87, 194)'
    page.mouse.up()
    # Genuine keyboard focus, not a programmatic focus-visible assumption.
    page.keyboard.press('Tab');page.keyboard.press('Shift+Tab')
    assert primary.evaluate('el=>el===document.activeElement && el.matches(":focus-visible")')
    assert style('.primary')['outline']=='rgb(27, 100, 218)' and style('.primary')['width']=='3px'
    for selector in ['.success','.running','.completed']:
        assert style(selector)['color']=='rgb(27, 100, 218)', (selector,style(selector))
        assert style(selector)['background']=='rgb(232, 243, 255)', (selector,style(selector))
    assert style('.error')['color']=='rgb(150, 69, 63)'
    assert style('.failed')['color']=='rgb(162, 100, 91)'
    assert style('.danger')['background']=='rgb(168, 81, 73)'
    page.locator('#blue-css-probe .danger').hover()
    assert style('.danger')['background']=='rgb(148, 66, 60)'
    assert style('.danger')['color']=='rgb(255, 255, 255)'
    # Keep danger readable when Space activates it without pointer hover.
    page.mouse.move(0,0)
    page.keyboard.press('Tab')
    danger=page.locator('#blue-css-probe .danger')
    assert danger.evaluate('el=>el===document.activeElement && !el.matches(":hover")')
    page.keyboard.down('Space')
    try:
        page.wait_for_timeout(30)
        assert style('.danger')['background']=='rgb(148, 66, 60)', style('.danger')
        assert style('.danger')['color']=='rgb(255, 255, 255)', style('.danger')
        result['danger_keyboard_active']=style('.danger')
    finally:
        page.keyboard.up('Space')
    assert style('.danger')['background']=='rgb(168, 81, 73)'
    for selector in ['input[type=checkbox]','input[type=range]']:
        assert style(selector)['accent']=='rgb(27, 100, 218)'
    assert style('a')['color']=='rgb(27, 100, 218)'
    # Probe the sidebar add control separately: generic button hover must not bleach it.
    page.evaluate('''() => {const b=document.createElement('button');b.className='button add-button';b.textContent='+';document.querySelector('#blue-css-probe').append(b)}''')
    page.locator('#blue-css-probe .add-button').hover()
    assert style('.add-button')['background']=='rgb(27, 100, 218)'
    assert style('.add-button')['color']=='rgb(255, 255, 255)'
    result['synthetic_states']=['primary','hover','active','keyboard-focus','success','error','danger','danger-hover','danger-keyboard-active','running','completed','failed','checkbox','range','link','dialog']
    page.evaluate('document.querySelector("#blue-css-probe").remove()')
    return result
