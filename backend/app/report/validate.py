"""Checks a tactix_report.json: JSON Schema, filled-in briefing text, and (with the raw analysis) that the LLM
step kept every measured number. Used by scripts/validate_report.py."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import jsonschema

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "shared" / "schemas" / "tactix_report.schema.json"
STEP_RE = re.compile(r"(?m)^\s*(\d)\)")


def _schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _steps(text: str) -> int:
    return len(set(STEP_RE.findall(text or "")))


def validate_report(report: dict[str, Any], raw: dict[str, Any] | None = None, final: bool = True) -> tuple[list[str], list[str]]:
    """Returns (errors, warnings). ``final`` requires every text field; ``raw`` enables the number check."""
    errors: list[str] = []
    warnings: list[str] = []
    v = jsonschema.Draft202012Validator(_schema())
    for e in sorted(v.iter_errors(report), key=lambda e: list(e.path)):
        where = "/".join(str(p) for p in e.path) or "(root)"
        errors.append(f"schema: {where}: {e.message}")
    if errors:
        return errors[:30], warnings

    if final:
        if report["schema"] != "tactix.report/1":
            errors.append('schema 값은 "tactix.report/1" 이어야 합니다 (raw는 "tactix.raw/1")')
        l1 = report["layer1_identity"]
        if any(not s.strip() for s in l1["executive_summary"]):
            errors.append("layer1_identity.executive_summary 3줄을 모두 채워야 합니다")
        for i, h in enumerate(l1["slot_hubs"]):
            if not h["centrality_note"].strip() or not h["role_label"].strip():
                errors.append(f"layer1_identity.slot_hubs[{i}] role_label/centrality_note 가 비어 있습니다")
        if not l1["tactical_axes"]["quadrant_label"].strip():
            errors.append("tactical_axes.quadrant_label 이 비어 있습니다")
        for k, s in report["layer2_avg_shapes"].items():
            if s["sample_frames"] > 0 and not s["detail_positioning_text"].strip():
                errors.append(f"layer2_avg_shapes.{k}.detail_positioning_text 가 비어 있습니다")
        for cat, arr in report["layer3_patterns"].items():
            for i, p in enumerate(arr):
                where = f"layer3_patterns.{cat}[{i}]"
                if not p["tactical_description"].strip():
                    errors.append(f"{where}.tactical_description 이 비어 있습니다")
                elif cat in ("transition_a2d", "transition_d2a") and _steps(p["tactical_description"]) < 4:
                    errors.append(f"{where}: 전환 패턴 해설은 1)~4) 4단계여야 합니다")
                elif cat == "set_pieces" and _steps(p["tactical_description"]) < 5:
                    errors.append(f"{where}: 세트피스 해설은 1)~5) 5단계여야 합니다")

    for cat, arr in report["layer3_patterns"].items():
        for i, p in enumerate(arr):
            a = p["animation"]
            ts = [f["t"] for f in a["frames"]]
            if ts != sorted(ts):
                errors.append(f"layer3_patterns.{cat}[{i}].animation.frames 의 t 가 시간 순서가 아닙니다")
            if ts and ts[-1] > a["duration_sec"] + 0.5:
                warnings.append(f"layer3_patterns.{cat}[{i}]: 마지막 프레임이 duration_sec 보다 깁니다")
            for j, an in enumerate(a["annotations"]):
                if an["from_t"] > an["to_t"]:
                    errors.append(f"layer3_patterns.{cat}[{i}].annotations[{j}]: from_t 가 to_t 보다 큽니다")
                for x, y in an["coords"]:
                    if not (-5 <= x <= 105 and -5 <= y <= 105):
                        errors.append(f"layer3_patterns.{cat}[{i}].annotations[{j}]: 좌표가 0..100 밖입니다")
                        break

    if raw is not None:
        errors.extend(compare_numbers(raw, report))
    return errors, warnings


def compare_numbers(raw: dict[str, Any], rep: dict[str, Any], tol: float = 1e-6) -> list[str]:
    """The LLM may write text, retitle patterns and add/adjust annotations; measured values stay as measured."""
    errs: list[str] = []

    def same(a: Any, b: Any, where: str) -> None:
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            if abs(float(a) - float(b)) > tol:
                errs.append(f"{where}: 측정값이 바뀌었습니다 ({a} -> {b})")
        elif a != b:
            errs.append(f"{where}: 측정값이 바뀌었습니다")

    for k in ("camera_type", "analyzed_minutes", "avg_observed_players"):
        same(raw["meta"].get(k), rep["meta"].get(k), f"meta.{k}")
    ra, pa = raw["layer1_identity"], rep["layer1_identity"]
    for k in ("control_chaos", "high_deep"):
        same(ra["tactical_axes"][k], pa["tactical_axes"][k], f"tactical_axes.{k}")
    for k, v in ra["block_metrics"].items():
        same(v, pa["block_metrics"].get(k), f"block_metrics.{k}")
    same([h["slot"] for h in ra["slot_hubs"]], [h["slot"] for h in pa["slot_hubs"]], "slot_hubs.slot")
    for k, s in raw["layer2_avg_shapes"].items():
        q = rep["layer2_avg_shapes"].get(k)
        if not q:
            errs.append(f"layer2_avg_shapes.{k} 가 없어졌습니다")
            continue
        same(s["closest_formation"], q["closest_formation"], f"layer2_avg_shapes.{k}.closest_formation")
        same(s["sample_frames"], q["sample_frames"], f"layer2_avg_shapes.{k}.sample_frames")
        same([(p["slot"], p["x"], p["y"]) for p in s["players"]], [(p["slot"], p["x"], p["y"]) for p in q["players"]], f"layer2_avg_shapes.{k}.players")
    for cat, arr in raw["layer3_patterns"].items():
        got = {p["id"]: p for p in rep["layer3_patterns"].get(cat, [])}
        for p in arr:
            q = got.get(p["id"])
            if not q:
                errs.append(f"layer3_patterns.{cat}: 패턴 {p['id']} 이 없어졌습니다")
                continue
            for k in ("frequency_count", "frequency_pct", "timestamps"):
                same(p[k], q[k], f"layer3_patterns.{cat}.{p['id']}.{k}")
            same(len(p["animation"]["frames"]), len(q["animation"]["frames"]), f"layer3_patterns.{cat}.{p['id']}.animation.frames 수")
            if p["animation"]["frames"] and q["animation"]["frames"]:
                same(p["animation"]["frames"][0], q["animation"]["frames"][0], f"layer3_patterns.{cat}.{p['id']}.animation.frames[0]")
                same(p["animation"]["frames"][-1], q["animation"]["frames"][-1], f"layer3_patterns.{cat}.{p['id']}.animation.frames[-1]")
    return errs[:40]
