#!/usr/bin/env python3
"""Check a tactix_report.json before opening it in the report viewer.

    python scripts/validate_report.py tactix_report.json --raw tactix_out/raw_analysis.json
    python scripts/validate_report.py --raw tactix_out/raw_analysis.json --patch llm_patch.json --out tactix_report.json

The second form is the chat route: the LLM wrote only text (tactix.patch/1), which is merged into the raw
analysis here and saved as tactix_report.json once it passes.

* JSON Schema (shared/schemas/tactix_report.schema.json)
* every briefing text filled in (3-line summary, shape notes, pattern descriptions; transitions in 4 steps,
  set pieces in 5 steps)
* with --raw: the LLM kept every measured number (formations, positions, frequencies, timestamps, animation
  frames). Titles, text and animation annotations may change.
Exit code 0 = ready for the viewer.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def _load(p: Path) -> dict:
    text = p.read_text(encoding="utf-8-sig").strip()
    # an LLM answer pasted with a ```json fence still loads
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    return json.loads(text)


def main() -> None:
    ap = argparse.ArgumentParser(description="tactix_report.json 검증")
    ap.add_argument("report", type=Path, nargs="?", help="검사할 tactix_report.json (--patch 를 쓸 때는 생략)")
    ap.add_argument("--raw", type=Path, default=None, help="analyze_local.py가 만든 raw_analysis.json (숫자 보존 확인)")
    ap.add_argument("--allow-empty-text", action="store_true", help="브리핑 문장이 비어 있어도 통과 (raw 확인용)")
    ap.add_argument("--patch", type=Path, default=None, help="채팅 LLM이 준 llm_patch.json (tactix.patch/1): raw에 합쳐 검사")
    ap.add_argument("--out", type=Path, default=None, help="통과한 리포트를 저장할 경로 (예: tactix_report.json)")
    a = ap.parse_args()

    from app.report.merge import apply_patch
    from app.report.validate import validate_report

    raw = _load(a.raw) if a.raw else None
    try:
        if a.patch:
            if raw is None:
                sys.exit("--patch 는 --raw raw_analysis.json 과 함께 써야 해요")
            rep = apply_patch(raw, _load(a.patch))
        elif a.report:
            rep = _load(a.report)
        else:
            sys.exit("검사할 tactix_report.json 또는 --patch 를 주세요")
    except json.JSONDecodeError as e:
        sys.exit(f"JSON 형식 오류: {e}")
    errors, warnings = validate_report(rep, raw, final=not a.allow_empty_text)
    for w in warnings:
        print(f"경고: {w}")
    if errors:
        print(f"오류 {len(errors)}건:")
        for e in errors:
            print(f"  - {e}")
        print("\nLLM에게 위 오류 목록을 그대로 붙여 넣고 '이 오류만 고쳐서 JSON 전체를 다시 출력해 줘'라고 요청하세요.")
        sys.exit(1)
    if a.out:
        a.out.write_text(json.dumps(rep, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"저장: {a.out}")
    n = sum(len(v) for v in rep["layer3_patterns"].values())
    print(f"통과: {rep['meta']['team_name']} vs {rep['meta']['opponent']} · 평균 배치 13종 · 패턴 {n}개. 리포트 뷰어에서 열 수 있어요.")


if __name__ == "__main__":
    main()
