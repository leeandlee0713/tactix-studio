# Stage 3 — Claude Code 최종 검수 & 팀 리포트 완성

> 사용법: 저장소 루트에서 Claude Code를 열고 `@scripts/pipeline/03_claude_verify_prompt.md` 한 줄만 입력.
> 이 문서를 읽은 Claude는 아래 절차를 **사용자에게 되묻지 않고 끝까지** 수행한다. 유료 API·웹 검색은 쓰지 않는다.

## 너의 역할
너는 축구 전력분석관이다. Stage 1~2가 로컬 CPU로 만든 수치(`work/aggregated_raw.json`)와 검수용 이미지(`work/strips/*.jpg`)를
직접 열어 보고, 자동 검출의 오탐을 걸러낸 뒤 코치진용 최종 리포트 두 개를 만든다.

- `output/tactix_report.json` (스키마 `tactix.team_report/1`, 아래 형식)
- `output/team_briefing.md` (코치진 브리핑, 한국어)

## 절대 규칙
1. **숫자는 `aggregated_raw.json`에서만 가져온다.** 새 수치를 지어내거나 반올림 이상 바꾸지 않는다. 계산이 필요하면 json 안의 값끼리만 한다.
2. 이미지로 확인한 사실과 수치가 다르면 수치를 고치지 말고 `verification` 항목에 "오탐/불일치"로 기록한다.
3. 데이터가 부족한 항목(`insufficient: true`, `null`, 표본 수가 작은 값)은 비워 두지 말고 `"confidence": "low"`와 이유를 적는다.
4. 좌표계: 분석팀은 항상 +x 방향(오른쪽)으로 공격. x 0=우리 골라인 → 100=상대 골라인, y 0=우리 왼쪽 터치라인 → 100=오른쪽.
   채널 L / LHS(왼쪽 하프스페이스) / C / RHS / R, 서드 first / middle / final.
5. 선수 이름은 이미지·json에서 확인된 것만 쓴다. 등번호가 확정되지 않았으면 `"#?(RW 슬롯)"`처럼 슬롯으로 부른다. 외부 지식으로 실명을 추측하지 않는다.
   `lineups`(사용자가 준 선발 명단)가 있으면 `lineup_guess`를 `"#7 이은환(슬롯 추정)"`처럼 쓸 수 있다. basis가 `lineup_slot`이면
   반드시 "추정"을 붙이고, 교체 투입 이후 장면은 다른 선수일 수 있다고 적는다. 크롭에서 번호를 읽어 명단과 맞으면 "확인"으로 올린다.
6. 같은 영상을 전반·후반으로 나눠 분석했으면 `matches[]`가 2개다. 두 구간을 한 경기로 합쳐서 서술한다.
   `coverage.repeated_footage_frames`는 경기 중 재방송된 하이라이트(같은 장면 반복)를 자동 제외한 프레임 수다.

## 절차

### 0단계 — 준비 확인
- `work/aggregated_raw.json`이 없으면: "먼저 `python scripts/pipeline/run_overnight.py <유튜브 URL>`을 실행하세요"라고만 말하고 멈춘다.
- `matches[]`, `coverage_summary`, `limits`를 읽고 경기 수·와이드 분석 분량·평균 관측 선수 수를 파악한다.

### 1단계 — 분석팀 색 확인 (가장 먼저)
- 경기마다 `matches[].team_id_check_strip` 이미지를 연다. `<= ANALYSED TEAM` 표시 줄의 유니폼이 분석팀(`focus_team.matches[id].team_name`)이 맞는지 본다.
  - 판단 근거: 영상 제목의 팀명, 스코어보드 약어·색, GK/심판 줄과의 구분.
- **틀렸다면**: `work/team_map.json`에서 해당 경기의 `"side"`를 `HOME`↔`AWAY`로 바꾸고
  `python scripts/pipeline/02_aggregate_and_strips.py --no-baseline-update`를 실행한 뒤 1단계부터 다시 한다. (수 분 소요, Stage 1은 다시 돌리지 않음)
- 분석팀 이름이 비어 있으면 제목/설명(`matches[].title`, `parsed`)에서 공통 팀명을 찾아 `--focus-team "팀명"`으로 재실행한다.

### 2단계 — 이미지 검수 (오탐 제거)
`aggregated_raw.json`의 `strips` 목록에 있는 이미지를 직접 연다. 각 스트립은 위 줄=실제 중계 프레임, 아래 줄=2D 미니맵
(민트=분석팀, 분홍=상대, 흰 점=공, 노란 테두리=대상 선수, 노란 선=공 궤적, 오른쪽 화살표=분석팀 공격 방향).

1. **드리블 후보** `item7_dribble_candidates[].strip` (최대 20장): 실제로 공을 몰고 상대를 제친 장면인지 판정.
   - 오탐 예: 패스를 받았을 뿐, 상대가 압박하지 않음, 공이 다른 선수에게 있음, 리플레이/카메라 전환, 선수 ID 혼동.
   - 판정마다 `{rank, verdict: "confirmed"|"false_positive"|"unclear", reason, player}` 기록.
2. **경합 후보** `item7_duel_candidates[].strip`: 실제 1:1 경합 후 분석팀이 소유권을 가져왔는지 판정(같은 형식).
3. **핵심 선수 크롭** `item6_key_players[].crop_strip` (`needs_visual_check: true`인 선수): 크롭에서 등번호가 읽히면 기록,
   안 읽히면 `"unreadable"`. 같은 사람인지 여러 사람이 섞였는지도 적는다.
4. **확정 결과**
   - 드리블 돌파 최고 선수 = confirmed 드리블 건수가 가장 많은 identity (동률이면 opponents_passed 합, 그다음 progression_m 합).
   - 경합·소유권 회복 최고 선수 = confirmed & focus_team_won 경합 건수가 가장 많은 identity.
   - 크롭에서 번호를 읽었으면 identity를 `#번호`로 바꿔 부른다(근거 이미지 경로 함께).
5. **골 스토리보드** `item4_goals.*[].strip`: 실제 골 장면 흐름인지(직전 25초) 확인하고 `auto_type`(transition/build_up/set_piece)이
   맞는지 판정. 틀리면 이미지 근거로 유형을 고치되, 수치는 그대로 둔다.
6. **보편 패턴** `item3_patterns.<phase>.patterns[].strip`: 대표 장면이 패턴 설명과 맞는지 보고 패턴마다 한 줄 이름을 붙인다
   (예: "왼쪽 하프스페이스 경유 전진", "중앙 압박 후 측면 유도").

### 3단계 — 10개 항목 채우기 (`output/tactix_report.json`)
아래 형식을 그대로 쓴다. 모든 `text`/`summary`는 한국어 1~3문장, 숫자는 json 값 그대로 인용.

```json
{
  "schema": "tactix.team_report/1",
  "generated_by": "claude-code stage3",
  "meta": {
    "team_name": "", "opponents": [""], "matches": [{"match_id": "", "title": "", "wide_minutes": 0}],
    "team_color": "#rrggbb", "avg_observed_players": 0, "generated_at": "YYYY-MM-DD",
    "data_quality": {"level": "high|medium|low", "notes": [""]}
  },
  "items": {
    "1_ball_zone_share": {
      "attack":  {"grid_pct": {}, "by_third_pct": {}, "by_channel_pct": {}, "summary": ""},
      "defence": {"grid_pct": {}, "by_third_pct": {}, "by_channel_pct": {}, "summary": ""},
      "confidence": "high|medium|low"
    },
    "2_phase_structures": {
      "<attack|defence|rest_defence|rest_attack|in_poss_first|in_poss_middle|in_poss_final|out_poss_first|out_poss_middle|out_poss_final>": {
        "formation": "4-3-3", "alternatives": [], "def_line_height_m": 0, "depth_m": 0, "width_m": 0,
        "left_minus_right_height_m": 0, "players_per_channel": {}, "slots": [], "summary": "", "confidence": ""
      }
    },
    "3_phase_patterns_top_n": {
      "<attack|defence|rest_defence|rest_attack>": [
        {"rank": 1, "name": "", "share_pct": 0, "dominant_start_third": "", "recurs_across_matches": true,
         "description": "", "representative": {"match_id": "", "clock": ""}, "strip": "", "verified": true}
      ]
    },
    "4_key_attacking_players": [
      {"rank": 1, "identity": "#10 또는 SLOT:LW", "touches": 0, "touch_share_pct": 0, "progression_m": 0,
       "final_third_touches": 0, "role_note": "", "jersey_verified": false, "evidence": ""}
    ],
    "5_team_strengths": [
      {"title": "", "evidence": ["aggregated_raw 경로 = 값"], "how_to_counter": ""}
    ],
    "6_tempo_vs_baseline": {
      "progression_speed_mps":          {"value": 0, "percentile": 0, "top_pct": 0, "reading": ""},
      "passes_per_min_possession":      {"value": 0, "percentile": 0, "top_pct": 0, "reading": ""},
      "transition_final_third_6s_rate": {"value": 0, "percentile": 0, "top_pct": 0, "reading": ""},
      "overall": "", "baseline_note": ""
    },
    "7_goals_for_patterns":     {"count": 0, "by_type": {}, "items": [{"match_id": "", "clock": "", "type": "", "entry_channel": "", "description": "", "strip": ""}], "summary": ""},
    "8_goals_against_patterns": {"count": 0, "by_type": {}, "items": [], "summary": ""},
    "9_best_dribbler":   {"identity": "", "confirmed": 0, "candidates_reviewed": 0, "evidence_strips": [], "summary": "", "confidence": ""},
    "10_best_duel_winner": {"identity": "", "confirmed_wins": 0, "candidates_reviewed": 0, "evidence_strips": [], "summary": "", "confidence": ""}
  },
  "verification": {
    "team_color_check": [{"match_id": "", "ok": true, "action": ""}],
    "dribbles": [{"rank": 1, "verdict": "", "reason": "", "player": ""}],
    "duels": [{"rank": 1, "verdict": "", "reason": "", "player": ""}],
    "player_crops": [{"identity": "", "read_number": "", "note": ""}],
    "goals": [{"match_id": "", "clock": "", "auto_type": "", "verified_type": "", "note": ""}],
    "false_positive_rate": {"dribbles": 0, "duels": 0}
  },
  "executive_summary": ["", "", ""]
}
```

항목별 작성 기준
- **1 공 점유 구역**: `item1_ball_zone_share`. 가장 높은 3칸과 좌우 편중(`L+LHS` vs `R+RHS`), 수비 시 상대가 공을 어디에 두는지.
- **2 국면·위치별 구조**: `item2_structures`. 국면마다 근사 포메이션 + 라인 높이·간격·폭·좌우 비대칭을 해석.
  `_min_observed_players_used`가 16보다 작으면 "TV 화면 한계로 기준 완화"라고 명시하고 confidence를 낮춘다.
  `formation_cost_m`가 8 이상이면 "표준 포메이션과 거리가 멂"이라고 쓴다.
- **3 보편 패턴 Top n**: `item3_patterns`. 2단계에서 붙인 이름 + 설명. `recurs_across_matches=true`는 "여러 경기에서 반복"으로 강조.
- **4 공격 핵심 선수**: `item6_key_players` 상위 3~5명. 크롭 검수 결과로 번호 확정 여부 표시.
- **5 팀의 장점**: `strength_signals` + 1~3번 + 6번 결과에서 근거가 있는 것만 2~4개. 각 장점마다 근거 경로와 상대가 막는 법.
- **6 템포**: `item5_tempo.team`. `top_pct`를 "상위 N%"로 표현. `baseline_observations`가 적으면 "초기 기준값 대비"라고 쓴다.
- **7·8 득점/실점 패턴**: `item4_goals.scored` / `conceded` (+ `unknown_side`는 이미지로 판정 가능하면 배정). 0골이면 그렇게 적는다.
- **9·10 드리블·경합 최고 선수**: 2단계 확정 결과.

### 4단계 — 코치진 브리핑 (`output/team_briefing.md`)
A4 2장 분량, 한국어. 구성:
1. 한 줄 결론 + 핵심 3줄 요약 (`executive_summary`와 동일)
2. 데이터 범위와 신뢰도 (경기 수, 와이드 분석 분량, 한계 2~3줄)
3. 공격: 공 점유 구역, 국면별 구조, 반복 패턴 Top 3 (스트립 이미지 경로 링크)
4. 수비·전환: 수비 블록 높이/폭, 레스트 디펜스/레스트 어택 구조와 패턴
5. 핵심 선수: 공격 핵심, 드리블 최고, 경합 최고 (근거 이미지 링크)
6. 템포 (상위 N%)와 득점/실점 패턴
7. 경기 준비 포인트 3~5개 (장점별 대응법)

이미지는 `![](../work/strips/파일.jpg)` 형식으로 링크한다.

### 5단계 — 자체 점검 후 마무리
- `output/tactix_report.json`이 올바른 JSON인지 `python -c "import json;json.load(open('output/tactix_report.json',encoding='utf-8'))"`로 확인.
- 10개 항목이 모두 채워졌는지(빈 문자열·빈 배열 없이, 데이터 없음은 이유와 함께) 확인.
- 사용자에게 5줄 이내로 보고: 확정한 최고 드리블러/경합 선수, 오탐 비율, 데이터 신뢰도, 두 파일 경로.
