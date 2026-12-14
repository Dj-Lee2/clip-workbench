// @vitest-environment jsdom
// Fixture-backed tests for joined ranges and caption emphasis colour. The fetch double is
// synthetic; real upload, render and delete are verified against the real server.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import App from './App';
import { session } from './api';
import { readStoredDraft } from './store';
import { renderToStaticMarkup } from 'react-dom/server';
import { joinedSegments, segmentProblem, segmentsLength, sourceAt, timelineAt } from './segments';
import { MarkedText, StyleModeControls } from './shorts-starters';
import { presetPayload } from './model';
import type { Asset, Job } from './types';

const preset = { id: 'clean', name: '깔끔한 설명', description: 'fixture', background: '#172131', title_color: '#ffffff', caption_color: '#ffffff', accent: '#4e82b7', font_size: 42, caption_y: .81, fit: 'contain' };
const asset: Asset = { id: 'a'.repeat(32), name: '올려 둔 영상.mp4', duration: 10, width: 1920, height: 1080, has_audio: true, size: 5 * 1024 * 1024, url: `/api/media/${'a'.repeat(32)}` };
const done: Job = { id: 'b'.repeat(32), status: 'completed', progress: 100, message: '', error: null, created_at: '2026-11-16T01:00:00+00:00', title: '지난 영상', asset_id: asset.id,
  result: { video_file: 'video.mp4', subtitles_file: 'subtitles.srt', duration: 4, width: 1080, height: 1920, timing_mode: 'manual', capcut_folder: 'capcut', warnings: [] },
  downloads: { video: `/api/jobs/${'b'.repeat(32)}/files/video.mp4`, subtitles: `/api/jobs/${'b'.repeat(32)}/files/subtitles.srt`, capcut: `/api/jobs/${'b'.repeat(32)}/files/capcut.zip`, poster: `/api/jobs/${'b'.repeat(32)}/files/poster.jpg` },
  options: { project_name: '지난 작업', title: '지난 제목', script: '지난 대본', start: 1, end: 5, mute_original: true, width: 1080, height: 1920, cues: [{ start: 0, end: 2, text: '지난 자막' }] }, preset: preset as Job['preset'] };
const music: Asset = { id: 'd'.repeat(32), name: '내 노래.mp3', duration: 95, width: 0, height: 0, has_audio: true, size: 2 * 1024 * 1024, url: `/api/media/${'d'.repeat(32)}`, kind: 'audio' };
const reply = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });
let calls: { path: string; method: string; body: unknown }[];
let assets: Asset[];
let jobs: Job[];
let intercept: ((path: string, method: string) => Promise<Response> | Response | undefined) | null;

beforeEach(async () => {
  calls = []; assets = [asset, music]; jobs = [done]; intercept = null;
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
    if (path === '/api/bootstrap') return reply({ app_name: 'fixture', version: 'fixture', platform: 'Linux', deployment_mode: 'web', ffmpeg_ready: true, presets: [preset], library: [], projects: jobs, voices: [], limits: { upload_mb: 300, max_seconds: 180 } });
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



describe('joined range helpers', () => {
  const segments = [{ start: 4, end: 6 }, { start: 1, end: 2.5 }, { start: 4.5, end: 5 }];
  it('maps between source time and the joined timeline, preferring the range being played', () => {
    expect(joinedSegments([{ start: 0, end: 1 }])).toBeNull();
    expect(segmentsLength(segments)).toBeCloseTo(4);
    expect(timelineAt(segments, 5)).toBeCloseTo(1);
    expect(timelineAt(segments, 4.75, 2)).toBeCloseTo(3.75);   // overlapping range, hint wins
    expect(timelineAt(segments, 1.5)).toBeCloseTo(2.5);
    expect(timelineAt(segments, 3.2)).toBeNull();
    expect(sourceAt(segments, 2.5)).toEqual({ time: 1.5, index: 1 });
    expect(sourceAt(segments, 3.8)).toEqual({ time: 4.8, index: 2 });
  });
  it('checks the same limits as the server', () => {
    expect(segmentProblem(segments, 10)).toBe('');
    expect(segmentProblem([{ start: 0, end: 0.3 }, { start: 1, end: 2 }], 10)).toContain('1번째 구간은 0.5초');
    expect(segmentProblem([{ start: 0, end: 1 }, { start: 9, end: 11 }], 10)).toContain('2번째 구간');
    expect(segmentProblem([{ start: 0, end: 100 }, { start: 0, end: 100 }], 120)).toContain('180');
    expect(segmentProblem(Array.from({ length: 9 }, () => ({ start: 0, end: 1 })), 10)).toContain('최대 8개');
  });
});

describe('caption emphasis colour', () => {
  it('colours only marked words and keeps old presets unchanged', () => {
    expect(renderToStaticMarkup(<MarkedText text="정말 *대박* 상품" color="#FFE500" />)).toBe('정말 <span class="caption-mark" style="color:#FFE500">대박</span> 상품');
    expect(renderToStaticMarkup(<MarkedText text="정말 *대박* 상품" />)).toBe('정말 *대박* 상품');
    const base = { ...preset, id: 'x' } as Parameters<typeof presetPayload>[0];
    expect(presetPayload(base)).not.toHaveProperty('highlight_color');
    expect(presetPayload({ ...base, highlight_color: '#FFE500' })).toMatchObject({ highlight_color: '#FFE500' });
    const change = vi.fn();
    render(<StyleModeControls preset={base} prefix="t" change={change} />);
    fireEvent.click(screen.getByLabelText(/별표/));
    expect(change).toHaveBeenCalledWith('highlight_color', '#FFE500');
  });
});

describe('joined ranges in the studio', () => {
  it('adds ranges from the handles, reorders them and sends them in order', async () => {
    await open('/studio', '영상 제작');
    manual();
    fireEvent.click(within(visible()).getAllByRole('button', { name: /올린 영상에서 고르기/ })[0]);
    fireEvent.click(await screen.findByRole('button', { name: '이 영상 사용' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    fireEvent.click(screen.getByText('여러 구간 이어 붙이기'));
    fireEvent.change(screen.getByLabelText('구간 시작 지점'), { target: { value: '1' } });
    fireEvent.change(screen.getByLabelText('구간 끝 지점'), { target: { value: '3' } });
    fireEvent.click(within(visible()).getByRole('button', { name: /지금 구간 추가/ }));
    expect(screen.getByText(/구간을 하나 더 추가하면/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText('구간 끝 지점'), { target: { value: '9' } });
    fireEvent.change(screen.getByLabelText('구간 시작 지점'), { target: { value: '6' } });
    fireEvent.click(within(visible()).getByRole('button', { name: /지금 구간 추가/ }));
    expect(screen.getByText(/2개 · 합계 0:05.0/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '2번째 구간을 앞으로' }));
    await waitFor(() => expect(readStoredDraft().segments).toEqual([{ start: 6, end: 9 }, { start: 1, end: 3 }]));
    fireEvent.click(within(visible()).getAllByRole('button', { name: '영상 만들기' }).at(-1)!);
    await waitFor(() => expect(calls.some(call => call.path === '/api/jobs' && call.method === 'POST')).toBe(true));
    const body = calls.find(call => call.path === '/api/jobs' && call.method === 'POST')!.body as Record<string, unknown>;
    expect(body).toMatchObject({ segments: [{ start: 6, end: 9 }, { start: 1, end: 3 }], start: 6, end: 9 });
    fireEvent.click(screen.getByRole('button', { name: '구간 하나로 되돌리기' }));
    await waitFor(() => expect(readStoredDraft().segments).toBeNull());
  });

  it('a single range sends exactly the previous fields', async () => {
    await open('/studio', '영상 제작');
    manual();
    fireEvent.click(within(visible()).getAllByRole('button', { name: /올린 영상에서 고르기/ })[0]);
    fireEvent.click(await screen.findByRole('button', { name: '이 영상 사용' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    fireEvent.click(within(visible()).getAllByRole('button', { name: '영상 만들기' }).at(-1)!);
    await waitFor(() => expect(calls.some(call => call.path === '/api/jobs' && call.method === 'POST')).toBe(true));
    expect(calls.find(call => call.path === '/api/jobs' && call.method === 'POST')!.body).not.toHaveProperty('segments');
  });
});
