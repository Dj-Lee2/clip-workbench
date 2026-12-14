import { useEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from 'react';
import { ArrowClockwise, ArrowRight, ArrowSquareOut, BookmarkSimple, Check, Clock, FilmStrip, FolderOpen, Info, Trash, WarningCircle, X } from '@phosphor-icons/react';
import { countText, dateText, durationText, safeSourceUrl, safeThumbnail, viewsPerDay } from './model';
import { request } from './api';
import { useStore } from './store';
import { useRouter } from './router';
import type { Observation, SourceVideo } from './types';

export function Button({ children, busy, className = '', ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { busy?: boolean }) {
  return <button type="button" className={`button ${className}`} {...props} disabled={props.disabled || busy} aria-busy={busy || undefined}>{children}</button>;
}
export function ErrorNotice({ children, onRetry }: { children: ReactNode; onRetry?: () => void }) {
  if (!children) return null;
  return <div role="alert" className="notice error"><WarningCircle size={20} aria-hidden="true" /><div>{children}{onRetry && <Button className="small" onClick={onRetry}>다시 시도</Button>}</div></div>;
}
export function Note({ children }: { children: ReactNode }) {
  return <div className="notice"><Info size={19} aria-hidden="true" /><div>{children}</div></div>;
}
export function EmptyState({ icon, title, children, action }: { icon?: ReactNode; title: string; children: ReactNode; action?: ReactNode }) {
  return <div className="empty-state"><div className="empty-icon">{icon || <FilmStrip size={28} weight="light" />}</div><h3>{title}</h3><p>{children}</p>{action && <div className="empty-actions">{action}</div>}</div>;
}
export function Skeleton({ rows = 3, label = '불러오는 중' }: { rows?: number; label?: string }) {
  return <div className="skeleton-stack" role="status" aria-label={label}>{Array.from({ length: rows }, (_, i) => <div className="skeleton-row" key={i}><div /><div><span /><span /></div></div>)}<span className="sr-only">{label}</span></div>;
}
export function PageHeading({ eyebrow, title, description, action }: { eyebrow?: string; title: string; description: string; action?: ReactNode }) {
  return <header className="page-heading"><div>{eyebrow && <div className="eyebrow">{eyebrow}</div>}<h1 tabIndex={-1}>{title}</h1><p>{description}</p></div>{action && <div className="heading-action">{action}</div>}</header>;
}
export function Modal({ title, children, onClose, wide = false, busy = false }: { title: string; children: ReactNode; onClose: () => void; wide?: boolean; busy?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const closeRef = useRef(onClose); closeRef.current = () => { if (!busy) onClose(); };
  useEffect(() => {
    const dialog = ref.current;
    const active = document.activeElement as HTMLElement | null;
    dialog?.showModal();
    const cancel = (event: Event) => { event.preventDefault(); closeRef.current(); };
    dialog?.addEventListener('cancel', cancel);
    return () => { dialog?.removeEventListener('cancel', cancel); dialog?.close(); if (active?.isConnected) active.focus(); };
  }, []);
  return <dialog ref={ref} className={`modal ${wide ? 'wide' : ''}`} aria-label={title} aria-busy={busy || undefined} onClick={event => { if (event.target === event.currentTarget) { const rect = event.currentTarget.getBoundingClientRect(); if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) closeRef.current(); } }}><div className="modal-heading"><h2>{title}</h2><Button className="icon-button ghost" aria-label="대화상자 닫기" disabled={busy} onClick={() => closeRef.current()}><X size={22} /></Button></div>{children}</dialog>;
}
export function ActionError({ name }: { name: string }) {
  const { actions } = useStore();
  return <ErrorNotice>{actions[name]?.error}</ErrorNotice>;
}
export function SourceCard({ video, inLibrary = false, onHistory, onRemove }: { video: SourceVideo; inLibrary?: boolean; onHistory?: (video: SourceVideo) => void; onRemove?: (video: SourceVideo) => void }) {
  const { boot, run, actions, upsertVideo, setDraft } = useStore();
  const { go } = useRouter();
  const [imageFailed, setImageFailed] = useState(false);
  const saved = boot?.library.some(item => item.id === video.id);
  const image = safeThumbnail(video.thumbnail_url);
  const source = safeSourceUrl(video.url);
  const key = `source-${video.id}`;
  const act = async (refresh = false) => {
    const result = await run<SourceVideo>(key, () => request(refresh ? `/api/library/${video.id}/refresh` : '/api/library', { method: 'POST', body: refresh ? {} : { video } }), refresh ? '공개 정보를 새로 관측했습니다.' : '보관함에 소재를 저장했습니다.');
    if (result) upsertVideo(result);
  };
  return <article className="source-card">
    <div className="source-thumbnail">{image && !imageFailed ? <img src={image} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setImageFailed(true)} /> : <FilmStrip size={30} weight="light" aria-label="미리보기 이미지 없음" />}<span className="duration">{durationText(video.duration)}</span></div>
    <div className="source-body"><p className="source-channel">{video.channel || '채널 정보 미제공'}</p><h3>{source ? <a href={source} target="_blank" rel="noopener noreferrer">{video.title || '제목 미제공'}<ArrowSquareOut size={15} aria-label="YouTube 새 탭" /></a> : video.title || '제목 미제공'}</h3>
      <div className="source-facts"><span>조회 {countText(video.view_count)}</span><span>게시 {dateText(video.published_at)}</span>{viewsPerDay(video) != null && <span className="source-velocity" title="수집 시점의 조회수를 게시 후 지난 날 수로 나눈 값입니다.">하루 평균 {countText(viewsPerDay(video))}</span>}</div>
      <div className="source-observed"><Clock size={14} /> {dateText(video.collected_at, true)} 수집</div>
      {!!video.warnings?.length && <p className="inline-hint">{video.warnings.join(' ')}</p>}
      {video.description && <details className="source-description"><summary>공개 설명 보기</summary><p>{video.description}</p></details>}
      <div className="source-actions"><Button className="small" busy={actions[key]?.busy} disabled={saved && !inLibrary} onClick={() => void act(inLibrary)}>{inLibrary ? <ArrowClockwise size={17} /> : saved ? <Check size={17} /> : <BookmarkSimple size={17} />}{inLibrary ? '새로 관측' : saved ? '저장됨' : '소재 저장'}</Button>
        <Button className="small soft" onClick={() => { setDraft(current => ({ ...current, reference: video })); go('/studio'); }}>제작에 참고<ArrowRight size={17} /></Button>
        {inLibrary && <div className="source-icon-actions"><Button className="icon-button small ghost" aria-label={`${video.title} 관측 기록`} title="관측 기록" onClick={() => onHistory?.(video)}><Clock size={18} /></Button><Button className="icon-button small ghost" aria-label={`${video.title} 보관함에서 삭제`} title="보관함에서 삭제" onClick={() => onRemove?.(video)}><Trash size={18} /></Button></div>}
      </div><ActionError name={key} />
    </div>
  </article>;
}
export function HistoryModal({ video, onClose }: { video: SourceVideo; onClose: () => void }) {
  const [items, setItems] = useState<Observation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController(); setLoading(true); setError('');
    request<{ items: Observation[] }>(`/api/library/${video.id}/history`, { signal: controller.signal }).then(result => { if (!controller.signal.aborted) setItems(result.items); }).catch(error => { if (!controller.signal.aborted) setError(error instanceof Error ? error.message : '기록을 불러오지 못했습니다.'); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [video.id, retry]);
  return <Modal title="관측 기록" onClose={onClose}><p className="modal-context">{video.title}</p><Note>이 작업실에서 수집한 시점의 관측값입니다. 저장 전의 과거 조회수는 제공하지 않습니다.</Note>{loading ? <Skeleton rows={2} /> : error ? <ErrorNotice onRetry={() => setRetry(n => n + 1)}>{error}</ErrorNotice> : items.length ? <div className="table-wrap"><table><thead><tr><th scope="col">수집 시점</th><th scope="col">조회수</th></tr></thead><tbody>{items.map((item, i) => <tr key={`${item.collected_at}-${i}`}><td>{dateText(item.collected_at, true)}</td><td className="numeric">{countText(item.view_count)}</td></tr>)}</tbody></table></div> : <EmptyState icon={<Clock size={28} />} title="관측 기록이 없습니다">새로 관측하면 해당 시점의 공개 조회수가 기록됩니다.</EmptyState>}</Modal>;
}
export function RemoveSourceModal({ video, onClose }: { video: SourceVideo; onClose: () => void }) {
  const { run, actions, setBoot } = useStore();
  const key = `remove-${video.id}`;
  const remove = async () => {
    const result = await run(key, () => request<{ ok: boolean }>(`/api/library/${video.id}`, { method: 'DELETE' }), '보관함에서 삭제했습니다.');
    if (result?.ok) { setBoot(current => current ? ({ ...current, library: current.library.filter(item => item.id !== video.id) }) : current); onClose(); }
  };
  return <Modal title="보관함에서 삭제할까요?" onClose={onClose}><p className="modal-context">{video.title}</p><p>저장한 메타데이터와 관측 기록을 삭제합니다. 원본 YouTube 영상과 만든 영상은 그대로 유지됩니다.</p><ActionError name={key} /><div className="modal-actions"><Button onClick={onClose}>취소</Button><Button className="danger" busy={actions[key]?.busy} onClick={() => void remove()}><Trash size={18} />{actions[key]?.busy ? '삭제 중…' : '보관함에서 삭제'}</Button></div></Modal>;
}
export function LocalOnly({ platform, mode }: { platform?: string; mode?: string }) { return <span className="local-pill"><FolderOpen size={15} aria-hidden="true" />{mode === 'web' ? '웹 작업실' : platform ? `${platform} · 로컬 작업` : '작업실 연결 중'}</span>; }
