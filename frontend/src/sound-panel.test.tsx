// @vitest-environment jsdom
// Fixture-backed tests for the sound panel (original volume + user-uploaded background music). The fetch double is
// synthetic; real upload, render and delete are verified against the real server.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import App from './App';
import { session } from './api';
import { readStoredDraft } from './store';
import { soundRequest } from './sound-panel';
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


describe('sound request body', () => {
  it('sends nothing unless a sound choice was made', () => {
    expect(soundRequest({ music: null, mute_original: false })).toEqual({});
    expect(soundRequest({ music: null, original_volume: null, mute_original: false })).toEqual({});
    expect(soundRequest({ music, mute_original: false })).toEqual({ music_asset_id: music.id, music_volume: 30 });
    expect(soundRequest({ music, music_volume: 55, original_volume: 40, mute_original: false })).toEqual({ music_asset_id: music.id, music_volume: 55, original_volume: 40 });
    expect(soundRequest({ music: null, original_volume: 40, mute_original: true })).toEqual({});
  });
});

describe('background music in the studio', () => {
  it('keeps music out of the video picker, adds it with volumes, sends it and restores it', async () => {
    await open('/studio', '영상 제작');
    manual();
    fireEvent.click(within(visible()).getAllByRole('button', { name: /올린 영상에서 고르기/ })[0]);
    const videoPicker = await screen.findByRole('dialog');
    await within(videoPicker).findByText('올려 둔 영상.mp4');
    expect(within(videoPicker).queryByText('내 노래.mp3')).toBeNull();
    fireEvent.click(within(videoPicker).getByRole('button', { name: '이 영상 사용' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect((screen.getByLabelText('원본 소리') as HTMLInputElement).value).toBe('100');
    fireEvent.click(within(visible()).getByRole('button', { name: /올린 음악에서 고르기/ }));
    const musicPicker = await screen.findByRole('dialog', { name: '올린 음악에서 고르기' });
    await within(musicPicker).findByText('내 노래.mp3');
    expect(within(musicPicker).queryByText('올려 둔 영상.mp4')).toBeNull();
    fireEvent.click(within(musicPicker).getByRole('button', { name: '이 음악 사용' }));
    await within(visible()).findByRole('button', { name: '배경음악 빼기' });
    expect((screen.getByLabelText('배경음악') as HTMLInputElement).value).toBe('30');
    fireEvent.change(screen.getByLabelText('배경음악'), { target: { value: '50' } });
    fireEvent.change(screen.getByLabelText('원본 소리'), { target: { value: '40' } });
    await waitFor(() => expect(readStoredDraft()).toMatchObject({ music: { id: music.id, kind: 'audio' }, music_volume: 50, original_volume: 40 }));
    fireEvent.click(within(visible()).getAllByRole('button', { name: '영상 만들기' }).at(-1)!);
    await waitFor(() => expect(calls.some(call => call.path === '/api/jobs' && call.method === 'POST')).toBe(true));
    const body = calls.find(call => call.path === '/api/jobs' && call.method === 'POST')!.body as Record<string, unknown>;
    expect(body).toMatchObject({ asset_id: asset.id, music_asset_id: music.id, music_volume: 50, original_volume: 40 });
    fireEvent.click(within(visible()).getByRole('button', { name: '자동' }));
    expect((screen.getByLabelText('원본 소리') as HTMLInputElement).value).toBe('100');
    fireEvent.click(within(visible()).getByRole('button', { name: '배경음악 빼기' }));
    expect(within(visible()).getByRole('button', { name: /배경음악 올리기/ })).toBeTruthy();
    await waitFor(() => expect(readStoredDraft().music).toBeNull());
  });

  it('a job without sound choices sends exactly the previous fields', async () => {
    await open('/studio', '영상 제작');
    manual();
    fireEvent.click(within(visible()).getAllByRole('button', { name: /올린 영상에서 고르기/ })[0]);
    fireEvent.click(await screen.findByRole('button', { name: '이 영상 사용' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    fireEvent.click(within(visible()).getAllByRole('button', { name: '영상 만들기' }).at(-1)!);
    await waitFor(() => expect(calls.some(call => call.path === '/api/jobs' && call.method === 'POST')).toBe(true));
    const body = calls.find(call => call.path === '/api/jobs' && call.method === 'POST')!.body as Record<string, unknown>;
    for (const key of ['music_asset_id', 'music_volume', 'original_volume']) expect(body).not.toHaveProperty(key);
  });
  it('"이 설정으로 다시 만들기" brings back the music and volumes of a finished job', async () => {
    jobs = [{ ...done, options: { ...done.options, mute_original: false, music_asset_id: music.id, music_volume: 45, original_volume: 20 } }];
    await open('/projects', '제작 기록');
    fireEvent.click(await screen.findByRole('button', { name: '이 설정으로 다시 만들기' }));
    await screen.findByRole('heading', { name: '영상 제작', level: 1 }); manual();
    await within(visible()).findByText('내 노래.mp3');
    expect((screen.getByLabelText('배경음악') as HTMLInputElement).value).toBe('45');
    expect((screen.getByLabelText('원본 소리') as HTMLInputElement).value).toBe('20');
  });
});
