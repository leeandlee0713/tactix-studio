"""LLM step helpers.

A chat LLM cannot reliably re-print a raw_analysis.json with thousands of animation frames, so the chat route
works with two small files:

* ``llm_input.json``: raw_analysis.json without the animation frames (numbers, facts, annotations) to read;
* ``llm_patch.json`` (tactix.patch/1): only what the LLM writes: briefing text, pattern titles and optional
  annotation corrections, merged back into the full report by :func:`apply_patch`.

Claude Code (with file access) can instead write tactix_report.json directly from raw_analysis.json.
"""
from __future__ import annotations

import copy
from typing import Any


def slim_for_llm(raw: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(raw)
    for arr in out["layer3_patterns"].values():
        for p in arr:
            a = p["animation"]
            frames = a.pop("frames")
            a["frames_omitted"] = f"{len(frames)}프레임 생략 (병합 스크립트가 원본에서 그대로 복사)"
            if frames:
                a["first_frame"] = frames[0]
                a["last_frame"] = frames[-1]
    return out


def apply_patch(raw: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """raw_analysis + LLM patch -> tactix_report (schema tactix.report/1). Unknown keys in the patch are ignored."""
    rep = copy.deepcopy(raw)
    rep["schema"] = "tactix.report/1"
    rep.pop("analysis_facts", None)
    rep["generated_by"] = f"{raw.get('generated_by', 'analyze_local')} + LLM"

    l1p = patch.get("layer1") or {}
    l1 = rep["layer1_identity"]
    if isinstance(l1p.get("quadrant_label"), str) and l1p["quadrant_label"].strip():
        l1["tactical_axes"]["quadrant_label"] = l1p["quadrant_label"].strip()
    if isinstance(l1p.get("executive_summary"), list):
        lines = [str(s).strip() for s in l1p["executive_summary"]][:3]
        l1["executive_summary"] = lines + [""] * (3 - len(lines))
    hubs = {h.get("slot"): h for h in (l1p.get("slot_hubs") or []) if isinstance(h, dict)}
    for h in l1["slot_hubs"]:
        ph = hubs.get(h["slot"])
        if ph:
            for k in ("role_label", "centrality_note"):
                if isinstance(ph.get(k), str) and ph[k].strip():
                    h[k] = ph[k].strip()

    for k, text in (patch.get("layer2") or {}).items():
        if k in rep["layer2_avg_shapes"] and isinstance(text, str):
            rep["layer2_avg_shapes"][k]["detail_positioning_text"] = text.strip()

    by_id = {p["id"]: p for arr in rep["layer3_patterns"].values() for p in arr}
    for pid, pp in (patch.get("layer3") or {}).items():
        p = by_id.get(pid)
        if not p or not isinstance(pp, dict):
            continue
        for k in ("title", "tactical_description"):
            if isinstance(pp.get(k), str) and pp[k].strip():
                p[k] = pp[k].strip()
        anns = pp.get("annotations")
        if isinstance(anns, list):
            dur = p["animation"]["duration_sec"]
            clean = []
            for a in anns:
                try:
                    coords = [[max(0.0, min(100.0, float(x))), max(0.0, min(100.0, float(y)))] for x, y in a["coords"]]
                    if a["type"] not in ("pass", "run", "press_zone") or len(coords) < 2:
                        continue
                    item = {"from_t": max(0.0, float(a["from_t"])), "to_t": min(dur, float(a["to_t"])), "type": a["type"], "coords": coords}
                    if isinstance(a.get("label"), str):
                        item["label"] = a["label"]
                    clean.append(item)
                except (KeyError, TypeError, ValueError):
                    continue
            p["animation"]["annotations"] = clean
    return rep
