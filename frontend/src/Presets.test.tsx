// @vitest-environment jsdom
// Fixture-backed App integration: these are not live-server or renderer claims.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from './App';
import { session } from './api';
import { StoreProvider, useStore } from './store';
import { PresetEditorProvider, usePresetEditor } from './preset-editor';
import { Router } from './router';
import { SHORTS_STARTERS } from './shorts-starters';
import { Settings } from './Settings';
import type { Asset, Bootstrap, Job, Preset } from './types';

const clean: Preset = { id: 'clean', name: '깔끔한 기본', description: '기본 fixture', background: '#f2f4f8', title_color: '#223344', caption_color: '#ffffff', accent: '#446699', caption_y: 0.78, font_size: 36, fit: 'contain' };
const focus: Preset = { ...clean, id: 'focus', name: '집중 스타일', description: '집중 fixture', background: '#111827' };
const note: Preset = { ...clean, id: 'note', name: '노트 스타일', description: '노트 fixture' };
const custom: Preset = { ...clean, id: 'a'.repeat(32), name: '저장된 내 스타일', description: '사용자 fixture', accent: '#123456' };
const createdId = 'b'.repeat(32);
const asset: Asset = { id: '1'.repeat(32), name: 'fixture-source.mp4', duration: 7, width: 1280, height: 720, has_audio: false, size: 10000, url: `/api/media/${'1'.repeat(32)}` };
const completed: Job = { id: '2'.repeat(32), status: 'completed', progress: 100, message: 'fixture 완료', error: null, result: { video_file: 'video.mp4', subtitles_file: 'subtitles.srt', capcut_folder: 'capcut', duration: 7, width: 720, height: 1280, timing_mode: 'estimated', warnings: [] }, downloads: { video: `/api/jobs/${'2'.repeat(32)}/files/video.mp4`, subtitles: `/api/jobs/${'2'.repeat(32)}/files/subtitles.srt`, capcut: `/api/jobs/${'2'.repeat(32)}/files/capcut.zip` }, created_at: '2026-01-01T00:00:00Z', title: '유지할 기존 제작 기록', asset_id: asset.id };
type Call = { path: string; method: string; body: unknown };
let calls: Call[];
let presets: Preset[];
let jobs: Job[];
let intercept: ((call: Call) => Response | Promise<Response> | undefined) | undefined;
const reply = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
const payload = ({ id: _id, ...fields }: Preset) => ({ ...fields, caption_style: fields.caption_style ?? 'box', title_style: fields.title_style ?? 'banner' });
const mutations = () => calls.filter(call => call.path.startsWith('/api/presets') && call.method !== 'GET');
const bootstrapFixture = (): Bootstrap => ({ app_name: '클립작업실', version: '0.0.0-preset-fixture', platform: 'Linux', ffmpeg_ready: true, capcut_detected: false, capcut_dir: null, voices: [], presets, library: [], projects: jobs, limits: { upload_mb: 300, max_seconds: 180 }, notice: 'fixture only' });
function InitializeProbe() {
  const store = useStore();
  const editor = usePresetEditor();
  return <><button onClick={() => void store.initialize(true)}>initialize fixture</button>
    <button onClick={() => editor.change('name', 'initialize 경쟁 저장')}>edit fixture</button>
    <button onClick={() => void editor.save()}>save fixture</button>
    <output data-testid="store-presets">{JSON.stringify(store.boot?.presets)}</output>
    <output data-testid="store-draft">{store.draft.preset_id}</output>
    <output data-testid="store-health">{String(store.boot?.ffmpeg_ready)}</output>
    <output data-testid="store-loading">{String(store.bootLoading)}</output>
    <output data-testid="editor-name">{editor.edit?.name}</output></>;
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(done => { resolve = done; });
  return { promise, resolve };
}
beforeEach(async () => {
  calls = []; presets = [clean, focus, note, custom].map(item => ({ ...item })); jobs = [completed]; intercept = undefined;
  window.history.replaceState(null, '', '/presets');
  vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() })));
  vi.stubGlobal('scrollTo', vi.fn());
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => undefined);
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(() => Promise.resolve());
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    const call: Call = { path, method: init?.method || 'GET', body: typeof init?.body === 'string' ? JSON.parse(init.body) : init?.body };
    calls.push(call);
    const intercepted = intercept?.(call);
    if (intercepted !== undefined) return intercepted;
    if (path === '/api/chat/status') return reply({ enabled: false, provider: '', model: '', limits: {global_requests_per_day:100,session_requests_per_day:20,ip_requests_per_day:30,max_message_chars:3000,max_attachments:2}, remaining:{global_requests:0,session_requests:0}, privacy_notice:'synthetic disabled baseline' });
    if (path.startsWith('/api/chat/conversations?')) return reply({items:[]});
    if (path === '/api/session') return reply({ token: 'preset-fixture-not-a-real-secret' });
    if (path === '/api/bootstrap') {
      return reply(bootstrapFixture());
    }
    if (path === '/api/presets' && call.method === 'GET') return reply({ items: presets });
    if (path === '/api/presets' && call.method === 'POST') {
      const saved = { ...(call.body as Omit<Preset, 'id'>), id: createdId };
      presets = [...presets, saved]; return reply(saved);
    }
    if (path === `/api/presets/${custom.id}` && call.method === 'PUT') {
      const saved = { ...(call.body as Omit<Preset, 'id'>), id: custom.id };
      presets = presets.map(item => item.id === custom.id ? saved : item); return reply(saved);
    }
    if (path === `/api/presets/${custom.id}` && call.method === 'DELETE') {
      presets = presets.filter(item => item.id !== custom.id); return reply({ ok: true });
    }
    if (path === '/api/library') return reply({ items: [] });
    if (path === '/api/projects') return reply({ items: jobs });
    if (path === '/api/media/demo') return reply(asset);
    if (path === '/api/jobs' && call.method === 'POST') return reply({ id: completed.id, status: 'queued', progress: 0, message: 'fixture 대기' });
    if (path === `/api/jobs/${completed.id}`) return reply(completed);
    throw new Error(`Unexpected preset fixture request: ${call.method} ${path}`);
  }));
  await session(true);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });
function workspace() {
  const section = document.querySelector<HTMLElement>('main > section:not([hidden])');
  if (!section) throw new Error('Expected a visible workspace');
  // Legacy manual journeys enter the now-secondary editor through its real control.
  const manual = within(section).queryByRole('button', { name: '직접 조정' }); if (manual) fireEvent.click(manual);
  return within(section);
}
async function ready(path = '/presets') {
  window.history.replaceState(null, '', path);
  render(<App />);
  await screen.findByRole('link', { name: '클립작업실 홈 · 프리셋' });
  await waitFor(() => expect(screen.queryByText('작업실을 준비하고 있습니다')).toBeNull());
  if (path === '/presets' || path === '/') await within(document.querySelector('main > section:not([hidden])') as HTMLElement).findByLabelText('프리셋 이름');
  workspace();
  return userEvent.setup();
}
type User = ReturnType<typeof userEvent.setup>;
async function navigate(user: User, name: string) {
  await user.click(within(screen.getByRole('navigation')).getByRole('link', { name }));
  workspace();
}
async function select(user: User, preset: Preset) {
  await user.click(screen.getByRole('button', { name: `${preset.name} 프리셋 열기` }));
}
function field(name: string) { return workspace().getByLabelText(name, { exact: true }) as HTMLInputElement; }
function change(name: string, value: string) { fireEvent.change(field(name), { target: { value } }); }
const apply = () => workspace().getByRole('button', { name: /^(이 스타일로 영상 만들기|저장하고 적용|저장 확인 중…)/ }) as HTMLButtonElement;
async function save(user: User, name = '프리셋 저장') { await user.click(workspace().getByRole('button', { name })); }
async function expectSaved(name: string) {
  await waitFor(() => expect(apply().disabled).toBe(false));
  expect(screen.getByRole('button', { name: `${name} 프리셋 열기` })).toBeTruthy();
  expect(calls.some(call => call.path === '/api/presets' && call.method === 'GET')).toBe(true);
}

describe('Shorts chooser (synthetic API integration)', () => {
  it.each(SHORTS_STARTERS)('chooses $key without saving, preserves content, verifies save/apply and reload', async ({preset}) => {
    const user = await ready('/studio');
    await user.click(workspace().getByRole('button', { name: '기능 확인용 예제' }));
    await screen.findByText('기능 확인용 예제를 생성했습니다.');
    change('화면에 표시할 제목 선택', '보존할 제목');
    change('대본 · 자막', '보존할 대본');
    await navigate(user, '프리셋 작업실');
    await user.click(screen.getByRole('button', { name: '쇼츠 스타일 고르기' }));
    const chooser = within(screen.getByRole('dialog', { name: '쇼츠 스타일 고르기' }));
    expect(chooser.getAllByRole('button', { name: / 선택$/ })).toHaveLength(6);
    await user.click(chooser.getByRole('button', { name: `${preset.name} 선택` }));
    expect(mutations()).toEqual([]);
    expect(field('프리셋 이름').value).toBe(preset.name);
    expect(field('자막 표시 방식').value).toBe(preset.caption_style);
    expect(field('제목 표시 방식').value).toBe(preset.title_style);
    expect(workspace().getByRole('button', { name: '미리보기 접기' })).toBeTruthy();
    const frame = document.querySelector('.preset-preview-frame')!;
    expect(frame.getAttribute('data-caption-style')).toBe(preset.caption_style);
    expect(frame.querySelector('.preview-title')?.textContent ?? null).toBe(preset.title_style === 'hidden' ? null : '보존할 제목');
    await user.click(apply());
    await waitFor(() => expect(window.location.pathname).toBe('/studio'));
    expect(mutations()).toEqual([{path:'/api/presets',method:'POST',body:payload(preset)}]);
    expect(field('화면에 표시할 제목 선택').value).toBe('보존할 제목');
    expect(field('대본 · 자막').value).toBe('보존할 대본');
    expect(workspace().getByLabelText('선택한 원본 영상 재생').getAttribute('src')).toBe(asset.url);
    expect(presets.slice(0,4)).toEqual([clean,focus,note,custom]);
    expect(jobs).toEqual([completed]);
    cleanup(); await ready(); await select(user, presets.find(p => p.id === createdId)!);
    expect(field('자막 표시 방식').value).toBe(preset.caption_style);
    expect(field('제목 표시 방식').value).toBe(preset.title_style);
    expect(mutations()).toHaveLength(1);
  });
  it('retains the acknowledged ID but refuses an old server that drops the requested modes', async () => {
    const user=await ready(); const wanted=SHORTS_STARTERS[1].preset;
    await user.click(screen.getByRole('button',{name:'쇼츠 스타일 고르기'}));
    await user.click(screen.getByRole('button',{name:`${wanted.name} 선택`}));
    intercept=call => {
      if(call.path==='/api/presets' && call.method==='POST') {
        const {caption_style:_c,title_style:_t,...legacyBody}=call.body as Preset;
        const lost={...legacyBody,id:createdId};presets.push(lost);return reply(lost);
      }
      return undefined;
    };
    await user.click(apply()); await workspace().findByRole('alert');
    expect(window.location.pathname).toBe('/presets');
    expect(field('자막 표시 방식').value).toBe('outline');
    expect(field('제목 표시 방식').value).toBe('hidden');
    expect(mutations()).toHaveLength(1);
    presets=presets.map(p=>p.id===createdId?{...wanted,id:createdId}:p);
    intercept=undefined;await save(user);await expectSaved(wanted.name);
    expect(mutations()).toHaveLength(1);
  });
  it('guards replacing dirty and acknowledged-but-unverified styles and retries GET only', async () => {
    const user = await ready(); change('프리셋 이름', '버리지 않을 편집');
    const choose = async () => {
      await user.click(screen.getByRole('button', {name:'쇼츠 스타일 고르기'}));
      await user.click(screen.getByRole('button', {name:`${SHORTS_STARTERS[1].preset.name} 선택`}));
    };
    await choose();
    await user.click(within(screen.getByRole('dialog')).getByRole('button', {name:'계속 편집'}));
    expect(field('프리셋 이름').value).toBe('버리지 않을 편집');
    await choose();
    await user.click(within(screen.getByRole('dialog')).getByRole('button', {name:'변경 버리고 이동'}));
    intercept = call => call.path === '/api/presets' && call.method === 'GET' ? reply({items:presets.map(p => ({...p,caption_style:'box',title_style:'banner'}))}) : undefined;
    await save(user); await workspace().findByRole('alert');
    expect(mutations()).toHaveLength(1);
    await choose();
    await user.click(within(screen.getByRole('dialog')).getByRole('button', {name:'계속 편집'}));
    expect(field('자막 표시 방식').value).toBe('outline');
    intercept=undefined; await save(user); await expectSaved(SHORTS_STARTERS[1].preset.name);
    expect(mutations()).toHaveLength(1);
  });
});

describe('preset management through App (fixture-backed integration)', () => {
  it.each(['DELETE', 'PUT', 'POST'])('keeps verified %s after a delayed diagnostics bootstrap', async method => {
    const user = await ready('/settings');
    const delayed = deferred<Response>();
    const stale = reply({ ...bootstrapFixture(), ffmpeg_ready: false });
    intercept = call => call.path === '/api/bootstrap' ? delayed.promise : undefined;
    await user.click(workspace().getByRole('button', { name: '다시 확인' }));
    await waitFor(() => expect(calls.filter(call => call.path === '/api/bootstrap')).toHaveLength(2));
    await navigate(user, '프리셋 작업실');
    await select(user, custom);
    if (method === 'DELETE') {
      await user.click(workspace().getByRole('button', { name: '프리셋 삭제' }));
      await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: '삭제 확인' }));
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
      expect(screen.queryByRole('button', { name: `${custom.name} 프리셋 열기` })).toBeNull();
    } else {
      if (method === 'POST') await user.click(screen.getByRole('button', { name: '프리셋 추가' }));
      change('프리셋 이름', '경쟁 이후 저장한 스타일'); change('프리셋 자막 크기', '54');
      await save(user); await expectSaved('경쟁 이후 저장한 스타일');
    }
    const verified = JSON.parse(JSON.stringify(presets)) as Preset[];
    await act(async () => { delayed.resolve(stale); });
    // The response really completed: health refresh still works, only stale presets must lose.
    await navigate(user, '설정');
    expect(workspace().getByText('준비되지 않음')).toBeTruthy();
    await navigate(user, '프리셋 작업실');
    expect(presets).toEqual(verified);
    expect(mutations()).toHaveLength(1);
    expect(mutations()[0].method).toBe(method);
    if (method === 'DELETE') {
      expect(screen.queryByRole('button', { name: `${custom.name} 프리셋 열기` })).toBeNull();
      expect(field('프리셋 이름').value).toBe(clean.name);
    } else {
      expect(screen.getByRole('button', { name: '경쟁 이후 저장한 스타일 프리셋 열기' })).toBeTruthy();
      await select(user, clean);
      await select(user, verified.find(item => item.name === '경쟁 이후 저장한 스타일')!);
      expect(field('프리셋 자막 크기').value).toBe('54');
      expect(apply().disabled).toBe(false);
      await user.click(apply());
      expect(within(workspace().getByRole('group', { name: '영상 스타일 프리셋' })).getByRole('button', { pressed: true }).textContent).toContain('경쟁 이후 저장한 스타일');
    }
  });

  it('keeps a Studio-created preset after a delayed diagnostics bootstrap', async () => {
    const user = await ready('/settings');
    const delayed = deferred<Response>();
    const stale = reply(bootstrapFixture());
    intercept = call => call.path === '/api/bootstrap' ? delayed.promise : undefined;
    await user.click(workspace().getByRole('button', { name: '다시 확인' }));
    await waitFor(() => expect(calls.filter(call => call.path === '/api/bootstrap')).toHaveLength(2));
    await navigate(user, '영상 제작');
    await user.click(workspace().getByText('스타일 세부 조정'));
    fireEvent.change(workspace().getByLabelText('배경 색상'), { target: { value: '#abcdef' } });
    await user.click(workspace().getByRole('button', { name: '새 프리셋으로 저장' }));
    const dialog = within(screen.getByRole('dialog', { name: '새 프리셋 저장' }));
    fireEvent.change(dialog.getByLabelText('프리셋 이름'), { target: { value: '제작 화면에서 저장' } });
    await user.click(dialog.getByRole('button', { name: '저장하고 선택' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await act(async () => { delayed.resolve(stale); });
    const selected = within(workspace().getByRole('group', { name: '영상 스타일 프리셋' })).getByRole('button', { pressed: true });
    expect(selected.textContent).toContain('제작 화면에서 저장');
    expect(screen.getByRole('button', { name: '제작 화면에서 저장 프리셋 열기' })).toBeTruthy();
    expect(mutations()).toHaveLength(1);
  });

  it('accepts a fresh diagnostics collection after an earlier local write', async () => {
    const user = await ready();
    change('프리셋 이름', '먼저 저장'); await save(user, '복사본 저장'); await expectSaved('먼저 저장');
    // A later read is not permanently invalidated by the prior local write.
    presets = presets.map(item => item.id === custom.id ? { ...item, name: '나중 서버 목록' } : item);
    await navigate(user, '설정');
    await user.click(workspace().getByRole('button', { name: '다시 확인' }));
    await screen.findByText('연결 상태를 다시 확인했습니다.');
    expect(screen.getByRole('button', { name: '나중 서버 목록 프리셋 열기' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '먼저 저장 프리셋 열기' })).toBeTruthy();
  });

  it('keeps a verified creation after an older initialize bootstrap without discarding first initialization', async () => {
    render(<Router><StoreProvider><PresetEditorProvider><InitializeProbe /></PresetEditorProvider></StoreProvider></Router>);
    await waitFor(() => expect(screen.getByTestId('editor-name').textContent).toBe(clean.name));
    expect(JSON.parse(screen.getByTestId('store-presets').textContent!)).toEqual(presets);
    expect(screen.getByTestId('store-draft').textContent).toBe(clean.id);
    const user = userEvent.setup();
    const delayed = deferred<Response>();
    const stale = reply({ ...bootstrapFixture(), ffmpeg_ready: false });
    intercept = call => call.path === '/api/bootstrap' ? delayed.promise : undefined;
    await user.click(screen.getByRole('button', { name: 'initialize fixture' }));
    await waitFor(() => expect(calls.filter(call => call.path === '/api/bootstrap')).toHaveLength(2));
    await user.click(screen.getByRole('button', { name: 'edit fixture' }));
    await user.click(screen.getByRole('button', { name: 'save fixture' }));
    await waitFor(() => expect(JSON.parse(screen.getByTestId('store-presets').textContent!)).toHaveLength(5));
    const verified = JSON.parse(JSON.stringify(presets));
    await act(async () => { delayed.resolve(stale); });
    expect(screen.getByTestId('store-health').textContent).toBe('false');
    expect(screen.getByTestId('store-loading').textContent).toBe('false');
    expect(JSON.parse(screen.getByTestId('store-presets').textContent!)).toEqual(verified);
    expect(mutations()).toHaveLength(1);
  });

  it('does not overwrite newer diagnostics with an older initialize response', async () => {
    render(<Router><StoreProvider><PresetEditorProvider><InitializeProbe /><Settings /></PresetEditorProvider></StoreProvider></Router>);
    await waitFor(() => expect(screen.getByTestId('editor-name').textContent).toBe(clean.name));
    const user = userEvent.setup();
    const delayed = deferred<Response>();
    const stale = reply({ ...bootstrapFixture(), ffmpeg_ready: false });
    intercept = call => call.path === '/api/bootstrap' ? delayed.promise : undefined;
    await user.click(screen.getByRole('button', { name: 'initialize fixture' }));
    await waitFor(() => expect(calls.filter(call => call.path === '/api/bootstrap')).toHaveLength(2));
    intercept = undefined;
    presets = presets.filter(item => item.id !== custom.id);
    await user.click(screen.getByRole('button', { name: '다시 확인' }));
    await waitFor(() => expect(JSON.parse(screen.getByTestId('store-presets').textContent!)).toEqual(presets));
    await act(async () => { delayed.resolve(stale); });
    expect(JSON.parse(screen.getByTestId('store-presets').textContent!)).toEqual(presets);
    expect(screen.getByTestId('store-health').textContent).toBe('true');
    expect(screen.getByTestId('store-loading').textContent).toBe('false');
    expect(mutations()).toHaveLength(0);
  });

  it('lands at the preset workspace and keeps all built-ins immutable', async () => {
    const user = await ready('/');
    expect(window.location.pathname).toBe('/presets');
    expect(workspace().getByRole('heading', { level: 1, name: '프리셋 작업실' })).toBeTruthy();
    for (const builtin of [clean, focus, note]) {
      await select(user, builtin);
      expect(field('프리셋 이름').value).toBe(builtin.name);
      expect(workspace().getByRole('button', { name: '복사본 저장' })).toBeTruthy();
      expect(workspace().queryByRole('button', { name: '프리셋 삭제' })).toBeNull();
    }
    expect(mutations()).toEqual([]);
  });

  it('creates a preset with every edited field, no client id, and verifies the saved collection', async () => {
    const user = await ready();
    await user.click(screen.getByRole('button', { name: '프리셋 추가' }));
    change('프리셋 이름', '새로운 테스트 스타일'); change('프리셋 설명', '직접 작성한 설명');
    change('프리셋 배경 색상', '#abcdef'); change('프리셋 제목 색상', '#112233');
    change('프리셋 자막 색상', '#ddeeff'); change('프리셋 강조 색상', '#445566');
    change('프리셋 자막 크기', '42'); change('프리셋 자막 위치', '0.65');
    await user.selectOptions(field('프리셋 원본 배치'), 'cover');
    expect(apply().textContent).toContain('저장하고 적용');
    await save(user);
    await expectSaved('새로운 테스트 스타일');
    expect(mutations()).toEqual([{ path: '/api/presets', method: 'POST', body: { name: '새로운 테스트 스타일', description: '직접 작성한 설명', background: '#abcdef', title_color: '#112233', caption_color: '#ddeeff', accent: '#445566', caption_y: 0.65, font_size: 42, fit: 'cover', caption_style: 'box', title_style: 'banner' } }]);
    expect(presets.find(item => item.id === createdId)?.name).toBe('새로운 테스트 스타일');
  });

  it('saves edits to a built-in as a new copy without overwriting the built-in', async () => {
    const user = await ready();
    change('프리셋 이름', '기본 복사본'); change('프리셋 배경 색상', '#abcdef');
    await save(user, '복사본 저장');
    await expectSaved('기본 복사본');
    expect(mutations()).toEqual([{ path: '/api/presets', method: 'POST', body: { ...payload(clean), name: '기본 복사본', background: '#abcdef' } }]);
    expect(presets.find(item => item.id === clean.id)).toEqual(clean);
    expect(screen.getByRole('button', { name: `${clean.name} 프리셋 열기` })).toBeTruthy();
  });

  it('updates an existing custom id with PUT and does not create a duplicate', async () => {
    const user = await ready(); await select(user, custom);
    change('프리셋 이름', '수정한 내 스타일'); change('프리셋 설명', '수정한 설명');
    change('프리셋 자막 크기', '48');
    expect(apply().textContent).toContain('저장하고 적용');
    await save(user); await expectSaved('수정한 내 스타일');
    expect(mutations()).toEqual([{ path: `/api/presets/${custom.id}`, method: 'PUT', body: { ...payload(custom), name: '수정한 내 스타일', description: '수정한 설명', font_size: 48 } }]);
    expect(presets).toHaveLength(4);
    expect(screen.queryByRole('button', { name: `${custom.name} 프리셋 열기` })).toBeNull();
  });

  it('duplicates a custom preset into a new unsaved copy and POSTs rather than PUTs', async () => {
    const user = await ready(); await select(user, custom);
    await user.click(workspace().getByRole('button', { name: '복제해서 편집' }));
    expect(apply().textContent).toContain('저장하고 적용'); expect(mutations()).toEqual([]);
    change('프리셋 이름', '별도 복제 스타일');
    await save(user); await expectSaved('별도 복제 스타일');
    expect(mutations()).toEqual([{ path: '/api/presets', method: 'POST', body: { ...payload(custom), name: '별도 복제 스타일' } }]);
    expect(presets.find(item => item.id === custom.id)).toEqual(custom);
  });

  it('applies a saved preset while preserving the existing asset, title and script in the submitted job', async () => {
    const user = await ready('/studio');
    await user.click(workspace().getByRole('button', { name: '기능 확인용 예제' }));
    await screen.findByText('기능 확인용 예제를 생성했습니다.');
    await user.type(workspace().getByLabelText(/화면에 표시할 제목/), '보존할 제목');
    await user.type(workspace().getByLabelText('대본 · 자막'), '보존할 대본');
    await navigate(user, '프리셋 작업실'); await select(user, custom);
    await user.click(apply());
    expect(window.location.pathname).toBe('/studio');
    expect((workspace().getByLabelText(/화면에 표시할 제목/) as HTMLInputElement).value).toBe('보존할 제목');
    expect((workspace().getByLabelText('대본 · 자막') as HTMLTextAreaElement).value).toBe('보존할 대본');
    expect(workspace().getByLabelText('선택한 원본 영상 재생').getAttribute('src')).toBe(asset.url);
    await user.click(workspace().getByRole('button', { name: '영상 만들기' }));
    await waitFor(() => expect(calls.find(call => call.path === '/api/jobs' && call.method === 'POST')?.body).toMatchObject({ asset_id: asset.id, title: '보존할 제목', script: '보존할 대본', preset_id: custom.id }));
    expect(mutations()).toEqual([]);
  });

  it('preserves unsaved edits across routes and requires explicit discard before switching presets', async () => {
    const user = await ready(); change('프리셋 이름', '아직 저장하지 않은 이름');
    await navigate(user, '영상 제작'); await navigate(user, '프리셋 작업실');
    expect(field('프리셋 이름').value).toBe('아직 저장하지 않은 이름');
    await select(user, focus);
    let dialog = screen.getByRole('dialog', { name: '저장하지 않은 변경이 있습니다' });
    await user.click(within(dialog).getByRole('button', { name: '계속 편집' }));
    expect(field('프리셋 이름').value).toBe('아직 저장하지 않은 이름');
    expect(apply().textContent).toContain('저장하고 적용');
    await select(user, focus);
    dialog = screen.getByRole('dialog', { name: '저장하지 않은 변경이 있습니다' });
    await user.click(within(dialog).getByRole('button', { name: '변경 버리고 이동' }));
    expect(field('프리셋 이름').value).toBe(focus.name);
    expect(apply().disabled).toBe(false); expect(mutations()).toEqual([]);
  });

  it.each(['프리셋 추가', '복제해서 편집'])('protects dirty edits when choosing %s', async action => {
    const user = await ready(); change('프리셋 설명', '유지할 미저장 설명');
    await user.click(screen.getByRole('button', { name: action }));
    const dialog = screen.getByRole('dialog', { name: '저장하지 않은 변경이 있습니다' });
    await user.click(within(dialog).getByRole('button', { name: '계속 편집' }));
    expect(field('프리셋 설명').value).toBe('유지할 미저장 설명'); expect(mutations()).toEqual([]);
  });

  it.each(['POST', 'PUT'])('keeps edits and shows a failed %s without success or readback', async method => {
    const user = await ready(); if (method === 'PUT') await select(user, custom);
    change('프리셋 이름', '실패해도 남을 이름');
    intercept = call => call.method === method && call.path.startsWith('/api/presets') ? reply({ detail: '프리셋 fixture 저장 실패' }, 503) : undefined;
    await save(user, method === 'POST' ? '복사본 저장' : '프리셋 저장');
    expect((await workspace().findByRole('alert')).textContent).toContain('프리셋 fixture 저장 실패');
    expect(field('프리셋 이름').value).toBe('실패해도 남을 이름'); expect(apply().textContent).toContain('저장하고 적용');
    expect(document.querySelector('.toast[role="status"]')).toBeNull();
    expect(calls.filter(call => call.path === '/api/presets' && call.method === 'GET')).toHaveLength(0);
    expect(presets).toHaveLength(4);
  });

  it('waits for the save readback before enabling apply or announcing success and blocks duplicate saves', async () => {
    const user = await ready(); await select(user, custom);
    change('프리셋 이름', '읽기 확인 대기');
    const readback = deferred<Response>();
    intercept = call => call.path === '/api/presets' && call.method === 'GET' ? readback.promise : undefined;
    await save(user);
    await waitFor(() => expect(calls.some(call => call.path === '/api/presets' && call.method === 'GET')).toBe(true));
    expect(apply().disabled).toBe(true); expect(document.querySelector('.toast[role="status"]')).toBeNull();
    expect(field('프리셋 이름').disabled).toBe(true);
    const pendingSave = workspace().getByRole('button', { name: '프리셋 저장' }) as HTMLButtonElement;
    expect(pendingSave.disabled).toBe(true); await user.click(pendingSave);
    expect(mutations()).toHaveLength(1);
    await act(async () => { readback.resolve(reply({ items: presets })); });
    await expectSaved('읽기 확인 대기'); await waitFor(() => expect(document.querySelector('.toast[role="status"]')).toBeTruthy());
  });

  it.each(['http-failure', 'missing-item', 'stale-fields'])('does not claim a verified save when readback is %s', async mode => {
    const user = await ready(); await select(user, custom); change('프리셋 이름', '검증 전 수정');
    intercept = call => call.path === '/api/presets' && call.method === 'GET'
      ? mode === 'http-failure' ? reply({ detail: '목록 fixture 조회 실패' }, 502)
        : reply({ items: mode === 'missing-item' ? [clean, focus, note] : [clean, focus, note, custom] })
      : undefined;
    await save(user);
    expect(await workspace().findByRole('alert')).toBeTruthy();
    expect(field('프리셋 이름').value).toBe('검증 전 수정'); expect(apply().textContent).toContain('저장하고 적용');
    expect(document.querySelector('.toast[role="status"]')).toBeNull();
    expect(screen.queryByRole('button', { name: '검증 전 수정 프리셋 열기' })).toBeNull();
  });

  it('confirms deletion, verifies removal, resets the selected draft and leaves completed jobs intact', async () => {
    const user = await ready(); await select(user, custom); await user.click(apply());
    await navigate(user, '프리셋 작업실');
    await user.click(workspace().getByRole('button', { name: '프리셋 삭제' }));
    let dialog = screen.getByRole('dialog', { name: '프리셋을 삭제할까요?' });
    expect(mutations()).toEqual([]);
    await user.click(within(dialog).getByRole('button', { name: '취소' }));
    expect(screen.getByRole('button', { name: `${custom.name} 프리셋 열기` })).toBeTruthy();
    await user.click(workspace().getByRole('button', { name: '프리셋 삭제' }));
    dialog = screen.getByRole('dialog', { name: '프리셋을 삭제할까요?' });
    await user.click(within(dialog).getByRole('button', { name: '삭제 확인' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(screen.queryByRole('button', { name: `${custom.name} 프리셋 열기` })).toBeNull();
    expect(mutations()).toEqual([{ path: `/api/presets/${custom.id}`, method: 'DELETE', body: undefined }]);
    expect(calls.some(call => call.path === '/api/presets' && call.method === 'GET')).toBe(true);
    expect(field('프리셋 이름').value).toBe(clean.name);
    await navigate(user, '영상 제작');
    const options = workspace().getByRole('group', { name: '영상 스타일 프리셋' });
    expect(within(options).getByRole('button', { pressed: true }).textContent).toContain(clean.name);
    await navigate(user, '제작 기록');
    expect(workspace().getByRole('heading', { name: completed.title })).toBeTruthy();
    expect(workspace().getByRole('link', { name: 'MP4 다운로드' }).getAttribute('href')).toBe(completed.downloads!.video);
    expect(jobs).toEqual([completed]);
    expect(calls.some(call => call.method === 'DELETE' && !call.path.startsWith('/api/presets/'))).toBe(false);
  });

  it('keeps the deletion dialog locked through readback and only then removes the item', async () => {
    const user = await ready(); await select(user, custom);
    await user.click(workspace().getByRole('button', { name: '프리셋 삭제' }));
    const dialog = screen.getByRole('dialog', { name: '프리셋을 삭제할까요?' });
    const readback = deferred<Response>();
    intercept = call => call.path === '/api/presets' && call.method === 'GET' ? readback.promise : undefined;
    await user.click(within(dialog).getByRole('button', { name: '삭제 확인' }));
    await waitFor(() => expect(calls.some(call => call.path === '/api/presets' && call.method === 'GET')).toBe(true));
    expect(document.querySelector('.toast[role="status"]')).toBeNull();
    expect((within(dialog).getByRole('button', { name: '취소' }) as HTMLButtonElement).disabled).toBe(true);
    expect((within(dialog).getByRole('button', { name: '대화상자 닫기' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent(dialog, new Event('cancel', { bubbles: false, cancelable: true }));
    expect(screen.getByRole('dialog', { name: '프리셋을 삭제할까요?' })).toBe(dialog);
    await act(async () => { readback.resolve(reply({ items: presets })); });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(screen.queryByRole('button', { name: `${custom.name} 프리셋 열기` })).toBeNull();
    expect(mutations()).toHaveLength(1);
  });

  it.each(['delete-failure', 'false-ok', 'readback-failure', 'still-present'])('does not report deletion success for %s', async mode => {
    const user = await ready(); await select(user, custom);
    intercept = call => {
      if (call.method === 'DELETE' && mode === 'delete-failure') return reply({ detail: 'fixture 삭제 실패' }, 500);
      if (call.method === 'DELETE' && mode === 'false-ok') return reply({ ok: false });
      if (call.path === '/api/presets' && call.method === 'GET' && mode === 'readback-failure') return reply({ detail: 'fixture 삭제 조회 실패' }, 502);
      if (call.path === '/api/presets' && call.method === 'GET' && mode === 'still-present') return reply({ items: [clean, focus, note, custom] });
      return undefined;
    };
    await user.click(workspace().getByRole('button', { name: '프리셋 삭제' }));
    const dialog = screen.getByRole('dialog', { name: '프리셋을 삭제할까요?' });
    await user.click(within(dialog).getByRole('button', { name: '삭제 확인' }));
    expect(await within(dialog).findByRole('alert')).toBeTruthy();
    expect(document.querySelector('.toast[role="status"]')).toBeNull();
    expect(field('프리셋 이름').value).toBe(custom.name);
    expect(screen.getByRole('button', { name: `${custom.name} 프리셋 열기` })).toBeTruthy();
    expect((within(dialog).getByRole('button', { name: '취소' }) as HTMLButtonElement).disabled).toBe(false);
    expect(jobs).toEqual([completed]);
  });

  it('retries only GET after an acknowledged creation with failed readback', async () => {
    const user = await ready(); change('프리셋 이름', '중복 없이 확인');
    intercept = call => call.path === '/api/presets' && call.method === 'GET' ? reply({ detail: 'readback failed' }, 502) : undefined;
    await save(user, '복사본 저장'); await workspace().findByRole('alert');
    expect(apply().textContent).toContain('저장하고 적용'); expect(mutations()).toHaveLength(1);
    intercept = undefined;
    await save(user); await expectSaved('중복 없이 확인');
    expect(mutations()).toHaveLength(1);
    cleanup(); await ready();
    await select(user, presets.find(item => item.id === createdId)!);
    expect(field('프리셋 이름').value).toBe('중복 없이 확인');
    expect(apply().disabled).toBe(false);
  });

  it('retries only GET after an acknowledged deletion with failed readback', async () => {
    const user = await ready(); await select(user, custom);
    intercept = call => call.path === '/api/presets' && call.method === 'GET' ? reply({ detail: 'readback failed' }, 502) : undefined;
    await user.click(workspace().getByRole('button', { name: '프리셋 삭제' }));
    const dialog = screen.getByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: '삭제 확인' }));
    await within(dialog).findByRole('alert');
    expect(mutations()).toHaveLength(1);
    intercept = undefined;
    await user.click(within(dialog).getByRole('button', { name: '삭제 확인' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(mutations()).toHaveLength(1);
    expect(screen.queryByRole('button', { name: `${custom.name} 프리셋 열기` })).toBeNull();
  });

  it('updates the mounted Studio style when the selected saved preset changes under the same ID', async () => {
    const user = await ready(); await select(user, custom); await user.click(apply());
    await user.click(workspace().getByText('스타일 세부 조정'));
    expect((workspace().getByLabelText(/자막 크기/) as HTMLInputElement).value).toBe('36');
    await navigate(user, '프리셋 작업실'); change('프리셋 자막 크기', '54');
    await save(user); await expectSaved(custom.name);
    await user.click(apply());
    expect(window.location.pathname).toBe('/studio');
    expect((workspace().getByLabelText(/자막 크기/) as HTMLInputElement).value).toBe('54');
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('does not overwrite dirty Studio style until apply is explicitly confirmed', async () => {
    const user = await ready('/studio');
    await user.type(workspace().getByLabelText('대본 · 자막'), '변경하지 않을 대본');
    await user.click(workspace().getByText('스타일 세부 조정'));
    fireEvent.change(workspace().getByLabelText('배경 색상'), { target: { value: '#aabbcc' } });
    await navigate(user, '프리셋 작업실'); await select(user, custom); await user.click(apply());
    let dialog = screen.getByRole('dialog', { name: '영상 제작의 스타일을 바꿀까요?' });
    await user.click(within(dialog).getByRole('button', { name: '계속 편집' }));
    await navigate(user, '영상 제작');
    expect((workspace().getByLabelText('배경 색상') as HTMLInputElement).value).toBe('#aabbcc');
    await navigate(user, '프리셋 작업실'); await user.click(apply());
    dialog = screen.getByRole('dialog', { name: '영상 제작의 스타일을 바꿀까요?' });
    await user.click(within(dialog).getByRole('button', { name: '프리셋 적용' }));
    expect(window.location.pathname).toBe('/studio');
    expect((workspace().getByLabelText('배경 색상') as HTMLInputElement).value).toBe(custom.background);
    expect((workspace().getByLabelText('대본 · 자막') as HTMLTextAreaElement).value).toBe('변경하지 않을 대본');
  });

  it('rejects a whitespace-only name without making a mutation', async () => {
    const user = await ready(); change('프리셋 이름', '   ');
    await save(user, '복사본 저장');
    expect((await workspace().findByRole('alert')).textContent).toContain('이름을 입력');
    expect(mutations()).toHaveLength(0);
  });
});
