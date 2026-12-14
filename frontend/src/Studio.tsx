import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type DragEvent } from 'react';
import { ArrowRight, Check, Copy, FilmStrip, FloppyDisk, FolderOpen, LinkSimple, Palette, Play, SlidersHorizontal, TextAlignLeft, UploadSimple, X } from '@phosphor-icons/react';
import { request, errorText, uploadFile } from './api';
import { activeCue, cueProblem, sendableCues } from './cues';
import { AssetPicker, ClipRange, CueEditor, SafeZone, SegmentList } from './workspace-tools';
import { joinedSegments, segmentProblem, segmentsLength, sourceAt, timelineAt } from './segments';
import { autoOriginalVolume, DEFAULT_MUSIC_VOLUME, soundRequest, SoundPanel, usePreviewMix } from './sound-panel';
import { ChatPanel, useChat } from './chat';
import { useTts, VoiceControls } from './tts';
import { contextSnapshot, sameContext, patchDraft } from './chat-editor';
import { MarkedText, StyleModeControls } from './shorts-starters';
import { ActionError, Button, ErrorNotice, Modal, Note, PageHeading } from './components';
import { JobResult } from './Jobs';
import { durationText, makeScriptPrompt, presetPayload, safeMediaUrl, safeSourceUrl, sizeText, validateClip } from './model';
import { Link } from './router';
import { useStore } from './store';
import type { Asset, Cue, Draft, Job, Preset } from './types';

export function Studio({ active }: { active: boolean }) {
  const { boot, draft, setDraft, geminiVoiceSelection, run, actions, toast, setToast, jobs, updateJobs, activeJob, setActiveJob, updatePresets, studioStyle: style, setStudioStyle: setStyle } = useStore();
  const chat = useChat();
  const [manual, setManual] = useState(false);
  const [jobLinkError, setJobLinkError] = useState('');
  const jobLink = useRef<{id: string; conversation: string | null} | null>(null);
  const liveSave = useRef('');
  liveSave.current = JSON.stringify([draft.preset_id, style, active, chat?.activeIds.studio]);
  const pendingSave = useRef<Preset | null>(null);
  const [switchStyle, setSwitchStyle] = useState<Preset | null>(null);
  const [saveOpen, setSaveOpen] = useState(false);
  const [presetName, setPresetName] = useState('');
  const [presetError, setPresetError] = useState('');
  const [inputError, setInputError] = useState('');
  const [uploadError, setUploadError] = useState('');
  const [previewError, setPreviewError] = useState('');
  const [dragging, setDragging] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [promptOpen, setPromptOpen] = useState(false);
  const [prompt, setPrompt] = useState('');
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [safeZone, setSafeZone] = useState(false);
  const [largePreview, setLargePreview] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const player = useRef<HTMLVideoElement>(null);
  const musicPlayer = useRef<HTMLAudioElement>(null);
  const presets = boot?.presets || [];
  const chosen = presets.find(preset => preset.id === draft.preset_id) || presets[0];
  // Content identity, not just ID: a saved preset can be updated in the preset workspace.
  const chosenVersion = chosen ? JSON.stringify(chosen) : '';
  const previousChosen = useRef<Preset | null>(null);
  useEffect(() => {
    const before = previousChosen.current;
    if (chosen) setStyle(current => !current || !before || JSON.stringify(presetPayload(current)) === JSON.stringify(presetPayload(before)) ? { ...chosen } : current);
    previousChosen.current = chosen || null;
  }, [chosenVersion, setStyle]);
  useEffect(() => { if (!active) { player.current?.pause(); setSaveOpen(false); setPromptOpen(false); setDragging(false); setPickerOpen(false); } }, [active]);
  useEffect(() => { setPreviewError(''); setCurrentTime(0); }, [draft.asset?.id]);
  const change = <K extends keyof Draft>(key: K, value: Draft[K]) => setDraft(current => ({ ...current, [key]: value }));
  const dirty = !!(style && chosen && JSON.stringify(presetPayload(style)) !== JSON.stringify(presetPayload(chosen)));
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', warn); return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);
  const selectStyle = (preset: Preset) => { if (dirty) setSwitchStyle(preset); else { change('preset_id', preset.id); setStyle({ ...preset }); } };
  const clip = draft.asset ? validateClip(draft.start, draft.end, draft.asset.duration, boot?.limits.max_seconds || 180) : null;
  // Two or more ranges are joined in order; the single range above stays the "add" selection.
  const joined = joinedSegments(draft.segments);
  const playlist = useRef<number | null>(null);
  const stopAt = useRef<number | null>(null);
  const outputLength = joined ? segmentsLength(joined) : clip && !clip.error ? clip.length : 0;
  const segmentError = joined && draft.asset ? segmentProblem(joined, draft.asset.duration, boot?.limits.max_seconds || 180) : '';
  const timelineTime = joined ? timelineAt(joined, currentTime, playlist.current) : currentTime - (clip && !clip.error ? clip.start : 0);
  const windows = /^win/i.test(boot?.platform || '');
  const voices = boot?.voices || [];
  // Runtime platform wins over a voice selection left in the in-memory draft.
  const ttsMode = draft.tts_mode === 'gemini' ? 'gemini' : windows ? draft.tts_mode : 'none';
  const tts = useTts({active, script: draft.script, mode: ttsMode, clipLength: joined ? outputLength : clip && !clip.error && draft.asset ? Math.min(clip.end ?? draft.asset.duration, draft.asset.duration) - clip.start : undefined});
  const appliedVoiceSelection = useRef(0);
  useLayoutEffect(() => {
    if (!active || !geminiVoiceSelection || appliedVoiceSelection.current === geminiVoiceSelection.revision) return;
    appliedVoiceSelection.current = geminiVoiceSelection.revision;
    // Keep the existing useTts owner/receipt alive: pending requests retain
    // their original payload, while a changed voice invalidates old audio.
    tts.setVoice(geminiVoiceSelection.id);
    setDraft(current => current.tts_mode === 'gemini' ? current : { ...current, tts_mode: 'gemini' });
  }, [active, geminiVoiceSelection, setDraft, tts.setVoice]);
  const voiceControls = <VoiceControls active={active} tts={tts} mode={ttsMode} setMode={mode => change('tts_mode', mode)} windows={windows} voices={voices} localVoice={draft.voice_id} setLocalVoice={id => change('voice_id', id)} platform={boot?.platform || '현재 환경'} voiceNotice={boot?.voice_notice} script={draft.script} setScript={script => change('script', script)} chat={!manual} />;
  const currentJob = jobs.find(job => job.id === activeJob);
  const uploadBusy = actions.upload?.busy;
  const sourceUrl = safeMediaUrl(draft.asset?.url);
  const titlePreview = draft.title.trim();
  // Hand-timed captions follow the playhead; the automatic mode keeps its static first-line sample.
  const captionPreview = draft.cues ? (timelineTime === null ? '' : activeCue(draft.cues, timelineTime)?.text || '') : draft.script.trim().split(/\n/).find(Boolean)?.slice(0, 100) || '';
  usePreviewMix(player, musicPlayer, { originalGain: draft.mute_original ? 0 : (draft.original_volume ?? autoOriginalVolume(ttsMode !== 'none')) / 100,
    musicGain: (draft.music_volume ?? DEFAULT_MUSIC_VOLUME) / 100, clipStart: clip && !clip.error ? clip.start : 0, musicId: draft.music?.id, sourceId: draft.asset?.id,
    timeline: joined ? time => timelineAt(joined, time, playlist.current) ?? 0 : undefined });
  const seek = (seconds: number, play = false) => {
    if (!player.current || !Number.isFinite(seconds)) return;
    player.current.currentTime = Math.max(0, seconds); setCurrentTime(Math.max(0, seconds));
    if (play) void player.current.play().catch(() => setPreviewError('브라우저에서 이 원본을 재생하지 못했습니다. 다른 코덱의 파일을 사용하거나 제작 결과를 확인해 주세요.'));
  };
  const uploadStatus = uploadBusy && uploadProgress !== null ? <div className="upload-progress" role="status"><progress value={uploadProgress} max={1} aria-label="영상 업로드 진행률" /><span>{uploadProgress >= 1 ? '전송 완료 · 서버에서 영상을 확인하는 중…' : `${Math.round(uploadProgress * 100)}% 전송 중`}</span></div> : null;
  const upload = async (file?: File) => {
    if (!file || uploadBusy) return;
    setUploadError('');
    if (!file.size) { setUploadError('비어 있는 파일은 사용할 수 없습니다.'); return; }
    if (file.size > (boot?.limits.upload_mb || 300) * 1024 * 1024) { setUploadError(`파일은 최대 ${boot?.limits.upload_mb || 300} MB까지 올릴 수 있습니다.`); return; }
    const body = new FormData(); body.append('file', file);
    setUploadProgress(0);
    const asset = await run('upload', () => uploadFile<Asset>('/api/media', body, setUploadProgress), '내 영상 파일을 불러왔습니다.');
    setUploadProgress(null);
    if (asset?.kind === 'audio') { setDraft(current => ({ ...current, music: asset })); setToast('음악 파일은 배경음악으로 넣었습니다.'); return; }
    if (asset) { setDraft(current => ({ ...current, asset, demo: false, start: '0', end: '' })); setActiveJob(null); }
  };
  const demo = async () => {
    setUploadError('');
    const asset = await run('upload', () => request<Asset>('/api/media/demo', { method: 'POST', body: {}, timeout: 120000 }), '기능 확인용 예제를 생성했습니다.');
    if (asset) { setDraft(current => ({ ...current, asset, demo: true, start: '0', end: '' })); setActiveJob(null); }
  };
  const drop = (event: DragEvent) => { event.preventDefault(); setDragging(false); if (event.dataTransfer.files.length > 1) { setUploadError('한 번에 영상 파일 하나를 선택해 주세요.'); return; } void upload(event.dataTransfer.files[0]); };
  // Local speech-to-text of the chosen range(s); the result only fills the editable caption lines.
  const recognize = async () => {
    if (!draft.asset) return null;
    const range = joined ? { start: joined[0].start, end: joined[0].end, segments: joined } : { start: clip?.start ?? 0, end: clip?.end ?? null };
    return await run('asr', () => request<{ cues: Cue[]; notice: string }>('/api/asr', { method: 'POST', body: { asset_id: draft.asset!.id, ...range }, timeout: 300000 }), '말소리를 자막 줄로 바꿨습니다. 글자와 시간을 확인해 주세요.') ?? null;
  };
  const playClip = async () => {
    if (!player.current || !clip || clip.error) return;
    playlist.current = null; stopAt.current = null;
    setPreviewError(''); player.current.currentTime = clip.start;
    try { await player.current.play(); } catch { setPreviewError('브라우저에서 이 원본을 재생하지 못했습니다. 다른 코덱의 파일을 사용하거나 제작 결과를 확인해 주세요.'); }
  };
  const copyPrompt = async () => {
    const text = makeScriptPrompt(draft.title, draft.script, draft.reference); setPrompt(text);
    const result = await run('copy-prompt', async () => {
      if (!navigator.clipboard?.writeText) throw new Error('자동 복사를 사용할 수 없습니다. 아래 프롬프트를 선택해 직접 복사해 주세요.');
      await navigator.clipboard.writeText(text); return true;
    }, '대본 프롬프트를 복사했습니다. 원하는 AI에 직접 붙여넣어 주세요.');
    if (!result) setPromptOpen(true);
  };
  const savePreset = async () => {
    if (!style) return;
    if (!presetName.trim()) { setPresetError('프리셋 이름을 입력해 주세요.'); return; }
    setPresetError('');
    const snapshot = liveSave.current;
    const payload = { ...presetPayload(style), name: presetName.trim(), description: '직접 설정해 저장한 프리셋' };
    const saved = await run('preset-save', async () => {
      const prior = pendingSave.current;
      const acknowledged = prior && JSON.stringify(presetPayload(prior)) === JSON.stringify(payload) ? prior : await request<Preset>('/api/presets', { method: 'POST', body: payload });
      const expected = { ...payload, id: acknowledged.id };
      pendingSave.current = expected;
      const readback = await request<{items: Preset[]}>('/api/presets');
      const verified = readback.items.find(item => item.id === acknowledged.id);
      if (!verified || JSON.stringify(presetPayload(verified)) !== JSON.stringify(presetPayload(expected))) throw new Error('저장 결과를 아직 확인하지 못했습니다. 다시 눌러 확인해 주세요.');
      updatePresets(readback.items); pendingSave.current = null; return verified;
    }, '새 프리셋 저장을 확인했습니다.');
    if (saved && liveSave.current === snapshot) { change('preset_id', saved.id); setStyle(saved); setSaveOpen(false); }
  };
  const createJob = async () => {
    setInputError('');
    if (!draft.asset) { setInputError('먼저 사용할 내 영상 파일을 불러와 주세요.'); return; }
    if (!chosen || !style) { setInputError('프리셋을 선택해 주세요.'); return; }
    if (dirty) { setInputError('바꾼 스타일을 새 프리셋으로 저장한 다음 제작해 주세요.'); return; }
    if (clip?.error) { setInputError(clip.error); return; }
    if (tts.renderReason) { setInputError(tts.renderReason); return; }
    if (draft.cues && ttsMode === 'windows') { setInputError('Windows 음성은 문장별 길이로 자막을 맞춥니다. 직접 맞춘 자막 시간은 ‘자동 배분으로 되돌리기’ 후 사용할 수 있습니다.'); return; }
    if (segmentError) { setInputError(segmentError); return; }
    if (draft.cues) { const problem = cueProblem(draft.cues, outputLength); if (problem) { setInputError(problem); return; } }
    if (ttsMode === 'windows' && (!draft.voice_id || !voices.some(voice => voice.id === draft.voice_id))) { setInputError('사용할 수 있는 Windows 로컬 음성을 선택해 주세요.'); return; }
    if (ttsMode === 'windows' && !draft.script.trim()) { setInputError('음성으로 읽을 대본을 입력해 주세요.'); return; }
    const body = { asset_id: draft.asset.id, project_name: draft.project_name.trim() || draft.title.trim() || '새 영상', title: draft.title.trim(), script: draft.script.trim(), preset_id: chosen.id, ...(joined ? { start: joined[0].start, end: joined[0].end, segments: joined } : { start: clip?.start ?? 0, end: clip?.end ?? null }), mute_original: draft.mute_original, tts_mode: ttsMode, voice_id: ttsMode === 'gemini' ? tts.voice : ttsMode === 'windows' ? draft.voice_id : null, ...(ttsMode === 'gemini' ? {tts_audio_id: tts.ready!.audio_id, tts_tempo: tts.tempo} : {}), ...(draft.quality === '1080p' ? { quality: '1080p' as const } : {}), ...soundRequest(draft), ...(draft.cues ? { cues: sendableCues(draft.cues) } : {}) };
    const conversationId = chat?.activeIds.studio || null;
    const response = await run('render', () => request<Pick<Job, 'id' | 'status' | 'progress' | 'message'>>('/api/jobs', { method: 'POST', body }), '제작 작업을 시작했습니다. 다른 화면에서도 진행 상황을 유지합니다.');
    if (response) {
      const job: Job = { ...response, title: body.project_name, asset_id: body.asset_id, created_at: new Date().toISOString(), result: null, downloads: null, error: null };
      updateJobs([job]); setActiveJob(job.id);
      if (conversationId && chat) { jobLink.current = { id: job.id, conversation: conversationId }; try { await chat.attachJob('studio', job.id, conversationId); jobLink.current = null; setJobLinkError(''); } catch (error) { setJobLinkError(errorText(error)); } }
    }
  };
  return <div className={`studio-workspace ${manual ? 'manual-open' : ''}`}>
    <PageHeading eyebrow="영상 작업 공간" title="영상 제작" description="내 영상에 제목과 자막을 더하고, 세로 영상과 CapCut 초안으로 내보내세요." action={<Link to="/projects" className="button">제작 기록<ArrowRight size={18} /></Link>} />
    {toast && active && <div className="studio-inline-status" role="status"><span>{toast}</span><Button className="icon-button ghost" aria-label="알림 닫기" onClick={() => setToast('')}>닫기</Button></div>}
    {draft.reference && <div className="reference-strip"><LinkSimple size={20} /><div><span>참고 소재 · 영상 파일과 별개입니다</span><strong>{safeSourceUrl(draft.reference.url) ? <a href={safeSourceUrl(draft.reference.url)} target="_blank" rel="noopener noreferrer">{draft.reference.title}</a> : draft.reference.title}</strong><p>제작할 영상은 아래에서 직접 선택해 주세요. 참고 영상은 다운로드하지 않습니다.</p></div><Button className="ghost icon-button" onClick={() => change('reference', null)} aria-label="참고 소재 연결 해제"><X size={19} /></Button></div>}
    <Button className="studio-manual-toggle" aria-expanded={manual} onClick={() => setManual(value => !value)}>{manual ? 'AI 대화로 돌아가기' : '직접 조정'}</Button>
    <div className={`studio-layout ${draft.asset ? 'has-media' : 'no-media'}`}>
      <div className="studio-chat" hidden={manual}><ChatPanel mode="studio" active={active && !manual} contextIdentity={draft.preset_id} context={contextSnapshot(style, draft)} busy={!!actions['preset-save']?.busy} applyProposal={(proposal, submitted) => {
        if (!active || actions['preset-save']?.busy || !sameContext(contextSnapshot(style, draft), submitted)) return false;
        setStyle(current => current ? { ...current, ...proposal.preset_patch, id: current.id } : current);
        setDraft(current => patchDraft(current, proposal.draft_patch)); return true;
      }} videoAction={<Button disabled={uploadBusy} onClick={() => fileInput.current?.click()}>내 영상 첨부</Button>} />
      {!manual && voiceControls}<div className="chat-render-actions"><Button className="primary" busy={actions.render?.busy} disabled={!draft.asset || !chosen || dirty || !boot?.ffmpeg_ready || !!clip?.error || !!tts.renderReason || uploadBusy || !!actions['preset-save']?.busy} onClick={() => void createJob()}>영상 만들기</Button>{dirty && <Button onClick={() => { setPresetName(`${style?.name} 복사`); setPresetError(''); setSaveOpen(true); }}>새 프리셋으로 저장</Button>}<Button disabled={uploadBusy} onClick={() => setPickerOpen(true)}><FolderOpen size={17} />올린 영상에서 고르기</Button>{!manual && uploadStatus}<span className="inline-hint">{draft.asset ? draft.asset.name : '먼저 내 영상을 첨부해 주세요.'}{dirty ? ' 변경한 스타일은 저장 확인 후 제작할 수 있습니다.' : ''}{!manual && tts.renderReason ? ` ${tts.renderReason}` : ''}</span></div><ErrorNotice>{inputError}</ErrorNotice><ActionError name="render" /><ActionError name="upload" /><ErrorNotice>{uploadError}</ErrorNotice></div>
      <div className="studio-editor" hidden={!manual}>
        <section className="panel editor-section" aria-labelledby="source-heading"><div className="section-heading"><h2 id="source-heading"><UploadSimple size={20} />영상 파일</h2><span className="muted">최대 {boot?.limits.upload_mb || 300} MB</span></div>
          <input className="sr-only" id="video-file" type="file" ref={fileInput} accept="video/*,.mp4,.mov,.mkv,.webm,.m4v,.avi" onChange={event => { void upload(event.target.files?.[0]); event.target.value = ''; }} disabled={uploadBusy} aria-label="내 영상 파일 선택" />
          {draft.asset ? <div className="asset-selected"><div className="asset-icon"><FilmStrip size={24} /></div><div><strong>{draft.demo ? '기능 확인용 예제' : draft.asset.name}</strong><p>{durationText(draft.asset.duration)} · {draft.asset.width} × {draft.asset.height} · {sizeText(draft.asset.size)}{!draft.asset.has_audio ? ' · 원본 소리 없음' : ''}</p></div><Button className="small" busy={uploadBusy} onClick={() => fileInput.current?.click()}>{uploadBusy ? '파일 확인 중…' : '파일 바꾸기'}</Button></div> : <div className={`upload-zone ${dragging ? 'dragging' : ''}`} onDragOver={event => { event.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={drop} aria-busy={uploadBusy || undefined}><UploadSimple size={30} weight="light" /><strong>{uploadBusy ? '파일을 가져와 확인하고 있습니다…' : '내 영상 파일을 끌어 놓으세요'}</strong><p>직접 촬영했거나 사용할 권한이 있는 영상</p>{manual && uploadStatus}<div className="source-choices"><Button className="primary" busy={uploadBusy} onClick={() => fileInput.current?.click()}><UploadSimple size={18} />파일 선택</Button><Button disabled={uploadBusy} onClick={() => setPickerOpen(true)}><FolderOpen size={18} />올린 영상에서 고르기</Button></div></div>}
          {draft.asset && manual && uploadStatus}
          <div className="upload-help"><span>{boot?.deployment_mode === 'web' ? boot.storage_notice || '영상과 결과물은 VPS의 브라우저별 작업실에 저장됩니다.' : '파일은 이 PC의 작업실 저장소에 보관합니다.'}</span><span className="upload-help-actions">{draft.asset && <Button className="link-button" disabled={uploadBusy} onClick={() => setPickerOpen(true)}>올린 영상에서 고르기</Button>}<Button className="link-button" busy={uploadBusy} onClick={() => void demo()}>기능 확인용 예제</Button></span></div><ErrorNotice>{uploadError}</ErrorNotice><ActionError name="upload" />
          {draft.asset && <ClipRange duration={draft.asset.duration} start={Number(draft.start)} end={draft.end.trim() ? Number(draft.end) : draft.asset.duration} current={currentTime} onStart={value => { change('start', value.toFixed(1)); seek(value); }} onEnd={value => { change('end', value === null ? '' : value.toFixed(1)); seek(value ?? draft.asset!.duration); }} />}
          {draft.asset && <div className="clip-fields"><div className="field"><label htmlFor="clip-start">시작 시간 (초)</label><input id="clip-start" type="number" inputMode="decimal" step="0.1" min="0" max={draft.asset.duration} value={draft.start} onChange={event => change('start', event.target.value)} /><Button className="link-button align-start" onClick={() => change('start', currentTime.toFixed(1))}>재생 위치 사용</Button></div><div className="field"><label htmlFor="clip-end">종료 시간 (초)</label><input id="clip-end" type="number" inputMode="decimal" step="0.1" min="0" max={draft.asset.duration} value={draft.end} onChange={event => change('end', event.target.value)} placeholder={`${draft.asset.duration.toFixed(1)} (끝까지)`} /><Button className="link-button align-start" onClick={() => change('end', currentTime.toFixed(1))}>재생 위치 사용</Button></div><p className={`clip-length ${clip?.error ? 'text-error' : ''}`}>{clip?.error || `선택 구간 ${durationText(clip?.length)} · 최대 ${boot?.limits.max_seconds || 180}초`}</p></div>}
          {draft.asset && <SegmentList segments={draft.segments ?? []} setSegments={segments => change('segments', segments)} current={clip && !clip.error ? { start: clip.start, end: clip.end ?? draft.asset.duration } : null} duration={draft.asset.duration} max={boot?.limits.max_seconds || 180}
            onPlay={segment => { playlist.current = null; stopAt.current = segment.end; seek(segment.start, true); }} onPlayAll={() => { if (!joined) return; stopAt.current = null; playlist.current = 0; seek(joined[0].start, true); }} />}
        </section>
        <section className="panel editor-section" aria-labelledby="script-heading"><div className="section-heading"><h2 id="script-heading"><TextAlignLeft size={20} />제목과 대본</h2><Button className="small" onClick={() => void copyPrompt()} busy={actions['copy-prompt']?.busy}><Copy size={17} />대본 프롬프트 복사</Button></div>
          <div className="field"><label htmlFor="project-name">작업 이름 <span className="optional">선택</span></label><input id="project-name" value={draft.project_name} onChange={event => change('project_name', event.target.value)} maxLength={100} placeholder="비워 두면 영상 제목을 사용합니다" /></div>
          <div className="field"><label htmlFor="video-title">화면에 표시할 제목 <span className="optional">선택</span></label><input id="video-title" value={draft.title} onChange={event => change('title', event.target.value)} maxLength={120} placeholder="영상의 핵심을 짧게 적어 주세요" /><div className="field-meta"><span>{style?.title_style === 'hidden' ? '제목은 영상에 표시하지 않습니다.' : '영상 상단에 표시합니다.'}</span><span>{draft.title.length} / 120</span></div></div>
          <div className="field"><label htmlFor="video-script">대본 · 자막</label><textarea id="video-script" value={draft.script} onChange={event => change('script', event.target.value)} maxLength={6000} rows={7} placeholder={'자막으로 넣을 내용을 직접 입력하세요.\n짧은 문장이나 줄 단위로 나누면 읽기 좋습니다.'} /><div className="field-meta"><span>직접 입력한 내용만 사용합니다. 비워 두면 자막 없이 만듭니다.</span><span>{draft.script.length} / 6,000</span></div></div>
          <CueEditor cues={draft.cues ?? null} setCues={cues => change('cues', cues)} script={draft.script} length={draft.asset ? outputLength : 0} currentTime={joined ? timelineTime ?? 0 : currentTime} clipStart={joined ? 0 : clip && !clip.error ? clip.start : 0} onRecognize={boot?.asr?.ready && draft.asset?.has_audio ? recognize : undefined} recognizing={!!actions.asr?.busy} onSeek={seconds => { if (joined) { const at = sourceAt(joined, seconds); playlist.current = at.index; stopAt.current = null; seek(at.time, true); } else seek(seconds, true); }} />
          <p className="inline-hint">‘대본 프롬프트 복사’는 입력한 내용을 복사만 합니다. AI 호출·추론은 하지 않습니다.</p>
          {manual && voiceControls}
          <SoundPanel draft={draft} change={patch => setDraft(current => ({ ...current, ...patch }))} withVoice={ttsMode !== 'none'} uploadLimitMb={boot?.limits.upload_mb || 300} active={active} />
          <Note>{draft.cues ? '자막 시간은 직접 맞춘 값을 그대로 사용합니다. 원본 음성을 인식하거나 말소리에 자동으로 맞추지 않습니다.' : ttsMode === 'gemini' ? 'Google 음성 길이를 기준으로 자막을 나누어 배치한 예상값입니다. 말소리 정밀 정렬은 하지 않습니다.' : ttsMode === 'none' ? '자막 시간은 대본을 선택 구간에 나누어 배치한 예상값입니다. 원본 음성을 인식하거나 말소리에 맞추지 않습니다.' : '자막 시간은 로컬 합성 음성의 실제 길이를 기준으로 맞춥니다. 원본 음성 인식은 하지 않습니다.'}</Note>
        </section>
        <section className="panel editor-section" aria-labelledby="preset-heading"><div className="section-heading"><h2 id="preset-heading"><Palette size={20} />영상 스타일</h2><span className="muted">직접 만든 프리셋</span></div>
          <div className="preset-list" role="group" aria-label="영상 스타일 프리셋">{presets.map(preset => <button type="button" className={`preset-option ${chosen?.id === preset.id ? 'selected' : ''}`} key={preset.id} aria-pressed={chosen?.id === preset.id} onClick={() => selectStyle(preset)}><span className="preset-swatch" style={{ background: preset.background }}><span style={{ background: preset.title_color }} /><span style={{ background: preset.accent }} /><span style={{ background: preset.caption_color }} /></span><span><strong>{preset.name}</strong><small>{preset.description}</small></span>{chosen?.id === preset.id && <Check size={18} />}</button>)}</div>
          {!presets.length && <ErrorNotice>프리셋을 불러오지 못했습니다. 설정에서 연결을 다시 확인해 주세요.</ErrorNotice>}
          {style && <details className="style-details"><summary><SlidersHorizontal size={18} />스타일 세부 조정{dirty && <span className="unsaved-badge">저장 전</span>}</summary><div className="style-fields"><div className="color-fields">{([['background', '배경'], ['title_color', '제목'], ['caption_color', '자막'], ['accent', '강조']] as const).map(([key, label]) => <div className="field" key={key}><label htmlFor={`color-${key}`}>{label} 색상</label><div className="color-control"><span className="color-chip" aria-hidden="true" style={{ background: style[key] }} /><input id={`color-${key}`} type="color" value={style[key]} onChange={event => setStyle(current => current ? { ...current, [key]: event.target.value } : current)} /><span>{style[key].toUpperCase()}</span></div></div>)}</div><div className="style-range-fields"><div className="field"><label htmlFor="caption-size">자막 크기 <span className="numeric">{style.font_size}px</span></label><input id="caption-size" type="range" min="24" max="64" step="1" value={style.font_size} onChange={event => setStyle(current => current ? { ...current, font_size: Number(event.target.value) } : current)} /></div><div className="field"><label htmlFor="caption-position">자막 위치 <span className="numeric">상단에서 {Math.round(style.caption_y * 100)}%</span></label><input id="caption-position" type="range" min="0.55" max="0.92" step="0.01" value={style.caption_y} onChange={event => setStyle(current => current ? { ...current, caption_y: Number(event.target.value) } : current)} /></div><div className="field"><label htmlFor="video-fit">원본 배치</label><select id="video-fit" value={style.fit} onChange={event => setStyle(current => current ? { ...current, fit: event.target.value as 'contain' | 'cover' } : current)}><option value="contain">전체 보이기 · 여백 유지</option><option value="cover">화면 채우기 · 일부 잘림</option></select></div></div><StyleModeControls preset={style} prefix="studio-mode" change={(key, value) => setStyle(current => current ? { ...current, [key]: value } : current)} /><div className="style-save"><p className="inline-hint">바꾼 스타일은 새 프리셋으로 저장해야 제작에 반영됩니다.</p><Button onClick={() => { setPresetName(`${style.name} 복사`); setPresetError(''); setSaveOpen(true); }}><FloppyDisk size={18} />새 프리셋으로 저장</Button></div></div></details>}
        </section>
        <div className="render-bar"><div><strong>세로 영상으로 내보내기</strong><span>{draft.quality === '1080p' ? '1080 × 1920' : '720 × 1280'} · MP4 + SRT + CapCut 초안</span>{draft.quality === '1080p' && <span className="quality-note">720p보다 만드는 시간과 파일 크기가 약 1.5~1.8배입니다. 원본이 크거나 구간이 길어 실패하면 720p로 만들어 주세요.</span>}</div><div className="output-quality"><label htmlFor="output-quality">출력 화질</label><select id="output-quality" value={draft.quality ?? '720p'} onChange={event => change('quality', event.target.value === '1080p' ? '1080p' : '720p')}><option value="720p">720p · 빠르게</option><option value="1080p">1080p · 선명하게</option></select></div><Button className="primary" busy={actions.render?.busy} disabled={!draft.asset || !chosen || dirty || !boot?.ffmpeg_ready || !!clip?.error || !!tts.renderReason || uploadBusy} onClick={() => void createJob()}><FilmStrip size={20} />{actions.render?.busy ? '작업 시작 중…' : '영상 만들기'}</Button></div>
        {manual && tts.renderReason && <p className="inline-hint">{tts.renderReason}</p>}{dirty && <p className="inline-hint">변경한 스타일을 저장하면 ‘영상 만들기’가 활성화됩니다.</p>}{!boot?.ffmpeg_ready && <ErrorNotice>영상 처리 엔진을 사용할 수 없습니다. 설정에서 연결 상태를 확인해 주세요.</ErrorNotice>}<ErrorNotice>{inputError}</ErrorNotice><ActionError name="render" />
      </div>
      {<aside className={`preview-column ${largePreview && draft.asset ? 'preview-large' : ''}`} aria-label="영상 미리보기"><div className="preview-sticky"><div className="section-heading"><h2>편집 미리보기</h2><span className="subtle-badge">9:16</span></div><div className="preview-frame" data-font={style?.font ?? 'gothic'} data-caption-style={style?.caption_style ?? 'box'} data-title-style={style?.title_style ?? 'banner'} style={{ background: style?.background || '#e9edf3', '--preview-background': style?.background || '#e9edf3', '--preview-caption-color': style?.caption_color, '--preview-title-color': style?.title_color, '--preview-caption-size': `${(style?.font_size || 36) / 2.65}px` } as CSSProperties}>{draft.asset && sourceUrl ? <>{draft.music && safeMediaUrl(draft.music.url) && <audio ref={musicPlayer} src={safeMediaUrl(draft.music.url)} preload="auto" hidden />}<video key={draft.asset.id} ref={player} src={sourceUrl} controls playsInline muted={draft.mute_original} preload="metadata" style={{ objectFit: style?.fit || 'contain' }} onLoadedMetadata={() => { if (player.current) player.current.currentTime = Number(draft.start) || 0; }} onTimeUpdate={event => { const element = event.currentTarget, time = element.currentTime; setCurrentTime(time); if (element.paused) return;
            if (joined && playlist.current !== null) { const index = playlist.current, segment = joined[index]; if (!segment) { playlist.current = null; return; } if (time >= segment.end - 0.04) { if (index + 1 < joined.length) { playlist.current = index + 1; element.currentTime = joined[index + 1].start; } else { playlist.current = null; element.pause(); } } return; }
            if (stopAt.current !== null) { if (time >= stopAt.current) { stopAt.current = null; element.pause(); } return; }
            if (clip && !clip.error && time >= (clip.end ?? draft.asset!.duration)) element.pause(); }} onPlay={event => { if (playlist.current !== null || stopAt.current !== null) return; if (clip && !clip.error && (event.currentTarget.currentTime < clip.start || event.currentTarget.currentTime >= (clip.end ?? draft.asset!.duration))) event.currentTarget.currentTime = clip.start; }} onError={() => setPreviewError('원본 미리보기를 재생하지 못했습니다. 브라우저가 지원하지 않는 코덱일 수 있습니다.')} aria-label="선택한 원본 영상 재생" />{titlePreview && style?.title_style !== 'hidden' && <div className="preview-title">{titlePreview}</div>}{titlePreview && (style?.title_style ?? 'banner') === 'banner' && <div className="preview-accent" style={{ background: style?.accent }} />}{captionPreview && <div className="preview-caption" style={{ top: `${(style?.caption_y || 0.78) * 100}%`, whiteSpace: 'pre-line' }}><MarkedText text={captionPreview} color={style?.highlight_color} /></div>}{safeZone && <SafeZone />}</> : <div className="preview-empty"><FilmStrip size={36} weight="light" /><span>내 영상을 불러오면<br />여기에서 재생합니다</span></div>}</div>
        {!draft.asset && <p className="preview-empty-instruction">내 영상을 불러오면 여기에서 재생합니다</p>}
        <div className="preview-under"><span className="numeric">{durationText(currentTime)}{draft.asset ? ` / ${durationText(draft.asset.duration)}` : ''}</span><Button className="small" disabled={!draft.asset || !!clip?.error} onClick={() => void playClip()}><Play size={16} weight="fill" />구간 재생</Button></div>{draft.asset && <div className="preview-tools"><Button className="small preview-size-toggle" aria-pressed={largePreview} onClick={() => setLargePreview(value => !value)}>{largePreview ? '미리보기 작게' : '미리보기 크게'}</Button><label className="checkbox-label safe-zone-toggle"><input type="checkbox" checked={safeZone} onChange={event => setSafeZone(event.target.checked)} />쇼츠 화면이 가리는 영역 보기</label></div>}<p className="preview-disclaimer">원본 영상 재생 · 스타일 배치는 참고용입니다.<br />정확한 자막 줄바꿈과 위치는 완성 영상에서 확인하세요.</p><ErrorNotice>{previewError}</ErrorNotice>{draft.demo && <span className="demo-badge">기능 확인용으로 생성한 예제 영상</span>}</div></aside>}
    </div>
    <ErrorNotice onRetry={() => { const link = jobLink.current; if (link && chat) void chat.attachJob('studio', link.id, link.conversation).then(() => { jobLink.current = null; setJobLinkError(''); }).catch(error => setJobLinkError(errorText(error))); }}>{jobLinkError}</ErrorNotice>
    {currentJob && !chat?.active.studio?.job_ids.includes(currentJob.id) && <section className="panel studio-result" aria-label="현재 제작 결과"><div className="section-heading"><h2>이번 제작 작업</h2><Link to="/projects" className="text-link">모든 제작 기록<ArrowRight size={16} /></Link></div><JobResult job={currentJob} active={active} /></section>}
    {switchStyle && active && <Modal title="영상 스타일을 바꿀까요?" onClose={() => setSwitchStyle(null)}><p>영상 제작에서 조정한 미저장 스타일을 버리고 선택한 프리셋을 적용합니다. 영상 파일과 제목·대본은 유지됩니다.</p><div className="modal-actions"><Button onClick={() => setSwitchStyle(null)}>계속 편집</Button><Button className="primary" onClick={() => { change('preset_id', switchStyle.id); setStyle({ ...switchStyle }); setSwitchStyle(null); }}>스타일 바꾸기</Button></div></Modal>}
    {saveOpen && active && <Modal title="새 프리셋 저장" busy={actions['preset-save']?.busy} onClose={() => setSaveOpen(false)}><p>기존 프리셋은 그대로 두고 현재 스타일을 새로 저장합니다.</p><div className="field"><label htmlFor="preset-name">프리셋 이름</label><input id="preset-name" value={presetName} disabled={actions['preset-save']?.busy} maxLength={50} onChange={event => setPresetName(event.target.value)} autoFocus /></div><ErrorNotice>{presetError}</ErrorNotice><ActionError name="preset-save" /><div className="modal-actions"><Button disabled={actions['preset-save']?.busy} onClick={() => setSaveOpen(false)}>취소</Button><Button className="primary" busy={actions['preset-save']?.busy} onClick={() => void savePreset()}><FloppyDisk size={18} />저장하고 선택</Button></div></Modal>}
    {pickerOpen && active && <AssetPicker currentId={draft.asset?.id} onClose={() => setPickerOpen(false)} onSelect={asset => { setDraft(current => ({ ...current, asset, demo: false, start: '0', end: '' })); setActiveJob(null); setPickerOpen(false); setToast('올려 둔 영상을 불러왔습니다.'); }} onDeleted={id => setDraft(current => current.asset?.id === id ? { ...current, asset: null, demo: false } : current.music?.id === id ? { ...current, music: null } : current)} />}
    {promptOpen && active && <Modal title="직접 복사할 대본 프롬프트" wide onClose={() => setPromptOpen(false)}><ActionError name="copy-prompt" /><div className="field"><label htmlFor="script-prompt">프롬프트</label><textarea id="script-prompt" value={prompt} readOnly rows={12} onFocus={event => event.currentTarget.select()} /></div><p className="inline-hint">텍스트를 선택해 복사한 뒤 원하는 AI에 붙여넣으세요. 작업실이 외부 AI로 보내지는 않습니다.</p></Modal>}
  </div>;
}
