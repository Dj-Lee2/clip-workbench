/** Hand-timed captions. Times are seconds from the start of the selected range.
 *  These are the user's own values (typed or imported from an SRT file), never
 *  speech recognition. The server revalidates every rule here. */
import type { Cue } from './types';
export type { Cue };
export const CUE_LIMIT = 300;
export const CUE_TEXT_LIMIT = 120;
const round = (value: number) => Math.round(value * 100) / 100;

export function clock(seconds: number): string {
  if (!Number.isFinite(seconds)) return '0:00.0';
  const tenths = Math.max(0, Math.round(seconds * 10));
  return `${Math.floor(tenths / 600)}:${String(Math.floor(tenths / 10) % 60).padStart(2, '0')}.${tenths % 10}`;
}

function stamp(value: string): number {
  const match = /^(?:(\d{1,3}):)?(\d{1,2}):(\d{1,2})(?:[,.](\d{1,3}))?$/.exec(value.trim());
  if (!match) return NaN;
  return Number(match[1] || 0) * 3600 + Number(match[2]) * 60 + Number(match[3]) + Number((match[4] || '0').padEnd(3, '0')) / 1000;
}

/** Tolerant SRT/WebVTT reader: text only, markup removed, at most three lines per cue. */
export function parseSrt(source: string): Cue[] {
  const cues: Cue[] = [];
  const blocks = source.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n').split(/\n{2,}/);
  for (const block of blocks) {
    const lines = block.split('\n').map(line => line.trim()).filter(Boolean);
    const at = lines.findIndex(line => line.includes('-->'));
    if (at < 0) continue;
    const [from, to] = lines[at].split('-->').map(part => part.trim().split(/\s+/)[0]);
    const start = stamp(from), end = stamp(to || '');
    const text = lines.slice(at + 1).map(line => line.replace(/<[^>]*>/g, '').replace(/\{\\[^}]*\}/g, '').replace(/\s+/g, ' ').trim()).filter(Boolean).slice(0, 3).join('\n');
    if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start || !text) continue;
    cues.push({ start: round(start), end: round(end), text: text.slice(0, CUE_TEXT_LIMIT) });
  }
  return cues.sort((a, b) => a.start - b.start).slice(0, CUE_LIMIT);
}

export function toSrt(cues: Cue[]): string {
  const time = (seconds: number) => {
    const ms = Math.max(0, Math.round(seconds * 1000));
    const part = (value: number, width = 2) => String(value).padStart(width, '0');
    return `${part(Math.floor(ms / 3600000))}:${part(Math.floor(ms / 60000) % 60)}:${part(Math.floor(ms / 1000) % 60)},${part(ms % 1000, 3)}`;
  };
  return cues.map((cue, index) => `${index + 1}\n${time(cue.start)} --> ${time(cue.end)}\n${cue.text}\n`).join('\n');
}

/** A starting point only: spreads sentences over the range by their length. */
export function cuesFromScript(script: string, length: number): Cue[] {
  const lines = script.split(/\n+|(?<=[.!?。！？])\s+/).map(line => line.replace(/\s+/g, ' ').trim()).filter(Boolean)
    .flatMap(line => { const parts: string[] = []; for (let rest = line; rest; rest = rest.slice(CUE_TEXT_LIMIT)) parts.push(rest.slice(0, CUE_TEXT_LIMIT)); return parts; }).slice(0, CUE_LIMIT);
  if (!lines.length || !(length > 0)) return [];
  const total = lines.reduce((sum, line) => sum + Math.max(1, line.length), 0);
  let used = 0;
  return lines.map(text => {
    const start = round(length * used / total);
    used += Math.max(1, text.length);
    return { start, end: round(length * used / total), text };
  }).filter(cue => cue.end - cue.start >= 0.07);
}

/** First problem in reading order, in the words the editor shows; '' when valid. */
export function cueProblem(cues: Cue[], length: number): string {
  if (!cues.length) return '자막 줄을 하나 이상 넣어 주세요.';
  if (cues.length > CUE_LIMIT) return `자막은 최대 ${CUE_LIMIT}줄까지 넣을 수 있습니다.`;
  let previous = 0;
  for (let index = 0; index < cues.length; index += 1) {
    const cue = cues[index], label = `${index + 1}번째 자막`;
    const text = cue.text.trim();
    if (!text) return `${label}의 내용을 입력해 주세요.`;
    if (Array.from(text).length > CUE_TEXT_LIMIT) return `${label}은 ${CUE_TEXT_LIMIT}자 이내로 줄여 주세요.`;
    if (text.split('\n').filter(line => line.trim()).length > 3) return `${label}은 3행 이내로 줄여 주세요.`;
    if (!Number.isFinite(cue.start) || !Number.isFinite(cue.end) || cue.start < 0) return `${label}의 시간을 0 이상의 숫자로 입력해 주세요.`;
    if (cue.end - cue.start < 0.07) return `${label}의 끝 시간은 시작보다 0.1초 이상 뒤여야 합니다.`;
    if (cue.start < previous - 0.03) return `${label}이 앞 자막과 겹칩니다. 시작 시간을 확인해 주세요.`;
    if (cue.end > length + 0.05) return `${label}이 선택 구간(${clock(length)})보다 깁니다.`;
    previous = cue.end;
  }
  return '';
}

export function activeCue(cues: Cue[], time: number): Cue | null {
  return cues.find(cue => time >= cue.start && time < cue.end) || null;
}

export function shiftCues(cues: Cue[], delta: number): Cue[] {
  return cues.map(cue => ({ ...cue, start: round(Math.max(0, cue.start + delta)), end: round(Math.max(0.1, cue.end + delta)) }));
}

export const sendableCues = (cues: Cue[]): Cue[] => cues.map(cue => ({ start: round(cue.start), end: round(cue.end), text: cue.text.split('\n').map(line => line.replace(/\s+/g, ' ').trim()).filter(Boolean).join('\n') }));
