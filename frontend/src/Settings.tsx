import { useEffect, useState } from 'react';
import { ArrowClockwise, CheckCircle, FloppyDisk, FolderOpen, Info, PlugsConnected, WarningCircle } from '@phosphor-icons/react';
import { request } from './api';
import { ActionError, Button, ErrorNotice, PageHeading } from './components';
import { dateText } from './model';
import { useStore } from './store';
import { StorageMeter } from './workspace-tools';
import type { Bootstrap } from './types';

export function Settings({ active = false }: { active?: boolean }) {
  const { boot, setBoot, run, actions, beginBootstrapRead, applyBootstrap } = useStore();
  const [directory, setDirectory] = useState(boot?.capcut_dir || '');
  const [dirty, setDirty] = useState(false);
  const [validation, setValidation] = useState('');
  const [checked, setChecked] = useState('');
  useEffect(() => { if (!dirty) setDirectory(boot?.capcut_dir || ''); }, [boot?.capcut_dir, dirty]);
  const windows = /^win/i.test(boot?.platform || '');
  const web = boot?.deployment_mode === 'web';
  const diagnostics = async () => {
    const read = beginBootstrapRead();
    const data = await run('diagnostics', () => request<Bootstrap>('/api/bootstrap'), '연결 상태를 다시 확인했습니다.');
    if (data && applyBootstrap(data, read)) setChecked(new Date().toISOString());
  };
  const save = async () => {
    if (!windows) return;
    if (!directory.trim()) { setValidation('CapCut 작업 폴더 경로를 입력해 주세요.'); return; }
    setValidation('');
    const data = await run('capcut-settings', () => request<{ capcut_dir: string | null; capcut_detected: boolean }>('/api/settings/capcut', { method: 'POST', body: { directory: directory.trim() } }), 'CapCut 작업 폴더를 저장했습니다.');
    if (data) { setBoot(current => current ? { ...current, ...data } : current); setDirectory(data.capcut_dir || ''); setDirty(false); }
  };
  return <><PageHeading title="설정" description={web ? '웹 연결과 파일 보관·내보내기 범위를 확인하세요.' : windows ? '로컬 연결과 CapCut 작업 폴더를 확인하세요.' : '로컬 연결과 내보내기 범위를 확인하세요.'} />
    <div className="settings-layout"><section className="panel settings-section"><div className="section-heading"><h2><PlugsConnected size={21} />연결 상태</h2><Button className="small" busy={actions.diagnostics?.busy} onClick={() => void diagnostics()}><ArrowClockwise size={17} />{actions.diagnostics?.busy ? '확인 중…' : '다시 확인'}</Button></div>
      <dl className="diagnostics"><Diagnostic label={web ? '웹 서버' : '로컬 서버'} value={actions.diagnostics?.error ? '최근 확인 실패' : '연결됨 · 최근 응답 기준'} ok={!actions.diagnostics?.error} /><Diagnostic label="영상 처리 엔진 (FFmpeg)" value={boot?.ffmpeg_ready ? '사용 가능' : '준비되지 않음'} ok={!!boot?.ffmpeg_ready} /><Diagnostic label="실행 환경" value={boot?.platform || '확인되지 않음'} /><Diagnostic label={windows ? 'Windows 로컬 음성' : '대본 음성 읽기'} value={windows ? boot?.voice_notice || (boot?.voices.length ? `${boot.voices.length}개 사용 가능` : '설치된 음성 없음') : `${boot?.platform || '현재 환경'}에서는 제공하지 않음`} />{windows && <Diagnostic label="CapCut 작업 폴더" value={boot?.capcut_dir ? boot.capcut_detected ? '설정된 폴더 확인됨' : '설정됨 · 폴더 확인 필요' : '아직 설정하지 않음'} ok={boot?.capcut_detected ? true : undefined} />}</dl>
      {checked && <p className="inline-hint">{dateText(checked, true)} 확인</p>}<ActionError name="diagnostics" />{windows && <p className="inline-hint">폴더 감지는 CapCut 실행이나 초안 호환성 검증을 의미하지 않습니다.</p>}
    </section>
    {windows ? <section className="panel settings-section"><div className="section-heading"><h2><FolderOpen size={21} />CapCut 작업 폴더</h2></div><p>완성한 초안을 넣을 위치를 직접 지정하세요. 제작 결과에서 대상을 확인한 뒤 새 프로젝트로 복사합니다.</p>
      <form onSubmit={event => { event.preventDefault(); void save(); }}><div className="field"><label htmlFor="capcut-directory">CapCut 초안이 저장되는 폴더</label><input id="capcut-directory" value={directory} onChange={event => { setDirectory(event.target.value); setDirty(true); }} placeholder="CapCut 설정에서 확인한 초안 저장 폴더 경로" maxLength={1000} autoComplete="off" spellCheck={false} required aria-describedby="capcut-directory-help" /><p id="capcut-directory-help" className="inline-hint">CapCut에서 실제 사용하는 작업 폴더 경로를 복사해 입력하세요. 앱 설치 폴더가 아닙니다.</p></div><div className="settings-save"><span className="inline-hint">기존 프로젝트를 덮어쓰거나 삭제하지 않습니다.</span><Button type="submit" className="primary" busy={actions['capcut-settings']?.busy}><FloppyDisk size={18} />{actions['capcut-settings']?.busy ? '저장 중…' : '폴더 저장'}</Button></div></form><ErrorNotice>{validation}</ErrorNotice><ActionError name="capcut-settings" />
    </section> : <section className="panel settings-section"><div className="section-heading"><h2><FolderOpen size={21} />CapCut 초안 내보내기</h2></div><p>CapCut ZIP을 Windows 편집 환경으로 옮길 수 있습니다. 실제 CapCut에서 열리는지는 검증되지 않았습니다.</p><p className="inline-hint">{boot?.platform || '현재 환경'}에서는 CapCut 폴더 연결·직접 추가를 제공하지 않습니다.</p></section>}
    {web && <section className="panel settings-section"><div className="section-heading"><h2><Info size={20} />파일 보관</h2></div><p>{boot?.storage_notice || '영상과 결과물은 VPS의 브라우저별 작업실에 저장됩니다.'}</p><p className="inline-hint">쿠키를 삭제하거나 다른 브라우저·기기에서 열면 새 작업실로 시작합니다. 완성 파일은 기기에 내려받아 보관해 주세요. 계정 복구나 기기 간 동기화는 제공하지 않습니다.</p>{active && <StorageMeter />}<p className="inline-hint">쓰지 않는 원본은 영상 제작의 ‘올린 영상에서 고르기’에서, 결과물은 제작 기록에서 직접 삭제할 수 있습니다. 작성 중인 제목·대본·구간은 새로고침해도 이어 쓸 수 있도록 이 브라우저에만 임시로 보관합니다.</p></section>}
    <section className="settings-scope"><div><Info size={20} /><h2>이번 버전의 범위</h2></div><p>공개 YouTube 소재 수집, 내 영상 편집, 입력 대본의 자막화, {windows && '로컬 음성, '}MP4·SRT·CapCut 초안 출력을 제공합니다.</p><p className="muted">자동 AI 대본·참고 영상 스타일 추출·원본 음성 인식·TikTok/Instagram 탐색·수집 전 과거 기록·자동 게시는 포함하지 않습니다.</p><p className="version-line">클립작업실 {boot?.version || ''} · {web ? '웹 작업실 · 브라우저별 작업 분리' : '로컬 작업 도구'} · 계정·API 키 없이 사용</p></section></div>
  </>;
}
function Diagnostic({ label, value, ok }: { label: string; value: string; ok?: boolean }) {
  return <div><dt>{label}</dt><dd>{ok === true ? <CheckCircle size={18} className="status-good" /> : ok === false ? <WarningCircle size={18} className="status-bad" /> : null}{value}</dd></div>;
}
