import { useEffect, useRef, useState } from 'react';
import { Pause, Play, SpeakerHigh } from '@phosphor-icons/react';
import { Button, ErrorNotice, PageHeading, Skeleton } from './components';
import { useRouter } from './router';
import { useStore } from './store';
import { loadVoiceManifest, type GeminiVoice, type VoiceManifest, type VoiceSample } from './voice-samples';
import './voice-samples.css';
import { VoiceCatalog } from './VoiceCatalog';
import { canUseVoice, loadVoiceCatalog, type TtsStatus } from './voice-catalog';

export function Voices() {
  const { go } = useRouter();
  const { selectGeminiVoice } = useStore();
  const [catalog, setCatalog] = useState<TtsStatus | null>(null);
  const [catalogError, setCatalogError] = useState('');
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogAttempt, setCatalogAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setCatalogLoading(true); setCatalogError('');
    void loadVoiceCatalog(controller.signal).then(data => { if (!controller.signal.aborted) setCatalog(data); }).catch(() => { if (!controller.signal.aborted) { setCatalog(null); setCatalogError('음성 카탈로그를 불러오지 못했습니다. 저장된 3개 예시는 계속 들을 수 있습니다.'); } }).finally(() => { if (!controller.signal.aborted) setCatalogLoading(false); });
    return () => controller.abort();
  }, [catalogAttempt]);
  const [manifest, setManifest] = useState<VoiceManifest | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [playing, setPlaying] = useState<GeminiVoice | null>(null);
  const [mediaError, setMediaError] = useState<GeminiVoice | null>(null);
  const current = useRef<{ audio: HTMLAudioElement; id: GeminiVoice } | null>(null);
  const paused = useRef<{ id: GeminiVoice; time: number } | null>(null);
  const dispose = () => {
    const previous = current.current;
    current.current = null; // Revoke ownership before pause/load events or play continuations.
    if (previous) {
      previous.audio.onended = null; previous.audio.onerror = null;
      previous.audio.pause(); previous.audio.removeAttribute('src'); previous.audio.load();
    }
  };
  useEffect(() => {
    const controller = new AbortController();
    setManifest(null); setError('');
    void loadVoiceManifest(controller.signal).then(data => {
      if (!controller.signal.aborted) setManifest(data);
    }).catch(() => {
      if (!controller.signal.aborted) setError('음성 예시 목록을 불러오지 못했습니다. 연결을 확인하고 다시 시도해 주세요.');
    });
    return () => controller.abort();
  }, [attempt]);
  useEffect(() => () => { dispose(); paused.current = null; }, []);
  const play = async (sample: VoiceSample) => {
    if (current.current?.id === sample.id) {
      paused.current = { id: sample.id, time: current.current.audio.currentTime };
      dispose(); setPlaying(null); return;
    }
    dispose();
    // A fresh element owns each attempt, so a late play() promise can never
    // pause a newer attempt (including rapid A → B → A).
    const audio = new Audio(sample.audio_url);
    const owner = { audio, id: sample.id };
    current.current = owner;
    audio.preload = 'none'; audio.playbackRate = 1;
    if (paused.current?.id === sample.id) audio.currentTime = paused.current.time;
    paused.current = null;
    setMediaError(null); setPlaying(sample.id);
    audio.onended = () => { if (current.current !== owner) return; dispose(); setPlaying(null); };
    const fail = () => {
      if (current.current !== owner) return;
      dispose(); setPlaying(null); setMediaError(sample.id);
    };
    audio.onerror = fail;
    try {
      await audio.play();
      if (current.current !== owner) audio.pause();
    } catch { fail(); }
  };
  return <div className="page voice-gallery">
    <PageHeading eyebrow="목소리 고르기" title="Google 음성" description="미리 저장한 예시를 비교하고, 영상에 어울리는 목소리를 골라 보세요." />
    <p className="voice-sample-notice">재생할 때 새 음성을 만들거나 대본을 Google에 보내지 않습니다. 음성 선택은 제작 설정만 바꾸며, 전송 동의나 음성 생성을 실행하지 않습니다.</p>
    {!manifest && !error && <Skeleton rows={3} label="음성 예시 목록 불러오는 중" />}
    <ErrorNotice onRetry={() => setAttempt(value => value + 1)}>{error}</ErrorNotice>
    {manifest && <>
      <section className="voice-sample-script" aria-labelledby="sample-script-title">
        <div className="voice-sample-meta"><span>모델 · {manifest.model}</span><strong>같은 문구 · 1.0배속</strong></div>
        <h2 id="sample-script-title">공통 예시 문구</h2><p>저장된 한국어 예시 3개 · 전체 음성 카탈로그와 별도</p><p>{manifest.script}</p>
      </section>
      <ul className="voice-sample-list" aria-label="Gemini 목소리 목록">{manifest.voices.map(sample => <li key={sample.id} data-voice-id={sample.id} className="voice-sample-card">
        <div className="voice-sample-identity"><SpeakerHigh size={24} aria-hidden="true" /><div><h2>{sample.id}</h2><p>목소리 · {sample.duration_seconds.toFixed(1)}초</p></div></div>
        <div className="voice-sample-actions">
          <Button aria-label={`${sample.id} ${playing === sample.id ? '일시정지' : '미리듣기'}`} aria-pressed={playing === sample.id} onClick={() => void play(sample)}>{playing === sample.id ? <Pause size={18} aria-hidden="true" /> : <Play size={18} aria-hidden="true" />}{playing === sample.id ? '일시정지' : '미리듣기'}</Button>
          <Button className="primary" disabled={!!catalog && !canUseVoice(catalog, sample.id)} aria-label={`${sample.id} 이 음성 사용`} onClick={() => { dispose(); if (selectGeminiVoice(sample.id, catalog) !== false) go('/studio'); }}>이 음성 사용</Button>
        </div>
        {mediaError === sample.id && <div className="voice-sample-error" role="alert"><p>저장된 예시를 재생하지 못했습니다. 다시 시도해도 저장된 음성만 불러오며 새 음성은 만들지 않습니다.</p><Button aria-label={`${sample.id} 저장된 예시 다시 듣기`} onClick={() => void play(sample)}>저장된 예시 다시 듣기</Button></div>}
      </li>)}</ul>
      <p className="sr-only" role="status">{playing ? `${playing} 예시 재생 중` : '예시 재생 정지'}</p>
    </>}
    <VoiceCatalog status={catalog} loading={catalogLoading} error={catalogError} retry={() => setCatalogAttempt(v => v + 1)} select={id => { if (selectGeminiVoice(id, catalog)) { dispose(); go('/studio'); } }} />
  </div>;
}
