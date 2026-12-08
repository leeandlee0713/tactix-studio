"""Role-slot assignment (FCY assignRoles port) & position labeling (SPEC 8.3)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment

from app.analytics.formation import split_lines_dp
from app.config import PITCH_L, PITCH_W, analytics_config
from app.positions import position_ko


@dataclass
class FCYRoleAssignment:
    K: int
    means: np.ndarray        # (K, 2) zero-centered relative slot offsets
    offsets: list[np.ndarray | None]  # per-frame team centroid (2,)
    valid: np.ndarray        # (N,) bool
    assign: list[np.ndarray] # per-frame slot index array (-1 if unassigned)
    rate: np.ndarray         # (K,) observation rate across valid frames
    n_valid: int


def assign_roles_fcy(
    frame_pts: list[np.ndarray],
    max_k: int = 10,
    gate_m: float = 28.0,
    iterations: int = 10,
    k_quantile: float = 0.8,
) -> FCYRoleAssignment | None:
    """
    Exact Python port of FCY `assignRoles` (js_analysis.js:123-197).
    `frame_pts` is a list of (n_i, 2) float64 arrays of outfield player coords.
    """
    n_frames = len(frame_pts)
    counts = [len(p) for p in frame_pts]
    nz = sorted(c for c in counts if c > 0)
    if not nz:
        return None

    q_idx = min(len(nz) - 1, int(np.floor(k_quantile * len(nz))))
    K = max(1, min(max_k, int(round(nz[q_idx]))))

    exact = [i for i, c in enumerate(counts) if c == K]
    init = exact[len(exact) >> 1] if exact else -1
    if init < 0:
        best = float("inf")
        for i, c in enumerate(counts):
            if K < c < best:
                best = c
                init = i
    if init < 0:
        # Fallback if all frames have < K players
        init = int(np.argmax(counts))
        K = min(K, counts[init])
    if K <= 0:
        return None

    p0 = frame_pts[init][:K]
    c0 = np.mean(p0, axis=0)
    means = (p0 - c0).copy()

    offsets: list[np.ndarray | None] = [
        np.mean(p, axis=0) if len(p) > 0 else None for p in frame_pts
    ]
    assign: list[np.ndarray] = [np.full(len(p), -1, dtype=np.int32) for p in frame_pts]
    gate = gate_m * gate_m

    for _ in range(iterations):
        sx = np.zeros(K, dtype=np.float64)
        sy = np.zeros(K, dtype=np.float64)
        cn = np.zeros(K, dtype=np.float64)

        for i in range(n_frames):
            P = frame_pts[i]
            n = len(P)
            if n == 0 or offsets[i] is None:
                continue
            o = offsets[i]
            size = max(n, K)
            cost = np.full((size, size), gate, dtype=np.float64)
            # Vectorized pairwise squared distance from centered points to slot means
            diff = (P[:, None, :] - o[None, None, :]) - means[None, :, :]
            d2 = np.sum(diff * diff, axis=2)
            cost[:n, :K] = np.minimum(gate, d2)

            row_ind, col_ind = linear_sum_assignment(cost)
            ox = 0.0
            oy = 0.0
            m = 0
            for r, c in zip(row_ind, col_ind):
                if r >= n:
                    continue
                if c < K and cost[r, c] < gate:
                    assign[i][r] = int(c)
                    ox += float(P[r, 0] - means[c, 0])
                    oy += float(P[r, 1] - means[c, 1])
                    m += 1
                else:
                    assign[i][r] = -1

            if m >= 2:
                offsets[i] = np.array([ox / m, oy / m], dtype=np.float64)

            cur_o = offsets[i]
            for r in range(n):
                c = int(assign[i][r])
                if c >= 0:
                    sx[c] += float(P[r, 0] - cur_o[0])
                    sy[c] += float(P[r, 1] - cur_o[1])
                    cn[c] += 1.0

        for k in range(K):
            if cn[k] > 0:
                means[k, 0] = sx[k] / cn[k]
                means[k, 1] = sy[k] / cn[k]
        means -= np.mean(means, axis=0)

    valid = np.zeros(n_frames, dtype=bool)
    rate = np.zeros(K, dtype=np.float64)
    min_valid = min(3, K)
    for i in range(n_frames):
        m = int(np.sum(assign[i] >= 0))
        if m >= min_valid:
            valid[i] = True
        for c in assign[i]:
            if c >= 0:
                rate[int(c)] += 1.0
    n_valid = int(np.sum(valid))
    rate /= max(1, n_valid)

    return FCYRoleAssignment(
        K=K,
        means=means,
        offsets=offsets,
        valid=valid,
        assign=assign,
        rate=rate,
        n_valid=n_valid,
    )


def _label_line(
    line_indices: list[int],
    coords: list[tuple[float, float]],
    line_kind: str,
) -> list[str]:
    """Label players in a single line (sorted y ascending: left -> right) per SPEC 8.3.2."""
    n = len(line_indices)
    ys = [coords[i][1] for i in line_indices]
    left_wide = ys[0] < 13.84 if n > 0 else False
    right_wide = ys[-1] >= 54.16 if n > 0 else False

    if line_kind == "DEF":
        table = {
            1: ["CB"],
            2: ["LB", "RB"] if (left_wide and right_wide) else ["LCB", "RCB"],
            3: ["LB", "CB", "RB"] if (left_wide and right_wide) else ["LCB", "CB", "RCB"],
            4: ["LB", "LCB", "RCB", "RB"],
            5: ["LWB", "LCB", "CB", "RCB", "RWB"],
        }
    elif line_kind == "DM":
        table = {
            1: ["DM"],
            2: ["LDM", "RDM"],
            3: ["LDM", "DM", "RDM"],
            4: ["LM", "LDM", "RDM", "RM"],
            5: ["LM", "LDM", "DM", "RDM", "RM"],
        }
    elif line_kind == "AM":
        table = {
            1: ["CAM"],
            2: ["LAM", "RAM"],
            3: ["LAM", "CAM", "RAM"],
            4: ["LW", "LAM", "RAM", "RW"] if (left_wide and right_wide) else ["LAM", "LCM", "RCM", "RAM"],
            5: ["LM", "LAM", "CAM", "RAM", "RM"],
        }
    elif line_kind == "MID":
        table = {
            1: ["CM"],
            2: ["LM", "RM"] if (left_wide and right_wide) else ["LCM", "RCM"],
            3: ["LM", "CM", "RM"] if (left_wide and right_wide) else ["LCM", "CM", "RCM"],
            4: ["LM", "LCM", "RCM", "RM"],
            5: ["LM", "LCM", "CM", "RCM", "RM"],
        }
    else:  # FWD
        table = {
            1: ["ST"],
            2: ["LW", "RW"] if (left_wide and right_wide) else ["LST", "RST"],
            3: ["LW", "ST", "RW"],
            4: ["LW", "LST", "RST", "RW"],
            5: ["LW", "LST", "ST", "RST", "RW"],
        }

    if n in table:
        return list(table[n])
    # Fallback for >5 players in one line
    base = table[5]
    return [base[min(len(base) - 1, int(i * len(base) / n))] for i in range(n)]


def assign_traditional_numbers(
    groups_back_to_front: list[list[int]],
    has_gk: bool = True,
) -> dict[int, int]:
    """Port FCY traditional jersey placement (js_analysis.js:241-268)."""
    used = {1} if has_gk else set()
    nums: dict[int, int] = {}

    def take(cands: list[int]) -> int:
        for v in cands:
            if v not in used:
                used.add(v)
                return v
        v = 2
        while v in used:
            v += 1
        used.add(v)
        return v

    def set_line(g: list[int], wide: tuple[int, int], central: list[int]) -> None:
        L = len(g)
        for i, k in enumerate(g):
            if L >= 3 and i == 0:
                nums[k] = take([wide[0]])
            elif L >= 3 and i == L - 1:
                nums[k] = take([wide[1]])
        for k in g:
            if k not in nums:
                nums[k] = take(central)

    num_groups = len(groups_back_to_front)
    if num_groups >= 2:
        set_line(groups_back_to_front[0], (3, 2), [4, 5, 6])
    if num_groups >= 3:
        fw = groups_back_to_front[-1]
        if len(fw) == 1:
            nums[fw[0]] = take([9])
        elif len(fw) == 2:
            nums[fw[0]] = take([9])
            nums[fw[1]] = take([10])
        else:
            set_line(fw, (11, 7), [9, 10])
    start_mid = 1 if num_groups >= 2 else 0
    end_mid = num_groups - 1 if num_groups >= 3 else num_groups
    for g_idx in range(end_mid - 1, start_mid - 1, -1):
        set_line(groups_back_to_front[g_idx], (11, 7), [10, 8, 6, 4, 5])
    return nums


def label_slots_and_lines(
    slot_coords: list[tuple[float, float]],
    cfg: dict[str, Any] | None = None,
) -> tuple[list[str], list[int], dict[int, int], list[list[int]]]:
    """
    Given K outfield slot positions (x: def->att, y: left->right),
    return (positions_per_slot, line_group_per_slot [1=front..L=back], default_nums, groups_back_to_front).
    """
    n = len(slot_coords)
    if n == 0:
        return [], [], {}, []
    fc = analytics_config(cfg)["formation"]
    cost_per_player = float(fc["four_line_cost_per_player"])
    cost_ratio = float(fc["four_line_cost_ratio"])

    order = sorted(range(n), key=lambda i: slot_coords[i][0])
    xs_sorted = [slot_coords[i][0] for i in order]

    if n <= 3:
        sizes = [n]
    else:
        s3 = split_lines_dp(xs_sorted, 3)
        sizes = s3.sizes
        if n >= 8:
            s4 = split_lines_dp(xs_sorted, 4)
            if (s3.cost / n) > cost_per_player and s4.cost < (s3.cost * cost_ratio):
                sizes = s4.sizes

    groups_b2f: list[list[int]] = []
    at = 0
    for sz in sizes:
        grp = sorted(order[at : at + sz], key=lambda i: slot_coords[i][1])
        groups_b2f.append(grp)
        at += sz

    num_lines = len(groups_b2f)
    if num_lines == 1:
        kinds = ["MID"]
    elif num_lines == 2:
        kinds = ["DEF", "FWD"]
    elif num_lines == 3:
        kinds = ["DEF", "MID", "FWD"]
    else:
        kinds = ["DEF", "DM", "AM", "FWD"]

    pos_out = [""] * n
    lg_out = [0] * n
    for idx_b2f, (grp, kind) in enumerate(zip(groups_b2f, kinds)):
        # SPEC 5.4: line_group 1..L front-to-back
        lg = num_lines - idx_b2f
        labels = _label_line(grp, slot_coords, kind)
        for slot_i, lbl in zip(grp, labels):
            pos_out[slot_i] = lbl
            lg_out[slot_i] = lg

    default_nums = assign_traditional_numbers(groups_b2f, has_gk=True)
    return pos_out, lg_out, default_nums, groups_b2f


def analyze_team_roles(
    team_df: pd.DataFrame,
    frame_states: pd.DataFrame,
    valid_timestamps: set[float],
    team: str,
    roster_map: dict[int, dict[str, Any]] | None = None,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Full role learning, position labeling, player position shares,
    and per-row `role_slot` assignment for a single team (in team-relative coords).
    """
    ac = analytics_config(cfg)
    rc = ac["roles"]
    max_field = int(rc["max_field_slots"])
    k_q = float(rc["k_quantile"])
    gate_m = float(rc["gate_m"])
    iters = int(rc["iterations"])
    free_thr = float(rc["free_role_threshold"])
    min_obs_ratio = float(ac["formation"]["min_slot_observed_ratio"])

    if team_df.empty or frame_states.empty:
        return {
            "roles": [],
            "players": [],
            "row_slots": {},
            "slot_groups_all": [],
            "slot_groups_in": [],
            "slot_groups_out": [],
            "K": 0,
            "frames_used": 0,
            "mean_visible": 0.0,
        }

    # Build state lookup
    state_map = dict(zip(frame_states["t"].astype(float), frame_states["state"].astype(str)))
    all_ts = sorted(float(t) for t in frame_states["t"].unique())
    valid_ts = [t for t in all_ts if t in valid_timestamps]
    if not valid_ts:
        valid_ts = all_ts

    # Outfield players grouped by timestamp (only valid timestamps)
    outfield = team_df[team_df["cls"] == "player"].copy()
    gk_df = team_df[team_df["cls"] == "goalkeeper"].copy()

    pts_list: list[np.ndarray] = []
    meta_rows: list[list[tuple[int, int, float, float, int]]] = []  # (df_index, track_id, x, y, jersey)
    by_t = {float(k): grp for k, grp in outfield.groupby("t")}

    for t in valid_ts:
        grp = by_t.get(t)
        if grp is None or grp.empty:
            pts_list.append(np.empty((0, 2), dtype=np.float64))
            meta_rows.append([])
            continue
        pts_list.append(grp[["x", "y"]].to_numpy(dtype=np.float64))
        meta_rows.append(
            list(
                zip(
                    grp.index.tolist(),
                    grp["track_id"].astype(int).tolist(),
                    grp["x"].astype(float).tolist(),
                    grp["y"].astype(float).tolist(),
                    grp["jersey_num"].astype(int).tolist(),
                )
            )
        )

    fcy_res = assign_roles_fcy(
        pts_list,
        max_k=max_field,
        gate_m=gate_m,
        iterations=iters,
        k_quantile=k_q,
    )

    row_slots: dict[int, int] = {}
    # Assign GK rows to slot 0
    for idx in gk_df.index.tolist():
        row_slots[int(idx)] = 0

    if fcy_res is None:
        return {
            "roles": [],
            "players": [],
            "row_slots": row_slots,
            "slot_groups_all": [],
            "slot_groups_in": [],
            "slot_groups_out": [],
            "K": 0,
            "frames_used": 0,
            "mean_visible": 0.0,
        }

    K = fcy_res.K
    valid_offsets = [fcy_res.offsets[i] for i in range(len(valid_ts)) if fcy_res.valid[i] and fcy_res.offsets[i] is not None]
    avg_c = np.mean(valid_offsets, axis=0) if valid_offsets else np.array([PITCH_L / 2.0, PITCH_W / 2.0])

    # Collect per-slot and per-player statistics across valid frames
    slot_abs_pts: dict[int, list[tuple[float, float]]] = {k + 1: [] for k in range(K)}
    slot_in_pts: dict[int, list[tuple[float, float]]] = {k + 1: [] for k in range(K)}
    slot_out_pts: dict[int, list[tuple[float, float]]] = {k + 1: [] for k in range(K)}
    slot_player_counts: dict[int, dict[str, int]] = {k + 1: {} for k in range(K)}

    # Player key mapping using roster_map (if merged) else f"{team}#{track_id}"
    def resolve_player_key(tid: int, jersey: int) -> tuple[str, int | None, float | None, str, str | None]:
        if roster_map and tid in roster_map:
            r = roster_map[tid]
            return (
                r["player_key"],
                r.get("number"),
                1.0 if r.get("number") is not None else None,
                r.get("name", ""),
                r.get("position_override"),
            )
        j = jersey if jersey > 0 else None
        return (f"{team}#{tid}", j, 0.9 if j is not None else None, "", None)

    player_stats: dict[str, dict[str, Any]] = {}

    for i, t in enumerate(valid_ts):
        st = state_map.get(t, "loose")
        in_poss = st == team
        out_poss = st == ("away" if team == "home" else "home")
        asg = fcy_res.assign[i]
        for r_idx, (df_idx, tid, x, y, jersey) in enumerate(meta_rows[i]):
            slot0 = int(asg[r_idx])
            slot = slot0 + 1 if slot0 >= 0 else -1
            row_slots[int(df_idx)] = slot

            pk, r_num, r_jconf, r_name, r_override = resolve_player_key(tid, jersey)
            ps = player_stats.setdefault(
                pk,
                {
                    "player_key": pk,
                    "track_ids": set(),
                    "jerseys": [],
                    "name": r_name,
                    "override": r_override,
                    "r_num": r_num,
                    "all_pts": [],
                    "in_pts": [],
                    "out_pts": [],
                    "slot_counts": {},
                    "is_gk": False,
                },
            )
            ps["track_ids"].add(tid)
            if jersey > 0:
                ps["jerseys"].append(jersey)
            ps["all_pts"].append((x, y))
            if in_poss:
                ps["in_pts"].append((x, y))
            elif out_poss:
                ps["out_pts"].append((x, y))

            if slot > 0:
                slot_abs_pts[slot].append((x, y))
                if in_poss:
                    slot_in_pts[slot].append((x, y))
                elif out_poss:
                    slot_out_pts[slot].append((x, y))
                slot_player_counts[slot][pk] = slot_player_counts[slot].get(pk, 0) + 1
                ps["slot_counts"][slot] = ps["slot_counts"].get(slot, 0) + 1

    # Also register GK in player_stats if observed
    if not gk_df.empty:
        for row in gk_df.itertuples():
            tid = int(row.track_id)
            jersey = int(row.jersey_num)
            pk, r_num, _, r_name, r_override = resolve_player_key(tid, jersey)
            ps = player_stats.setdefault(
                pk,
                {
                    "player_key": pk,
                    "track_ids": set(),
                    "jerseys": [],
                    "name": r_name,
                    "override": r_override,
                    "r_num": r_num,
                    "all_pts": [],
                    "in_pts": [],
                    "out_pts": [],
                    "slot_counts": {},
                    "is_gk": True,
                },
            )
            ps["is_gk"] = True
            ps["track_ids"].add(tid)
            if jersey > 0:
                ps["jerseys"].append(jersey)
            ps["all_pts"].append((float(row.x), float(row.y)))
            st = state_map.get(float(row.t), "loose")
            if st == team:
                ps["in_pts"].append((float(row.x), float(row.y)))
            elif st == ("away" if team == "home" else "home"):
                ps["out_pts"].append((float(row.x), float(row.y)))
            ps["slot_counts"][0] = ps["slot_counts"].get(0, 0) + 1

    # Compute slot coordinates: use means + avg_c (gives smooth FCY-consistent centers even with partial visibility)
    slot_coords: list[tuple[float, float]] = []
    for k in range(K):
        mx = float(fcy_res.means[k, 0] + avg_c[0])
        my = float(fcy_res.means[k, 1] + avg_c[1])
        slot_coords.append((float(np.clip(mx, 0.5, PITCH_L - 0.5)), float(np.clip(my, 0.5, PITCH_W - 0.5))))

    pos_labels, line_groups, default_nums, groups_all = label_slots_and_lines(slot_coords, cfg=cfg)

    # Also compute phase-specific slot coords for in/out of possession formations
    in_coords: list[tuple[float, float]] = []
    out_coords: list[tuple[float, float]] = []
    in_indices: list[int] = []
    out_indices: list[int] = []
    for k in range(K):
        slot = k + 1
        if fcy_res.rate[k] < min_obs_ratio:
            continue
        if slot_in_pts[slot]:
            in_coords.append(tuple(np.mean(slot_in_pts[slot], axis=0).tolist()))  # type: ignore[arg-type]
            in_indices.append(slot)
        if slot_out_pts[slot]:
            out_coords.append(tuple(np.mean(slot_out_pts[slot], axis=0).tolist()))  # type: ignore[arg-type]
            out_indices.append(slot)

    slot_to_pos = {k + 1: pos_labels[k] for k in range(K)}
    slot_to_pos[0] = "GK"
    slot_to_lg = {k + 1: line_groups[k] for k in range(K)}
    slot_to_lg[0] = 0

    roles_out: list[dict[str, Any]] = []
    # GK slot 0 if observed
    if not gk_df.empty:
        gk_pts = gk_df[["x", "y"]].to_numpy(dtype=np.float64)
        gk_x, gk_y = float(np.mean(gk_pts[:, 0])), float(np.mean(gk_pts[:, 1]))
        gk_occ = []
        gk_players = [p for p in player_stats.values() if p["is_gk"]]
        tot_gk = sum(len(p["all_pts"]) for p in gk_players) or 1
        for p in sorted(gk_players, key=lambda d: len(d["all_pts"]), reverse=True):
            gk_occ.append({"player_key": p["player_key"], "time_share": round(len(p["all_pts"]) / tot_gk, 3)})
        roles_out.append(
            {
                "slot": 0,
                "position": "GK",
                "position_ko": position_ko("GK"),
                "line_group": 0,
                "avg_x": round(gk_x, 3),
                "avg_y": round(gk_y, 3),
                "in_poss": {"x": round(gk_x, 3), "y": round(gk_y, 3)},
                "out_poss": {"x": round(gk_x, 3), "y": round(gk_y, 3)},
                "occupants": gk_occ,
                "confidence": 1.0,
                "observed_ratio": round(len(gk_df) / max(1, len(valid_ts)), 3),
                "default_number": 1,
            }
        )

    for k in range(K):
        slot = k + 1
        sx, sy = slot_coords[k]
        in_pt = None
        if slot_in_pts[slot]:
            arr = np.mean(slot_in_pts[slot], axis=0)
            in_pt = {"x": round(float(arr[0]), 3), "y": round(float(arr[1]), 3)}
        out_pt = None
        if slot_out_pts[slot]:
            arr = np.mean(slot_out_pts[slot], axis=0)
            out_pt = {"x": round(float(arr[0]), 3), "y": round(float(arr[1]), 3)}

        cnt_map = slot_player_counts[slot]
        tot_slot = sum(cnt_map.values()) or 1
        occupants = [
            {"player_key": pk, "time_share": round(cnt / tot_slot, 3)}
            for pk, cnt in sorted(cnt_map.items(), key=lambda kv: kv[1], reverse=True)
        ]
        top_share = occupants[0]["time_share"] if occupants else 0.0
        obs_r = float(fcy_res.rate[k])
        conf = round(float(np.clip(obs_r * max(top_share, 0.5), 0.0, 1.0)), 3)

        roles_out.append(
            {
                "slot": slot,
                "position": pos_labels[k],
                "position_ko": position_ko(pos_labels[k]),
                "line_group": line_groups[k],
                "avg_x": round(sx, 3),
                "avg_y": round(sy, 3),
                "in_poss": in_pt,
                "out_poss": out_pt,
                "occupants": occupants,
                "confidence": conf,
                "observed_ratio": round(obs_r, 3),
                "default_number": int(default_nums.get(k, slot + 1)),
            }
        )

    # Build player_avg_positions
    n_valid_frames = max(1, len(valid_ts))
    players_out: list[dict[str, Any]] = []
    for pk, ps in sorted(player_stats.items(), key=lambda kv: len(kv[1]["all_pts"]), reverse=True):
        all_arr = np.asarray(ps["all_pts"], dtype=np.float64)
        avg_x, avg_y = float(np.mean(all_arr[:, 0])), float(np.mean(all_arr[:, 1]))
        in_x = float(np.mean([p[0] for p in ps["in_pts"]])) if ps["in_pts"] else None
        in_y = float(np.mean([p[1] for p in ps["in_pts"]])) if ps["in_pts"] else None
        out_x = float(np.mean([p[0] for p in ps["out_pts"]])) if ps["out_pts"] else None
        out_y = float(np.mean([p[1] for p in ps["out_pts"]])) if ps["out_pts"] else None

        # Position shares from slot_counts
        pos_counts: dict[str, int] = {}
        for s_id, cnt in ps["slot_counts"].items():
            pos_name = slot_to_pos.get(s_id, "CM")
            pos_counts[pos_name] = pos_counts.get(pos_name, 0) + cnt
        tot_pos = sum(pos_counts.values())
        pos_shares = {
            p_name: round(cnt / tot_pos, 3)
            for p_name, cnt in sorted(pos_counts.items(), key=lambda kv: kv[1], reverse=True)
        } if tot_pos > 0 else {}

        if ps["override"]:
            primary_pos = ps["override"]
            free_role = False
            lg = next((r["line_group"] for r in roles_out if r["position"] == primary_pos), 2)
        elif pos_shares:
            primary_pos = next(iter(pos_shares.keys()))
            free_role = pos_shares[primary_pos] < free_thr
            top_slot = max(ps["slot_counts"].items(), key=lambda kv: kv[1])[0]
            lg = slot_to_lg.get(top_slot, 2)
        else:
            primary_pos = "GK" if ps["is_gk"] else None
            free_role = False
            lg = 0 if ps["is_gk"] else None

        # Jersey number voting
        j_num = ps["r_num"]
        j_conf = 1.0 if j_num is not None else None
        if j_num is None and ps["jerseys"]:
            vals, cnts = np.unique(ps["jerseys"], return_counts=True)
            best_i = int(np.argmax(cnts))
            j_num = int(vals[best_i])
            j_conf = round(float(cnts[best_i] / len(ps["jerseys"])), 3)

        disp_num = j_num if j_num is not None else (
            next((r["default_number"] for r in roles_out if r["position"] == primary_pos), None)
        )
        num_prefix = f"#{disp_num} " if disp_num is not None else ""
        pos_part = primary_pos or ""
        name_part = f" {ps['name']}" if ps["name"] else ""
        label = f"{num_prefix}{pos_part}{name_part}".strip() or pk

        players_out.append(
            {
                "player_key": pk,
                "track_ids": sorted(ps["track_ids"]),
                "jersey_num": j_num,
                "jersey_conf": j_conf,
                "label": label,
                "name": ps["name"],
                "primary_position": primary_pos,
                "free_role": free_role,
                "position_shares": pos_shares,
                "line_group": lg,
                "avg_x": round(avg_x, 3),
                "avg_y": round(avg_y, 3),
                "in_poss_x": round(in_x, 3) if in_x is not None else None,
                "in_poss_y": round(in_y, 3) if in_y is not None else None,
                "out_poss_x": round(out_x, 3) if out_x is not None else None,
                "out_poss_y": round(out_y, 3) if out_y is not None else None,
                "visible_ratio": round(min(1.0, len(all_arr) / n_valid_frames), 3),
            }
        )

    # Convert slot groups (0-based -> 1-based slot IDs)
    slot_groups_all = [[i + 1 for i in grp] for grp in groups_all]
    return {
        "roles": roles_out,
        "players": players_out,
        "row_slots": row_slots,
        "slot_groups_all": slot_groups_all,
        "slot_coords": slot_coords,
        "in_coords": in_coords,
        "out_coords": out_coords,
        "obs_coords": [slot_coords[k] for k in range(K) if fcy_res.rate[k] >= min_obs_ratio],
        "K": K,
        "frames_used": len(valid_ts),
        "mean_visible": round(float(np.mean([len(p) for p in pts_list])), 3) if pts_list else 0.0,
    }
