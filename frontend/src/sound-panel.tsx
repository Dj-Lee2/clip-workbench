import { useEffect, useRef, useState, type ChangeEvent, type RefObject } from 'react';
import { FolderOpen, MusicNotes, UploadSimple, X } from '@phosphor-icons/react';
import { errorText, uploadFile } from './api';
import { Button, ErrorNotice } from './components';
import { durationText, sizeText } from './model';
import { AssetPicker } from './workspace-tools';
import type { Asset, Draft } from './types';

export const DEFAULT_MUSIC_VOLUME = 30;
const MUSIC_ACCEPT = 'audio/*,.mp3,.m4a,.wav,.ogg';
const MUSIC_EXTENSIONS = /\.(mp3|m4a|wav|ogg)$/i;

/** Gain the server uses for the original sound when no explicit volume is chosen. */
export const autoOriginalVolume = (withVoice: boolean) => withVoice ? 18 : 100;

/** Body fields for /api/jobs; nothing is sent unless the user made a sound choice. */
export function soundRequest(draft: Pick<Draft, 'music' | 'music_volume' | 'original_volume' | 'mute_original'>) {
  return {
    ...(draft.music ? { music_asset_id: draft.music.id, music_volume: draft.music_volume ?? DEFAULT_MUSIC_VOLUME } : {}),
    ...(draft.original_volume != null && !draft.mute_original ? { original_volume: draft.original_volume } : {}),
  };
}

/**
 * Original sound volume and the user's own background music. The music is looped or cut to the
 * selected range and faded out by the server; nothing is generated or fetched from elsewhere.
 */
export function SoundPanel({ draft, change, withVoice, uploadLimitMb, active }: {
  draft: Draft; change: (patch: Partial<Draft>) => void; withVoice: boolean; uploadLimitMb: number; active: boolean;
}) {
  const file = useRef<HTMLInputElement>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState('');
  const [picker, setPicker] = useState(false);
  useEffect(() => { if (!active) setPicker(false); }, [active]);
  const auto = autoOriginalVolume(withVoice);
  const original = draft.mute_original ? 0 : draft.original_volume ?? auto;
  const musicVolume = draft.music_volume ?? DEFAULT_MUSIC_VOLUME;
  const hasOriginal = !draft.asset || draft.asset.has_audio;
  const upload = async (event: ChangeEvent<HTMLInputElement>) => {
    const selected = event.target.files?.[0]; event.target.value = '';
    if (!selected || progress !== null) return;
    setError('');
    if (!MUSIC_EXTENSIONS.test(selected.name)) { setError('MP3, M4A, WAV 또는 OGG 음악 파일을 골라 주세요.'); return; }
    if (!selected.size) { setError('비어 있는 파일은 사용할 수 없습니다.'); return; }
    if (selected.size > uploadLimitMb * 1024 * 1024) { setError(`파일은 최대 ${uploadLimitMb} MB까지 올릴 수 있습니다.`); return; }
    const body = new FormData(); body.append('file', selected);
    setProgress(0);
    try {
      const asset = await uploadFile<Asset>('/api/media', body, setProgress);
      if (asset.kind !== 'audio') { setError('음악 파일로 읽지 못했습니다. 다른 파일을 골라 주세요.'); return; }
      change({ music: asset });
    } catch (failure) { setError(errorText(failure)); }
    finally { setProgress(null); }
  };
  return <section className="sound-panel" aria-labelledby="sound-heading">
    <h3 id="sound-heading"><MusicNotes size={18} />소리</h3>
    <label className="checkbox-label"><input type="checkbox" checked={draft.mute_original} onChange={event => change({ mute_original: event.target.checked })} />원본 영상 소리 끄기</label>
    <div className="sound-row">
      <label htmlFor="original-volume">원본 소리</label>
      <input id="original-volume" type="range" min={0} max={100} step={5} value={original} disabled={draft.mute_original || !hasOriginal}
        onChange={event => change({ original_volume: Number(event.target.value) })} />
      <output htmlFor="original-volume">{hasOriginal ? `${original}%` : '소리 없음'}</output>
      {draft.original_volume != null && !draft.mute_original ? <Button className="small ghost" onClick={() => change({ original_volume: null })}>자동</Button> : <span className="sound-auto">{draft.mute_original ? '' : '자동'}</span>}
    </div>
    {draft.music ? <>
      <div className="music-selected">
        <MusicNotes size={20} aria-hidden="true" />
        <div><strong>{draft.music.name}</strong><span>{durationText(draft.music.duration)} · {sizeText(draft.music.size)} · 구간보다 짧으면 반복하고, 끝에서 1.5초 동안 줄어듭니다</span></div>
        <Button className="small" aria-label="배경음악 빼기" onClick={() => change({ music: null })}><X size={16} />빼기</Button>
      </div>
      <div className="sound-row">
        <label htmlFor="music-volume">배경음악</label>
        <input id="music-volume" type="range" min={0} max={100} step={5} value={musicVolume} onChange={event => change({ music_volume: Number(event.target.value) })} />
        <output htmlFor="music-volume">{musicVolume}%</output><span />
      </div>
    </> : <div className="music-actions">
      <Button className="small" busy={progress !== null} onClick={() => file.current?.click()}><UploadSimple size={16} />배경음악 올리기</Button>
      <Button className="small" disabled={progress !== null} onClick={() => setPicker(true)}><FolderOpen size={16} />올린 음악에서 고르기</Button>
    </div>}
    <input ref={file} className="sr-only" type="file" accept={MUSIC_ACCEPT} aria-label="배경음악 파일 선택" onChange={event => void upload(event)} />
    {progress !== null && <div className="upload-progress" role="status"><progress value={progress} max={1} aria-label="배경음악 업로드 진행률" /><span>{progress >= 1 ? '전송 완료 · 확인하는 중…' : `${Math.round(progress * 100)}% 전송`}</span></div>}
    <ErrorNotice>{error}</ErrorNotice>
    <p className="inline-hint">직접 올린 음악만 씁니다. 다른 사람이 만든 음악은 사용 권한을 확인해 주세요.</p>
    {picker && active && <AssetPicker kind="audio" currentId={draft.music?.id} onClose={() => setPicker(false)}
      onSelect={asset => { change({ music: asset }); setPicker(false); }}
      onDeleted={id => { if (draft.music?.id === id) change({ music: null }); }} />}
  </section>;
}

/** Plays the chosen music along with the preview video at the chosen volumes. */
export function usePreviewMix(player: RefObject<HTMLVideoElement | null>, music: RefObject<HTMLAudioElement | null>,
  { originalGain, musicGain, clipStart, musicId, sourceId, timeline }: { originalGain: number; musicGain: number; clipStart: number; musicId?: string; sourceId?: string; timeline?: (time: number) => number }) {
  // Joined ranges map the source time onto the output timeline; kept in a ref so playback is not restarted every render.
  const position = useRef(timeline);
  position.current = timeline;
  useEffect(() => {
    const video = player.current;
    if (!video) return;
    video.volume = Math.max(0, Math.min(1, originalGain));
    const audio = music.current;
    if (!audio || !musicId) return;
    audio.volume = Math.max(0, Math.min(1, musicGain));
    const sync = () => {
      const length = audio.duration;
      const at = position.current ? position.current(video.currentTime) : video.currentTime - clipStart;
      if (Number.isFinite(length) && length > 0) audio.currentTime = Math.max(0, at) % length;
    };
    const play = () => { sync(); void audio.play()?.catch?.(() => undefined); };
    const pause = () => audio.pause();
    video.addEventListener('play', play); video.addEventListener('pause', pause);
    video.addEventListener('seeked', sync); video.addEventListener('ended', pause);
    if (!video.paused) play();
    return () => {
      video.removeEventListener('play', play); video.removeEventListener('pause', pause);
      video.removeEventListener('seeked', sync); video.removeEventListener('ended', pause);
      audio.pause();
    };
  }, [player, music, originalGain, musicGain, clipStart, musicId, sourceId]);
}
