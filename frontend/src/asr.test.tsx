// @vitest-environment jsdom
// Fixture-backed tests for the explicit speech-to-text button. The fetch double is
// synthetic; real upload, render and delete are verified against the real server.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import App from './App';
import { session } from './api';
import type { Asset, Job } from './types';

const preset = { id: 'clean', name: '깔끔한 설명', description: 'fixture', background: '#172131', title_color: '#ffffff', caption_color: '#ffffff', accent: '#4e82b7', font_size: 42, caption_y: .81, fit: 'contain' };
const asset: Asset = { id: 'a'.repeat(32), name: '올려 둔 영상.mp4', duration: 10, width: 1920, height: 1080, has_audio: true, size: 5 * 1024 * 1024, url: `/api/media/${'a'.repeat(32)}` };
const done: Job = { id: 'b'.repeat(32), status: 'completed', progress: 100, message: '', error: null, created_at: '2026-11-16T01:00:00+00:00', title: '지난 영상', asset_id: asset.id,
  result: { video_file: 'video.mp4', subtitles_file: 'subtitles.srt', duration: 4, width: 1080, height: 1920, timing_mode: 'manual', capcut_folder: 'capcut', warnings: [] },
  downloads: { video: `/api/jobs/${'b'.repeat(32)}/files/video.mp4`, subtitles: `/api/jobs/${'b'.repeat(32)}/files/subtitles.srt`, capcut: `/api/jobs/${'b'.repeat(32)}/files/capcut.zip`, poster: `/api/jobs/${'b'.repeat(32)}/files/poster.jpg` },
  options: { project_name: '지난 작업', title: '지난 제목', script: '지난 대본', start: 1, end: 5, mute_original: true, width: 1080, height: 1920, cues: [{ start: 0, end: 2, text: '지난 자막' }] }, preset: preset as Job['preset'] };
const reply = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });
let calls: { path: string; method: string; body: unknown }[];
let assets: Asset[];
let jobs: Job[];
let asrReady = false;
const bootstrapFixture = () => ({ app_name: 'fixture', version: 'fixture', platform: 'Linux', deployment_mode: 'web', ffmpeg_ready: true, presets: [preset], library: [], projects: jobs, voices: [], limits: { upload_mb: 300, max_seconds: 180 } });
let intercept: ((path: string, method: string) => Promise<Response> | Response | undefined) | null;

beforeEach(async () => {
  calls = []; assets = [asset]; jobs = [done]; intercept = null; asrReady = false;
  vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() })));
  vi.stubGlobal('scrollTo', vi.fn());
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue();
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    const method = init?.method || 'GET';
    calls.push({ path, method, body: typeof init?.body === 'string' ? JSON.parse(init.body) : init?.body });
    const special = intercept?.(path, method); if (special) return special;
    if (path === '/api/session') return reply({ token: 'fixture' });
    if (path === '/api/bootstrap') return reply(asrReady ? { ...bootstrapFixture(), asr: { ready: true, model: 'Whisper small' } } : bootstrapFixture());
    if (path === '/api/chat/status') return reply({ enabled: false, provider: '', model: '', limits: { global_requests_per_day: 1, session_requests_per_day: 1, ip_requests_per_day: 1, max_message_chars: 3000, max_attachments: 2 }, remaining: { global_requests: 0, session_requests: 0 }, privacy_notice: 'fixture' });
    if (path.startsWith('/api/chat/conversations?') || path === '/api/library') return reply({ items: [] });
    if (path === '/api/tts/status') return reply({ detail: 'fixture' }, 404);
    if (path === '/api/projects') return reply({ items: jobs });
    if (path === '/api/media' && method === 'GET') return reply({ items: assets.map(item => ({ ...item, in_use: false })) });
    if (path === '/api/media' && method === 'POST') return reply(asset);
    if (path === `/api/media/${asset.id}` && method === 'DELETE') { assets = []; return reply({ ok: true }); }
    if (path === `/api/jobs/${done.id}` && method === 'DELETE') { jobs = []; return reply({ ok: true }); }
    if (path === '/api/jobs' && method === 'POST') return reply({ id: 'c'.repeat(32), status: 'queued', progress: 0, message: '대기' });
    if (path === `/api/jobs/${'c'.repeat(32)}`) return reply({ ...done, id: 'c'.repeat(32), status: 'running', progress: 40, result: null, downloads: null });
    if (path === '/api/storage') return reply({ used_bytes: 300 * 1024 * 1024, limit_bytes: 1024 ** 3, assets: assets.length, jobs: jobs.length, library: 0, max_assets: 100, max_jobs: 100 });
    throw new Error(`Unexpected fixture request ${method} ${path}`);
  }));
  await session(true);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const open = async (path: string, heading: string) => { window.history.replaceState(null, '', path); render(<App />); await screen.findByRole('heading', { name: heading, level: 1 }); };
const visible = () => document.querySelector('main > section:not([hidden])') as HTMLElement;
const manual = () => fireEvent.click(within(visible()).getByRole('button', { name: '직접 조정' }));


describe('speech-to-text button', () => {
  it('is hidden when the server has no recogniser', async () => {
    await open('/studio', '영상 제작'); manual();
    fireEvent.click(within(visible()).getAllByRole('button', { name: /올린 영상에서 고르기/ })[0]);
    fireEvent.click(await screen.findByRole('button', { name: '이 영상 사용' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    fireEvent.click(screen.getByText('자막 시간 직접 맞추기'));
    expect(within(visible()).queryByRole('button', { name: /말소리로 자막 만들기/ })).toBeNull();
  });

  it('sends only the chosen range and fills the editable caption lines', async () => {
    asrReady = true;
    intercept = (path, method) => path === '/api/asr' && method === 'POST' ? reply({ cues: [{ start: 0.2, end: 1.8, text: '들린 말 첫 줄' }, { start: 2, end: 3.5, text: '둘째 줄' }], notice: '음성 인식 결과입니다. 확인해 주세요.' }) : undefined;
    await open('/studio', '영상 제작'); manual();
    fireEvent.click(within(visible()).getAllByRole('button', { name: /올린 영상에서 고르기/ })[0]);
    fireEvent.click(await screen.findByRole('button', { name: '이 영상 사용' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    fireEvent.change(screen.getByLabelText('구간 끝 지점'), { target: { value: '6' } });
    fireEvent.change(screen.getByLabelText('구간 시작 지점'), { target: { value: '2' } });
    fireEvent.click(screen.getByText('자막 시간 직접 맞추기'));
    fireEvent.click(within(visible()).getByRole('button', { name: /말소리로 자막 만들기/ }));
    expect(await screen.findByDisplayValue('들린 말 첫 줄')).toBeTruthy();
    const call = calls.find(item => item.path === '/api/asr')!;
    expect(call.body).toEqual({ asset_id: asset.id, start: 2, end: 6 });
    expect((screen.getByLabelText('2번째 자막 내용') as HTMLTextAreaElement).value).toBe('둘째 줄');
    expect(screen.getAllByText(/음성 인식 결과입니다/).length).toBeGreaterThan(0);
    asrReady = false;
  });
});
