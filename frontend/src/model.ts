import type { FontKey, Job, Preset, Route, SourceVideo } from './types';

const routes: Route[] = ['/presets', '/explore', '/library', '/studio', '/projects', '/settings', '/voices', '/guides'];
export function routePath(path: string): Route | null {
  const normalized = path.replace(/\/$/, '') || '/presets';
  return routes.includes(normalized as Route) ? normalized as Route : null;
}
export function safeMediaUrl(url: unknown): string {
  if (typeof url !== 'string') return '';
  return /^\/api\/(?:media\/[a-f0-9]{32}|jobs\/[a-f0-9]{32}\/files\/(?:video\.mp4|subtitles\.srt|capcut\.zip|poster\.jpg))$/.test(url) ? url : '';
}
function safeExternal(value: unknown, hosts: string[]): string {
  if (typeof value !== 'string') return '';
  try {
    const url = new URL(value);
    return url.protocol === 'https:' && !url.username && !url.password && !url.port && hosts.includes(url.hostname) ? url.href : '';
  } catch { return ''; }
}
export const safeThumbnail = (url: unknown) => safeExternal(url, ['i.ytimg.com', 'img.youtube.com', 'i9.ytimg.com', 'yt3.ggpht.com']);
export const safeSourceUrl = (url: unknown) => safeExternal(url, ['youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com', 'youtu.be']);
export function countText(count: number | null | undefined): string {
  return count == null || !Number.isFinite(count) ? '미제공' : new Intl.NumberFormat('ko-KR').format(count);
}
export function durationText(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds)) return '길이 미제공';
  const whole = Math.max(0, Math.floor(seconds));
  return whole >= 3600 ? `${Math.floor(whole / 3600)}:${String(Math.floor(whole / 60) % 60).padStart(2, '0')}:${String(whole % 60).padStart(2, '0')}` : `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
}
export function dateText(value: string | null | undefined, withTime = false): string {
  if (!value) return '미제공';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '미제공';
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(value);
  return new Intl.DateTimeFormat('ko-KR', { year: 'numeric', month: '2-digit', day: '2-digit', ...(dateOnly ? { timeZone: 'UTC' } : {}), ...(withTime && !dateOnly ? { hour: '2-digit', minute: '2-digit' } as const : {}) }).format(date);
}
export function sizeText(bytes: number): string { return `${(bytes / 1024 / 1024).toFixed(1)} MB`; }
export function validateClip(startInput: string, endInput: string, duration: number, max: number) {
  const start = Number(startInput), end = endInput.trim() ? Number(endInput) : null;
  const actualEnd = end ?? duration;
  let error = '';
  if (!startInput.trim() || !Number.isFinite(start) || start < 0) error = '시작 시간을 0 이상의 숫자로 입력해 주세요.';
  else if (!Number.isFinite(actualEnd) || actualEnd <= start) error = '종료 시간은 시작 시간보다 커야 합니다.';
  else if (actualEnd > duration + 0.01) error = '종료 시간이 원본 영상 길이를 넘었습니다.';
  else if (actualEnd - start > max + 0.01) error = `한 영상은 최대 ${max}초까지 만들 수 있습니다.`;
  return { start, end, length: actualEnd - start, error };
}
export function mergeJobs(existing: Job[], incoming: Job[]): Job[] {
  const byId = new Map(existing.map(job => [job.id, job]));
  for (const job of incoming) byId.set(job.id, { ...byId.get(job.id), ...job });
  return [...byId.values()].sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''));
}
export function presetPayload(preset: Preset): Omit<Preset, 'id'> {
  const { name, description, background, title_color, caption_color, accent, caption_y, font_size, fit } = preset;
  // The default font is sent as "absent" so presets and requests made before the font choice stay byte-identical.
  return { name, description, background, title_color, caption_color, accent, caption_y, font_size, fit, caption_style: preset.caption_style ?? 'box', title_style: preset.title_style ?? 'banner', ...(preset.font && preset.font !== 'gothic' ? { font: preset.font } : {}), ...(preset.highlight_color ? { highlight_color: preset.highlight_color } : {}) };
}
export const FONT_OPTIONS: { key: FontKey; label: string; note: string }[] = [
  { key: 'gothic', label: '기본 고딕', note: '가는 고딕 · 기존 스타일' },
  { key: 'bold', label: '굵은 고딕', note: 'Pretendard Bold' },
  { key: 'black-han-sans', label: '검은고딕', note: '두꺼운 제목형' },
  { key: 'do-hyeon', label: '도현', note: '각진 예능형' },
  { key: 'jua', label: '주아', note: '둥근 친근형' },
];
export function bytesText(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return '0 MB';
  return bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(2)} GB` : `${(bytes / 1024 ** 2).toFixed(bytes >= 10 * 1024 ** 2 ? 0 : 1)} MB`;
}
/** Average public views per day since publication at the collection time; null when either fact is missing. */
export function viewsPerDay(video: Pick<SourceVideo, 'view_count' | 'published_at' | 'collected_at'>): number | null {
  if (video.view_count == null || !video.published_at) return null;
  const published = new Date(video.published_at).getTime(), collected = new Date(video.collected_at).getTime();
  if (!Number.isFinite(published) || !Number.isFinite(collected) || collected <= published) return null;
  return Math.round(video.view_count / Math.max(1, (collected - published) / 86400000));
}
export const isPending = (job: Job) => job.status === 'queued' || job.status === 'running';
export const jobLabel = (job: Job) => ({ queued: '대기 중', running: '만드는 중', completed: '완료', failed: '실패' }[job.status]);
export const timingText = (timing: string | undefined) => ({ estimated: '대본을 구간에 나눈 예상 자막 시간', tts_measured: '합성 음성의 실제 길이 기준 자막', manual: '직접 맞춘 자막 시간', none: '자막 없음' }[timing || 'none'] || '시간 정보 없음');
export function makeScriptPrompt(title: string, notes: string, reference: SourceVideo | null): string {
  return [
    '다음 자료를 바탕으로 짧은 세로 영상용 한국어 대본 초안을 작성해 주세요.',
    '제목: ' + (title.trim() || '(직접 입력할 주제)'),
    reference ? `참고 영상 제목: ${reference.title}\n참고 URL: ${reference.url}\n※ 제목과 공개 메타데이터만 확인했습니다. 영상 내용이나 자막을 추출한 자료가 아닙니다.` : '',
    '직접 제공한 메모 / 현재 대본:\n' + (notes.trim() || '(여기에 확인한 사실과 근거를 추가하세요.)'),
    '사실과 해석을 구분하고, 확인되지 않은 수치·인용·주장은 만들지 마세요. 사실 검증이 필요한 부분을 따로 표시해 주세요.',
    '짧은 도입 → 핵심 설명 → 자연스러운 마무리로 작성하고, 읽기 쉬운 짧은 문장으로 나누어 주세요.',
  ].filter(Boolean).join('\n\n');
}
