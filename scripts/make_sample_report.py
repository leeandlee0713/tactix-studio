"""Build frontend/public/samples/sample_report.json: a made-up match that shows every part of the report viewer.

    backend/.venv/bin/python scripts/make_sample_report.py

The shapes and pattern animations are scripted (not from a real video). Nearest formations, channels and
animation frames go through the same helpers as scripts/analyze_local.py, so the sample follows the
same rules as a real report.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.report.formations import match_formation  # noqa: E402
from app.report.geometry import channel_of, clamp_pct, pct  # noqa: E402

OUT = ROOT / "frontend" / "public" / "samples" / "sample_report.json"
FPS = 5

# ---------------------------------------------------------------------------------------------------
# Team shapes in team-frame metres (x 0 own goal .. 105, y 0 left touchline .. 68). 4-3-3 out of
# possession, 3-2-5 in possession with the right back inverting next to the 6.
SLOTS = ["LB", "LCB", "RCB", "RB", "CM", "LCM", "RCM", "LW", "ST", "RW"]

SHAPES_M: dict[str, dict[str, tuple[float, float]]] = {
    "in_possession_all": {"LB": (34, 10), "LCB": (29, 28), "RCB": (32, 47), "RB": (45, 41), "CM": (45, 27),
                          "LCM": (63, 23), "RCM": (64, 46), "LW": (67, 6), "ST": (73, 34), "RW": (67, 62)},
    "out_of_possession_all": {"LB": (25, 10), "LCB": (23, 26), "RCB": (23, 42), "RB": (25, 58), "CM": (33, 34),
                              "LCM": (44, 26), "RCM": (44, 42), "LW": (45, 10), "ST": (60, 34), "RW": (45, 58)},
    "rest_defense": {"LB": (42, 13), "LCB": (38, 29), "RCB": (41, 47), "RB": (52, 40), "CM": (53, 27)},
    "rest_attack": {"LW": (47, 13), "ST": (57, 33), "RW": (50, 59)},
    "first_third_all": {"LB": (24, 7), "LCB": (13, 22), "RCB": (13, 46), "RB": (27, 41), "CM": (26, 28),
                        "LCM": (40, 21), "RCM": (42, 48), "LW": (56, 6), "ST": (63, 34), "RW": (57, 63)},
    "middle_third_all": {"LB": (36, 9), "LCB": (30, 27), "RCB": (32, 46), "RB": (43, 41), "CM": (43, 28),
                         "LCM": (57, 22), "RCM": (58, 46), "LW": (62, 7), "ST": (68, 34), "RW": (63, 61)},
    "final_third_all": {"LB": (56, 9), "LCB": (45, 27), "RCB": (47, 46), "RB": (58, 40), "CM": (60, 27),
                        "LCM": (79, 22), "RCM": (80, 45), "LW": (85, 6), "ST": (90, 34), "RW": (85, 62)},
    "in_poss_first_third": {"LB": (26, 7), "LCB": (12, 21), "RCB": (12, 47), "RB": (28, 40), "CM": (27, 28),
                            "LCM": (42, 21), "RCM": (44, 48), "LW": (58, 5), "ST": (65, 34), "RW": (59, 64)},
    "in_poss_middle_third": {"LB": (38, 9), "LCB": (31, 27), "RCB": (33, 46), "RB": (46, 41), "CM": (46, 28),
                             "LCM": (61, 22), "RCM": (62, 46), "LW": (66, 6), "ST": (71, 34), "RW": (66, 62)},
    "in_poss_final_third": {"LB": (60, 8), "LCB": (47, 27), "RCB": (49, 46), "RB": (61, 40), "CM": (62, 27),
                            "LCM": (82, 22), "RCM": (83, 45), "LW": (88, 5), "ST": (93, 34), "RW": (87, 63)},
    "out_poss_final_third_high": {"LB": (43, 11), "LCB": (38, 27), "RCB": (38, 43), "RB": (46, 58), "CM": (51, 34),
                                  "LCM": (66, 24), "RCM": (68, 44), "LW": (80, 18), "ST": (86, 34), "RW": (79, 50)},
    "out_poss_middle_third_mid": {"LB": (25, 11), "LCB": (23, 27), "RCB": (23, 42), "RB": (25, 57), "CM": (32, 34),
                                  "LCM": (43, 26), "RCM": (43, 42), "LW": (44, 11), "ST": (58, 34), "RW": (44, 57)},
    "out_poss_first_third_low": {"LB": (12, 13), "LCB": (9, 28), "RCB": (9, 40), "RB": (12, 55), "CM": (19, 34),
                                 "LCM": (24, 23), "RCM": (24, 45), "LW": (28, 9), "ST": (40, 34), "RW": (28, 59)},
}

SAMPLE_FRAMES = {
    "in_possession_all": 4120, "out_of_possession_all": 3480, "rest_defense": 1730, "rest_attack": 1210,
    "first_third_all": 2210, "middle_third_all": 3060, "final_third_all": 1680, "in_poss_first_third": 1390,
    "in_poss_middle_third": 1820, "in_poss_final_third": 910, "out_poss_final_third_high": 760,
    "out_poss_middle_third_mid": 1540, "out_poss_first_third_low": 840,
}

REST_LABEL = {"rest_defense": "3-2 레스트 디펜스", "rest_attack": "1-2 역습 대기"}

DETAIL_TEXT = {
    "in_possession_all": "오른쪽 풀백(RB)이 6번(CM) 옆으로 들어와 2명의 수비형 미드필더를 만들고, 왼쪽 풀백(LB)은 센터백 높이에 남아 3백을 만듭니다. 앞쪽은 양 윙어가 터치라인(L·R 채널)을 잡고 두 8번이 하프스페이스(LHS·RHS)에 서는 5레인 배치입니다. 좌우가 비대칭이라 왼쪽은 낮고 넓게, 오른쪽은 안쪽으로 좁게 쌓입니다.",
    "out_of_possession_all": "4-1-4-1 중블록입니다. 수비 라인은 자기 골라인에서 약 24m, 6번이 라인 사이 8m 앞을 지킵니다. 두 윙어는 상대 풀백보다 안쪽(LHS·RHS 경계)에 서서 중앙 패스 길을 먼저 막고, 스트라이커는 상대 6번 앞에 섭니다.",
    "rest_defense": "공격 중 공 뒤에 남는 5명입니다. LCB·RCB와 낮게 남은 LB가 3백, RB와 CM이 그 앞 2명을 맡는 3-2 구조로 상대 역습의 중앙 통로를 막습니다. 오른쪽 RB가 안으로 들어와 있어 오른쪽 측면 뒷공간(R 채널)이 가장 비어 있습니다.",
    "rest_attack": "수비 중 공보다 앞에 남겨 두는 3명입니다. ST가 하프라인 근처 중앙, 양 윙어가 측면 하프스페이스 바깥에 남아 공을 뺏는 순간 바로 앞으로 보낼 출구를 만듭니다. 오른쪽 윙어가 왼쪽보다 3m가량 높게 남습니다.",
    "first_third_all": "자기 진영 1/3에서는 두 센터백이 페널티 박스 폭으로 벌어지고, RB가 안으로 들어와 6번과 함께 2명의 받는 선수를 만듭니다. 양 윙어는 하프라인 근처 측면 끝에 서서 상대 풀백을 뒤로 묶어 둡니다.",
    "middle_third_all": "중앙 1/3에서는 3-2 뒤 구조가 하프라인 바로 뒤까지 올라오고, 두 8번이 상대 미드필드 라인 뒤 하프스페이스로 들어갑니다. 라인 간 세로 간격은 약 15m로, 6번과 8번 사이 패스 길이가 가장 많이 쓰입니다.",
    "final_third_all": "공격 1/3에서는 5명이 상대 수비 라인에 붙어 5레인을 모두 채웁니다. LB는 왼쪽 측면에 넓게 올라가고, RB는 중앙 미드필더 자리를 지켜 세컨드볼과 역습을 대비합니다.",
    "in_poss_first_third": "빌드업 첫 단계입니다. 골키퍼 앞 두 센터백이 넓게 벌리고, RB·CM이 그 앞 중앙에 2명, 두 8번은 상대 1선 뒤에 숨습니다. 측면 끝의 LW·RW가 넓이를 맡아 중앙 패스 길이 열립니다.",
    "in_poss_middle_third": "중원 전진 단계의 3-2-5입니다. 공이 오른쪽에 있을 때 RCM이 오른쪽 하프스페이스로 내려와 받고, RW는 바깥에 고정됩니다. 왼쪽은 LW·LB가 같은 측면을 나눠 쓰지 않도록 LB가 낮게 남습니다.",
    "in_poss_final_third": "공격 1/3에서 5명이 상대 수비 라인에 붙습니다. 두 8번이 박스 모서리(하프스페이스)를 차지하고 ST는 니어 포스트 쪽으로 움직입니다. 뒤에는 3-2 레스트 디펜스가 하프라인 앞 약 5m에 남습니다.",
    "out_poss_final_third_high": "상대 골킥·빌드업 때의 전방 압박입니다. ST가 공을 가진 센터백의 반대쪽 패스 길을 막으며 압박하고, 양 윙어는 상대 센터백과 풀백 사이에 서서 바깥 패스를 유도합니다. 두 8번이 상대 미드필더를 맨투맨에 가깝게 잡아 앞쪽 3명이 상대 센터백 2명과 6번을 막는 4-3-3 압박 형태가 됩니다.",
    "out_poss_middle_third_mid": "기본 중블록 4-1-4-1입니다. 미드필드 4명 사이 간격이 평균 15m 안쪽으로 유지되고, 상대가 측면으로 공을 보내면 그쪽 윙어와 8번, 풀백이 삼각형으로 가둡니다.",
    "out_poss_first_third_low": "박스 앞 낮은 블록입니다. 수비 라인은 골라인에서 약 9~12m, 미드필드 라인은 그 앞 12m 안쪽까지 내려옵니다. 양 윙어도 풀백 앞까지 내려와 사실상 6-3-1에 가까울 때가 있고, ST만 하프라인 쪽에 남습니다.",
}


def shape_entry(key: str) -> dict:
    pos = SHAPES_M[key]
    players = []
    for slot in SLOTS:
        if slot not in pos:
            continue
        xm, ym = pos[slot]
        x, y = pct(xm, ym)
        players.append({"slot": slot, "x": round(x, 1), "y": round(y, 1), "channel": channel_of(y), "observed_ratio": round(0.62 + 0.035 * (sum(map(ord, slot + key)) % 10), 2)})
    m = match_formation([pos[s] for s in SLOTS if s in pos])
    entry = {
        "closest_formation": m.name if m else REST_LABEL.get(key, ""),
        "detail_positioning_text": DETAIL_TEXT[key],
        "sample_frames": SAMPLE_FRAMES[key],
        "players": players,
    }
    if m:
        entry["formation_distance_m"] = m.distance_m
    return entry


# ---------------------------------------------------------------------------------------------------
# Pattern animation DSL: a base shape for each team, ball waypoints, and per-player offsets over time.
OPP_433 = {"o_LB": (80, 60), "o_LCB": (84, 42), "o_RCB": (84, 26), "o_RB": (80, 8), "o_DM": (72, 34),
           "o_LCM": (63, 45), "o_RCM": (63, 23), "o_LW": (56, 58), "o_ST": (50, 34), "o_RW": (56, 10)}


def lerp_track(keys: list[tuple[float, float, float]], t: float) -> tuple[float, float]:
    if t <= keys[0][0]:
        return keys[0][1], keys[0][2]
    for (t0, x0, y0), (t1, x1, y1) in zip(keys, keys[1:]):
        if t <= t1:
            w = (t - t0) / max(1e-6, t1 - t0)
            w = w * w * (3 - 2 * w)  # ease in-out
            return x0 + (x1 - x0) * w, y0 + (y1 - y0) * w
    return keys[-1][1], keys[-1][2]


def build_animation(spec: dict) -> dict:
    dur = spec["duration"]
    home_base = spec["home"]
    away_base = spec.get("away", OPP_433)
    ball_keys = spec["ball"]
    moves = spec.get("moves", {})
    away_moves = spec.get("away_moves", {})
    frames = []
    n = int(round(dur * FPS)) + 1
    bx0, by0 = ball_keys[0][1], ball_keys[0][2]
    for i in range(n):
        t = round(i / FPS, 2)
        bx, by = lerp_track(ball_keys, t)
        shift_y_home = (by - by0) * 0.35
        shift_x_home = (bx - bx0) * 0.25
        home = []
        for slot, (x, y) in home_base.items():
            if slot in moves:
                x, y = lerp_track(moves[slot], t)
            else:
                x, y = x + shift_x_home, y + shift_y_home
            home.append((slot, x, y))
        away = []
        for slot, (x, y) in away_base.items():
            if slot in away_moves:
                x, y = lerp_track(away_moves[slot], t)
            else:
                # the opposing block slides towards the ball
                x, y = x + (bx - bx0) * 0.3, y + (by - by0) * 0.4
            away.append((slot, x, y))

        def item(slot: str, x: float, y: float) -> dict:
            far = math.hypot(x - bx, y - by) > spec.get("observed_radius", 40)
            px, py = pct(x, y)
            return {"id": slot.replace("o_", ""), "x": round(clamp_pct(px), 1), "y": round(clamp_pct(py), 1), "status": "inferred" if far else "observed"}

        bp = pct(bx, by)
        frames.append({
            "t": t,
            "ball": [round(clamp_pct(bp[0]), 1), round(clamp_pct(bp[1]), 1)],
            "home": [item(s, x, y) for s, x, y in home],
            "away": [item(s, x, y) for s, x, y in away],
        })
    anns = []
    for a in spec.get("annotations", []):
        coords = [[round(c, 1) for c in pct(x, y)] for x, y in a["coords"]]
        anns.append({"from_t": a["from_t"], "to_t": a["to_t"], "type": a["type"], "coords": coords, **({"label": a["label"]} if "label" in a else {})})
    return {"fps": FPS, "duration_sec": dur, "frames": frames, "annotations": anns}


def passes_from(ball: list[tuple[float, float, float]], label_from: int = 1) -> list[dict]:
    """A pass arrow for every ball waypoint leg longer than 8 m."""
    out = []
    for (t0, x0, y0), (t1, x1, y1) in zip(ball, ball[1:]):
        if math.hypot(x1 - x0, y1 - y0) >= 8 and t1 - t0 <= 2.2:
            out.append({"from_t": t0, "to_t": t1 + 1.0, "type": "pass", "coords": [(x0, y0), (x1, y1)]})
    return out


IP = SHAPES_M["in_poss_first_third"]
IM = SHAPES_M["in_poss_middle_third"]
IF = SHAPES_M["in_poss_final_third"]
OH = SHAPES_M["out_poss_final_third_high"]
OM = SHAPES_M["out_poss_middle_third_mid"]
OL = SHAPES_M["out_poss_first_third_low"]
OPP_BUILD = {"o_LB": (78, 62), "o_LCB": (92, 44), "o_RCB": (92, 24), "o_RB": (78, 6), "o_DM": (80, 34),
             "o_LCM": (68, 46), "o_RCM": (68, 22), "o_LW": (55, 60), "o_ST": (52, 34), "o_RW": (55, 8)}
OPP_ATTACK = {"o_LB": (55, 62), "o_LCB": (62, 44), "o_RCB": (62, 24), "o_RB": (55, 6), "o_DM": (48, 34),
              "o_LCM": (36, 44), "o_RCM": (36, 24), "o_LW": (24, 60), "o_ST": (18, 34), "o_RW": (24, 8)}
OPP_LOW = {"o_LB": (40, 62), "o_LCB": (44, 44), "o_RCB": (44, 24), "o_RB": (40, 6), "o_DM": (34, 34),
           "o_LCM": (24, 46), "o_RCM": (24, 22), "o_LW": (16, 58), "o_ST": (12, 34), "o_RW": (16, 10)}
OPP_DEEP = {"o_LB": (92, 60), "o_LCB": (95, 42), "o_RCB": (95, 26), "o_RB": (92, 8), "o_DM": (85, 34),
            "o_LCM": (82, 46), "o_RCM": (82, 22), "o_LW": (76, 58), "o_ST": (66, 34), "o_RW": (76, 10)}


def pattern(pid: str, title: str, count: int, pct_: float, desc: str, stamps: list[str], spec: dict) -> dict:
    spec.setdefault("annotations", passes_from(spec["ball"]))
    return {"id": pid, "title": title, "frequency_count": count, "frequency_pct": pct_, "tactical_description": desc, "timestamps": stamps, "animation": build_animation(spec)}


def patterns() -> dict[str, list[dict]]:
    P: dict[str, list[dict]] = {}

    ball = [(0, 12, 22), (1.6, 27, 41), (3.2, 42, 48), (4.8, 60, 63), (7.0, 72, 62), (9.0, 82, 52)]
    P["build_up_first_third"] = [
        pattern("bu1", "RB 안쪽 이동 → RCM → RW 측면 전개", 14, 38.9,
                "센터백이 공을 잡으면 RB가 6번 옆으로 들어와 첫 패스를 받습니다. 상대 윙어가 RB를 따라 안으로 좁혀 오면 RCM이 오른쪽 하프스페이스로 내려와 벽 역할을 하고, 바깥에 고정된 RW에게 한 번에 연결합니다. 상대 풀백이 RW에게 나오는 순간 RCM이 그 뒷공간으로 침투하는 것까지가 한 세트입니다.",
                ["03:12", "11:47", "18:05", "29:40", "41:18", "52:33", "66:09"],
                {"duration": 10.0, "home": IP, "away": OPP_BUILD, "ball": ball,
                 "moves": {"RB": [(0, 28, 40), (1.6, 27, 41), (4, 36, 44)], "CM": [(0, 27, 28), (1.6, 26, 25), (5, 36, 24)], "RCM": [(0, 44, 48), (3.2, 42, 48), (6.5, 66, 56), (9, 80, 54)],
                           "RW": [(0, 59, 64), (4.8, 60, 63), (7.0, 72, 62), (9, 76, 63)]},
                 "annotations": passes_from(ball) + [{"from_t": 4.8, "to_t": 9.5, "type": "run", "coords": [(43, 48), (60, 54), (80, 54)], "label": "RCM 뒷공간 침투"}]}),
        pattern("bu2", "골키퍼 포함 3-2 빌드업 → 반대 전환", 9, 25.0,
                "상대가 한쪽으로 압박을 몰면 골키퍼까지 공을 돌려 센터백 2명과 3명을 만들고, 반대쪽 센터백이 LB에게 넓게 전환합니다. LW가 안쪽으로 들어오며 상대 풀백을 끌어내 LB가 전진할 공간을 엽니다.",
                ["06:51", "24:10", "37:22", "58:47", "77:30"],
                {"duration": 10.0, "home": IP, "away": OPP_BUILD,
                 "ball": [(0, 12, 47), (1.6, 4, 34), (3.2, 12, 21), (5.2, 26, 7), (7.4, 44, 9), (9.5, 52, 18)],
                 "moves": {"LB": [(0, 26, 7), (5.2, 26, 7), (9.5, 46, 8)], "LW": [(0, 58, 5), (5, 58, 7), (9.5, 54, 18)]},
                 "away_moves": {"o_LW": [(0, 55, 60), (2, 30, 50), (5, 25, 40)], "o_ST": [(0, 52, 34), (2, 20, 40), (5, 18, 30)]}}),
    ]

    ball = [(0, 45, 28), (1.5, 46, 41), (3.0, 62, 47), (4.6, 64, 63), (6.4, 78, 60), (8.0, 86, 45)]
    P["progression_middle_third"] = [
        pattern("pm1", "오른쪽 삼각형(RB·RCM·RW)으로 라인 넘기", 18, 42.9,
                "6번이 RB에게 짧게 주면 RCM이 상대 미드필드 라인 뒤에서 몸을 열고 받습니다. RW가 바깥에서 상대 풀백을 고정하고 있어 RCM→RW로 이어지면 상대 미드필드 라인 2개를 한 번에 넘깁니다. 마지막은 RW의 컷백 또는 RCM의 하프스페이스 침투입니다.",
                ["08:33", "14:02", "22:47", "31:16", "47:55", "55:10", "63:28", "79:41"],
                {"duration": 9.0, "home": IM, "ball": ball,
                 "moves": {"RCM": [(0, 62, 46), (3.0, 62, 47), (5, 70, 50), (8, 84, 47)], "RW": [(0, 66, 62), (4.6, 64, 63), (6.4, 78, 60), (8.5, 80, 61)]},
                 "annotations": passes_from(ball) + [{"from_t": 4.6, "to_t": 8.5, "type": "run", "coords": [(62, 47), (72, 50), (86, 46)], "label": "RCM 하프스페이스 침투"}]}),
        pattern("pm2", "ST 내려와 받기 → 8번 전진 패스", 13, 31.0,
                "ST가 상대 6번 뒤로 내려오면 상대 센터백 한 명이 따라 나옵니다. 그때 생긴 뒷공간으로 LCM이 뛰어들고, ST는 원터치로 LCM에게 내줍니다. 상대 센터백이 따라 나오지 않으면 ST가 돌아서서 직접 전진합니다.",
                ["10:20", "19:44", "35:08", "49:36", "61:12", "84:03"],
                {"duration": 8.0, "home": IM, "ball": [(0, 46, 28), (1.6, 60, 33), (3.0, 66, 25), (5.0, 82, 26)],
                 "moves": {"ST": [(0, 71, 34), (1.6, 61, 33), (4, 70, 36)], "LCM": [(0, 61, 22), (3.0, 66, 25), (5.0, 82, 26)]},
                 "away_moves": {"o_RCB": [(0, 84, 26), (1.6, 70, 32), (4, 74, 30)]}}),
    ]

    P["final_third_attack"] = [
        pattern("fa1", "왼쪽 LB 오버랩 → 컷백", 11, 36.7,
                "LW가 안쪽으로 공을 몰고 들어오면 LB가 바깥으로 오버랩합니다. 상대 풀백이 LW를 막으면 LB에게 열어 주고, LB는 골라인 근처에서 페널티 스폿 쪽으로 낮게 컷백합니다. 박스 안에서는 ST가 니어, RCM이 컷백 지점, RW가 파 포스트를 채웁니다.",
                ["16:30", "27:12", "44:51", "70:18", "88:02"],
                {"duration": 8.0, "home": IF, "ball": [(0, 84, 9), (1.4, 88, 16), (3.0, 96, 6), (4.8, 102, 12), (6.2, 92, 30)],
                 "moves": {"LW": [(0, 85, 6), (1.4, 88, 16), (4, 90, 22)], "LB": [(0, 70, 7), (3.0, 96, 6), (4.8, 101, 10)],
                           "ST": [(0, 92, 34), (5, 98, 28)], "RCM": [(0, 83, 45), (6.2, 92, 31)], "RW": [(0, 87, 63), (6, 99, 44)]},
                 "annotations": [{"from_t": 1.4, "to_t": 4.0, "type": "pass", "coords": [(88, 16), (96, 6)]},
                                 {"from_t": 4.8, "to_t": 7.0, "type": "pass", "coords": [(102, 12), (92, 30)], "label": "컷백"},
                                 {"from_t": 0, "to_t": 3.5, "type": "run", "coords": [(70, 7), (86, 4), (96, 6)], "label": "LB 오버랩"}]}),
    ]

    P["high_press_triggers"] = [
        pattern("hp1", "상대 CB→풀백 패스가 압박 신호", 12, 46.2,
                "ST가 공을 가진 센터백의 반대쪽 센터백 패스 길을 막으며 곡선으로 압박해 공을 한쪽으로 몹니다. 상대 센터백이 풀백에게 패스하는 순간이 신호입니다. 같은 쪽 윙어가 풀백에게 뛰어나가고, 8번이 상대 미드필더를, RB가 상대 윙어를 따라 올라가 측면에 가둡니다.",
                ["05:40", "12:58", "26:21", "39:47", "50:05", "68:44"],
                {"duration": 7.0, "home": OH, "away": OPP_BUILD, "ball": [(0, 92, 44), (1.4, 92, 24), (3.0, 79, 7), (5.0, 82, 12)],
                 "moves": {"ST": [(0, 86, 34), (1.4, 88, 30), (3, 86, 22)], "RW": [(0, 79, 50), (3.0, 82, 14), (5, 81, 10)],
                           "RCM": [(0, 68, 44), (3.0, 72, 28), (5, 74, 22)], "RB": [(0, 46, 58), (3.0, 58, 30), (5, 62, 18)]},
                 "annotations": [{"from_t": 3.0, "to_t": 7.0, "type": "press_zone", "coords": [(70, 2), (90, 2), (90, 26), (70, 26)], "label": "압박 함정"},
                                 {"from_t": 1.4, "to_t": 3.6, "type": "pass", "coords": [(92, 24), (79, 7)]}]}),
    ]

    P["mid_block_control"] = [
        pattern("mb1", "측면으로 몰아 3명이 가두기", 16, 50.0,
                "4-1-4-1 중블록에서 중앙 패스 길을 먼저 막고 상대를 측면으로 보냅니다. 공이 측면에 가면 같은 쪽 윙어가 바깥에서 압박하고, 8번이 안쪽 패스 길을, 풀백이 뒤쪽을 막아 삼각형으로 가둡니다. 반대쪽 윙어는 중앙 쪽으로 좁혀 들어옵니다.",
                ["09:15", "20:37", "33:02", "45:48", "57:19", "71:40", "86:55"],
                {"duration": 8.0, "home": OM, "away": OPP_ATTACK, "ball": [(0, 48, 34), (1.6, 55, 60), (3.4, 40, 62)],
                 "moves": {"RW": [(0, 44, 57), (3.4, 44, 63)], "RCM": [(0, 43, 42), (3.4, 38, 54)], "RB": [(0, 25, 57), (3.4, 33, 62)],
                           "LW": [(0, 44, 11), (3.4, 45, 28)]},
                 "annotations": [{"from_t": 3.0, "to_t": 8.0, "type": "press_zone", "coords": [(32, 50), (50, 50), (50, 68), (32, 68)], "label": "측면 가두기"},
                                 {"from_t": 0, "to_t": 2.4, "type": "pass", "coords": [(48, 34), (55, 60)]}]}),
    ]

    P["low_block_defense"] = [
        pattern("lb1", "박스 앞 6명 라인 + 컷백 차단", 8, 53.3,
                "공이 측면 깊숙이 들어가면 같은 쪽 윙어가 풀백 앞까지 내려와 수비 라인이 6명이 됩니다. 6번은 페널티 스폿 앞 컷백 지점을 지키고, 반대쪽 8번이 박스 모서리로 내려와 세컨드볼을 대비합니다.",
                ["23:58", "42:11", "74:26", "89:37"],
                {"duration": 8.0, "home": OL, "away": OPP_LOW, "ball": [(0, 24, 20), (1.6, 14, 6), (3.6, 4, 12), (5.4, 11, 30)],
                 "moves": {"LW": [(0, 28, 9), (3.6, 12, 8)], "CM": [(0, 19, 34), (4, 12, 31)], "RCM": [(0, 24, 45), (4, 18, 42)]},
                 "annotations": [{"from_t": 3.6, "to_t": 6.4, "type": "pass", "coords": [(4, 12), (11, 30)], "label": "컷백"},
                                 {"from_t": 2.0, "to_t": 8.0, "type": "press_zone", "coords": [(6, 22), (18, 22), (18, 46), (6, 46)], "label": "컷백 지점"}]}),
    ]

    P["transition_a2d"] = [
        pattern("ad1", "공 잃은 직후 5초 역압박", 15, 55.6,
                "1) 공을 잃은 순간: 가장 가까운 2명이 즉시 공 쪽으로 압박합니다.\n2) 1~2초: 3-2 레스트 디펜스의 CM·RB가 상대 첫 전진 패스 길(중앙)을 막습니다.\n3) 3~4초: 반대쪽 8번이 좁혀 들어와 공 주변 수적 우위를 만듭니다.\n4) 5초 안에 못 뺏으면: 압박을 멈추고 4-1-4-1 중블록으로 물러납니다.",
                ["07:04", "17:29", "28:55", "36:40", "48:12", "60:31", "73:09", "85:20"],
                {"duration": 8.0, "home": IF, "away": OPP_DEEP, "ball": [(0, 84, 40), (1.0, 80, 38), (2.4, 76, 30), (4.2, 78, 26)],
                 "moves": {"RCM": [(0, 83, 45), (1.4, 80, 40), (3, 75, 37)], "ST": [(0, 93, 34), (1.6, 85, 33), (3, 81, 31)],
                           "LCM": [(0, 82, 22), (3.0, 77, 23), (4.5, 78, 22)], "CM": [(0, 62, 27), (2.4, 67, 29)], "RB": [(0, 61, 40), (2.4, 65, 40)]},
                 "annotations": [{"from_t": 0.5, "to_t": 5.0, "type": "press_zone", "coords": [(70, 22), (88, 22), (88, 46), (70, 46)], "label": "5초 역압박"}]}),
    ]

    P["transition_d2a"] = [
        pattern("da1", "공 뺏은 뒤 RW 쪽 빠른 전환", 10, 45.5,
                "1) 공을 뺏은 순간: 첫 패스는 남아 있던 ST에게 바로 앞으로 보냅니다.\n2) 1~2초: ST가 등지고 받아 RW에게 열어 줍니다.\n3) 3~4초: RW가 측면으로 운반하고 LCM·LW가 박스로 침투합니다.\n4) 6초 안에 슈팅 또는 크로스로 마무리합니다. 막히면 RB·CM에게 돌려 공격을 다시 만듭니다.",
                ["13:48", "25:33", "40:02", "54:57", "69:11"],
                {"duration": 8.0, "home": OM, "away": OPP_ATTACK, "ball": [(0, 34, 30), (1.4, 58, 34), (3.0, 62, 58), (5.2, 84, 60), (6.6, 96, 40)],
                 "moves": {"ST": [(0, 58, 34), (1.4, 58, 34), (4, 76, 36), (6.6, 96, 38)], "RW": [(0, 44, 57), (3.0, 62, 58), (5.2, 84, 60)],
                           "LCM": [(0, 43, 26), (6.6, 90, 28)], "LW": [(0, 44, 11), (6.6, 92, 18)]},
                 "annotations": passes_from([(0, 34, 30), (1.4, 58, 34), (3.0, 62, 58), (5.2, 84, 60), (6.6, 96, 40)]) + [{"from_t": 3.0, "to_t": 7.5, "type": "run", "coords": [(43, 26), (66, 26), (90, 28)], "label": "LCM 박스 침투"}]}),
    ]

    P["set_pieces"] = [
        pattern("sp1", "오른쪽 코너킥: 니어 스크린 → 파 포스트", 6, 40.0,
                "1) 배치: 4명이 페널티 스폿 근처에 모여 있고 1명은 골키퍼 앞을 막습니다.\n2) 출발: 키커가 손을 들면 4명이 동시에 흩어집니다.\n3) 스크린: LCB가 니어 쪽 대인 수비수의 길을 막습니다.\n4) 목표: RCB가 파 포스트로 돌아 들어가 헤더합니다.\n5) 세컨드볼: CM·RB는 박스 밖에서 흘러나온 공과 역습을 대비합니다.",
                ["21:05", "46:39", "80:12"],
                {"duration": 7.0, "home": {"LCB": (92, 30), "RCB": (92, 36), "ST": (93, 33), "LCM": (91, 39), "RW": (104, 66), "LW": (99, 32),
                                           "CM": (78, 34), "RB": (80, 48), "LB": (62, 20), "RCM": (84, 22)},
                 "away": {"o_LB": (100, 30), "o_LCB": (98, 34), "o_RCB": (98, 38), "o_RB": (101, 41), "o_DM": (96, 30),
                          "o_LCM": (94, 44), "o_RCM": (93, 26), "o_LW": (89, 34), "o_ST": (70, 34), "o_RW": (102, 60)},
                 "ball": [(0, 104, 67), (1.6, 104, 67), (3.4, 99, 26)],
                 "moves": {"LCB": [(0, 92, 30), (1.6, 92, 30), (2.6, 97, 40)], "RCB": [(0, 92, 36), (1.6, 92, 36), (3.4, 99, 26)],
                           "ST": [(0, 93, 33), (1.6, 93, 33), (3, 100, 36)], "LCM": [(0, 91, 39), (1.6, 91, 39), (3, 93, 46)]},
                 "observed_radius": 60,
                 "annotations": [{"from_t": 1.6, "to_t": 4.4, "type": "pass", "coords": [(104, 67), (99, 26)], "label": "인스윙 크로스"},
                                 {"from_t": 1.6, "to_t": 4.0, "type": "run", "coords": [(92, 36), (95, 30), (99, 26)], "label": "RCB 파 포스트"},
                                 {"from_t": 1.6, "to_t": 4.0, "type": "run", "coords": [(92, 30), (97, 40)], "label": "LCB 스크린"}]}),
    ]
    return P


def build() -> dict:
    shapes = {k: shape_entry(k) for k in SHAPES_M}
    return {
        "schema": "tactix.report/1",
        "generated_by": "scripts/make_sample_report.py (가상 경기 샘플)",
        "meta": {
            "team_name": "TactiX FC",
            "opponent": "샘플 상대팀",
            "video_source": "샘플 데이터 (가상 경기, 실제 영상 아님)",
            "camera_type": "broadcast",
            "analyzed_minutes": 92.5,
            "avg_observed_players": 13.4,
            "team_color": "#22e1ff",
            "opponent_color": "#ff5d8f",
            "notes": "중계화면 기준. 화면 밖 선수 위치는 추론값이라 애니메이션에서 반투명 점선으로 표시합니다.",
        },
        "layer1_identity": {
            "tactical_axes": {"control_chaos": 48, "high_deep": 22, "quadrant_label": "통제형 · 중상단 블록"},
            "block_metrics": {"avg_defensive_line_m": 37.2, "vertical_compactness_m": 31.4, "horizontal_width_m": 46.8,
                              "channel_usage_pct": [17.5, 15.2, 24.1, 26.3, 16.9]},
            "slot_hubs": [
                {"slot": "RB", "role_label": "인버티드 빌드업 허브", "centrality_note": "공격 시 6번 옆으로 들어와 첫 전진 패스의 31%를 받습니다. RB를 막으면 빌드업이 왼쪽 센터백 쪽으로 몰립니다.", "involvement_pct": 18.4},
                {"slot": "RCM", "role_label": "하프스페이스 연결고리", "centrality_note": "오른쪽 하프스페이스에서 라인 사이 패스를 가장 많이 받고, RW·ST로 가는 패스의 출발점입니다.", "involvement_pct": 16.1},
                {"slot": "CM", "role_label": "중앙 방향 전환", "centrality_note": "왼쪽으로 공을 돌리는 반대 전환의 대부분이 CM을 거칩니다. 공을 잃은 뒤 역압박의 첫 번째 선수이기도 합니다.", "involvement_pct": 14.7},
            ],
            "executive_summary": [
                "공을 가지면 RB가 안으로 들어와 3-2-5를 만들고, 오른쪽 RB·RCM·RW 삼각형으로 전진합니다 (전진 패턴의 43%).",
                "공이 없을 때는 4-1-4-1 중블록(수비 라인 약 24m)으로 측면에 몰아 가두고, 상대 CB→풀백 패스를 신호로 전방 압박합니다.",
                "약점은 RB가 안으로 들어간 뒤의 오른쪽 측면 뒷공간입니다. 공을 잃은 직후 5초 역압박이 풀리면 이 공간으로 역습을 허용합니다.",
            ],
        },
        "layer2_avg_shapes": shapes,
        "layer3_patterns": patterns(),
    }


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    data = build()
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024} KB)")
    for k, v in data["layer2_avg_shapes"].items():
        print(f"  {k:28s} {v['closest_formation']:12s} {v.get('formation_distance_m', '')}")


if __name__ == "__main__":
    main()
