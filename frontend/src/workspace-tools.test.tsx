// @vitest-environment jsdom
// Fixture-backed component tests for the workspace tools. The fetch double is
// synthetic; real upload, render and delete are verified against the real server.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import App from './App';
import { session } from './api';
import { readStoredDraft } from './store';
import { ClipRange, CueEditor } from './workspace-tools';
import type { Asset, Cue, Job } from './types';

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
let intercept: ((path: string, method: string) => Promise<Response> | Response | undefined) | null;

beforeEach(async () => {
  calls = []; assets = [asset]; jobs = [done]; intercept = null;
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
const pick = async () => { fireEvent.click(within(visible()).getAllByRole('button', { name: /올린 영상에서 고르기/ })[0]); fireEvent.click(await screen.findByRole('button', { name: '이 영상 사용' })); await screen.findByText('올려 둔 영상을 불러왔습니다.'); };

describe('clip range handles', () => {
  it('keeps the handles ordered and reports the far end as "until the end"', () => {
    const start = vi.fn(), end = vi.fn();
    render(<ClipRange duration={12.34} start={2} end={8} current={3} onStart={start} onEnd={end} />);
    const from = screen.getByLabelText('구간 시작 지점') as HTMLInputElement, to = screen.getByLabelText('구간 끝 지점') as HTMLInputElement;
    expect([from.max, from.value, to.value]).toEqual(['12.3', '2', '8']);
    fireEvent.change(from, { target: { value: '4.5' } }); expect(start).toHaveBeenLastCalledWith(4.5);
    fireEvent.change(from, { target: { value: '11' } }); expect(start).toHaveBeenLastCalledWith(7.9);
    fireEvent.change(to, { target: { value: '1' } }); expect(end).toHaveBeenLastCalledWith(2.1);
    fireEvent.change(to, { target: { value: '12.3' } }); expect(end).toHaveBeenLastCalledWith(null);
    expect(screen.getByText('선택 0:06')).toBeTruthy();
  });
});

describe('caption timing editor', () => {
  function Harness({ initial = null as Cue[] | null, script = '첫 문장입니다. 둘째 문장입니다.', length = 8 }) {
    const [cues, setCues] = [initial, vi.fn()];
    return <CueEditor cues={cues} setCues={setCues} script={script} length={length} currentTime={5.26} clipStart={2} onSeek={vi.fn()} />;
  }
  it('starts from the script, an SRT file, or refuses honestly', async () => {
    const setCues = vi.fn(), seek = vi.fn();
    const view = render(<CueEditor cues={null} setCues={setCues} script="첫 문장입니다. 둘째 문장입니다." length={8} currentTime={0} clipStart={0} onSeek={seek} />);
    fireEvent.click(screen.getByRole('button', { name: '대본으로 줄 만들기' }));
    expect(setCues.mock.lastCall![0].map((cue: Cue) => cue.text)).toEqual(['첫 문장입니다.', '둘째 문장입니다.']);
    const file = new File(['1\n00:00:01,000 --> 00:00:02,000\n가져온 자막\n'], 'captions.srt', { type: 'application/x-subrip' });
    fireEvent.change(screen.getByLabelText('자막 파일 선택'), { target: { files: [file] } });
    await waitFor(() => expect(setCues).toHaveBeenLastCalledWith([{ start: 1, end: 2, text: '가져온 자막' }]));
    fireEvent.change(screen.getByLabelText('자막 파일 선택'), { target: { files: [new File(['시간 없음'], 'x.srt')] } });
    await screen.findByText(/자막 줄을 찾지 못했습니다/);
    view.rerender(<CueEditor cues={null} setCues={setCues} script="대본" length={0} currentTime={0} clipStart={0} onSeek={seek} />);
    const before = setCues.mock.calls.length;
    fireEvent.click(screen.getByRole('button', { name: '대본으로 줄 만들기' }));
    expect(screen.getByText('먼저 영상을 불러와 사용할 구간을 정해 주세요.')).toBeTruthy();
    expect(setCues.mock.calls.length).toBe(before);
  });
  it('edits times from the play position relative to the selected range and shows the first problem', () => {
    const setCues = vi.fn(), seek = vi.fn();
    const cues = [{ start: 0, end: 2, text: '하나' }, { start: 1.5, end: 3, text: '둘' }];
    render(<CueEditor cues={cues} setCues={setCues} script="" length={8} currentTime={5.26} clipStart={2} onSeek={seek} />);
    expect(screen.getByText('2번째 자막이 앞 자막과 겹칩니다. 시작 시간을 확인해 주세요.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '2번째 자막 시작을 재생 위치로' }));
    expect(setCues).toHaveBeenLastCalledWith([cues[0], { start: 3.3, end: 3, text: '둘' }]);
    fireEvent.change(screen.getByLabelText('1번째 자막 끝(초)'), { target: { value: '1.25' } });
    expect(setCues).toHaveBeenLastCalledWith([{ start: 0, end: 1.25, text: '하나' }, cues[1]]);
    fireEvent.click(screen.getByRole('button', { name: '2번째 자막부터 재생' })); expect(seek).toHaveBeenLastCalledWith(3.5);
    fireEvent.click(screen.getByRole('button', { name: '1번째 자막 삭제' })); expect(setCues).toHaveBeenLastCalledWith([cues[1]]);
    fireEvent.click(screen.getByRole('button', { name: '모든 자막 0.1초 늦추기' })); expect(setCues).toHaveBeenLastCalledWith([{ start: 0.1, end: 2.1, text: '하나' }, { start: 1.6, end: 3.1, text: '둘' }]);
    fireEvent.click(screen.getByRole('button', { name: '줄 추가' })); expect(setCues).toHaveBeenLastCalledWith([...cues, { start: 3, end: 4.5, text: '' }]);
    fireEvent.click(screen.getByRole('button', { name: '자동 배분으로 되돌리기' })); expect(setCues).toHaveBeenLastCalledWith(null);
  });
  it('renders without cues as a closed, explained choice', () => { render(<Harness />); expect(screen.getByText('자동 배분')).toBeTruthy(); expect(screen.queryByRole('list')).toBeNull(); });
});

describe('workspace housekeeping in the app (fixture-backed)', () => {
  it('reuses an uploaded source without uploading, sends explicit quality and cues only when chosen', async () => {
    await open('/studio', '영상 제작'); manual();
    expect(calls.some(call => call.path === '/api/media')).toBe(false);
    await pick();
    expect(calls.filter(call => call.path === '/api/media').map(call => call.method)).toEqual(['GET']);
    expect(screen.getByLabelText('구간 시작 지점')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('화면에 표시할 제목 선택'), { target: { value: '새 제목' } });
    fireEvent.change(screen.getByLabelText('대본 · 자막'), { target: { value: '첫 문장입니다. 둘째 문장입니다.' } });
    fireEvent.change(screen.getByLabelText('구간 끝 지점'), { target: { value: '6' } });
    expect((screen.getByLabelText('종료 시간 (초)') as HTMLInputElement).value).toBe('6.0');
    fireEvent.click(screen.getByText('자막 시간 직접 맞추기'));
    fireEvent.click(screen.getByRole('button', { name: '대본으로 줄 만들기' }));
    fireEvent.change(screen.getByLabelText('2번째 자막 끝(초)'), { target: { value: '9' } });
    fireEvent.click(within(visible()).getAllByRole('button', { name: '영상 만들기' }).at(-1)!);
    expect((await screen.findAllByText('2번째 자막이 선택 구간(0:06.0)보다 깁니다.')).length).toBeGreaterThan(0);
    expect(calls.some(call => call.path === '/api/jobs')).toBe(false);
    fireEvent.change(screen.getByLabelText('2번째 자막 끝(초)'), { target: { value: '6' } });
    expect(screen.queryByText(/720p보다 만드는 시간과 파일 크기/)).toBeNull();
    fireEvent.change(screen.getByLabelText('출력 화질'), { target: { value: '1080p' } });
    expect(screen.getByText('1080 × 1920 · MP4 + SRT + CapCut 초안')).toBeTruthy();
    expect(screen.getByText(/720p보다 만드는 시간과 파일 크기가 약 1.5~1.8배/)).toBeTruthy();
    fireEvent.click(within(visible()).getAllByRole('button', { name: '영상 만들기' }).at(-1)!);
    await waitFor(() => expect(calls.some(call => call.path === '/api/jobs' && call.method === 'POST')).toBe(true));
    expect(calls.find(call => call.path === '/api/jobs')!.body).toEqual({ asset_id: asset.id, project_name: '새 제목', title: '새 제목', script: '첫 문장입니다. 둘째 문장입니다.', preset_id: 'clean', start: 0, end: 6, mute_original: false, tts_mode: 'none', voice_id: null, quality: '1080p',
      cues: [{ start: 0, end: 2.82, text: '첫 문장입니다.' }, { start: 2.82, end: 6, text: '둘째 문장입니다.' }] });
  });
  it('shows real upload progress and keeps an unfinished draft across a reload', async () => {
    let finish!: (response: Response) => void;
    intercept = (path, method) => path === '/api/media' && method === 'POST' ? new Promise<Response>(resolve => { finish = resolve; }) : undefined;
    await open('/studio', '영상 제작'); manual();
    fireEvent.change(screen.getByLabelText('내 영상 파일 선택'), { target: { files: [new File(['fixture'], 'new.mp4', { type: 'video/mp4' })] } });
    expect(await screen.findByText('50% 전송 중')).toBeTruthy();
    expect((screen.getByLabelText('영상 업로드 진행률') as HTMLProgressElement).value).toBe(0.5);
    finish(reply(asset)); await screen.findByText('내 영상 파일을 불러왔습니다.');
    expect(screen.queryByLabelText('영상 업로드 진행률')).toBeNull();
    fireEvent.change(screen.getByLabelText('화면에 표시할 제목 선택'), { target: { value: '이어 쓸 제목' } });
    fireEvent.change(screen.getByLabelText('대본 · 자막'), { target: { value: '이어 쓸 대본' } });
    await waitFor(() => expect(readStoredDraft()).toMatchObject({ title: '이어 쓸 제목', script: '이어 쓸 대본', asset: { id: asset.id } }));
    expect(window.localStorage.getItem('clipworkbench.draft.v1')).not.toContain('fixture');
    cleanup(); intercept = null; calls = [];
    await open('/studio', '영상 제작'); manual();
    expect((screen.getByLabelText('화면에 표시할 제목 선택') as HTMLInputElement).value).toBe('이어 쓸 제목');
    expect((screen.getByLabelText('대본 · 자막') as HTMLTextAreaElement).value).toBe('이어 쓸 대본');
    await waitFor(() => expect(calls.filter(call => call.path === '/api/media').map(call => call.method)).toEqual(['GET']));
    expect(screen.getAllByText('올려 둔 영상.mp4').length).toBeGreaterThan(0);
  });
  it('drops a restored source that no longer exists and ignores a tampered draft', async () => {
    window.localStorage.setItem('clipworkbench.draft.v1', JSON.stringify({ title: '남는 제목', script: 7, start: 'x', asset: { ...asset }, cues: [{ start: 0, end: 1, text: 1 }], quality: '4k' }));
    expect(readStoredDraft()).toMatchObject({ title: '남는 제목', script: '', start: '0', cues: null, quality: '720p', asset: { id: asset.id } });
    assets = [];
    await open('/studio', '영상 제작'); manual();
    await screen.findByText('이전에 고른 영상을 찾을 수 없습니다. 영상을 다시 선택해 주세요.');
    expect(screen.queryByText('올려 둔 영상.mp4')).toBeNull();
    expect((screen.getByLabelText('화면에 표시할 제목 선택') as HTMLInputElement).value).toBe('남는 제목');
    window.localStorage.setItem('clipworkbench.draft.v1', JSON.stringify({ asset: { ...asset, url: 'https://evil.example/x.mp4' } }));
    expect(readStoredDraft().asset).toBeNull();
    window.localStorage.setItem('clipworkbench.draft.v1', '{not json');
    expect(readStoredDraft()).toEqual({});
  });
  it('deletes an uploaded source only after confirmation and clears it from the draft', async () => {
    await open('/studio', '영상 제작'); manual(); await pick();
    fireEvent.click(within(visible()).getAllByRole('button', { name: /올린 영상에서 고르기/ })[0]);
    fireEvent.click(await screen.findByRole('button', { name: '올려 둔 영상.mp4 삭제' }));
    expect(calls.some(call => call.method === 'DELETE')).toBe(false);
    expect(screen.getByText(/이미 완성한 영상과 제작 기록은 그대로 남습니다/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '삭제 확인' }));
    await screen.findByText('올려 둔 영상이 없습니다');
    expect(calls.filter(call => call.method === 'DELETE').map(call => call.path)).toEqual([`/api/media/${asset.id}`]);
    fireEvent.click(screen.getByRole('button', { name: '닫기' }));
    expect(within(visible()).queryByLabelText('구간 시작 지점')).toBeNull();
  });
  it('shows storage, deletes a finished job after confirmation and reuses its settings', async () => {
    await open('/projects', '제작 기록');
    const meter = await screen.findByRole('group', { name: '저장 공간 사용량' });
    expect(meter.textContent).toContain('300 MB / 1.00 GB');
    expect(document.querySelector<HTMLImageElement>('.project-row .project-thumb')?.getAttribute('src')).toBe(done.downloads!.poster);
    expect(screen.getByText('직접 맞춘 자막 시간')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '이 설정으로 다시 만들기' }));
    await screen.findByRole('heading', { name: '영상 제작', level: 1 }); manual();
    expect((screen.getByLabelText('화면에 표시할 제목 선택') as HTMLInputElement).value).toBe('지난 제목');
    expect([(screen.getByLabelText('시작 시간 (초)') as HTMLInputElement).value, (screen.getByLabelText('종료 시간 (초)') as HTMLInputElement).value]).toEqual(['1', '5']);
    expect((screen.getByLabelText('출력 화질') as HTMLSelectElement).value).toBe('1080p');
    expect((screen.getByLabelText('1번째 자막 내용') as HTMLTextAreaElement).value).toBe('지난 자막');
    expect((screen.getByLabelText('원본 영상 소리 끄기') as HTMLInputElement).checked).toBe(true);
    cleanup(); window.localStorage.clear();
    await open('/projects', '제작 기록');
    fireEvent.click(await screen.findByRole('button', { name: '기록 삭제' }));
    expect(calls.some(call => call.method === 'DELETE')).toBe(false);
    const dialog = screen.getByRole('dialog', { name: '제작 기록을 삭제할까요?' });
    expect(dialog.textContent).toContain('올려 둔 원본 영상, 프리셋은 그대로 남습니다');
    fireEvent.click(within(dialog).getByRole('button', { name: '삭제' }));
    await screen.findByText('아직 만든 영상이 없습니다');
    expect(calls.filter(call => call.method === 'DELETE').map(call => call.path)).toEqual([`/api/jobs/${done.id}`]);
    // The meter is read again after the deletion instead of keeping the old numbers.
    await waitFor(() => expect(screen.getByRole('group', { name: '저장 공간 사용량' }).textContent).toContain('제작 기록 0개'));
  });
  it('keeps every workspace link above the saved lists and reports render progress in the tab title', async () => {
    await open('/studio', '영상 제작');
    const sidebar = screen.getByLabelText('주 메뉴');
    const nav = within(sidebar).getByRole('navigation', { name: '작업 공간' });
    expect(within(nav).getAllByRole('link').map(link => link.textContent)).toEqual(['프리셋 작업실', '소재 탐색', '보관함', '영상 제작', 'Google 음성', '제작 가이드', '제작 기록', '설정']);
    expect(nav.compareDocumentPosition(within(sidebar).getByRole('heading', { name: '프리셋 만들기' })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(document.title).toBe('클립작업실 · 영상 제작');
    manual(); await pick();
    fireEvent.click(within(visible()).getAllByRole('button', { name: '영상 만들기' }).at(-1)!);
    await waitFor(() => expect(document.title).toBe('만드는 중 40% · 클립작업실 · 영상 제작'));
  });
});
