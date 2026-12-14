// @vitest-environment jsdom
// Behavioral regressions use explicit in-memory API fixtures, not a backend.
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from './App';
import { session } from './api';
import type { Preset } from './types';
const builtin: Preset = { id: 'clean', name: '기본 fixture', description: '', background: '#eeeeee', title_color: '#222222', caption_color: '#ffffff', accent: '#123456', font_size: 36, caption_y: .78, fit: 'contain' };
const custom = { ...builtin, id: 'a'.repeat(32), name: '저장 fixture' };
let items: Preset[];
let writes: string[];
let writeFailure: boolean;
let readback: (() => Response | Promise<Response>) | undefined;
const reply = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const view = () => { const section = document.querySelector('main > section:not([hidden])') as HTMLElement; const manual = within(section).queryByRole('button', {name:'직접 조정'}); if (manual) fireEvent.click(manual); return within(section); };
const primary = () => view().getByRole('button', { name: /^(저장하고 적용|이 스타일로 영상 만들기|저장 확인 중…)/ });
beforeEach(async () => {
  items = [builtin, custom]; writes = []; readback = undefined; writeFailure = false;
  window.history.replaceState(null, '', '/presets');
  vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() })));
  vi.stubGlobal('scrollTo', vi.fn());
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    const method = init?.method || 'GET';
    if (path === '/api/chat/status') return reply({ enabled: false, provider: '', model: '', limits: {global_requests_per_day:100,session_requests_per_day:20,ip_requests_per_day:30,max_message_chars:3000,max_attachments:2}, remaining:{global_requests:0,session_requests:0}, privacy_notice:'synthetic disabled baseline' });
    if (path.startsWith('/api/chat/conversations?')) return reply({items:[]});
    if (path === '/api/session') return reply({ token: 'uiux-fixture' });
    if (path === '/api/bootstrap') return reply({ app_name: 'fixture', version: 'fixture', deployment_mode: 'web', platform: 'Linux', ffmpeg_ready: true, presets: items, library: [], projects: [], voices: [], limits: { upload_mb: 300, max_seconds: 180 } });
    if (path === '/api/projects' || path === '/api/library') return reply({ items: [] });
    if (path.startsWith('/api/presets') && method !== 'GET') {
      writes.push(method);
      if (writeFailure) return reply({ detail: 'fixture write failed' }, 503);
      const saved = { ...JSON.parse(init!.body as string), id: method === 'PUT' ? custom.id : 'b'.repeat(32) };
      items = [...items.filter(item => item.id !== saved.id), saved]; return reply(saved);
    }
    if (path === '/api/presets') return readback ? readback() : reply({ items });
    throw new Error(`Unexpected fixture ${method} ${path}`);
  }));
  await session(true);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });
async function ready() { render(<App />); await screen.findByLabelText('프리셋 이름'); view(); return userEvent.setup(); }
async function navigate(user: ReturnType<typeof userEvent.setup>, name: string) { await user.click(within(screen.getByRole('navigation')).getByRole('link', { name })); }
it.each([false, true])('pristine existing apply does not write (custom=%s)', async isCustom => {
  const user = await ready();
  if (isCustom) await user.click(screen.getByRole('button', { name: `${custom.name} 프리셋 열기` }));
  expect(primary().textContent).toContain('이 스타일로 영상 만들기');
  await user.click(primary()); expect(window.location.pathname).toBe('/studio'); expect(writes).toEqual([]);
});
it.each(['POST', 'PUT'])('save-and-apply awaits verified %s, blocks double submission', async method => {
  const user = await ready();
  if (method === 'PUT') await user.click(screen.getByRole('button', { name: `${custom.name} 프리셋 열기` }));
  fireEvent.change(view().getByLabelText('프리셋 이름'), { target: { value: 'verified fixture' } });
  let resolve!: (value: Response) => void;
  readback = () => new Promise(done => { resolve = done; });
  await user.click(primary());
  await waitFor(() => expect(writes).toEqual([method]));
  expect(window.location.pathname).toBe('/presets'); expect((primary() as HTMLButtonElement).disabled).toBe(true);
  await user.click(primary()); expect(writes).toEqual([method]);
  await act(async () => resolve(reply({ items })));
  await waitFor(() => expect(window.location.pathname).toBe('/studio'));
  expect(within(view().getByRole('group', { name: '영상 스타일 프리셋' })).getByRole('button', { pressed: true }).textContent).toContain('verified fixture');
});
it.each([['http','POST'], ['missing','POST'], ['stale','POST'], ['http','PUT'], ['missing','PUT'], ['stale','PUT']])('readback %s failure never applies; retry only GET after %s', async (mode, method) => {
  const user = await ready();
  if (method === 'PUT') await user.click(screen.getByRole('button', { name: `${custom.name} 프리셋 열기` }));
  fireEvent.change(view().getByLabelText('프리셋 이름'), { target: { value: 'retry fixture' } });
  readback = () => mode === 'http' ? reply({ detail: 'fixture failed' }, 502) : reply({ items: mode === 'missing' ? [builtin] : items.map(item => item.id === (method === 'POST' ? 'b'.repeat(32) : custom.id) ? { ...item, name: 'stale' } : item) });
  await user.click(primary()); await view().findByRole('alert');
  expect(window.location.pathname).toBe('/presets'); expect(writes).toEqual([method]);
  readback = undefined; await user.click(primary());
  await waitFor(() => expect(window.location.pathname).toBe('/studio')); expect(writes).toEqual([method]);
});
it('save-and-apply keeps dirty Studio edits until explicit confirmation, including same-ID updates', async () => {
  const user = await ready(); await user.click(screen.getByRole('button', { name: `${custom.name} 프리셋 열기` })); await user.click(primary());
  await user.click(view().getByText('스타일 세부 조정'));
  fireEvent.change(view().getByLabelText('배경 색상'), { target: { value: '#abcdef' } });
  fireEvent.change(view().getByLabelText('대본 · 자막'), { target: { value: '보존할 대본' } });
  await navigate(user, '프리셋 작업실');
  fireEvent.change(view().getByLabelText('프리셋 자막 크기'), { target: { value: '50' } });
  await user.click(primary());
  let dialog = await screen.findByRole('dialog', { name: '영상 제작의 스타일을 바꿀까요?' });
  expect(window.location.pathname).toBe('/presets'); expect(writes).toEqual(['PUT']);
  await user.click(within(dialog).getByRole('button', { name: '계속 편집' }));
  await navigate(user, '영상 제작'); expect((view().getByLabelText('배경 색상') as HTMLInputElement).value).toBe('#abcdef');
  expect((view().getByLabelText('대본 · 자막') as HTMLTextAreaElement).value).toBe('보존할 대본');
  await navigate(user, '프리셋 작업실'); await user.click(primary());
  dialog = await screen.findByRole('dialog', { name: '영상 제작의 스타일을 바꿀까요?' });
  await user.click(within(dialog).getByRole('button', { name: '프리셋 적용' }));
  expect(window.location.pathname).toBe('/studio'); expect(writes).toEqual(['PUT']);
  expect((view().getByLabelText(/자막 크기/) as HTMLInputElement).value).toBe('50');
});
it('uses one preset selector and collapsed reference shelf after editing', async () => {
  await ready();
  expect(document.querySelector('.style-starters')).toBeNull();
  const shelf = document.querySelector('details.reference-shelf') as HTMLDetailsElement;
  expect(shelf).toBeTruthy(); expect(shelf.open).toBe(false);
  expect(document.querySelectorAll('.preset-save-actions .primary')).toHaveLength(1);
});
it('empty Studio has no expanded preview/player before an asset exists', async () => {
  const user = await ready(); await navigate(user, '영상 제작');
  expect(view().getByRole('button', { name: '파일 선택' })).toBeTruthy();
  // Central chat keeps a compact empty preview rail, never a playable/fake source.
  expect(view().getByLabelText('영상 미리보기').querySelector('video')).toBeNull();
  expect(view().getByLabelText('영상 미리보기').textContent).toContain('내 영상을 불러오면');
});

it.each(['POST', 'PUT'])('failed save-and-apply %s preserves input and never navigates', async method => {
  const user = await ready();
  if (method === 'PUT') await user.click(screen.getByRole('button', { name: `${custom.name} 프리셋 열기` }));
  fireEvent.change(view().getByLabelText('프리셋 이름'), { target: { value: '실패해도 보존' } });
  writeFailure = true; await user.click(primary());
  expect((await view().findByRole('alert')).textContent).toContain('fixture write failed');
  expect(window.location.pathname).toBe('/presets'); expect(writes).toEqual([method]);
  expect((view().getByLabelText('프리셋 이름') as HTMLInputElement).value).toBe('실패해도 보존');
});
it.each(['POST', 'PUT'])('delayed %s save-and-apply protects Studio edits made after saving starts', async method => {
  const user = await ready();
  if (method === 'PUT') await user.click(screen.getByRole('button', { name: `${custom.name} 프리셋 열기` }));
  await user.click(primary()); await navigate(user, '프리셋 작업실');
  fireEvent.change(view().getByLabelText('프리셋 배경 색상'), { target: { value: '#123123' } });
  let resolve!: (response: Response) => void;
  readback = () => new Promise(done => { resolve = done; });
  await user.click(primary()); await waitFor(() => expect(writes).toEqual([method]));
  await navigate(user, '영상 제작'); await user.click(view().getByText('스타일 세부 조정'));
  fireEvent.change(view().getByLabelText('배경 색상'), { target: { value: '#abcdef' } });
  fireEvent.change(view().getByLabelText('대본 · 자막'), { target: { value: '응답 대기 중 쓴 대본' } });
  await act(async () => resolve(reply({ items })));
  const dialog = await screen.findByRole('dialog', { name: '영상 제작의 스타일을 바꿀까요?' });
  expect((view().getByLabelText('배경 색상') as HTMLInputElement).value).toBe('#abcdef');
  await user.click(within(dialog).getByRole('button', { name: '계속 편집' }));
  expect((view().getByLabelText('배경 색상') as HTMLInputElement).value).toBe('#abcdef');
  await navigate(user, '프리셋 작업실'); await user.click(primary());
  await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '프리셋 적용' }));
  expect((view().getByLabelText('배경 색상') as HTMLInputElement).value).toBe('#123123');
  expect((view().getByLabelText('대본 · 자막') as HTMLTextAreaElement).value).toBe('응답 대기 중 쓴 대본');
  expect(writes).toEqual([method]);
});

it('saved status belongs to the reserved action area, not an overlay', async () => {
  const user = await ready();
  await user.click(view().getByRole('button', { name: '복사본 저장' }));
  await waitFor(() => expect(document.querySelector('.preset-save-actions .toast[role="status"]')).toBeTruthy());
  expect(document.querySelectorAll('.toast')).toHaveLength(1);
  expect(primary().textContent).toContain('이 스타일로 영상 만들기');
  await user.click(screen.getByRole('button', { name: '알림 닫기' }));
  expect(document.querySelector('.toast')).toBeNull();
});

it('new unsaved style is saved and applied through the same verified path', async () => {
  const user = await ready(); await user.click(screen.getByRole('button', { name: '프리셋 추가' }));
  await user.click(primary()); await waitFor(() => expect(window.location.pathname).toBe('/studio'));
  expect(writes).toEqual(['POST']); expect(items.at(-1)?.name).toBe('새 프리셋');
});
