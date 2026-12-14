/** Several ranges of one upload joined in order (pure helpers shared by the studio and tests). */
export interface Segment { start: number; end: number }

export const SEGMENT_LIMIT = 8;
export const MIN_SEGMENT = 0.5;

const tenth = (value: number) => Math.round(value * 10) / 10;

/** Segments only take effect from two ranges up; one range is the ordinary single clip. */
export function joinedSegments(segments?: Segment[] | null): Segment[] | null {
  return segments && segments.length >= 2 ? segments : null;
}

export function segmentsLength(segments: Segment[]): number {
  return segments.reduce((total, segment) => total + (segment.end - segment.start), 0);
}

/** The same limits the server checks; '' when the list can be sent. */
export function segmentProblem(segments: Segment[], duration: number, max = 180): string {
  if (segments.length > SEGMENT_LIMIT) return `구간은 최대 ${SEGMENT_LIMIT}개까지 이어 붙일 수 있습니다.`;
  for (const [index, segment] of segments.entries()) {
    if (!(segment.start >= 0) || !(segment.end > segment.start) || segment.end > duration + 0.05) return `${index + 1}번째 구간이 영상 밖이거나 끝이 시작보다 앞입니다.`;
    if (segment.end - segment.start < MIN_SEGMENT - 1e-6) return `${index + 1}번째 구간은 ${MIN_SEGMENT}초 이상이어야 합니다.`;
  }
  if (segmentsLength(segments) > max + 0.01) return `이어 붙인 구간의 합은 최대 ${max}초입니다.`;
  return '';
}

/** A new range from the current selection, rounded like the second fields. */
export function segmentFrom(start: number, end: number): Segment {
  return { start: tenth(start), end: tenth(end) };
}

/**
 * Position on the joined timeline for a source time. `hint` is the range being played in
 * order (ranges may overlap or repeat); otherwise the first range containing the time.
 */
export function timelineAt(segments: Segment[], time: number, hint: number | null = null): number | null {
  let offset = 0;
  const offsets = segments.map(segment => { const value = offset; offset += segment.end - segment.start; return value; });
  const inside = (index: number) => time >= segments[index].start - 0.05 && time <= segments[index].end + 0.05;
  const index = hint !== null && hint >= 0 && hint < segments.length && inside(hint) ? hint : segments.findIndex((_, item) => inside(item));
  if (index < 0) return null;
  return offsets[index] + Math.min(Math.max(0, time - segments[index].start), segments[index].end - segments[index].start);
}

/** Source time and range index for a joined-timeline position. */
export function sourceAt(segments: Segment[], position: number): { time: number; index: number } {
  let remaining = Math.max(0, position);
  for (const [index, segment] of segments.entries()) {
    const length = segment.end - segment.start;
    if (remaining <= length || index === segments.length - 1) return { time: segment.start + Math.min(remaining, length), index };
    remaining -= length;
  }
  return { time: 0, index: 0 };
}
