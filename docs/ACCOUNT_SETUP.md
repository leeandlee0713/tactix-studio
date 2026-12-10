# 계정 연결: 직접 설정할 항목

코드는 서버 배포, 키 전달, 웹사이트 주소 연결을 자동으로 처리합니다. 비밀값은 채팅·코드·Repository Variables에 넣지 마세요.

## GitHub → Settings → Secrets and variables → Actions → New repository secret

https://github.com/leeandlee0713/tactix-studio/settings/secrets/actions

최소 3개:

| Secret 이름 | 설정할 값 |
|---|---|
| `HF_TOKEN` | Hugging Face 계정에서 발급한 Space 생성/수정 가능한 write 토큰. https://huggingface.co/settings/tokens |
| `TACTIX_CONTROL_TOKEN` | 직접 정한 충분히 긴 무작위 비밀번호(32바이트 이상 권장). 웹사이트 연결 시 같은 값을 입력합니다. |
| `GEMINI_API_KEY` | https://aistudio.google.com/api-keys 에서 만든 API 키. 해당 프로젝트의 모델 사용 권한과 API 과금/할당량을 확인하세요. |

GPT를 사용하려면 `OPENAI_API_KEY` (https://platform.openai.com/api-keys), Claude를 사용하려면 `ANTHROPIC_API_KEY` (https://platform.claude.com/settings/keys)를 추가합니다.
일반 채팅 앱 구독과 API 과금은 별개입니다. 키를 새로 만들기 원한다면 Codex의 보안 API 키 설정 기능으로 OpenAI 키 발급을 진행할 수도 있습니다.

비밀번호 생성 예: 로컬 터미널에서 `python -c "import secrets; print(secrets.token_urlsafe(32))"` 실행 후 비밀번호 관리자와 GitHub Secret에 보관하세요.
키 설정 후 알려주시면 배포 실행과 연결 확인은 Codex가 이어서 수행할 수 있습니다. 직접 실행할 경우 Actions → Deploy analysis server to Hugging Face → Run workflow입니다.

워크플로는 HF 계정에 `tactix-server` Docker Space를 만들고, 위 Secret을 HF Space Secret으로 전달합니다. 프론트엔드에 API 키는 포함하지 않습니다. 기존 Space를 쓰려면 Repository Variable `HF_SPACE=사용자/Space`를 설정합니다.

## 데이터 보존

무료 Space의 기본 파일시스템은 재생성 시 초기화될 수 있습니다. 진행 상태/영상의 영구 보존이 필요하면 Hugging Face 영구 볼륨을 연결한 뒤 Repository Variable `TACTIX_ANALYSIS_DIR=/data/tactix`를 설정하세요. 유료 자원을 자동 구매하지 않습니다. 로컬 실행은 지정 폴더에 보존됩니다.

## 모델 설정 (선택)

Repository Variables `TACTIX_OPENAI_MODEL`, `TACTIX_GEMINI_MODEL`, `TACTIX_CLAUDE_MODEL`로 모델 ID를 바꿀 수 있습니다.
기본값은 GPT `gpt-4.1-mini`, Gemini `gemini-4-hydrogen`, Claude `claude-sonnet-4-5`입니다. 모델 미지원 응답은 중단으로 기록하고 승인 없이 대체 모델을 호출하지 않습니다.

## 실제 분석 범위

- 업로드 영상: GPT/Gemini/Claude에 30초씩, 1fps JPEG 프레임과 시각을 전달합니다.
- 공개 YouTube: Gemini의 공식 영상 입력을 사용하고 start/end offset으로 선택 구간만 요청합니다. 비공개·연령제한 등 접근 불가 영상은 파일로 업로드하세요. YouTube 입력을 GPT/Claude로 넘기면 지원 불가 안내 후 승인 대기합니다.
- 공급자별 장면/국면/서드/구조/높이/근거/불확실성을 공통 `tactix.half/1` 결과로 저장합니다. 수치 추적을 수행한 것처럼 표시하지 않습니다.
- 완성한 30초 구간은 다른 공급자가 재분석하지 않습니다. 실패한 요청은 자동 재시도하지 않습니다.
- Codex는 로컬에서 `codex login` 후 `TACTIX_ENABLE_CODEX=1`로 활성화하면 같은 프레임·체크포인트 방식으로 실행합니다. 별도 명령 설정은 필요하지 않습니다. 원격 HF 서버는 개인 Codex 로그인을 포함하지 않습니다. Antigravity는 실행 계약만 제공하며, 공식 자동 실행 인터페이스가 확인되기 전까지 연결된 것으로 표시하지 않습니다. API 분석과 사용자의 데스크톱 앱 열기는 서로 다른 경로입니다.

## 연결 확인

웹사이트 `#report`에서 서버 주소는 배포 시 자동으로 채워집니다. `TACTIX_CONTROL_TOKEN` 값을 입력하고 연결합니다. 연결된 제공사 상태를 확인한 뒤, 먼저 30~60초의 접근 권한이 있는 영상으로 실행하세요. 추가 시각은 원본 영상 재생 시각입니다.

실제 제공사에 입력 이미지가 전송되며 API 비용이 발생합니다. 45분은 약 90요청/2,700프레임입니다. 현재 결과는 1fps 표본 정성 분석이며, m 단위 간격·정지 소유시간·공 이동 횟수·18 Zone 체류 비율은 연속 추적/보정 전까지 측정 불가로 표시합니다.

## 로컬 서버 실행 (Codex 계정 사용 시)

저장소의 `backend`에서 기존 Python 환경을 설치하고 제어 서버를 사용합니다.

```sh
pip install -e .
# 계정 로그인 및 환경변수는 사용자 컴퓨터에서 설정
codex login
export TACTIX_ENABLE_CODEX=1
# TACTIX_CONTROL_TOKEN과 필요한 API 키는 위 표와 같이 비밀 환경변수로 설정
uvicorn app.orchestration.main:app --host 127.0.0.1 --port 8100 --workers 1
```

Codex 연결은 실제 CLI의 이미지 입력·JSON Schema 출력 인터페이스를 사용합니다. 내부 사고를 저장하지 않고 구조화된 관측 결과만 저장합니다. API 경로와 동일하게 중단 시 사용자 승인이 필요합니다.

참조: [OpenAI 이미지 입력](https://developers.openai.com/api/docs/guides/images-vision), [Gemini 이미지 입력](https://ai.google.dev/gemini-api/docs/image-understanding), [Gemini 영상 구간 입력](https://ai.google.dev/gemini-api/docs/video-understanding).
