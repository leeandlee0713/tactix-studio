"""Shared helpers for the CPU-only TactiX overnight pipeline (scripts/pipeline/).

Coordinate conventions (used by every stage):
  * World pitch metres: x = 0 (left goal line as seen from the main TV camera) .. 105,
    y = 0 (far touchline, top of the TV picture) .. 68 (near touchline, camera side).
  * Normalised pitch: the same axes scaled to 0..100 (stored in match_raw_*.json).
  * Team frame (Stage 2 and the report): the analysed team always attacks +x
    (x = 0 own goal line .. 100 opponent goal line); y = 0 is the team's LEFT touchline.
    Switching sides is a 180-degree rotation (x -> 100-x, y -> 100-y), never a mirror.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import sys
import time
from pathlib import Path

import numpy as np

PIPE_DIR = Path(__file__).resolve().parent
ROOT = PIPE_DIR.parents[1]
PITCH_L = 105.0
PITCH_W = 68.0

# channel boundaries on the team frame y axis (0..100): L | LHS | C | RHS | R
CHANNEL_EDGES = [0.0, 20.0, 37.0, 63.0, 80.0, 100.0]
CHANNELS = ["L", "LHS", "C", "RHS", "R"]
THIRDS = ["first", "middle", "final"]

PHASES = ["attack", "defence", "rest_defence", "rest_attack"]
PHASE_KO = {
    "attack": "공격",
    "defence": "수비",
    "rest_defence": "공수전환(레스트 디펜스)",
    "rest_attack": "수공전환(레스트 어택)",
}

# Standard outfield templates, team frame in metres (x 0 own goal .. 105, y 0 left .. 68).
FORMATIONS: dict[str, list[tuple[str, float, float]]] = {
    "4-4-2": [("LB", 24, 8), ("LCB", 22, 24), ("RCB", 22, 44), ("RB", 24, 60), ("LM", 45, 9), ("LCM", 43, 26),
              ("RCM", 43, 42), ("RM", 45, 59), ("LST", 68, 26), ("RST", 68, 42)],
    "4-3-3": [("LB", 24, 8), ("LCB", 22, 24), ("RCB", 22, 44), ("RB", 24, 60), ("LCM", 44, 20), ("CM", 42, 34),
              ("RCM", 44, 48), ("LW", 66, 10), ("ST", 70, 34), ("RW", 66, 58)],
    "4-2-3-1": [("LB", 22, 8), ("LCB", 20, 24), ("RCB", 20, 44), ("RB", 22, 60), ("LDM", 36, 26), ("RDM", 36, 42),
                ("LAM", 55, 12), ("CAM", 54, 34), ("RAM", 55, 56), ("ST", 70, 34)],
    "3-4-2-1": [("LCB", 22, 16), ("CB", 20, 34), ("RCB", 22, 52), ("LWB", 42, 6), ("LCM", 40, 26), ("RCM", 40, 42),
                ("RWB", 42, 62), ("LAM", 58, 22), ("RAM", 58, 46), ("ST", 70, 34)],
    "3-2-5": [("LCB", 24, 16), ("CB", 22, 34), ("RCB", 24, 52), ("LDM", 40, 27), ("RDM", 40, 41), ("LW", 66, 5),
              ("LHS", 68, 21), ("ST", 72, 34), ("RHS", 68, 47), ("RW", 66, 63)],
    "5-4-1": [("LWB", 24, 5), ("LCB", 18, 20), ("CB", 17, 34), ("RCB", 18, 48), ("RWB", 24, 63), ("LM", 38, 10),
              ("LCM", 36, 27), ("RCM", 36, 41), ("RM", 38, 58), ("ST", 58, 34)],
    "5-3-2": [("LWB", 26, 5), ("LCB", 18, 20), ("CB", 17, 34), ("RCB", 18, 48), ("RWB", 26, 63), ("LCM", 40, 20),
              ("CM", 38, 34), ("RCM", 40, 48), ("LST", 62, 27), ("RST", 62, 41)],
    "4-1-4-1": [("LB", 22, 8), ("LCB", 20, 24), ("RCB", 20, 44), ("RB", 22, 60), ("DM", 34, 34), ("LM", 50, 9),
                ("LCM", 48, 26), ("RCM", 48, 42), ("RM", 50, 59), ("ST", 68, 34)],
}


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def ffmpeg_exe() -> str | None:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def safe_id(text: str) -> str:
    """ASCII-only id (Windows + OpenCV cannot always open non-ASCII paths)."""
    base = re.sub(r"[^A-Za-z0-9_-]+", "_", text).strip("_")[:40]
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    return f"{base}_{digest}" if base else f"m_{digest}"


def dump_json(path: Path, obj, indent: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=indent, default=_json_default)
    tmp.replace(path)  # atomic: a crash never leaves a half-written checkpoint


def load_json(path: Path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o))


def imread(path):
    """cv2.imread that also works for non-ASCII (e.g. Korean) Windows paths."""
    import cv2

    try:
        return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        return None


def imwrite(path, img, quality: int = 85) -> bool:
    import cv2

    ok, buf = cv2.imencode(Path(path).suffix or ".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if ok:
        buf.tofile(str(path))
    return bool(ok)


def r(v: float, nd: int = 2) -> float:
    return float(round(float(v), nd))


def norm_to_m(x: float, y: float) -> tuple[float, float]:
    return x * PITCH_L / 100.0, y * PITCH_W / 100.0


def dist_m(a, b) -> float:
    """Distance in metres between two normalised (0..100) points."""
    return math.hypot((a[0] - b[0]) * PITCH_L / 100.0, (a[1] - b[1]) * PITCH_W / 100.0)


def third_of(x: float) -> str:
    return THIRDS[0] if x < 100 / 3 else THIRDS[1] if x < 200 / 3 else THIRDS[2]


def channel_of(y: float) -> str:
    for i in range(5):
        if y < CHANNEL_EDGES[i + 1]:
            return CHANNELS[i]
    return CHANNELS[-1]


def match_formation(points_norm: np.ndarray) -> list[dict]:
    """Nearest standard formations for 10 outfield points (team frame, 0..100).

    Both shapes are centred and scaled to the same RMS spread, then matched slot-to-point with the
    Hungarian algorithm. Returns every formation sorted by mean residual (metres-equivalent)."""
    from scipy.optimize import linear_sum_assignment

    pts = np.asarray(points_norm, float).copy()
    pts[:, 0] *= PITCH_L / 100.0
    pts[:, 1] *= PITCH_W / 100.0
    pts -= pts.mean(0)
    s = math.sqrt((pts ** 2).sum(1).mean()) or 1.0
    out = []
    for name, slots in FORMATIONS.items():
        t = np.array([[a, b] for _, a, b in slots], float)
        t -= t.mean(0)
        st = math.sqrt((t ** 2).sum(1).mean()) or 1.0
        t = t / st * s
        cost = np.linalg.norm(pts[:, None, :] - t[None, :, :], axis=2)
        ri, ci = linear_sum_assignment(cost)
        labels = [""] * len(pts)
        for a, b in zip(ri, ci):
            labels[a] = slots[b][0]
        out.append({"formation": name, "cost_m": r(cost[ri, ci].mean(), 2), "slot_labels": labels})
    out.sort(key=lambda d: d["cost_m"])
    return out


def phi(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def require(module: str, pip_name: str | None = None):
    try:
        return __import__(module)
    except ImportError:
        sys.exit(f"'{module}' 패키지가 없어요. `pip install -r scripts/pipeline/requirements_cpu.txt` 를 먼저 실행해 주세요."
                 + (f" (패키지명: {pip_name})" if pip_name else ""))
