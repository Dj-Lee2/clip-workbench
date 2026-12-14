import type { CSSProperties } from 'react';
import { Button, Modal } from './components';
import { FONT_OPTIONS } from './model';
import type { Preset } from './types';
import './shorts-starters.css';

// Starting points only: never seeded into the saved collection or applied on browse.
export const SHORTS_STARTERS: { key: string; preset: Preset; example: string }[] = [
  {
    "key": "mono-headline",
    "preset": {
      "id": "",
      "name": "흑백 헤드라인",
      "description": "검은 상단 띠와 굵은 흰 제목에 집중",
      "background": "#000000",
      "title_color": "#FFFFFF",
      "caption_color": "#FFFFFF",
      "accent": "#000000",
      "caption_y": 0.78,
      "font_size": 42,
      "fit": "contain",
      "caption_style": "box",
      "title_style": "banner"
    },
    "example": "알아두면 좋은 이야기"
  },
  {
    "key": "white-dialogue",
    "preset": {
      "id": "",
      "name": "화이트 토크",
      "description": "인물 아래 읽기 쉬운 두 줄 흰 자막",
      "background": "#111111",
      "title_color": "#FFFFFF",
      "caption_color": "#FFFFFF",
      "accent": "#111111",
      "caption_y": 0.64,
      "font_size": 44,
      "fit": "cover",
      "caption_style": "outline",
      "title_style": "hidden"
    },
    "example": "오늘의 이야기를 나눠요"
  },
  {
    "key": "yellow-impact",
    "preset": {
      "id": "",
      "name": "옐로 임팩트",
      "description": "짧은 문장을 굵은 노란 자막으로 강조",
      "background": "#101010",
      "title_color": "#FFFFFF",
      "caption_color": "#FFE500",
      "accent": "#FFE500",
      "caption_y": 0.57,
      "font_size": 54,
      "fit": "cover",
      "caption_style": "outline",
      "title_style": "hidden"
    },
    "example": "핵심은 바로 이 한마디"
  },
  {
    "key": "minimal-interview",
    "preset": {
      "id": "",
      "name": "미니멀 인터뷰",
      "description": "화면을 덜 가리는 작은 흰색 한 줄 자막",
      "background": "#161616",
      "title_color": "#FFFFFF",
      "caption_color": "#FFFFFF",
      "accent": "#161616",
      "caption_y": 0.62,
      "font_size": 30,
      "fit": "cover",
      "caption_style": "plain",
      "title_style": "hidden"
    },
    "example": "잠시 생각해 보았습니다"
  },
  {
    "key": "bottom-explainer",
    "preset": {
      "id": "",
      "name": "하단 설명 자막",
      "description": "작업 화면을 비우고 아래 검은 바탕에 흰 설명",
      "background": "#101010",
      "title_color": "#FFFFFF",
      "caption_color": "#FFFFFF",
      "accent": "#101010",
      "caption_y": 0.8,
      "font_size": 38,
      "fit": "cover",
      "caption_style": "box",
      "title_style": "hidden"
    },
    "example": "첫 번째, 이것부터 확인하세요"
  },
  {
    "key": "center-focus",
    "preset": {
      "id": "",
      "name": "센터 포커스",
      "description": "요리·제품 장면에 큰 흰 문구를 배치한 응용형",
      "background": "#171717",
      "title_color": "#FFFFFF",
      "caption_color": "#FFFFFF",
      "accent": "#171717",
      "caption_y": 0.55,
      "font_size": 60,
      "fit": "cover",
      "caption_style": "outline",
      "title_style": "hidden"
    },
    "example": "직접 살펴보면 달라요"
  }
];

export function StyleModeControls({ preset, prefix, change }: { preset: Preset; prefix: string; change: <K extends keyof Preset>(key: K, value: Preset[K]) => void }) {
  return <div className="style-mode-fields">
    <div className="field"><label htmlFor={`${prefix}-caption-style`}>자막 표시 방식</label><select id={`${prefix}-caption-style`} value={preset.caption_style ?? 'box'} onChange={event => change('caption_style', event.target.value as Preset['caption_style'])}><option value="box">배경 상자</option><option value="outline">굵은 외곽선 · 배경 없음</option><option value="plain">얇은 그림자 · 배경 없음</option></select></div>
    <div className="field"><label htmlFor={`${prefix}-title-style`}>제목 표시 방식</label><select id={`${prefix}-title-style`} value={preset.title_style ?? 'banner'} onChange={event => change('title_style', event.target.value as Preset['title_style'])}><option value="banner">상단 배너와 강조선</option><option value="plain">글자만 표시</option><option value="hidden">숨기기 · 제목 내용 유지</option></select></div>
    <div className="field"><label htmlFor={`${prefix}-font`}>글꼴</label><select id={`${prefix}-font`} value={preset.font ?? 'gothic'} onChange={event => change('font', event.target.value as Preset['font'])}>{FONT_OPTIONS.map(option => <option key={option.key} value={option.key}>{option.label} · {option.note}</option>)}</select></div>
    <span className="font-sample" data-font={preset.font ?? 'gothic'} aria-hidden="true">가나다 ABC 123</span>
    <div className="field highlight-field"><span className="field-label">강조 단어 색</span><div className="highlight-control">
      <label className="checkbox-label"><input type="checkbox" checked={!!preset.highlight_color} onChange={event => change('highlight_color', event.target.checked ? '#FFE500' : undefined)} />자막에서 *별표*로 감싼 말만 강조</label>
      {preset.highlight_color && <input type="color" aria-label="강조 단어 색" value={preset.highlight_color} onChange={event => change('highlight_color', event.target.value.toUpperCase())} />}
    </div></div>
    {preset.title_style === 'hidden' && <p className="inline-hint hidden-title-note">제목은 영상에 표시하지 않습니다.</p>}
  </div>;
}

export function ShortsStarterChooser({ onClose, onSelect, onBlank }: { onClose: () => void; onSelect: (preset: Preset) => void; onBlank: () => void }) {
  return <Modal title="쇼츠 스타일 고르기" wide onClose={onClose}>
    <div className="shorts-chooser">
      <p className="starter-intro">쇼츠 사례를 참고한 스타일입니다. 장면에 맞게 자유롭게 조정하세요. 선택만으로 저장하거나 영상에 적용하지 않습니다.</p>
      <div className="shorts-starter-grid">{SHORTS_STARTERS.map(({ key, preset, example }) => <button type="button" className="shorts-starter-card" key={key} aria-label={`${preset.name} 선택`} onClick={() => onSelect(preset)}>
        <span className={`starter-sheet starter-${key}`} data-title-style={preset.title_style} data-caption-style={preset.caption_style} style={{ background: preset.background, '--preview-background': preset.background, '--preview-title-color': preset.title_color, '--preview-caption-color': preset.caption_color, '--preview-caption-size': `${preset.font_size / 7.2}cqw` } as CSSProperties} aria-hidden="true">
          <span className={`starter-scene ${preset.fit}`}><span className="starter-scene-sun" /><span className="starter-scene-hill" /></span>
          {preset.title_style !== 'hidden' && <><span className="preview-title">알아두면 좋은 이야기</span><span className="preview-accent" style={{ background: preset.accent }} /></>}
          <span className="preview-caption" style={{ top: `${preset.caption_y * 100}%` }}>{example}</span>
        </span>
        <span className="starter-card-name">{preset.name}</span><span className="starter-card-description">{preset.description}</span><span className="starter-card-action">이 스타일로 시작 →</span>
      </button>)}</div>
      <p className="starter-disclosure">정적인 자막 스타일 견본입니다. 단어별 애니메이션이나 음성 인식 기능이 아닙니다. 예시 문구는 내 제목·대본을 바꾸지 않습니다.</p>
      <div className="starter-footer"><Button onClick={onClose}>취소</Button><Button onClick={onBlank}>기본 설정으로 직접 만들기</Button></div>
    </div>
  </Modal>;
}

/** Caption preview text: with a highlight colour, *marked* words take that colour and the markers disappear. */
export function MarkedText({ text, color }: { text: string; color?: string }) {
  if (!color || !text.includes('*')) return <>{text}</>;
  return <>{text.split('*').map((part, index) => index % 2 ? <span key={index} className="caption-mark" style={{ color }}>{part}</span> : part)}</>;
}
