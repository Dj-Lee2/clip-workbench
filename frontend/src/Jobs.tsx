import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowClockwise, ArrowRight, CheckCircle, DownloadSimple, FileText, FilmStrip, FolderOpen, Package, PencilSimple, Trash, WarningCircle } from '@phosphor-icons/react';
import { request } from './api';
import { ActionError, Button, EmptyState, ErrorNotice, Modal, Note, PageHeading, Skeleton } from './components';
import { dateText, durationText, isPending, jobLabel, safeMediaUrl, timingText } from './model';
import { Link, useRouter } from './router';
import { useStore } from './store';
import { StorageMeter } from './workspace-tools';
import type { Asset, Job } from './types';

export function JobProgress({ job }: { job: Job }) {
  const progress = Math.min(100, Math.max(0, Number(job.progress) || 0));
  return <div className={`job-progress ${job.status}`}><div className="progress-caption"><span className={`status-badge ${job.status}`}>{job.status === 'completed' && <CheckCircle size={15} />}{jobLabel(job)}</span>{isPending(job) && <span className="numeric">{Math.round(progress)}%</span>}</div>{isPending(job) && <progress value={progress} max="100" aria-label="영상 제작 진행률" />}<p role={isPending(job) ? 'status' : undefined}>{job.message || (job.status === 'queued' ? '순서가 되면 제작을 시작합니다.' : '')}</p>{job.status === 'failed' && <ErrorNotice>{job.error || '영상 제작에 실패했습니다. 입력 파일과 구간을 확인해 주세요.'}</ErrorNotice>}</div>;
}
export function JobResult({ job, active = true, compact = false }: { job: Job; active?: boolean; compact?: boolean }) {
  const { boot, run, actions } = useStore();
  const [confirm, setConfirm] = useState(false);
  const [installed, setInstalled] = useState<{ folder_name: string; path: string; message: string } | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const [videoError, setVideoError] = useState('');
  const key = `install-${job.id}`;
  useEffect(() => { if (!active) { videoRef.current?.pause(); setConfirm(false); } }, [active]);
  useEffect(() => { setInstalled(null); setVideoError(''); setConfirm(false); }, [job.id]);
  const windows = /^win/i.test(boot?.platform || '');
  if (job.status !== 'completed' || !job.result || !job.downloads) return <JobProgress job={job} />;
  const video = safeMediaUrl(job.downloads.video);
  const subtitles = safeMediaUrl(job.downloads.subtitles);
  const capcut = safeMediaUrl(job.downloads.capcut);
  const install = async () => {
    if (!windows) return;
    const result = await run(key, () => request<{ folder_name: string; path: string; message: string }>(`/api/jobs/${job.id}/install-capcut`, { method: 'POST', body: {}, timeout: 120000 }), '선택한 폴더에 새 CapCut 초안을 추가했습니다.');
    if (result) { setInstalled(result); setConfirm(false); }
  };
  return <div className={`job-result ${compact ? 'compact' : ''}`}>
    {!compact && <div className="output-video">{video ? <video ref={videoRef} controls preload="metadata" src={video} playsInline onError={() => setVideoError('이 브라우저에서 완성 영상을 재생할 수 없습니다. MP4 파일을 내려받아 확인해 주세요.')} aria-label="완성된 세로 영상" /> : <ErrorNotice>완성 영상 주소를 확인할 수 없습니다.</ErrorNotice>}</div>}
    <div className="result-details"><div className="result-heading"><CheckCircle size={24} weight="fill" /><h3>영상이 완성되었습니다</h3></div><p className="muted">{durationText(job.result.duration)} · {job.result.width} × {job.result.height} · MP4</p><p className="inline-hint">{timingText(job.result.timing_mode)}</p><ErrorNotice>{videoError}</ErrorNotice>
      <div className="download-actions">{video && <a href={video} download className="button primary"><DownloadSimple size={18} />MP4 다운로드</a>}{subtitles && <a href={subtitles} download className="button"><FileText size={18} />SRT 자막</a>}{capcut && <a href={capcut} download className="button"><Package size={18} />CapCut ZIP</a>}</div>
      <div className="capcut-export"><h4>{windows ? 'CapCut에서 이어서 편집' : 'CapCut 초안 내보내기'}</h4><p>ZIP에는 편집 가능한 초안과 리소스가 담깁니다. CapCut 버전에 따라 호환 확인이 필요합니다.</p>{windows ? boot?.capcut_dir ? <><Button onClick={() => setConfirm(true)} busy={actions[key]?.busy}><FolderOpen size={18} />CapCut 폴더에 추가</Button><p className="path-hint">대상: {boot.capcut_dir}</p></> : <Link to="/settings" className="button">CapCut 작업 폴더 설정<ArrowRight size={17} /></Link> : <p className="inline-hint">CapCut ZIP을 Windows 편집 환경으로 옮길 수 있습니다. 실제 CapCut에서 열리는지는 검증되지 않았습니다.</p>}
      {windows && installed && <div className="notice success"><CheckCircle size={20} /><div><strong>새 초안을 추가했습니다</strong><p>{installed.message}</p><p className="path-hint">{installed.path}</p></div></div>}{windows && <ActionError name={key} />}
      </div>{!!job.result.warnings?.length && <div className="result-warnings"><WarningCircle size={18} /><ul>{job.result.warnings.map((warning, i) => <li key={i}>{warning}</li>)}</ul></div>}
    </div>
    {windows && confirm && active && <Modal title="CapCut 작업 폴더에 추가" onClose={() => setConfirm(false)}><p>아래 폴더에 새 초안을 만듭니다. 기존 프로젝트는 덮어쓰지 않으며, CapCut을 자동으로 실행하지 않습니다.</p><div className="destination"><span>직접 선택한 대상 폴더</span><code>{boot?.capcut_dir}</code></div><Note>추가 후 CapCut에서 초안을 열어 영상·자막·음성 트랙을 확인해 주세요.</Note><ActionError name={key} /><div className="modal-actions"><Button onClick={() => setConfirm(false)}>취소</Button><Button className="primary" busy={actions[key]?.busy} onClick={() => void install()}><FolderOpen size={18} />{actions[key]?.busy ? '초안 복사 중…' : '이 폴더에 새 초안 추가'}</Button></div></Modal>}
  </div>;
}
/** Explicit housekeeping for one job: reuse its inputs for a new edit, or delete it and its files. */
function ProjectTools({ job, active, onChanged }: { job: Job; active: boolean; onChanged: () => void }) {
  const { boot, run, actions, removeJob, setDraft, setToast } = useStore();
  const { go } = useRouter();
  const [confirm, setConfirm] = useState(false);
  useEffect(() => { setConfirm(false); }, [job.id, active]);
  const removeKey = `job-delete-${job.id}`, reuseKey = `job-reuse-${job.id}`;
  const remove = async () => {
    const result = await run(removeKey, () => request<{ ok: boolean }>(`/api/jobs/${job.id}`, { method: 'DELETE' }), '제작 기록과 결과 파일을 삭제했습니다.');
    if (result?.ok) { setConfirm(false); removeJob(job.id); onChanged(); }
  };
  const reuse = async () => {
    const result = await run(reuseKey, () => request<{ items: Asset[] }>('/api/media'));
    if (!result || !Array.isArray(result.items)) return;
    const asset = result.items.find(item => item.id === job.asset_id && item.kind !== 'audio') || null;
    const options = job.options || {};
    const music = options.music_asset_id ? result.items.find(item => item.id === options.music_asset_id && item.kind === 'audio') || null : null;
    const end = typeof options.end === 'number' && asset && options.end < asset.duration - 0.05 ? String(Math.round(options.end * 10) / 10) : '';
    const preset = job.preset && boot?.presets.some(item => item.id === job.preset!.id) ? job.preset.id : '';
    setDraft(current => ({ ...current, asset, demo: false, project_name: options.project_name || '', title: options.title || '', script: options.script || '',
      start: String(typeof options.start === 'number' ? Math.round(options.start * 10) / 10 : 0), end, mute_original: options.mute_original === true,
      quality: options.width === 1080 ? '1080p' : '720p', cues: options.cues?.length ? options.cues : null, preset_id: preset || current.preset_id,
      segments: options.segments && options.segments.length >= 2 ? options.segments : null, music, music_volume: typeof options.music_volume === 'number' ? options.music_volume : undefined,
      original_volume: typeof options.original_volume === 'number' ? options.original_volume : null }));
    setToast(asset ? '이 기록의 제목·대본·구간을 영상 제작에 불러왔습니다.' : '제목·대본을 불러왔습니다. 원본 영상은 삭제되어 다시 선택해 주세요.');
    go('/studio');
  };
  return <div className="project-tools">
    <Button busy={actions[reuseKey]?.busy} onClick={() => void reuse()}><PencilSimple size={17} />이 설정으로 다시 만들기</Button>
    <Button className="text-error" disabled={isPending(job)} title={isPending(job) ? '만드는 중인 작업은 끝난 뒤 삭제할 수 있습니다.' : undefined} onClick={() => setConfirm(true)}><Trash size={17} />기록 삭제</Button>
    <ActionError name={reuseKey} />
    {confirm && active && <Modal title="제작 기록을 삭제할까요?" busy={actions[removeKey]?.busy} onClose={() => setConfirm(false)}><p className="modal-context">{job.title || '제목 없는 영상'}</p><p>이 기록의 완성 영상·자막·CapCut 초안을 서버에서 삭제합니다. 내려받은 파일, 올려 둔 원본 영상, 프리셋은 그대로 남습니다. 삭제한 뒤에는 되돌릴 수 없습니다.</p><ActionError name={removeKey} /><div className="modal-actions"><Button disabled={actions[removeKey]?.busy} onClick={() => setConfirm(false)}>취소</Button><Button className="danger" busy={actions[removeKey]?.busy} onClick={() => void remove()}><Trash size={18} />{actions[removeKey]?.busy ? '삭제 중…' : '삭제'}</Button></div></Modal>}
  </div>;
}
export function Projects({ active }: { active: boolean }) {
  const { jobs, updateJobs, run, actions, activeJob: selected, setActiveJob: setSelected } = useStore();
  const [storageRevision, setStorageRevision] = useState(0);
  const refresh = useCallback(async () => {
    const result = await run('projects-read', () => request<{ items: Job[] }>('/api/projects'));
    if (result) updateJobs(result.items);
  }, [run, updateJobs]);
  useEffect(() => { if (active) void refresh(); }, [active, refresh]);
  const current = jobs.find(job => job.id === selected) || jobs[0];
  return <><PageHeading eyebrow="영상 작업 공간" title="제작 기록" description="진행 중인 작업과 완성된 영상, 자막, CapCut 초안을 모아 봅니다." action={<Link to="/studio" className="button primary"><FilmStrip size={19} />새 영상 만들기</Link>} />
    <div className="list-toolbar"><span className="muted">작업 {jobs.length}개</span>{active && <StorageMeter revision={`${storageRevision}:${jobs.length}:${jobs.filter(job => job.status === 'completed').length}`} compact />}<Button busy={actions['projects-read']?.busy} onClick={() => void refresh()}><ArrowClockwise size={18} />목록 새로고침</Button></div><ActionError name="projects-read" />
    {actions['projects-read']?.busy && !jobs.length ? <Skeleton rows={3} /> : !jobs.length ? <EmptyState icon={<FilmStrip size={28} />} title="아직 만든 영상이 없습니다" action={<Link to="/studio" className="button primary">영상 제작으로 이동<ArrowRight size={18} /></Link>}>내 영상 파일과 대본을 준비하면 여기에서 제작 진행 상황과 결과를 확인할 수 있습니다.</EmptyState> : <div className="projects-layout"><div className="project-list" aria-label="제작 작업 선택">{jobs.map(job => <button type="button" key={job.id} className={`project-row ${current?.id === job.id ? 'selected' : ''}`} onClick={() => setSelected(job.id)} aria-pressed={current?.id === job.id}>{safeMediaUrl(job.downloads?.poster) ? <img className="project-thumb" src={safeMediaUrl(job.downloads?.poster)} alt="" loading="lazy" /> : <div className="project-icon"><FilmStrip size={23} /></div>}<div className="project-row-body"><strong>{job.title || '제목 없는 영상'}</strong><span>{dateText(job.created_at, true)}</span><span className={`status-badge ${job.status}`}>{jobLabel(job)}{isPending(job) ? ` · ${Math.round(job.progress || 0)}%` : ''}</span></div></button>)}</div>{current && <section className="panel selected-project" aria-label="선택한 제작 작업"><div className="section-heading"><h2>{current.title || '제목 없는 영상'}</h2><span className="muted">{dateText(current.created_at, true)}</span></div><JobResult job={current} active={active} /><ProjectTools job={current} active={active} onChanged={() => setStorageRevision(value => value + 1)} /></section>}</div>}
  </>;
}
