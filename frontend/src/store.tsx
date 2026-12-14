import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type Dispatch, type ReactNode, type SetStateAction } from 'react';
import { errorText, request, session } from './api';
import { isPending, mergeJobs } from './model';
import { SAMPLE_VOICES } from './voice-samples';
import { canUseVoice, validVoiceId, type TtsStatus } from './voice-catalog';
import type { ActionState, Asset, Bootstrap, Cue, Draft, Job, Preset, SourceVideo } from './types';

const initialDraft: Draft = { reference: null, asset: null, demo: false, project_name: '', title: '', script: '', start: '0', end: '', preset_id: '', mute_original: false, tts_mode: 'none', voice_id: '' };
// Unfinished input survives a reload in this browser only. Never the session
// token, voice receipts or reference metadata; every restored value is re-checked.
const DRAFT_KEY = 'clipworkbench.draft.v1';
const text = (value: unknown, limit: number) => typeof value === 'string' && value.length <= limit ? value : '';
function storedAsset(value: unknown): Asset | null {
  const asset = value as Asset | null;
  if (!asset || typeof asset !== 'object' || typeof asset.id !== 'string' || !/^[a-f0-9]{32}$/.test(asset.id) || asset.url !== `/api/media/${asset.id}`) return null;
  if (typeof asset.name !== 'string' || asset.name.length > 240 || !(asset.duration > 0) || !(asset.width > 0) || !(asset.height > 0) || typeof asset.size !== 'number') return null;
  return { id: asset.id, name: asset.name, duration: Number(asset.duration), width: Number(asset.width), height: Number(asset.height), has_audio: asset.has_audio === true, size: asset.size, url: asset.url };
}
function storedMusic(value: unknown): Asset | null {
  const music = value as Asset | null;
  if (!music || typeof music !== 'object' || music.kind !== 'audio' || typeof music.id !== 'string' || !/^[a-f0-9]{32}$/.test(music.id) || music.url !== `/api/media/${music.id}`) return null;
  if (typeof music.name !== 'string' || music.name.length > 240 || !(music.duration > 0) || typeof music.size !== 'number') return null;
  return { id: music.id, name: music.name, duration: Number(music.duration), width: 0, height: 0, has_audio: true, size: music.size, url: music.url, kind: 'audio' };
}
function storedSegments(value: unknown) {
  if (!Array.isArray(value) || !value.length || value.length > 8) return null;
  const segments = value.filter(item => item && typeof item === 'object' && Number.isFinite(item.start) && Number.isFinite(item.end) && item.end > item.start && item.start >= 0).map(item => ({ start: Number(item.start), end: Number(item.end) }));
  return segments.length === value.length ? segments : null;
}
const percent = (value: unknown) => Number.isInteger(value) && (value as number) >= 0 && (value as number) <= 100 ? value as number : undefined;
function storedCues(value: unknown): Cue[] | null {
  if (!Array.isArray(value) || !value.length || value.length > 300) return null;
  const cues = value.filter(cue => cue && typeof cue === 'object' && Number.isFinite(cue.start) && Number.isFinite(cue.end) && typeof cue.text === 'string' && cue.text.length <= 120).map(cue => ({ start: Number(cue.start), end: Number(cue.end), text: String(cue.text) }));
  return cues.length === value.length ? cues : null;
}
export function readStoredDraft(): Partial<Draft> {
  try {
    const value = JSON.parse(window.localStorage.getItem(DRAFT_KEY) || 'null');
    if (!value || typeof value !== 'object') return {};
    const number = (input: unknown) => typeof input === 'string' && input.length <= 12 && (input === '' || Number.isFinite(Number(input))) ? input : null;
    return { project_name: text(value.project_name, 100), title: text(value.title, 120), script: text(value.script, 6000), start: number(value.start) || '0', end: number(value.end) ?? '',
      preset_id: text(value.preset_id, 50), mute_original: value.mute_original === true, quality: value.quality === '1080p' ? '1080p' : '720p', cues: storedCues(value.cues), asset: storedAsset(value.asset), demo: value.demo === true && !!storedAsset(value.asset),
      segments: storedSegments(value.segments), music: storedMusic(value.music), music_volume: percent(value.music_volume), original_volume: percent(value.original_volume) ?? null };
  } catch { return {}; }
}
function writeStoredDraft(draft: Draft) {
  try {
    const { project_name, title, script, start, end, preset_id, mute_original, quality, cues, asset, demo, music, music_volume, original_volume, segments } = draft;
    const empty = !asset && !title && !script && !project_name && !cues && !music;
    if (empty) window.localStorage.removeItem(DRAFT_KEY);
    else window.localStorage.setItem(DRAFT_KEY, JSON.stringify({ project_name, title, script, start, end, preset_id, mute_original, quality, cues, asset, demo, music, music_volume, original_volume, segments }));
  } catch { /* Storage can be unavailable or full; the in-memory draft still works. */ }
}
interface BootstrapRead { request: number; presets: number }
interface Store {
  boot: Bootstrap | null; bootError: string; bootLoading: boolean;
  initialize: (force?: boolean) => Promise<void>;
  beginBootstrapRead: () => BootstrapRead;
  applyBootstrap: (data: Bootstrap, read: BootstrapRead, initializeDraft?: boolean) => boolean;
  updatePresets: Dispatch<SetStateAction<Preset[]>>;
  setBoot: Dispatch<SetStateAction<Bootstrap | null>>;
  draft: Draft; setDraft: Dispatch<SetStateAction<Draft>>;
  geminiVoiceSelection: { id: string; revision: number } | null;
  selectGeminiVoice: (id: string, catalog?: TtsStatus | null) => boolean;
  studioStyle: Preset | null; setStudioStyle: Dispatch<SetStateAction<Preset | null>>;
  jobs: Job[]; updateJobs: (jobs: Job[]) => void; removeJob: (id: string) => void;
  activeJob: string | null; setActiveJob: Dispatch<SetStateAction<string | null>>;
  actions: Record<string, ActionState>;
  run: <T>(key: string, task: () => Promise<T>, success?: string | ((data: T) => string)) => Promise<T | undefined>;
  clearAction: (key: string) => void;
  upsertVideo: (video: SourceVideo) => void;
  pollError: string; toast: string; setToast: Dispatch<SetStateAction<string>>;
}
const Context = createContext<Store | null>(null);
export function StoreProvider({ children }: { children: ReactNode }) {
  const [boot, setBoot] = useState<Bootstrap | null>(null);
  const [bootLoading, setBootLoading] = useState(true);
  const [bootError, setBootError] = useState('');
  const [draft, setDraft] = useState<Draft>(() => ({ ...initialDraft, ...readStoredDraft() }));
  const restoredAsset = useRef(draft.asset?.id || '');
  useEffect(() => { const timer = setTimeout(() => writeStoredDraft(draft), 300); return () => clearTimeout(timer); }, [draft]);
  // Event identity, not a second voice setting: repeated choices must reapply.
  const [geminiVoiceSelection, setGeminiVoiceSelection] = useState<{ id: string; revision: number } | null>(null);
  const selectGeminiVoice = useCallback((id: string, catalog?: TtsStatus | null) => {
    if (!validVoiceId(id) || (catalog ? !canUseVoice(catalog, id) : !(SAMPLE_VOICES as readonly string[]).includes(id))) return false;
    setGeminiVoiceSelection(previous => ({ id, revision: (previous?.revision ?? 0) + 1 }));
    return true;
  }, []);
  const [studioStyle, setStudioStyle] = useState<Preset | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [activeJob, setActiveJob] = useState<string | null>(null);
  const [actions, setActions] = useState<Record<string, ActionState>>({});
  const [toast, setToast] = useState('');
  const [pollError, setPollError] = useState('');
  const mounted = useRef(true);
  const inFlight = useRef(new Set<string>());
  const initEpoch = useRef(0);
  const presetVersion = useRef(0);
  const bootstrapRequest = useRef(0);
  const appliedBootstrap = useRef(0);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; initEpoch.current += 1; }; }, []);
  const updateJobs = useCallback((incoming: Job[]) => setJobs(current => mergeJobs(current, incoming)), []);
  const removeJob = useCallback((id: string) => { setJobs(current => current.filter(job => job.id !== id)); setActiveJob(current => current === id ? null : current); }, []);
  const updatePresets = useCallback<Dispatch<SetStateAction<Preset[]>>>(incoming => {
    // Advance synchronously, outside React's replayable state updater. A full
    // bootstrap started before this acknowledged write must not undo it.
    presetVersion.current += 1;
    setBoot(current => current ? { ...current, presets: typeof incoming === 'function' ? incoming(current.presets) : incoming } : current);
  }, []);
  const beginBootstrapRead = useCallback((): BootstrapRead => ({ request: ++bootstrapRequest.current, presets: presetVersion.current }), []);
  const applyBootstrap = useCallback((data: Bootstrap, read: BootstrapRead, initializeDraft = false) => {
    if (!mounted.current || read.request < appliedBootstrap.current) return false;
    appliedBootstrap.current = read.request;
    const keepPresets = read.presets !== presetVersion.current;
    setBoot(current => current && keepPresets ? { ...data, presets: current.presets } : data);
    updateJobs(data.projects);
    if (initializeDraft) setDraft(current => ({ ...current, preset_id: current.preset_id || (!keepPresets ? data.presets[0]?.id : '') || '', voice_id: current.voice_id || data.voices[0]?.id || '' }));
    return true;
  }, [updateJobs]);
  const initialize = useCallback(async (force = false) => {
    const epoch = ++initEpoch.current;
    setBootLoading(true); setBootError('');
    try {
      await session(force);
      const read = beginBootstrapRead();
      const next = await request<Bootstrap>('/api/bootstrap');
      if (!mounted.current || epoch !== initEpoch.current) return;
      applyBootstrap(next, read, true);
      // A source restored from the saved draft may have been deleted meanwhile.
      const restored = restoredAsset.current; restoredAsset.current = '';
      if (restored) request<{ items: Asset[] }>('/api/media').then(result => {
        if (!mounted.current || !Array.isArray(result.items) || result.items.some(item => item.id === restored)) return;
        setDraft(current => current.asset?.id === restored ? { ...current, asset: null, demo: false } : current);
        setToast('이전에 고른 영상을 찾을 수 없습니다. 영상을 다시 선택해 주세요.');
      }).catch(() => { /* Keep the draft; the next action reports a missing source. */ });
    } catch (error) {
      if (mounted.current && epoch === initEpoch.current) setBootError(errorText(error));
    } finally { if (mounted.current && epoch === initEpoch.current) setBootLoading(false); }
  }, [applyBootstrap, beginBootstrapRead]);
  useEffect(() => { void initialize(); }, [initialize]);
  const run = useCallback(async <T,>(key: string, task: () => Promise<T>, success?: string | ((data: T) => string)): Promise<T | undefined> => {
    if (inFlight.current.has(key)) return undefined;
    inFlight.current.add(key);
    setActions(current => ({ ...current, [key]: { busy: true, error: '', success: '' } }));
    try {
      const data = await task();
      if (mounted.current) {
        const message = typeof success === 'function' ? success(data) : success || '';
        setActions(current => ({ ...current, [key]: { busy: false, error: '', success: message } }));
        if (message) setToast(message);
      }
      return mounted.current ? data : undefined;
    } catch (error) {
      if (mounted.current) setActions(current => ({ ...current, [key]: { busy: false, error: errorText(error), success: '' } }));
      return undefined;
    } finally { inFlight.current.delete(key); }
  }, []);
  const clearAction = useCallback((key: string) => setActions(current => ({ ...current, [key]: { busy: false, error: '', success: '' } })), []);
  const upsertVideo = useCallback((video: SourceVideo) => setBoot(current => current ? ({ ...current, library: [video, ...current.library.filter(item => item.id !== video.id)] }) : current), []);
  const pending = jobs.filter(isPending).map(job => job.id).sort().join(',');
  useEffect(() => {
    if (!pending) { setPollError(''); return; }
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      const results = await Promise.allSettled(pending.split(',').map(id => request<Job>(`/api/jobs/${id}`, { signal: controller.signal })));
      if (controller.signal.aborted) return;
      const updates: Job[] = [];
      let failure = '';
      for (const result of results) {
        if (result.status === 'fulfilled') updates.push(result.value);
        else failure = errorText(result.reason);
      }
      if (updates.length) updateJobs(updates);
      setPollError(failure);
      timer = setTimeout(poll, failure ? 5000 : 1500);
    };
    void poll();
    return () => { controller.abort(); if (timer) clearTimeout(timer); };
  }, [pending, updateJobs]);
  const value = useMemo(() => ({ boot, setBoot, beginBootstrapRead, applyBootstrap, updatePresets, bootError, bootLoading, initialize, draft, setDraft, geminiVoiceSelection, selectGeminiVoice, studioStyle, setStudioStyle, jobs, updateJobs, removeJob, activeJob, setActiveJob, actions, run, clearAction, upsertVideo, pollError, toast, setToast }), [boot, beginBootstrapRead, applyBootstrap, updatePresets, bootError, bootLoading, initialize, draft, geminiVoiceSelection, selectGeminiVoice, studioStyle, jobs, updateJobs, removeJob, activeJob, actions, run, clearAction, upsertVideo, pollError, toast]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}
export function useStore(): Store {
  const value = useContext(Context);
  if (!value) throw new Error('StoreProvider required');
  return value;
}
