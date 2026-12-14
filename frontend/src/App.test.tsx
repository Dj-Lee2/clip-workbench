// @vitest-environment jsdom
// Component integration tests use explicit fixture responses, never a live-server claim.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from './App';
import { session } from './api';
import type { Bootstrap, Job, Preset, SourceVideo } from './types';

const source: SourceVideo = { id: 'abcdefghijk', title: '단위 테스트용 참고 소재', url: 'https://www.youtube.com/watch?v=abcdefghijk', channel: '단위 테스트 채널', thumbnail_url: null, duration: null, view_count: null, published_at: null, collected_at: '2026-01-01T00:00:00Z', platform: 'youtube', source: 'youtube_public', description: '', warnings: [] };
const preset: Preset = { id: 'preset-unit', name: '단위 테스트 기본 스타일', description: '단위 테스트 fixture', background: '#f2f4f8', title_color: '#223344', caption_color: '#ffffff', accent: '#446699', caption_y: 0.78, font_size: 36, fit: 'contain' };
const asset = { id: '1'.repeat(32), name: '기능 확인용 예제.mp4', duration: 7, width: 1280, height: 720, has_audio: false, size: 10000, url: `/api/media/${'1'.repeat(32)}` };
const completed: Job = { id: '2'.repeat(32), status: 'completed', progress: 100, message: '단위 테스트용 완료 응답', error: null, result: { video_file: 'video.mp4', subtitles_file: 'subtitles.srt', capcut_folder: 'capcut', duration: 7, width: 720, height: 1280, timing_mode: 'estimated', warnings: [] }, downloads: { video: `/api/jobs/${'2'.repeat(32)}/files/video.mp4`, subtitles: `/api/jobs/${'2'.repeat(32)}/files/subtitles.srt`, capcut: `/api/jobs/${'2'.repeat(32)}/files/capcut.zip` }, created_at: '2026-01-01T00:00:00Z', title: '테스트 제작', asset_id: asset.id };
let bootstrap: Bootstrap;
let calls: { path: string; init?: RequestInit; body: unknown }[];
let library: SourceVideo[];
let jobs: Job[];
let failure: string | null;
let fetchMock: ReturnType<typeof vi.fn>;
const reply = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
beforeEach(async () => {
  window.history.replaceState(null, '', '/explore');
  library = []; jobs = []; failure = null; calls = [];
  bootstrap = { app_name: '클립작업실', version: '0.1.0-unit-fixture', platform: 'Linux', ffmpeg_ready: true, capcut_detected: false, capcut_dir: null, voices: [], presets: [preset], library, projects: jobs, limits: { upload_mb: 300, max_seconds: 180 }, notice: 'unit fixture' };
  vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() })));
  vi.stubGlobal('scrollTo', vi.fn());
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => undefined);
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(() => Promise.resolve());
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
  fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : init?.body;
    calls.push({ path, init, body });
    if (path === '/api/chat/status') return reply({ enabled: false, provider: '', model: '', limits: {global_requests_per_day:100,session_requests_per_day:20,ip_requests_per_day:30,max_message_chars:3000,max_attachments:2}, remaining:{global_requests:0,session_requests:0}, privacy_notice:'synthetic disabled baseline' });
    if (path.startsWith('/api/chat/conversations?')) return reply({items:[]});
    if (path === '/api/session') return reply({ token: 'unit-only-not-a-real-secret' });
    if (failure && path === failure) return reply({ detail: '단위 테스트용 제공자 오류' }, 502);
    if (path === '/api/bootstrap') return reply({ ...bootstrap, library, projects: jobs });
    if (path === '/api/library' && !init?.method || path === '/api/library' && init?.method === 'GET') return reply({ items: library });
    if (path === '/api/library/import') { library = [source]; return reply(source); }
    if (path === '/api/library' && init?.method === 'POST') { library = [source]; return reply(source); }
    if (path === '/api/explore') return reply({ items: [source], source: 'youtube_public', notice: '단위 테스트용 검색 후보입니다.', collected_at: source.collected_at });
    if (path === `/api/library/${source.id}/history`) return reply({ items: [{ collected_at: source.collected_at, view_count: null }], notice: '수집한 시점의 관측값입니다.' });
    if (path === `/api/library/${source.id}/refresh`) return reply({ ...source, view_count: 17 });
    if (path === `/api/library/${source.id}` && init?.method === 'DELETE') { library = []; return reply({ ok: true }); }
    if (path === '/api/media/demo' || path === '/api/media') return reply(asset);
    if (path === '/api/presets' && init?.method === 'POST') { const saved = {...body, id:'saved-preset-unit'}; bootstrap.presets.push(saved); return reply(saved); }
    if (path === '/api/presets') return reply({items: bootstrap.presets});
    if (path === '/api/jobs' && init?.method === 'POST') { jobs = [completed]; return reply({ id: completed.id, status: 'queued', progress: 0, message: '단위 테스트 대기' }); }
    if (path === '/api/projects') return reply({ items: jobs });
    if (path === `/api/jobs/${completed.id}`) return reply(completed);
    if (path === '/api/settings/capcut') return reply({ capcut_dir: body.directory, capcut_detected: true });
    if (path === `/api/jobs/${completed.id}/install-capcut`) return reply({ folder_name: 'new-unit', path: 'C:\\UnitDrafts\\new-unit', message: '단위 테스트용 복사 응답' });
    throw new Error(`Unexpected unit-test request: ${path}`);
  });
  vi.stubGlobal('fetch', fetchMock);
  await session(true);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });
async function ready(path = '/explore') {
  window.history.replaceState(null, '', path);
  render(<App />);
  await screen.findByRole('link', { name: '클립작업실 홈 · 프리셋' });
  await waitFor(() => expect(screen.queryByText('작업실을 준비하고 있습니다')).toBeNull());
  const manual = within(document.querySelector('main > section:not([hidden])') as HTMLElement).queryByRole('button', {name: '직접 조정'}); if (manual) fireEvent.click(manual);
  return userEvent.setup();
}
async function navigate(user: ReturnType<typeof userEvent.setup>, label: string) {
  await user.click(within(screen.getByRole('navigation')).getByRole('link', { name: label }));
  const manual = within(document.querySelector('main > section:not([hidden])') as HTMLElement).queryByRole('button', {name: '직접 조정'}); if (manual) await user.click(manual);
}

describe('wired Korean workspaces (fixture-backed component tests)', () => {
  it('uses real path navigation and retains a draft across routes', async () => {
    const user = await ready();
    expect(calls.filter(call => !call.path.startsWith('/api/chat/')).slice(0, 2).map(call => call.path)).toEqual(['/api/session', '/api/bootstrap']);
    await navigate(user, '영상 제작');
    await user.type(screen.getByLabelText(/화면에 표시할 제목/), '내가 쓴 제목');
    await user.type(screen.getByLabelText('대본 · 자막'), '직접 쓴 대본');
    await navigate(user, '보관함');
    expect(window.location.pathname).toBe('/library');
    await navigate(user, '영상 제작');
    expect((screen.getByLabelText('대본 · 자막') as HTMLTextAreaElement).value).toBe('직접 쓴 대본');
    expect((screen.getByRole('button', { name: '영상 만들기' }) as HTMLButtonElement).disabled).toBe(true);
    expect(calls.filter(call => call.path.startsWith('/api/media'))).toHaveLength(0);
  });
  it('imports reference metadata and never silently downloads a video', async () => {
    const user = await ready();
    await user.click(screen.getByRole('button', { name: '영상 URL 가져오기' }));
    await user.type(screen.getByLabelText('YouTube 영상 또는 Shorts URL'), source.url);
    await user.click(screen.getByRole('button', { name: '가져와 저장' }));
    await screen.findByRole('link', { name: /단위 테스트용 참고 소재/ });
    const request = calls.find(call => call.path === '/api/library/import');
    expect(request?.body).toEqual({ url: source.url });
    await user.click(screen.getByRole('button', { name: '제작에 참고' }));
    expect(window.location.pathname).toBe('/studio');
    expect(screen.getByText('제작할 영상은 아래에서 직접 선택해 주세요. 참고 영상은 다운로드하지 않습니다.')).toBeTruthy();
    expect((screen.getByRole('button', { name: '영상 만들기' }) as HTMLButtonElement).disabled).toBe(true);
    expect(calls.some(call => call.path.startsWith('/api/media'))).toBe(false);
  });
  it('searches with the actual query/order and surfaces provider errors', async () => {
    const user = await ready();
    await user.type(screen.getByLabelText('YouTube 공개 검색'), '단위 테스트 검색어');
    await user.selectOptions(screen.getByLabelText('후보 정렬'), 'date');
    failure = '/api/explore';
    await user.click(screen.getByRole('button', { name: '검색' }));
    expect(await screen.findByRole('alert')).toHaveProperty('textContent', '단위 테스트용 제공자 오류');
    expect(calls.find(call => call.path === '/api/explore')?.body).toEqual({ query: '단위 테스트 검색어', limit: 8, order: 'date' });
    failure = null;
    await user.click(screen.getByRole('button', { name: '검색' }));
    await screen.findByRole('link', { name: /단위 테스트용 참고 소재/ });
    expect(screen.getByText('조회 미제공')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: '소재 저장' }));
    await screen.findByRole('button', { name: '저장됨' });
    expect(calls.find(call => call.path === '/api/library' && call.init?.method === 'POST')?.body).toEqual({ video: source });
  });
  it('creates a real demo API request, posts a job, polls and exposes exact output links', async () => {
    const user = await ready('/studio');
    await user.click(screen.getByRole('button', { name: '기능 확인용 예제' }));
    await screen.findByText('기능 확인용 예제를 생성했습니다.');
    expect(calls.find(call => call.path === '/api/media/demo')?.body).toEqual({});
    expect(document.querySelector<HTMLVideoElement>('.preview-frame video')?.getAttribute('src')).toBe(asset.url);
    await user.type(screen.getByLabelText(/화면에 표시할 제목/), '직접 입력한 제목');
    await user.type(screen.getByLabelText('대본 · 자막'), '직접 입력한 대본');
    await user.click(screen.getByLabelText('원본 영상 소리 끄기'));
    await user.click(screen.getByRole('button', { name: '영상 만들기' }));
    await screen.findByRole('link', { name: 'MP4 다운로드' });
    expect(calls.find(call => call.path === '/api/jobs')?.body).toEqual({ asset_id: asset.id, project_name: '직접 입력한 제목', title: '직접 입력한 제목', script: '직접 입력한 대본', preset_id: preset.id, start: 0, end: null, mute_original: true, tts_mode: 'none', voice_id: null });
    expect(screen.getByRole('link', { name: 'MP4 다운로드' }).getAttribute('href')).toBe(completed.downloads!.video);
    expect(screen.getByRole('link', { name: 'SRT 자막' }).getAttribute('href')).toBe(completed.downloads!.subtitles);
    expect(screen.getByRole('link', { name: 'CapCut ZIP' }).getAttribute('href')).toBe(completed.downloads!.capcut);
    expect(screen.queryByRole('button', { name: 'CapCut 폴더에 추가' })).toBeNull();
  });
  it('uploads the user-selected file as multipart and validates source range', async () => {
    const user = await ready('/studio');
    const file = new File(['unit-only-not-an-actual-video'], 'unit-selected.mp4', { type: 'video/mp4' });
    await user.upload(screen.getByLabelText('내 영상 파일 선택'), file);
    await screen.findByText('내 영상 파일을 불러왔습니다.');
    const upload = calls.find(call => call.path === '/api/media');
    expect(upload?.init?.method).toBe('POST');
    expect((upload?.body as FormData).get('file')).toBeInstanceOf(File);
    expect(((upload?.body as FormData).get('file') as File).name).toBe('unit-selected.mp4');
    fireEvent.change(screen.getByLabelText('시작 시간 (초)'), { target: { value: '6' } });
    fireEvent.change(screen.getByLabelText('종료 시간 (초)'), { target: { value: '4' } });
    expect(screen.getByText('종료 시간은 시작 시간보다 커야 합니다.')).toBeTruthy();
    expect((screen.getByRole('button', { name: '영상 만들기' }) as HTMLButtonElement).disabled).toBe(true);
  });
  it('offers only installed Windows voice ids and submits the selected local voice', async () => {
    bootstrap.platform = 'Windows';
    bootstrap.voices = [{ id: 'unit-local-voice', name: '단위 테스트 로컬 음성', language: 'ko-KR' }];
    const user = await ready('/studio');
    await user.click(screen.getByRole('button', { name: '기능 확인용 예제' }));
    await screen.findByText('기능 확인용 예제를 생성했습니다.');
    await user.type(screen.getByLabelText('대본 · 자막'), '읽을 대본');
    await user.selectOptions(screen.getByLabelText('대본 음성 읽기'), 'windows');
    expect((screen.getByLabelText('읽을 음성') as HTMLSelectElement).value).toBe('unit-local-voice');
    await user.click(screen.getByRole('button', { name: '영상 만들기' }));
    await screen.findByRole('link', { name: 'MP4 다운로드' });
    expect(calls.find(call => call.path === '/api/jobs')?.body).toMatchObject({ tts_mode: 'windows', voice_id: 'unit-local-voice' });
  });
  it('requires saving customized style and sends no server-generated preset id', async () => {
    const user = await ready('/studio');
    await user.click(screen.getByRole('button', { name: '기능 확인용 예제' }));
    await screen.findByText('기능 확인용 예제를 생성했습니다.');
    await user.click(screen.getByText('스타일 세부 조정'));
    fireEvent.change(screen.getByLabelText('배경 색상'), { target: { value: '#aabbcc' } });
    expect((screen.getByRole('button', { name: '영상 만들기' }) as HTMLButtonElement).disabled).toBe(true);
    await user.click(screen.getByRole('button', { name: '새 프리셋으로 저장' }));
    const dialog = screen.getByRole('dialog', { name: '새 프리셋 저장' });
    await user.clear(within(dialog).getByLabelText('프리셋 이름'));
    await user.type(within(dialog).getByLabelText('프리셋 이름'), '내 새 스타일');
    await user.click(within(dialog).getByRole('button', { name: '저장하고 선택' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    const data = calls.find(call => call.path === '/api/presets')?.body as Record<string, unknown>;
    expect(data.background).toBe('#aabbcc'); expect(data.name).toBe('내 새 스타일'); expect(data.id).toBeUndefined();
    expect((screen.getByRole('button', { name: '영상 만들기' }) as HTMLButtonElement).disabled).toBe(false);
  });
  it('shows observed-only history and confirms deletion before issuing DELETE', async () => {
    library = [source];
    const user = await ready('/library');
    await user.click(screen.getByRole('button', { name: `${source.title} 관측 기록` }));
    const dialog = screen.getByRole('dialog', { name: '관측 기록' });
    await within(dialog).findByText('미제공');
    expect(within(dialog).getByText(/수집한 시점의 관측값/)).toBeTruthy();
    fireEvent(dialog, new Event('cancel', { bubbles: false, cancelable: true }));
    expect(screen.queryByRole('dialog')).toBeNull();
    await user.click(screen.getByRole('button', { name: `${source.title} 보관함에서 삭제` }));
    expect(calls.some(call => call.init?.method === 'DELETE')).toBe(false);
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: '보관함에서 삭제' }));
    await screen.findByText('아직 저장한 소재가 없습니다');
    expect(calls.some(call => call.path === `/api/library/${source.id}` && call.init?.method === 'DELETE')).toBe(true);
  });
  it('saves an explicit Windows CapCut target and reads it back into the UI', async () => {
    bootstrap.platform = 'Windows';
    const user = await ready('/settings');
    await user.type(screen.getByLabelText('CapCut 초안이 저장되는 폴더'), 'C:\\UnitDrafts');
    await user.click(screen.getByRole('button', { name: '폴더 저장' }));
    await screen.findByText('CapCut 작업 폴더를 저장했습니다.');
    expect(calls.find(call => call.path === '/api/settings/capcut')?.body).toEqual({ directory: 'C:\\UnitDrafts' });
    expect(screen.getByText('설정된 폴더 확인됨')).toBeTruthy();
  });
  it('only offers Windows folder installation with explicit target confirmation', async () => {
    bootstrap.platform = 'Windows'; bootstrap.capcut_dir = 'C:\\UnitDrafts'; bootstrap.capcut_detected = true; jobs = [completed];
    const user = await ready('/projects');
    await user.click(screen.getByRole('button', { name: 'CapCut 폴더에 추가' }));
    const dialog = screen.getByRole('dialog', { name: 'CapCut 작업 폴더에 추가' });
    expect(within(dialog).getByText('C:\\UnitDrafts')).toBeTruthy();
    expect(calls.some(call => call.path.endsWith('install-capcut'))).toBe(false);
    await user.click(within(dialog).getByRole('button', { name: '이 폴더에 새 초안 추가' }));
    await screen.findByText('새 초안을 추가했습니다');
    expect(calls.find(call => call.path.endsWith('install-capcut'))?.body).toEqual({});
  });
  it('keeps source content as text instead of injecting HTML', async () => {
    library = [{ ...source, title: '<img src=x onerror=alert(1)> 테스트' }];
    await ready('/library');
    expect(screen.getByRole('link', { name: /<img src=x onerror=alert\(1\)> 테스트/ }).textContent).toContain('<img src=x');
    expect(document.querySelector('.source-card img')).toBeNull();
  });
});

function visibleWorkspace() {
  const section = document.querySelector<HTMLElement>('main > section:not([hidden])');
  if (!section) throw new Error('Expected a visible workspace');
  return within(section);
}

describe('runtime platform boundaries (fixture-backed component tests)', () => {
  it('labels web hosting and discloses browser-isolated server storage', async () => {
    bootstrap.deployment_mode = 'web';
    bootstrap.storage_notice = '영상과 결과물은 VPS에 저장되며 이 브라우저의 작업실에서만 표시됩니다.';
    const user = await ready('/settings');
    expect(document.querySelector('.sidebar .local-pill')?.textContent).toBe('웹 작업실');
    expect(visibleWorkspace().getByText(bootstrap.storage_notice)).toBeTruthy();
    expect(visibleWorkspace().getByText(/쿠키를 삭제하거나 다른 브라우저/)).toBeTruthy();
    await navigate(user, '영상 제작');
    expect(visibleWorkspace().getByText(bootstrap.storage_notice)).toBeTruthy();
  });

  const linuxVoiceNotice = 'Linux에서는 Windows 로컬 음성을 제공하지 않습니다. 원본 소리와 입력 자막으로 제작할 수 있습니다.';
  const portableDraftNotice = 'CapCut ZIP을 Windows 편집 환경으로 옮길 수 있습니다. 실제 CapCut에서 열리는지는 검증되지 않았습니다.';

  it('labels the Linux shell without removing any workspace', async () => {
    await ready();
    expect(document.querySelector('.sidebar .local-pill')?.textContent).toBe('Linux · 로컬 작업');
    expect(document.querySelector('.mobile-header .local-pill')?.textContent).toBe('Linux · 로컬 작업');
    for (const label of ['소재 탐색', '보관함', '영상 제작', '제작 기록', '설정']) {
      expect(screen.getByRole('link', { name: label })).toBeTruthy();
    }
  });

  it('disables Linux narration and ignores Windows setup notices', async () => {
    bootstrap.voice_notice = 'Windows 설정에서 로컬 음성을 설치해 주세요.';
    await ready('/studio');
    const workspace = visibleWorkspace();
    const mode = workspace.getByLabelText('대본 음성 읽기') as HTMLSelectElement;
    expect(Array.from(mode.options).map(option => option.value)).toEqual(['none']);
    expect(mode.value).toBe('none');
    expect(mode.disabled).toBe(true);
    expect(workspace.queryByLabelText('읽을 음성')).toBeNull();
    expect(workspace.getByText(linuxVoiceNotice)).toBeTruthy();
    expect(workspace.queryByText(bootstrap.voice_notice)).toBeNull();
    expect(workspace.getByText(/자막 시간은 대본을 선택 구간에 나누어 배치한 예상값/)).toBeTruthy();
  });

  it('removes Linux CapCut directory controls even for migrated Windows settings', async () => {
    bootstrap.capcut_dir = 'C:\\UnitDrafts'; bootstrap.capcut_detected = true;
    bootstrap.voice_notice = 'Windows 설정에서 로컬 음성을 설치해 주세요.';
    const user = await ready('/settings');
    const workspace = visibleWorkspace();
    expect(workspace.queryByLabelText('CapCut 초안이 저장되는 폴더')).toBeNull();
    expect(workspace.queryByRole('button', { name: '폴더 저장' })).toBeNull();
    expect(workspace.queryByText('Windows 로컬 음성')).toBeNull();
    expect(workspace.queryByText('CapCut 작업 폴더')).toBeNull();
    expect(workspace.queryByText('설정된 폴더 확인됨')).toBeNull();
    expect(workspace.queryByText(bootstrap.voice_notice)).toBeNull();
    expect(workspace.getByText('Linux에서는 제공하지 않음')).toBeTruthy();
    expect(workspace.getByText(portableDraftNotice)).toBeTruthy();
    expect(workspace.getByText(/공개 YouTube 소재 수집/).textContent).not.toContain('로컬 음성');
    await user.click(workspace.getByRole('button', { name: '다시 확인' }));
    await screen.findByText('연결 상태를 다시 확인했습니다.');
    expect(calls.some(call => call.path === '/api/settings/capcut' || call.path.endsWith('/install-capcut'))).toBe(false);
  });

  it('keeps all Linux output downloads but no CapCut install or settings action', async () => {
    bootstrap.capcut_dir = 'C:\\UnitDrafts'; bootstrap.capcut_detected = true; jobs = [completed];
    await ready('/projects');
    const workspace = visibleWorkspace();
    for (const [name, href] of [['MP4 다운로드', completed.downloads!.video], ['SRT 자막', completed.downloads!.subtitles], ['CapCut ZIP', completed.downloads!.capcut]]) {
      const link = workspace.getByRole('link', { name });
      expect(link.getAttribute('href')).toBe(href);
      expect(link.hasAttribute('download')).toBe(true);
    }
    expect(workspace.queryByRole('button', { name: 'CapCut 폴더에 추가' })).toBeNull();
    expect(workspace.queryByRole('link', { name: 'CapCut 작업 폴더 설정' })).toBeNull();
    expect(workspace.queryByText(/대상: C:/)).toBeNull();
    expect(workspace.getByText(portableDraftNotice)).toBeTruthy();
    expect(screen.queryByRole('dialog', { name: 'CapCut 작업 폴더에 추가' })).toBeNull();
    expect(calls.some(call => call.path.endsWith('/install-capcut'))).toBe(false);
  });

  it('does not submit a stale Windows voice after a Linux bootstrap refresh', async () => {
    bootstrap.platform = 'Windows';
    bootstrap.voices = [{ id: 'unit-local-voice', name: '단위 테스트 로컬 음성', language: 'ko-KR' }];
    const user = await ready('/studio');
    await user.click(screen.getByRole('button', { name: '기능 확인용 예제' }));
    await screen.findByText('기능 확인용 예제를 생성했습니다.');
    await user.type(screen.getByLabelText('대본 · 자막'), '유지할 대본');
    await user.selectOptions(screen.getByLabelText('대본 음성 읽기'), 'windows');
    await navigate(user, '설정');
    bootstrap.platform = 'Linux'; bootstrap.voices = [];
    await user.click(screen.getByRole('button', { name: '다시 확인' }));
    await screen.findByText('연결 상태를 다시 확인했습니다.');
    await navigate(user, '영상 제작');
    const workspace = visibleWorkspace();
    expect(workspace.queryByLabelText('읽을 음성')).toBeNull();
    expect(workspace.getByText(linuxVoiceNotice)).toBeTruthy();
    expect(workspace.getByText(/자막 시간은 대본을 선택 구간에 나누어 배치한 예상값/)).toBeTruthy();
    await user.click(workspace.getByRole('button', { name: '영상 만들기' }));
    await workspace.findByRole('link', { name: 'MP4 다운로드' });
    expect(calls.find(call => call.path === '/api/jobs')?.body).toMatchObject({ tts_mode: 'none', voice_id: null, script: '유지할 대본' });
  });

  it('preserves Windows setup guidance and the unset CapCut target link', async () => {
    bootstrap.platform = 'Windows';
    bootstrap.voice_notice = 'Windows 설정에서 로컬 음성을 설치해 주세요.';
    jobs = [completed];
    const user = await ready('/studio');
    expect(visibleWorkspace().getByText(bootstrap.voice_notice)).toBeTruthy();
    await navigate(user, '제작 기록');
    expect(visibleWorkspace().getByRole('link', { name: 'CapCut 작업 폴더 설정' }).getAttribute('href')).toBe('/settings');
    await user.click(visibleWorkspace().getByRole('link', { name: 'CapCut 작업 폴더 설정' }));
    expect(visibleWorkspace().getByLabelText('CapCut 초안이 저장되는 폴더')).toBeTruthy();
  });
});
