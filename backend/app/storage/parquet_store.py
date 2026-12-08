"""Chunked Parquet storage for tracking_frame and frame_meta (SPEC 3.4 & 6.1)."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

TRACKS_SCHEMA = pa.schema(
    [
        ("t", pa.float64()),
        ("period", pa.int8()),
        ("track_id", pa.int32()),
        ("role_slot", pa.int8()),
        ("jersey_num", pa.int8()),
        ("cls", pa.string()),
        ("team", pa.string()),
        ("x", pa.float32()),
        ("y", pa.float32()),
        ("px_x", pa.float32()),
        ("px_y", pa.float32()),
        ("conf", pa.float32()),
        ("interpolated", pa.bool_()),
        ("airborne_suspected", pa.bool_()),
    ]
)


def _normalize_tracks_df(df: pd.DataFrame) -> pd.DataFrame:
    cols = {
        "t": (0.0, "float64"),
        "period": (1, "int8"),
        "track_id": (-1, "int32"),
        "role_slot": (-1, "int8"),
        "jersey_num": (-1, "int8"),
        "cls": ("player", "str"),
        "team": ("none", "str"),
        "x": (0.0, "float32"),
        "y": (0.0, "float32"),
        "px_x": (0.0, "float32"),
        "px_y": (0.0, "float32"),
        "conf": (1.0, "float32"),
        "interpolated": (False, "bool"),
        "airborne_suspected": (False, "bool"),
    }
    out = df.copy()
    for col, (default, dtype) in cols.items():
        if col not in out.columns:
            out[col] = default
        out[col] = out[col].astype(dtype)
    return out[list(cols.keys())]


def write_chunk(
    project_dir: Path,
    chunk_idx: int,
    tracks_df: pd.DataFrame,
    frames_df: pd.DataFrame,
) -> tuple[Path, Path]:
    tracks_dir = project_dir / "tracks"
    frames_dir = project_dir / "frames"
    tracks_dir.mkdir(parents=True, exist_ok=True)
    frames_dir.mkdir(parents=True, exist_ok=True)

    t_path = tracks_dir / f"chunk_{chunk_idx:04d}.parquet"
    f_path = frames_dir / f"chunk_{chunk_idx:04d}.parquet"

    norm_t = _normalize_tracks_df(tracks_df)
    table_t = pa.Table.from_pandas(norm_t, schema=TRACKS_SCHEMA, preserve_index=False)
    pq.write_table(table_t, t_path, compression="snappy")

    fm = frames_df.copy()
    if not fm.empty and "H" in fm.columns:
        fm["H"] = fm["H"].map(lambda h: [float(v) for v in h] if isinstance(h, (list, tuple)) else [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0])
    fm.to_parquet(f_path, index=False)
    return t_path, f_path


def write_all_chunks(
    project_dir: Path,
    tracks_df: pd.DataFrame,
    frames_df: pd.DataFrame,
    chunk_sec: float = 240.0,
) -> int:
    """Split DataFrames into 3-5 minute Parquet chunks."""
    if frames_df.empty and tracks_df.empty:
        return 0
    t_min = float(frames_df["t"].min() if not frames_df.empty else tracks_df["t"].min())
    t_max = float(frames_df["t"].max() if not frames_df.empty else tracks_df["t"].max())
    n_chunks = max(1, int((t_max - t_min) // chunk_sec) + 1)

    for idx in range(n_chunks):
        lo = t_min + idx * chunk_sec
        hi = lo + chunk_sec
        tc = tracks_df[(tracks_df["t"] >= lo) & (tracks_df["t"] < hi)] if idx < n_chunks - 1 else tracks_df[tracks_df["t"] >= lo]
        fc = frames_df[(frames_df["t"] >= lo) & (frames_df["t"] < hi)] if idx < n_chunks - 1 else frames_df[frames_df["t"] >= lo]
        write_chunk(project_dir, idx, tc, fc)
    return n_chunks


def iter_chunks(project_dir: Path) -> Iterator[tuple[pd.DataFrame, pd.DataFrame]]:
    tracks_dir = project_dir / "tracks"
    frames_dir = project_dir / "frames"
    t_files = sorted(tracks_dir.glob("chunk_*.parquet")) if tracks_dir.exists() else []
    for tf in t_files:
        ff = frames_dir / tf.name
        t_df = pd.read_parquet(tf)
        f_df = pd.read_parquet(ff) if ff.exists() else pd.DataFrame()
        yield t_df, f_df


def load_all_tracks_and_frames(project_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    t_parts: list[pd.DataFrame] = []
    f_parts: list[pd.DataFrame] = []
    for tc, fc in iter_chunks(project_dir):
        if not tc.empty:
            t_parts.append(tc)
        if not fc.empty:
            f_parts.append(fc)
    tracks = pd.concat(t_parts, ignore_index=True) if t_parts else pd.DataFrame()
    frames = pd.concat(f_parts, ignore_index=True) if f_parts else pd.DataFrame()
    return tracks, frames


def query_tracks_range(
    project_dir: Path,
    t_from: float | None = None,
    t_to: float | None = None,
) -> list[dict[str, Any]]:
    tracks_dir = project_dir / "tracks"
    if not tracks_dir.exists():
        return []
    t_files = sorted(tracks_dir.glob("chunk_*.parquet"))
    rows: list[pd.DataFrame] = []
    for tf in t_files:
        filters = []
        if t_from is not None:
            filters.append(("t", ">=", float(t_from)))
        if t_to is not None:
            filters.append(("t", "<=", float(t_to)))
        df = pd.read_parquet(tf, filters=filters if filters else None)
        if not df.empty:
            rows.append(df)
    if not rows:
        return []
    full = pd.concat(rows, ignore_index=True).sort_values(["t", "team", "track_id"])
    return full.to_dict(orient="records")
