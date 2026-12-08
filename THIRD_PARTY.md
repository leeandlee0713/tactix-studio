# THIRD_PARTY.md — TactiX Studio Third-Party Licenses

무료 `.exe / .dmg` 배포 정책(SPEC 3.2)에 따라 런타임 번들에는 **GPL / AGPL / 비상업(NC)** 의존성 및 가중치를 포함하지 않습니다.
`scripts/check_licenses.ps1` 또는 `scripts/check_licenses.sh`로 매 단계 검증합니다.

## 검증 결과 (`scripts/check_licenses.ps1`, 2026-12-08)
- **Python 런타임 검사**: 총 93개 설치 패키지 검사 완료, **런타임 번들 내 GPL/AGPL/NC 0개** (`ultralytics`·`boxmot` 미포함).
- **Frontend 런타임 검사**: `license-checker --summary --failOn "GPL;AGPL"` 통과 (MIT 252, ISC 31, Apache-2.0 9, BSD-2-Clause 3, BSD-3-Clause 3, MIT-0 1, Python-2.0 1, CC-BY-4.0 1, BlueOak-1.0.0 1, CC-BY-3.0 1, CC0-1.0 1, MIT AND CC-BY-3.0 1, UNLICENSED 1[private self package]).

## Python Runtime Dependencies
- `fastapi` (MIT)
- `uvicorn` (BSD-3-Clause)
- `python-multipart` (Apache-2.0)
- `pydantic` (MIT)
- `numpy` (BSD-3-Clause)
- `scipy` (BSD-3-Clause)
- `pandas` (BSD-3-Clause)
- `pyarrow` (Apache-2.0)
- `pyyaml` (MIT)
- `jsonschema` (MIT)
- `scikit-learn` (BSD-3-Clause)
- `opencv-python-headless` (MIT / Apache-2.0)
- `onnxruntime` (MIT)
- `supervision` (MIT)
- `yt-dlp` (Unlicense)

## Development-Only (번들 제외)
- `kloppy` (BSD-3-Clause, Phase 0 공개 트래킹 데이터 변환 테스트용)
- `pytest`, `httpx`, `datamodel-code-generator`, `pip-licenses`, `psutil`
- `plugins_dev/` (AGPL 실험용 플러그인 디렉토리 — 빌드 시 제외)

## Frontend Dependencies
- `react`, `react-dom` (MIT)
- `konva`, `react-konva` (MIT)
- `jspdf` (MIT) for the insights PDF export; its optional helpers `html2canvas` (MIT), `canvg` (MIT) and `dompurify` (Apache-2.0 / MPL-2.0, used under Apache-2.0) are bundled only when that export is opened
- `zustand` (MIT)
- `vite`, `tailwindcss`, `vitest` (MIT)
- `lucide-react` (ISC)
- `pretendard` (SIL Open Font License 1.1, 인터페이스 글꼴. 글꼴 파일을 앱에 함께 묶어 배포 가능, 글꼴 단독 판매 금지)
