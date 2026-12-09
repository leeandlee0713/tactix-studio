# 무료 전술 리포트 만들기 (CV → LLM → 리포트 뷰어)

서버·API 비용 없이 내 컴퓨터나 Google Colab 무료 GPU에서 영상을 분석하고, LLM이 문장만 채운 뒤,
웹앱의 **[전술 리포트 뷰어]** 탭에서 봅니다.

```
영상(유튜브/MP4) ─ analyze_local.py ─▶ raw_analysis.json (+ llm_input.json, keyframes/)
                                         │
                     LLM(Claude Code / ChatGPT) + llm_prompt_template.md
                                         ▼
                  validate_report.py ─▶ tactix_report.json ─▶ 뷰어에 끌어다 놓기
```

## 1. 로컬 실행 (Windows / macOS / Linux)

준비물: Python 3.11 이상, FFmpeg(유튜브 구간 다운로드에 필요).

```bash
git clone https://github.com/leeandlee0713/tactix-studio.git
cd tactix-studio
python -m venv .venv
# Windows: .venv\Scripts\activate   macOS/Linux: source .venv/bin/activate
pip install -e backend
pip install -r scripts/requirements.txt

# 유튜브 링크의 10~25분 구간, 일반 TV 중계
python scripts/analyze_local.py --url "https://www.youtube.com/watch?v=..." \
    --start 600 --end 1500 --camera broadcast --team-name "우리팀" --opponent "상대팀"

# 내 MP4, 전술캠(경기장 전체가 보이는 영상)
python scripts/analyze_local.py --video match.mp4 --camera tactical --fps 5
```

- FFmpeg: Windows `winget install Gyan.FFmpeg`, macOS `brew install ffmpeg`, Ubuntu `sudo apt install ffmpeg`.
- 결과는 `tactix_out/`에 생깁니다: `raw_analysis.json`, `llm_input.json`, `keyframes/*.jpg`, `broadcast/`(프레임 좌표).
- 같은 영상으로 옵션만 바꿔 다시 만들 때는 영상 분석을 건너뜁니다:
  `python scripts/analyze_local.py --from-chunks tactix_out --team away --out tactix_out_away`
- 끝에 `주의:` 줄이 나오면 카메라 보정이 불안정했다는 뜻입니다. 그 구간의 숫자는 참고만 하세요.

### 검출기 선택

| `--detector` | 설치 | 라이선스 | 비고 |
|---|---|---|---|
| `opencv` (기본) | 없음 | Apache-2.0 | 가장 가볍지만 공 검출이 약함 |
| `rtdetr` / `yolox` | `--model 파일.onnx` | Apache-2.0 | 앱 배포에도 쓸 수 있는 조합 |
| `ultralytics` | `pip install ultralytics` | **AGPL-3.0** | 가장 정확. 내 컴퓨터·Colab 개인 분석 전용, 앱 번들에는 넣지 않음 |

## 2. Google Colab 무료 T4

`scripts/tactix_colab.ipynb`를 Colab에서 열고(파일 → 노트북 업로드, 또는 GitHub 탭에서 저장소 지정)
**런타임 → 런타임 유형 변경 → T4 GPU**를 고른 뒤 위에서부터 실행합니다. 셀 내용은 아래와 같습니다.

```bash
!git clone https://github.com/leeandlee0713/tactix-studio.git
%cd tactix-studio
!pip install -q -e backend -r scripts/requirements.txt ultralytics
# 영상 올리기(왼쪽 파일 패널에 끌어다 놓기) 후
!python scripts/analyze_local.py --video /content/match.mp4 --camera broadcast \
    --detector ultralytics --model yolo11m.pt --fps 5
!cd tactix_out && zip -qr /content/tactix_out.zip raw_analysis.json llm_input.json keyframes
```

- Colab에는 FFmpeg가 이미 설치돼 있습니다.
- Colab·클라우드 서버에서는 유튜브가 다운로드를 막는 경우가 많습니다. 그때는 MP4를 직접 올리세요.
- 90분 중계를 한 번에 돌리면 무료 세션 시간(최대 약 12시간, 유휴 시 끊김)에 걸릴 수 있으니 전·후반을 나눠 `--start/--end`로 돌리는 것을 권장합니다.

## 3. LLM으로 문장 채우기

`scripts/llm_prompt_template.md`에 두 가지 방법이 있습니다.

- **A. Claude Code (파일을 직접 고침)**: 저장소 폴더에서 Claude Code를 열고
  "scripts/llm_prompt_template.md의 A 방식대로 tactix_out/raw_analysis.json을 tactix_report.json으로 완성해줘".
- **B. ChatGPT 등 채팅 LLM**: 템플릿의 B 프롬프트와 `llm_input.json`을 붙여 넣고, 받은 JSON을 `llm_patch.json`으로 저장한 뒤
  ```bash
  python scripts/validate_report.py --raw tactix_out/raw_analysis.json --patch llm_patch.json --out tactix_report.json
  ```

검증 스크립트는 스키마, 빈 문장, 전환 4단계·세트피스 5단계 형식, 그리고 **LLM이 숫자를 바꾸지 않았는지**를 원본과 비교합니다.
A 방식으로 만든 파일도 `python scripts/validate_report.py tactix_report.json --raw tactix_out/raw_analysis.json`으로 확인하세요.

## 4. 뷰어에서 보기

웹앱 상단의 **전술 리포트 뷰어**(주소 끝 `#report`)를 열고 `tactix_report.json`을 끌어다 놓습니다.
**샘플 리포트 보기** 버튼으로 가상 경기 예시를 바로 볼 수 있습니다. 파일은 브라우저 밖으로 전송되지 않습니다.

## 좌표 규칙 (리포트 공통)

- 0~100, 분석 팀 기준. `x` = 우리 골문(0) → 상대 골문(100), `y` = 공격 방향을 바라볼 때 왼쪽(0) → 오른쪽(100).
- 5채널 경계(폭 68m 기준 13.84 / 24.84 / 43.16 / 54.16m): L, LHS, C, RHS, R.
- 3구역: 0~33.3 수비 / 33.3~66.6 중원 / 66.6~100 공격.
- `status: inferred` 선수는 화면 밖 추정 위치라 뷰어에서 반투명 점선으로 그립니다.
