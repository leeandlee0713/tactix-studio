# HANDOFF.md — TactiX Studio

기준 문서: [SPEC.md](./SPEC.md) (v2.2)

## [작업 큐]
- [x] **WU-0**: 저장소 골격, JSON Schema 3종, 타입 코드 생성기(`scripts/gen_types.{ps1,sh}`), 라이선스 검사기(`scripts/check_licenses.{ps1,sh}`), 계약 테스트(`tests/contract/`)
- [x] **WU-1**: 합성 데이터 생성기(`tests/fixtures/synthetic/generator.py`), Analytics 엔진(`frames`, `possession`, `formation`, `roles`, `spacing`, `zones`, `engine`), FCY 패리티 테스트(`tests/fcy_parity/`)
- [x] **WU-2**: Parquet/Project 저장소(`storage/`), `kloppy` 공개 데이터 변환기(`ingest/kloppy_converter.py`), FastAPI 백엔드 & 잡 매니저(`api/`, `jobs/`)
- [x] **WU-3**: CV 파이프라인 MVP(`ingest/`, `vision/`: 컷 감지, 호모그래피, RT-DETR/YOLOX ONNX 어댑터 + OpenCV 폴백, ByteTrack, 팀 분류, PARSeq OCR 투표, ID 해석) & 텔레스트레이션 MP4 내보내기(`render/video_exporter.py`)
- [x] **WU-4**: Frontend Studio (`frontend/`: React 18 + TS + Tailwind + Konva `TacticalBoard`, `VideoWorkspace`, `MetricsPanel`, `TimelineEditor`, `CalibrationTool`, `RosterEditor`, `PositionBadge`)
- [x] **WU-5**: Phase 3 90분 스트리밍 벤치마크(`tests/unit/test_perf_90min.py`), Tauri/PyInstaller 패키징 스캐폴드(`tactix_backend.spec`, `tauri.conf.json`, `scripts/build_{windows,macos}`), 전체 라이선스 게이트 & `THIRD_PARTY.md`
- [x] **WU-6**: 방송 카메라 모델(팬·틸트·줌 추정)로 위치 계산 교체(브라우저 `engine/camera.ts`·`engine/visionCore.ts`, 서버 `vision/broadcast_camera.py`), 폴백 검출기 흰 유니폼 분할 수정, 원클릭 서버 설치(`scripts/setup_backend.ps1`, `start_backend.{bat,ps1,sh}`), unslop 디자인·용어 정리, 가로 작전판 기본

- [x] **WU-7**: 무료 전술 리포트 파이프라인. `scripts/analyze_local.py`(유튜브/MP4 → `raw_analysis.json`, 로컬·Colab), `backend/app/report/`(국면·구역 태깅, 13종 평균 배치, 8개 포메이션 헝가리안 매칭, 8~12초 에피소드 군집), LLM 템플릿·병합·검증(`scripts/llm_prompt_template.md`, `validate_report.py`), 프론트 [전술 리포트 뷰어] 탭(`src/report/`, `#report`), 스키마 `shared/schemas/tactix_report.schema.json`, 안내 `docs/LOCAL_REPORT.md`

## [완료된 WU]
- **WU-0 ~ WU-5 전체 구현 및 자동화 검증 게이트 통과 완료 (2026-12-08)**

## [통과한 테스트 명령과 결과]
1. **타입 코드 생성 (`scripts/gen_types.ps1`)**:
   - Python Pydantic v2 모델 3종(`backend/app/models/{tracking_frame,tactical_metrics,project_state}.py`) 및 TypeScript 타입 3종(`frontend/src/types/{tracking_frame,tactical_metrics,project_state}.ts`) 생성 완료.
2. **백엔드 전체 테스트 (`backend\.venv\Scripts\python.exe -m pytest -v -s --tb=short`)**:
   - **20 / 20 PASSED** (88.38초)
   - 계약 테스트 3건 (`tests/contract/test_schemas.py`) 통과
   - FCY 패리티 테스트 (`tests/fcy_parity/test_fcy_parity.py`) 통과
   - 합성 데이터 정확도(간격 ≤0.1m, 구역 ≤0.1s, `ltr`/`rtl`, 35% 가림 + ±1.5m 잡음에서 4-4-2/4-3-3/4-2-3-1/3-5-2 포지션 인식 ≥90%, 부분 가시성 `null`/coverage, 청크 스트리밍 동등성, 15분 구간 포지션 변화) 6건 통과
   - FastAPI 엔드포인트·MIME 검증·재계산·다른 폴더 `project_state.json` 복원·MP4 내보내기 2건 통과
   - `kloppy` 변환기 (완전/부분 가시성) 1건 통과
   - Vision 파이프라인(컷 감지, 호모그래피 오차 ≤1.5m & `needs_calibration`, 팀 분류 ≥95%, 공 점프 제거/보간, OCR 중복 충돌 해결, 텔레스트레이션 ±3px 내보내기) 6건 통과
   - **90분(5,400초, 54,000프레임) 스트리밍 메모리 벤치마크**: 피크 RSS **276.4 MB** (`< 2,048 MB` 게이트 통과)
3. **프론트엔드 검증 (`frontend/`에서 `npm.cmd run typecheck`, `npm.cmd run test`, `npm.cmd run build`)**:
   - `tsc --noEmit`: 통과 (오류 0건)
   - `vitest run`: **7 / 7 PASSED** (`src/__tests__/board.test.tsx` 4건 + `src/__tests__/engine.test.ts` 3건 — 서버 없는 브라우저 단독 TS 분석 엔진·4점 호모그래피 재투영·Zustand 재계산·고스트 마커·한국어 팝오버)
   - `vite build`: 프로덕션 정적 번들 빌드 완료 (`dist/assets/index-D0wdWYAy.js`, 518.56 kB, `base: './'`)
   - **단독 웹사이트 배포 준비**: `.github/workflows/deploy-pages.yml` 및 `scripts/open_web.ps1` 추가 완료 (`https://leeandlee0713.github.io/tactix-studio/` 정적 GitHub Pages 배포 즉시 가능, `설정` 모달에서 선택적 로컬 백엔드 URL 연결 지원)
4. **라이선스 준수 게이트 (`scripts/check_licenses.ps1`)**:
   - Python 93개 패키지 및 Frontend 전체 패키지 검사 결과 **런타임 번들 내 GPL/AGPL/NC 0개** 확인.

5. **WU-6 방송 카메라 모델 (2026-12-08)**:
   - 합성 중계 클립(`tests/fixtures/synthetic/broadcast_video.py`, 카메라가 공을 따라 팬·줌): 기존 "화면 전체 = 경기장 전체" 방식 위치 오차 중앙값 약 27m → 브라우저 엔진 약 1~2m, 서버 파이프라인 0.8m(클립1)·1.9m(클립2, 다른 카메라 위치)
   - 백엔드 `pytest --ignore=tests/unit/test_perf_90min.py`: 22 passed (신규 `test_broadcast_camera.py` 3건 포함)
   - 프론트 `typecheck`·`vitest`(8건, 가로 작전판 좌표 테스트 추가)·`build` 통과

6. **WU-7 전술 리포트 (2026-12-09)**:
   - 백엔드 `pytest --ignore=tests/unit/test_perf_90min.py`: 60 passed (신규 `test_report.py` 16건: 8개 포메이션 매칭, 국면별 배치 3-2-5/4-1-4-1, 9개 패턴 카테고리, 숫자 변조 검출)
   - 프론트 typecheck·vitest 26건·build 통과, e2e `report_viewer.cjs` 14건·`v3_demo.cjs` 통과
   - 실영상: TEST.mp4(전술캠 113초) 약 79초에 끝까지 동작. 중계 클립(308초)은 기존 중계 파이프라인의 카메라 보정이 코너 일부(시야 약 407 m²)로 계산돼 위치가 틀림 → 리포트 meta.notes와 CLI에 "주의" 경고로 표시

## [다음 WU / 사용자 후속 작업]
- **중계 카메라 보정 실패 개선**: 실제 중계 클립에서 시야가 경기장 일부로만 잡히는 문제(`app.broadcast` 카메라 정합). 리포트는 경고만 표시함.
- **실제 중계 영상으로 카메라 모델 검증**: 합성 클립만으로 검증됨. 실영상(조명·광고판·그림자)에서 터치라인 검출률(`analysisSummary.touchlineRatio`)이 낮으면 "위치 맞추기" 4점 보정으로 보완.
- **실제 중계 영상 CV 평가 (SPEC 9 Phase 1)**: `backend/tests/cv_eval/`에 사용자가 준비한 5분 평가 클립과 30초 간격 수동 라벨(박스·팀·피치 4점)을 배치하면 실영상 재투영 오차·재현율·OCR 커버리지 측정을 바로 수행할 수 있습니다.
- **커스텀 ONNX 가중치 사용 시 Windows 참고**: 현재 호스트에 `C:\Windows\System32\vcruntime140_1.dll`이 없어 `onnxruntime` CAPI 로드 시 Microsoft Visual C++ 2015–2022 Redistributable (x64) 설치가 필요합니다(가중치 파일이 없는 기본 상태에서는 OpenCV 폴백으로 정상 동작).

## [결정 로그]
- **2026-12-08 (WU-0)**: Windows PowerShell 환경에서 MinGit(`~/tools/mingit/cmd/git.exe`), Python 3.12 venv(`backend/.venv`), `npm.cmd` 사용. `ultralytics`·`boxmot` 배제, Apache-2.0/MIT/BSD 스택 유지.
- **2026-12-08 (WU-1)**: FCY `js_analysis.js`는 `x=폭(0..68), y=길이(0..105)`를 사용하므로 `roles.py`/`formation.py`에서 SPEC 좌표계(`x=길이(0..105), y=폭(0..68)`)로 정확히 매핑하고 `test_fcy_parity.py`로 검증.
- **2026-12-08 (WU-4)**: Vitest `jsdom` 환경에서 `konva`의 Node 전용 `canvas` 바인딩 로드를 피하기 위해 `src/testSetup.ts`에 `react-konva` 목킹 적용(실제 프로덕션 빌드는 원본 `konva`/`react-konva` 사용).
- **2026-12-08 (WU-5)**: `compute_metrics_from_chunks`의 프레임별 플레이어 조회를 NumPy 정렬+슬라이싱으로 벡터화하여 90분(54,000프레임) 스트리밍 메모리 RSS를 276.4 MB로 유지.
- **2026-12-08 (WU-6)**: 기존 기본값은 영상 프레임 전체를 105x68 경기장 전체에 고정 매핑해 카메라가 움직이면 선수 전체가 미끄러지는 문제. 중계 메인 카메라(터치라인 뒤 고정 위치, 프레임마다 팬·틸트·줌)를 모델링: 먼 쪽 터치라인 RANSAC → 팬·틸트, 선수 키(1.65m) → 줌, 경기장 라인 정합 비용으로 카메라 위치 격자 탐색, 터치라인이 없거나 라인 정합이 나쁜 프레임(코너 근처 골라인 오인)은 잔디 질감 블록 매칭 이동량으로 채움. 클로즈업·리플레이 프레임은 위치를 만들지 않고 제외. 사용자 4점 보정은 카메라 회전으로 모든 프레임에 전파.
- **2026-12-08 (WU-6)**: 폴백 검출기가 흰 라인을 지우려고 흰 픽셀 전체를 제거해 흰 상·하의 선수가 쪼개짐 → 양쪽이 잔디인 얇은 흰 선만 제거하고 위아래 조각을 병합.
- **2026-12-08 (WU-6)**: 디자인은 그래파이트 무채색 + 민트 강조(#62d6a8) 하나, 팀색 홈 #22e1ff / 원정 #ff5d8f(글로우 없음), 잔디 작전판이 유일한 "색 있는 순간". 글꼴은 Pretendard(OFL, npm 번들 — CDN 의존 제거).
