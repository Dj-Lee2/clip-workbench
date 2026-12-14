import { useEffect, useRef, useState, type CSSProperties } from 'react';
import { ArrowRight, CheckCircle, Copy, FilmStrip, FloppyDisk, Palette, Trash, X } from '@phosphor-icons/react';
import { Button, EmptyState, ErrorNotice } from './components';
import { safeMediaUrl, safeSourceUrl, safeThumbnail } from './model';
import { ChatPanel } from './chat';
import { contextSnapshot, sameContext, patchDraft } from './chat-editor';
import type { Preset } from './types';
import { MarkedText, StyleModeControls } from './shorts-starters';
import { isCustomPreset, usePresetEditor } from './preset-editor';
import { Link } from './router';
import { useStore } from './store';

export function Presets({ active }: { active: boolean }) {
  const { boot, draft, setDraft, toast, setToast } = useStore();
  const { edit, dirty, busy, error, pendingReadback, pendingDeletion, starterRevision, change, duplicate, save, saveAndApply, apply, askDelete } = usePresetEditor();
  const [manual, setManual] = useState(false);
  const [source, setSource] = useState(false);
  const [collapsed, setCollapsed] = useState(true);
  const [mediaError, setMediaError] = useState('');
  const player = useRef<HTMLVideoElement>(null);
  const media = safeMediaUrl(draft.asset?.url);
  useEffect(() => { if (!active) player.current?.pause(); }, [active]);
  useEffect(() => { setMediaError(''); setSource(false); }, [media]);
  useEffect(() => { if (starterRevision) { setCollapsed(false); setSource(false); } }, [starterRevision]);
  if (!edit) return <EmptyState title="프리셋을 불러오지 못했습니다">설정에서 연결 상태를 다시 확인해 주세요.</EmptyState>;
  const custom = isCustomPreset(edit.id);
  const builtin = !!edit.id && !custom;
  const title = draft.title.trim() || '나만의 영상 제목';
  const caption = draft.script.trim().split(/\n/).find(Boolean)?.slice(0, 100) || '직접 입력한 자막이 표시됩니다';
  return <div className={`preset-workspace ${collapsed ? 'preview-collapsed' : ''}`}>
    <div className="preset-editor-column">
      <header className="workspace-heading"><div><span className="eyebrow">직접 만드는 영상 스타일</span><h1 tabIndex={-1}>프리셋 작업실</h1></div><Button aria-expanded={manual} onClick={() => setManual(value => !value)}><Palette size={15} />{manual ? 'AI 대화로 돌아가기' : '직접 조정'}</Button></header>
      <div className="preset-guide-link"><span>장면부터 만드는 방법이 궁금하다면</span><Link to="/guides">만드는 순서 보기<ArrowRight size={14} /></Link></div>
      <div hidden={manual} className="chat-main"><ChatPanel mode="preset" active={active && !manual} contextIdentity={edit.id} context={contextSnapshot(edit, draft)} busy={busy || pendingReadback} applyProposal={(proposal, submitted) => {
        if (!active || busy || pendingReadback || !sameContext(contextSnapshot(edit, draft), submitted)) return false;
        for (const [key, value] of Object.entries(proposal.preset_patch)) if (value != null && key !== 'id') change(key as keyof Preset, value as Preset[keyof Preset]);
        setDraft(current => patchDraft(current, proposal.draft_patch)); return true;
      }} /></div>
      <div className="preset-editor-body" hidden={!manual}>
        <section className="preset-paper" aria-labelledby="style-colors-heading"><div className="paper-heading"><div><h2 id="style-colors-heading">색상과 자막 조정</h2><p>색상과 자막 배치를 직접 조정합니다.</p></div></div>
          <fieldset disabled={busy || pendingDeletion} className="preset-controls"><legend className="sr-only">프리셋 스타일 설정</legend><div className="field"><label htmlFor="editor-preset-name">프리셋 이름</label><input id="editor-preset-name" value={edit.name} maxLength={50} disabled={busy || pendingDeletion} onChange={event => change('name', event.target.value)} /></div><div className="color-fields">{([['background', '배경'], ['title_color', '제목'], ['caption_color', '자막'], ['accent', '강조']] as const).map(([key, label]) => <div className="field" key={key}><label htmlFor={`preset-${key}`}>{label} 색상</label><div className="color-control"><span className="color-chip" aria-hidden="true" style={{ background: edit[key] }} /><input id={`preset-${key}`} aria-label={`프리셋 ${label} 색상`} type="color" value={edit[key]} onChange={event => change(key, event.target.value)} /><span>{edit[key].toUpperCase()}</span></div></div>)}</div>
          <div className="style-range-fields"><div className="field"><label htmlFor="preset-font-size">자막 크기 <output>{edit.font_size}px</output></label><input id="preset-font-size" aria-label="프리셋 자막 크기" type="range" min="24" max="64" step="1" value={edit.font_size} onChange={event => change('font_size', Number(event.target.value))} /><div className="range-ends"><span>작게</span><span>크게</span></div></div><div className="field"><label htmlFor="preset-caption-y">자막 위치 <output>상단에서 {Math.round(edit.caption_y * 100)}%</output></label><input id="preset-caption-y" aria-label="프리셋 자막 위치" type="range" min="0.55" max="0.92" step="0.01" value={edit.caption_y} onChange={event => change('caption_y', Number(event.target.value))} /></div><div className="field"><label htmlFor="preset-fit">원본 배치</label><select id="preset-fit" aria-label="프리셋 원본 배치" value={edit.fit} onChange={event => change('fit', event.target.value as 'contain' | 'cover')}><option value="contain">전체 보이기 · 여백 유지</option><option value="cover">화면 채우기 · 일부 잘림</option></select></div></div>
          <StyleModeControls preset={edit} prefix="preset-mode" change={change} /><div className="field"><label htmlFor="preset-description">프리셋 설명</label><input id="preset-description" value={edit.description} maxLength={200} onChange={event => change('description', event.target.value)} placeholder="이 스타일을 언제 사용할지 적어 주세요" /></div></fieldset>
        </section>
        <details className="reference-shelf"><summary>보관한 참고 소재</summary><div className="section-heading"><h2 id="reference-shelf-heading">보관한 참고 소재</h2><Link to="/library" className="text-link">보관함 열기<ArrowRight size={15} /></Link></div><p className="inline-hint">공개 썸네일은 참고용입니다. 스타일을 자동 추출하거나 영상 파일로 사용하지 않습니다.</p>{boot?.library.length ? <div className="reference-thumbnails">{boot.library.slice(0, 5).map(item => <a key={item.id} href={safeSourceUrl(item.url) || undefined} target="_blank" rel="noopener noreferrer" aria-label={`${item.title} YouTube에서 보기`}>{safeThumbnail(item.thumbnail_url) ? <img src={safeThumbnail(item.thumbnail_url)} alt="" loading="lazy" referrerPolicy="no-referrer" /> : <span className="thumbnail-empty"><FilmStrip size={24} /></span>}<span>{item.title}</span></a>)}</div> : <div className="reference-shelf-empty"><FilmStrip size={24} /><div><strong>아직 보관한 소재가 없습니다</strong><p>소재 탐색에서 마음에 드는 공개 영상을 모아 보세요.</p></div><Link to="/explore" className="button small">소재 찾기<ArrowRight size={15} /></Link></div>}</details>
        <section className="preset-management" aria-label="프리셋 관리"><h2>프리셋 관리</h2><Button className="link-button" disabled={busy || pendingReadback} onClick={duplicate}><Copy size={16} />복제해서 편집</Button>{custom && <Button className="link-button text-error" disabled={busy} onClick={askDelete}><Trash size={16} />프리셋 삭제</Button>}<p className="inline-hint">{builtin ? '기본 스타일을 수정하면 복사본으로 저장합니다. ' : ''}편집·삭제는 이미 만든 영상에 영향을 주지 않습니다.</p></section>
      </div>
    </div>
    <aside className="preset-preview-column" aria-label="프리셋 미리보기와 저장"><div className="preset-preview-body"><header className="preview-heading"><h2>스타일 미리보기</h2><span className={`edit-state ${dirty || pendingReadback ? 'unsaved' : ''}`}>{busy ? '확인 중' : pendingReadback ? '저장 확인 필요' : dirty ? '저장 전' : builtin ? '기본 스타일' : '저장됨'}</span><Button className="preview-toggle small" aria-expanded={!collapsed} aria-controls="preset-preview-content" onClick={() => { player.current?.pause(); setCollapsed(value => !value); }}>{collapsed ? '미리보기 펼치기' : '미리보기 접기'}</Button></header>
      <div id="preset-preview-content" className="preset-preview-content">
      <div className="preview-tabs" role="group" aria-label="미리보기 모드"><button type="button" aria-pressed={!source} className={!source ? 'selected' : ''} onClick={() => setSource(false)}>편집 미리보기</button><button type="button" aria-pressed={source} disabled={!media} className={source ? 'selected' : ''} onClick={() => setSource(true)}>내 영상 원본</button></div>
      <div className={`preset-preview-frame ${source ? 'source-preview' : ''}`} data-font={edit.font ?? 'gothic'} data-caption-style={edit.caption_style ?? 'box'} data-title-style={edit.title_style ?? 'banner'} style={{ background: edit.background, '--preview-background': edit.background, '--preview-caption-color': edit.caption_color, '--preview-title-color': edit.title_color, '--preview-caption-size': `${edit.font_size / 7.2}cqw` } as CSSProperties}>
        {media ? <video key={media} ref={player} src={media} controls playsInline preload="metadata" muted={draft.mute_original} aria-label="프리셋 원본 영상 재생" style={{ objectFit: source ? 'contain' : edit.fit }} onError={() => setMediaError('원본 영상을 재생하지 못했습니다. 영상 제작에서 파일을 다시 확인해 주세요.')} /> : <div className="preset-no-media"><FilmStrip size={32} weight="light" /><strong>내 영상 자리</strong></div>}
        {!source && <>{edit.title_style !== 'hidden' && <div className="preview-title">{title}</div>}{(edit.title_style ?? 'banner') === 'banner' && <div className="preview-accent" style={{ background: edit.accent }} />}<div className="preview-caption" style={{ top: `${edit.caption_y * 100}%` }}><MarkedText text={caption} color={edit.highlight_color} /></div></>}
      </div><div className="preview-format"><span>9:16 세로 영상</span><span>720 × 1280</span></div><p className="preview-disclaimer">{edit.title_style === 'hidden' && <>제목은 영상에 표시하지 않습니다.<br /></>}{media ? '불러온 내 영상 위에 스타일을 겹쳐 보여줍니다.' : '예시 문구를 사용한 스타일 견본입니다. 영상은 아직 없습니다.'}<br />배치·강조선·줄바꿈은 근사 미리보기이며 실제 출력과 다를 수 있습니다.</p><ErrorNotice>{mediaError}</ErrorNotice></div></div>
      <div className="preset-save-actions">{toast && <div className="toast preset-action-status" role="status"><CheckCircle size={21} /><span>{toast}</span><Button className="icon-button ghost small" aria-label="알림 닫기" onClick={() => setToast('')}><X size={18} /></Button></div>}<div className="preset-action-error"><ErrorNotice>{error}</ErrorNotice></div><Button className="primary make-from-preset" busy={busy} disabled={pendingDeletion} onClick={() => { if (dirty || !edit.id || pendingReadback) void saveAndApply(); else apply(); }}>{busy ? '저장 확인 중…' : dirty || !edit.id || pendingReadback ? '저장하고 적용' : '이 스타일로 영상 만들기'}<ArrowRight size={18} /></Button><Button className="save-only" busy={busy} disabled={pendingDeletion || (!dirty && !builtin && !pendingReadback)} onClick={() => void save()}><FloppyDisk size={18} />{builtin ? '복사본 저장' : '프리셋 저장'}</Button></div>
    </aside>
  </div>;
}
