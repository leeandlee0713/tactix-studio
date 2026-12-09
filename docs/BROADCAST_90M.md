# 90분 일반 중계화면 분석

일반 TV 중계(카메라 팬·줌, 클로즈업, 리플레이, 로우 앵글, 자막·스코어보드, 화면 밖 선수)를 90분 단위로 분석해
2D 작전판·지표에 올리는 기능입니다. 짧은 클립(10~45초)은 지금처럼 브라우저에서, 90분 중계는 분석 서버에서 돌고
5분 단위 청크로 나눠 앞부분부터 바로 재생됩니다.

## 원칙

- **관측과 추론을 섞지 않음.** 모든 선수·공 위치에 `status: "observed" | "inferred"`와 `confidence`(0~1)가 붙고,
  작전판에서 추론 선수는 40~50% 투명도 + 점선 테두리로 그려집니다. `[화면 밖 추론 선수 표시 ON/OFF]`로 끌 수 있어요.
- **전술 화면만 분석.** `MAIN_WIDE`(전술 카메라)만 추적·좌표 변환에 쓰고, 클로즈업·리플레이·로우 앵글·기타는
  `non_tactical_segments`로 기록합니다. 그 구간에서는 작전판이 직전 전술 위치를 유지합니다.
- **중계화면 이동거리·스프린트는 참고용.** 기본으로 꺼져 있고 "중계화면 추정치(참고용)"로 표시합니다.

## 데이터 계약 (`tactix.broadcast/1`)

- 스키마: `shared/schemas/broadcast_chunk.schema.json` (청크 + `$defs/Meta`)
- 포메이션 슬롯: `shared/formation_slots.json` (브라우저·서버 공용, 4-3-3 / 4-2-3-1 / 3-4-2-1 / 4-4-2 / 3-5-2)
- 서버 저장 위치: `data/projects/<project_id>/broadcast/meta.json`, `chunk_0000.json.gz` …

## API

| 요청 | 설명 |
| --- | --- |
| `POST /api/jobs/analyze` | multipart. `file` 또는 `youtube_url`, `mode`(`broadcast_90m`/`tactical_cam`), `sample_fps`(1~10, 기본 5), `chunk_sec`(기본 300), `home_formation`, `away_formation`, `second_half_start`(초, 선택) |
| `GET /api/jobs/{id}/status` | 단계, 진행률, `eta_sec`, `chunks_ready`, `completed_chunks` |
| `GET /api/jobs/{id}/meta` | 길이, 전·후반, 샷 구간, 비전술 구간, 팀 색·포메이션, 주요 장면, 요약(전술 화면 비율·관측률·화면 정합 신뢰도) |
| `GET /api/jobs/{id}/chunks/{idx}` | 청크 JSON(gzip 그대로 전송). 아직 분석 중이면 `425` |
| `DELETE /api/jobs/{id}` | 취소 |

## 서버 파이프라인 (`backend/app/broadcast/`)

1. `decode.py` FFmpeg로 5fps 샘플링(없으면 OpenCV)
2. `overlay_mask.py` 전술 화면에서 움직이지 않는 상단 20%·하단 25% 비잔디 영역 = 스코어보드·자막 → 그 위 검출 제거, 시야에서 제외
3. `shots.py` 컷 검출 + 샷 분류(잔디 비율, 잔디 시작 높이, 서 있는 사람 높이, 로고 와이프) → `MAIN_WIDE`/`CLOSEUP`/`LOW_ANGLE`/`REPLAY`/`OTHER`
4. 기존 방송 카메라 모델(터치라인·선수 키) → `smoothing.py` 신뢰도 가중 양방향 EMA + 튀는 프레임 제거 → `homography_confidence`
5. `fov.py` 화면 테두리를 경기장으로 투영한 시야 다각형(4점)
6. 검출(RT-DETR, 모델 없으면 OpenCV 대체) + ByteTrack(샷마다 초기화) → `reid.py` HOME/AWAY/GK_HOME/GK_AWAY/REF, 포메이션 슬롯 재식별(외형 임베딩·등번호 OCR 훅)
7. `imputation.py` 화면 밖 선수: 슬롯 기준점 → 보이는 선수·공 위치로 블록(중심·폭) 릿지 피팅 → 마지막 본 위치와 혼합 → 시야 밖으로 밀어냄 → 경기장 안으로 제한. `Imputer` 프로토콜로 GNN/Transformer 교체 가능
8. `chunks.py` 5분마다 `chunk_XXXX.json.gz` 저장, `meta.json`의 `chunks_ready` 갱신

## 실행 (로컬)

```bash
# 1) 서버 (Windows는 scripts\start_backend.bat 더블클릭)
scripts/start_backend.sh            # http://127.0.0.1:8000

# 2) 웹 (개발)
cd frontend && npm install && npm run dev   # http://127.0.0.1:5173
#   → 상단 "90분 중계화면" 선택 → 영상 올리기 (또는 유튜브 링크 → "경기 전체 분석")
```

서버 없이 파일만 분석해 청크를 만들려면:

```bash
cd backend
.venv/bin/python -m app.broadcast.cli "TEST_중계화면.mp4" out --fps 5 --home 4-3-3 --away 4-2-3-1
#   Windows: .venv\Scripts\python -m app.broadcast.cli "TEST_중계화면.mp4" out
```

API로 직접:

```bash
curl -F "file=@TEST_중계화면.mp4" -F mode=broadcast_90m -F sample_fps=5 \
     -F home_formation=4-3-3 -F away_formation=4-2-3-1 http://127.0.0.1:8000/api/jobs/analyze
curl http://127.0.0.1:8000/api/jobs/<job_id>/status
curl http://127.0.0.1:8000/api/jobs/<job_id>/meta
curl --compressed http://127.0.0.1:8000/api/jobs/<job_id>/chunks/0
```

## 검증

```bash
# 백엔드 단위·API 테스트
cd backend && .venv/bin/python -m pytest -q tests/unit/test_broadcast.py

# 편집된 합성 중계(와이드 → 클로즈업 → 와이프 → 슬로 리플레이 → 와이드, 스코어보드 포함)와 정답 만들기
.venv/bin/python -m tests.fixtures.synthetic.broadcast_match /tmp/TEST_중계화면.mp4 /tmp/truth.json

# 프론트 단위 테스트 + 서버 없는 예시 경기 E2E + 서버 연동 E2E
cd frontend && npx vitest run
npx vite --port 5173 &   node e2e/broadcast_90m.cjs
node e2e/broadcast_server.cjs /tmp/TEST_중계화면.mp4   # 서버가 127.0.0.1:8000에 떠 있어야 함
```

합성 중계 기준 결과(2026-12-09): 샷 4개 모두 정답, 스코어보드 마스크 학습됨, 관측 선수 위치 오차 중앙값 0.93m(90% 3.0m),
팀 구분 95%, 추론 선수와 실제 같은 팀 선수까지 거리 중앙값 4.8m. 처리 속도는 CPU에서 실제 길이의 약 0.6배
(90분 ≈ 55분, ONNX 검출 모델·GPU가 있으면 더 빠름).

## 한계

- 샷 분류는 규칙 기반이라 방송사 그래픽·카메라 배치가 특이하면 틀릴 수 있어요(`classify_shots`를 학습 모델로 교체 가능).
- 우리팀/상대팀은 셔츠 색 군집 순서로 정해져요. 바뀌었으면 작전판 팀 버튼으로 보면 되고, 요청 시 `home_key`로 지정할 수 있어요.
- 추론 위치는 포메이션·공 위치·마지막으로 본 위치에서 나온 추정이에요. 개별 선수 움직임 분석에는 관측 선수만 쓰세요.
