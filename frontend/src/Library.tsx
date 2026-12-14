import { useCallback, useEffect, useState } from 'react';
import { ArrowClockwise, ArrowRight, BookmarkSimple, MagnifyingGlass } from '@phosphor-icons/react';
import { request } from './api';
import { ActionError, Button, EmptyState, HistoryModal, PageHeading, RemoveSourceModal, Skeleton, SourceCard } from './components';
import { viewsPerDay } from './model';
import { Link } from './router';
import { useStore } from './store';
import type { SourceVideo } from './types';

export function Library({ active }: { active: boolean }) {
  const { boot, setBoot, run, actions } = useStore();
  const [filter, setFilter] = useState('');
  const [sort, setSort] = useState('saved');
  const [history, setHistory] = useState<SourceVideo | null>(null);
  const [remove, setRemove] = useState<SourceVideo | null>(null);
  const refresh = useCallback(async () => {
    const result = await run('library-read', () => request<{ items: SourceVideo[] }>('/api/library'));
    if (result) setBoot(current => current ? ({ ...current, library: result.items }) : current);
  }, [run, setBoot]);
  useEffect(() => { if (active) void refresh(); else { setHistory(null); setRemove(null); } }, [active, refresh]);
  const library = boot?.library || [];
  const filtered = library.filter(video => `${video.title} ${video.channel || ''}`.toLocaleLowerCase().includes(filter.trim().toLocaleLowerCase()));
  if (sort === 'views') filtered.sort((a, b) => (b.view_count ?? -1) - (a.view_count ?? -1));
  else if (sort === 'velocity') filtered.sort((a, b) => (viewsPerDay(b) ?? -1) - (viewsPerDay(a) ?? -1));
  else if (sort === 'published') filtered.sort((a, b) => (b.published_at || '').localeCompare(a.published_at || ''));
  return <><PageHeading eyebrow="소재 작업 공간" title="보관함" description="직접 저장한 소재와 수집 시점의 관측 기록을 확인하세요." action={<Link to="/explore" className="button"><MagnifyingGlass size={19} />소재 찾기<ArrowRight size={17} /></Link>} />
    <div className="list-toolbar"><div className="input-icon library-filter"><MagnifyingGlass size={19} /><label className="sr-only" htmlFor="library-filter">보관함 제목·채널 필터</label><input id="library-filter" value={filter} onChange={event => setFilter(event.target.value)} placeholder="저장한 제목·채널에서 찾기" /></div><div className="library-sort"><label htmlFor="library-sort">정렬</label><select id="library-sort" value={sort} onChange={event => setSort(event.target.value)}><option value="saved">최근 저장순</option><option value="views">조회수 많은 순</option><option value="velocity">하루 평균 조회순</option><option value="published">최근 게시순</option></select></div><span className="muted">저장된 소재 {library.length}개</span><Button busy={actions['library-read']?.busy} onClick={() => void refresh()}><ArrowClockwise size={18} />{actions['library-read']?.busy ? '불러오는 중…' : '목록 새로고침'}</Button></div>
    <ActionError name="library-read" />
    {actions['library-read']?.busy && !library.length ? <Skeleton rows={3} /> : !library.length ? <EmptyState icon={<BookmarkSimple size={28} />} title="아직 저장한 소재가 없습니다" action={<Link to="/explore" className="button primary">소재 탐색하기<ArrowRight size={18} /></Link>}>검색 결과에서 소재를 저장하거나 YouTube 영상 URL을 가져와 보세요.</EmptyState> : !filtered.length ? <EmptyState icon={<MagnifyingGlass size={28} />} title="일치하는 소재가 없습니다" action={<Button onClick={() => setFilter('')}>필터 지우기</Button>}>제목이나 채널 이름을 바꿔 찾아보세요.</EmptyState> : <div className="source-grid">{filtered.map(video => <SourceCard key={video.id} video={video} inLibrary onHistory={setHistory} onRemove={setRemove} />)}</div>}
    {!!library.length && <p className="page-footnote">‘새로 관측’은 공개 정보를 다시 가져와 현재 값을 기록합니다. 제작에 참고해도 원본 영상 파일은 자동으로 가져오지 않습니다.</p>}
    {history && active && <HistoryModal video={history} onClose={() => setHistory(null)} />}{remove && active && <RemoveSourceModal video={remove} onClose={() => setRemove(null)} />}
  </>;
}
