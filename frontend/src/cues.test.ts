import { describe, expect, it } from 'vitest';
import { activeCue, clock, cueProblem, cuesFromScript, parseSrt, sendableCues, shiftCues, toSrt } from './cues';

describe('hand-timed caption helpers', () => {
  it('reads SRT and WebVTT text while dropping markup and unusable blocks', () => {
    const srt = '\uFEFF1\r\n00:00:00,200 --> 00:00:01,900\r\n<i>첫 줄</i>\r\n둘째  줄\r\n\r\n2\r\n00:00:02,000 --> 00:00:03,500 align:start\r\n{\\an8}끝 줄\r\n\r\n3\r\n00:00:05,000 --> 00:00:04,000\r\n뒤집힌 시간\r\n\r\n4\r\n00:00:06,000 --> 00:00:07,000\r\n\r\n';
    expect(parseSrt(srt)).toEqual([{ start: 0.2, end: 1.9, text: '첫 줄\n둘째 줄' }, { start: 2, end: 3.5, text: '끝 줄' }]);
    expect(parseSrt('WEBVTT\n\n00:01.000 --> 00:02.500\n자막\n\n01:00:00.000 --> 01:00:01.000\n한 시간 뒤')).toEqual([{ start: 1, end: 2.5, text: '자막' }, { start: 3600, end: 3601, text: '한 시간 뒤' }]);
    expect(parseSrt('시간 정보가 없는 글')).toEqual([]);
    expect(parseSrt('1\n00:00:01,000 --> 00:00:02,000\n1\n2\n3\n4')[0].text).toBe('1\n2\n3');
  });
  it('writes SRT that reads back to the same cues', () => {
    const cues = [{ start: 0, end: 1.25, text: '하나' }, { start: 61.5, end: 3723.004, text: '둘\n두 행' }];
    expect(toSrt(cues)).toBe('1\n00:00:00,000 --> 00:00:01,250\n하나\n\n2\n00:01:01,500 --> 01:02:03,004\n둘\n두 행\n');
    expect(parseSrt(toSrt(cues))).toEqual([{ start: 0, end: 1.25, text: '하나' }, { start: 61.5, end: 3723, text: '둘\n두 행' }]);
  });
  it('spreads script sentences over the range by length without gaps or overlap', () => {
    const cues = cuesFromScript('짧다. 이 문장은 조금 더 깁니다!\n마지막 줄', 10);
    expect(cues.map(cue => cue.text)).toEqual(['짧다.', '이 문장은 조금 더 깁니다!', '마지막 줄']);
    expect(cues[0].start).toBe(0);
    expect(cues[2].end).toBe(10);
    for (let index = 1; index < cues.length; index += 1) expect(cues[index].start).toBe(cues[index - 1].end);
    expect(cues[1].end - cues[1].start).toBeGreaterThan(cues[0].end - cues[0].start);
    expect(cueProblem(cues, 10)).toBe('');
    expect(cuesFromScript('  \n ', 10)).toEqual([]);
    expect(cuesFromScript('대본', 0)).toEqual([]);
    expect(cuesFromScript('가'.repeat(250), 30).map(cue => cue.text.length)).toEqual([120, 120, 10]);
  });
  it('names the first problem the server would also reject', () => {
    const ok = { start: 0, end: 1, text: '자막' };
    expect(cueProblem([], 5)).toContain('하나 이상');
    expect(cueProblem([{ ...ok, text: '  ' }], 5)).toContain('1번째 자막의 내용');
    expect(cueProblem([{ ...ok, text: '가'.repeat(121) }], 5)).toContain('120자');
    expect(cueProblem([{ ...ok, text: '1\n2\n3\n4' }], 5)).toContain('3행');
    expect(cueProblem([{ ...ok, start: -1 }], 5)).toContain('0 이상');
    expect(cueProblem([{ ...ok, end: 0.03 }], 5)).toContain('0.1초 이상');
    expect(cueProblem([ok, { start: 0.5, end: 2, text: '겹침' }], 5)).toContain('2번째 자막이 앞 자막과 겹칩니다');
    expect(cueProblem([{ start: 4, end: 6, text: '넘침' }], 5)).toContain('선택 구간');
    expect(cueProblem([ok, { start: 1, end: 5.04, text: '맞닿음과 끝 오차 허용' }], 5)).toBe('');
    expect(cueProblem(Array.from({ length: 301 }, (_, index) => ({ start: index, end: index + 0.5, text: '줄' })), 400)).toContain('최대 300줄');
  });
  it('finds the visible cue, shifts all cues and sends tidy text', () => {
    const cues = [{ start: 0.5, end: 1, text: '하나' }, { start: 1, end: 2, text: '둘' }];
    expect(activeCue(cues, 0.4)).toBeNull();
    expect(activeCue(cues, 0.5)?.text).toBe('하나');
    expect(activeCue(cues, 1)?.text).toBe('둘');
    expect(activeCue(cues, 2)).toBeNull();
    expect(shiftCues(cues, -0.7)).toEqual([{ start: 0, end: 0.3, text: '하나' }, { start: 0.3, end: 1.3, text: '둘' }]);
    expect(sendableCues([{ start: 0.123456, end: 1.999, text: '  앞뒤   공백 \n\n 둘째 ' }])).toEqual([{ start: 0.12, end: 2, text: '앞뒤 공백\n둘째' }]);
    expect([clock(0), clock(65.25), clock(NaN)]).toEqual(['0:00.0', '1:05.3', '0:00.0']);
  });
});
