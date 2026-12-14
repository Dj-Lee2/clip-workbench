import { useCallback, useEffect, useRef, useState, type ChangeEvent } from 'react';
import { ArrowClockwise, ArrowDown, ArrowUp, DownloadSimple, FilmStrip, Microphone, MusicNotes, Play, Plus, Trash, UploadSimple } from '@phosphor-icons/react';
import { errorText, request } from './api';
import { Button, EmptyState, ErrorNotice, Modal, Skeleton } from './components';
import { clock, cueProblem, cuesFromScript, CUE_LIMIT, CUE_TEXT_LIMIT, parseSrt, shiftCues, toSrt } from './cues';
import { bytesText, durationText, sizeText } from './model';
import { MIN_SEGMENT, SEGMENT_LIMIT, segmentFrom, segmentProblem, segmentsLength, type Segment } from './segments';
import type { Asset, Cue, StorageUsage } from './types';
import './workspace-tools.css';

/** Two keyboard-operable handles on one track. Values stay the same seconds the number fields use. */
export function ClipRange({ duration, start, end, current, disabled, onStart, onEnd }: { duration: number; start: number; end: number; current: number; disabled?: boolean; onStart: (seconds: number) => void; onEnd: (seconds: number | null) => void }) {
  const max = Math.max(0.1, Math.floor(duration * 10) / 10);
  const from = Math.min(Math.max(0, Number.isFinite(start) ? start : 0), max);
  const to = Math.min(Math.max(from, Number.isFinite(end) ? end : max), max);
  const percent = (value: number) => `${Math.min(100, Math.max(0, value / max * 100))}%`;
  return <div className="clip-range" data-disabled={disabled || undefined}>
    <div className="clip-range-track" aria-hidden="true"><span className="clip-range-selected" style={{ left: percent(from), right: `calc(100% - ${percent(to)})` }} /><span className="clip-range-playhead" style={{ left: percent(current) }} /></div>
    <input type="range" className="clip-range-input" aria-label="구간 시작 지점" min={0} max={max} step={0.1} value={from} disabled={disabled} onChange={event => onStart(Math.min(Number(event.target.value), Math.max(0, to - 0.1)))} />
    <input type="range" className="clip-range-input" aria-label="구간 끝 지점" min={0} max={max} step={0.1} value={to} disabled={disabled} onChange={event => { const value = Math.max(Number(event.target.value), from + 0.1); onEnd(value >= max ? null : value); }} />
    <div className="clip-range-scale"><span>{clock(from)}</span><span className="clip-range-length">선택 {durationText(to - from)}</span><span>{clock(to)}</span></div>
  </div>;
}

/** Approximate areas the Shorts player covers with its own buttons and text. A reading aid only. */
export function SafeZone() {
  return <div className="safe-zone" aria-hidden="true"><span className="safe-zone-top" /><span className="safe-zone-side" /><span className="safe-zone-bottom"><em>앱 화면 요소가 가릴 수 있는 영역 · 근사</em></span></div>;
}

export function StorageMeter({ revision = '', compact = false }: { revision?: number | string; compact?: boolean }) {
  const [usage, setUsage] = useState<StorageUsage | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    request<StorageUsage>('/api/storage', { signal: controller.signal }).then(result => { if (!controller.signal.aborted && typeof result?.used_bytes === 'number') setUsage(result); }).catch(() => { /* An optional reading; the page works without it. */ });
    return () => controller.abort();
  }, [revision]);
  if (!usage) return null;
  const ratio = usage.limit_bytes ? Math.min(1, usage.used_bytes / usage.limit_bytes) : 0;
  const level = ratio >= 0.9 ? 'full' : ratio >= 0.7 ? 'high' : 'ok';
  return <div className={`storage-meter ${compact ? 'compact' : ''} ${level}`} role="group" aria-label="저장 공간 사용량">
    <div className="storage-meter-text"><strong>저장 공간</strong><span>{bytesText(usage.used_bytes)}{usage.limit_bytes ? ` / ${bytesText(usage.limit_bytes)}` : ''}</span></div>
    {usage.limit_bytes ? <progress value={ratio} max={1} aria-label="저장 공간 사용 비율" /> : null}
    <p>올린 영상 {usage.assets}개{usage.max_assets ? ` / ${usage.max_assets}` : ''} · 제작 기록 {usage.jobs}개{usage.max_jobs ? ` / ${usage.max_jobs}` : ''}{level !== 'ok' ? ' · 쓰지 않는 영상과 제작 기록을 삭제하면 공간이 늘어납니다.' : ''}</p>
  </div>;
}

/** Sources already uploaded to this workspace: reuse one without uploading again, or delete it. */
export function AssetPicker({ currentId, onClose, onSelect, onDeleted, kind = 'video' }: { currentId?: string; onClose: () => void; onSelect: (asset: Asset) => void; onDeleted: (id: string) => void; kind?: 'video' | 'audio' }) {
  const [all, setItems] = useState<Asset[] | null>(null);
  const audio = kind === 'audio';
  const items = all && all.filter(item => (item.kind === 'audio') === audio);
  const noun = audio ? '음악' : '영상';
  const [error, setError] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState('');
  const alive = useRef(true);
  const load = useCallback(async () => {
    setError('');
    try { const result = await request<{ items: Asset[] }>('/api/media'); if (alive.current) setItems(Array.isArray(result.items) ? result.items : []); }
    catch (failure) { if (alive.current) setError(errorText(failure)); }
  }, []);
  useEffect(() => { alive.current = true; void load(); return () => { alive.current = false; }; }, [load]);
  const remove = async (asset: Asset) => {
    if (busy) return;
    setBusy(asset.id); setError('');
    try {
      await request<{ ok: boolean }>(`/api/media/${asset.id}`, { method: 'DELETE' });
      if (!alive.current) return;
      onDeleted(asset.id); setConfirm(''); await load();
    } catch (failure) { if (alive.current) setError(errorText(failure)); }
    finally { if (alive.current) setBusy(''); }
  };
  return <Modal title={`올린 ${noun}에서 고르기`} wide onClose={onClose} busy={!!busy}>
    <p className="modal-context">이 브라우저 작업실에 올려 둔 {noun}입니다. 다시 올리지 않고 바로 사용할 수 있습니다.</p>
    <ErrorNotice onRetry={() => void load()}>{error}</ErrorNotice>
    {!items && !error ? <Skeleton rows={2} label={`올린 ${noun} 목록을 불러오는 중`} /> : items && !items.length ? <EmptyState icon={audio ? <MusicNotes size={28} /> : <FilmStrip size={28} />} title={`올려 둔 ${noun}이 없습니다`}>{noun} 파일을 올리면 여기에 보관되어 다시 고를 수 있습니다.</EmptyState> : <ul className="asset-list">{items?.map(asset => <li key={asset.id} className={asset.id === currentId ? 'current' : ''}>
      <div className="asset-icon">{audio ? <MusicNotes size={22} /> : <FilmStrip size={22} />}</div>
      <div className="asset-list-body"><strong>{asset.name}</strong><span>{durationText(asset.duration)}{audio ? '' : ` · ${asset.width} × ${asset.height}`} · {sizeText(asset.size)}{asset.has_audio || audio ? '' : ' · 소리 없음'}{asset.id === currentId ? ' · 지금 사용 중' : ''}</span></div>
      {confirm === asset.id ? <div className="asset-list-actions"><Button className="small" disabled={!!busy} onClick={() => setConfirm('')}>취소</Button><Button className="small danger" busy={busy === asset.id} onClick={() => void remove(asset)}><Trash size={16} />삭제 확인</Button></div>
        : <div className="asset-list-actions"><Button className="small primary" disabled={!!busy} onClick={() => onSelect(asset)}>{audio ? '이 음악 사용' : '이 영상 사용'}</Button><Button className="small" disabled={!!busy || asset.in_use} title={asset.in_use ? '이 영상으로 만드는 작업이 끝난 뒤 삭제할 수 있습니다.' : undefined} aria-label={`${asset.name} 삭제`} onClick={() => setConfirm(asset.id)}><Trash size={16} />삭제</Button></div>}
      {confirm === asset.id && <p className="asset-list-note">원본 파일만 삭제합니다. 이미 완성한 영상과 제작 기록은 그대로 남습니다.</p>}
    </li>)}</ul>}
    <div className="modal-actions"><Button onClick={() => void load()} disabled={!!busy}><ArrowClockwise size={17} />목록 새로고침</Button><Button onClick={onClose} disabled={!!busy}>닫기</Button></div>
  </Modal>;
}

/** Caption lines with the user's own times. Starts from the script or an SRT file; nothing is recognized from audio. */
export function CueEditor({ cues, setCues, script, length, currentTime, clipStart, onSeek, onRecognize, recognizing = false }: { cues: Cue[] | null; setCues: (cues: Cue[] | null) => void; script: string; length: number; currentTime: number; clipStart: number; onSeek: (seconds: number) => void; onRecognize?: () => Promise<{ cues: Cue[]; notice: string } | null>; recognizing?: boolean }) {
  const file = useRef<HTMLInputElement>(null);
  const [notice, setNotice] = useState('');
  const relative = Math.max(0, Math.round((currentTime - clipStart) * 10) / 10);
  const recognize = async () => {
    if (!onRecognize || recognizing) return;
    if (cues?.length && !window.confirm('지금 자막 줄을 음성 인식 결과로 바꿀까요?')) return;
    const result = await onRecognize();
    if (!result) return;
    if (result.cues.length) setCues(result.cues);
    setNotice(result.notice);
  };
  const importSrt = async (event: ChangeEvent<HTMLInputElement>) => {
    const selected = event.target.files?.[0]; event.target.value = '';
    if (!selected) return;
    if (selected.size > 512 * 1024) { setNotice('자막 파일은 512KB 이하만 가져올 수 있습니다.'); return; }
    const parsed = parseSrt(await selected.text());
    if (!parsed.length) { setNotice('시간과 내용이 있는 자막 줄을 찾지 못했습니다. SRT 형식인지 확인해 주세요.'); return; }
    setCues(parsed); setNotice(`자막 ${parsed.length}줄을 가져왔습니다. 시간은 선택 구간의 시작을 0초로 봅니다.`);
  };
  const fromScript = () => {
    if (!(length > 0)) { setNotice('먼저 영상을 불러와 사용할 구간을 정해 주세요.'); return; }
    const made = cuesFromScript(script, length);
    if (!made.length) { setNotice('먼저 위의 대본 · 자막 칸에 내용을 입력해 주세요.'); return; }
    setCues(made); setNotice(`대본을 ${made.length}줄로 나눠 길이에 따라 배치했습니다. 재생하며 시간을 맞춰 주세요.`);
  };
  const save = () => {
    if (!cues?.length) return;
    const url = URL.createObjectURL(new Blob(['\uFEFF' + toSrt(cues)], { type: 'application/x-subrip' }));
    const link = document.createElement('a'); link.href = url; link.download = 'captions.srt'; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const update = (index: number, patch: Partial<Cue>) => cues && setCues(cues.map((cue, at) => at === index ? { ...cue, ...patch } : cue));
  const number = (value: string) => { const parsed = Number(value); return Number.isFinite(parsed) ? Math.max(0, Math.round(parsed * 100) / 100) : 0; };
  const problem = cues ? cueProblem(cues, length) : '';
  return <details className="cue-editor" open={cues ? true : undefined}><summary>자막 시간 직접 맞추기{cues ? <span className="cue-count">{cues.length}줄 · 직접 맞춤</span> : <span className="cue-count">자동 배분</span>}</summary>
    <div className="cue-editor-body">
      <p className="inline-hint">자막이 나오는 시간을 줄마다 직접 정합니다. 선택 구간의 시작이 0초입니다. {onRecognize ? '‘말소리로 자막 만들기’는 이 서버 안에서 말소리를 글자로 바꿔 줄을 채웁니다. 틀린 곳은 고쳐 주세요.' : '음성 인식으로 맞추는 기능은 아닙니다.'}</p>
      <input ref={file} className="sr-only" type="file" accept=".srt,.vtt,text/plain" aria-label="자막 파일 선택" onChange={event => void importSrt(event)} />
      <div className="cue-toolbar">{onRecognize && <Button className="small primary" busy={recognizing} disabled={!length} onClick={() => void recognize()}><Microphone size={16} />{recognizing ? '말소리를 듣는 중…' : '말소리로 자막 만들기'}</Button>}<Button className="small" onClick={fromScript}>대본으로 줄 만들기</Button><Button className="small" onClick={() => file.current?.click()}><UploadSimple size={16} />SRT 파일 가져오기</Button>{cues && <><Button className="small" onClick={save} disabled={!cues.length}><DownloadSimple size={16} />SRT로 저장</Button><Button className="small" onClick={() => setCues(shiftCues(cues, -0.1))} aria-label="모든 자막 0.1초 앞당기기">전체 −0.1초</Button><Button className="small" onClick={() => setCues(shiftCues(cues, 0.1))} aria-label="모든 자막 0.1초 늦추기">전체 +0.1초</Button><Button className="small link-button" onClick={() => { setCues(null); setNotice('자동 배분으로 되돌렸습니다. 대본을 구간에 나누어 배치합니다.'); }}>자동 배분으로 되돌리기</Button></>}</div>
      {notice && <p className="inline-hint" role="status">{notice}</p>}
      {cues && <>
        <div className="cue-head" aria-hidden="true"><span /><span>시작(초)</span><span>끝(초)</span><span /></div>
        <ol className="cue-list">{cues.map((cue, index) => { const live = relative >= cue.start && relative < cue.end; return <li key={index} className={live ? 'live' : ''}>
          <span className="cue-number">{index + 1}</span>
          <label><span className="sr-only">{index + 1}번째 자막 시작(초)</span><input type="number" inputMode="decimal" step="0.1" min="0" value={cue.start} onChange={event => update(index, { start: number(event.target.value) })} /></label>
          <label><span className="sr-only">{index + 1}번째 자막 끝(초)</span><input type="number" inputMode="decimal" step="0.1" min="0" value={cue.end} onChange={event => update(index, { end: number(event.target.value) })} /></label>
          <label className="cue-text"><span className="sr-only">{index + 1}번째 자막 내용</span><textarea rows={cue.text.includes('\n') || cue.text.length > 22 ? 2 : 1} maxLength={CUE_TEXT_LIMIT} value={cue.text} onChange={event => update(index, { text: event.target.value })} /></label>
          <div className="cue-row-actions"><Button className="icon-button small ghost" aria-label={`${index + 1}번째 자막부터 재생`} title="이 줄부터 재생" onClick={() => onSeek(clipStart + cue.start)}><Play size={15} weight="fill" /></Button><Button className="small ghost" title="지금 재생 위치를 이 줄의 시작으로" aria-label={`${index + 1}번째 자막 시작을 재생 위치로`} onClick={() => update(index, { start: relative })}>시작</Button><Button className="small ghost" title="지금 재생 위치를 이 줄의 끝으로" aria-label={`${index + 1}번째 자막 끝을 재생 위치로`} onClick={() => update(index, { end: relative })}>끝</Button><Button className="icon-button small ghost" aria-label={`${index + 1}번째 자막 삭제`} title="줄 삭제" onClick={() => setCues(cues.filter((_, at) => at !== index))}><Trash size={15} /></Button></div>
        </li>; })}</ol>
        <div className="cue-footer"><Button className="small" disabled={cues.length >= CUE_LIMIT} onClick={() => { const last = cues[cues.length - 1]; const start = last ? last.end : 0; setCues([...cues, { start, end: Math.round(Math.min(Math.max(start + 1.5, start + 0.1), Math.max(length, start + 0.1)) * 100) / 100, text: '' }]); }}><Plus size={16} />줄 추가</Button><span className="inline-hint">재생 위치 {clock(relative)} · ‘시작’·‘끝’을 누르면 그 위치가 들어갑니다.</span></div>
        {problem && <p className="cue-problem" role="status">{problem}</p>}
      </>}
    </div>
  </details>;
}

/** Ranges of the same upload joined in order; the range handles above choose what "add" takes. */
export function SegmentList({ segments, setSegments, current, duration, max, onPlay, onPlayAll }: {
  segments: Segment[]; setSegments: (segments: Segment[] | null) => void; current: Segment | null; duration: number; max: number;
  onPlay: (segment: Segment) => void; onPlayAll: () => void;
}) {
  const total = segmentsLength(segments);
  const problem = segments.length >= 2 ? segmentProblem(segments, duration, max) : '';
  const tooShort = !!current && current.end - current.start < MIN_SEGMENT;
  const move = (index: number, by: number) => { const next = [...segments]; [next[index], next[index + by]] = [next[index + by], next[index]]; setSegments(next); };
  return <details className="segment-editor" open={segments.length ? true : undefined}>
    <summary>여러 구간 이어 붙이기{segments.length ? <span className="cue-count">{segments.length}개 · 합계 {clock(total)}</span> : <span className="cue-count muted">선택</span>}</summary>
    <p className="inline-hint">위에서 고른 구간을 차례로 추가하면 그 순서대로 이어 붙여 한 영상으로 만듭니다. 구간이 2개 이상일 때 적용됩니다.</p>
    <div className="cue-toolbar">
      <Button className="small" disabled={!current || tooShort || segments.length >= SEGMENT_LIMIT} title={tooShort ? `구간은 ${MIN_SEGMENT}초 이상이어야 합니다.` : undefined}
        onClick={() => current && setSegments([...segments, segmentFrom(current.start, current.end)])}><Plus size={16} />지금 구간 추가{current ? ` (${clock(current.start)}–${clock(current.end)})` : ''}</Button>
      {segments.length >= 2 && <Button className="small" onClick={onPlayAll}><Play size={16} />이어 붙인 순서로 재생</Button>}
      {segments.length > 0 && <Button className="small ghost" onClick={() => setSegments(null)}>구간 하나로 되돌리기</Button>}
    </div>
    {segments.length > 0 && <ol className="segment-list">{segments.map((segment, index) => <li key={`${index}-${segment.start}-${segment.end}`}>
      <span className="segment-index" aria-hidden="true">{index + 1}</span>
      <span className="numeric">{clock(segment.start)} → {clock(segment.end)} <span className="muted">· {(segment.end - segment.start).toFixed(1)}초</span></span>
      <span className="segment-actions">
        <Button className="icon-button small ghost" aria-label={`${index + 1}번째 구간 재생`} title="이 구간 재생" onClick={() => onPlay(segment)}><Play size={15} /></Button>
        <Button className="icon-button small ghost" aria-label={`${index + 1}번째 구간을 앞으로`} disabled={index === 0} onClick={() => move(index, -1)}><ArrowUp size={15} /></Button>
        <Button className="icon-button small ghost" aria-label={`${index + 1}번째 구간을 뒤로`} disabled={index === segments.length - 1} onClick={() => move(index, 1)}><ArrowDown size={15} /></Button>
        <Button className="icon-button small ghost" aria-label={`${index + 1}번째 구간 삭제`} onClick={() => setSegments(segments.length > 1 ? segments.filter((_, item) => item !== index) : null)}><Trash size={15} /></Button>
      </span>
    </li>)}</ol>}
    {segments.length === 1 && <p className="inline-hint">구간을 하나 더 추가하면 이어 붙입니다. 지금은 위의 한 구간으로 만듭니다.</p>}
    {problem && <p className="cue-problem" role="alert">{problem}</p>}
  </details>;
}
