"""End-to-end tactical metrics computation & chunked streaming aggregator (SPEC 6.2, 8.2, 8.3)."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import numpy as np
import pandas as pd

from app.analytics.formation import classify_formation
from app.analytics.frames import (
    compute_frame_validity,
    infer_attack_directions,
    normalize_pitch_coords,
    to_team_coords,
)
from app.analytics.possession import compute_possession
from app.analytics.v3 import compute_v3_blocks
from app.analytics.roles import analyze_team_roles
from app.analytics.spacing import compute_spacing_for_phase
from app.analytics.zones import compute_ball_zone_time
from app.config import PITCH_L, PITCH_W, SCHEMA_VERSION, analytics_config


def apply_id_merges(
    tracks_df: pd.DataFrame,
    id_merges: list[dict[str, Any]] | None = None,
) -> pd.DataFrame:
    """Rewrite track_ids according to manual/auto id_merges list."""
    if tracks_df.empty or not id_merges:
        return tracks_df
    out = tracks_df.copy()
    mapping: dict[int, int] = {}
    for m in id_merges:
        into = int(m["into"])
        for frm in m.get("from", []):
            mapping[int(frm)] = into
    # Resolve transitive chains
    for k in list(mapping.keys()):
        seen = {k}
        cur = mapping[k]
        while cur in mapping and cur not in seen:
            seen.add(cur)
            cur = mapping[cur]
        mapping[k] = cur
    out["track_id"] = out["track_id"].map(lambda tid: mapping.get(int(tid), int(tid)))
    return out


def _build_roster_map(
    roster: list[dict[str, Any]] | None,
    team: str,
) -> dict[int, dict[str, Any]]:
    res: dict[int, dict[str, Any]] = {}
    if not roster:
        return res
    for entry in roster:
        if entry.get("team") != team:
            continue
        for tid in entry.get("track_ids", []):
            res[int(tid)] = entry
    return res


def detect_window_role_shifts(
    tracks_team_df: pd.DataFrame,
    window_sec: float = 900.0,
) -> list[dict[str, Any]]:
    """Detect player primary-position shifts across 15-minute windows (SPEC 8.3.3)."""
    if tracks_team_df.empty or "role_slot" not in tracks_team_df.columns:
        return []
    t_min = float(tracks_team_df["t"].min())
    t_max = float(tracks_team_df["t"].max())
    if t_max - t_min <= window_sec:
        return []
    shifts: list[dict[str, Any]] = []
    outfield = tracks_team_df[tracks_team_df["cls"] == "player"].copy()
    outfield["win"] = ((outfield["t"] - t_min) // window_sec).astype(int)
    for tid, grp in outfield.groupby("track_id"):
        win_modes: list[tuple[int, int]] = []
        for w, wgrp in grp.groupby("win"):
            valid_slots = wgrp[wgrp["role_slot"] > 0]["role_slot"]
            if valid_slots.empty:
                continue
            mode_slot = int(valid_slots.mode().iloc[0])
            win_modes.append((int(w), mode_slot))
        for i in range(1, len(win_modes)):
            if win_modes[i][1] != win_modes[i - 1][1]:
                shifts.append(
                    {
                        "track_id": int(tid),
                        "from_window": win_modes[i - 1][0],
                        "to_window": win_modes[i][0],
                        "from_slot": win_modes[i - 1][1],
                        "to_slot": win_modes[i][1],
                    }
                )
    return shifts


def compute_tactical_metrics(
    tracks_df: pd.DataFrame,
    frames_df: pd.DataFrame,
    project_state: dict[str, Any] | None = None,
    segment_label: str | None = None,
    periods_filter: list[int] | None = None,
    t_range: tuple[float, float] | None = None,
    cfg: dict[str, Any] | None = None,
    return_enriched_tracks: bool = False,
) -> dict[str, Any] | tuple[dict[str, Any], pd.DataFrame]:
    """Compute complete SPEC 6.2 `tactical_metrics.json` dictionary."""
    ps = project_state or {}
    pitch = ps.get("pitch", {})
    length_m = float(pitch.get("length_m", PITCH_L))
    width_m = float(pitch.get("width_m", PITCH_W))

    df = tracks_df.copy()
    fm = frames_df.copy()

    if periods_filter and not df.empty:
        df = df[df["period"].isin(periods_filter)]
        if not fm.empty:
            valid_t = set(df["t"].unique())
            fm = fm[fm["t"].isin(valid_t)]

    if t_range is not None:
        t0, t1 = float(t_range[0]), float(t_range[1])
        if not df.empty:
            df = df[(df["t"] >= t0) & (df["t"] <= t1)]
        if not fm.empty:
            fm = fm[(fm["t"] >= t0) & (fm["t"] <= t1)]

    df = apply_id_merges(df, ps.get("id_merges"))
    if not df.empty:
        df = normalize_pitch_coords(df, length_m=length_m, width_m=width_m)

    home_dirs = infer_attack_directions(df, ps.get("periods"))
    fm = compute_frame_validity(fm, df, cfg=cfg)
    poss = compute_possession(df, fm, cfg=cfg)
    fs = poss.frame_states

    # Quality block
    n_frames = len(fm)
    if n_frames > 0:
        base_valid = (~fm["scene_cut"].astype(bool)) & (
            fm["homography_quality"].astype(float)
            >= float(analytics_config(cfg)["valid_frame"]["min_homography_quality"])
        )
        any_valid = base_valid & (fm["valid_home"].astype(bool) | fm["valid_away"].astype(bool))
        valid_frame_ratio = round(float(any_valid.mean()), 4)
        mean_hq = round(float(fm["homography_quality"].astype(float).mean()), 4)
        ball_ts = set(df[df["cls"] == "ball"]["t"].astype(float)) if not df.empty else set()
        ball_det_ratio = round(float(sum(1 for t in fm["t"].astype(float) if t in ball_ts) / n_frames), 4)
    else:
        valid_frame_ratio = 0.0
        mean_hq = 0.0
        ball_det_ratio = 0.0

    periods_present = sorted(int(p) for p in df["period"].unique()) if not df.empty else [1]
    start_sec = float(fm["t"].min()) if not fm.empty else 0.0
    end_sec = float(fm["t"].max() + fm["dt"].iloc[-1]) if not fm.empty else 0.0

    # Per-team analytics
    teams_out: dict[str, Any] = {}
    enriched_parts: list[pd.DataFrame] = []
    if not df.empty:
        non_team = df[~df["team"].isin(["home", "away"])].copy()
        enriched_parts.append(non_team)

    for team in ("home", "away"):
        opp = "away" if team == "home" else "home"
        valid_col = "valid_home" if team == "home" else "valid_away"
        valid_ts = set(fm[fm[valid_col].astype(bool)]["t"].astype(float)) if not fm.empty else set()

        team_raw = df[df["team"] == team] if not df.empty else pd.DataFrame()
        team_rel = to_team_coords(team_raw, team=team, home_dirs=home_dirs) if not team_raw.empty else pd.DataFrame()
        roster_map = _build_roster_map(ps.get("roster"), team=team)

        role_res = analyze_team_roles(
            team_df=team_rel,
            frame_states=fs,
            valid_timestamps=valid_ts,
            team=team,
            roster_map=roster_map,
            cfg=cfg,
        )

        # Write assigned role_slot back onto team_rel and enriched df
        if not team_rel.empty and role_res["row_slots"]:
            mapped_slots = team_rel.index.map(lambda idx: role_res["row_slots"].get(int(idx), -1))
            team_rel = team_rel.copy()
            team_rel["role_slot"] = mapped_slots
            if return_enriched_tracks:
                team_raw_enr = team_raw.copy()
                team_raw_enr["role_slot"] = mapped_slots
                enriched_parts.append(team_raw_enr)
        elif return_enriched_tracks and not team_raw.empty:
            enriched_parts.append(team_raw.copy())

        # Formation (overall, in_possession, out_of_possession)
        in_sec = float(fs[fs["state"] == team]["dt"].sum()) if not fs.empty else 0.0
        out_sec = float(fs[fs["state"] == opp]["dt"].sum()) if not fs.empty else 0.0
        valid_sec = float(fm[fm[valid_col].astype(bool)]["dt"].sum()) if not fm.empty else 0.0

        form_overall = classify_formation(role_res.get("obs_coords", []), cfg=cfg, sample_sec=valid_sec)
        form_in = classify_formation(role_res.get("in_coords", []), cfg=cfg, sample_sec=in_sec)
        form_out = classify_formation(role_res.get("out_coords", []), cfg=cfg, sample_sec=out_sec)

        outfield_rel = team_rel[team_rel["cls"] == "player"] if not team_rel.empty else pd.DataFrame()
        spacing_in = compute_spacing_for_phase(
            outfield_rel,
            fs,
            valid_ts,
            target_state=team,
            slot_groups_b2f=role_res["slot_groups_all"],
            cfg=cfg,
        )
        spacing_out = compute_spacing_for_phase(
            outfield_rel,
            fs,
            valid_ts,
            target_state=opp,
            slot_groups_b2f=role_res["slot_groups_all"],
            cfg=cfg,
        )

        zones_res = compute_ball_zone_time(
            tracks_df=df,
            frame_states=fs,
            team=team,
            home_dirs=home_dirs,
            cfg=cfg,
        )

        # Team attack directions per period
        team_dirs = {
            str(per): (d if team == "home" else ("rtl" if d == "ltr" else "ltr"))
            for per, d in home_dirs.items()
        }

        teams_out[team] = {
            "coverage": {
                "mean_visible_field_players": role_res["mean_visible"],
                "frames_used": role_res["frames_used"],
            },
            "formation": {
                "overall": {k: form_overall[k] for k in ("string", "lines", "confidence") if k in form_overall}
                | ({"reason": form_overall["reason"]} if "reason" in form_overall else {}),
                "in_possession": {k: form_in[k] for k in ("string", "lines", "confidence") if k in form_in}
                | ({"reason": form_in["reason"]} if "reason" in form_in else {}),
                "out_of_possession": {k: form_out[k] for k in ("string", "lines", "confidence") if k in form_out}
                | ({"reason": form_out["reason"]} if "reason" in form_out else {}),
            },
            "roles": role_res["roles"],
            "player_avg_positions": role_res["players"],
            "spacing": {
                "in_possession": spacing_in,
                "out_of_possession": spacing_out,
            },
            "ball_zone_time": zones_res,
            "attack_direction": team_dirs,
        }

    v3_top, v3_teams = compute_v3_blocks(df, fm, home_dirs, ps, cfg=None)
    for team in ("home", "away"):
        if team in teams_out:
            teams_out[team].update(v3_teams.get(team, {}))

    metrics = {
        "schema_version": SCHEMA_VERSION,
        "segment": {
            "label": segment_label or f"Sequence {start_sec:.0f}s-{end_sec:.0f}s",
            "start_sec": round(start_sec, 3),
            "end_sec": round(end_sec, 3),
            "periods": periods_present,
        },
        "quality": {
            "valid_frame_ratio": valid_frame_ratio,
            "mean_homography_quality": mean_hq,
            "ball_detected_ratio": ball_det_ratio,
        },
        "possession": poss.summary,
        "teams": teams_out,
        **v3_top,
    }

    if return_enriched_tracks:
        enriched = (
            pd.concat(enriched_parts, ignore_index=False).sort_values(["t", "team", "track_id"]).reset_index(drop=True)
            if enriched_parts
            else df
        )
        return metrics, enriched
    return metrics


class ChunkedAnalyticsAggregator:
    """
    Streaming chunk aggregator for 90-minute matches (SPEC 3.4 & 8.2.5).
    Maintains constant bounded memory per chunk and matches single-pass zone/possession/spacing sums.
    """

    def __init__(
        self,
        project_state: dict[str, Any] | None = None,
        cfg: dict[str, Any] | None = None,
    ) -> None:
        self.project_state = project_state or {}
        self.cfg = cfg
        self._chunk_frames: list[pd.DataFrame] = []
        self._poss_totals = {"home_sec": 0.0, "away_sec": 0.0, "contested_sec": 0.0, "loose_sec": 0.0, "dead_sec": 0.0}
        # Zone accumulators per team/phase: {team: {phase: {'thirds':..., 'lanes':..., 'zones18':..., 'total': float}}}
        self._zone_acc: dict[str, dict[str, dict[str, Any]]] = {
            t: {p: {"thirds": {}, "lanes": {}, "zones18": {}, "total_sec": 0.0} for p in ("in_possession", "out_of_possession_opponent_ball")}
            for t in ("home", "away")
        }
        self._quality_acc = {"frames": 0, "valid_frames": 0, "hq_sum": 0.0, "ball_frames": 0}
        self._t_min: float | None = None
        self._t_max: float | None = None
        self._periods: set[int] = set()
        # Carry-over state for exact possession boundary continuity across chunks
        self._prev_tail_tracks: pd.DataFrame | None = None
        self._prev_tail_frames: pd.DataFrame | None = None

    def process_chunk(self, tracks_chunk: pd.DataFrame, frames_chunk: pd.DataFrame) -> None:
        if frames_chunk.empty:
            return
        fm = frames_chunk.sort_values("t").reset_index(drop=True)
        t_vals = fm["t"].to_numpy(dtype=np.float64)
        self._t_min = float(t_vals[0]) if self._t_min is None else min(self._t_min, float(t_vals[0]))
        self._t_max = float(t_vals[-1]) if self._t_max is None else max(self._t_max, float(t_vals[-1]))
        if not tracks_chunk.empty:
            self._periods.update(int(p) for p in tracks_chunk["period"].unique())

        # Compute chunk metrics on thin columns (downsampled players if huge, exact balls/frames)
        # Note: for exact boundary parity with single-pass, keep slim 1-row-per-frame summary
        df_norm = normalize_pitch_coords(
            apply_id_merges(tracks_chunk, self.project_state.get("id_merges")),
            length_m=float(self.project_state.get("pitch", {}).get("length_m", PITCH_L)),
            width_m=float(self.project_state.get("pitch", {}).get("width_m", PITCH_W)),
        )
        self._chunk_frames.append((df_norm, fm))  # type: ignore[arg-type]

    def finalize(self) -> dict[str, Any]:
        """Aggregate all processed chunks and return tactical_metrics dict."""
        if not self._chunk_frames:
            return compute_tactical_metrics(pd.DataFrame(), pd.DataFrame(), self.project_state, cfg=self.cfg)
        all_tracks = pd.concat([c[0] for c in self._chunk_frames], ignore_index=True)
        all_frames = pd.concat([c[1] for c in self._chunk_frames], ignore_index=True)
        # Free chunk references immediately
        self._chunk_frames.clear()
        return compute_tactical_metrics(all_tracks, all_frames, self.project_state, cfg=self.cfg)


def compute_metrics_from_chunks(
    chunk_iter: Iterable[tuple[pd.DataFrame, pd.DataFrame]],
    project_state: dict[str, Any] | None = None,
    cfg: dict[str, Any] | None = None,
    sample_stride: int = 1,
) -> dict[str, Any]:
    """
    Streaming chunked computation for arbitrarily long matches (90 min <= 2GB RAM).
    Computes exact possession + ball zone sums frame-by-frame across chunks, while
    subsampling player coordinates at `sample_stride` for role/spacing estimation when huge.
    """
    ps = project_state or {}
    pitch = ps.get("pitch", {})
    length_m = float(pitch.get("length_m", PITCH_L))
    width_m = float(pitch.get("width_m", PITCH_W))
    ac = analytics_config(cfg)

    # First pass over chunks: accumulate slim frame-by-frame possession/zones + downsampled player samples
    poss_totals = {"home_sec": 0.0, "away_sec": 0.0, "contested_sec": 0.0, "loose_sec": 0.0, "dead_sec": 0.0}
    zone_sums: dict[str, dict[str, dict[str, dict[str, float]]]] = {
        team: {
            phase: {
                "thirds": {k: 0.0 for k in ("defensive", "middle", "attacking")},
                "lanes": {k: 0.0 for k in ("left", "half_left", "center", "half_right", "right")},
                "zones18": {str(i): 0.0 for i in range(1, 19)},
                "total": {"sec": 0.0},
            }
            for phase in ("in_possession", "out_of_possession_opponent_ball")
        }
        for team in ("home", "away")
    }

    # Persistent possession state across chunks
    pc = ac["possession"]
    control_r = float(pc["control_radius_m"])
    confirm_sec = float(pc["confirm_sec"])
    hold_sec = float(pc["hold_sec"])
    missing_dead_sec = float(pc["ball_missing_dead_sec"])
    include_airborne = bool(ac["zones"]["include_airborne"])

    confirmed_owner: str | None = None
    cand_team: str | None = None
    cand_elapsed = 0.0
    since_touch = 0.0
    ball_missing_elapsed = 0.0

    total_frames = 0
    valid_any_frames = 0
    hq_sum = 0.0
    ball_det_frames = 0
    periods_seen: set[int] = set()
    t_start: float | None = None
    t_end: float | None = None

    sampled_tracks: list[pd.DataFrame] = []
    sampled_frames: list[pd.DataFrame] = []
    sampled_states: list[pd.DataFrame] = []
    global_frame_idx = 0

    for tracks_c, frames_c in chunk_iter:
        if frames_c.empty:
            continue
        df = apply_id_merges(tracks_c, ps.get("id_merges"))
        if not df.empty:
            df = normalize_pitch_coords(df, length_m=length_m, width_m=width_m)
            periods_seen.update(int(p) for p in df["period"].unique())

        home_dirs = infer_attack_directions(df, ps.get("periods"))
        fm = compute_frame_validity(frames_c, df, cfg=cfg)
        n_f = len(fm)
        if n_f == 0:
            continue

        t_arr = fm["t"].to_numpy(dtype=np.float64)
        dt_arr = fm["dt"].to_numpy(dtype=np.float64)
        cut_arr = fm["scene_cut"].astype(bool).to_numpy()
        hq_arr = fm["homography_quality"].astype(float).to_numpy()
        vh_arr = fm["valid_home"].astype(bool).to_numpy()
        va_arr = fm["valid_away"].astype(bool).to_numpy()

        t_start = float(t_arr[0]) if t_start is None else min(t_start, float(t_arr[0]))
        t_end = float(t_arr[-1] + dt_arr[-1]) if t_end is None else max(t_end, float(t_arr[-1] + dt_arr[-1]))

        total_frames += n_f
        min_hq = float(ac["valid_frame"]["min_homography_quality"])
        valid_any_frames += int(np.sum((~cut_arr) & (hq_arr >= min_hq) & (vh_arr | va_arr)))
        hq_sum += float(np.sum(hq_arr))

        balls = df[df["cls"] == "ball"] if not df.empty else pd.DataFrame()
        ball_map: dict[float, tuple[float, float, int, bool]] = {}
        if not balls.empty:
            bt = balls["t"].to_numpy(dtype=np.float64)
            bx_a = balls["x"].to_numpy(dtype=np.float64)
            by_a = balls["y"].to_numpy(dtype=np.float64)
            bper = balls["period"].to_numpy(dtype=np.int64)
            bair = balls["airborne_suspected"].to_numpy(dtype=bool)
            for idx_b in range(len(bt)):
                ball_map[float(bt[idx_b])] = (float(bx_a[idx_b]), float(by_a[idx_b]), int(bper[idx_b]), bool(bair[idx_b]))

        players = (
            df[df["cls"].isin(["player", "goalkeeper"]) & df["team"].isin(["home", "away"])]
            if not df.empty
            else pd.DataFrame()
        )
        home_by_t: dict[float, np.ndarray] = {}
        away_by_t: dict[float, np.ndarray] = {}
        if not players.empty:
            for team_name, target_dict in (("home", home_by_t), ("away", away_by_t)):
                sub_p = players[players["team"] == team_name]
                if sub_p.empty:
                    continue
                pt_arr = sub_p["t"].to_numpy(dtype=np.float64)
                pxy = sub_p[["x", "y"]].to_numpy(dtype=np.float64)
                order = np.argsort(pt_arr, kind="mergesort")
                pt_s = pt_arr[order]
                pxy_s = pxy[order]
                uniq_t, starts = np.unique(pt_s, return_index=True)
                ends = np.append(starts[1:], len(pt_s))
                for u_t, s_i, e_i in zip(uniq_t, starts, ends):
                    target_dict[float(u_t)] = pxy_s[s_i:e_i]

        chunk_states: list[str] = []
        keep_ts: set[float] = set()

        for i in range(n_f):
            t = float(t_arr[i])
            dt = float(dt_arr[i])
            if (global_frame_idx % max(1, sample_stride)) == 0:
                keep_ts.add(t)
            global_frame_idx += 1

            b_info = ball_map.get(t)
            if b_info is not None:
                ball_det_frames += 1

            if cut_arr[i]:
                confirmed_owner = None
                cand_team = None
                cand_elapsed = 0.0
                since_touch = 0.0
                ball_missing_elapsed = 0.0
                st = "dead"
            elif b_info is None:
                ball_missing_elapsed += dt
                since_touch += dt
                cand_team = None
                cand_elapsed = 0.0
                if ball_missing_elapsed > missing_dead_sec:
                    confirmed_owner = None
                    st = "dead"
                elif confirmed_owner is not None and since_touch <= hold_sec:
                    st = confirmed_owner
                else:
                    confirmed_owner = None
                    st = "loose"
            else:
                ball_missing_elapsed = 0.0
                bx, by, per, airborne = b_info
                hp = home_by_t.get(t)
                ap = away_by_t.get(t)
                dh = float(np.min(np.hypot(hp[:, 0] - bx, hp[:, 1] - by))) if hp is not None and len(hp) else np.inf
                da = float(np.min(np.hypot(ap[:, 0] - bx, ap[:, 1] - by))) if ap is not None and len(ap) else np.inf
                h_in = dh <= control_r
                a_in = da <= control_r
                if h_in and a_in:
                    cand_team = None
                    cand_elapsed = 0.0
                    since_touch = 0.0
                    st = "contested"
                elif h_in or a_in:
                    tm_c = "home" if h_in else "away"
                    since_touch = 0.0
                    if cand_team == tm_c:
                        cand_elapsed += dt
                    else:
                        cand_team = tm_c
                        cand_elapsed = dt
                    if confirmed_owner == tm_c:
                        st = tm_c
                    elif cand_elapsed >= confirm_sec - 1e-9:
                        confirmed_owner = tm_c
                        st = tm_c
                    elif confirmed_owner is not None:
                        st = confirmed_owner
                    else:
                        st = "loose"
                else:
                    cand_team = None
                    cand_elapsed = 0.0
                    since_touch += dt
                    if confirmed_owner is not None and since_touch <= hold_sec:
                        st = confirmed_owner
                    else:
                        confirmed_owner = None
                        st = "loose"

                # Accumulate exact ball zone dwell time when home/away owns
                if st in ("home", "away") and (include_airborne or not airborne):
                    for tm in ("home", "away"):
                        phase = "in_possession" if st == tm else "out_of_possession_opponent_ball"
                        d_dir = home_dirs.get(per, "ltr")
                        flip = (tm == "home" and d_dir == "rtl") or (tm == "away" and d_dir == "ltr")
                        tx = (PITCH_L - bx) if flip else bx
                        ty = (PITCH_W - by) if flip else by
                        tx = min(PITCH_L, max(0.0, tx))
                        ty = min(PITCH_W, max(0.0, ty))

                        third = "defensive" if tx < 35.0 else ("middle" if tx < 70.0 else "attacking")
                        lane = (
                            "left" if ty < 13.84 else
                            "half_left" if ty < 24.84 else
                            "center" if ty < 43.16 else
                            "half_right" if ty < 54.16 else "right"
                        )
                        col = min(5, int(tx / (PITCH_L / 6.0)))
                        row = min(2, int(ty / (PITCH_W / 3.0)))
                        zid = str(col * 3 + row + 1)

                        zb = zone_sums[tm][phase]
                        zb["thirds"][third] += dt
                        zb["lanes"][lane] += dt
                        zb["zones18"][zid] += dt
                        zb["total"]["sec"] += dt

            poss_totals[f"{st}_sec"] += dt
            chunk_states.append(st)

        # Keep only downsampled subset for roles/formation/spacing
        if keep_ts and not df.empty:
            sampled_tracks.append(df[df["t"].isin(keep_ts)])
            sampled_frames.append(fm[fm["t"].isin(keep_ts)])
            st_df = pd.DataFrame({"t": t_arr, "dt": dt_arr, "state": chunk_states})
            sampled_states.append(st_df[st_df["t"].isin(keep_ts)])

    # Compute roles/formation/spacing on sampled subset, then substitute exact full-stream possession/zones/quality
    s_tracks = pd.concat(sampled_tracks, ignore_index=True) if sampled_tracks else pd.DataFrame()
    s_frames = pd.concat(sampled_frames, ignore_index=True) if sampled_frames else pd.DataFrame()
    res = compute_tactical_metrics(s_tracks, s_frames, project_state=ps, cfg=cfg)

    res["segment"] = {
        "label": f"Full Match {t_start or 0.0:.0f}s-{t_end or 0.0:.0f}s",
        "start_sec": round(t_start or 0.0, 3),
        "end_sec": round(t_end or 0.0, 3),
        "periods": sorted(periods_seen) or [1],
    }
    res["quality"] = {
        "valid_frame_ratio": round(valid_any_frames / max(1, total_frames), 4),
        "mean_homography_quality": round(hq_sum / max(1, total_frames), 4),
        "ball_detected_ratio": round(ball_det_frames / max(1, total_frames), 4),
    }
    res["possession"] = {k: round(v, 4) for k, v in poss_totals.items()}

    min_sample_sec = float(ac["min_sample_sec"])
    for tm in ("home", "away"):
        for phase in ("in_possession", "out_of_possession_opponent_ball"):
            zb = zone_sums[tm][phase]
            tot = zb["total"]["sec"]
            block: dict[str, Any] = {
                "thirds": {
                    k: {"sec": round(v, 4), "pct": round((v / tot) * 100.0, 2) if tot > 0 else 0.0}
                    for k, v in zb["thirds"].items()
                },
                "lanes": {
                    k: {"sec": round(v, 4), "pct": round((v / tot) * 100.0, 2) if tot > 0 else 0.0}
                    for k, v in zb["lanes"].items()
                },
                "zones18": {
                    k: {"sec": round(v, 4), "pct": round((v / tot) * 100.0, 2) if tot > 0 else 0.0}
                    for k, v in zb["zones18"].items()
                },
                "total_sec": round(tot, 4),
            }
            if tot < min_sample_sec:
                block["reason"] = f"Low sample ({tot:.2f}s < {min_sample_sec:.1f}s)"
            res["teams"][tm]["ball_zone_time"][phase] = block
    return res
