import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { ApiError, errorText, request } from './api';
import { Button, ErrorNotice } from './components';
import { JobResult } from './Jobs';
import { useRouter } from './router';
import { useStore } from './store';
import type { Job } from './types';
import type { ChatAttempt, ChatContext, ChatMode, ChatStatus, Conversation, ConversationSummary, ImageDescriptor, MessageRequest, Proposal, Turn } from './chat-types';
export type { ChatContext, ChatMode, Proposal, Conversation, Turn } from './chat-types';

const HEX = /^[a-f0-9]{32}$/;
const modes: ChatMode[] = ['preset', 'studio'];
const newId = () => crypto.randomUUID().replaceAll('-', '');
const conversationPath = (id: string) => {
  if (!HEX.test(id)) throw new Error('대화 식별자를 확인할 수 없습니다.');
  return `/api/chat/conversations/${id}`;
};
/** Never allow a provider-returned remote URL, query, traversal, or public asset. */
export function privateImageUrl(image: ImageDescriptor): string | null {
  if (!HEX.test(image.id) || image.url !== `/api/chat/attachments/${image.id}`) return null;
  return image.url;
}
interface ChatStore {
  status: ChatStatus | null; statusError: string;
  histories: Record<ChatMode, ConversationSummary[]>;
  activeIds: Record<ChatMode, string | null>;
  active: Record<ChatMode, Conversation | null>;
  attempts: Record<string, ChatAttempt>;
  errors: Record<ChatMode, string>;
  loading: Record<ChatMode, boolean>;
  refreshStatus: () => Promise<void>;
  refreshHistories: (mode: ChatMode) => Promise<void>;
  newConversation: (mode: ChatMode) => Promise<Conversation | null>;
  selectConversation: (mode: ChatMode, id: string) => Promise<void>;
  refreshConversation: (id: string) => Promise<Conversation>;
  send: (id: string, message: string, context: ChatContext, attachmentIds: string[], capture?: (requestId: string) => void) => Promise<Turn | null>;
  retry: (id: string) => Promise<Turn | null>;
  attachJob: (mode: ChatMode, id: string, conversationId?: string | null) => Promise<Conversation>;
}
const Context = createContext<ChatStore | null>(null);
export const useChat = (): ChatStore | null => useContext(Context);

export function ChatProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<ChatStatus | null>(null);
  const [statusError, setStatusError] = useState('');
  const [histories, setHistories] = useState<Record<ChatMode, ConversationSummary[]>>({ preset: [], studio: [] });
  const [activeIds, setActiveIds] = useState<Record<ChatMode, string | null>>({ preset: null, studio: null });
  const [conversations, setConversations] = useState<Record<string, Conversation>>({});
  const [attempts, setAttempts] = useState<Record<string, ChatAttempt>>({});
  const [errors, setErrors] = useState({ preset: '', studio: '' });
  const [loading, setLoading] = useState({ preset: false, studio: false });
  const mounted = useRef(true);
  const activeRef = useRef(activeIds);
  const cache = useRef(conversations);
  const attemptRef = useRef(attempts);
  const locks = useRef(new Set<string>());
  const selection = useRef({ preset: 0, studio: 0 });
  const lists = useRef({ preset: 0, studio: 0 });
  const mutations = useRef({ preset: 0, studio: 0 });
  const statusSequence = useRef(0);
  const jobRequests = useRef(new Map<string, string>());
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const choose = useCallback((mode: ChatMode, id: string | null) => {
    activeRef.current = { ...activeRef.current, [mode]: id }; setActiveIds(activeRef.current);
  }, []);
  const saveAttempt = useCallback((id: string, attempt: ChatAttempt) => {
    attemptRef.current = { ...attemptRef.current, [id]: attempt };
    if (mounted.current) setAttempts(attemptRef.current);
  }, []);
  const accept = useCallback((value: Conversation) => {
    if (!mounted.current || !HEX.test(value.id) || !modes.includes(value.mode) || !Array.isArray(value.turns)) throw new Error('대화 응답 형식을 확인할 수 없습니다.');
    const previous = cache.current[value.id];
    if (previous && previous.revision > value.revision) return previous;
    cache.current = { ...cache.current, [value.id]: value };
    setConversations(cache.current);
    mutations.current[value.mode] += 1;
    setHistories(current => ({ ...current, [value.mode]: [value, ...current[value.mode].filter(item => item.id !== value.id)].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, 50) }));
    const attempt = attemptRef.current[value.id];
    if (attempt) {
      const payload = JSON.parse(attempt.payload) as MessageRequest;
      const turn = value.turns.find(item => item.id === payload.request_id);
      if (turn) saveAttempt(value.id, { ...attempt, state: turn.state, error: turn.error || '' });
      else if (attempt.state === 'rejected') saveAttempt(value.id, { ...attempt, state: 'ready' });
    }
    return value;
  }, [saveAttempt]);
  const refreshStatus = useCallback(async () => {
    const sequence = ++statusSequence.current;
    try {
      const value = await request<ChatStatus>('/api/chat/status');
      if (mounted.current && statusSequence.current === sequence) { setStatus(value); setStatusError(''); }
    } catch (error) {
      if (mounted.current && statusSequence.current === sequence) { setStatus(null); setStatusError(errorText(error)); }
    }
  }, []);
  const refreshConversation = useCallback(async (id: string) => {
    const value = await request<Conversation>(conversationPath(id));
    if (value.id !== id) throw new Error('요청한 대화와 응답이 일치하지 않습니다.');
    return accept(value);
  }, [accept]);
  const refreshHistories = useCallback(async (mode: ChatMode) => {
    const sequence = ++lists.current[mode];
    const generation = mutations.current[mode];
    try {
      const result = await request<{ items: ConversationSummary[] }>(`/api/chat/conversations?mode=${mode}`);
      if (!mounted.current || sequence !== lists.current[mode]) return;
      if (!Array.isArray(result.items)) throw new Error('대화 목록을 확인할 수 없습니다.');
      const items = result.items.filter(item => item.mode === mode && HEX.test(item.id)).slice(0, 50);
      if (generation === mutations.current[mode]) setHistories(current => ({ ...current, [mode]: items }));
      setErrors(current => ({ ...current, [mode]: '' }));
      // Restore only when no selection/new-chat operation has happened meanwhile.
      if (!activeRef.current[mode] && selection.current[mode] === 0 && items[0]) {
        choose(mode, items[0].id);
        await refreshConversation(items[0].id);
      }
    } catch (error) { if (mounted.current && sequence === lists.current[mode]) setErrors(current => ({ ...current, [mode]: errorText(error) })); }
  }, [choose, refreshConversation]);
  useEffect(() => { void refreshStatus(); modes.forEach(mode => { void refreshHistories(mode); }); }, [refreshStatus, refreshHistories]);
  const selectConversation = useCallback(async (mode: ChatMode, id: string) => {
    const epoch = ++selection.current[mode];
    choose(mode, id); setLoading(current => ({ ...current, [mode]: true })); setErrors(current => ({ ...current, [mode]: '' }));
    try { const value = await refreshConversation(id); if (value.mode !== mode) throw new Error('대화 종류가 일치하지 않습니다.'); }
    catch (error) { if (mounted.current && epoch === selection.current[mode]) setErrors(current => ({ ...current, [mode]: errorText(error) })); }
    finally { if (mounted.current && epoch === selection.current[mode]) setLoading(current => ({ ...current, [mode]: false })); }
  }, [choose, refreshConversation]);
  const newConversation = useCallback(async (mode: ChatMode) => {
    if (locks.current.has(`new-${mode}`)) return null;
    locks.current.add(`new-${mode}`);
    const epoch = ++selection.current[mode];
    setLoading(current => ({ ...current, [mode]: true })); setErrors(current => ({ ...current, [mode]: '' }));
    try {
      const created = await request<Conversation>('/api/chat/conversations', { method: 'POST', body: { mode } });
      // Acknowledged identity survives a failed readback; retry reads, not creates.
      if (mounted.current && epoch === selection.current[mode]) choose(mode, created.id);
      const value = await refreshConversation(created.id);
      if (value.mode !== mode) throw new Error('대화 종류가 일치하지 않습니다.');
      return value;
    } catch (error) { if (mounted.current && epoch === selection.current[mode]) setErrors(current => ({ ...current, [mode]: errorText(error) })); return null; }
    finally { locks.current.delete(`new-${mode}`); if (mounted.current && epoch === selection.current[mode]) setLoading(current => ({ ...current, [mode]: false })); }
  }, [choose, refreshConversation]);
  const dispatch = useCallback(async (id: string, payload: string, replay = false): Promise<Turn | null> => {
    if (locks.current.has(id)) return null;
    locks.current.add(id);
    saveAttempt(id, { payload, state: 'sending', error: '' });
    try {
      const body = JSON.parse(payload) as MessageRequest;
      const result = await request<{ conversation: Conversation; turn: Turn }>(`${conversationPath(id)}/messages`, { method: 'POST', body, timeout: 75000 });
      if (result.conversation.id !== id || result.turn.id !== body.request_id) throw new Error('대화 응답 식별자가 일치하지 않습니다.');
      accept(result.conversation);
      saveAttempt(id, { payload, state: result.turn.state, error: result.turn.error || '' });
      void refreshStatus();
      return result.turn;
    } catch (error) {
      // Only a fresh POST's explicit rejection proves non-admission. A replay
      // conflict cannot disprove an earlier uncertain request's acceptance.
      const rejected = !replay && error instanceof ApiError && [409, 422].includes(error.status);
      saveAttempt(id, { payload, state: rejected ? 'rejected' : 'unknown', error: errorText(error) }); return null;
    }
    finally { locks.current.delete(id); }
  }, [accept, refreshStatus, saveAttempt]);
  const send = useCallback(async (id: string, message: string, context: ChatContext, attachmentIds: string[], capture?: (requestId: string) => void) => {
    const current = cache.current[id];
    const previous = attemptRef.current[id];
    if (!current || !status?.enabled || locks.current.has(id) || previous && ['unknown', 'pending', 'sending', 'rejected'].includes(previous.state)) return null;
    const body: MessageRequest = { request_id: newId(), expected_revision: current.revision, message: message.trim(), consent: true, context, attachment_ids: attachmentIds.slice() };
    const payload = JSON.stringify(body);
    capture?.(body.request_id); // Local receipt exists BEFORE transport, even if POST is lost.
    return dispatch(id, payload);
  }, [dispatch, status]);
  const retry = useCallback(async (id: string) => {
    const attempt = attemptRef.current[id];
    if (!attempt || !['unknown', 'pending', 'failed'].includes(attempt.state)) return null;
    return dispatch(id, attempt.payload, true);
  }, [dispatch]);
  const attachJob = useCallback(async (mode: ChatMode, id: string, conversationId?: string | null) => {
    const target = conversationId === undefined ? activeRef.current[mode] : conversationId;
    if (!target || !HEX.test(id)) throw new Error('제작 작업을 연결할 대화를 확인해 주세요.');
    const key = `${target}:${id}`;
    let requestId = jobRequests.current.get(key);
    if (!requestId) { requestId = newId(); jobRequests.current.set(key, requestId); }
    await request<Conversation>(`${conversationPath(target)}/jobs`, { method: 'POST', body: { request_id: requestId, job_id: id } });
    const verified = await refreshConversation(target);
    if (verified.mode !== mode || !verified.job_ids.includes(id)) throw new Error('대화에 제작 기록이 연결되었는지 확인하지 못했습니다.');
    return verified;
  }, [refreshConversation]);
  const active = useMemo(() => ({ preset: activeIds.preset ? conversations[activeIds.preset] || null : null, studio: activeIds.studio ? conversations[activeIds.studio] || null : null }), [activeIds, conversations]);
  const value = useMemo<ChatStore>(() => ({ status, statusError, histories, activeIds, active, attempts, errors, loading, refreshStatus, refreshHistories, newConversation, selectConversation, refreshConversation, send, retry, attachJob }), [status, statusError, histories, activeIds, active, attempts, errors, loading, refreshStatus, refreshHistories, newConversation, selectConversation, refreshConversation, send, retry, attachJob]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function ChatSidebar({ mode: requestedMode }: { mode?: ChatMode } = {}) {
  const chat = useChat();
  const { route, go } = useRouter();
  const mode: ChatMode = requestedMode || (route === '/studio' ? 'studio' : 'preset');
  if (!chat) return null;
  return <section className="chat-sidebar" aria-label="AI 대화 기록"><div className="section-heading"><h2>대화 기록</h2><Button className="small" busy={chat.loading[mode]} onClick={() => { go(mode === 'preset' ? '/presets' : '/studio'); void chat.newConversation(mode); }}>새 대화</Button></div>
    <div className="chat-mode-controls"><Button className="small ghost" aria-pressed={mode === 'preset'} onClick={() => go('/presets')}>프리셋</Button><Button className="small ghost" aria-pressed={mode === 'studio'} onClick={() => go('/studio')}>영상 제작</Button></div>
    <div className="chat-history-list">{chat.histories[mode].map(item => <button type="button" key={item.id} className={`chat-history-item ${chat.activeIds[mode] === item.id ? 'selected' : ''}`} aria-pressed={chat.activeIds[mode] === item.id} onClick={() => { go(mode === 'preset' ? '/presets' : '/studio'); void chat.selectConversation(mode, item.id); }}>{item.title || '새 대화'}</button>)}{!chat.histories[mode].length && <p className="inline-hint">저장된 대화가 없습니다.</p>}</div>
    <ErrorNotice>{chat.errors[mode]}</ErrorNotice><Button className="small ghost" onClick={() => void chat.refreshHistories(mode)}>대화 목록 새로고침</Button>
  </section>;
}

export interface ChatPanelProps {
  mode: ChatMode; context: ChatContext | null; contextIdentity?: string;
  applyProposal: (proposal: Proposal, submittedContext: ChatContext) => boolean;
  busy?: boolean; active?: boolean; videoAction?: ReactNode;
}
export function ChatPanel(props: ChatPanelProps) {
  const chat = useChat();
  if (!chat) return null;
  return <ChatPanelContent {...props} chat={chat} />;
}
const fieldNames: Record<string, string> = { name: '프리셋 이름', description: '설명', background: '배경색', title_color: '제목 색', caption_color: '자막 색', accent: '강조색', caption_y: '자막 위치', font_size: '글자 크기', fit: '영상 맞춤', title: '제목', script: '대본', project_name: '프로젝트 이름', start: '시작 초', end: '종료 초', mute_original: '원본 음소거' };
function ProposalCard({ turn, apply, disabled }: { turn: Turn; apply: ChatPanelProps['applyProposal']; disabled: boolean }) {
  const [result, setResult] = useState('');
  if (!turn.proposal || turn.state !== 'completed') return null;
  const proposal = turn.proposal;
  const fields = [...Object.entries(proposal.preset_patch), ...Object.entries(proposal.draft_patch)].filter(([key, value]) => fieldNames[key] && value !== null && value !== undefined);
  return <section className="chat-proposal" aria-label="AI 편집 제안"><h3>편집 제안</h3><dl>{fields.map(([key, value]) => <div key={key}><dt>{fieldNames[key]}</dt><dd>{typeof value === 'boolean' ? value ? '켜기' : '끄기' : String(value)}</dd></div>)}</dl>{proposal.suggest_render && <p>설정을 확인한 뒤 영상 만들기를 눌러 주세요.</p>}<p className="inline-hint">아직 저장하거나 영상을 만들지 않았습니다.</p><Button className="small soft" disabled={disabled || !fields.length || result === '제안을 반영했습니다. 저장은 별도로 진행해 주세요.'} onClick={() => {
    try { setResult(apply(proposal, turn.context) ? '제안을 반영했습니다. 저장은 별도로 진행해 주세요.' : '현재 설정이 바뀌어 반영하지 않았습니다. 새 설정으로 다시 요청해 주세요.'); }
    catch { setResult('제안을 반영하지 못했습니다. 현재 설정을 확인해 주세요.'); }
  }}>제안 반영</Button>{result && <p role="status">{result}</p>}</section>;
}
interface ComposerDraft { text: string; images: ImageDescriptor[] }
function ChatPanelContent({ mode, context, contextIdentity, applyProposal, busy = false, active = true, videoAction, chat }: ChatPanelProps & { chat: ChatStore }) {
  const { jobs, updateJobs, pollError } = useStore();
  const conversation = chat.active[mode];
  const id = chat.activeIds[mode];
  const key = id || `${mode}-new`;
  const [drafts, setDrafts] = useState<Record<string, ComposerDraft>>({});
  const previousDraftKey = useRef(key);
  useEffect(() => {
    const previous = previousDraftKey.current; previousDraftKey.current = key;
    if (previous !== `${mode}-new` || !id) return;
    setDrafts(current => current[key] || !current[previous] ? current : { ...current, [key]: current[previous], [previous]: { text: '', images: [] } });
  }, [id, key, mode]);
  const draft = drafts[key] || { text: '', images: [] };
  const [consent, setConsent] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [notice, setNotice] = useState('');
  const [jobError, setJobError] = useState('');
  const [jobRetry, setJobRetry] = useState(0);
  const submittedIdentities = useRef(new Map<string, string | undefined>());
  const composing = useRef(false);
  const uploadLock = useRef(false);
  const alive = useRef(true);
  const view = useRef({ key, active, epoch: 0 });
  if (view.current.key !== key || view.current.active !== active) view.current = { key, active, epoch: view.current.epoch + 1 };
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => { setNotice(''); }, [key]);
  const attempt = id ? chat.attempts[id] : undefined;
  const unresolved = !!attempt && ['unknown', 'pending', 'sending', 'rejected'].includes(attempt.state);
  const working = attempt?.state === 'sending';
  const setDraft = (next: Partial<ComposerDraft>) => setDrafts(current => ({ ...current, [key]: { ...(current[key] || { text: '', images: [] }), ...next } }));
  const jobsKey = conversation?.job_ids.filter(jobId => HEX.test(jobId)).join(',') || '';
  useEffect(() => {
    if (!active || !jobsKey) return;
    const controller = new AbortController();
    setJobError('');
    const ids = jobsKey.split(',');
    void Promise.allSettled(ids.map(jobId => request<Job>(`/api/jobs/${jobId}`, { signal: controller.signal }))).then(results => {
      if (controller.signal.aborted) return;
      const found: Job[] = []; let failure = '';
      results.forEach((result, index) => { if (result.status === 'fulfilled' && result.value.id === ids[index]) found.push(result.value); else failure = '연결된 제작 기록 일부를 불러오지 못했습니다.'; });
      if (found.length) updateJobs(found);
      setJobError(failure);
    });
    return () => controller.abort();
  }, [active, jobsKey, jobRetry, updateJobs]);
  // Pending work is observed by GET only. Never repeat provider POST automatically.
  const pending = conversation?.turns.some(turn => turn.state === 'pending') || attempt?.state === 'pending';
  useEffect(() => {
    if (!active || !id || !pending) return;
    let cancelled = false; let count = 0; let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      if (cancelled || count++ >= 35) return;
      try { await chat.refreshConversation(id); } catch { /* explicit readback remains available */ }
      if (!cancelled) timer = setTimeout(poll, 2000);
    };
    timer = setTimeout(poll, 2000);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [active, id, pending, chat.refreshConversation]);
  const lookup = async () => {
    if (!id) return;
    const epoch = view.current.epoch;
    try { await chat.refreshConversation(id); if (alive.current && epoch === view.current.epoch) setNotice('서버에 저장된 대화를 확인했습니다.'); }
    catch (error) { if (alive.current && epoch === view.current.epoch) setNotice(errorText(error)); }
  };
  const finishSend = async (retry = false) => {
    if (!active || busy || uploading || working || !consent || !id || !context) return;
    const epoch = view.current.epoch;
    const replay = retry && attempt ? JSON.parse(attempt.payload) as MessageRequest : null;
    const sentText = replay ? replay.message : draft.text;
    const sentImages = replay ? replay.attachment_ids : draft.images.map(image => image.id);
    setNotice('');
    const turn = retry ? await chat.retry(id) : await chat.send(id, draft.text, context, sentImages, requestId => {
      submittedIdentities.current.set(requestId, contextIdentity);
    });
    if (!alive.current || view.current.epoch !== epoch) return;
    if (turn?.state === 'completed') setDrafts(current => {
      const currentDraft = current[key];
      return currentDraft && currentDraft.text.trim() === sentText.trim() && JSON.stringify(currentDraft.images.map(image => image.id)) === JSON.stringify(sentImages)
        ? { ...current, [key]: { text: '', images: [] } } : current;
    });
  };
  const upload = async (files: FileList | null) => {
    if (!files?.length || uploadLock.current || !active) return;
    const selected = Array.from(files); const epoch = view.current.epoch;
    if (draft.images.length + selected.length > 2) { setNotice('참고 이미지는 최대 2장입니다.'); return; }
    if (selected.some(file => !['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 4 * 1024 * 1024)) { setNotice('JPEG·PNG·WebP 이미지, 파일당 4MiB 이하만 첨부할 수 있습니다.'); return; }
    uploadLock.current = true; setUploading(true); setNotice('');
    try {
      for (const file of selected) {
        const data = new FormData(); data.append('file', file);
        const image = await request<ImageDescriptor>('/api/chat/attachments', { method: 'POST', body: data });
        if (!privateImageUrl(image)) throw new Error('첨부 이미지의 비공개 주소를 확인할 수 없습니다.');
        if (!alive.current || epoch !== view.current.epoch) return;
        setDrafts(current => ({ ...current, [key]: { ...(current[key] || { text: '', images: [] }), images: [...(current[key]?.images || []), image].slice(0, 2) } }));
      }
    } catch (error) { if (alive.current && epoch === view.current.epoch) setNotice(errorText(error)); }
    finally { uploadLock.current = false; if (alive.current) setUploading(false); }
  };
  const enabled = chat.status?.enabled === true;
  const canSend = enabled && !!context && !!conversation && consent && !!draft.text.trim() && !busy && !uploading && !working && !unresolved && active && !pending;
  return <section className="chat-panel" aria-label={mode === 'preset' ? '프리셋 AI 대화' : '영상 제작 AI 대화'} aria-busy={working || undefined}>
    <header className="chat-panel-heading"><div><span className="eyebrow">AI 작업 대화</span><h2>{conversation?.title || (mode === 'preset' ? '어떤 스타일을 만들까요?' : '어떤 영상을 만들까요?')}</h2></div><Button className="small ghost" busy={chat.loading[mode]} disabled={!active} onClick={() => void chat.newConversation(mode)}>새 대화</Button></header>
    {!enabled && <div className="notice" role="status">AI 연결을 사용할 수 없습니다. 직접 편집과 영상 제작은 계속할 수 있습니다.<Button className="small" onClick={() => void chat.refreshStatus()}>연결 확인</Button></div>}
    <ErrorNotice>{chat.statusError || chat.errors[mode]}</ErrorNotice>
    {enabled && chat.status && <p className="chat-budget">{chat.status.provider} · {chat.status.model} · 오늘 남은 요청: 이 작업실 {chat.status.remaining.session_requests}, 전체 {chat.status.remaining.global_requests}</p>}
    <div className="chat-history" aria-label="대화 내용" aria-live="polite" aria-relevant="additions text">
      {!conversation?.turns.length && <div className="chat-empty"><h3>{mode === 'preset' ? '원하는 분위기를 말해 주세요' : '제목과 대본, 편집 방향을 함께 정해요'}</h3><p>AI가 현재 설정을 바탕으로 제안합니다. 제안을 확인하고 반영해야 미리보기가 바뀝니다.</p>{!id && <Button className="soft" busy={chat.loading[mode]} onClick={() => void chat.newConversation(mode)}>대화 시작</Button>}</div>}
      {conversation?.turns.map(turn => <article className="chat-turn" key={turn.id}><div className="chat-message user"><span className="chat-speaker">나</span><p>{turn.user_text}</p>{!!turn.attachments?.length && <div className="chat-attachments">{turn.attachments.map(image => privateImageUrl(image) && <img key={image.id} src={privateImageUrl(image)!} alt={image.name} loading="lazy" />)}</div>}</div><div className="chat-message assistant"><span className="chat-speaker">AI</span>{turn.state === 'pending' ? <p role="status">응답을 기다리고 있습니다. 새 요청 없이 처리 상태를 확인합니다.</p> : turn.state === 'failed' ? <ErrorNotice>{turn.error || 'AI 응답을 만들지 못했습니다. 같은 요청 확인은 추가 생성을 하지 않습니다.'}</ErrorNotice> : <p className="chat-assistant-text">{turn.assistant_text}</p>}<ProposalCard turn={turn} apply={(proposal, submitted) => (contextIdentity === undefined || (submittedIdentities.current.has(turn.id) && submittedIdentities.current.get(turn.id) === contextIdentity)) && applyProposal(proposal, submitted)} disabled={busy || !active || working} /></div></article>)}
      {conversation?.job_ids.map(jobId => { const job = jobs.find(item => item.id === jobId); return job ? <section className="chat-job" key={jobId} aria-label="대화에 연결된 제작 기록"><h3>{job.title || '영상 제작'}</h3><JobResult job={job} active={active} /></section> : <p key={jobId} className="inline-hint">연결된 제작 기록을 불러오는 중입니다.</p>; })}
      <ErrorNotice onRetry={() => setJobRetry(value => value + 1)}>{jobError || (jobsKey ? pollError : '')}</ErrorNotice>
    </div>
    <form className="chat-composer" onSubmit={event => { event.preventDefault(); if (canSend) void finishSend(); }}>
      <p id={`chat-privacy-${mode}`} className="chat-privacy">메시지, 현재 제목·대본·스타일과 선택한 참고 이미지를 OpenAI에 보냅니다. 원본 영상은 서버에 저장·제작용으로만 사용하며 AI에 전송하지 않습니다. 영상 전체 분석·음성 인식 기능은 아닙니다.</p>
      <label className="chat-consent"><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} aria-describedby={`chat-privacy-${mode}`} />외부 AI 전송에 동의합니다</label>
      <label className="sr-only" htmlFor={`chat-message-${mode}`}>AI에게 요청할 내용</label><textarea id={`chat-message-${mode}`} value={draft.text} maxLength={Math.min(3000, chat.status?.limits.max_message_chars || 3000)} rows={3} placeholder={mode === 'preset' ? '예: 차분한 파란 배경에 자막을 더 크게 해줘' : '예: 이 대본을 30초 영상에 맞게 다듬어줘'} onChange={event => setDraft({ text: event.target.value })} onCompositionStart={() => { composing.current = true; }} onCompositionEnd={() => { composing.current = false; }} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing && !composing.current && event.keyCode !== 229) { event.preventDefault(); if (canSend) void finishSend(); } }} />
      {!!draft.images.length && <div className="chat-attachments">{draft.images.map(image => <div key={image.id}>{privateImageUrl(image) && <img src={privateImageUrl(image)!} alt={image.name} />}<Button className="small ghost" aria-label={`${image.name} 첨부 제거`} disabled={uploading || working} onClick={() => setDraft({ images: draft.images.filter(item => item.id !== image.id) })}>제거</Button></div>)}</div>}
      <div className="chat-composer-actions"><label className="chat-file-input"><span>{uploading ? '이미지 올리는 중…' : '참고 이미지 · 최대 2장'}</span><input type="file" accept="image/jpeg,image/png,image/webp" multiple aria-label="참고 이미지 첨부" disabled={uploading || working || draft.images.length >= 2 || !active} onChange={event => { const files = event.currentTarget.files; void upload(files); event.currentTarget.value = ''; }} /></label>{videoAction}<Button type="submit" className="primary" busy={working} disabled={!canSend}>{working ? '응답 기다리는 중…' : '보내기'}</Button></div>
      {!conversation && id && <Button className="small" onClick={() => void lookup()}>대화 다시 불러오기</Button>}
      {pending && !attempt && <Button className="small" onClick={() => void lookup()}>처리 상태 확인</Button>}
      {attempt && ['rejected', 'ready'].includes(attempt.state) && <div className="chat-recovery"><ErrorNotice>{attempt.error}</ErrorNotice><p className="inline-hint">요청이 접수되지 않았습니다. 처리 상태를 확인하고 설정을 수정한 뒤 보내기를 누르면 새 요청을 시작합니다.</p>{attempt.state === 'rejected' && <Button className="small" disabled={!active} onClick={() => void lookup()}>처리 상태 확인</Button>}</div>}
      {attempt && ['unknown', 'pending', 'failed'].includes(attempt.state) && <div className="chat-recovery"><ErrorNotice>{attempt.error}</ErrorNotice><p className="inline-hint">응답을 받지 못해도 서버에서 처리했을 수 있습니다. 같은 요청 재확인은 내용을 바꾸거나 새 AI 생성을 시작하지 않습니다.</p><Button className="small" disabled={working} onClick={() => void lookup()}>처리 상태 확인</Button><Button className="small" disabled={working || !consent || !active || busy} onClick={() => void finishSend(true)}>같은 요청 재확인</Button></div>}
      {notice && <p role="status" className="chat-notice">{notice}</p>}
    </form>
  </section>;
}
