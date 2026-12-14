import { describe, expect, it } from 'vitest';
import { safeMediaUrl, safeThumbnail, safeSourceUrl, validateClip, durationText, dateText, countText, mergeJobs, routePath, presetPayload, makeScriptPrompt } from './model';
import type { Job, Preset } from './types';

describe('local media and external references', () => {
  const id = 'a'.repeat(32);
  it('only admits exact same-origin managed file paths', () => {
    expect(safeMediaUrl(`/api/media/${id}`)).toBe(`/api/media/${id}`);
    expect(safeMediaUrl(`/api/jobs/${id}/files/video.mp4`)).toContain('video.mp4');
    for (const url of ['https://evil.example/a', '//evil.example/a', `/api/media/${id}?token=secret`, '/api/media/../settings', 'javascript:alert(1)', '/api/jobs/id/files/secret.txt']) expect(safeMediaUrl(url)).toBe('');
  });
  it('requires public YouTube thumbnail/reference hosts', () => {
    expect(safeThumbnail('https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg')).toContain('i.ytimg.com');
    expect(safeThumbnail('https://i.ytimg.com.evil.test/a')).toBe('');
    expect(safeSourceUrl('https://www.youtube.com/watch?v=abcdefghijk')).toContain('youtube.com');
    for (const url of ['javascript:alert(1)', 'https://youtube.com.evil.test/x', 'https://me@youtube.com/x', 'https://youtube.com:444/x']) expect(safeSourceUrl(url)).toBe('');
  });
});

describe('source clip validation', () => {
  it('accepts a valid clip and derives blank end from actual duration', () => {
    expect(validateClip('0', '', 7.5, 180)).toEqual({ start: 0, end: null, length: 7.5, error: '' });
    expect(validateClip('1.25', '6', 7.5, 180).length).toBe(4.75);
  });
  it('rejects missing, negative, nonfinite, reversed and overlong clips', () => {
    for (const [start, end, duration] of [['', '3', 6], ['-1', '3', 6], ['Infinity', '3', 6], ['3', '2', 6], ['0', '8', 6], ['0', '', 181], ['1', '1', 6]] as const) expect(validateClip(start, end, duration, 180).error).not.toBe('');
  });
});

describe('observations and routes', () => {
  it('keeps missing values missing rather than invented zeroes', () => {
    expect(countText(null)).toBe('미제공');
    expect(durationText(null)).toBe('길이 미제공');
    expect(countText(0)).toBe('0');
    expect(durationText(75)).toBe('1:15');
  });
  it('preserves an ISO publication date across local timezones', () => {
    expect(dateText('2026-01-01')).toBe('2026. 01. 01.');
  });
  it('accepts real paths and rejects unknown routes', () => {
    expect(routePath('/')).toBe('/presets');
    expect(routePath('/presets')).toBe('/presets');
    expect(routePath('/studio/')).toBe('/studio');
    expect(routePath('/made-up')).toBe(null);
  });
  it('upserts jobs without dropping existing items', () => {
    const jobs = [{ id: '1', status: 'running', created_at: '2026-01-01' }] as Job[];
    const result = mergeJobs(jobs, [{ id: '1', status: 'completed', created_at: '2026-01-01' }, { id: '2', status: 'queued', created_at: '2026-01-02' }] as Job[]);
    expect(result.map(j => [j.id, j.status])).toEqual([['2', 'queued'], ['1', 'completed']]);
  });
  it('sends only the preset contract, not server identifiers', () => {
    const preset = { id: 'abc', name: '소박한 자막', description: '직접 설정', background: '#ffffff', title_color: '#111111', caption_color: '#111111', accent: '#336699', caption_y: 0.75, font_size: 36, fit: 'contain' } as Preset;
    expect(presetPayload(preset)).not.toHaveProperty('id');
    expect(presetPayload(preset).caption_y).toBe(0.75);
  });
  it('makes only an explicit human-copyable prompt with provenance', () => {
    const prompt = makeScriptPrompt('내 제목', '내 메모', null);
    expect(prompt).toContain('내 제목');
    expect(prompt).toContain('직접 제공한 메모');
    expect(prompt).toContain('검증');
  });
});
