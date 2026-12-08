# SPEC.md v2.2 — AI 축구 영상 전술분석 & 2D 작전판 스튜디오 (TactiX Studio)

> 이 문서는 v1 SPEC을 검토해 **모호한 정의, 실행 불가능한 규칙, 라이선스 위험, 현실과 맞지 않는 CV 가정**을 고친 개정판입니다.
> 에이전트는 이 문서를 유일한 기준 문서(Single Source of Truth)로 삼습니다.
>
> **v2.1 (2026-12-07) 사용자 결정 반영**: ① `.exe` 배포 확정 → 배포 가능한 허용 라이선스 스택이 기본, ② 등번호 자동 인식 + **평균 위치 기반 포지션(역할) 자동 인식**을 핵심 기능으로 추가, ③ FCY(`https://leeandlee0713.github.io/FCY/`)의 실제 디자인 토큰과 분석 알고리즘을 기준으로 채택.
>
> **v2.2 (2026-12-07)**: ④ **무료 배포** 확정, ⑤ 포지션은 **영어 약어로 표시하고 클릭하면 한국어 이름**을 보여준다 (8.4).

---

## 0. v1 대비 주요 변경점 (Change Log)

| # | v1의 문제 | v2의 해결 |
| :-- | :-- | :-- |
| 1 | 교대 조건 "쿼터 85%"는 에이전트가 스스로 측정할 수 없고, 세션은 예고 없이 끊김 | 교대는 **작업 단위(WU) 종료 시점마다** 상시 HANDOFF 기록. 모델명 대신 **역할 슬롯(A/B/C)** 으로 배정 |
| 2 | "100% 무료"지만 `ultralytics`(YOLO11)·`boxmot`은 **AGPL-3.0** → `.exe` 배포 시 전체 소스 공개 의무 | 번들은 **Apache/MIT 스택만** 사용, AGPL은 개발용 플러그인으로 분리 (3.2) |
| 3 | 중계 영상은 22명이 모두 보이지 않는데, 지표가 "필드 플레이어 10명"을 전제 | 모든 지표에 **가시성(coverage)·신뢰도** 필드 추가, 최소 인원 미달 프레임은 집계 제외 |
| 4 | 전·후반 진영 교체, "좌/우 레인" 기준, 서드·레인·18존 경계가 정의되지 않음 | **팀 기준 정규화 좌표계**와 구역 경계값을 수치로 고정 (5장) |
| 5 | 1D K-means(k=3)는 4-2-3-1 같은 4줄 포메이션을 표현 못 하고, 공격·수비 형태가 섞임 | **팀 중심 상대좌표 + 소유 국면별 분리 + 3/4줄 자동 선택** |
| 6 | 공 소유 규칙이 경합·루즈볼·공중볼·데드볼을 다루지 않음 | **소유권 상태 머신**(home/away/contested/loose/dead) + 히스테리시스 |
| 7 | 범용 YOLO는 중계 화면의 공·심판·GK 인식이 약하고, 자동 호모그래피는 v1 범위로 과도함 | v1은 **반자동 호모그래피**(키프레임 수동 4점 + 광류 전파), 축구 특화 가중치·공 보간을 명시 |
| 8 | 검증 게이트가 합성 데이터 수식만 확인 → CV 품질은 검증되지 않음 | **CV 품질 게이트**(재투영 오차, 공 검출률, ID 스위치) 추가 |
| 9 | CV가 완성돼야 지표·작전판 개발이 가능한 직렬 구조 | **Phase 0**: 공개 트래킹 데이터로 지표 엔진·작전판을 CV와 병렬 개발 |
| 10 | `tracking_result`·`project_state` 스키마가 미정의, 버전 필드 없음 | 3종 스키마 모두 정의 + `schema_version` + JSON Schema에서 Pydantic/TS 타입 자동 생성 |
| 11 | 유튜브 재다운로드 시 프레임 번호가 어긋날 수 있음 | 모든 시간 기준을 **초(PTS)** 로 통일, 원본 지문(duration/fps/hash) 검증 |
| 12 | (v2.1) 선수 분석이 트랙 ID 단위라 ID가 끊기면 분석이 흩어짐 | **역할(포지션) 슬롯 단위 분석**: 매 프레임 선수를 팀 구조상 자리(RB, ST 등)에 배정하고, 선수별 주 포지션을 시간 점유율로 결정 (8.3장) |
| 13 | (v2.1) 배포 확정인데 AGPL 의존성이 기본 스택 | 기본 스택을 Apache-2.0/MIT로 교체, 빌드마다 라이선스 검사 |

---

## 1. 목표와 범위

### 1.1 제품 목표
로컬 영상(MP4/MOV) 또는 **유튜브 URL + 구간**을 입력하면, 로컬 PC에서 무료 오픈소스만으로
`수집 → 컷 감지 → 피치 매핑 → 선수/공 트래킹 → 팀 분류 → 전술 지표 → 2D 작전판 + 영상 텔레스트레이션`을 생성하고 편집·내보내기까지 제공한다.

### 1.2 범위 (In / Out)
| 구분 | v1 (5분 시퀀스) | v2 (90분 풀경기) | 범위 밖 |
| :-- | :-- | :-- | :-- |
| 입력 | 단일 광각 중계 영상 클립 | 풀경기, 전·후반 | 멀티 카메라 동기화 |
| 호모그래피 | 반자동 (키프레임 4점 + 전파) | 자동 키포인트 모델(플러그인) | 3D 공 높이 복원 |
| 선수 식별 | **평균 위치 기반 포지션 자동 인식** + 등번호 OCR(자동) + 사용자 수정 | 경기 간 동일 선수 연결 | 얼굴/신원 인식 |
| 지표 | 5.x장 지표 전부 | 전/후반·15분 구간 필터 | xG, 이벤트 자동 태깅 |

### 1.3 기대 정확도에 대한 원칙
- 중계 영상은 카메라에 보이는 선수만 추적된다. **보이지 않는 선수를 추정해 채우지 않는다.** 대신 지표마다 `coverage`를 함께 보고한다.
- 공중에 뜬 공은 2D 호모그래피로 정확히 투영할 수 없다. 공 좌표에는 `ball_confidence`와 `airborne_suspected` 플래그를 둔다.

---

## 2. 에이전트 운영 규칙 (Orchestra Directive)

### 2.1 역할 슬롯
모델 이름은 바뀔 수 있으므로 **슬롯**에 배정한다. 현재 배정은 표의 오른쪽 열이며, 사용자가 언제든 바꿀 수 있다.

| 슬롯 | 담당 | 현재 배정 모델 |
| :-- | :-- | :-- |
| **A: Vision & UI** | ingest, vision, 2D 작전판, 텔레스트레이션 UI | GEMINI NEON-높음 |
| **B: Backend & Analytics** | FastAPI, 스키마, 지표 엔진, 상태 관리, 통합 디버깅 | CLAUDE OPUS 5.5-높음 |
| **C: Test & Perf** | pytest/vitest, NumPy 벡터화, FFmpeg 튜닝, 벤치마크 | GPT CODEX-HIGH |

폴백 순서: A ↔ B 상호 대체, 둘 다 불가 시 C.

### 2.2 작업 단위(WU)와 상시 핸드오프
에이전트는 자신의 남은 사용량을 신뢰성 있게 알 수 없고 세션은 갑자기 끊길 수 있다. 따라서:
1. 작업은 **WU(파일 1~3개 + 테스트, 약 30~60분 분량)** 로 쪼갠다. WU 목록은 `HANDOFF.md`의 `[작업 큐]`에 있다.
2. **WU를 끝낼 때마다** git 커밋 후 `HANDOFF.md`를 갱신한다: `[완료된 WU]`, `[통과한 테스트 명령과 결과]`, `[다음 WU]`, `[미해결 이슈]`, `[결정 로그]`.
3. 교대 조건(관찰 가능한 것만):
   - 같은 게이트 테스트를 **3회 수정해도 실패**하면 이슈를 기록하고 다른 슬롯에 인계.
   - 세션 중단·쿼터 소진 시, 다음 모델은 `HANDOFF.md`와 `git log`만으로 재개한다 (WU 단위 커밋 덕분에 손실은 최대 1 WU).
4. 브랜치: 슬롯별 `slot-a/*`, `slot-b/*`. `main` 병합은 해당 Phase 게이트 테스트 통과 후에만.

### 2.3 스키마 계약
- 원본은 `shared/schemas/*.schema.json`(JSON Schema 2020-12) 하나뿐이다.
- Python 모델은 `datamodel-code-generator`, TS 타입은 `json-schema-to-typescript`로 **자동 생성**하며 손으로 고치지 않는다.
- 스키마 변경은 `schema_version`(SemVer)을 올리고 `[결정 로그]`에 사유를 남긴 뒤 양쪽 생성 코드를 같은 커밋에서 재생성한다. 계약 테스트(`tests/contract/`)가 샘플 JSON을 양쪽에서 검증한다.

### 2.4 자가 치유 루프
코드 작성 후 반드시 `pytest -q`(backend), `npm run typecheck && npm run test && npm run build`(frontend)를 실행하고, 실패 로그를 분석해 고친 뒤 다음 WU로 넘어간다. 테스트를 건너뛰거나 비활성화해서 통과시키지 않는다.

---

## 3. 필수 제약 조건

### 3.1 비용
유료 API·SaaS·유료 GPU 서버 사용 금지. 모든 추론과 렌더링은 사용자 로컬 PC(CPU 또는 보급형 GPU)에서 실행한다.

### 3.2 라이선스 정책 (무료 배포 확정)
`.exe/.dmg` **무료 배포**가 확정되었다. AGPL 의무(소스 공개)는 유료·무료와 관계없이 배포 시 발생하므로, **번들에 포함되는 모든 코드·가중치는 배포 가능한 허용 라이선스(Apache-2.0, MIT, BSD)여야 한다.**

| 용도 | 기본 채택 (번들 포함) | 번들 제외 (개발자 로컬 실험용 플러그인만) |
| :-- | :-- | :-- |
| 객체 검출 | RT-DETR (원저자 구현 또는 HF `transformers`, Apache-2.0), YOLOX (Apache-2.0) | `ultralytics` YOLO11/RT-DETR (AGPL-3.0) |
| 다중 객체 추적 | ByteTrack (MIT), `supervision` (MIT) | `boxmot` BoT-SORT (AGPL-3.0) |
| 등번호 OCR | PARSeq (Apache-2.0) 또는 PaddleOCR (Apache-2.0) | — |
| 추론 런타임 | ONNX Runtime (MIT) | — |

- 주의: `ultralytics` 패키지 안의 RT-DETR도 AGPL이다. RT-DETR은 반드시 비-ultralytics 구현을 쓴다.
- 검출기·추적기·OCR은 `vision/detectors/`, `vision/trackers/`, `vision/ocr/`의 **어댑터 인터페이스** 뒤에 둔다. AGPL 플러그인은 `plugins_dev/`에 두고 빌드 스크립트가 제외한다.
- **사전학습 가중치와 학습 데이터셋 라이선스도 동일하게 검사한다.** 무료 배포이므로 비상업(NC) 라이선스 자료는 "비상업적 재배포 허용"이 명시된 경우에만 쓸 수 있다. 이때 출처 표기를 앱 정보 화면과 `THIRD_PARTY.md`에 넣는다. 기본 방침은 NC 자료 없이 시작하고, 정확도가 부족할 때만 검토 후 `[결정 로그]`에 기록한다. 나중에 유료화하면 NC 자료는 전부 교체해야 한다. 모든 항목을 `THIRD_PARTY.md`에 기록한다.
- 대안: 앱 전체를 AGPL-3.0으로 소스 공개하기로 하면 AGPL 스택도 쓸 수 있다. 이 경우 `[결정 로그]`에 기록하고 이 표를 갱신한다.
- 게이트: Phase 1부터 매 Phase마다 `pip-licenses`·`license-checker`(npm)로 번들 의존성에 GPL/AGPL/NC가 0개인지 확인한다.

### 3.3 영상 소스
- 유튜브 수집은 사용자가 직접 입력한 URL만 처리하며, 개인 분석 용도를 전제로 한다. 저작권·플랫폼 약관 준수 책임은 사용자에게 있음을 UI에 1회 고지한다.
- `yt-dlp`는 플랫폼 변경으로 자주 깨지므로 버전을 고정하지 말고 `yt-dlp -U` 업데이트 버튼을 제공한다. 실패 시 "로컬 파일로 업로드" 경로로 안내한다.

### 3.4 메모리·길이
- 전체 프레임을 RAM에 올리지 않는다. 프레임 제너레이터 + **3~5분 청크** + 청크별 Parquet 저장을 v1부터 적용한다.
- 목표: 90분 처리 시 피크 RAM ≤ 2GB (Phase 3 게이트).

### 3.5 처리 시간 예산 (Phase 1에서 실측 후 확정)
- 검출은 기본 **10fps 샘플링**, 중간 프레임은 추적기 예측·보간으로 채운다 (설정 가능).
- 5분 클립 목표: GPU(보급형) ≤ 10분, CPU ≤ 40분. 실측치는 `HANDOFF.md`에 기록하고 목표를 조정한다.

### 3.6 다기기 이어 편집
- 무거운 원본 영상과 가벼운 `project_state.json`을 분리한다.
- 유튜브 프로젝트는 JSON 1개로 다른 기기에서 영상을 재다운로드해 이어 편집한다. **모든 타임스탬프는 초(PTS 기준) 단위**로 저장하고, 재다운로드 후 `duration_sec`·`fps`를 비교해 ±0.1초 이상 차이 나면 경고와 함께 오프셋 보정 UI를 띄운다.
- 로컬 영상 프로젝트는 `sha256`으로 파일을 재연결(relink)한다.

### 3.7 실행 형태
- 로컬 웹앱(React + FastAPI)으로 시작하고, 추후 Tauri + PyInstaller로 설치형 배포. 프론트와 백엔드는 HTTP/WS로만 통신한다.
- 백엔드는 기본 `127.0.0.1`에만 바인딩한다. 업로드 크기 상한(기본 4GB)과 확장자/MIME 검사를 둔다.

### 3.8 시각 레퍼런스
- 텔레스트레이션(LiveTag 스타일): `https://youtu.be/71AaxvfittY`, `https://youtu.be/sauGshm2HEo`, `https://www.youtube.com/@%EB%B9%85%EB%B2%84%EB%93%9C%EA%B2%8C%EC%9E%84%EC%9D%B4%EB%A1%A0`
- 2D 작전판·결과 UI: `https://leeandlee0713.github.io/FCY/` (사용자 본인 프로젝트, 최우선 기준). 3.9의 토큰을 그대로 쓴다.

### 3.9 FCY 디자인 토큰 & 작전판 규칙 (FCY 소스에서 추출)
```ts
// frontend/src/theme/tokens.ts (render/styles.json과 같은 값)
export const tokens = {
  bg: '#04060d', panel: '#0a101c', panel2: '#0e1626', line: '#1b2740',
  mint: '#62d6a8',   // 피치 라인, 보조 강조
  cyan: '#22e1ff',   // 홈팀, 주요 버튼·활성 상태
  pink: '#ff5d8f',   // 원정팀, 경고
  text: '#f3f6fb', dim: '#8f9bb3', bodyDim: '#c5cee0',
  board: { bg0: '#070b16', bg1: '#03050c', pitch: '#0b1320', stripe: '#0e1826', homeText: '#062230', ball: '#ffffff' },
  font: '"Space Grotesk", "Pretendard", "Apple SD Gothic Neo", "Noto Sans KR", "Malgun Gothic", system-ui, sans-serif',
  radius: { card: 16, inner: 12, button: 10, chip: 999 },
};
```
- 배경: `radial-gradient(1200px 700px at 50% -10%, #0b1424 0%, bg 60%)`. 카드: `panel` 배경 + `line` 1px 테두리 + 16px 라운드.
- 작전판: **세로형(포트레이트) 피치, 자기 골대가 아래, 공격 방향 ↑**. 네이비 피치에 12줄 스트라이프, 민트 라인 + 글로우(`shadowBlur 9`).
- 선수 마커: 채워진 원 + 팀 색 글로우(`shadowBlur 18`), 홈 반지름 22·원정 16(1080px 보드 기준), 원 안에 등번호(`homeText`, 700). GK는 흰 테두리 3px, 추정 위치는 점선 테두리, 보이지 않는 선수는 점선 고스트 원.
- 공: 흰 원 + 글로우, 최근 궤적은 투명도가 점점 옅어지는 흰 선. 이동은 화살표(2.4px, 삼각 머리).
- 보드 상단: 자간 넓은 `TACTICAL BOARD` 라벨 + 큰 제목(포메이션 문자열 등) + 우측 범례. 하단: `↑ 공격 방향`.
- 데이터 좌표(105×68, 5장)는 그대로 두고 **렌더러에서만 세로형으로 회전**한다.
- FCY의 기존 분석 로직(`js/analysis.js`: 역할 배정, 3/4줄 분할, 전통 등번호 배치, 공 사슬 추적, 센터서클 기준 축척 보정)은 **검증된 레퍼런스 구현**으로 보고 Python으로 이식한다. 이식 후 같은 입력에서 같은 결과를 내는지 회귀 테스트로 확인한다.

---

## 4. 기술 스택 & 디렉토리

| 계층 | 기술 | 역할 |
| :-- | :-- | :-- |
| Frontend | React 18, TypeScript, Vite, Tailwind CSS, **Konva(`react-konva`)**, Zustand | 작전판·텔레스트레이션은 Konva로 통일 (SVG는 정적 리포트 내보내기에만) |
| Backend | Python 3.11+, FastAPI, Uvicorn, WebSocket, Pydantic v2 | 잡 파이프라인, 진행률 스트리밍, 프로젝트 API |
| Ingest / CV | `yt-dlp`, FFmpeg, OpenCV, 검출기 어댑터(YOLO11 / RT-DETR), 추적기 어댑터(BoT-SORT / ByteTrack), `scikit-learn` | 수집, 컷 감지, 호모그래피, 추적, 팀 분류 |
| Analytics | NumPy, SciPy, Pandas, PyArrow | 지표 산출, Parquet 시계열 |
| Dev data | `kloppy`, Metrica Sports 샘플 데이터, SkillCorner Open Data | Phase 0 지표·작전판 개발용 실제 트래킹 데이터 |

```text
tactix-studio/
├── SPEC.md
├── HANDOFF.md
├── THIRD_PARTY.md                  # 번들 의존성·가중치·데이터셋 라이선스와 출처 표기
├── shared/schemas/
│   ├── tracking_frame.schema.json  # Parquet 컬럼 정의 겸용
│   ├── tactical_metrics.schema.json
│   └── project_state.schema.json
├── shared/positions.json           # 포지션 약어 ↔ 한국어 사전
├── backend/
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py                 # FastAPI 앱, 라우터 등록
│   │   ├── api/                    # jobs.py, projects.py, ws.py
│   │   ├── jobs/                   # 잡 큐, 상태, 취소
│   │   ├── models/                 # 스키마에서 자동 생성 (수정 금지)
│   │   ├── ingest/
│   │   │   ├── youtube_loader.py   # yt-dlp --download-sections
│   │   │   ├── frame_stream.py     # 청크 제너레이터, PTS 보존
│   │   │   └── scene_cut.py        # 히스토그램/SSIM 기반 컷 감지
│   │   ├── vision/
│   │   │   ├── detectors/          # base.py, yolo11.py, rtdetr.py
│   │   │   ├── trackers/           # base.py, botsort.py, bytetrack.py
│   │   │   ├── pitch_homography.py # 키프레임 4점 보정 + 광류 전파 + 품질 점수
│   │   │   ├── ball.py             # 공 후보 필터링, 궤적 보간
│   │   │   ├── team_classifier.py  # 상체 색상 클러스터링 + GK/심판 분리
│   │   │   ├── ocr/                # base.py, parseq.py — 등번호 인식
│   │   │   └── id_resolver.py      # 컷 이후 재식별, 수동 병합 반영
│   │   ├── analytics/
│   │   │   ├── frames.py           # 유효 프레임 마스크, 방향 정규화
│   │   │   ├── possession.py       # 소유권 상태 머신
│   │   │   ├── roles.py            # 역할 슬롯 배정(헝가리안), 포지션 라벨링
│   │   │   ├── formation.py        # 라인 분류, 포메이션 문자열
│   │   │   ├── spacing.py          # 폭/길이/간격/라인 높이
│   │   │   └── zones.py            # 서드·레인·18존 체류 시간
│   │   ├── storage/                # Parquet 청크 I/O, 프로젝트 폴더 관리
│   │   └── render/video_exporter.py
│   └── tests/
│       ├── unit/  ├── contract/  ├── fixtures/synthetic/  ├── fcy_parity/  └── cv_eval/
└── frontend/
    ├── package.json
    └── src/
        ├── api/                    # REST/WS 클라이언트
        ├── types/                  # 스키마에서 자동 생성 (수정 금지)
        ├── theme/tokens.ts         # FCY 디자인 토큰
        ├── components/
        │   ├── VideoWorkspace.tsx  # 영상 + 원근 텔레스트레이션 캔버스
        │   ├── TacticalBoard.tsx   # 2D 작전판 & 보간 애니메이션
        │   ├── MetricsPanel.tsx    # 지표 카드·히트맵·레이어 토글
        │   ├── TimelineEditor.tsx  # 스크러버, 구간 반복, 프리즈 프레임
        │   ├── CalibrationTool.tsx # 키프레임 4점 호모그래피 보정
        │   └── RosterEditor.tsx    # 트랙 ID 병합, 등번호·이름·포지션 확인/수정
        └── store/projectStore.ts   # project_state 직렬화/복원
```

---

## 5. 좌표계와 용어 정의 (고정)

### 5.1 원시 좌표 (저장용)
- 피치 `105.0m × 68.0m`, 좌상단 `(0,0)`, 우하단 `(105,68)`. x는 길이 방향, y는 폭 방향.
- 실제 경기장 규격이 다르면 `project_state.pitch.length_m / width_m`로 지정하고, 지표 계산 시 105×68로 선형 정규화한다.
- 선수 좌표 = 바운딩박스 **하단 중앙(발 위치)** 을 호모그래피로 투영한 값. 공 좌표 = 박스 중심 투영값.

### 5.2 팀 기준 좌표 (지표 계산용)
- 지표는 항상 **해당 팀이 x 증가 방향(좌→우)으로 공격**하도록 변환한 좌표로 계산한다.
- 각 하프(`period`)마다 `attack_direction`(`ltr`/`rtl`)을 저장한다. 기본값은 GK 평균 위치로 자동 추정하고 사용자가 수정할 수 있다.
- `rtl`인 경우 변환: `x' = 105 - x`, `y' = 68 - y`. 이렇게 하면 "왼쪽"이 항상 공격 방향 기준 왼쪽(y 작은 쪽)이 된다.

### 5.3 구역 경계 (팀 기준 좌표)
- **3서드**: defensive `0 ≤ x < 35`, middle `35 ≤ x < 70`, attacking `70 ≤ x ≤ 105`.
- **5레인** (페널티박스·골에어리어 폭 기준): left `0–13.84`, half_left `13.84–24.84`, center `24.84–43.16`, half_right `43.16–54.16`, right `54.16–68`.
- **18존**: x를 6등분(17.5m), y를 3등분(22.67m). `zone_id = col * 3 + row + 1` (col 0~5는 자기 골문→상대 골문, row 0~2는 왼쪽→오른쪽). 1~18.
- 경계값에 걸친 점은 오른쪽/위쪽 구간에 포함 (마지막 구간은 양끝 포함).

### 5.4 용어
- **가로(horizontal)** = 폭 방향(y), **세로(vertical)** = 길이 방향(x).
- **1선 = 최전방, 2선 = 미드필드, 3선 = 수비라인** (4줄일 때는 1선, 2선, 2.5선 없이 `line_group` 1~4로 앞에서부터 번호). 포메이션 문자열은 관례대로 **수비→공격 순**(예: `4-3-3`).
- **유효 프레임**: `scene_cut == false` AND `homography_quality ≥ 0.6` AND 해당 팀 가시 필드 플레이어 수 `≥ min_visible_players`(기본 6).

---

## 6. 데이터 계약

### 6.1 `tracking_frame` (Parquet, 청크별 파일 `tracks/chunk_{n:04d}.parquet`)
한 행 = 한 프레임의 한 객체.

| 컬럼 | 타입 | 설명 |
| :-- | :-- | :-- |
| `t` | float64 | 영상 기준 초 (PTS) |
| `period` | int8 | 1, 2 (클립이면 1) |
| `track_id` | int32 | 병합 반영 후 ID. 공은 `-1` |
| `role_slot` | int8 | 이 프레임에서 배정된 역할 슬롯(0~10, GK=0). 미배정 `-1` |
| `jersey_num` | int8 | 이 프레임 OCR 결과(신뢰도 미달 시 `-1`) |
| `cls` | category | `player` / `goalkeeper` / `referee` / `ball` |
| `team` | category | `home` / `away` / `none` |
| `x`, `y` | float32 | 원시 피치 좌표(m) |
| `px_x`, `px_y` | float32 | 영상 픽셀 좌표 (텔레스트레이션용) |
| `conf` | float32 | 검출 신뢰도 |
| `interpolated` | bool | 보간된 값 여부 |
| `airborne_suspected` | bool | 공만 해당 |

프레임 단위 메타는 `frames/chunk_{n}.parquet`: `t, scene_cut, homography_quality, H (9 floats), visible_home, visible_away`.

### 6.2 `tactical_metrics.json`
```json
{
  "schema_version": "2.0.0",
  "segment": { "label": "Sequence 00:00-05:00", "start_sec": 0.0, "end_sec": 300.0, "periods": [1] },
  "quality": {
    "valid_frame_ratio": 0.82,
    "mean_homography_quality": 0.91,
    "ball_detected_ratio": 0.74
  },
  "possession": {
    "home_sec": 134.8, "away_sec": 108.7, "contested_sec": 12.3, "loose_sec": 20.1, "dead_sec": 24.1
  },
  "teams": {
    "home": {
      "coverage": { "mean_visible_field_players": 7.4, "frames_used": 5120 },
      "formation": {
        "in_possession":     { "string": "2-3-5", "lines": 3, "confidence": 0.71 },
        "out_of_possession": { "string": "4-4-2", "lines": 3, "confidence": 0.83 }
      },
      "roles": [
        {
          "slot": 2, "position": "RB", "position_ko": "오른쪽 풀백", "line_group": 3,
          "avg_x": 38.1, "avg_y": 58.2,
          "in_poss": { "x": 52.4, "y": 61.0 }, "out_poss": { "x": 30.2, "y": 55.1 },
          "occupants": [ { "player_key": "home#2", "time_share": 0.92 }, { "player_key": "home#7", "time_share": 0.08 } ],
          "confidence": 0.86
        }
      ],
      "player_avg_positions": [
        {
          "player_key": "home#2", "track_ids": [7, 31], "jersey_num": 2, "jersey_conf": 0.93,
          "label": "#2 홍길동",
          "primary_position": "RB", "position_shares": { "RB": 0.78, "RM": 0.15, "RCB": 0.07 },
          "line_group": 3,
          "avg_x": 48.2, "avg_y": 21.5,
          "in_poss_x": 54.1, "in_poss_y": 19.8,
          "out_poss_x": 42.8, "out_poss_y": 23.0,
          "visible_ratio": 0.66
        }
      ],
      "spacing": {
        "in_possession":     { "team_width_m": 44.1, "team_length_m": 38.0, "horizontal_spacing_m": 12.4, "vertical_spacing_m": 11.9, "line_1_to_2_gap_m": 16.2, "line_2_to_3_gap_m": 17.0, "defensive_line_height_m": 41.3 },
        "out_of_possession": { "team_width_m": 33.0, "team_length_m": 30.5, "horizontal_spacing_m": 9.8,  "vertical_spacing_m": 9.4,  "line_1_to_2_gap_m": 12.9, "line_2_to_3_gap_m": 13.3, "defensive_line_height_m": 32.0 }
      },
      "ball_zone_time": {
        "in_possession": {
          "thirds": { "defensive": { "sec": 24.5, "pct": 18.2 }, "middle": { "sec": 68.2, "pct": 50.6 }, "attacking": { "sec": 42.1, "pct": 31.2 } },
          "lanes":  { "left": { "sec": 31.0, "pct": 23.0 }, "half_left": { "sec": 28.4, "pct": 21.1 }, "center": { "sec": 33.2, "pct": 24.6 }, "half_right": { "sec": 24.1, "pct": 17.9 }, "right": { "sec": 18.1, "pct": 13.4 } },
          "zones18": { "1": { "sec": 0.0, "pct": 0.0 } }
        },
        "out_of_possession_opponent_ball": {
          "thirds": {}, "lanes": {}, "zones18": {}
        }
      }
    },
    "away": {}
  }
}
```
- 수비 시(`out_of_possession_opponent_ball`) 구역은 **우리 팀 기준 좌표**로 표기한다. 즉 `defensive` 서드 = 우리 진영 수비 3분의 1.
- `pct`의 분모는 해당 국면의 유효 소유 시간 합계. `zones18`는 1~18 키를 모두 채운다(0 포함).
- 표본이 부족한 지표(유효 프레임 < 5초 분량)는 값 대신 `null`과 `"reason"`을 둔다.

### 6.3 `project_state.json`
```json
{
  "schema_version": "2.0.0",
  "project_id": "uuid",
  "source": {
    "type": "youtube",
    "youtube": { "video_id": "71AaxvfittY", "start_sec": 0.0, "end_sec": 300.0, "format_id": "137" },
    "local": null,
    "fingerprint": { "duration_sec": 300.04, "fps": 25.0, "width": 1920, "height": 1080, "sha256": null }
  },
  "pitch": { "length_m": 105.0, "width_m": 68.0 },
  "periods": [ { "period": 1, "start_sec": 0.0, "end_sec": 300.0, "home_attack_direction": "ltr" } ],
  "calibration": { "keyframes": [ { "t": 12.4, "image_pts": [[0,0],[0,0],[0,0],[0,0]], "pitch_pts": [[0,0],[0,0],[0,0],[0,0]] } ] },
  "teams": { "home": { "name": "", "color": "#d7263d" }, "away": { "name": "", "color": "#1b98e0" } },
  "roster": [ { "player_key": "home#2", "track_ids": [7, 31], "team": "home", "number": 2, "number_source": "ocr", "name": "", "position_override": null } ],
  "id_merges": [ { "into": 7, "from": [31], "t": 88.2 } ],
  "telestration_layers": [
    { "id": "l1", "type": "ring", "t_start": 40.0, "t_end": 46.0, "target": { "track_id": 7 }, "style": {} },
    { "id": "l2", "type": "pitch_text", "t_start": 50.0, "t_end": 55.0, "anchor": { "x": 70.0, "y": 34.0 }, "text": "하프스페이스 침투", "style": {} }
  ],
  "ui": { "board_overlays": ["avg_formation", "line_gaps"], "playback_rate": 1.0 },
  "artifacts": { "tracks_dir": "tracks/", "metrics": "tactical_metrics.json" }
}
```
- 트래킹 Parquet와 지표는 재계산으로 다시 만들 수 있으므로 필수가 아니다. 단, 사용자가 수동으로 한 작업(보정 키프레임, ID 병합, 로스터, 텔레스트레이션)은 **반드시 JSON에** 있어야 한다.
- 텔레스트레이션 앵커는 가능하면 **피치 좌표 또는 track_id** 로 저장해 카메라 이동과 무관하게 유지한다.

---

## 7. API 명세

| 메서드 | 경로 | 설명 |
| :-- | :-- | :-- |
| POST | `/api/jobs/upload` | multipart 업로드, `job_id` 반환 |
| POST | `/api/jobs/youtube` | `{ "url", "start_sec", "end_sec" }` |
| GET | `/api/jobs/{job_id}` | 상태 조회 (WS 끊김 시 폴링용) |
| DELETE | `/api/jobs/{job_id}` | 잡 취소 |
| WS | `/ws/jobs/{job_id}` | 진행률 스트림 |
| GET | `/api/jobs/{job_id}/result` | 지표 + 트래킹 요약 |
| GET | `/api/jobs/{job_id}/tracks?from=&to=` | 구간별 트래킹 (작전판 스트리밍용, Arrow/JSON) |
| POST | `/api/jobs/{job_id}/calibration` | 키프레임 4점 추가/수정 → 해당 구간 재투영 |
| POST | `/api/jobs/{job_id}/recalculate` | ID 병합·로스터·방향 변경 반영 후 지표 재계산 (CV 재실행 없음) |
| POST | `/api/jobs/{job_id}/export-video` | 텔레스트레이션 합성 MP4 생성 (별도 잡) |
| GET/POST | `/api/projects/state` | `project_state.json` 내보내기/불러오기 |

WS 메시지 형식:
```json
{ "stage": "tracking", "progress": 0.42, "chunk": 3, "chunks_total": 8, "eta_sec": 410, "message": "" }
```
`stage` 순서: `downloading → decoding → scene_cut → homography → detection → tracking → team_classification → analytics → done` (실패 시 `error`, 취소 시 `cancelled`). 사용자가 보정해야 할 때는 `needs_calibration`으로 멈추고 해당 키프레임 시각을 보낸다.

---

## 8. 파이프라인 & 알고리즘

### 8.1 Vision
1. **컷 감지**: 연속 프레임 HSV 히스토그램 거리 + 잔디 비율 급변으로 판정. 클로즈업·리플레이(잔디 비율 < 40%)는 `scene_cut=true`로 지표에서 제외.
2. **호모그래피 (v1 반자동)**:
   - 컷마다 첫 프레임을 키프레임으로 제안하고, 사용자는 `CalibrationTool`에서 피치 표식 4점 이상을 찍는다.
   - 이후 프레임은 선수 영역을 마스킹한 잔디·라인 특징점의 광류로 H를 전파한다.
   - 품질 점수 `homography_quality`(0~1)는 라인 마스크 재투영 일치도로 계산하며, 0.6 미만이 2초 이상 지속되면 해당 시각을 `needs_calibration` 키프레임으로 추가 제안한다.
   - v2: 피치 키포인트 검출 모델을 플러그인으로 추가해 완전 자동화.
3. **검출**: 범용 COCO 가중치는 공·심판·GK 구분이 약하므로, 축구 중계 영상용으로 미세조정한 가중치(클래스: player/goalkeeper/referee/ball)를 사용한다. 학습은 로컬 GPU 또는 무료 노트북 환경에서 수행하고 데이터셋 라이선스를 `THIRD_PARTY.md`에 기록한다. 가중치가 없으면 COCO `person`/`sports ball` 폴백.
4. **공**: 작은 객체이므로 공만 타일 분할 추론(선택), 물리적으로 불가능한 점프(> 40m/s) 제거, 1초 이하 공백은 선형 보간(`interpolated=true`). 공 픽셀 크기가 평균의 1.5배 이상이거나 투영 궤적이 급격히 꺾이면 `airborne_suspected=true`.
5. **팀 분류**: 박스 상체 영역에서 잔디색을 제거한 뒤 색상(Lab) K-means(k=2)를 첫 30초 표본으로 학습, 이후 프레임은 최근접 중심으로 분류하고 트랙 단위 다수결로 고정. GK·심판은 검출 클래스로 우선 분리하고, 실패 시 두 팀 중심 모두에서 먼 색상을 `none`으로 둔다.
6. **등번호 자동 인식** (`vision/ocr/`):
   - 트랙마다 박스 상체(등·가슴) 크롭을 일정 간격으로 수집하고, 선명도·크기 필터(박스 높이 ≥ 80px, 블러 점수 기준)를 통과한 크롭만 OCR한다.
   - 프레임별 결과를 **트랙 단위 신뢰도 가중 투표**로 합친다. 같은 팀 안에서 같은 번호가 두 트랙에 동시에 나타나면 낮은 쪽을 보류한다.
   - 중계 화면에서는 번호가 보이는 순간이 드물다. 그래서 번호는 **보조 정보**로 쓰고, 선수 식별의 기본 단위는 8.3장의 역할(포지션)이다.
7. **ID 해석**: 컷 이후 ID는 끊긴 것으로 보고, 같은 등번호(OCR) > 같은 역할 슬롯 > 팀·위치·외형 임베딩 유사도 순으로 재연결 후보를 만든다. 등번호가 일치하는 고신뢰 후보는 자동 병합하고, 나머지는 사용자가 `RosterEditor`에서 확정한다.

### 8.2 Analytics (모두 팀 기준 좌표, 유효 프레임만 사용)
1. **공 소유권 상태 머신** (`possession.py`)
   - 매 프레임 공과 가장 가까운 선수 팀 `T`, 거리 `d`.
   - `d ≤ 2.5m`이고 상대 팀 선수가 2.5m 이내에 없으면 후보 `T`; 양 팀 모두 2.5m 이내면 `contested`.
   - 같은 후보가 **0.5초 연속** 유지되면 소유 확정.
   - 확정 후 공이 아무에게도 2.5m 이내가 아니면 **최대 2.0초**까지 직전 소유 팀을 유지(패스·드리블 중 공백). 초과 시 `loose`.
   - 공 미검출 1초 초과, 컷, 아웃 판정 구간은 `dead`.
   - 모든 임계값은 `config/analytics.yaml`에서 변경 가능.
2. **포메이션 & 라인 분류** (`formation.py`)
   - 국면(in/out of possession)을 나눠 각각 계산한다.
   - 입력은 트랙 ID가 아니라 **역할 슬롯의 팀 중심 기준 상대 위치**다 (ID 끊김과 팀 블록 전진·후퇴의 영향 제거).
   - GK 제외, 관측 비율이 충분한(`≥ 0.3`) 슬롯만 사용. 8개 미만이면 `string=null`.
   - 역할 슬롯(8.3장)의 평균 위치를 x로 정렬하고, **연속 구간 L개로 나누는 최소 제곱오차 분할**을 L=3, 4에 대해 구한다 (FCY `splitLines` 이식).
   - 기본은 3줄. 슬롯이 8개 이상이고 `cost3 / n > 6` 이면서 `cost4 < 0.4 × cost3`일 때만 4줄로 본다 (FCY 기준값, `config/analytics.yaml`에서 조정).
   - `confidence` = (선택된 분할 간격 최소값 / 라인 내 표준편차 평균)을 0~1로 정규화.
3. **간격 지표** (`spacing.py`, 국면별·프레임별 계산 후 시간 평균)
   - `team_width_m` = 가시 필드 플레이어 `max(y) - min(y)`, `team_length_m` = `max(x) - min(x)`. **가시 인원 ≥ 6인 프레임만** 사용.
   - `horizontal_spacing_m` = 같은 라인 안에서 y 정렬 후 인접 선수 간 `|Δy|` 평균.
   - `vertical_spacing_m` = 각 선수에 대해 바로 뒤 라인에서 y가 가장 가까운 선수와의 `|Δx|` 평균.
   - `line_1_to_2_gap_m` = `mean(x, 1선) - mean(x, 2선)`, `line_2_to_3_gap_m` = `mean(x, 2선) - mean(x, 3선)`. 라인에 가시 선수가 1명도 없으면 그 프레임은 제외.
   - `defensive_line_height_m` = 자기 골라인(x=0)에서 3선(수비라인) 평균 x까지 거리.
4. **구역별 공 체류 시간** (`zones.py`)
   - 공격 시: 우리 팀 소유 확정 프레임에서 공 좌표가 속한 서드/레인/18존에 프레임 간격(초)을 누적.
   - 수비 시: 상대 소유 확정 프레임에서 **상대 공 좌표를 우리 팀 기준 좌표로 변환**해 누적.
   - `airborne_suspected` 프레임은 기본 제외(옵션으로 포함).
5. **벡터화**: 프레임 루프 대신 Pandas groupby + NumPy 배열 연산으로 구현하고, 청크 단위로 부분 합계를 낸 뒤 합친다 (90분 확장 대비).

### 8.3 포지션(역할) 자동 인식 (`analytics/roles.py`) — v2.1 핵심 기능
목표: 선수가 경기 시간 대부분을 팀 구조상 오른쪽 풀백 자리에서 보내면 **RB**, 최전방 중앙이면 **ST**로 자동 인식하고, 모든 분석 결과에 그 포지션 이름으로 반영한다.

1. **역할 슬롯 학습** (FCY `assignRoles` 이식, Bialkowski 등의 role-based 방식과 같은 원리)
   - 팀별 필드 플레이어 슬롯 수 `K` = 프레임별 가시 인원의 80% 분위값 (최대 10). GK는 검출 클래스로 따로 슬롯 0.
   - 매 프레임 선수 위치에서 프레임 오프셋(팀 중심)을 뺀 상대 위치를 만든다.
   - 슬롯 평균 위치(템플릿)와 프레임 선수들 사이를 **헝가리안 알고리즘**으로 1:1 배정한다. 거리 상한(게이트, 기본 28m) 밖이면 미배정.
   - 배정 결과로 슬롯 평균과 프레임 오프셋을 다시 계산하고 10회 반복한다. 이렇게 하면 화면에 일부 선수만 보여도 보이는 선수들이 올바른 슬롯에 들어간다.
   - 공격·수비 국면별 슬롯 평균도 따로 저장한다 (예: RB가 공격 시 윙 높이까지 올라가는 것).
2. **포지션 라벨링**
   - 슬롯 평균 위치로 라인을 나눈다(8.2.2). 라인마다 y(좌→우) 순서로 정렬해 아래 표로 이름을 붙인다.

     | 라인 인원 | 수비 라인 | 미드필드 라인 | 최전방 라인 |
     | :-- | :-- | :-- | :-- |
     | 1 | CB | DM(수비 쪽 라인) / AM(공격 쪽 라인) | ST |
     | 2 | LCB, RCB | LCM, RCM (또는 LDM, RDM) | LST, RST |
     | 3 | LCB, CB, RCB | LCM, CM, RCM | LW, ST, RW |
     | 4 | LB, LCB, RCB, RB | LM, LCM, RCM, RM | LW, LST, RST, RW |
     | 5 | LWB, LCB, CB, RCB, RWB | LM, LCM, CM, RCM, RM | — |

   - 4줄 포메이션은 두 번째·세 번째 라인을 각각 DM 계열, AM 계열로 부른다 (예: 4-2-3-1 → LB LCB RCB RB / LDM RDM / LAM CAM RAM / ST).
   - 측면 판정 보정: 같은 라인에서 바깥쪽 선수의 평균 y가 터치라인 쪽 레인(5.3장 left/right)에 있으면 풀백·윙 계열(LB/RB, LM/RM, LW/RW), 아니면 중앙 계열로 부른다.
   - 전통 등번호 배치(FCY 규칙: GK 1, 풀백 2·3, 센터백 4·5·6, 윙 7·11, 중앙 8·10, 스트라이커 9)는 **등번호를 OCR로 못 읽었을 때 보드에 표시할 임시 번호**로만 쓴다.
3. **선수 ↔ 포지션 연결**
   - 각 선수(병합된 트랙 묶음)가 프레임마다 배정된 슬롯을 누적해 `position_shares`를 만든다. 가장 큰 비율이 `primary_position`.
   - 주 포지션 비율이 0.5 미만이면 "프리롤"로 표시하고 상위 2개 포지션을 함께 보여준다.
   - 선수 교체·위치 변경(예: 60분 이후 RB → RM)은 15분 구간별 `position_shares`로 감지한다 (v2 90분 처리 시).
4. **분석 반영**
   - 선수별 평균 위치, 간격, 라인 높이, 히트맵 등 모든 선수 단위 지표에 `primary_position`을 라벨로 붙인다 (`#2 RB 홍길동`).
   - 역할 슬롯 단위 지표(`teams.*.roles`)도 함께 제공한다. 트랙 ID가 자주 끊기는 중계 영상에서는 슬롯 단위가 더 안정적이다.
   - 사용자는 `RosterEditor`에서 포지션을 덮어쓸 수 있다(`position_override`). 덮어쓰면 지표는 재계산 API로 즉시 갱신된다.
5. **검증**
   - 합성 테스트: 알려진 포메이션(4-4-2, 4-3-3, 4-2-3-1, 3-5-2)으로 생성한 데이터에 무작위 가림(선수 30~50% 숨김)과 ±1.5m 잡음을 넣고, 포지션 정답률 ≥ 0.9.
   - FCY 패리티 테스트(`tests/fcy_parity/`): FCY `analysis.js`와 같은 입력을 넣어 슬롯 배정·라인 분할·등번호 결과가 일치하는지 확인.
   - 공개 데이터(Metrica, SkillCorner)는 실제 포지션 정보가 있으므로 Phase 0 게이트에서 주 포지션 정답률을 측정한다.

### 8.4 UI
- **TacticalBoard**: 영상 `currentTime`을 단일 시계로 삼아 동기화. 좌표는 프레임 사이 선형 보간, 렌더는 `requestAnimationFrame`. 보이지 않는 선수는 마지막 위치에 반투명 마커로 표시하고 1초 후 숨김.
  - 컨트롤: 재생/일시정지, `0.25x ~ 2.0x`, 스크러버, 구간 반복, 프레임 단위 이동(←/→).
  - 마커 라벨 모드: `등번호` / `포지션(RB, ST…)` / `이름`. 기본은 등번호, OCR 미확정 선수는 포지션 라벨.
- **포지션 표기 규칙 (전 화면 공통)**:
  - 작전판 마커, 지표 표, 차트 범례, 내보낸 MP4 등 모든 곳에서 포지션은 **영어 약어**(RB, ST…)로 표시한다.
  - 약어를 **클릭(모바일은 탭)하면** 작은 팝오버로 한국어 이름을 보여준다 (예: `RB` → "오른쪽 풀백"). 마우스를 올리면 같은 내용을 툴팁으로도 보여준다. 다시 클릭하거나 바깥을 누르면 닫힌다.
  - 팝오버에는 한국어 이름과 함께 그 선수의 포지션 점유율을 보여준다 (예: "오른쪽 풀백 · RB 78% / RM 15%").
  - 작전판(Konva) 마커는 캔버스이므로, 마커 클릭 시 화면 좌표에 HTML 팝오버를 띄운다.
  - 약어↔한국어 사전은 `shared/positions.json` 하나로 관리하고 백엔드(MP4 렌더)와 프론트가 같이 쓴다:

    | 약어 | 한국어 | 약어 | 한국어 |
    | :-- | :-- | :-- | :-- |
    | GK | 골키퍼 | LM / RM | 왼쪽 / 오른쪽 미드필더 |
    | LB / RB | 왼쪽 / 오른쪽 풀백 | LCM / CM / RCM | 왼쪽 중앙 / 중앙 / 오른쪽 중앙 미드필더 |
    | LWB / RWB | 왼쪽 / 오른쪽 윙백 | LDM / DM / RDM | 왼쪽 / 중앙 / 오른쪽 수비형 미드필더 |
    | LCB / CB / RCB | 왼쪽 / 중앙 / 오른쪽 센터백 | LAM / CAM / RAM | 왼쪽 / 중앙 / 오른쪽 공격형 미드필더 |
    | LW / RW | 왼쪽 / 오른쪽 윙어 | LST / ST / RST | 왼쪽 / 중앙 / 오른쪽 스트라이커 |

  - 스키마: `roles[].position`은 약어만 저장하고, 한국어는 사전에서 찾는다 (`position_ko` 필드는 편의용 사본).
  - 오버레이 토글: `[평균 포메이션(공격/수비)]`, `[포지션 라벨]`, `[라인 간격선 + 수치]`, `[공격 시 공 체류 히트맵]`, `[수비 시 상대 공 체류 히트맵]`, `[이동 궤적]`, `[가시성 표시]`.
- **VideoWorkspace (텔레스트레이션)**: 피치 좌표로 저장된 레이어를 프레임별 `H_inv`로 영상에 투영. 원근 텍스트, 발밑 링, 스포트라이트, 선수 간 실시간 거리선(m), 수비 블록 연결선, 다각형 구역 쉐이딩, 프리즈 프레임.
- **MP4 내보내기**: 프론트에서 그린 레이어 정의(JSON)를 백엔드가 OpenCV로 동일하게 다시 그려 FFmpeg로 인코딩한다. 프론트와 백엔드 렌더 결과 차이를 줄이기 위해 스타일 값은 `theme/tokens.ts`와 같은 값을 `render/styles.json`으로 공유.

---

## 9. 단계별 WBS & 검증 게이트

| 단계 | 목표 | 슬롯 | 완료 게이트 |
| :-- | :-- | :-- | :-- |
| **Phase 0: 계약 + 지표 엔진 + 포지션 인식 + 작전판 (CV 없이)** | 스키마 3종, 코드 자동 생성, 합성 데이터 생성기, `kloppy`로 Metrica/SkillCorner 공개 데이터 → `tracking_frame` 변환, 지표 엔진, **역할 배정·포지션 라벨링(FCY 이식)**, FCY 스타일 TacticalBoard 재생 | B (스키마·지표), A (작전판), C (테스트) | 합성 데이터에서 간격 오차 ≤ 0.1m, 구역 시간 오차 ≤ 0.1초, 소유권 상태 전이 테스트 통과. SkillCorner 데이터(부분 가시성)로 지표가 `null`/coverage를 올바르게 보고. 작전판이 공개 데이터를 25fps로 끊김 없이 재생. 포지션 정답률: 합성 ≥ 0.9, 공개 데이터 ≥ 0.8. FCY 패리티 테스트 통과 |
| **Phase 1: CV MVP (5분 클립)** | 업로드·유튜브 수집, 컷 감지, 반자동 호모그래피, 검출·추적·팀 분류, Parquet 저장, 영상-작전판 동기화 | A (CV·UI), B (API·잡) | 라벨링한 평가 클립 1개(5분) 기준: 키프레임 재투영 평균 오차 ≤ 1.5m, 선수 검출 재현율 ≥ 0.85, 공 검출(보간 포함) ≥ 0.6, 팀 분류 정확도 ≥ 0.95, 등번호 OCR(트랙 단위 투표 후) 정확도 ≥ 0.8·커버리지 측정, 주 포지션 정답률 ≥ 0.8. 번들 의존성 GPL/AGPL/NC 0개. 처리 시간·피크 RAM 실측 기록 |
| **Phase 2: 편집 + 텔레스트레이션 + 이어하기** | CalibrationTool, RosterEditor, 텔레스트레이션 레이어, MP4 내보내기, `project_state` 저장/복원, 재계산 API | A (UI), B (상태·재계산), C (성능) | 다른 폴더(다른 기기 시뮬레이션)에서 JSON만으로 복원 후 레이어·보정·병합이 동일 (스냅샷 테스트). 내보낸 MP4에서 레이어 위치가 프론트 렌더와 ±3px 이내 |
| **Phase 3: 90분 확장 + 패키징** | 청크 스트리밍 전 구간 적용, 전/후반·15분 필터, 자동 키포인트 호모그래피 플러그인, 구간별 포지션 변화 감지, Tauri + PyInstaller 빌드 | B + C + A | 90분 영상 처리 시 피크 RAM ≤ 2GB, 청크 경계에서 지표 결과가 단일 처리와 동일. 설치 파일 번들(가중치 포함)에 GPL/AGPL/NC 0개. Windows/macOS 빌드 스크립트 통과 |

CV 평가 데이터: 사용자가 준비한 5분 클립에 대해 30초마다 1프레임을 수동 라벨링(박스·팀·피치 4점)해 `tests/cv_eval/`에 둔다. 공개 학술 데이터셋을 쓸 경우 라이선스(비상업 제한 여부)를 확인 후 사용한다.

---

## 10. 리스크 & 열린 질문

| 리스크 | 영향 | 대응 |
| :-- | :-- | :-- |
| 중계 화면에 선수 일부만 보임 | 폭·라인 간격 과소 추정 | coverage 보고, 최소 인원 조건, 광각 장면 위주 분석 안내 |
| 공 검출 실패·공중볼 | 소유권·구역 시간 오차 | 보간, airborne 제외, 수동 소유권 보정 UI(Phase 2 후보) |
| 등번호가 화면에 거의 안 보임 | 번호 미확정 선수 다수 | 포지션 라벨을 기본 식별자로, 번호는 확보되는 대로 부착 |
| 허용 라이선스 검출기의 정확도·속도가 YOLO11보다 낮을 수 있음 | CV 품질 | Phase 1 초기에 RT-DETR/YOLOX 벤치마크, ONNX 양자화 |
| `yt-dlp` 차단·변경 | 수집 실패 | 업데이트 버튼, 로컬 업로드 경로 |
| 축구 특화 가중치 확보 | 검출 품질 | Phase 1 초기에 데이터셋·라이선스 확정, 없으면 COCO 폴백 + 수동 보정 |
| CPU만 있는 PC | 처리 시간 증가 | 샘플링 fps·모델 크기(n/s) 설정, 예상 시간 사전 표시 |

결정 완료 (2026-12-07):
1. 배포 계획 있음 → 허용 라이선스 스택 기본 (3.2).
2. 등번호 자동 인식 필요, 단 **평균 위치 기반 포지션 자동 인식이 더 중요** (8.3).
3. FCY 레퍼런스 = `https://leeandlee0713.github.io/FCY/` (3.9).
4. 무료 배포 (3.2).
5. 포지션은 영어 약어 표시, 클릭 시 한국어 (8.4).

---

## 11. 즉시 실행 명령 (Copy & Run)

```text
[ANTIGRAVITY ORCHESTRA 실행 지시 v2.1]
루트의 SPEC.md(v2)를 읽고 다음 순서로 시작하라. 각 WU 종료마다 커밋하고 HANDOFF.md를 갱신하라.

1. [슬롯 B] tactix-studio/ 골격, shared/schemas/ 3종(JSON Schema 2020-12), 코드 생성 스크립트(scripts/gen_types.sh),
   HANDOFF.md(작업 큐 포함), THIRD_PARTY.md, config/analytics.yaml, 라이선스 검사 스크립트(scripts/check_licenses.sh)를 만들어라.
   게이트: 계약 테스트(tests/contract) 통과.

2. Phase 0 병렬 착수:
   - [슬롯 B] tests/fixtures/synthetic 생성기 → analytics/(frames, possession, roles, formation, spacing, zones) → pytest.
     roles.py와 formation.py는 FCY js/analysis.js의 assignRoles·splitLines를 이식하고 fcy_parity 테스트를 작성하라.
     그다음 kloppy 기반 공개 트래킹 데이터 변환기와 FastAPI 골격(main.py, api/, jobs/)을 작성하라.
   - [슬롯 A] frontend 골격(Vite+TS+Tailwind+Konva+Zustand), SPEC 3.9 토큰으로 theme/tokens.ts 작성,
     FCY js/board.js 스타일(세로형 피치, 글로우 마커)로 TacticalBoard.tsx가 변환된 공개 데이터를 재생하도록 구현.
   - [슬롯 C] 합성 데이터 오차 게이트와 vitest 렌더 테스트, 지표 엔진 벤치마크를 작성하라.

3. Phase 0 게이트 통과 후 Phase 1(CV)을 슬롯 A 주도로 시작하라.
   CV 평가 클립 라벨링이 필요하면 사용자에게 요청하고, 그동안 반자동 호모그래피 UI부터 진행하라.

4. 같은 게이트가 3회 수정 후에도 실패하면 HANDOFF.md의 [미해결 이슈]에 기록하고 다른 슬롯에 인계하라.
```
