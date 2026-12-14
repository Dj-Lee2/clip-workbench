import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// Unit-only fetch doubles: these tests do not claim live backend coverage.
describe('same-origin session API client', () => {
  beforeEach(() => vi.resetModules());
  afterEach(() => vi.unstubAllGlobals());
  const reply = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
  it('bootstraps a memory-only token once and sends it with every JSON call', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(reply({ token: 'unit-test-session-only' })).mockResolvedValueOnce(reply({ ok: true })).mockResolvedValueOnce(reply({ items: [] }));
    vi.stubGlobal('fetch', fetch);
    const { request } = await import('./api');
    await request('/api/presets', { method: 'POST', body: { name: '로컬 스타일' } });
    await request('/api/library');
    expect(fetch.mock.calls.map(call => call[0])).toEqual(['/api/session', '/api/presets', '/api/library']);
    expect(fetch.mock.calls[0][1].headers).toBeUndefined();
    const first = fetch.mock.calls[1][1];
    expect(first.headers['X-Clip-Token']).toBe('unit-test-session-only');
    expect(first.credentials).toBe('same-origin');
    expect(first.body).toBe(JSON.stringify({ name: '로컬 스타일' }));
    expect(fetch.mock.calls[2][1].headers['X-Clip-Token']).toBe('unit-test-session-only');
  });
  it('lets the browser set the multipart boundary', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(reply({ token: 'unit' })).mockResolvedValueOnce(reply({ id: 'asset' }));
    vi.stubGlobal('fetch', fetch);
    const { request } = await import('./api');
    const body = new FormData(); body.append('file', new Blob(['unit fixture'], { type: 'video/mp4' }), 'unit.mp4');
    await request('/api/media', { method: 'POST', body });
    expect(fetch.mock.calls[1][1].headers['Content-Type']).toBeUndefined();
    expect(fetch.mock.calls[1][1].body).toBe(body);
  });
  it('exposes backend detail and never automatically retries a write', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(reply({ token: 'unit' })).mockResolvedValueOnce(reply({ detail: '원본 구간을 확인해 주세요.' }, 422));
    vi.stubGlobal('fetch', fetch);
    const { request } = await import('./api');
    await expect(request('/api/jobs', { method: 'POST', body: {} })).rejects.toThrow('원본 구간을 확인해 주세요.');
    expect(fetch).toHaveBeenCalledTimes(2);
  });
  it('refreshes an expired session only on a later user request', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(reply({ token: 'old-unit' })).mockResolvedValueOnce(reply({ detail: '세션 만료' }, 401)).mockResolvedValueOnce(reply({ token: 'new-unit' })).mockResolvedValueOnce(reply({ items: [] }));
    vi.stubGlobal('fetch', fetch);
    const { request } = await import('./api');
    await expect(request('/api/library')).rejects.toThrow('세션 만료');
    expect(fetch).toHaveBeenCalledTimes(2);
    await request('/api/library');
    expect(fetch.mock.calls[3][1].headers['X-Clip-Token']).toBe('new-unit');
  });
  it('rejects external paths before any network request', async () => {
    const fetch = vi.fn(); vi.stubGlobal('fetch', fetch);
    const { request } = await import('./api');
    await expect(request('https://example.invalid/api/jobs')).rejects.toThrow('허용되지 않는 요청');
    expect(fetch).not.toHaveBeenCalled();
  });
  it('keeps explicit cancellation distinct from provider failure', async () => {
    const controller = new AbortController(); controller.abort();
    const fetch = vi.fn().mockResolvedValueOnce(reply({ token: 'unit' })).mockRejectedValueOnce(new DOMException('Aborted', 'AbortError'));
    vi.stubGlobal('fetch', fetch);
    const { request } = await import('./api');
    await expect(request('/api/library', { signal: controller.signal })).rejects.toMatchObject({ name: 'AbortError' });
  });
  it('shows a Korean connection error on network failure', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(reply({ token: 'unit' })).mockRejectedValueOnce(new TypeError('Failed to fetch'));
    vi.stubGlobal('fetch', fetch);
    const { request } = await import('./api');
    await expect(request('/api/projects')).rejects.toThrow('작업실 서버 연결이 끊겼습니다.');
  });
  it('handles malformed server output as a visible error', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(reply({ token: 'unit' })).mockResolvedValueOnce(new Response('<html>not JSON</html>'));
    vi.stubGlobal('fetch', fetch);
    const { request } = await import('./api');
    await expect(request('/api/bootstrap')).rejects.toThrow('서버 응답 형식');
  });
});
