import { useMemo, useState } from 'react';
import { Button, ErrorNotice, Skeleton } from './components';
import { canUseVoice, CATALOG_PAGE_SIZE, filterCatalog, providerName, type CatalogFilters, type TtsStatus } from './voice-catalog';

export function VoiceCatalog({status, loading, error, retry, select}: {status: TtsStatus | null; loading: boolean; error: string; retry: () => void; select: (id: string) => void}) {
  const [filters, setFilters] = useState<CatalogFilters>({query: '', provider: '', family: '', language: ''});
  const [page, setPage] = useState(0);
  const voices = status?.voices ?? [];
  const result = useMemo(() => filterCatalog(voices, filters), [voices, filters]);
  const pages = Math.max(1, Math.ceil(result.length / CATALOG_PAGE_SIZE));
  const currentPage = Math.min(page, pages - 1);
  const change = (key: keyof CatalogFilters, value: string) => {setFilters(f => ({...f, [key]: value})); setPage(0);};
  const families = useMemo(() => [...new Set(voices.map(v => v.family))].sort(), [voices]);
  const languages = useMemo(() => [...new Set(voices.map(v => v.language_code))].sort(), [voices]);
  return <section className="voice-catalog" aria-label="Google 음성 카탈로그">
    <h2>전체 음성 카탈로그</h2>
    <p className="inline-hint">목록은 선택 가능한 음성 정보입니다. 모든 음성을 개별 합성 검증한 목록은 아닙니다. 저장된 미리듣기는 위의 3개 예시만 제공합니다.</p>
    <p className="inline-hint">기준 언어는 카탈로그의 언어 분류입니다. Gemini는 다국어 음성이므로 한국어 필터 결과가 한국어 지원 음성 전체를 뜻하지 않습니다.</p>
    {loading && !status && <Skeleton rows={3} label="Google 음성 카탈로그 불러오는 중" />}
    <ErrorNotice>{error}</ErrorNotice>
    {(error || status && !status.available) && <Button busy={loading} onClick={retry}>카탈로그 다시 확인</Button>}
    {status && <>
      <p className="inline-hint">{status.catalog_scope || status.notice}{status.catalog_updated_at && <> · 카탈로그 기준 {status.catalog_updated_at}</>}</p>
      {status.providers?.map(p => <p className="inline-hint" key={p.id}>{p.name} · {p.available ? '연결 가능' : '현재 사용 불가'}{p.notice && ` — ${p.notice}`}</p>)}
      <div className="voice-catalog-filters">
        <div className="field"><label htmlFor="catalog-search">음성 검색</label><input id="catalog-search" type="search" value={filters.query} onChange={e => change('query', e.target.value)} placeholder="이름, ID, 설명 검색" /></div>
        <div className="field"><label htmlFor="catalog-provider">제공자</label><select id="catalog-provider" value={filters.provider} onChange={e => change('provider', e.target.value)}><option value="">전체 제공자</option><option value="gemini">Gemini</option><option value="google_cloud">Google Cloud TTS</option></select></div>
        <div className="field"><label htmlFor="catalog-family">음성 계열</label><select id="catalog-family" value={filters.family} onChange={e => change('family', e.target.value)}><option value="">전체 계열</option>{families.map(f => <option key={f}>{f}</option>)}</select></div>
        <div className="field"><label htmlFor="catalog-language">기준 언어</label><select id="catalog-language" value={filters.language} onChange={e => change('language', e.target.value)}><option value="">전체 기준 언어</option>{languages.map(l => <option key={l}>{l}</option>)}</select></div>
      </div>
      <p role="status" className="catalog-count">전체 {voices.length.toLocaleString('ko-KR')}개 · 검색 결과 {result.length.toLocaleString('ko-KR')}개 · {currentPage + 1} / {pages}페이지</p>
      {!result.length && <p>조건에 맞는 음성이 없습니다. 검색어나 필터를 바꿔 주세요.</p>}
      <ul className="voice-catalog-list">{result.slice(currentPage * CATALOG_PAGE_SIZE, (currentPage + 1) * CATALOG_PAGE_SIZE).map(v => <li key={v.id} data-catalog-voice-id={v.id}>
        <div><h3>{v.name}</h3><p className="voice-catalog-id">{v.id}</p><p>{providerName(v.provider)} · {v.family} · {v.language_code}{v.gender && ` · ${v.gender}`}</p><p>모델 · {v.model}</p>{v.description && <p>{v.description}</p>}<p>{canUseVoice(status, v.id) ? '선택 가능' : '현재 사용 불가'} · {['Despina', 'Algieba', 'Kore'].includes(v.id) ? '위에 저장된 예시 있음' : '저장된 예시 없음'}</p></div>
        <Button disabled={!canUseVoice(status, v.id)} aria-label={`${v.id} 이 음성 사용`} onClick={() => select(v.id)}>이 음성 사용</Button>
      </li>)}</ul>
      <nav className="voice-catalog-pages" aria-label="음성 카탈로그 페이지"><Button disabled={currentPage === 0} onClick={() => setPage(currentPage - 1)}>이전 페이지</Button><span>{currentPage + 1} / {pages}</span><Button disabled={currentPage + 1 >= pages} onClick={() => setPage(currentPage + 1)}>다음 페이지</Button></nav>
    </>}
  </section>;
}
