import { Component, useEffect, useRef, useState, type ErrorInfo, type ReactNode } from 'react';
import { ArrowRight, BookOpen, BookmarkSimple, CheckCircle, FilmStrip, FolderOpen, List, MagnifyingGlass, Palette, Plus, SlidersHorizontal, SpeakerHigh, X } from '@phosphor-icons/react';
import { Button, EmptyState, ErrorNotice, LocalOnly, Skeleton } from './components';
import { BrandLogo } from './BrandLogo';
import { Explore } from './Explore';
import { Library } from './Library';
import { Studio } from './Studio';
import { Voices } from './Voices';
import { Guides } from './Guides';
import { Projects } from './Jobs';
import { Settings } from './Settings';
import { Presets } from './Presets';
import { isCustomPreset, PresetEditorProvider, usePresetEditor } from './preset-editor';
import { isPending, jobLabel, safeMediaUrl } from './model';
import { Link, Router, useRouter } from './router';
import { StoreProvider, useStore } from './store';
import type { Route } from './types';
import { ChatProvider, ChatSidebar } from './chat';

const nav = [
  { path: '/presets' as Route, label: '프리셋 작업실', icon: Palette },
  { path: '/explore' as Route, label: '소재 탐색', icon: MagnifyingGlass },
  { path: '/library' as Route, label: '보관함', icon: BookmarkSimple },
  { path: '/studio' as Route, label: '영상 제작', icon: FilmStrip },
  { path: '/voices' as Route, label: 'Google 음성', icon: SpeakerHigh },
  { path: '/guides' as Route, label: '제작 가이드', icon: BookOpen },
  { path: '/projects' as Route, label: '제작 기록', icon: FolderOpen },
  { path: '/settings' as Route, label: '설정', icon: SlidersHorizontal },
];
function Workspace() {
  const { route, go } = useRouter();
  const { boot, bootLoading, bootError, initialize, pollError, toast, setToast, jobs, activeJob, setActiveJob } = useStore();
  const editor = usePresetEditor();
  const [menu, setMenu] = useState(false);
  const [shortViewport, setShortViewport] = useState(false);
  const [search, setSearch] = useState('');
  const menuButton = useRef<HTMLButtonElement>(null);
  const sidebar = useRef<HTMLElement>(null);
  const main = useRef<HTMLElement>(null);
  const shell = useRef<HTMLDivElement>(null);
  // A keyboard changes the visual viewport without necessarily resizing layout.
  // Keep preview/editor/actions as non-overlapping grid rows in that viewport.
  useEffect(() => {
    const viewport = window.visualViewport;
    let frame = 0;
    const resize = () => {
      const height = viewport?.height ?? window.innerHeight;
      shell.current?.style.setProperty('--app-viewport-height', `${height}px`);
      setShortViewport(height < 520);
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const focused = document.activeElement;
        if (focused instanceof HTMLElement && focused.closest('.preset-editor-column')) focused.scrollIntoView?.({ block: 'nearest' });
      });
    };
    resize(); viewport?.addEventListener('resize', resize); window.addEventListener('resize', resize);
    return () => { cancelAnimationFrame(frame); viewport?.removeEventListener('resize', resize); window.removeEventListener('resize', resize); };
  }, []);
  const previousRoute = useRef(route);
  const query = search.trim().toLocaleLowerCase();
  const presets = (boot?.presets || []).filter(item => `${item.name} ${item.description}`.toLocaleLowerCase().includes(query));
  const projects = jobs.filter(item => item.title.toLocaleLowerCase().includes(query));
  // A render can take minutes: show progress in the tab title, and keep a
  // "finished" mark while the tab is in the background until the user returns.
  const [finished, setFinished] = useState('');
  const pendingBefore = useRef(new Set<string>());
  const running = jobs.filter(isPending);
  const runningKey = running.map(job => `${job.id}:${Math.round(job.progress || 0)}`).join(',');
  useEffect(() => {
    for (const job of jobs) if (!isPending(job) && pendingBefore.current.has(job.id) && document.hidden) setFinished(job.status === 'completed' ? '영상 완성' : '제작 실패');
    pendingBefore.current = new Set(jobs.filter(isPending).map(job => job.id));
  }, [jobs]);
  useEffect(() => {
    const visible = () => { if (!document.hidden) setFinished(''); };
    document.addEventListener('visibilitychange', visible); return () => document.removeEventListener('visibilitychange', visible);
  }, []);
  useEffect(() => {
    const page = `클립작업실 · ${nav.find(item => item.path === route)?.label || '페이지 없음'}`;
    document.title = running.length ? `만드는 중 ${Math.round(Math.max(...running.map(job => job.progress || 0)))}% · ${page}` : finished ? `${finished} · ${page}` : page;
  }, [route, runningKey, finished]);
  useEffect(() => {
    setMenu(false);
    if (previousRoute.current !== route) {
      previousRoute.current = route;
      const frame = requestAnimationFrame(() => main.current?.querySelector<HTMLElement>('section:not([hidden]) h1')?.focus());
      return () => cancelAnimationFrame(frame);
    }
  }, [route]);
  const closeMenu = () => { setMenu(false); requestAnimationFrame(() => menuButton.current?.focus()); };
  useEffect(() => {
    if (!menu) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const navElement = sidebar.current;
    navElement?.querySelector<HTMLElement>('a')?.focus();
    const key = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { setMenu(false); requestAnimationFrame(() => menuButton.current?.focus()); }
      if (event.key === 'Tab') {
        const items = navElement?.querySelectorAll<HTMLElement>('a[href],button:not(:disabled),input:not(:disabled)');
        if (!items?.length) return;
        const first = items[0], last = items[items.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
      }
    };
    document.addEventListener('keydown', key);
    return () => { document.body.style.overflow = previousOverflow; document.removeEventListener('keydown', key); };
  }, [menu]);
  useEffect(() => {
    const media = window.matchMedia('(min-width: 901px)');
    const resize = () => { if (media.matches) setMenu(false); };
    media.addEventListener('change', resize); return () => media.removeEventListener('change', resize);
  }, []);
  return <div ref={shell} className={`app-shell ${route === '/presets' || route === '/studio' ? 'preset-shell chat-shell' : ''} ${shortViewport ? 'short-viewport' : ''}`}><a className="skip-link" href="#main-content">본문으로 건너뛰기</a>
    <header className="mobile-header" inert={menu || undefined}><button ref={menuButton} type="button" className="button icon-button ghost" aria-label="메뉴 열기" aria-expanded={menu} aria-controls="app-sidebar" onClick={() => setMenu(true)}><List size={24} /></button><Link to="/presets" className="mobile-brand"><BrandLogo />클립작업실</Link><LocalOnly platform={boot?.platform} mode={boot?.deployment_mode} /></header>
    {menu && <div className="drawer-scrim" aria-hidden="true" onClick={closeMenu} />}
    <aside id="app-sidebar" className={`sidebar ${menu ? 'open' : ''}`} ref={sidebar} aria-label="주 메뉴"><div className="sidebar-brand-row"><Link to="/presets" className="brand" aria-label="클립작업실 홈 · 프리셋"><span className="brand-symbol"><BrandLogo /></span><span>클립작업실<small>영상 편집 · 자막 · 내보내기</small></span></Link><Button className="icon-button ghost drawer-close" aria-label="메뉴 닫기" onClick={closeMenu}><X size={22} /></Button></div>
      <div className="sidebar-search field"><label htmlFor="workspace-search" className="sr-only">프리셋과 제작 기록 검색</label><div className="input-icon"><MagnifyingGlass size={17} /><input id="workspace-search" type="search" value={search} onChange={event => setSearch(event.target.value)} placeholder="작업실 검색" /></div></div>
      <nav aria-label="작업 공간"><div className="nav-group">모든 작업 공간</div>{nav.map(item => <Link key={item.path} to={item.path} onClick={() => setMenu(false)} className={`nav-link ${route === item.path ? 'active' : ''}`} aria-current={route === item.path ? 'page' : undefined}><item.icon size={18} weight={route === item.path ? 'fill' : 'regular'} /><span>{item.label}</span></Link>)}</nav>
      <div onClick={event => { if ((event.target as HTMLElement).closest('button')) setMenu(false); }}><ChatSidebar /></div>
      <section className="sidebar-section" aria-label="저장된 프리셋"><div className="sidebar-section-heading"><h2>프리셋 만들기</h2><Button className="icon-button small add-button" aria-label="프리셋 추가" disabled={!boot?.presets.length || editor.busy} onClick={() => { setMenu(false); editor.create(); }}><Plus size={18} weight="bold" /></Button></div><Button className="shorts-chooser-trigger" disabled={!boot?.presets.length || editor.busy} onClick={() => { setMenu(false); editor.openStarters(); }}>쇼츠 스타일 고르기</Button><div className="sidebar-items">{presets.map(item => <button type="button" key={item.id} className={`sidebar-item ${route === '/presets' && editor.edit?.id === item.id ? 'selected' : ''}`} aria-label={`${item.name} 프리셋 열기`} aria-pressed={route === '/presets' && editor.edit?.id === item.id} disabled={editor.busy} onClick={() => { setMenu(false); editor.select(item); }}><span className="sidebar-swatch" style={{ background: item.background, borderColor: item.accent }} /><span><strong>{item.name}</strong><small>{isCustomPreset(item.id) ? '직접 저장한 스타일' : '기본 수동 스타일'}</small></span></button>)}{boot && !presets.length && <p className="sidebar-empty">검색한 프리셋이 없습니다.</p>}</div></section>
      <section className="sidebar-section" aria-label="작업실 제작 기록"><div className="sidebar-section-heading"><h2>영상 만들기</h2><Button className="icon-button small add-button" aria-label="영상 제작 열기" onClick={() => { setMenu(false); go('/studio'); }}><Plus size={18} weight="bold" /></Button></div><div className="sidebar-items project-items">{projects.map(job => <button type="button" key={job.id} className={`sidebar-item ${route === '/projects' && activeJob === job.id ? 'selected' : ''}`} aria-label={`${job.title || '제목 없는 영상'} 제작 기록 열기`} onClick={() => { setActiveJob(job.id); setMenu(false); go('/projects'); }}>{safeMediaUrl(job.downloads?.poster) ? <img className="project-thumb" src={safeMediaUrl(job.downloads?.poster)} alt="" loading="lazy" /> : <FilmStrip size={17} />}<span><strong>{job.title || '제목 없는 영상'}</strong><small>{jobLabel(job)}</small></span></button>)}{!projects.length && <p className="sidebar-empty">{query ? '검색한 제작 기록이 없습니다.' : '내 영상으로 첫 작업을 시작하세요.'}</p>}</div></section>
      <div className="sidebar-bottom"><LocalOnly platform={boot?.platform} mode={boot?.deployment_mode} /><p>{boot?.deployment_mode === 'web' ? '이 브라우저의 작업실에 저장됩니다.' : '내 파일로 만드는 영상 작업실'}</p><span className="version">{boot ? `v${boot.version}` : '연결 중'}</span></div>
    </aside>
    <main id="main-content" className="main-content" ref={main} tabIndex={-1} inert={menu || undefined}>
      {bootError && <ErrorNotice onRetry={() => void initialize(true)}>{bootError}</ErrorNotice>}
      {!boot && bootLoading ? <div className="boot-loading"><h1>작업실을 준비하고 있습니다</h1><Skeleton rows={4} label="작업실 연결 중" /></div> : !boot ? <EmptyState title="작업실에 연결하지 못했습니다" action={<Button className="primary" onClick={() => void initialize(true)}>연결 다시 시도</Button>}>인터넷 연결을 확인한 뒤 다시 시도해 주세요.</EmptyState> : <>
        {pollError && <ErrorNotice>진행 상황을 갱신하지 못했습니다. 자동으로 다시 연결합니다. {pollError}</ErrorNotice>}
        <section hidden={route !== '/presets'}>{route === '/presets' && <Presets active />}</section>
        <section hidden={route !== '/explore'}><Explore /></section>
        <section hidden={route !== '/library'}><Library active={route === '/library'} /></section>
        <section hidden={route !== '/studio'}><Studio active={route === '/studio'} /></section>
        <section hidden={route !== '/projects'}><Projects active={route === '/projects'} /></section>
        <section hidden={route !== '/settings'}><Settings active={route === '/settings'} /></section>
        <section hidden={route !== '/voices'}>{route === '/voices' && <Voices />}</section>
        <section hidden={route !== '/guides'}><Guides /></section>
        {!route && <EmptyState title="찾을 수 없는 화면입니다" action={<Link to="/presets" className="button primary">프리셋 작업실로 이동<ArrowRight size={18} /></Link>}>주소를 확인하거나 작업실 홈으로 돌아가 주세요.</EmptyState>}
      </>}
    </main>
    {toast && route !== '/presets' && route !== '/studio' && <div className="toast" role="status" inert={menu || undefined}><CheckCircle size={21} /><span>{toast}</span><Button className="icon-button ghost small" aria-label="알림 닫기" onClick={() => setToast('')}><X size={18} /></Button></div>}
  </div>;
}
class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(_error: Error, _info: ErrorInfo) { /* No telemetry. */ }
  render() {
    if (this.state.failed) return <main className="fatal-error"><h1>화면을 표시하지 못했습니다</h1><p>페이지를 새로고침해 주세요. 서버에 저장한 소재와 제작 기록은 유지됩니다.</p><Button className="primary" onClick={() => window.location.reload()}>새로고침</Button></main>;
    return this.props.children;
  }
}
export default function App() { return <ErrorBoundary><Router><StoreProvider><PresetEditorProvider><ChatProvider><Workspace /></ChatProvider></PresetEditorProvider></StoreProvider></Router></ErrorBoundary>; }
