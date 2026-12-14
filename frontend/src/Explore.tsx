import { useState, type FormEvent } from 'react';
import { ArrowRight, BookmarkSimple, LinkSimple, MagnifyingGlass } from '@phosphor-icons/react';
import { request } from './api';
import { ActionError, Button, EmptyState, Note, PageHeading, Skeleton, SourceCard } from './components';
import { dateText, viewsPerDay } from './model';
import { Link } from './router';
import { useStore } from './store';
import type { ExploreResult, SourceVideo } from './types';

export function Explore() {
  const { run, actions, upsertVideo } = useStore();
  const [mode, setMode] = useState<'search' | 'url'>('search');
  const [query, setQuery] = useState('');
  const [url, setUrl] = useState('');
  const [order, setOrder] = useState('relevance');
  const [result, setResult] = useState<ExploreResult | null>(null);
  const [imported, setImported] = useState<SourceVideo | null>(null);
  // Reading aids over the retrieved candidates only; they never widen the search.
  const [shortOnly, setShortOnly] = useState(false);
  const [byVelocity, setByVelocity] = useState(false);
  const shown = (result?.items || []).filter(video => !shortOnly || (video.duration != null && video.duration <= 180));
  if (byVelocity) shown.sort((a, b) => (viewsPerDay(b) ?? -1) - (viewsPerDay(a) ?? -1));
  const search = async (event: FormEvent) => {
    event.preventDefault(); if (!query.trim()) return; setResult(null);
    const data = await run('explore', () => request<ExploreResult>('/api/explore', { method: 'POST', body: { query: query.trim(), limit: 8, order } }));
    if (data) setResult(data);
  };
  const importUrl = async (event: FormEvent) => {
    event.preventDefault(); if (!url.trim()) return; setImported(null);
    const video = await run('import', () => request<SourceVideo>('/api/library/import', { method: 'POST', body: { url: url.trim() } }), '공개 정보를 가져와 보관함에 저장했습니다.');
    if (video) { upsertVideo(video); setImported(video); }
  };
  return <>
    <PageHeading eyebrow="소재 작업 공간" title="소재 탐색" description="공개 영상의 정보를 살펴보고, 제작에 참고할 소재를 모아 두세요." action={<Link to="/library" className="button"><BookmarkSimple size={19} />내 보관함<ArrowRight size={17} /></Link>} />
    <div className="panel discovery-panel">
      <div className="segmented" aria-label="소재 찾는 방법"><button type="button" aria-pressed={mode === 'search'} className={mode === 'search' ? 'selected' : ''} onClick={() => setMode('search')}><MagnifyingGlass size={18} />키워드 검색</button><button type="button" aria-pressed={mode === 'url'} className={mode === 'url' ? 'selected' : ''} onClick={() => setMode('url')}><LinkSimple size={18} />영상 URL 가져오기</button></div>
      {mode === 'search' ? <form onSubmit={event => void search(event)} className="discovery-form"><div className="field grow"><label htmlFor="explore-query">YouTube 공개 검색</label><div className="input-icon"><MagnifyingGlass size={19} aria-hidden="true" /><input id="explore-query" value={query} onChange={event => setQuery(event.target.value)} required maxLength={180} placeholder="관심 있는 주제나 키워드를 입력하세요" autoComplete="off" /></div></div><div className="field order-field"><label htmlFor="explore-order">후보 정렬</label><select id="explore-order" value={order} onChange={event => setOrder(event.target.value)}><option value="relevance">검색 관련도</option><option value="date">게시일</option><option value="views">조회수</option></select></div><Button type="submit" className="primary" busy={actions.explore?.busy}><MagnifyingGlass size={19} />{actions.explore?.busy ? '검색 중…' : '검색'}</Button></form> : <form onSubmit={event => void importUrl(event)} className="discovery-form"><div className="field grow"><label htmlFor="import-url">YouTube 영상 또는 Shorts URL</label><div className="input-icon"><LinkSimple size={19} aria-hidden="true" /><input id="import-url" value={url} onChange={event => setUrl(event.target.value)} type="url" required maxLength={2048} placeholder="https://www.youtube.com/watch?v=…" autoComplete="off" /></div></div><Button type="submit" className="primary" busy={actions.import?.busy}>{actions.import?.busy ? '정보 가져오는 중…' : '가져와 저장'}</Button></form>}
      <p className="inline-hint">영상 파일은 다운로드하지 않습니다. 제목·채널·조회수 등 공개 정보만 가져옵니다.</p><ActionError name={mode === 'search' ? 'explore' : 'import'} />
    </div>
    <div className="section-heading"><h2>{mode === 'search' ? '검색 결과' : '가져온 소재'}{mode === 'search' && result && <span className="count-badge">{result.items.length}</span>}</h2><span className="muted">{result && mode === 'search' ? dateText(result.collected_at, true) + ' 수집' : 'YouTube 공개 정보'}</span></div>
    {mode === 'search' ? actions.explore?.busy ? <Skeleton rows={4} label="YouTube 공개 정보를 검색하고 있습니다. 최대 1분 정도 걸릴 수 있습니다." /> : result ? <><Note>{result.notice || '수집된 검색 후보 안에서 정렬합니다. 플랫폼 전체의 트렌드·국가별 순위 또는 Shorts 전용 검색이 아닙니다.'}</Note>{!!result.items.length && <div className="explore-filter"><label className="checkbox-label"><input type="checkbox" checked={shortOnly} onChange={event => setShortOnly(event.target.checked)} />3분 이하만 보기</label><label className="checkbox-label"><input type="checkbox" checked={byVelocity} onChange={event => setByVelocity(event.target.checked)} />하루 평균 조회순으로 보기</label><span className="muted">{shown.length} / {result.items.length}개 표시</span></div>}{result.items.length && !shown.length ? <EmptyState icon={<MagnifyingGlass size={28} />} title="조건에 맞는 후보가 없습니다" action={<Button onClick={() => setShortOnly(false)}>길이 조건 해제</Button>}>이번에 가져온 후보 중 3분 이하 영상이 없습니다.</EmptyState> : result.items.length ? <div className="source-grid">{shown.map(video => <SourceCard key={video.id} video={video} />)}</div> : <EmptyState icon={<MagnifyingGlass size={28} />} title="검색 결과가 없습니다">다른 키워드로 범위를 넓혀 다시 검색해 보세요.</EmptyState>}</> : <EmptyState icon={<MagnifyingGlass size={28} />} title="궁금한 주제부터 찾아보세요">키워드로 공개 영상을 검색하거나, 알고 있는 영상 URL을 가져올 수 있습니다.</EmptyState> : actions.import?.busy ? <Skeleton rows={1} label="영상의 공개 정보를 가져오고 있습니다." /> : imported ? <div className="source-grid"><SourceCard video={imported} /></div> : <EmptyState icon={<LinkSimple size={28} />} title="참고할 영상이 있나요?">영상 URL을 넣으면 공개 정보를 보관함에 저장합니다. 로그인·비공개 영상은 지원하지 않습니다.</EmptyState>}
    <div className="workflow-footer"><span>소재 탐색</span><ArrowRight size={16} /><span>보관함</span><ArrowRight size={16} /><span>내 영상으로 제작</span></div>
  </>;
}
