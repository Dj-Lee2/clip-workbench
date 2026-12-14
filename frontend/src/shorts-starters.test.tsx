// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { SHORTS_STARTERS, StyleModeControls } from './shorts-starters';
import { presetPayload } from './model';
import { sameContext } from './chat-editor';
import type { ChatContext } from './chat-types';

describe('static Shorts starter contract', () => {
  it('ships six unsaved, genuinely distinct editable recipes, never DB IDs', () => {
    expect(SHORTS_STARTERS.map(s => s.key)).toEqual(['mono-headline','white-dialogue','yellow-impact','minimal-interview','bottom-explainer','center-focus']);
    expect(SHORTS_STARTERS.every(s => s.preset.id === '')).toBe(true);
    expect(new Set(SHORTS_STARTERS.map(({preset:p}) => JSON.stringify([p.fit,p.font_size,p.caption_y,p.caption_style,p.title_style]))).size).toBe(6);
    for (const {preset} of SHORTS_STARTERS) expect(presetPayload(preset)).toMatchObject({ caption_style: preset.caption_style, title_style: preset.title_style });
  });
  it('normalizes absent legacy modes but never changes other context identity', () => {
    const {caption_style: _c, title_style: _t, ...legacy} = SHORTS_STARTERS[0].preset;
    const normalized = {...legacy, caption_style:'box' as const, title_style:'banner' as const};
    expect(presetPayload(legacy)).toEqual(presetPayload(normalized));
    const {id: _id, ...legacyFields} = legacy;
    const old = {preset: legacyFields,title:'보존할 제목',script:'대본',project_name:'기록',start:0,end:null,mute_original:false,asset_id:'a'.repeat(32)} as ChatContext;
    expect(sameContext({...old,preset:presetPayload(normalized)},old)).toBe(true);
    expect(sameContext({...old,preset:presetPayload({...normalized,caption_style:'outline'})},old)).toBe(false);
    expect(sameContext({...old,script:'다른 대본'},old)).toBe(false);
    expect(sameContext({...old,asset_id:'b'.repeat(32)},old)).toBe(false);
    expect(old.preset).not.toHaveProperty('caption_style');
  });
  it('offers all modes manually and discloses hidden titles without clearing content', () => {
    const html=renderToStaticMarkup(<StyleModeControls preset={SHORTS_STARTERS[1].preset} prefix="test" change={() => {}} />);
    for (const value of ['box','outline','plain','banner','hidden']) expect(html).toContain(`value="${value}"`);
    expect(html).toContain('제목은 영상에 표시하지 않습니다.');
  });
});
