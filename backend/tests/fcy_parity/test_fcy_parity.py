"""FCY parity tests: compare Python ports against Node executing docs/fcy_ref/js_analysis.js (SPEC 3.9 & 8.3.5)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from app.analytics.formation import split_lines_dp
from app.analytics.roles import assign_roles_fcy, assign_traditional_numbers

FCY_JS = Path(__file__).resolve().parents[3] / "docs" / "fcy_ref" / "js_analysis.js"


def _run_node_fcy(script_body: str) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js not available for FCY parity test")
    full_js = f"""
const window = {{}};
const fs = require('fs');
eval(fs.readFileSync({json.dumps(str(FCY_JS))}, 'utf8'));
{script_body}
"""
    out = subprocess.check_output([node, "-e", full_js], text=True, encoding="utf-8")
    return json.loads(out)


def test_fcy_split_lines_parity() -> None:
    # Check 3-line and 4-line splits against FCY js_analysis.js buildFormation / splitLines
    # Note: FCY uses x = width (0..68), y = length (0..105)
    fcy_pos = [
        {"x": 34, "y": 5},    # GK
        {"x": 8, "y": 24},    # LB
        {"x": 24, "y": 22},   # LCB
        {"x": 44, "y": 22},   # RCB
        {"x": 60, "y": 24},   # RB
        {"x": 25, "y": 37},   # LDM
        {"x": 43, "y": 37},   # RDM
        {"x": 11, "y": 55},   # LAM
        {"x": 34, "y": 55},   # CAM
        {"x": 57, "y": 55},   # RAM
        {"x": 34, "y": 73},   # ST
    ]
    # Re-create FCY's splitLines + buildFormation snippet via evaluating js_analysis.js internals
    # Since splitLines & buildFormation are local inside the IIFE, we test via analyze() with full mode!
    # Build 20 synthetic frames around fcy_pos normalized to [0..1]
    frames = []
    for i in range(20):
        A = [{"x": p["x"] / 68.0, "y": 1.0 - p["y"] / 105.0} for p in fcy_pos]
        B = [{"x": p["x"] / 68.0, "y": p["y"] / 105.0} for p in fcy_pos]
        frames.append({"A": A, "B": B, "balls": [{"x": 0.5, "y": 0.5, "white": True}], "top": 0.05, "bottom": 0.95, "left": 0.05, "right": 0.95})

    det = {"W": 1000, "H": 1000, "fps": 10, "frames": frames, "pan": [{"x": 0, "y": 0}] * len(frames)}
    cfg = {"mode": "full", "quad": [{"x": 0, "y": 0}, {"x": 1, "y": 0}, {"x": 1, "y": 1}, {"x": 0, "y": 1}], "attack": "up"}
    js_out = _run_node_fcy(
        f"""
const det = {json.dumps(det)};
const cfg = {json.dumps(cfg)};
const res = window.FCY.analysis.analyze(det, cfg);
console.log(JSON.stringify({{
  label: res.form.label,
  lines: res.form.lines,
  nums: res.form.nums,
  K: res.stats.K,
  means: res.debug.rolesA.means
}}));
"""
    )

    assert js_out["label"] == "4-2-3-1"
    # Now run Python ports on exact same outfield coords (x=length, y=width)
    outfield_len = sorted([p["y"] for p in fcy_pos[1:]])
    s3 = split_lines_dp(outfield_len, 3)
    s4 = split_lines_dp(outfield_len, 4)
    assert s3.cost / len(outfield_len) > 6.0
    assert s4.cost < s3.cost * 0.4
    assert s4.sizes == js_out["lines"]

    # Check FCY assignRoles parity on outfield points (in FCY coordinate system)
    pts_frames = [np.array([[p["x"], p["y"]] for p in fcy_pos[1:]], dtype=np.float64) for _ in range(20)]
    py_roles = assign_roles_fcy(pts_frames, max_k=10)
    assert py_roles is not None
    assert py_roles.K == 10

    # Check traditional jersey numbers parity
    # Order outfield indices by length ascending, group by s4.sizes, sort each group by width ascending
    outfield_pts = [(p["y"], p["x"]) for p in fcy_pos[1:]]  # (len, wid)
    order = sorted(range(10), key=lambda i: outfield_pts[i][0])
    groups = []
    at = 0
    for sz in s4.sizes:
        groups.append(sorted(order[at : at + sz], key=lambda i: outfield_pts[i][1]))
        at += sz
    py_nums = assign_traditional_numbers(groups, has_gk=True)
    # js_out["nums"] has index 0 = GK(1) followed by outfield indices 1..10
    assert js_out["nums"][0] == 1
    for i in range(10):
        assert py_nums[i] == js_out["nums"][i + 1]
