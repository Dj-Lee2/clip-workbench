// @vitest-environment jsdom
// FE-03: DOM ownership regression; browser probe covers real CSS geometry.
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import App from './App';
import { session } from './api';
const preset = { id: 'clean', name: 'fixture', description: '', background: '#eeeeee', title_color: '#222222', caption_color: '#ffffff', accent: '#123456', font_size: 36, caption_y: .78, fit: 'contain' };
const asset = { id: 'a'.repeat(32), name: 'fixture.mp4', duration: 10, width: 720, height: 1280, has_audio: false, size: 100, url: `/api/media/${'a'.repeat(32)}` };
const reply = (data: unknown) => new Response(JSON.stringify(data));
beforeEach(async () => {
  window.history.replaceState(null, '', '/studio');
  vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() })));
  vi.stubGlobal('scrollTo', vi.fn());
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue();
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    if (path === '/api/session') return reply({ token: 'fixture' });
    if (path === '/api/bootstrap') return reply({ app_name: 'fixture', version: 'fixture', platform: 'Linux', ffmpeg_ready: true, presets: [preset], library: [], projects: [], voices: [], limits: { upload_mb: 300, max_seconds: 180 } });
    if (path === '/api/chat/status') return reply({ enabled: false, provider: '', model: '', limits: { global_requests_per_day: 100, session_requests_per_day: 20, ip_requests_per_day: 30, max_message_chars: 3000, max_attachments: 2 }, remaining: { global_requests: 0, session_requests: 0 }, privacy_notice: 'fixture' });
    if (path === '/api/media' && init?.method === 'POST') return reply(asset);
    if (path.startsWith('/api/chat/conversations?') || ['/api/projects', '/api/library'].includes(path)) return reply({ items: [] });
    throw new Error(`Unexpected fixture ${path}`);
  }));
  await session(true);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });
it('places the compact empty instruction outside the clipped thumbnail', async () => {
  render(<App />);
  const preview = await screen.findByLabelText('영상 미리보기');
  const instruction = preview.querySelector('.preview-empty-instruction');
  expect(instruction?.textContent).toBe('내 영상을 불러오면 여기에서 재생합니다');
  expect(instruction?.closest('.preview-frame')).toBeNull();
  expect(preview.querySelector('video')).toBeNull();
  expect((within(preview).getByRole('button', { name: '구간 재생' }) as HTMLButtonElement).disabled).toBe(true);
});
it('replaces the empty instruction with a real source and retains native playback', async () => {
  render(<App />);
  const preview = await screen.findByLabelText('영상 미리보기');
  const input = document.querySelector('main > section:not([hidden]) input[type=file][accept^="video"]')!;
  fireEvent.change(input, { target: { files: [new File(['fixture'], 'fixture.mp4', { type: 'video/mp4' })] } });
  await waitFor(() => expect(preview.querySelector('video')?.getAttribute('src')).toBe(asset.url));
  expect(preview.querySelector('.preview-empty-instruction')).toBeNull();
  const play = within(preview).getByRole('button', { name: '구간 재생' }) as HTMLButtonElement;
  expect(play.disabled).toBe(false);
  fireEvent.click(play);
  await waitFor(() => expect(HTMLMediaElement.prototype.play).toHaveBeenCalledOnce());
});
