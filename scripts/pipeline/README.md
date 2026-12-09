# 유튜브 중계영상 → 무인 팀 분석 파이프라인 (CPU 전용 · 0원)

유튜브 링크 1~5개만 넣고 밤새 돌리면, 아침에 Claude Code 한 줄로 코치진 리포트가 나옵니다.
GPU·유료 API·라인업 입력·팀 색 설정이 필요 없습니다.

```
run_overnight.py ─┬─ 01_ingest_and_track_cpu.py  (경기마다: 다운로드 → 샷 필터 → ONNX 트래킹 → 2D 좌표, 5분 체크포인트)
                  └─ 02_aggregate_and_strips.py  (전 경기 통합: 7개 지표 + 검수용 스트립 이미지 + 리그 기준 누적)
Claude Code  ──── @scripts/pipeline/03_claude_verify_prompt.md  (이미지 검수·오탐 제거 → output/tactix_report.json + team_briefing.md)
```

## 1. 설치 (최초 1회)

```bash
python -m pip install -r scripts/pipeline/requirements_cpu.txt
# Linux만: 먼저 CPU용 PyTorch를 받으면 CUDA 패키지(수 GB)를 피할 수 있어요
#   python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
```
- Python 3.10~3.13. ffmpeg는 `imageio-ffmpeg`가 함께 설치하므로 따로 깔 필요 없음.
- 첫 실행 때 `yolov8n.pt`를 받아 `scripts/pipeline/models/yolov8n_960.onnx`로 자동 변환합니다(1회, 약 1분).

## 2. 30초 드라이런 (CPU에서 끝까지 도는지 확인, 약 4~6분)

```bash
python scripts/pipeline/run_overnight.py "https://youtu.be/영상ID" --test-seconds 30
```
`work/match_raw_<id>_t30.json`, `work/aggregated_raw.json`, `work/strips/*.jpg`가 생기면 성공입니다.
드라이런 수치는 리그 기준(`data/league_baseline.json`)에 누적되지 않습니다.

## 3. 야간 배치

```bash
python scripts/pipeline/run_overnight.py "URL1" "URL2" "URL3"
python scripts/pipeline/run_overnight.py --urls-file urls.txt          # 한 줄에 하나, # 주석 가능
python scripts/pipeline/run_overnight.py "URL1" --focus-team "토트넘"   # 분석팀 이름을 직접 지정할 때
```
- 소요 시간: 4코어 노트북 기준 영상 1분당 약 3~4분(90분 경기 ≈ 5~6시간). Windows에서는 실행 중 절전 진입을 막습니다.
- 중간에 꺼져도 같은 명령을 다시 실행하면 끝난 5분 청크는 건너뜁니다(`work/checkpoints/`).
- 한 경기가 실패해도 `work/logs/`에 남기고 다음 경기로 넘어갑니다.
- 유튜브가 봇 차단을 하면 자동으로 `--cookies-from-browser chrome`으로 다시 시도합니다(크롬에서 유튜브 로그인 상태면 통과).
- 로컬 MP4 경로를 URL 자리에 넣어도 됩니다.
- 라이브 다시보기처럼 경기 전·후 화면이 긴 영상은 경기 구간만 지정하면 시간이 크게 줄어듭니다:
  `python scripts/pipeline/run_overnight.py "URL" --start 12:30 --end 2:05:00 --focus-team "충남신평고"`
  (`--urls-file`에서는 한 줄에 `URL 시작 끝`). 더 빨리 끝내려면 `--fps 2`.
- 전·후반을 따로 적으면(같은 URL 두 줄) 두 구간을 합쳐 한 경기로 집계하고, 경기 중 다시 보여 주는 하이라이트(같은 장면 반복)는 자동으로 빠집니다.
- 알고 있으면 넣으세요: `--final-score 2-1`(홈-원정, 골 탐지 상한), `--lineup lineup.json`(선발 명단: 등번호를 못 읽은 선수를 위치로 이름 추정).

## 4. 아침: Claude Code로 마무리

저장소 폴더에서 Claude Code를 열고 한 줄 입력:
```
@scripts/pipeline/03_claude_verify_prompt.md
```
Claude가 팀 색 확인 → 드리블·경합·등번호·골 스트립 검수 → 10개 항목을 채워
`output/tactix_report.json`과 `output/team_briefing.md`를 만듭니다.

## 출력 파일

| 파일 | 내용 |
|---|---|
| `work/match_raw_<id>.json` | 경기별 프레임 좌표(0~100), 시야 다각형, 트랙(유니폼 임베딩·등번호 투표), 스코어보드 OCR, 관중 소리 |
| `work/aggregated_raw.json` | 1) 공격·수비 시 3×5 구역 공 점유 % 2) 4국면+6셀 평균 배치·근사 포메이션 3) 국면별 반복 패턴 Top n 4) 득점/실점 5) 템포 백분위 6) 공격 핵심 선수 7) 드리블·경합 후보 |
| `work/strips/` | `pattern_*`, `goal_*`(6컷), `dribble_*`, `duel_*`, `player_slot_*`, `team_id_check_*` |
| `work/team_map.json` | 경기별 분석팀 색(HOME/AWAY). 틀리면 고치고 02만 다시 실행 |
| `data/league_baseline.json` | 템포 비교 기준(초기 상수 + 경기마다 자동 누적) |

## 알려진 한계 (리포트에도 표시됨)
- TV 중계는 한 화면에 10~18명만 보입니다. 평균 배치는 보이는 선수의 역할 정렬 결과이고, 16명 이상 프레임이 부족하면 12명으로 완화합니다.
- 경기장 정합은 "메인 카메라는 하프라인 뒤쪽 고정" 모델(팬·틸트·줌) + 라인 RANSAC입니다. 골대 뒤·고공 카메라·클로즈업·리플레이는 자동 제외됩니다.
- 공은 YOLOv8n의 'sports ball' 클래스라 공중볼·원거리 공을 자주 놓칩니다 → 소유·패스·템포는 추정치입니다.
- 등번호 OCR은 선수가 크고 선명할 때만 시도합니다. 신뢰도 0.7 미만은 포지션 슬롯으로 부르고 크롭 이미지를 Claude가 확인합니다.
- `ultralytics`는 AGPL-3.0입니다. 이 스크립트는 내 PC에서만 실행하고 앱 번들에는 넣지 않습니다.
