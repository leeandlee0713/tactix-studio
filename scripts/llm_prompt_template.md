# TactiX 전력분석 LLM 프롬프트 템플릿

`scripts/analyze_local.py`가 만든 분석 결과를 Claude 또는 ChatGPT에 넘겨 **코치진 브리핑 문장**과 **애니메이션 보정 데이터**를 채우는 단계입니다. 측정값은 스크립트가 이미 계산했으므로, LLM은 숫자를 바꾸지 않고 해석만 씁니다.

두 가지 방법 중 하나를 고르세요.

| 방법 | 넣는 파일 | LLM이 내는 것 | 마무리 |
| :-- | :-- | :-- | :-- |
| **A. Claude Code** (파일을 직접 읽고 씀) | `raw_analysis.json` | `tactix_report.json` 파일 | `python scripts/validate_report.py tactix_report.json --raw tactix_out/raw_analysis.json` |
| **B. 채팅** (ChatGPT, Claude.ai) | `llm_input.json` (애니메이션 프레임을 뺀 요약본) | `llm_patch.json` 내용 (짧은 JSON) | `python scripts/validate_report.py --raw tactix_out/raw_analysis.json --patch llm_patch.json --out tactix_report.json` |

채팅에서는 수천 개의 애니메이션 프레임을 다시 출력하다가 답이 잘리기 쉽습니다. 그래서 B는 LLM이 **글만** 쓰고, 병합은 스크립트가 합니다.

검증에서 오류가 나오면 오류 목록을 LLM에게 그대로 붙여 넣고 "이 오류만 고쳐서 다시 출력해 줘"라고 요청하세요.

---

## 공통 규칙 (A, B 모두 프롬프트에 포함)

아래 블록을 통째로 복사해 붙여 넣으세요. `{{ }}` 부분만 바꾸면 됩니다.

```text
너는 프로축구팀 전력분석관이다. 첨부한 분석 JSON은 영상에서 자동 추출한 {{팀 이름}}의 전술 데이터다.
코치진 브리핑용 한국어 문장을 써라. 독자는 감독·코치이며, 회의 시작 1분 안에 팀의 특징을 파악해야 한다.

[좌표와 용어]
- 좌표는 0~100이다. x = 우리 골라인(0) → 상대 골라인(100), y = 공격 방향 기준 왼쪽(0) → 오른쪽(100) 터치라인.
- 5채널: L(왼쪽 측면) · LHS(왼쪽 하프스페이스) · C(중앙) · RHS(오른쪽 하프스페이스) · R(오른쪽 측면).
- 서드: x 0~33.3 수비 1/3, 33.3~66.6 중앙 1/3, 66.6~100 공격 1/3. m 단위 = x × 1.05, 폭은 y × 0.68.
- slot은 선수 개인이 아니라 포지션 자리(RB, CM 등)다. 중계화면은 선수 ID가 자주 끊기므로 자리 단위로 설명한다.
- 포지션은 영어 약어로 쓴다 (예: "RB가 안쪽으로 들어와"). 처음 나올 때만 괄호로 한국어를 붙여도 된다.
- status가 inferred인 선수는 화면 밖이라 추정한 위치다. 추정값을 근거로 단정하지 마라.

[절대 규칙]
1. 숫자·좌표·포메이션·빈도·타임스탬프·애니메이션 프레임은 하나도 바꾸지 않는다. 계산을 다시 하지 않는다.
2. analysis_facts에 있는 숫자만 인용한다. 데이터에 없는 사건(골, 선수 이름, 감독 의도)을 만들지 않는다.
3. 표본이 적으면(sample_frames < 150 또는 frequency_count < 3) 문장에 "표본이 적어 참고용"이라고 밝힌다.
4. 문장은 짧고 구체적으로: 누가(slot) · 어디서(채널·서드·높이 m) · 무엇을 · 그래서 어떤 효과/약점.

[채울 항목]
- layer1.executive_summary: 정확히 3줄. ① 공격 시 구조와 주된 전진 경로 ② 수비 블록 높이와 압박 방식 ③ 가장 큰 약점 또는 공략 포인트. 한 줄 80자 이내.
- layer1.quadrant_label: tactical_axes 숫자(control_chaos, high_deep)를 보고 "통제형 · 높은 블록"처럼 2단어 조합. 숫자는 그대로 둔다.
- layer1.slot_hubs[]: slot별 role_label(6~14자 역할 이름, 예: "인버티드 빌드업 허브")과 centrality_note(1~2문장: 왜 허브인지, 막으면 어떻게 되는지).
- layer2 각 평균 배치(13종): detail_positioning_text 2~4문장. 반드시 ① 5채널 중 어디를 누가 채우는지 ② 라인 높이(m)와 높낮이 시차 ③ 좌우 비대칭(analysis_facts.shapes.*.left_vs_right_height_m)을 포함한다. closest_formation과 실제 배치가 다른 점을 짚는다.
- layer3 각 패턴: title(15~30자, 흐름이 보이게 "A → B → C"), tactical_description(3~5문장).
  · 전환 패턴(transition_a2d, transition_d2a)은 줄마다 "1) 2) 3) 4)"로 시작하는 4단계.
  · 세트피스(set_pieces)는 "1) 배치 2) 출발 신호 3) 움직임 4) 목표 지점 5) 세컨드볼·역습 대비" 5단계.
  · 각 단계는 줄바꿈으로 구분한다.
- (선택) layer3 annotations 보정: 자동 화살표가 부족하거나 틀리면 고친다. type은 pass | run | press_zone, coords는 0~100 좌표 배열, from_t/to_t는 0~duration_sec 초. 프레임 좌표(first_frame, last_frame, frames)를 근거로만 그린다.
```

---

## A. Claude Code용 (raw_analysis.json → tactix_report.json)

공통 규칙 뒤에 이어 붙이세요.

```text
[작업]
tactix_out/raw_analysis.json 을 읽고 tactix_out/tactix_report.json 을 만들어라.
- "schema"를 "tactix.report/1"로 바꾼다.
- 위 [채울 항목]의 빈 문자열을 모두 채운다. title은 더 구체적으로 바꿔도 된다.
- annotations는 필요할 때만 수정·추가한다. animation.frames는 건드리지 않는다.
- "analysis_facts" 키는 삭제한다.
- 파일이 크므로 전체를 다시 쓰지 말고, 텍스트 필드만 편집하는 스크립트(예: Python)로 원본을 복사·수정해 저장해라.
- 저장 후 `python scripts/validate_report.py tactix_out/tactix_report.json --raw tactix_out/raw_analysis.json` 을 실행해 통과할 때까지 고쳐라.
```

## B. 채팅용 (llm_input.json → llm_patch.json)

`llm_input.json` 파일을 첨부(또는 내용을 붙여 넣기)하고, 공통 규칙 뒤에 이어 붙이세요.

```text
[출력 형식]
아래 형식의 JSON 하나만 출력해라. 설명 문장이나 코드 펜스 밖의 글은 쓰지 마라.
layer2 키는 첨부 파일의 layer2_avg_shapes 키 13개 전부, layer3 키는 첨부 파일의 모든 패턴 id다.

{
  "schema": "tactix.patch/1",
  "layer1": {
    "quadrant_label": "통제형 · 높은 블록",
    "executive_summary": ["…", "…", "…"],
    "slot_hubs": [ { "slot": "RB", "role_label": "…", "centrality_note": "…" } ]
  },
  "layer2": {
    "in_possession_all": "…",
    "out_of_possession_all": "…"
  },
  "layer3": {
    "build_up_first_third_1": {
      "title": "…",
      "tactical_description": "…",
      "annotations": [
        { "from_t": 1.0, "to_t": 4.0, "type": "pass", "coords": [[20, 30], [45, 60]], "label": "전진 패스" }
      ]
    }
  }
}

- annotations 키는 보정이 필요할 때만 넣는다. 넣으면 그 패턴의 자동 화살표를 모두 대체하므로, 유지할 화살표도 함께 적는다.
```

답을 `llm_patch.json` 으로 저장한 뒤:

```bash
python scripts/validate_report.py --raw tactix_out/raw_analysis.json --patch llm_patch.json --out tactix_out/tactix_report.json
```

---

## 좋은 문장 예시

- 요약: "공을 가지면 RB가 6번 옆으로 들어와 3-2-5를 만들고, 오른쪽 RB·RCM·RW 삼각형으로 전진합니다 (전진 패턴의 43%)."
- 평균 배치: "LB는 센터백 높이(약 33m)에 남고 RB는 45m까지 올라와 좌우 높이 차가 12m입니다. 앞쪽은 LW·RW가 L·R 채널, 두 8번이 LHS·RHS를 채운 5레인입니다."
- 전환(4단계):
  ```
  1) 공을 잃은 순간: 가장 가까운 2명이 즉시 공 쪽으로 압박합니다.
  2) 1~2초: CM·RB가 상대 첫 전진 패스 길(중앙)을 막습니다.
  3) 3~4초: 반대쪽 8번이 좁혀 들어와 공 주변 수적 우위를 만듭니다.
  4) 5초 안에 못 뺏으면 압박을 멈추고 4-1-4-1 중블록으로 물러납니다.
  ```

## 피해야 할 문장

- "공격적인 팀입니다" 처럼 근거 없는 일반론
- 데이터에 없는 선수 이름·골 장면·감독 의도
- 측정값과 다른 숫자 (예: closest_formation이 4-3-3인데 "4-4-2로 수비" 라고 쓰기)
