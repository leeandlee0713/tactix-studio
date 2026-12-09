"""Report coordinates: 0..100 in the analysed team's frame (x = own goal -> opponent goal, y = left -> right
touchline as the team faces the attack). Channels follow SPEC 5.3 lanes (penalty-box and six-yard-box edges)."""
from __future__ import annotations

PITCH_L = 105.0
PITCH_W = 68.0

# lane edges in metres from the left touchline: 13.84 | 24.84 | 43.16 | 54.16
CHANNEL_EDGES_M = (13.84, 24.84, 43.16, 54.16)
CHANNEL_EDGES_PCT = tuple(e / PITCH_W * 100.0 for e in CHANNEL_EDGES_M)
CHANNELS = ("L", "LHS", "C", "RHS", "R")
CHANNEL_KO = {"L": "왼쪽 측면", "LHS": "왼쪽 하프스페이스", "C": "중앙", "RHS": "오른쪽 하프스페이스", "R": "오른쪽 측면"}
THIRDS = ("first", "middle", "final")
THIRD_KO = {"first": "수비 1/3", "middle": "중앙 1/3", "final": "공격 1/3"}


def to_team_m(x: float, y: float, attack_dir: str) -> tuple[float, float]:
    """Raw pitch metres (x 0..105, y 0..68 far touchline) -> team frame metres (attacks +x)."""
    if attack_dir == "rtl":
        return PITCH_L - x, PITCH_W - y
    return x, y


def pct(xm: float, ym: float) -> tuple[float, float]:
    return xm / PITCH_L * 100.0, ym / PITCH_W * 100.0


def clamp_pct(v: float) -> float:
    return max(0.0, min(100.0, v))


def channel_of(y_pct: float) -> str:
    for edge, name in zip(CHANNEL_EDGES_PCT, CHANNELS):
        if y_pct < edge:
            return name
    return "R"


def third_of(x_pct: float) -> str:
    if x_pct < 100.0 / 3.0:
        return "first"
    if x_pct < 200.0 / 3.0:
        return "middle"
    return "final"


def fmt_mmss(t: float) -> str:
    t = max(0.0, float(t))
    return f"{int(t // 60):02d}:{int(t % 60):02d}"
