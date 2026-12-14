# 클립작업실

> 운영 중인 서비스 https://video.mnav.shop의 공개용 소스 스냅샷입니다.
> 배포 설정과 운영 데이터는 제외했습니다.

React + TypeScript + Vite. FastAPI가 빌드된 프런트엔드를 같은 출처에서 제공합니다.

## 개발 및 검증

```sh
cd frontend
npm ci --ignore-scripts
npm test
npm run build
```

- 빌드 출력: `clipworkbench/static/` (HTML, JS/CSS, 로컬 Noto Sans KR 폰트, 라이선스).
- 완성 패키지는 FastAPI가 같은 출처에서 제공합니다. 사용자 PC에 Node나 Vite 개발 서버는 필요하지 않습니다.
- `npm run dev`는 선택적인 개발용입니다. 기본 프록시는 `127.0.0.1:8765`이며, 부모 서버의 Origin/Host 정책에 따라 허용하지 않을 수 있습니다. 통합 검증은 반드시 FastAPI에서 제공하는 프로덕션 빌드로 하세요.
- `npm test`는 순수 함수/API 클라이언트/React 컴포넌트 테스트입니다. `App.test.tsx`의 응답은 명시적 단위 테스트 fixture이며 실서버·영상 코덱·Windows CapCut 검증을 대신하지 않습니다.

## 동작과 상태

- 기본 홈은 `/presets`. 실제 경로 `/presets`, `/explore`, `/library`, `/studio`, `/projects`, `/settings`, History API/뒤로 가기 지원. 서버도 `/presets` 심층 경로를 정적 앱으로 제공해야 합니다.
- 첫 연결은 `/api/session`; 토큰은 JS 메모리에만 보관하고 fetch의 `X-Clip-Token` 헤더로 전달합니다. 미디어와 다운로드는 같은 출처의 HttpOnly 세션 쿠키를 사용합니다. 토큰을 URL, storage, 로그에 쓰지 않습니다.
- 각 작업 공간은 경로 이동 중 상태를 유지합니다. 숨긴 화면의 플레이어는 멈춥니다. 제작 작업은 루트에서 순차 주기로 폴링하므로 경로 이동에 영향을 받지 않습니다. 새로고침 후에는 서버에 저장된 소재·프리셋·제작 기록을 다시 읽습니다. 아직 제작하지 않은 대본/파일 선택은 메모리 상태이므로 새로고침하면 초기화됩니다.
- 탐색은 공개 메타데이터만 취급합니다. `제작에 참고`는 참고 링크만 연결하며 `/api/media`를 호출하지 않습니다. 제작 입력은 로컬 파일 선택 또는 명시적인 `기능 확인용 예제` 버튼입니다.
- 프리셋 작업실은 검색 가능한 실제 프리셋·제작 기록 사이드바, 수동 스타일 편집, 9:16 미리보기/저장 영역의 3열 구조입니다. 기본 `clean/focus/note`는 복사 저장(POST)만 가능하고, 저장한 사용자 프리셋은 전체 payload로 PUT, 명시적 확인 뒤 DELETE합니다. custom ID는 32자리 소문자 hex만 허용합니다.
- 새 프리셋 작업실의 모든 저장·삭제는 후속 GET `/api/presets`로 결과를 확인한 뒤 목록과 성공 알림을 갱신합니다. 서버가 쓰기를 수락했지만 GET이 실패하면 입력과 반환 ID를 유지하며, 재시도는 중복 POST/DELETE 없이 읽기부터 확인합니다. 오류에서 적용/성공 상태를 만들지 않습니다.
- 다른 화면으로 이동해도 프리셋 편집 내용은 유지합니다. 다른 프리셋 선택·추가·복제는 미저장 변경을 버릴지 확인합니다. 미저장 상태의 새로고침/탭 닫기는 브라우저 경고를 요청합니다. 저장 후 `이 프리셋으로 영상 만들기`는 선택 ID만 넘기고 기존 영상·제목·대본·구간을 보존합니다. Studio에 미저장 스타일 조정이 있으면 적용 전에 별도 확인합니다.
- 같은 ID의 프리셋이 갱신되어도 Studio의 저장된 스타일이 새 내용으로 동기화됩니다. Studio에 별도로 조정 중인 스타일은 강제로 덮어쓰지 않습니다. 제작 기록 선택은 작업을 보여줄 뿐 입력 draft를 불러오거나 지우지 않습니다.
- 스타일을 변경하면 저장하기 전에는 제작을 막고, 새 프리셋 저장 후 반환된 ID를 사용합니다. 미디어가 없으면 예시 문구와 명확한 빈 자리만 보여 줍니다. 원본 모드는 실제 불러온 미디어가 있을 때만 켜집니다. 프리뷰 배치·강조선은 근사치이며 완성된 MP4로 실제 줄바꿈·시간을 확인합니다. 기존 OpenAI 대화 흐름은 그대로 유지하고, 대본 음성은 아래 Gemini 절차로 별도 생성합니다.
- 셸은 `/api/bootstrap`의 실행 환경을 표시합니다. Windows 로컬 음성은 Windows에서만 선택할 수 있습니다. Gemini 음성은 별도 `/api/tts/status`가 사용 가능하다고 응답한 환경에서 제공하며 기본은 음성 없음입니다. Linux에서는 이전 Windows 음성 선택을 무시합니다. Gemini 미연결/구형 서버여도 기존 음성 없음·Windows 제작은 계속 사용할 수 있습니다.
- CapCut 폴더 설정·복사는 Windows에서만 제공하며 지정한 대상 폴더를 확인하는 대화상자 뒤에 요청합니다. 자동 실행/기존 초안 덮어쓰기는 하지 않습니다. Linux에서는 폴더 연결·직접 추가 UI를 숨기되 MP4·SRT·CapCut ZIP 다운로드는 유지합니다. ZIP은 Windows 편집 환경으로 옮길 수 있으나 실제 CapCut 열기 호환성은 검증되지 않았음을 명시합니다.
- API 오류를 화면에 표시합니다. 불확실한 POST를 자동 재시도하지 않습니다. 폴링 읽기는 연결 오류 후 재시도하며 컴포넌트/요청 취소 처리를 합니다.

## Gemini 음성

- Studio 대화 화면의 접힌 `대본 음성`과 직접 조정 화면은 같은 상태를 공유합니다. Despina 기본, Algieba/Kore, 0.9/1.0/1.1/1.2배를 제공합니다. Google 전송 동의 뒤 `음성 만들기`로만 전체 대본을 한 번 전송합니다. 영상 없이도 미리 생성/재생할 수 있습니다.
- 대본 600자 제한, 180초 이하 완료 응답, private audio URL 및 요청 payload 일치를 검사합니다. 대본·음성·속도가 바뀌면 이전 음성을 즉시 무효화하고, 늦은 응답은 새 대본을 제작 가능 상태로 만들지 않습니다. 자막은 음성 길이 기준 **예상 배치**이며 말소리 정밀 정렬이 아닙니다.
- 불확실한 POST/진행 중 요청은 ID와 원래 payload를 메모리에 유지합니다. `기존 음성 요청 상태 확인`은 같은 ID의 GET만 실행하며 추론을 재시도하지 않습니다. terminal failed 또는 GET 404 확인 뒤 사용자가 다시 눌러야 새 ID가 생깁니다. **앱 내부 경로·대화/수동 전환에서는 유지되지만 전체 새로고침/탭 닫기 후 메모리 draft와 receipt 복원은 제공하지 않습니다.**
- 영상 제작은 완료된 정확한 음성 ID/voice/tempo만 전송하고 합성을 호출하지 않습니다. 음성이 선택 구간보다 길면 제작을 막으며 잘라내지 않습니다. 미리듣기 실패 재시도도 저장된 WAV만 다시 읽습니다.
- `src/tts.test.tsx`는 합성 API fixture 회귀입니다. 아래 브라우저 검증은 빌드된 static을 사용하며 1440/390/320 × 대화/수동, 키보드 동의·생성, native PCM WAV decode/play, GET 복구, stale/overlong/no-source/구형 서버를 검사합니다. PCM은 테스트 신호이며 실제 Gemini 음성 또는 서버 렌더 증거가 아닙니다. Chromium/Playwright는 기존 설치 경로를 인자로 사용합니다(추가 설치 없음).

```sh
# repository root, after npm run build --prefix frontend
node frontend/tests/verify_tts_browser.mjs /path/to/playwright-core/index.mjs /path/to/chrome /path/to/evidence
```

## 부모 통합 검증 포인트

1. FastAPI가 심층 경로에 index.html을 제공하고 `/assets/*`, 폰트 MIME, 쿠키 기반 `/api/media/{id}` Range 요청이 정상인지 확인.
2. 실제 YouTube 검색/import/save/history/refresh/error 및 페이지 재방문 검증.
3. 실제 파일 업로드/demo → 구간·대본·스타일 → 저장된 preset ID → job polling → MP4/SRT/ZIP 다운로드.
4. Windows 로컬 음성 및 실제 CapCut 열기는 Windows에서 별도 검증 필요.
5. 1440/900/390/320px overflow, 모바일 메뉴 Escape/Tab 복원, 모달 Escape, 한글 실제 렌더 폰트(`CSS.getPlatformFontsForNode`) 확인.
6. 프리셋 생성/수정/새로고침/적용/실제 렌더/삭제 및 브라우저 간 격리를 새 PUT/DELETE 엔드포인트와 함께 검증. 기존 제작물과 사용자 파일이 삭제되지 않는지 확인.

`Presets.test.tsx`는 명시적인 API fixture로 생성·수정·복제·삭제·읽기 확인·실패·재시도·새로 연결·같은 ID 갱신·미저장 보호·기존 draft 보존을 검사합니다. `frontend/tools/verify_reference_visual.py`는 Vite와 Playwright로 실제 DOM/CSS/폰트/모바일 focus를 검사하지만 **API는 fixture**이므로 실서버 통합 검증과 구분해야 합니다.

```sh
# 별도 터미널: npm run dev -- --port 5184
python tools/verify_reference_visual.py --chrome /path/to/chromium --output /path/to/evidence
```

모바일 drawer를 닫을 때는 React가 header의 `inert`를 제거한 다음 프레임에서 메뉴 버튼에 focus를 복원합니다. viewport를 바꾼 시각 검증은 실제 170ms 전환이 끝난 뒤 측정합니다. 빌드 출력은 `clipworkbench/static`에 생깁니다. 

주요 검증용 ID: `explore-query`, `import-url`, `library-filter`, `video-file`, `clip-start`, `clip-end`, `project-name`, `video-title`, `video-script`, `tts-mode`, `voice`, `color-background`, `caption-size`, `caption-position`, `video-fit`, `preset-name`, `capcut-directory`.

신규 ID: `workspace-search`, `editor-preset-name`, `preset-description`, `preset-background`, `preset-title_color`, `preset-caption_color`, `preset-accent`, `preset-font-size`, `preset-caption-y`, `preset-fit`.

## 작업실 도구 (2026-11-16)

- 영상 업로드만 `XMLHttpRequest`를 씁니다(`api.ts uploadFile`). 실제 전송 바이트 진행률을 보여 주기 위한 것이며 세션 헤더·오류 형식은 `request()`와 같습니다. 단위 테스트는 `src/test-setup.ts`가 이 전송을 기존 `fetch` 대역으로 연결합니다(실제 진행률은 브라우저 검증에서 확인).
- `GET /api/media`(올린 영상 목록)는 사용자가 ‘올린 영상에서 고르기’·‘이 설정으로 다시 만들기’를 누르거나, 저장된 초안의 영상이 아직 있는지 확인할 때만 부릅니다. 소재 탐색·참고 흐름은 계속 `/api/media`를 부르지 않습니다.
- 작성 중인 제목·대본·구간·화질·직접 맞춘 자막과 고른 영상의 공개 정보는 `localStorage`의 `clipworkbench.draft.v1`에만 둡니다(세션 토큰·음성 영수증·참고 소재는 제외). 복원할 때 값마다 형식·길이를 다시 검사합니다.
- 직접 맞춘 자막(`cues.ts`)은 선택 구간 시작을 0초로 봅니다. 기본값(자동 배분)·720p·기본 글꼴일 때 `/api/jobs`·`/api/presets` 요청 본문은 이전과 같습니다(`quality`·`cues`·`font`는 고른 경우에만 전송).
- 신규 검증용 ID/이름: `output-quality`, `*-font`, `구간 시작 지점`·`구간 끝 지점`(range), `자막 파일 선택`, `N번째 자막 시작(초)/끝(초)/내용`, `저장 공간 사용량`(group).

## 저작권

별도의 오픈소스 라이선스를 부여하지 않았습니다(모든 권리 보유). 코드는 열람 목적으로 공개하며, 복제·수정·재배포가 필요하면 이슈로 문의해 주세요. 포함된 외부 구성요소(글꼴·라이브러리)는 각자의 라이선스를 따릅니다.
