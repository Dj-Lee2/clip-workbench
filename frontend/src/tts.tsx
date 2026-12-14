import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, request } from './api';
import { Button, ErrorNotice } from './components';
import { Link } from './router';
import type { Draft, Voice } from './types';
import './tts.css';

import { canUseVoice, loadVoiceCatalog, parseTtsStatus, providerName, TTS_TEMPOS, unavailableStatus, type TtsStatus } from './voice-catalog';
export { TTS_TEMPOS, type TtsStatus } from './voice-catalog';
export interface TtsPayload { request_id: string; script: string; voice_id: string; tempo: number; consent: true }
export interface TtsRecord { request_id: string; status: 'pending' | 'completed' | 'failed'; audio_id: string | null; audio_url: string | null; script: string; voice_id: string; tempo: number; duration_seconds: number | null; error: string | null }
export function validTtsStatus(value: unknown): boolean {
  try { parseTtsStatus(value); return true; } catch { return false; }
}
export function validTtsRecord(value: TtsRecord, payload: TtsPayload): boolean {
  return !!value && value.request_id === payload.request_id && value.script === payload.script && value.voice_id === payload.voice_id && value.tempo === payload.tempo && ['pending', 'completed', 'failed'].includes(value.status) && (value.status !== 'completed' || (typeof value.audio_id === 'string' && /^[a-f0-9]{32}$/.test(value.audio_id) && value.audio_url === `/api/tts/audio/${value.audio_id}` && typeof value.duration_seconds === 'number' && Number.isFinite(value.duration_seconds) && value.duration_seconds > 0 && value.duration_seconds <= 180));
}
const identity = (script: string, voice: string, tempo: number, mode: string) => JSON.stringify([script.trim(), voice, tempo, mode]);
export function useTts({active, script, mode, clipLength}: {active: boolean; script: string; mode: Draft['tts_mode']; clipLength?: number}) {
  const [status, setStatus] = useState<TtsStatus | null>(null);
  const [loading, setLoading] = useState(false);
  const [voice, updateVoice] = useState('Despina');
  const setVoice = useCallback((id: string) => { updateVoice(id); setConsent(false); }, []);
  const [tempo, setTempo] = useState(1);
  const [consent, setConsent] = useState(false);
  const [record, setRecord] = useState<TtsRecord | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [unresolved, setUnresolved] = useState(false);
  const receipt = useRef<{payload: TtsPayload; revision: number; state: TtsRecord['status']} | null>(null);
  const lock = useRef(false);
  const statusLock = useRef(false);
  const mounted = useRef(true);
  const live = useRef({key: '', revision: 0});
  const key = identity(script, voice, tempo, mode);
  // Invalidate during render, before any late completion can authorize this draft.
  if (live.current.key !== key) live.current = {key, revision: live.current.revision + 1};
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const loadStatus = async () => {
    if (statusLock.current) return;
    statusLock.current = true; setLoading(true);
    try { const result = await loadVoiceCatalog(); if (mounted.current) setStatus(result); }
    catch { if (mounted.current) setStatus(unavailableStatus); }
    finally { statusLock.current = false; if (mounted.current) setLoading(false); }
  };
  useEffect(() => { if (active) void loadStatus(); }, [active]);
  const selectedVoice = status?.voices.find(v => v.id === voice);
  const voiceAvailable = canUseVoice(status, voice);
  const voiceError = !status ? '음성 연결을 확인하고 있습니다.' : !selectedVoice ? `선택한 음성 ${voice}을 현재 카탈로그에서 확인할 수 없습니다. 다른 음성을 직접 선택하거나 연결을 다시 확인해 주세요.` : !voiceAvailable ? `선택한 음성 ${voice}은 현재 사용할 수 없습니다. 자동으로 다른 음성으로 바꾸지 않습니다.` : '';
  // A changed provider/model or availability requires new consent, not a new receipt.
  const providerIdentity = `${selectedVoice?.provider ?? ''}:${selectedVoice?.model ?? ''}:${voiceAvailable}`;
  useEffect(() => { setConsent(false); }, [providerIdentity]);
  const exact = !!receipt.current && receipt.current.revision === live.current.revision && identity(receipt.current.payload.script, receipt.current.payload.voice_id, receipt.current.payload.tempo, 'gemini') === key;
  const ready = exact && record?.status === 'completed' ? record : null;
  const scriptError = !script.trim() ? '음성으로 읽을 대본을 입력해 주세요.' : Array.from(script.trim()).length > 600 ? 'Google 음성 대본은 최대 600자입니다. 대본을 줄여 주세요.' : '';
  // Match server/media 30fps quantization, not the unrenderable fraction of a frame.
  const outputLength = clipLength !== undefined ? Math.floor(clipLength * 30 + 1e-6) / 30 : undefined;
  const minimumLength = ready ? Math.ceil(Math.ceil(ready.duration_seconds! * 30) / 30 * 1000) / 1000 : 0;
  const renderReason = mode !== 'gemini' ? '' : !ready ? '현재 대본·음성·속도에 맞는 음성을 먼저 만들어 확인해 주세요.' : outputLength !== undefined && ready.duration_seconds! > outputLength ? `실제 출력 구간 ${outputLength.toFixed(3)}초에 음성을 모두 담을 수 없습니다. 구간을 최소 ${minimumLength.toFixed(3)}초 이상으로 늘리거나 대본을 줄여 새 음성을 만들어 주세요. 음성을 자르지 않습니다.` : '';
  const accept = (result: TtsRecord, saved: NonNullable<typeof receipt.current>) => {
    if (!validTtsRecord(result, saved.payload)) throw new Error('음성 응답을 확인하지 못했습니다.');
    if (!mounted.current || receipt.current !== saved) return;
    saved.state = result.status; // Synchronous admission guard, independent of React batching.
    setRecord(result); setUnresolved(result.status === 'pending');
    setError(result.status === 'failed' ? '음성을 만들지 못했습니다. 사용량 제한 또는 연결 상태를 확인하고 다시 명시적으로 만들어 주세요.' : '');
  };
  const create = async () => {
    const prior = receipt.current;
    if (lock.current || key !== live.current.key || (prior && (prior.state === 'pending' || prior.state === 'completed' && prior.revision === live.current.revision)) || unresolved || !voiceAvailable || !consent || scriptError || mode !== 'gemini' || ready) return;
    lock.current = true; setBusy(true); setError(''); setRecord(null);
    try {
      const bytes = crypto.getRandomValues(new Uint8Array(16));
      const payload: TtsPayload = {request_id: Array.from(bytes, b => b.toString(16).padStart(2, '0')).join(''), script: script.trim(), voice_id: voice, tempo, consent: true};
      const saved = {payload, revision: live.current.revision, state: 'pending' as const}; receipt.current = saved; setUnresolved(true);
      accept(await request<TtsRecord>('/api/tts/requests', {method: 'POST', body: payload, timeout: 120000}), saved);
    } catch { if (mounted.current) setError('음성 요청 결과가 확실하지 않습니다. 새 요청을 보내지 않고 아래에서 기존 요청 상태만 확인해 주세요.'); }
    finally { lock.current = false; if (mounted.current) setBusy(false); }
  };
  const recover = async () => {
    const saved = receipt.current;
    if (!saved || lock.current) return;
    lock.current = true; setBusy(true); setError('');
    try { accept(await request<TtsRecord>(`/api/tts/requests/${saved.payload.request_id}`, {timeout: 15000}), saved); }
    catch (e) {
      if (mounted.current) {
        if (e instanceof ApiError && e.status === 404) { receipt.current = null; setRecord(null); setUnresolved(false); setError('저장된 요청이 없습니다. 대본을 확인한 뒤 음성 만들기를 다시 눌러 새 요청을 보낼 수 있습니다.'); }
        else setError('기존 음성 요청을 아직 확인하지 못했습니다. 상태 확인은 새 음성을 생성하지 않습니다.');
      }
    } finally { lock.current = false; if (mounted.current) setBusy(false); }
  };
  return {status, selectedVoice, voiceAvailable, voiceError, loading, loadStatus, voice, setVoice, tempo, setTempo, consent, setConsent, ready, error, busy, unresolved, create, recover, scriptError, renderReason, stale: !!record && !exact};
}
export type TtsController = ReturnType<typeof useTts>;
export function VoiceControls({active, tts, mode, setMode, windows, voices, localVoice, setLocalVoice, platform, voiceNotice, script, setScript, chat}: {active: boolean; tts: TtsController; mode: Draft['tts_mode']; setMode: (mode: Draft['tts_mode']) => void; windows: boolean; voices: Voice[]; localVoice: string; setLocalVoice: (id: string) => void; platform: string; voiceNotice?: string | null; script: string; setScript: (script: string) => void; chat: boolean}) {
  const audio = useRef<HTMLAudioElement>(null);
  const [audioError, setAudioError] = useState(false);
  useEffect(() => { if (!active) audio.current?.pause(); }, [active]);
  useEffect(() => { setAudioError(false); }, [tts.ready?.audio_id]);
  useEffect(() => {
    const element = audio.current;
    return () => { element?.pause(); };
  }, [tts.ready?.audio_id, mode, chat]);
  return <details className="studio-voice" open={chat ? undefined : true}><summary>대본 음성 <span>{mode === 'gemini' ? tts.ready ? 'Google · 준비됨' : 'Google' : mode === 'windows' ? 'Windows' : '음성 없음'}</span></summary><div className="studio-voice-body">
    <div className="field"><label htmlFor="tts-mode">대본 음성 읽기</label><select id="tts-mode" value={mode} disabled={!tts.status?.available && !windows && mode === 'none'} onChange={e => setMode(e.target.value as Draft['tts_mode'])}><option value="none">음성 없음</option>{(tts.status?.available || mode === 'gemini') && <option value="gemini">Google 음성</option>}{windows && voices.length > 0 && <option value="windows">설치된 Windows 로컬 음성</option>}</select></div>
    <Link to="/voices" className="button voice-gallery-link">Google 음성</Link>
    {!tts.status?.available && <><p className="inline-hint">{tts.loading ? 'Google 음성 연결 확인 중…' : tts.status?.notice}</p><Button className="small" busy={tts.loading} onClick={() => void tts.loadStatus()}>음성 연결 다시 확인</Button>{mode === 'none' && <p className="inline-hint">{windows ? voices.length ? '' : voiceNotice || 'Windows에 설치된 로컬 음성이 있을 때 사용할 수 있습니다.' : `${platform}에서는 Windows 로컬 음성을 제공하지 않습니다. 원본 소리와 입력 자막으로 제작할 수 있습니다.`}</p>}</>}
    {mode === 'windows' && <div className="field"><label htmlFor="voice">읽을 음성</label><select id="voice" value={localVoice} onChange={e => setLocalVoice(e.target.value)}>{voices.map(v => <option key={v.id} value={v.id}>{v.name}{v.language ? ` · ${v.language}` : ''}</option>)}</select></div>}
    {mode === 'gemini' && <>
      {chat && <div className="field"><label htmlFor="tts-script">음성 대본 · 자막</label><textarea id="tts-script" rows={3} maxLength={6000} value={script} onChange={e => setScript(e.target.value)} /></div>}
      <div className="tts-options"><div className="field"><label htmlFor="gemini-voice">Google 음성</label><select id="gemini-voice" value={tts.voice} onChange={e => tts.setVoice(e.target.value)}>{!tts.status?.voices.slice(0, 24).some(v => v.id === tts.voice) && <option value={tts.voice}>{tts.selectedVoice?.name || tts.voice}</option>}{tts.status?.voices.slice(0, 24).map(v => <option key={v.id} value={v.id} disabled={!canUseVoice(tts.status, v.id)}>{v.name}</option>)}</select>{!!tts.status && tts.status.voices.length > 24 && <p className="inline-hint">빠른 선택은 처음 24개입니다. 전체 음성은 Google 음성 메뉴에서 검색해 선택해 주세요.</p>}</div><div className="field"><label htmlFor="tts-tempo">읽기 속도</label><select id="tts-tempo" value={tts.tempo} onChange={e => tts.setTempo(Number(e.target.value))}>{TTS_TEMPOS.map(t => <option key={t} value={t}>{t.toFixed(1)}배</option>)}</select></div></div>
      {tts.selectedVoice && <p className="inline-hint">제공자 · {providerName(tts.selectedVoice.provider)} · 모델 · {tts.selectedVoice.model}</p>}
      {tts.voiceError && <p role="status" className="inline-hint">{tts.voiceError}</p>}
      {tts.status?.providers?.map(p => <p className="inline-hint" key={p.id}>{p.name} · {p.available ? '연결 가능' : '현재 사용 불가'}{p.notice && ` — ${p.notice}`}</p>)}
      <p className="inline-hint">대본만 Google로 전송합니다. 원본 영상·대화 기록은 전송하지 않습니다. {Array.from(script.trim()).length} / 600자</p>
      <label className="checkbox-label tts-consent"><input type="checkbox" checked={tts.consent} onChange={e => tts.setConsent(e.target.checked)} />대본을 Google에 전송하는 데 동의합니다</label>
      <Button className="primary" busy={tts.busy} disabled={!tts.voiceAvailable || !tts.consent || !!tts.scriptError || tts.unresolved || !!tts.ready} onClick={() => void tts.create()}>음성 만들기</Button>
      {tts.scriptError && <p className="inline-hint">{tts.scriptError}</p>}
      {tts.ready && <div className="tts-preview"><audio ref={audio} onError={() => setAudioError(true)} key={tts.ready.audio_id} controls preload="metadata" src={tts.ready.audio_url!} aria-label="생성된 Google 음성 미리듣기" /><p role="status">음성 {tts.ready.duration_seconds!.toFixed(1)}초 · 이 저장된 음성을 영상에 사용합니다.</p></div>}
      {tts.stale && <p role="status" className="inline-hint">대본·음성·속도가 바뀌어 이전 음성은 사용할 수 없습니다.</p>}
      <p className="inline-hint">자막 시간은 음성 길이에 나누어 배치한 예상값입니다. 말소리 정밀 정렬·음성 인식은 하지 않습니다. 편집·영상 제작은 음성을 자동 생성하지 않습니다.</p>
    </>}
    {tts.unresolved && <div className="tts-recovery" role="status"><p>기존 음성 요청의 결과를 확인해야 새 음성을 만들 수 있습니다. 대본을 바꿔도 요청은 다시 보내지 않습니다.</p><Button busy={tts.busy} onClick={() => void tts.recover()}>기존 음성 요청 상태 확인</Button></div>}
    {audioError && <ErrorNotice onRetry={() => { setAudioError(false); audio.current?.load(); }}>저장된 음성을 불러오지 못했습니다. 다시 시도하면 저장된 음성만 불러오며 새 음성은 만들지 않습니다.</ErrorNotice>}
    <ErrorNotice>{tts.error}</ErrorNotice>
  </div></details>;
}
