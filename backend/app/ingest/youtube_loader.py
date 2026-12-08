"""YouTube section downloader using yt-dlp (SPEC 3.3)."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


def _find_ffmpeg_dir() -> str | None:
    ff = shutil.which("ffmpeg")
    if ff:
        return str(Path(ff).parent)
    local_tools = Path.home() / "tools" / "ffmpeg"
    if local_tools.exists():
        for exe in local_tools.rglob("ffmpeg.exe"):
            return str(exe.parent)
    return None


def extract_video_id(url: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([A-Za-z0-9_-]{6,})", url)
    return m.group(1) if m else url[:32]


def download_youtube_section(
    url: str,
    start_sec: float,
    end_sec: float,
    out_dir: Path,
) -> dict[str, Any]:
    """Download a section of a YouTube video using yt-dlp --download-sections."""
    out_dir.mkdir(parents=True, exist_ok=True)
    vid = extract_video_id(url)
    out_tmpl = str(out_dir / f"{vid}.%(ext)s")
    section = f"*{start_sec:.2f}-{end_sec:.2f}"

    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--download-sections",
        section,
        "-f",
        "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "--merge-output-format",
        "mp4",
        "-o",
        out_tmpl,
        "--no-playlist",
    ]
    ff_dir = _find_ffmpeg_dir()
    if ff_dir:
        cmd.extend(["--ffmpeg-location", ff_dir])
    cmd.append(url)
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"yt-dlp failed ({proc.returncode}). If blocked or outdated, try updating yt-dlp or uploading a local MP4/MOV file. Details: {proc.stderr[-300:]}"
        )

    files = sorted(out_dir.glob(f"{vid}.*"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        raise RuntimeError("yt-dlp finished without creating an output file.")
    return {
        "video_id": vid,
        "path": files[0],
        "format_id": None,
    }


def update_yt_dlp() -> dict[str, Any]:
    """Run yt-dlp -U (SPEC 3.3)."""
    proc = subprocess.run(
        [sys.executable, "-m", "yt_dlp", "-U"],
        capture_output=True,
        text=True,
        check=False,
    )
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "output": (proc.stdout + "\n" + proc.stderr).strip(),
    }
