import { useRef, useState } from 'react';
import { ArrowSquareOut, Copy } from '@phosphor-icons/react';
import { Button } from './components';
import { usePresetEditor } from './preset-editor';
import { GUIDE_PRESET, GUIDE_SOURCE, OBSERVED_SECTIONS, ORIGINAL_ASSET_PROMPT, ORIGINAL_PLAN, ORIGINAL_SCENES } from './guide-content';
import './guides.css';

function CopyWorksheet({ kind, initial, label }: { kind: string; initial: string; label: string }) {
  const [value, setValue] = useState(initial);
  const [notice, setNotice] = useState('');
  const field = useRef<HTMLTextAreaElement>(null);
  const copy = async () => {
    const snapshot = value;
    try {
      if (!navigator.clipboard?.writeText) throw new Error('Clipboard unavailable');
      await navigator.clipboard.writeText(snapshot);
      setNotice(`${kind}을 복사했습니다.`);
    } catch {
      field.current?.focus(); field.current?.select();
      setNotice('자동 복사가 허용되지 않았습니다. 선택된 내용을 Ctrl/Cmd+C 또는 길게 눌러 복사해 주세요.');
    }
  };
  return <div className="guide-worksheet"><label htmlFor={`guide-${label}`}>{label}</label><textarea id={`guide-${label}`} ref={field} value={value} onChange={event => { setValue(event.target.value); setNotice(''); }} spellCheck={false} /><Button onClick={() => void copy()}><Copy size={18} />{kind} 복사</Button><p role="status" className="guide-copy-status">{notice}</p></div>;
}

export function Guides() {
  const editor = usePresetEditor();
  return <article className="production-guide">
    <header className="guide-heading"><h1 tabIndex={-1}>제작 가이드</h1><p>컷아웃 설명형 쇼츠 · 자료를 장면으로 만들고, 내레이션에 맞춰 편집하기</p></header>
    <section className="guide-source" aria-labelledby="guide-source-heading"><div><span className="guide-tag">분석한 원본 1편</span><h2 id="guide-source-heading">{GUIDE_SOURCE.title}</h2><p>{GUIDE_SOURCE.channel} · {GUIDE_SOURCE.duration} · 게시 {GUIDE_SOURCE.published}</p></div><a href={GUIDE_SOURCE.url} target="_blank" rel="noopener noreferrer" className="button">원본 영상 보기 <ArrowSquareOut size={18} /><span className="sr-only"> · 새 탭</span></a><p className="guide-source-note">원본은 YouTube에서 직접 확인합니다. 이 페이지는 영상을 불러오거나 복제하지 않으며, 선택한 영상 프레임과 자동자막으로 편집 구조를 분석했습니다. 음성을 직접 듣지 않았으며 제작자의 프로그램·AI 모델·음성·글꼴은 확인하지 않았습니다.</p></section>

    <section aria-labelledby="guide-observed-heading"><h2 id="guide-observed-heading">1. 직접 관찰한 구성</h2><p>검은 세로 바탕과 상단 제목은 고정하고, 가운데 그림·사진형 자료·화면 자료를 교체합니다. 컷아웃의 등장·이동·확대와 포즈 교체를 섞은 편집으로, 단순한 정지 슬라이드쇼는 아닙니다.</p>
      <div className="guide-breakdown"><figure className="guide-layout"><div className="guide-layout-frame" role="img" aria-label="검은 9대16 바탕, 흰색과 노란색 두 줄 제목, 중앙 가로 장면, 검은 상자 위 노란 자막을 보여 주는 직접 만든 예시 도식"><div className="guide-diagram-title">책을 넣은 뒤<strong>반납함 뒤의 작은 작업실</strong></div><div className="guide-diagram-scene"><span className="guide-diagram-book" aria-hidden="true" /><span className="guide-diagram-bin" aria-hidden="true" /><span className="guide-diagram-label">중앙 장면 · 4:3 안팎</span><span className="guide-diagram-caption">반납함 뒤에서는?</span></div></div><figcaption>직접 만든 예시 도식 · 원본 프레임 아님<br />위치는 설명용 근사치이며 앱 출력 미리보기가 아닙니다.</figcaption></figure>
      <div><ul className="guide-observations"><li><strong>고정 레이어</strong><span>검은 9:16 바탕, 흰 첫 줄 + 노란 둘째 줄 제목, 넓은 하단 여백.</span></li><li><strong>바뀌는 레이어</strong><span>평면 인물·소품, 사진형 자료, 화면 자료. 전체 레이어 이동·확대와 포즈 교체가 관찰됩니다. 사진형 자료의 원래 파일이 사진인지 동영상인지는 확정하지 않았습니다.</span></li><li><strong>자막 레이어</strong><span>주로 노란 글자 + 검은 상자이며 일부 연결 문구는 흰색입니다. 중앙 장면 아래쪽에서 짧게 드러나는 효과도 보입니다. 단어별 색상 하이라이트로 확인한 것은 아닙니다.</span></li></ul><h3>시점별 확인 지점</h3><p className="guide-small">전체 0.5초 간격 프레임과 선택한 0.1초 간격 구간을 살핀 관찰입니다. 표시 구간은 확인 범위이며 모든 컷의 정확한 경계가 아닙니다.</p><ol className="guide-timestamps">{OBSERVED_SECTIONS.map(item => <li key={item.time}><span className="guide-time">{item.time}</span><span>{item.text}</span></li>)}</ol></div></div>
    </section>

    <section aria-labelledby="guide-workflow-heading"><h2 id="guide-workflow-heading">2. 만드는 순서</h2><p className="guide-small">아래는 이 구성을 새 주제로 만드는 권장 작업법입니다. 원본 제작자의 실제 작업 순서나 사용 도구를 뜻하지 않습니다.</p><ol className="guide-workflow">
      <li><h3>대본부터 · 한 문장에 한 장면</h3><p>질문 → 원리 → 사례 → 예외 → 정리 순서로 약 30초 대본을 씁니다. 사실 주장에는 별도 출처를 확인하고, 화면용 자막은 내레이션보다 짧게 요약합니다. 말로 읽어 길이를 확인한 뒤 문장을 줄입니다.</p><p className="guide-deliverable">남길 것: 내레이션 / 짧은 자막 / 보여 줄 대상 3열 장면표</p></li>
      <li><h3>자산 준비 · 캐릭터와 자료를 따로</h3><p>직접 만든 인물의 정면·옆모습·가리키는 포즈를 준비합니다. 인물 PNG, 소품 PNG, 배경, 자체 제작 화면 자료를 분리하고 캐릭터의 옷·비율을 맞춥니다. 사진은 직접 촬영했거나 사용 허락이 확인된 자료로 준비합니다.</p><p className="guide-deliverable">남길 것: 장면별 파일명과 제작자·사용 범위 기록. 원본 캐릭터·캡처·대사는 가져오지 않기</p></li>
      <li><h3>내레이션 확정 · 목소리보다 문장 호흡</h3><p>직접 녹음하거나, 현재 연결된 Google 음성을 직접 선택해 짧게 시험합니다. 원본 화자나 음성 모델은 확인되지 않았으므로 복제를 목표로 하지 않습니다. 합성은 별도 전송 동의와 명시적 실행이 필요하며 사용량이 발생할 수 있습니다.</p><p className="guide-deliverable">남길 것: 확정 음성 파일과 문장별 시작·끝 시점. 가이드 열기·복사·프리셋 선택은 합성을 실행하지 않음</p></li>
      <li><h3>장면 조립 · 먼저 중앙 영상 한 개</h3><p>별도 영상 편집기에서 4:3 안팎 프로젝트를 만들고, 배경 → 인물 → 소품 순서로 배치합니다. 확정 내레이션에 맞춰 장면을 자르고, 아래에서 등장 → 작은 확대 → 포즈 교체부터 시작합니다. 제안값은 등장 0.15–0.3초, 확대 100→110%, 주요 장면 2–4초입니다. 원본 설정값이 아니며 실제 낭독과 가독성에 맞춰 조정합니다. 자동 컷아웃·표정 생성 기능으로 오해하지 마세요.</p><p className="guide-deliverable">남길 것: 중앙 장면을 합친 영상 1개. 작업실에서 제목·자막을 추가한다면 이 파일에는 같은 글자를 미리 넣지 않기</p></li>
      <li><h3>제목·자막 배치 · 읽히는지 확인</h3><p>아래 시작 구성으로 프리셋 편집기를 열고, 직접 확인한 뒤 저장·적용합니다. 영상 제작에서 내 장면 영상을 올리고 제목과 대본을 직접 입력합니다. 자막은 짧은 줄 단위로 나눕니다. 원본처럼 제목 줄마다 색을 다르게 하려면 별도 편집기에서 완성해야 합니다.</p><p className="guide-deliverable">남길 것: 정적 레이아웃 + 장면 영상. 정밀한 컷별 자막·동작 타이밍은 별도 편집 단계</p></li>
      <li><h3>검토·내보내기 · 끝까지 재생</h3><p>휴대폰 크기에서 제목·자막 잘림, 인물 가림, 소리 크기와 끝부분을 확인합니다. 작업실의 기본 세로 출력은 720 × 1280입니다. MP4를 끝까지 확인하고 SRT·편집용 내보내기가 필요하면 제작 결과에서 받습니다. 수동 대본 자막과 Google 내레이션 자막 모두 글자 수 비중에 따라 프레임을 배분한 추정 시점입니다. 음성 인식(ASR)이나 단어별 자동 정렬이 아닙니다. 최종 단어·컷 싱크는 CapCut 편집용 내보내기를 열어 실제 음성을 들으며 맞추세요.</p><p className="guide-deliverable">남길 것: 검수한 MP4, 자막 파일, 사용 자산 기록. 게시 전에는 별도로 권리·사실 확인</p></li>
    </ol></section>

    <section aria-labelledby="guide-original-heading"><h2 id="guide-original-heading">3. 새 주제로 시작하는 장면 계획</h2><p><strong>도서관 반납 자동화 · 독창적인 가상 설계 예시</strong><br />원본 대본을 바꿔 쓴 것이 아닙니다. 실제 도서관의 장비나 성능을 주장하지 않습니다. 시간은 약 32초를 목표로 한 제안값이며, 녹음 뒤 조정하세요.</p><ol className="guide-scenes">{ORIGINAL_SCENES.map(s => <li key={s.time}><span className="guide-time">{s.time}</span><div><h3>{s.scene}</h3><p>{s.narration}</p><p className="guide-small">화면 자막: {s.caption}</p></div></li>)}</ol><div className="guide-worksheets"><CopyWorksheet kind="장면 계획" initial={ORIGINAL_PLAN} label="수정할 장면 계획" /><CopyWorksheet kind="이미지 프롬프트" initial={ORIGINAL_ASSET_PROMPT} label="수정할 이미지 프롬프트" /></div><p className="guide-small">이 입력란은 가이드용 메모입니다. 복사는 클립보드에만 기록하며 외부 AI에 보내거나 내 제목·대본을 덮어쓰지 않습니다. 이 탭에서 다른 화면을 다녀와도 유지되지만 새로고침하면 초기 예시로 돌아갑니다. 필요한 내용은 복사해 보관하세요.</p></section>

    <section className="guide-start" aria-labelledby="guide-limits-heading"><h2 id="guide-limits-heading">4. 현재 작업실에서 가능한 범위</h2><p><strong>이 버튼은 정적인 배치의 근사 시작점만 만듭니다.</strong> 원본 영상 전체를 재현하거나 컷아웃·모션·타임라인을 자동 생성하지 않습니다.</p><dl className="guide-defaults"><div><dt>바탕 / 제목</dt><dd>검정 / 흰색 · 글자만 표시</dd></div><div><dt>자막</dt><dd>노랑 · 검은 상자 · 크기 56</dd></div><div><dt>위치 / 원본 배치</dt><dd>상단에서 67% / 전체 보이기</dd></div></dl><p className="guide-small">권장 시작값: 720 × 1280 기준 자막 크기 56입니다. 긴 문장은 짧게 나누거나 크기를 줄여 조정하세요. 원본의 정확한 설정값을 측정한 것은 아닙니다. 줄별 흰색·노란색 제목, 고정된 제목 영역의 정밀 이동, 중앙 장면의 정확한 영역 지정, 인물 분리·포즈·표정 변화, 컷별 배치·단어 애니메이션은 이 프리셋으로 만들 수 없습니다.</p><Button className="primary" disabled={editor.busy} onClick={() => editor.createFromTemplate(GUIDE_PRESET)}>이 구성으로 프리셋 만들기</Button><p className="guide-small">저장 전 편집본으로 엽니다. 자동 저장·적용하지 않으며 기존 영상·제목·대본·선택 음성·대화는 유지됩니다. 편집 중인 프리셋이 있으면 교체 전에 확인합니다.</p></section>
  </article>;
}
